import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.routes import auth


@pytest.mark.parametrize(
    ("method", "path", "request_args"),
    [
        ("GET", "/auth/google/url", {}),
        ("GET", "/auth/google/callback", {"params": {"code": "test-code", "state": "test-state"}}),
        ("POST", "/auth/google", {"json": {"credential": "test-id-token"}}),
        ("POST", "/auth/google", {"json": {}}),
    ],
)
def test_google_oauth_is_disabled_even_when_configured(monkeypatch, method, path, request_args):
    def unexpected_auth_work(*args, **kwargs):
        raise AssertionError("Disabled Google OAuth attempted to access the DB, provider, or token issuer")

    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-google-client")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-google-configuration")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://api.example.com/auth/google/callback")
    monkeypatch.setitem(app.dependency_overrides, auth.get_db, unexpected_auth_work)
    monkeypatch.setattr(auth.httpx, "post", unexpected_auth_work)
    monkeypatch.setattr(auth.id_token, "verify_oauth2_token", unexpected_auth_work)
    monkeypatch.setattr(auth, "create_access_token", unexpected_auth_work)

    client = TestClient(app, follow_redirects=False)
    client.cookies.set(auth.STATE_COOKIE, "test-state")
    response = client.request(method, path, **request_args)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "oauth_disabled"
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert "location" not in response.headers
    assert "access_token" not in response.json()
