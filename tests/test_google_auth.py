from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.main import app
from backend.models.user import OAuthIdentity, User
from backend.routes import auth
from backend.services import oauth_service
from backend.services.auth_service import verify_access_token


def _begin(client: TestClient, claims=None, *, headers=None, link=False):
    response = client.post("/auth/google/link", headers=headers) if link else client.get("/auth/google/url")
    assert response.status_code == 200, response.text
    params = parse_qs(urlsplit(response.json()["auth_url"]).query)
    if claims is not None:
        claims.setdefault("nonce", params["nonce"][0])
    return params["state"][0]


def _client_with_oauth_state(claims=None):
    client = TestClient(app)
    return client, _begin(client, claims)


@pytest.fixture(autouse=True)
def google_settings(monkeypatch):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    monkeypatch.delenv("PUBLIC_ORIGIN", raising=False)
    monkeypatch.delenv("API_BASE_URL", raising=False)


def _mock_google_exchange(monkeypatch, claims):
    requests = []

    def exchange(url, *, data, timeout):
        requests.append((url, data, timeout))
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "access_token": "google-access-token",
                "id_token": "signed-google-id-token",
            },
        )

    def verify(token, request, audience):
        assert token == "signed-google-id-token"
        assert audience == "test-google-client-id"
        return claims

    monkeypatch.setattr(auth.httpx, "post", exchange)
    monkeypatch.setattr(oauth_service.id_token, "verify_oauth2_token", verify)
    return requests


def test_google_callback_exchanges_code_verifies_identity_and_creates_session(
    monkeypatch,
):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setattr(auth, "IS_PRODUCTION", False)
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "https://api.example.test/auth/google/callback",
    )
    monkeypatch.setenv("FRONTEND_URL", "https://guide.example.test")
    claims = {
        "iss": "https://accounts.google.com",
        "aud": "test-google-client-id",
        "exp": 2_000_000_000,
        "sub": "google-subject-123",
        "email": "verified.google.user@example.com",
        "email_verified": True,
        "name": "Verified Google User",
    }
    exchange_requests = _mock_google_exchange(monkeypatch, claims)
    client, state = _client_with_oauth_state(claims)

    response = client.get(
        "/auth/google/callback",
        params={"code": "authorization-code", "state": state},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith(
        "/app/index.html?auth=success&provider=google"
    )
    assert exchange_requests == [
        (
            "https://oauth2.googleapis.com/token",
            {
                "client_id": "test-google-client-id",
                "client_secret": "test-google-client-secret",
                "code": "authorization-code",
                "grant_type": "authorization_code",
                "redirect_uri": "https://api.example.test/auth/google/callback",
            },
            10.0,
        )
    ]

    session_cookie = client.cookies.get(auth.SESSION_COOKIE)
    token_claims = verify_access_token(session_cookie)
    assert token_claims["username"].startswith("Verified_Google_User_")
    assert "danang_session=" in response.headers["set-cookie"]
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "google_oauth_state=" in response.headers["set-cookie"]

    with SessionLocal() as db:
        user = db.query(User).filter(
            User.email == "verified.google.user@example.com"
        ).one()
        assert user.is_active is True
        assert db.get(OAuthIdentity, ("google", claims["sub"])).user_id == user.id
        user_id = user.id

    returning_client = TestClient(app)
    claims.pop("nonce")
    next_state = _begin(returning_client, claims)
    repeat = returning_client.get(
        "/auth/google/callback",
        params={"code": "another-authorization-code", "state": next_state},
        follow_redirects=False,
    )
    assert repeat.status_code == 303
    assert "auth=success" in repeat.headers["location"]
    assert returning_client.get("/auth/me").json()["id"] == user_id


def test_google_callback_rejects_invalid_state_before_exchange(monkeypatch):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    client, _ = _client_with_oauth_state()

    response = client.get(
        "/auth/google/callback",
        params={"code": "authorization-code", "state": "different-state"},
        follow_redirects=False,
    )

    assert response.status_code == 400


def test_google_callback_does_not_login_unverified_email(monkeypatch):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    claims = {
        "iss": "https://accounts.google.com",
        "aud": "test-google-client-id",
        "exp": 2_000_000_000,
        "sub": "unverified-google-subject",
        "email": "unverified.google.user@example.com",
        "email_verified": False,
        "name": "Unverified User",
    }
    _mock_google_exchange(monkeypatch, claims)
    client, state = _client_with_oauth_state(claims)

    response = client.get(
        "/auth/google/callback",
        params={"code": "authorization-code", "state": state},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "auth=error" in response.headers["location"]
    assert auth.SESSION_COOKIE not in client.cookies
    with SessionLocal() as db:
        assert db.query(User).filter(
            User.email == "unverified.google.user@example.com"
        ).first() is None


@pytest.mark.parametrize("verification_error", ["invalid signature", "expired token"])
def test_google_callback_redirects_when_token_verification_fails(monkeypatch, verification_error):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")

    def reject_token(token, request, audience):
        raise ValueError(verification_error)

    monkeypatch.setattr(
        auth.httpx,
        "post",
        lambda *args, **kwargs: httpx.Response(
            200,
            request=httpx.Request("POST", args[0]),
            json={"id_token": "invalid-token"},
        ),
    )
    monkeypatch.setattr(oauth_service.id_token, "verify_oauth2_token", reject_token)
    client, state = _client_with_oauth_state()

    response = client.get(
        "/auth/google/callback",
        params={"code": "authorization-code", "state": state},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "auth=error" in response.headers["location"]
    assert auth.SESSION_COOKIE not in client.cookies


@pytest.mark.parametrize("extra", [{"error": "access_denied"}, {}])
def test_google_callback_handles_google_cancellation_after_state_validation(monkeypatch, extra):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    client, state = _client_with_oauth_state()

    response = client.get(
        "/auth/google/callback",
        params={"state": state, **extra},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "auth=error" in response.headers["location"]
    result = parse_qs(urlsplit(response.headers["location"]).query).get("result")
    assert result == (["cancelled"] if extra else None)


@pytest.mark.parametrize(
    "callback",
    [None, "http://localhost:8000/auth/google/callback", "https://other.example.test/auth/google/callback"],
)
def test_google_oauth_requires_explicit_https_redirect_uri_in_production(monkeypatch, callback):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setattr(auth, "IS_PRODUCTION", True)
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://guide.example.test")
    if callback is None:
        monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    else:
        monkeypatch.setenv("GOOGLE_REDIRECT_URI", callback)

    response = TestClient(app).get("/auth/google/url")

    assert response.status_code == 503
    assert "GOOGLE_REDIRECT_URI" in response.json()["error"]


@pytest.mark.parametrize(
    ("frontend", "expected_path"),
    [
        ("https://guide.example.test", ""),
        ("https://guide.example.test/app", "/app"),
        ("https://api.example.test:443", "/app"),
    ],
)
def test_oauth_redirect_honors_frontend_origin_and_app_path(monkeypatch, frontend, expected_path):
    monkeypatch.setenv("FRONTEND_URL", frontend)
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://api.example.test")
    origin = frontend.removesuffix("/app")

    assert auth._oauth_redirect_url("google", success=True) == (
        f"{origin}{expected_path}/index.html?auth=success&provider=google"
    )
    assert auth._oauth_redirect_url("facebook", success=False, result="link_required") == (
        f"{origin}{expected_path}/login.html?auth=error&provider=facebook&result=link_required"
    )


def test_google_legacy_email_login_is_disabled():
    response = TestClient(app).post(
        "/auth/google",
        json={
            "email": "unverified.legacy.user@example.com",
            "name": "Unverified User",
            "google_id": "not-verified",
        },
    )

    assert response.status_code == 410
    with SessionLocal() as db:
        assert db.query(User).filter(
            User.email == "unverified.legacy.user@example.com"
        ).first() is None


def test_google_callback_rejects_wrong_nonce(monkeypatch):
    claims = {"sub": "wrong-nonce", "nonce": "wrong", "email": "nonce@example.com", "email_verified": True}
    exchange = _mock_google_exchange(monkeypatch, claims)
    client, state = _client_with_oauth_state(claims)

    response = client.get("/auth/google/callback", params={"code": "code", "state": state}, follow_redirects=False)

    assert exchange and "auth=error" in response.headers["location"]
    assert auth.SESSION_COOKIE not in client.cookies


def test_google_existing_account_requires_link_and_keeps_password(monkeypatch):
    origin = "http://127.0.0.1:8000"
    client = TestClient(app, base_url=origin)
    email = "link.google@example.com"
    password = "local-test-password"
    registered = client.post("/auth/register", json={"username": "Local Link User", "email": email, "password": password})
    assert registered.status_code == 201
    user_id = registered.json()["id"]
    with SessionLocal() as db:
        original_password = db.get(User, user_id).password

    claims = {"sub": "link-subject", "email": email, "email_verified": True}
    _mock_google_exchange(monkeypatch, claims)
    state = _begin(client, claims)
    collision = client.get("/auth/google/callback", params={"code": "code", "state": state}, follow_redirects=False)
    assert "result=link_required" in collision.headers["location"]
    assert auth.SESSION_COOKIE not in client.cookies
    assert client.post("/auth/google/link").status_code == 401

    signed_in = client.post("/auth/login", json={"email": email, "password": password})
    assert signed_in.status_code == 200
    headers = {"Authorization": "Bearer " + signed_in.json()["access_token"], "Origin": origin}
    claims.pop("nonce")
    state = _begin(client, claims, link=True, headers=headers)
    linked = client.get("/auth/google/callback", params={"code": "link-code", "state": state}, follow_redirects=False)
    assert "result=linked" in linked.headers["location"]
    assert client.get("/auth/me", headers=headers).json()["id"] == user_id

    for provider_email in [email, "changed.google@example.com"]:
        claims.update(email=provider_email)
        claims.pop("nonce")
        state = _begin(client, claims)
        response = client.get("/auth/google/callback", params={"code": "login-code", "state": state}, follow_redirects=False)
        assert "auth=success" in response.headers["location"]
        assert client.get("/auth/me").json()["id"] == user_id

    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user.email == email and user.password == original_password
        assert len(user.oauth_identities) == 1
        assert db.query(User).filter_by(email="changed.google@example.com").first() is None


def test_google_link_accepts_pre_release_bearer_session(monkeypatch):
    origin = "http://127.0.0.1:8000"
    client = TestClient(app, base_url=origin)
    account = {"username": "Existing Bearer User", "email": "bearer.link@example.com", "password": "test-password"}
    registered = client.post("/auth/register", json=account)
    assert registered.status_code == 201
    login = client.post("/auth/login", json={"email": account["email"], "password": account["password"]})
    assert login.status_code == 200
    client.cookies.delete(auth.SESSION_COOKIE)

    claims = {"sub": "existing-bearer-subject", "email": account["email"], "email_verified": True}
    _mock_google_exchange(monkeypatch, claims)
    headers = {"Authorization": "Bearer " + login.json()["access_token"], "Origin": origin}
    state = _begin(client, claims, link=True, headers=headers)
    callback = client.get("/auth/google/callback", params={"state": state, "code": "link-code"}, follow_redirects=False)

    assert callback.status_code == 303
    assert "result=linked" in callback.headers["location"]
    assert client.get("/auth/me").json()["id"] == registered.json()["id"]


def test_google_username_collision_does_not_claim_email_is_already_registered(monkeypatch):
    client = TestClient(app)
    registered = client.post("/auth/register", json={
        "username": "Same_Name_abcdef12",
        "email": "original.username@example.com",
        "password": "local-test-password",
    })
    assert registered.status_code == 201
    monkeypatch.setattr(oauth_service, "uuid4", lambda: SimpleNamespace(hex="abcdef12" * 4))
    claims = {
        "sub": "different-google-account", "email": "different.username@example.com",
        "email_verified": True, "name": "Same Name",
    }
    _mock_google_exchange(monkeypatch, claims)
    state = _begin(client, claims)

    response = client.get("/auth/google/callback", params={"code": "code", "state": state}, follow_redirects=False)

    assert response.status_code == 303
    assert parse_qs(urlsplit(response.headers["location"]).query) == {
        "auth": ["error"], "provider": ["google"],
    }
    assert auth.SESSION_COOKIE not in client.cookies
    with SessionLocal() as db:
        assert db.get(User, registered.json()["id"]).email == "original.username@example.com"
        assert db.query(User).filter_by(email=claims["email"]).first() is None
        assert db.get(OAuthIdentity, ("google", claims["sub"])) is None


def test_google_callback_reuses_identity_committed_between_identity_and_email_lookups(monkeypatch):
    claims = {
        "sub": "google-concurrent-signup",
        "email": "concurrent.google@example.com",
        "email_verified": True,
    }
    _mock_google_exchange(monkeypatch, claims)
    identity_key = ("google", claims["sub"])
    get = Session.get
    winner_ids = []

    def get_with_concurrent_signup(db, entity, ident, **kwargs):
        result = get(db, entity, ident, **kwargs)
        if entity is OAuthIdentity and ident == identity_key and result is None and not winner_ids:
            with SessionLocal() as winner_db:
                winner = User(username="Concurrent Google User", email=claims["email"], password="unused")
                winner_db.add(OAuthIdentity(provider="google", subject=claims["sub"], user=winner))
                winner_db.commit()
                winner_ids.append(winner.id)
        return result

    monkeypatch.setattr(Session, "get", get_with_concurrent_signup)
    client, state = _client_with_oauth_state(claims)
    response = client.get(
        "/auth/google/callback", params={"code": "code", "state": state}, follow_redirects=False,
    )

    assert response.status_code == 303
    assert "auth=success" in response.headers["location"]
    assert client.get("/auth/me").json()["id"] == winner_ids[0]
    with SessionLocal() as db:
        assert db.query(User).filter_by(email=claims["email"]).count() == 1
        assert db.get(OAuthIdentity, identity_key).user_id == winner_ids[0]


def test_google_render_callback_matches_public_origin_with_secure_session(monkeypatch):
    origin = "https://danang-guide.onrender.com"
    callback = origin + "/auth/google/callback"
    monkeypatch.setattr(auth, "IS_PRODUCTION", True)
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", callback)
    monkeypatch.setenv("PUBLIC_ORIGIN", origin)
    claims = {"sub": "google-render-user", "email": "render.google@example.com", "email_verified": True}
    exchange = _mock_google_exchange(monkeypatch, claims)
    client = TestClient(app, base_url=origin)
    start = client.get("/auth/google/url")

    assert start.status_code == 200
    params = parse_qs(urlsplit(start.json()["auth_url"]).query)
    assert params["redirect_uri"] == [callback]
    assert "secure" in start.headers["set-cookie"].lower()
    claims["nonce"] = params["nonce"][0]
    response = client.get(
        "/auth/google/callback", params={"code": "code", "state": params["state"][0]}, follow_redirects=False,
    )

    assert response.status_code == 303
    assert exchange[0][1]["redirect_uri"] == callback
    assert response.headers["location"] == origin + "/app/index.html?auth=success&provider=google"
    assert client.get("/auth/me").json()["email"] == claims["email"]
