import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.routes import auth


@pytest.mark.parametrize(
    ("method", "path", "request_args"),
    [
        ("GET", "/auth/facebook/url", {}),
        ("GET", "/auth/facebook/callback", {"params": {"code": "test-code", "state": "test-state"}}),
        (
            "POST",
            "/auth/facebook",
            {"json": {"email": "test-member@example.com", "name": "Test Member"}},
        ),
        (
            "POST",
            "/auth/facebook",
            {"json": {"facebook_id": "test-provider-id", "name": "Test Member"}},
        ),
        ("POST", "/auth/facebook", {"json": {}}),
    ],
)
def test_facebook_oauth_is_disabled_even_when_configured(monkeypatch, method, path, request_args):
    def unexpected_auth_work(*args, **kwargs):
        raise AssertionError("Disabled Facebook OAuth attempted to access the DB, provider, or token issuer")

    monkeypatch.setenv("FACEBOOK_APP_ID", "test-facebook-app")
    monkeypatch.setenv("FACEBOOK_APP_SECRET", "test-facebook-configuration")
    monkeypatch.setenv("FACEBOOK_REDIRECT_URI", "https://api.example.com/auth/facebook/callback")
    monkeypatch.setitem(app.dependency_overrides, auth.get_db, unexpected_auth_work)
    monkeypatch.setattr(auth.httpx, "post", unexpected_auth_work)
    monkeypatch.setattr(auth, "create_access_token", unexpected_auth_work)

    client = TestClient(app, follow_redirects=False)
    client.cookies.set(auth.FACEBOOK_STATE_COOKIE, "test-state")
    response = client.request(method, path, **request_args)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "oauth_disabled"
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert "location" not in response.headers
    assert "access_token" not in response.json()
