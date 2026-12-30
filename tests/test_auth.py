import hashlib
import unittest
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient
from sqlalchemy.sql import operators

from app.api.dependencies import get_db
from app.core.config import Settings, get_settings
from app.core.security import decode_access_token, verify_password
from app.main import app
from app.models.auth import AuthIdentity, RefreshToken, User


def _extract_cookies(response) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for header in response.headers.get_list("set-cookie"):
        name_value = header.split(";", 1)[0]
        name, value = name_value.split("=", 1)
        cookies[name] = value
    return cookies


def _cookie_headers_by_name(response) -> dict[str, str]:
    headers: dict[str, str] = {}
    for header in response.headers.get_list("set-cookie"):
        name = header.split("=", 1)[0]
        headers[name] = header
    return headers


def _parse_cookie_attributes(header: str) -> dict[str, str | bool]:
    parts = [part.strip() for part in header.split(";")[1:]]
    attrs: dict[str, str | bool] = {}
    for part in parts:
        if "=" in part:
            key, value = part.split("=", 1)
            attrs[key.lower()] = value
        elif part:
            attrs[part.lower()] = True
    return attrs


def _matches(obj: object, criteria: tuple) -> bool:
    for criterion in criteria:
        attr_name = criterion.left.key
        actual = getattr(obj, attr_name)
        op = criterion.operator
        if op is operators.eq:
            if actual != criterion.right.value:
                return False
        elif op is operators.is_:
            if actual is not getattr(criterion.right, "value", None):
                return False
        else:
            raise AssertionError(f"Unsupported criterion operator: {op!r}")
    return True


class FakeSession:
    """Minimal in-memory SQLAlchemy Session stand-in with rollback on close."""

    def __init__(self) -> None:
        self.tables: dict[type, list[object]] = {
            User: [],
            AuthIdentity: [],
            RefreshToken: [],
        }
        self._pending: list[object] = []
        self._flushed_uncommitted: list[object] = []

    def add(self, obj: object) -> None:
        self._pending.append(obj)

    def _apply_defaults(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()
        if isinstance(obj, User):
            if obj.email_verified is None:
                obj.email_verified = False
            if obj.is_active is None:
                obj.is_active = True
            if obj.role is None:
                obj.role = "user"
            if obj.token_version is None:
                obj.token_version = 1

    def flush(self) -> None:
        while self._pending:
            obj = self._pending.pop(0)
            self._apply_defaults(obj)
            rows = self.tables[type(obj)]
            if obj not in rows:
                rows.append(obj)
                self._flushed_uncommitted.append(obj)

    def commit(self) -> None:
        self.flush()
        self._flushed_uncommitted.clear()

    def rollback(self) -> None:
        self._pending.clear()
        while self._flushed_uncommitted:
            obj = self._flushed_uncommitted.pop()
            rows = self.tables[type(obj)]
            if obj in rows:
                rows.remove(obj)

    def refresh(self, obj: object) -> None:
        self._apply_defaults(obj)

    def get(self, model: type, pk: uuid.UUID) -> object | None:
        for obj in self.tables[model]:
            if getattr(obj, "id") == pk:  # noqa: B009
                return obj
        return None

    def scalar(self, stmt):
        model = stmt.column_descriptions[0]["entity"]
        criteria = tuple(stmt._where_criteria)
        for obj in self.tables[model]:
            if _matches(obj, criteria):
                return obj
        return None

    def execute(self, stmt) -> None:
        model = stmt.entity_description["entity"]
        criteria = tuple(stmt._where_criteria)
        values = {
            col.key: val.value if hasattr(val, "value") else val
            for col, val in stmt._values.items()
        }
        for obj in self.tables[model]:
            if _matches(obj, criteria):
                for key, val in values.items():
                    setattr(obj, key, val)


def _frozen_datetime(fixed_now: datetime) -> type:
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fixed_now.replace(tzinfo=None)
            return fixed_now.astimezone(tz)

    return FrozenDateTime


class AuthTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeSession()
        self.settings = self._make_settings()
        app.dependency_overrides[get_db] = self._override_get_db
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def _override_get_db(self) -> Generator[FakeSession, None, None]:
        try:
            yield self.db
        finally:
            self.db.rollback()

    def _make_settings(self, **overrides: object) -> Settings:
        base: dict[str, object] = {
            "environment": "development",
            "debug": True,
            "database_url": "postgresql+psycopg://u:p@localhost:5432/db",
            "jwt_secret_key": "test-jwt-secret-key-for-unit-tests-only",
            "jwt_algorithm": "HS256",
            "access_token_expire_minutes": 15,
            "refresh_token_expire_days": 30,
            "google_client_id": "test-google-client-id.apps.googleusercontent.com",
        }
        base.update(overrides)
        return Settings(_env_file=None, **base)

    def _register(
        self,
        email: str = "me@example.com",
        password: str = "secret123",
        full_name: str | None = "Me",
    ):
        return self.client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password, "full_name": full_name},
        )

    def _login(
        self,
        email: str = "me@example.com",
        password: str = "secret123",
    ):
        return self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )

    def _set_cookie(self, name: str, value: str, path: str = "/") -> None:
        self.client.cookies.clear()
        self.client.cookies.set(name, value, path=path)

    def _counts(self) -> tuple[int, int, int]:
        return (
            len(self.db.tables[User]),
            len(self.db.tables[AuthIdentity]),
            len(self.db.tables[RefreshToken]),
        )

    def _assert_no_set_cookies(self, response) -> None:
        self.assertEqual(response.headers.get_list("set-cookie"), [])

    def _assert_auth_cookies(self, response, *, secure: bool) -> dict[str, str]:
        by_name = _cookie_headers_by_name(response)
        self.assertEqual(set(by_name.keys()), {"access_token", "refresh_token"})

        access_attrs = _parse_cookie_attributes(by_name["access_token"])
        self.assertIs(access_attrs.get("httponly"), True)
        self.assertEqual(access_attrs.get("path"), "/")
        self.assertEqual(str(access_attrs.get("samesite")).lower(), "lax")
        self.assertEqual(
            access_attrs.get("max-age"),
            str(self.settings.access_token_expire_minutes * 60),
        )
        self.assertEqual(bool(access_attrs.get("secure")), secure)

        refresh_attrs = _parse_cookie_attributes(by_name["refresh_token"])
        self.assertIs(refresh_attrs.get("httponly"), True)
        self.assertEqual(refresh_attrs.get("path"), "/")
        self.assertEqual(str(refresh_attrs.get("samesite")).lower(), "lax")
        self.assertEqual(
            refresh_attrs.get("max-age"),
            str(self.settings.refresh_token_expire_days * 86400),
        )
        self.assertEqual(bool(refresh_attrs.get("secure")), secure)

        return _extract_cookies(response)

    def _assert_cleared_cookies(self, response, *, secure: bool) -> None:
        by_name = _cookie_headers_by_name(response)
        self.assertEqual(set(by_name.keys()), {"access_token", "refresh_token"})

        for name, expected_path in (
            ("access_token", "/"),
            ("refresh_token", "/"),
        ):
            attrs = _parse_cookie_attributes(by_name[name])
            self.assertEqual(attrs.get("max-age"), "0")
            self.assertEqual(attrs.get("path"), expected_path)
            self.assertEqual(str(attrs.get("samesite")).lower(), "lax")
            self.assertEqual(bool(attrs.get("secure")), secure)


class TestAuthCookies(AuthTestCase):
    def test_sets_non_secure_cookies_in_development(self) -> None:
        response = self._register()
        self.assertEqual(response.status_code, 201)
        self._assert_auth_cookies(response, secure=False)

    def test_sets_secure_cookies_in_production_without_debug(self) -> None:
        self.settings = self._make_settings(environment="production", debug=False)
        response = self._register()
        self.assertEqual(response.status_code, 201)
        self._assert_auth_cookies(response, secure=True)

    def test_disables_secure_cookie_in_production_when_debug_is_enabled(self) -> None:
        self.settings = self._make_settings(environment="production", debug=True)
        response = self._register()
        self.assertEqual(response.status_code, 201)
        self._assert_auth_cookies(response, secure=False)

    def test_clears_cookies_with_secure_flag_in_production(self) -> None:
        self.settings = self._make_settings(environment="production", debug=False)
        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/logout")
        self.assertEqual(response.status_code, 204)
        self._assert_cleared_cookies(response, secure=True)


class TestRegisterRoute(AuthTestCase):
    def test_register_creates_user_hashed_password_and_refresh_token(self) -> None:
        fixed_now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)
        with patch("app.services.auth_service.datetime", _frozen_datetime(fixed_now)):
            response = self._register(
                email="Me@Example.com",
                password="strong-password-123",
                full_name="Test User",
            )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["email"], "me@example.com")
        self.assertEqual(body["full_name"], "Test User")
        self.assertIsNone(body["avatar_url"])
        self.assertFalse(body["email_verified"])
        self.assertTrue(body["is_active"])
        self.assertNotIn("access_token", body)
        self.assertNotIn("refresh_token", body)

        cookies = self._assert_auth_cookies(response, secure=False)
        payload = decode_access_token(cookies["access_token"], self.settings)
        self.assertEqual(payload["sub"], body["id"])
        self.assertEqual(payload["ver"], 1)

        self.assertEqual(self._counts(), (1, 1, 1))
        identity = self.db.tables[AuthIdentity][0]
        self.assertEqual(identity.provider, "email")
        self.assertEqual(identity.provider_user_id, "me@example.com")
        self.assertNotEqual(identity.password_hash, "strong-password-123")
        self.assertTrue(verify_password("strong-password-123", identity.password_hash))

        stored_token = self.db.tables[RefreshToken][0]
        expected_hash = hashlib.sha256(
            cookies["refresh_token"].encode("utf-8")
        ).hexdigest()
        self.assertEqual(stored_token.token_hash, expected_hash)
        self.assertEqual(
            stored_token.expires_at,
            fixed_now + timedelta(days=self.settings.refresh_token_expire_days),
        )
        self.assertIsNone(stored_token.revoked_at)

    def test_register_rejects_duplicate_email_case_insensitively_without_mutation(
        self,
    ) -> None:
        first = self._register(email="Me@Example.com", password="original-password")
        self.assertEqual(first.status_code, 201)
        counts_before = self._counts()

        duplicate = self._register(email="ME@example.com", password="new-password")

        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["detail"], "Email already registered")
        self._assert_no_set_cookies(duplicate)
        self.assertEqual(self._counts(), counts_before)
        self.assertEqual(
            self._login(
                email="me@example.com", password="original-password"
            ).status_code,
            200,
        )

    def test_register_accepts_password_length_boundaries(self) -> None:
        for idx, password in enumerate(("a" * 8, "b" * 128)):
            with self.subTest(length=len(password)):
                response = self._register(
                    email=f"user{idx}@example.com", password=password
                )
                self.assertEqual(response.status_code, 201)

    def test_register_rejects_invalid_payload_boundaries(self) -> None:
        cases = [
            {"email": "a@example.com", "password": "a" * 7},
            {"email": "a@example.com", "password": "a" * 129},
            {"email": "not-an-email", "password": "valid-password"},
            {
                "email": "a@example.com",
                "password": "valid-password",
                "full_name": "x" * 201,
            },
        ]
        for payload in cases:
            with self.subTest(
                payload_keys=sorted(payload.keys()), pw_len=len(payload["password"])
            ):
                response = self.client.post("/api/v1/auth/register", json=payload)
                self.assertEqual(response.status_code, 422)
                self._assert_no_set_cookies(response)
                self.assertEqual(self._counts(), (0, 0, 0))


class TestLoginRoute(AuthTestCase):
    def test_login_normalizes_email_and_issues_valid_tokens(self) -> None:
        self._register(email="alice@example.com", password="correct-password")
        user = self.db.tables[User][0]

        response = self._login(email="ALICE@example.com", password="correct-password")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["email"], "alice@example.com")
        cookies = self._assert_auth_cookies(response, secure=False)
        payload = decode_access_token(cookies["access_token"], self.settings)
        self.assertEqual(payload["sub"], str(user.id))
        self.assertEqual(len(self.db.tables[RefreshToken]), 2)
        expected_hash = hashlib.sha256(
            cookies["refresh_token"].encode("utf-8")
        ).hexdigest()
        self.assertEqual(self.db.tables[RefreshToken][1].token_hash, expected_hash)

    def test_login_rejects_wrong_password_without_issuing_session(self) -> None:
        self._register(email="alice@example.com", password="correct-password")
        counts_before = self._counts()

        response = self._login(email="alice@example.com", password="wrong-password")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid email or password")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    def test_login_rejects_unknown_email_with_generic_error(self) -> None:
        response = self._login(email="nobody@example.com", password="correct-password")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid email or password")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), (0, 0, 0))

    def test_login_rejects_email_identity_without_password_hash(self) -> None:
        user = User(email="nopass@example.com", email_verified=True)
        self.db.add(user)
        self.db.flush()
        self.db.add(
            AuthIdentity(
                user_id=user.id,
                provider="email",
                provider_user_id="nopass@example.com",
                password_hash=None,
            )
        )
        self.db.commit()
        counts_before = self._counts()

        response = self._login(email="nopass@example.com", password="any-password")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid email or password")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    def test_login_rejects_inactive_user_without_issuing_session(self) -> None:
        self._register(email="alice@example.com", password="correct-password")
        self.db.tables[User][0].is_active = False
        counts_before = self._counts()

        response = self._login(email="alice@example.com", password="correct-password")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid email or password")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    def test_login_rejects_orphaned_email_identity(self) -> None:
        self._register(email="alice@example.com", password="correct-password")
        self.db.tables[User].clear()
        counts_before = self._counts()

        response = self._login(email="alice@example.com", password="correct-password")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid email or password")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    def test_login_rejects_empty_password(self) -> None:
        response = self._login(email="alice@example.com", password="")
        self.assertEqual(response.status_code, 422)
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), (0, 0, 0))


class TestReadMeAndAccessToken(AuthTestCase):
    def _encode(
        self,
        payload: dict,
        *,
        secret: str | None = None,
        alg: str | None = None,
    ) -> str:
        return jwt.encode(
            payload,
            self.settings.jwt_secret_key if secret is None else secret,
            algorithm=self.settings.jwt_algorithm if alg is None else alg,
        )

    def test_me_returns_current_user_with_valid_access_cookie(self) -> None:
        reg = self._register(email="me@example.com", full_name="Me User")
        cookies = _extract_cookies(reg)
        user = self.db.tables[User][0]

        self._set_cookie("access_token", cookies["access_token"])
        response = self.client.get("/api/v1/auth/me")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "id": str(user.id),
                "email": "me@example.com",
                "full_name": "Me User",
                "avatar_url": None,
                "email_verified": False,
                "is_active": True,
                "role": "user",
            },
        )

    def test_me_rejects_missing_access_cookie(self) -> None:
        self.client.cookies.clear()
        response = self.client.get("/api/v1/auth/me")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")

    def test_me_rejects_tampered_or_wrong_secret_tokens(self) -> None:
        self._register()
        user = self.db.tables[User][0]
        valid_claims = {
            "sub": str(user.id),
            "ver": user.token_version,
            "type": "access",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=15),
        }
        bad_tokens = [
            ("garbage", "tampered.jwt.value"),
            (
                "wrong_secret",
                self._encode(
                    valid_claims, secret="wrong-jwt-secret-key-for-unit-tests-only"
                ),
            ),
            ("alg_none", jwt.encode(valid_claims, "", algorithm="none")),
        ]
        for label, token in bad_tokens:
            with self.subTest(case=label):
                self._set_cookie("access_token", token)
                response = self.client.get("/api/v1/auth/me")
                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json()["detail"], "Could not validate credentials"
                )

    def test_me_rejects_expired_access_token(self) -> None:
        self._register()
        user = self.db.tables[User][0]
        expired_token = self._encode(
            {
                "sub": str(user.id),
                "ver": user.token_version,
                "type": "access",
                "iat": datetime.now(UTC) - timedelta(hours=2),
                "exp": datetime.now(UTC) - timedelta(hours=1),
            }
        )

        self._set_cookie("access_token", expired_token)
        response = self.client.get("/api/v1/auth/me")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")

    def test_me_rejects_wrong_type_or_invalid_claims(self) -> None:
        self._register()
        user = self.db.tables[User][0]
        exp = datetime.now(UTC) + timedelta(minutes=15)
        invalid_claims = [
            (
                "wrong_type",
                {"sub": str(user.id), "ver": 1, "type": "refresh", "exp": exp},
            ),
            ("missing_type", {"sub": str(user.id), "ver": 1, "exp": exp}),
            ("missing_ver", {"sub": str(user.id), "type": "access", "exp": exp}),
            (
                "string_ver",
                {"sub": str(user.id), "ver": "1", "type": "access", "exp": exp},
            ),
            (
                "invalid_uuid_sub",
                {"sub": "not-a-uuid", "ver": 1, "type": "access", "exp": exp},
            ),
        ]
        for label, claims in invalid_claims:
            with self.subTest(case=label):
                self._set_cookie("access_token", self._encode(claims))
                response = self.client.get("/api/v1/auth/me")
                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json()["detail"], "Could not validate credentials"
                )

    def test_me_rejects_stale_token_version(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        self.db.tables[User][0].token_version += 1

        self._set_cookie("access_token", cookies["access_token"])
        response = self.client.get("/api/v1/auth/me")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")

    def test_me_rejects_inactive_user(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        self.db.tables[User][0].is_active = False

        self._set_cookie("access_token", cookies["access_token"])
        response = self.client.get("/api/v1/auth/me")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")

    def test_me_rejects_deleted_user(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        self.db.tables[User].clear()

        self._set_cookie("access_token", cookies["access_token"])
        response = self.client.get("/api/v1/auth/me")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")


class TestRefreshRoute(AuthTestCase):
    def test_refresh_rotates_token_and_issues_usable_access_cookie(self) -> None:
        reg = self._register()
        old_cookies = _extract_cookies(reg)
        old_row = self.db.tables[RefreshToken][0]

        self._set_cookie(
            "refresh_token", old_cookies["refresh_token"], path="/api/v1/auth"
        )
        refreshed = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(refreshed.status_code, 204)
        new_cookies = self._assert_auth_cookies(refreshed, secure=False)
        self.assertNotEqual(new_cookies["refresh_token"], old_cookies["refresh_token"])
        self.assertIsNotNone(old_row.revoked_at)
        self.assertEqual(len(self.db.tables[RefreshToken]), 2)
        self.assertIsNone(self.db.tables[RefreshToken][1].revoked_at)

        self._set_cookie("access_token", new_cookies["access_token"])
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)

    def test_refresh_rejects_missing_cookie(self) -> None:
        self._register()
        counts_before = self._counts()

        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Missing refresh token")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    def test_refresh_rejects_unknown_token(self) -> None:
        self._register()
        counts_before = self._counts()

        self._set_cookie("refresh_token", "unknown-refresh-token", path="/api/v1/auth")
        response = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid refresh token")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)
        self.assertIsNone(self.db.tables[RefreshToken][0].revoked_at)

    def test_refresh_rejects_reused_token_without_affecting_active_token(self) -> None:
        reg = self._register()
        old_cookies = _extract_cookies(reg)

        self._set_cookie(
            "refresh_token", old_cookies["refresh_token"], path="/api/v1/auth"
        )
        first_refresh = self.client.post("/api/v1/auth/refresh")
        self.assertEqual(first_refresh.status_code, 204)
        new_cookies = _extract_cookies(first_refresh)
        counts_after_rotation = self._counts()

        self._set_cookie(
            "refresh_token", old_cookies["refresh_token"], path="/api/v1/auth"
        )
        reused = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(reused.status_code, 401)
        self.assertEqual(reused.json()["detail"], "Invalid refresh token")
        self._assert_no_set_cookies(reused)
        self.assertEqual(self._counts(), counts_after_rotation)

        self._set_cookie(
            "refresh_token", new_cookies["refresh_token"], path="/api/v1/auth"
        )
        self.assertEqual(self.client.post("/api/v1/auth/refresh").status_code, 204)

    def test_refresh_rejects_expired_token_without_revoking_or_minting(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        token_row = self.db.tables[RefreshToken][0]
        fixed_now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)
        token_row.expires_at = fixed_now - timedelta(microseconds=1)
        counts_before = self._counts()

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        with patch("app.services.auth_service.datetime", _frozen_datetime(fixed_now)):
            response = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid refresh token")
        self._assert_no_set_cookies(response)
        self.assertIsNone(token_row.revoked_at)
        self.assertEqual(self._counts(), counts_before)

    def test_refresh_accepts_token_at_exact_expiry_boundary(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        token_row = self.db.tables[RefreshToken][0]
        fixed_now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)
        token_row.expires_at = fixed_now

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        with patch("app.services.auth_service.datetime", _frozen_datetime(fixed_now)):
            response = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(response.status_code, 204)
        self.assertEqual(token_row.revoked_at, fixed_now)

    def test_refresh_rejects_inactive_user_without_revoking_token(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        self.db.tables[User][0].is_active = False
        token_row = self.db.tables[RefreshToken][0]
        counts_before = self._counts()

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        response = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid refresh token")
        self._assert_no_set_cookies(response)
        self.assertIsNone(token_row.revoked_at)
        self.assertEqual(self._counts(), counts_before)

    def test_refresh_rejects_orphaned_refresh_token(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        self.db.tables[User].clear()
        token_row = self.db.tables[RefreshToken][0]
        counts_before = self._counts()

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        response = self.client.post("/api/v1/auth/refresh")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid refresh token")
        self._assert_no_set_cookies(response)
        self.assertIsNone(token_row.revoked_at)
        self.assertEqual(self._counts(), counts_before)


class TestLogoutRoutes(AuthTestCase):
    def test_logout_revokes_refresh_token_and_clears_cookies(self) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        response = self.client.post("/api/v1/auth/logout")

        self.assertEqual(response.status_code, 204)
        self._assert_cleared_cookies(response, secure=False)
        self.assertIsNotNone(self.db.tables[RefreshToken][0].revoked_at)

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        self.assertEqual(self.client.post("/api/v1/auth/refresh").status_code, 401)

    def test_logout_without_cookie_is_idempotent_and_clears_cookies(self) -> None:
        self._register()

        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/logout")

        self.assertEqual(response.status_code, 204)
        self._assert_cleared_cookies(response, secure=False)
        self.assertIsNone(self.db.tables[RefreshToken][0].revoked_at)

    def test_logout_with_unknown_token_returns_204_without_affecting_others(
        self,
    ) -> None:
        self._register()

        self._set_cookie("refresh_token", "nonexistent-token", path="/api/v1/auth")
        response = self.client.post("/api/v1/auth/logout")

        self.assertEqual(response.status_code, 204)
        self._assert_cleared_cookies(response, secure=False)
        self.assertIsNone(self.db.tables[RefreshToken][0].revoked_at)

    def test_logout_with_already_revoked_token_preserves_original_revoked_at(
        self,
    ) -> None:
        reg = self._register()
        cookies = _extract_cookies(reg)
        original_revoked_at = datetime(2026, 12, 27, 8, 30, 0, tzinfo=UTC)
        self.db.tables[RefreshToken][0].revoked_at = original_revoked_at

        self._set_cookie("refresh_token", cookies["refresh_token"], path="/api/v1/auth")
        response = self.client.post("/api/v1/auth/logout")

        self.assertEqual(response.status_code, 204)
        self._assert_cleared_cookies(response, secure=False)
        self.assertEqual(
            self.db.tables[RefreshToken][0].revoked_at, original_revoked_at
        )

    def test_logout_all_invalidates_all_sessions_for_current_user_only(self) -> None:
        alice_session_1 = _extract_cookies(self._register(email="alice@example.com"))
        alice_session_2 = _extract_cookies(self._login(email="alice@example.com"))
        bob_session = _extract_cookies(self._register(email="bob@example.com"))

        alice_user = next(
            u for u in self.db.tables[User] if u.email == "alice@example.com"
        )
        bob_user = next(u for u in self.db.tables[User] if u.email == "bob@example.com")
        alice_tokens = [
            t for t in self.db.tables[RefreshToken] if t.user_id == alice_user.id
        ]
        bob_token = next(
            t for t in self.db.tables[RefreshToken] if t.user_id == bob_user.id
        )

        self._set_cookie("access_token", alice_session_1["access_token"])
        response = self.client.post("/api/v1/auth/logout-all")

        self.assertEqual(response.status_code, 204)
        self._assert_cleared_cookies(response, secure=False)
        self.assertEqual(alice_user.token_version, 2)
        self.assertEqual(bob_user.token_version, 1)
        self.assertTrue(all(t.revoked_at is not None for t in alice_tokens))
        self.assertIsNone(bob_token.revoked_at)

        for session in (alice_session_1, alice_session_2):
            self._set_cookie("access_token", session["access_token"])
            self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
            self._set_cookie(
                "refresh_token", session["refresh_token"], path="/api/v1/auth"
            )
            self.assertEqual(self.client.post("/api/v1/auth/refresh").status_code, 401)

        self._set_cookie("access_token", bob_session["access_token"])
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)
        self._set_cookie(
            "refresh_token", bob_session["refresh_token"], path="/api/v1/auth"
        )
        self.assertEqual(self.client.post("/api/v1/auth/refresh").status_code, 204)

    def test_logout_all_requires_valid_access_cookie(self) -> None:
        self._register()
        user = self.db.tables[User][0]
        token_row = self.db.tables[RefreshToken][0]

        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/logout-all")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")
        self._assert_no_set_cookies(response)
        self.assertEqual(user.token_version, 1)
        self.assertIsNone(token_row.revoked_at)

    def test_logout_all_rejects_inactive_user_without_mutating_tokens(self) -> None:
        cookies = _extract_cookies(self._register())
        user = self.db.tables[User][0]
        token_row = self.db.tables[RefreshToken][0]
        user.is_active = False

        self._set_cookie("access_token", cookies["access_token"])
        response = self.client.post("/api/v1/auth/logout-all")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Could not validate credentials")
        self._assert_no_set_cookies(response)
        self.assertEqual(user.token_version, 1)
        self.assertIsNone(token_row.revoked_at)


class TestGoogleLoginRoute(AuthTestCase):
    def _google_login(self, id_token: str = "valid-google-id-token"):
        return self.client.post("/api/v1/auth/google", json={"id_token": id_token})

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_creates_new_user_and_sets_auth_cookies(
        self, mock_verify
    ) -> None:
        mock_verify.return_value = {
            "sub": "google-sub-123",
            "email": "  GoogleUser@Example.com  ",
            "email_verified": True,
            "name": "Google User",
            "picture": "https://example.com/avatar.png",
        }

        response = self._google_login("fake-google-id-token")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["email"], "googleuser@example.com")
        self.assertEqual(body["full_name"], "Google User")
        self.assertEqual(body["avatar_url"], "https://example.com/avatar.png")
        self.assertTrue(body["email_verified"])
        self.assertTrue(body["is_active"])

        cookies = self._assert_auth_cookies(response, secure=False)
        payload = decode_access_token(cookies["access_token"], self.settings)
        self.assertEqual(payload["sub"], body["id"])

        mock_verify.assert_called_once()
        self.assertEqual(mock_verify.call_args.args[0], "fake-google-id-token")
        self.assertEqual(mock_verify.call_args.args[2], self.settings.google_client_id)

        self.assertEqual(self._counts(), (1, 1, 1))
        identity = self.db.tables[AuthIdentity][0]
        self.assertEqual(identity.provider, "google")
        self.assertEqual(identity.provider_user_id, "google-sub-123")
        expected_hash = hashlib.sha256(
            cookies["refresh_token"].encode("utf-8")
        ).hexdigest()
        self.assertEqual(self.db.tables[RefreshToken][0].token_hash, expected_hash)

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_reuses_identity_when_google_email_changes(
        self, mock_verify
    ) -> None:
        mock_verify.return_value = {
            "sub": "google-sub-123",
            "email": "first@example.com",
            "email_verified": True,
        }
        first = self._google_login()
        self.assertEqual(first.status_code, 200)

        mock_verify.return_value = {
            "sub": "google-sub-123",
            "email": "renamed@example.com",
            "email_verified": True,
        }
        second = self._google_login()

        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["id"], first.json()["id"])
        self.assertEqual(second.json()["email"], "first@example.com")
        self.assertEqual(self._counts(), (1, 1, 2))

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_links_existing_verified_email_account(
        self, mock_verify
    ) -> None:
        self._register(email="verified@example.com", password="original-password")
        user = self.db.tables[User][0]
        user.email_verified = True
        mock_verify.return_value = {
            "sub": "google-sub-verified",
            "email": "VERIFIED@example.com",
            "email_verified": True,
        }

        response = self._google_login()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], str(user.id))
        self.assertEqual(self._counts(), (1, 2, 2))
        providers = {i.provider for i in self.db.tables[AuthIdentity]}
        self.assertEqual(providers, {"email", "google"})
        self.assertEqual(
            self._login(
                email="verified@example.com", password="original-password"
            ).status_code,
            200,
        )

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_unverified_local_account_without_linking(
        self, mock_verify
    ) -> None:
        self._register(email="unverified@example.com")
        counts_before = self._counts()
        mock_verify.return_value = {
            "sub": "google-sub-unverified",
            "email": "unverified@example.com",
            "email_verified": True,
        }

        response = self._google_login()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["detail"],
            "Verify your email before linking a Google account",
        )
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)
        self.assertEqual(self.db.tables[AuthIdentity][0].provider, "email")

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_invalid_token_without_side_effects(
        self, mock_verify
    ) -> None:
        mock_verify.side_effect = ValueError("Wrong audience")

        response = self._google_login("bad-token")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid Google token")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), (0, 0, 0))

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_unverified_or_non_boolean_email_verified(
        self, mock_verify
    ) -> None:
        for value in (False, None, "true", 1):
            with self.subTest(email_verified=value):
                claims = {"sub": "google-sub-1", "email": "user@example.com"}
                if value is not None:
                    claims["email_verified"] = value
                mock_verify.return_value = claims

                response = self._google_login()

                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json()["detail"], "Google email is not verified"
                )
                self._assert_no_set_cookies(response)
                self.assertEqual(self._counts(), (0, 0, 0))

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_invalid_email_or_sub_claims(
        self, mock_verify
    ) -> None:
        invalid_claims = [
            ("missing_email", {"email_verified": True, "sub": "sub-1"}),
            (
                "blank_email",
                {"email_verified": True, "sub": "sub-1", "email": "   "},
            ),
            (
                "non_str_email",
                {"email_verified": True, "sub": "sub-1", "email": 123},
            ),
            ("missing_sub", {"email_verified": True, "email": "u@example.com"}),
            (
                "empty_sub",
                {"email_verified": True, "sub": "", "email": "u@example.com"},
            ),
            (
                "non_str_sub",
                {"email_verified": True, "sub": 123, "email": "u@example.com"},
            ),
        ]
        for label, claims in invalid_claims:
            with self.subTest(case=label):
                mock_verify.return_value = claims

                response = self._google_login()

                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["detail"], "Invalid Google token")
                self._assert_no_set_cookies(response)
                self.assertEqual(self._counts(), (0, 0, 0))

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_inactive_linked_user_without_issuing_session(
        self, mock_verify
    ) -> None:
        mock_verify.return_value = {
            "sub": "google-sub-inactive",
            "email": "inactive@example.com",
            "email_verified": True,
        }
        self.assertEqual(self._google_login().status_code, 200)
        self.db.tables[User][0].is_active = False
        counts_before = self._counts()

        response = self._google_login()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Account is inactive")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_inactive_verified_email_without_persisting_link(
        self, mock_verify
    ) -> None:
        self._register(email="inactive-verified@example.com")
        user = self.db.tables[User][0]
        user.email_verified = True
        user.is_active = False
        counts_before = self._counts()
        mock_verify.return_value = {
            "sub": "google-sub-inactive-link",
            "email": "inactive-verified@example.com",
            "email_verified": True,
        }

        response = self._google_login()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Account is inactive")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)
        self.assertEqual(self.db.tables[AuthIdentity][0].provider, "email")

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_orphaned_google_identity(self, mock_verify) -> None:
        mock_verify.return_value = {
            "sub": "google-sub-orphan",
            "email": "orphan@example.com",
            "email_verified": True,
        }
        self.assertEqual(self._google_login().status_code, 200)
        self.db.tables[User].clear()
        counts_before = self._counts()

        response = self._google_login()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid Google account")
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), counts_before)

    @patch("app.services.auth_service.google_id_token.verify_oauth2_token")
    def test_google_login_rejects_empty_id_token(self, mock_verify) -> None:
        response = self._google_login("")

        self.assertEqual(response.status_code, 422)
        mock_verify.assert_not_called()
        self._assert_no_set_cookies(response)
        self.assertEqual(self._counts(), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
