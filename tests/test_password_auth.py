from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.database import get_db
from backend.main import app
from backend.models.user import User


def test_password_registration_login_and_profile_with_oauth_enabled(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    User.__table__.create(engine)

    def test_database():
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, test_database)
    email = "test-member@example.com"
    password = f"test-{uuid4().hex}"
    origin = "http://127.0.0.1:8000"
    client = TestClient(app, base_url=origin)

    try:
        registration = client.post(
            "/auth/register",
            json={"username": "test-member", "email": email, "password": password},
        )
        assert registration.status_code == 201
        assert "password" not in registration.json()
        assert client.post(
            "/auth/login",
            json={"email": email, "password": f"{password}-wrong"},
        ).status_code == 401

        login = client.post("/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        assert login.json()["token_type"] == "bearer"

        profile = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
        assert profile.status_code == 200
        assert profile.json()["email"] == email
        assert profile.json()["id"] == registration.json()["id"]
        assert client.get("/auth/me").json()["id"] == registration.json()["id"]
        assert client.post("/auth/logout", headers={"Origin": origin}).status_code == 204
        assert client.get("/auth/me").status_code == 401
    finally:
        client.close()
        engine.dispose()


@pytest.mark.parametrize("name", ["login", "register"])
def test_auth_pages_keep_password_form_and_oauth_options(name):
    response = TestClient(app).get(f"/app/{name}.html")
    assert response.status_code == 200
    assert f'data-type="{name}"' in response.text
    assert 'id="email"' in response.text
    assert 'id="password"' in response.text
    assert 'data-oauth-provider="google"' in response.text
    assert 'data-oauth-provider="facebook"' in response.text
    assert "startSocialLogin" not in response.text
