import unittest
from collections.abc import Generator

from app.api.dependencies import get_current_admin, get_db
from app.core.config import Settings, get_settings
from app.core.security import verify_password
from app.main import app
from app.models.auth import AuthIdentity, User
from app.scripts.seed_admin import seed_admin
from fastapi import HTTPException
from fastapi.testclient import TestClient

from tests.test_auth import FakeSession

TEST_SETTINGS = Settings(
    jwt_secret_key="test-secret-key-at-least-32-bytes-long",
    access_token_expire_minutes=15,
    refresh_token_expire_days=30,
    google_client_id="test-google-client-id",
    environment="development",
)


class TestAdminRole(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeSession()

        def override_get_db() -> Generator[FakeSession, None, None]:
            try:
                yield self.db
            finally:
                self.db.rollback()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_settings] = lambda: TEST_SETTINGS
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

    def test_register_defaults_to_user_role_and_ignores_role_field(self) -> None:
        response = self.client.post(
            "/api/v1/auth/register",
            json={
                "email": "alice@example.com",
                "password": "password123",
                "full_name": "Alice",
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["role"], "user")

        access_token = response.cookies.get("access_token")
        self.assertIsNotNone(access_token)
        me_response = self.client.get(
            "/api/v1/auth/me", cookies={"access_token": access_token}
        )
        self.assertEqual(me_response.status_code, 200)
        self.assertEqual(me_response.json()["role"], "user")

    def test_me_returns_admin_role_for_admin_user(self) -> None:
        seed_admin(
            self.db,
            email="admin@example.com",
            password="adminpassword123",
            full_name="Site Admin",
        )
        login_response = self.client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "adminpassword123"},
        )
        self.assertEqual(login_response.status_code, 200)
        self.assertEqual(login_response.json()["role"], "admin")

        access_token = login_response.cookies.get("access_token")
        self.assertIsNotNone(access_token)
        me_response = self.client.get(
            "/api/v1/auth/me", cookies={"access_token": access_token}
        )
        self.assertEqual(me_response.status_code, 200)
        self.assertEqual(me_response.json()["role"], "admin")

    def test_get_current_admin_allows_admin_and_rejects_user(self) -> None:
        regular_user = User(email="user@example.com", role="user", is_active=True)
        admin_user = User(email="admin@example.com", role="admin", is_active=True)

        self.assertIs(get_current_admin(admin_user), admin_user)

        with self.assertRaises(HTTPException) as ctx:
            get_current_admin(regular_user)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, "Admin access required")

    def test_seed_admin_creates_and_promotes_idempotently(self) -> None:
        user, created = seed_admin(
            self.db,
            email="  Boss@Example.com  ",
            password="initialpassword123",
            full_name="Boss",
        )
        self.assertTrue(created)
        self.assertEqual(user.email, "boss@example.com")
        self.assertEqual(user.role, "admin")
        self.assertTrue(user.email_verified)
        self.assertTrue(user.is_active)
        identity = self.db.tables[AuthIdentity][0]
        self.assertTrue(verify_password("initialpassword123", identity.password_hash))

        # Re-run without password: promotes/keeps admin and preserves password hash.
        user.role = "user"
        user.is_active = False
        user_again, created_again = seed_admin(self.db, email="boss@example.com")
        self.assertFalse(created_again)
        self.assertEqual(user_again.id, user.id)
        self.assertEqual(user_again.role, "admin")
        self.assertTrue(user_again.is_active)
        self.assertTrue(verify_password("initialpassword123", identity.password_hash))

        # Re-run with new password: updates password hash.
        seed_admin(
            self.db,
            email="boss@example.com",
            password="updatedpassword456",
        )
        self.assertTrue(verify_password("updatedpassword456", identity.password_hash))

    def test_seed_admin_rejects_short_password(self) -> None:
        with self.assertRaises(ValueError):
            seed_admin(self.db, email="newadmin@example.com", password="short")

        seed_admin(
            self.db,
            email="existing@example.com",
            password="validpassword123",
        )
        with self.assertRaises(ValueError):
            seed_admin(self.db, email="existing@example.com", password="short")


if __name__ == "__main__":
    unittest.main()
