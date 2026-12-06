import os
import urllib.parse
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.main import app
from backend.routes import auth

class TestGoogleAuth(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_google_login_new_user(self):
        claims = {
            "email": "test.google.new@example.com",
            "email_verified": True,
            "name": "Test Google User",
            "picture": "https://example.com/avatar.jpg",
            "sub": "google_123456789",
        }
        with patch("backend.routes.auth.GOOGLE_CLIENT_ID", "test-client-id"), patch(
            "backend.routes.auth.id_token.verify_oauth2_token",
            return_value=claims,
        ):
            response = self.client.post(
                "/auth/google",
                json={"credential": "verified-google-id-token"},
            )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("access_token", data)
        self.assertEqual(data["email"], "test.google.new@example.com")

    def test_google_login_existing_user(self):
        claims = {
            "email": "test.google.new@example.com",
            "email_verified": True,
            "name": "Test Google User Updated",
            "picture": "https://example.com/avatar_new.jpg",
            "sub": "google_123456789",
        }
        with patch("backend.routes.auth.GOOGLE_CLIENT_ID", "test-client-id"), patch(
            "backend.routes.auth.id_token.verify_oauth2_token",
            return_value=claims,
        ):
            response = self.client.post(
                "/auth/google",
                json={"credential": "verified-google-id-token"},
            )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("access_token", data)
        self.assertEqual(data["email"], "test.google.new@example.com")

    def test_google_login_missing_info(self):
        response = self.client.post(
            "/auth/google",
            json={"email": "spoofed@example.com", "name": "Unverified"},
        )
        self.assertEqual(response.status_code, 401)

    def test_google_login_rejects_unverified_email(self):
        claims = {
            "email": "unverified@example.com",
            "email_verified": False,
            "name": "Unverified User",
            "sub": "unverified-google-subject",
        }
        with patch("backend.routes.auth.GOOGLE_CLIENT_ID", "test-client-id"), patch(
            "backend.routes.auth.id_token.verify_oauth2_token",
            return_value=claims,
        ):
            response = self.client.post(
                "/auth/google",
                json={"credential": "unverified-google-id-token"},
            )
        self.assertEqual(response.status_code, 401)

    def test_google_auth_url_uses_production_https_callback(self):
        with patch("backend.routes.auth.GOOGLE_CLIENT_ID", "test-client-id"), patch(
            "backend.routes.auth.GOOGLE_CLIENT_SECRET", "test-client-secret"
        ), patch("backend.routes.auth.IS_PRODUCTION", True), patch.dict(
            os.environ,
            {
                "GOOGLE_REDIRECT_URI": (
                    "https://api.example.com/auth/google/callback"
                )
            },
        ):
            response = self.client.get("/auth/google/url")

        self.assertEqual(response.status_code, 200)
        params = urllib.parse.parse_qs(
            urllib.parse.urlsplit(response.json()["auth_url"]).query
        )
        self.assertEqual(
            params["redirect_uri"],
            ["https://api.example.com/auth/google/callback"],
        )

    def test_google_auth_url_rejects_http_callback_in_production(self):
        with patch("backend.routes.auth.GOOGLE_CLIENT_ID", "test-client-id"), patch(
            "backend.routes.auth.GOOGLE_CLIENT_SECRET", "test-client-secret"
        ), patch("backend.routes.auth.IS_PRODUCTION", True), patch.dict(
            os.environ,
            {"GOOGLE_REDIRECT_URI": "http://localhost:8000/auth/google/callback"},
        ):
            response = self.client.get("/auth/google/url")

        self.assertEqual(response.status_code, 503)

    def test_oauth_redirect_returns_to_separate_frontend_domain(self):
        with patch.dict(
            os.environ,
            {
                "FRONTEND_URL": "https://guide.example",
                "PUBLIC_ORIGIN": "https://api.example.com",
            },
        ):
            target = auth._oauth_redirect_url("google", success=True)

        self.assertEqual(
            target,
            "https://guide.example/index.html?auth=success&provider=google",
        )

if __name__ == "__main__":
    unittest.main()
