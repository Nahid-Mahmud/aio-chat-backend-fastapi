import unittest
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

from app.api.dependencies import get_db
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.auth import AuthIdentity, RefreshToken, User
from app.models.feature_flag import FeatureFlag
from app.schemas.admin import AdminUserUpdate
from app.services import admin_service
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BooleanClauseList
from sqlalchemy.sql.functions import Function


def _matches_clause(obj: object, clause: object) -> bool:
    if isinstance(clause, BooleanClauseList) and clause.operator is operators.or_:
        return any(_matches_clause(obj, sub) for sub in clause.clauses)

    attr_name = clause.left.key
    actual = getattr(obj, attr_name)
    op = clause.operator
    right_val = getattr(clause.right, "value", None)

    if op is operators.eq:
        return actual == right_val
    if op is operators.is_:
        right_cls = type(clause.right).__name__
        if right_cls == "False_":
            expected = False
        elif right_cls == "True_":
            expected = True
        else:
            expected = right_val
        return actual is expected
    if op is operators.ilike_op:
        if actual is None:
            return False
        needle = str(right_val).strip("%").lower()
        return needle in str(actual).lower()
    raise AssertionError(f"Unsupported criterion operator: {op!r}")


class _FakeScalarResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def all(self) -> list[object]:
        return list(self._rows)


class FakeAdminSession:
    """In-memory SQLAlchemy Session stand-in for admin and feature flag tests."""

    def __init__(self) -> None:
        self.tables: dict[type, list[object]] = {
            User: [],
            AuthIdentity: [],
            RefreshToken: [],
            FeatureFlag: [],
        }
        self._pending: list[object] = []
        self._deleted: list[object] = []

    def add(self, obj: object) -> None:
        self._pending.append(obj)

    def delete(self, obj: object) -> None:
        self._deleted.append(obj)

    def _apply_defaults(self, obj: object) -> None:
        now = datetime.now(UTC)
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
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now
        if isinstance(obj, FeatureFlag):
            if obj.enabled is None:
                obj.enabled = False
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now

    def flush(self) -> None:
        while self._pending:
            obj = self._pending.pop(0)
            self._apply_defaults(obj)
            rows = self.tables[type(obj)]
            if obj not in rows:
                rows.append(obj)

    def commit(self) -> None:
        self.flush()
        while self._deleted:
            obj = self._deleted.pop(0)
            rows = self.tables[type(obj)]
            if obj in rows:
                rows.remove(obj)

    def rollback(self) -> None:
        self._pending.clear()
        self._deleted.clear()

    def refresh(self, obj: object) -> None:
        self._apply_defaults(obj)
        if isinstance(obj, (User, FeatureFlag)):
            obj.updated_at = datetime.now(UTC)

    def get(self, model: type, pk: uuid.UUID) -> object | None:
        for obj in self.tables[model]:
            if getattr(obj, "id") == pk:  # noqa: B009
                return obj
        return None

    def _filter_rows(self, model: type, stmt) -> list[object]:
        criteria = tuple(stmt._where_criteria)
        return [
            obj
            for obj in self.tables[model]
            if all(_matches_clause(obj, c) for c in criteria)
        ]

    def scalar(self, stmt):
        expr = stmt.selected_columns[0]
        if isinstance(expr, Function) and expr.name == "count":
            model = expr.clauses.clauses[0].table
            entity = next(m for m in self.tables if m.__table__ is model)
            return len(self._filter_rows(entity, stmt))
        model = stmt.column_descriptions[0]["entity"]
        rows = self._filter_rows(model, stmt)
        return rows[0] if rows else None

    def scalars(self, stmt) -> _FakeScalarResult:
        model = stmt.column_descriptions[0]["entity"]
        rows = self._filter_rows(model, stmt)
        if model is User:
            rows.sort(key=lambda u: u.created_at, reverse=True)
        elif model is FeatureFlag:
            rows.sort(key=lambda f: f.key)

        offset = getattr(stmt, "_offset_clause", None)
        limit = getattr(stmt, "_limit_clause", None)
        start = offset.value if offset is not None else 0
        if limit is not None:
            rows = rows[start : start + limit.value]
        elif start:
            rows = rows[start:]
        return _FakeScalarResult(rows)

    def execute(self, stmt) -> None:
        table_name = stmt.table.name
        model = next(m for m in self.tables if m.__table__.name == table_name)
        values = {col.key: val.value for col, val in stmt._values.items()}
        for obj in self._filter_rows(model, stmt):
            for key, val in values.items():
                setattr(obj, key, val)


class AdminTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeAdminSession()
        self.settings = Settings(
            _env_file=None,
            environment="development",
            debug=True,
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
            jwt_secret_key="test-jwt-secret-key-for-unit-tests-only",
            jwt_algorithm="HS256",
            access_token_expire_minutes=15,
            refresh_token_expire_days=30,
            google_client_id="test-google-client-id",
        )

        def override_get_db() -> Generator[FakeAdminSession, None, None]:
            try:
                yield self.db
            finally:
                self.db.rollback()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.client = TestClient(app)

        base = datetime(2026, 1, 1, tzinfo=UTC)
        self.admin = User(
            email="admin@example.com",
            full_name="Site Admin",
            role="admin",
            is_active=True,
            token_version=1,
            created_at=base + timedelta(days=3),
            updated_at=base + timedelta(days=3),
        )
        self.user_a = User(
            email="alice@example.com",
            full_name="Alice Smith",
            role="user",
            is_active=True,
            token_version=1,
            created_at=base + timedelta(days=2),
            updated_at=base + timedelta(days=2),
        )
        self.user_b = User(
            email="bob@example.com",
            full_name="Bob Jones",
            role="user",
            is_active=False,
            token_version=1,
            created_at=base + timedelta(days=1),
            updated_at=base + timedelta(days=1),
        )
        self.db.add(self.admin)
        self.db.add(self.user_a)
        self.db.add(self.user_b)
        self.db.commit()

    def tearDown(self) -> None:
        self.client.cookies.clear()
        app.dependency_overrides.clear()

    def _auth_as(self, user: User) -> None:
        token = create_access_token(user.id, user.token_version, self.settings)
        self.client.cookies.clear()
        self.client.cookies.set("access_token", token)


class TestAdminAuth(AdminTestCase):
    def _assert_admin_endpoints_status(self, expected_status: int) -> None:
        uid = uuid.uuid4()
        for method, path in [
            ("GET", "/api/v1/admin/users"),
            ("PATCH", f"/api/v1/admin/users/{uid}"),
            ("GET", "/api/v1/admin/flags"),
            ("POST", "/api/v1/admin/flags"),
            ("PATCH", f"/api/v1/admin/flags/{uid}"),
            ("DELETE", f"/api/v1/admin/flags/{uid}"),
        ]:
            response = self.client.request(method, path, json={})
            self.assertEqual(response.status_code, expected_status, f"{method} {path}")

    def test_unauthenticated_returns_401_on_admin_endpoints(self) -> None:
        self._assert_admin_endpoints_status(401)

    def test_non_admin_returns_403_on_admin_endpoints(self) -> None:
        self._auth_as(self.user_a)
        self._assert_admin_endpoints_status(403)


class TestAdminUsers(AdminTestCase):
    def test_list_search_filter_and_paginate_users(self) -> None:
        self._auth_as(self.admin)

        all_res = self.client.get("/api/v1/admin/users")
        self.assertEqual(all_res.status_code, 200)
        body = all_res.json()
        self.assertEqual(body["total"], 3)
        self.assertEqual(
            [u["email"] for u in body["items"]],
            ["admin@example.com", "alice@example.com", "bob@example.com"],
        )

        search_res = self.client.get("/api/v1/admin/users?search=SMITH")
        self.assertEqual(search_res.json()["total"], 1)
        self.assertEqual(search_res.json()["items"][0]["email"], "alice@example.com")

        role_res = self.client.get("/api/v1/admin/users?role=admin")
        self.assertEqual(role_res.json()["total"], 1)
        self.assertEqual(role_res.json()["items"][0]["email"], "admin@example.com")

        active_res = self.client.get("/api/v1/admin/users?is_active=false")
        self.assertEqual(active_res.json()["total"], 1)
        self.assertEqual(active_res.json()["items"][0]["email"], "bob@example.com")

        page_res = self.client.get("/api/v1/admin/users?page=2&page_size=2")
        self.assertEqual(page_res.json()["total"], 3)
        self.assertEqual(
            [u["email"] for u in page_res.json()["items"]],
            ["bob@example.com"],
        )

    def test_cannot_deactivate_or_demote_self(self) -> None:
        self._auth_as(self.admin)

        deact = self.client.patch(
            f"/api/v1/admin/users/{self.admin.id}", json={"is_active": False}
        )
        self.assertEqual(deact.status_code, 400)
        self.assertTrue(self.admin.is_active)

        demote = self.client.patch(
            f"/api/v1/admin/users/{self.admin.id}", json={"role": "user"}
        )
        self.assertEqual(demote.status_code, 400)
        self.assertEqual(self.admin.role, "admin")

    def test_cannot_demote_or_deactivate_last_active_admin(self) -> None:
        other_actor = User(email="system@example.com", role="admin", is_active=False)
        self.db.add(other_actor)
        self.db.commit()

        with self.assertRaises(HTTPException) as demote_ctx:
            admin_service.update_user(
                self.db, other_actor, self.admin.id, AdminUserUpdate(role="user")
            )
        self.assertEqual(demote_ctx.exception.status_code, 400)
        self.assertEqual(self.admin.role, "admin")

        with self.assertRaises(HTTPException) as deact_ctx:
            admin_service.update_user(
                self.db, other_actor, self.admin.id, AdminUserUpdate(is_active=False)
            )
        self.assertEqual(deact_ctx.exception.status_code, 400)
        self.assertTrue(self.admin.is_active)

    def test_rejects_null_for_non_nullable_user_fields(self) -> None:
        self._auth_as(self.admin)
        for payload in ({"is_active": None}, {"role": None}):
            res = self.client.patch(
                f"/api/v1/admin/users/{self.user_a.id}", json=payload
            )
            self.assertEqual(res.status_code, 422)

    def test_deactivating_user_increments_token_version_and_revokes_tokens(
        self,
    ) -> None:
        self._auth_as(self.admin)
        active_token = RefreshToken(
            user_id=self.user_a.id,
            token_hash="a" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
        other_token = RefreshToken(
            user_id=self.admin.id,
            token_hash="b" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
        self.db.add(active_token)
        self.db.add(other_token)
        self.db.commit()

        res = self.client.patch(
            f"/api/v1/admin/users/{self.user_a.id}", json={"is_active": False}
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["is_active"])
        self.assertEqual(self.user_a.token_version, 2)
        self.assertIsNotNone(active_token.revoked_at)
        self.assertIsNone(other_token.revoked_at)


class TestAdminFlags(AdminTestCase):
    def test_flag_lifecycle_and_public_map(self) -> None:
        self._auth_as(self.admin)

        create_res = self.client.post(
            "/api/v1/admin/flags",
            json={
                "key": "  New_Chat_UI  ",
                "name": "New Chat UI",
                "description": "Beta toggle",
                "enabled": True,
            },
        )
        self.assertEqual(create_res.status_code, 201)
        flag = create_res.json()
        self.assertEqual(flag["key"], "new_chat_ui")
        self.assertTrue(flag["enabled"])

        dup_res = self.client.post(
            "/api/v1/admin/flags",
            json={"key": "new_chat_ui", "name": "Duplicate"},
        )
        self.assertEqual(dup_res.status_code, 409)

        bad_key_res = self.client.post(
            "/api/v1/admin/flags",
            json={"key": "bad key!", "name": "Invalid"},
        )
        self.assertEqual(bad_key_res.status_code, 422)

        map_res = self.client.get("/api/v1/flags")
        self.assertEqual(map_res.status_code, 200)
        self.assertEqual(map_res.json(), {"new_chat_ui": True})

        patch_res = self.client.patch(
            f"/api/v1/admin/flags/{flag['id']}",
            json={"enabled": False, "description": None},
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertFalse(patch_res.json()["enabled"])
        self.assertIsNone(patch_res.json()["description"])

        null_res = self.client.patch(
            f"/api/v1/admin/flags/{flag['id']}",
            json={"enabled": None},
        )
        self.assertEqual(null_res.status_code, 422)

        self.assertEqual(
            self.client.get("/api/v1/flags").json(), {"new_chat_ui": False}
        )

        del_res = self.client.delete(f"/api/v1/admin/flags/{flag['id']}")
        self.assertEqual(del_res.status_code, 204)
        self.assertEqual(self.client.get("/api/v1/flags").json(), {})

        missing_del = self.client.delete(f"/api/v1/admin/flags/{flag['id']}")
        self.assertEqual(missing_del.status_code, 404)


if __name__ == "__main__":
    unittest.main()
