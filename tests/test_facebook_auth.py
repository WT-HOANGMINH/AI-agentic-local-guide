from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.database import SessionLocal
from backend.main import app
from backend.models.itinerary import Itinerary
from backend.models.user import OAuthIdentity, User
from backend.routes import auth


APP_ID = "100000001"
PROFILE_ID = "100000002"
BASE_URL = "https://danang-guide.onrender.com"
CALLBACK = BASE_URL + "/auth/facebook/callback"
PROFILE_EMAIL = "verified.facebook@example.com"


@pytest.fixture(autouse=True)
def facebook_settings(monkeypatch):
    monkeypatch.setenv("FACEBOOK_APP_ID", APP_ID)
    monkeypatch.setenv("FACEBOOK_APP_SECRET", "test-app-secret")
    monkeypatch.setenv("FACEBOOK_REDIRECT_URI", CALLBACK)
    monkeypatch.setenv("FACEBOOK_GRAPH_VERSION", "v24.0")
    monkeypatch.delenv("FACEBOOK_ALLOW_EMAILLESS_SIGNUP", raising=False)
    monkeypatch.setenv("FRONTEND_URL", BASE_URL)
    monkeypatch.setenv("PUBLIC_ORIGIN", BASE_URL)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(auth, "IS_PRODUCTION", True)


@pytest.fixture
def client():
    return TestClient(app, base_url=BASE_URL)


def _begin(client):
    response = client.get("/auth/facebook/url")
    assert response.status_code == 200
    assert response.json()["client_id"] == APP_ID
    url = urlsplit(response.json()["auth_url"])
    query = parse_qs(url.query)
    assert url.netloc == "www.facebook.com" and url.path == "/v24.0/dialog/oauth"
    assert query["redirect_uri"] == [CALLBACK] and query["scope"] == ["email,public_profile"]
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert response.headers["cache-control"] == "no-store"
    return query["state"][0]


def _mock_facebook(monkeypatch, profile, **token_claims):
    calls = []

    def get(url, *, params, timeout, headers=None):
        calls.append(urlsplit(url).path)
        assert timeout == 10.0 and urlsplit(url).netloc == "graph.facebook.com"
        if url.endswith("/oauth/access_token"):
            assert params == {
                "client_id": APP_ID, "client_secret": "test-app-secret", "redirect_uri": CALLBACK, "code": "code",
            }
            json = {"access_token": "test-provider-token"}
        elif url.endswith("/debug_token"):
            assert params == {"input_token": "test-provider-token", "access_token": APP_ID + "|test-app-secret"}
            json = {"data": {
                "app_id": APP_ID, "type": "USER", "is_valid": True, "user_id": profile["id"],
                **token_claims,
            }}
        else:
            assert url.endswith("/me") and params["fields"] == "id,name,email"
            assert "appsecret_proof" in params
            assert headers == {"Authorization": "Bearer test-provider-token"}
            json = profile
        return httpx.Response(200, request=httpx.Request("GET", url), json=json)

    monkeypatch.setattr(auth.httpx, "get", get)
    return calls


def _finish(client, state, **extra):
    return client.get("/auth/facebook/callback", params={"state": state, **extra}, follow_redirects=False)


def test_facebook_oauth_creates_session_and_can_log_out(client, monkeypatch):
    calls = _mock_facebook(monkeypatch, {"id": PROFILE_ID, "email": PROFILE_EMAIL, "name": "Facebook New User"})
    response = _finish(client, _begin(client), code="code")

    assert response.status_code == 303
    assert response.headers["location"] == f"{BASE_URL}/app/index.html?auth=success&provider=facebook"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "test-provider-token" not in str(response.headers)
    assert calls == ["/v24.0/oauth/access_token", "/v24.0/debug_token", "/v24.0/me"]
    cookies = response.headers.get_list("set-cookie")
    session = next(value.lower() for value in cookies if value.startswith("danang_session="))
    assert "httponly" in session and "secure" in session and "samesite=none" in session

    me = client.get("/auth/me")
    assert me.status_code == 200 and me.json()["email"] == PROFILE_EMAIL
    assert client.get("/users/me").json()["id"] == me.json()["id"]
    assert client.post("/auth/logout", headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert client.post("/auth/logout", headers={"Origin": BASE_URL}).status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_facebook_missing_email_and_repeat_login_resolve_same_account(client, monkeypatch):
    monkeypatch.setenv("FACEBOOK_ALLOW_EMAILLESS_SIGNUP", "true")
    profile = {"id": "100000003", "name": "Facebook No Email"}
    _mock_facebook(monkeypatch, profile)
    state = _begin(client)
    assert "auth=success" in _finish(client, state, code="code").headers["location"]
    me = client.get("/auth/me").json()
    assert me["email"] is None
    assert client.get("/users/me").json()["email"] is None
    assert _finish(client, state, code="code").status_code == 400

    monkeypatch.setenv("FACEBOOK_ALLOW_EMAILLESS_SIGNUP", "false")
    assert "auth=success" in _finish(client, _begin(client), code="code").headers["location"]
    assert client.get("/auth/me").json()["id"] == me["id"]

    profile["email"] = "later.facebook@example.com"
    assert "auth=success" in _finish(client, _begin(client), code="code").headers["location"]
    assert client.get("/auth/me").json()["id"] == me["id"]
    with SessionLocal() as db:
        identity = db.get(OAuthIdentity, ("facebook", f"{APP_ID}:{profile['id']}"))
        assert identity.user_id == me["id"]
        assert db.get(User, me["id"]).email is None
        assert db.query(User).filter_by(email=profile["email"]).first() is None


def test_distinct_facebook_accounts_without_email_keep_separate_sessions_and_data(client, monkeypatch):
    monkeypatch.setenv("FACEBOOK_ALLOW_EMAILLESS_SIGNUP", "true")
    profile = {"id": "100000006"}
    _mock_facebook(monkeypatch, profile)
    assert "auth=success" in _finish(client, _begin(client), code="code").headers["location"]
    first = client.get("/auth/me").json()
    assert first["email"] is None

    with SessionLocal() as db:
        itinerary = Itinerary(user_id=first["id"], title="Saved for the first account")
        db.add(itinerary)
        db.commit()
        itinerary_id = itinerary.id

    other_client = TestClient(app, base_url=BASE_URL)
    profile["id"] = "100000007"
    assert "auth=success" in _finish(other_client, _begin(other_client), code="code").headers["location"]
    second = other_client.get("/auth/me").json()
    assert second["email"] is None and second["id"] != first["id"]
    assert other_client.get("/itineraries/").json()["itineraries"] == []
    assert other_client.get("/favorites").status_code == 200

    assert client.get("/auth/me").json()["id"] == first["id"]
    assert [record["id"] for record in client.get("/itineraries/").json()["itineraries"]] == [itinerary_id]
    assert client.post("/auth/logout", headers={"Origin": BASE_URL}).status_code == 204
    assert client.get("/auth/me").status_code == 401
    assert other_client.get("/auth/me").json()["id"] == second["id"]


def test_facebook_missing_email_signup_is_disabled_by_default_in_production(client, monkeypatch):
    profile = {"id": "100000011", "name": "Facebook Signup Disabled"}
    _mock_facebook(monkeypatch, profile)
    with SessionLocal() as db:
        original_users = db.query(User).count()

    result = _finish(client, _begin(client), code="code")

    assert result.status_code == 303
    assert parse_qs(urlsplit(result.headers["location"]).query) == {
        "auth": ["error"], "provider": ["facebook"], "result": ["email_required"],
    }
    assert auth.SESSION_COOKIE not in client.cookies
    with SessionLocal() as db:
        assert db.query(User).count() == original_users
        assert db.get(OAuthIdentity, ("facebook", f"{APP_ID}:{profile['id']}")) is None


def test_legacy_facebook_placeholder_is_not_displayed_or_rewritten(client, monkeypatch):
    subject = "100000008"
    placeholder = "a" * 32 + "@facebook.invalid"
    with SessionLocal() as db:
        user = User(username="Legacy Facebook Account", email=placeholder, password="unused")
        db.add(OAuthIdentity(provider="facebook", subject=f"{APP_ID}:{subject}", user=user))
        db.commit()
        user_id = user.id

    _mock_facebook(monkeypatch, {"id": subject})
    assert "auth=success" in _finish(client, _begin(client), code="code").headers["location"]
    me = client.get("/auth/me").json()
    assert me["id"] == user_id and me["email"] is None
    with SessionLocal() as db:
        assert db.get(User, user_id).email == placeholder


@pytest.mark.parametrize("callback", [{"code": "code", "state": "different"}, {"code": "code"}])
def test_facebook_rejects_invalid_state(client, monkeypatch, callback):
    calls = _mock_facebook(monkeypatch, {"id": PROFILE_ID})
    _begin(client)
    response = client.get("/auth/facebook/callback", params=callback, follow_redirects=False)
    assert response.status_code == 400
    assert not calls and auth.SESSION_COOKIE not in client.cookies


@pytest.mark.parametrize("callback", [{"error": "access_denied"}, {}])
def test_facebook_handles_cancellation_or_missing_code(client, monkeypatch, callback):
    calls = _mock_facebook(monkeypatch, {"id": PROFILE_ID})
    response = _finish(client, _begin(client), **callback)
    assert response.status_code == 303 and "auth=error" in response.headers["location"]
    result = parse_qs(urlsplit(response.headers["location"]).query).get("result")
    assert result == (["cancelled"] if callback else None)
    assert not calls and auth.SESSION_COOKIE not in client.cookies


@pytest.mark.parametrize("claims", [
    {"is_valid": False}, {"app_id": "900"}, {"type": "APP"}, {"expires_at": 1},
    {"data_access_expires_at": 1}, {"user_id": "999"},
])
def test_facebook_token_must_match_app_and_profile(client, monkeypatch, claims):
    _mock_facebook(monkeypatch, {"id": PROFILE_ID}, **claims)
    response = _finish(client, _begin(client), code="code")
    assert "auth=error" in response.headers["location"]
    assert auth.SESSION_COOKIE not in client.cookies


def test_facebook_provider_failure_returns_generic_error(client, monkeypatch):
    def unavailable(url, **_):
        return httpx.Response(503, request=httpx.Request("GET", url), json={"error": "service unavailable"})

    monkeypatch.setattr(auth.httpx, "get", unavailable)
    response = _finish(client, _begin(client), code="code")
    assert "auth=error" in response.headers["location"]
    assert "service unavailable" not in response.text
    assert auth.SESSION_COOKIE not in client.cookies


def test_facebook_email_collision_does_not_log_in_existing_user(client, monkeypatch):
    email = "collision.facebook@example.com"
    response = client.post("/auth/register", json={"username": "FB Local User", "email": email, "password": "test-password"})
    assert response.status_code == 201
    profile = {"id": "100000004", "email": email}
    _mock_facebook(monkeypatch, profile)

    response = _finish(client, _begin(client), code="code")

    assert "result=link_required" in response.headers["location"]
    assert client.get("/auth/me").status_code == 401
    with SessionLocal() as db:
        assert db.query(User).filter_by(email=email).count() == 1
        assert db.get(OAuthIdentity, ("facebook", f"{APP_ID}:{profile['id']}")) is None


def test_facebook_links_after_password_login_and_reuses_existing_account(client, monkeypatch):
    email = "link.facebook@example.com"
    password = "local-test-password"
    registered = client.post("/auth/register", json={"username": "FB Link User", "email": email, "password": password})
    assert registered.status_code == 201
    user_id = registered.json()["id"]
    profile = {"id": "100000005", "email": email, "name": "Facebook Link User"}
    _mock_facebook(monkeypatch, profile)
    assert client.post("/auth/facebook/link").status_code == 401

    login = client.post("/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    headers = {"Authorization": "Bearer " + login.json()["access_token"], "Origin": BASE_URL}
    start = client.post("/auth/facebook/link", headers=headers)
    assert start.status_code == 200
    state = parse_qs(urlsplit(start.json()["auth_url"]).query)["state"][0]
    assert "result=linked" in _finish(client, state, code="code").headers["location"]

    assert "auth=success" in _finish(client, _begin(client), code="code").headers["location"]
    assert client.get("/auth/me").json()["id"] == user_id
    with SessionLocal() as db:
        assert db.query(User).filter_by(email=email).count() == 1
        assert db.get(OAuthIdentity, ("facebook", f"{APP_ID}:{profile['id']}")).user_id == user_id


@pytest.mark.parametrize("switch_account", [False, True])
def test_facebook_link_callback_requires_the_original_session_account(client, monkeypatch, switch_account):
    profile = {"id": "100000012"}
    _mock_facebook(monkeypatch, profile)
    scenario = "switch" if switch_account else "expired"
    email = f"link-owner-{scenario}@example.com"
    other_email = f"other-account-{scenario}@example.com"
    password = "test-password"
    for username, address in [("Facebook Link Owner", email), ("Other Account", other_email)]:
        assert client.post(
            "/auth/register",
            json={"username": f"{username} {scenario}", "email": address, "password": password},
        ).status_code == 201
    assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 200
    start = client.post("/auth/facebook/link", headers={"Origin": BASE_URL})
    assert start.status_code == 200
    state = parse_qs(urlsplit(start.json()["auth_url"]).query)["state"][0]

    client.cookies.delete(auth.SESSION_COOKIE)
    if switch_account:
        other_client = TestClient(app, base_url=BASE_URL)
        other_login = other_client.post(
            "/auth/login", json={"email": other_email, "password": password},
        )
        assert other_login.status_code == 200
        client.cookies.set(auth.SESSION_COOKIE, other_client.cookies[auth.SESSION_COOKIE])

    callback = _finish(client, state, code="code")

    assert callback.status_code == 303
    assert "result=sign_in_required" in callback.headers["location"]
    with SessionLocal() as db:
        assert db.get(OAuthIdentity, ("facebook", f"{APP_ID}:{profile['id']}")) is None
    me = client.get("/auth/me")
    if switch_account:
        assert me.json()["email"] == other_email
    else:
        assert me.status_code == 401


def test_facebook_production_requires_explicit_https_redirect(client, monkeypatch):
    monkeypatch.delenv("FACEBOOK_REDIRECT_URI")
    response = client.get("/auth/facebook/url")
    assert response.status_code == 503 and "FACEBOOK_REDIRECT_URI" in response.json()["error"]
    monkeypatch.setenv("FACEBOOK_REDIRECT_URI", "http://127.0.0.1:8000/auth/facebook/callback")
    assert client.get("/auth/facebook/url").status_code == 503


@pytest.mark.parametrize("payload", [{"email": "legacy.facebook@example.com", "name": "Legacy User"}, {}])
def test_facebook_legacy_json_login_is_disabled(client, payload):
    assert client.post("/auth/facebook", json=payload).status_code == 410
