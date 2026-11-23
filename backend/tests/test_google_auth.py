"""Google sign-in creates an isolated identity and respects existing accounts."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import Base
from app.main import app
from app.schemas.auth import GoogleRegistration, GoogleSignInRequest, RegisterRequest
from app.services import auth_service


class GoogleSignInTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.origin = "http://localhost:5173"
        self.signup = GoogleRegistration(
            business_name="Test Shop", owner_name="Test Owner", terms_accepted=True,
        )

    @patch("app.services.auth_service._google_profile", return_value=("subject-1", "owner@example.com"))
    def test_creates_only_once_and_signs_in_by_google_subject(self, profile):
        with self.assertRaisesRegex(auth_service.AuthError, "accept the Terms"):
            auth_service.sign_in_with_google(self.db, GoogleSignInRequest(code="test"), self.origin)

        first = auth_service.sign_in_with_google(
            self.db, GoogleSignInRequest(code="test", registration=self.signup), self.origin,
        )
        profile.return_value = ("subject-1", "renamed@example.com")
        second = auth_service.sign_in_with_google(
            self.db, GoogleSignInRequest(code="second"), self.origin,
        )
        self.assertTrue(first.new_account)
        self.assertFalse(second.new_account)
        self.assertEqual(first.user.id, second.user.id)
        self.assertEqual(first.user.business_id, second.user.business_id)
        self.assertNotEqual(first.refresh_token, second.refresh_token)

    @patch("app.services.auth_service._google_profile", return_value=("subject-2", "owner@example.com"))
    def test_google_cannot_take_over_existing_password_account(self, profile):
        auth_service.register(self.db, RegisterRequest(
            business_name="Existing shop", owner_name="Owner",
            email="owner@example.com", password="TestPassword@123",
        ))
        with self.assertRaisesRegex(auth_service.AuthError, "already exists"):
            auth_service.sign_in_with_google(
                self.db, GoogleSignInRequest(code="test", registration=self.signup), self.origin,
            )

    def test_endpoint_requires_configuration_and_an_allowed_browser_origin(self):
        client = TestClient(app)
        with patch.object(settings, "GOOGLE_CLIENT_ID", ""), patch.object(settings, "GOOGLE_CLIENT_SECRET", ""):
            self.assertEqual(client.get("/api/v1/auth/google/config").json(), {"client_id": ""})
            self.assertEqual(client.post("/api/v1/auth/google", json={"code": "test"}).status_code, 503)
        with patch.object(settings, "GOOGLE_CLIENT_ID", "client"), patch.object(settings, "GOOGLE_CLIENT_SECRET", "secret"):
            self.assertEqual(client.get("/api/v1/auth/google/config").json(), {"client_id": "client"})
            self.assertEqual(client.post("/api/v1/auth/google", json={"code": "test"}, headers={
                "origin": "https://untrusted.example.com", "x-requested-with": "XmlHttpRequest",
            }).status_code, 403)
            self.assertEqual(client.post("/api/v1/auth/google", json={"code": "test"}, headers={
                "origin": self.origin,
            }).status_code, 403)
