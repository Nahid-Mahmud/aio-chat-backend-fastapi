import unittest
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import True_

from app.api.dependencies import get_db
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.auth import User
from app.models.context import ChatContext


def _matches_clause(obj: object, clause: object) -> bool:
    attr_name = clause.left.key
    actual = getattr(obj, attr_name)
    op = clause.operator
    if op is operators.eq:
        return actual == clause.right.value
    if op is operators.is_ and isinstance(clause.right, True_):
        return actual is True
    raise AssertionError(f"Unsupported criterion operator: {op!r}")


class _FakeScalarResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return list(self._rows)


class FakeContextSession:
    """Minimal in-memory SQLAlchemy Session stand-in for ChatContext tests."""

    def __init__(self) -> None:
        self.tables: dict[type, list[object]] = {
            User: [],
            ChatContext: [],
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
            if obj.token_version is None:
                obj.token_version = 1
        if isinstance(obj, ChatContext):
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now

    def commit(self) -> None:
        while self._pending:
            obj = self._pending.pop(0)
            self._apply_defaults(obj)
            rows = self.tables[type(obj)]
            if obj not in rows:
                rows.append(obj)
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
        if isinstance(obj, ChatContext):
            obj.updated_at = datetime.now(UTC)

    def get(self, model: type, pk: uuid.UUID) -> object | None:
        for obj in self.tables[model]:
            if getattr(obj, "id") == pk:  # noqa: B009
                return obj
        return None

    def scalars(self, stmt) -> _FakeScalarResult:
        model = stmt.column_descriptions[0]["entity"]
        criteria = tuple(stmt._where_criteria)
        rows = [
            obj
            for obj in self.tables[model]
            if all(_matches_clause(obj, c) for c in criteria)
        ]
        if model is ChatContext:
            rows.sort(key=lambda c: c.created_at)
        return _FakeScalarResult(rows)


class ContextsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeContextSession()
        self.settings = Settings(
            _env_file=None,
            environment="development",
            debug=True,
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
            jwt_secret_key="test-jwt-secret-key-for-unit-tests-only",
            jwt_algorithm="HS256",
            access_token_expire_minutes=15,
            refresh_token_expire_days=30,
            google_client_id="test-google-client-id.apps.googleusercontent.com",
        )
        app.dependency_overrides[get_db] = self._override_get_db
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

        base_time = datetime(2026, 12, 28, 12, 0, 0, tzinfo=UTC)
        self.user_a = User(email="alice@example.com", is_active=True, token_version=1)
        self.user_b = User(email="bob@example.com", is_active=True, token_version=1)
        self.db.add(self.user_a)
        self.db.add(self.user_b)
        self.db.commit()
        self.base_time = base_time

    def _override_get_db(self) -> Generator[FakeContextSession, None, None]:
        try:
            yield self.db
        finally:
            self.db.rollback()

    def _auth_as(self, user: User) -> None:
        token = create_access_token(user.id, user.token_version, self.settings)
        self.client.cookies.clear()
        self.client.cookies.set("access_token", token, path="/")

    def _seed_context(
        self,
        user: User,
        title: str,
        content: str = "System prompt",
        *,
        offset_seconds: int = 10,
    ) -> ChatContext:
        ts = self.base_time + timedelta(seconds=offset_seconds)
        ctx = ChatContext(
            user_id=user.id,
            title=title,
            content=content,
            created_at=ts,
            updated_at=ts,
        )
        self.db.add(ctx)
        self.db.commit()
        return ctx


class TestContextsAuth(ContextsTestCase):
    def test_all_endpoints_require_authentication(self) -> None:
        self.client.cookies.clear()
        sample_id = uuid.uuid4()
        cases = [
            ("GET", "/api/v1/contexts", None),
            ("GET", f"/api/v1/contexts/{sample_id}", None),
            ("POST", "/api/v1/contexts", {"title": "T", "content": "C"}),
            ("PATCH", f"/api/v1/contexts/{sample_id}", {"title": "T"}),
            ("DELETE", f"/api/v1/contexts/{sample_id}", None),
        ]
        for method, path, body in cases:
            with self.subTest(method=method, path=path):
                response = self.client.request(method, path, json=body)
                self.assertEqual(response.status_code, 401)


class TestListAndGetContexts(ContextsTestCase):
    def test_list_returns_only_current_users_contexts_ordered_by_created_at(self) -> None:
        second = self._seed_context(self.user_a, "Second", offset_seconds=20)
        first = self._seed_context(self.user_a, "First", offset_seconds=10)
        self._seed_context(self.user_b, "Other User", offset_seconds=5)

        self._auth_as(self.user_a)
        response = self.client.get("/api/v1/contexts")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(
            [item["id"] for item in data],
            [str(first.id), str(second.id)],
        )

    def test_get_context_returns_own_context(self) -> None:
        own = self._seed_context(self.user_a, "My Context", "Be concise.")
        self._auth_as(self.user_a)

        own_resp = self.client.get(f"/api/v1/contexts/{own.id}")
        self.assertEqual(own_resp.status_code, 200)
        self.assertEqual(own_resp.json()["content"], "Be concise.")

    def test_get_context_rejects_other_users_unknown_and_invalid_id(self) -> None:
        other = self._seed_context(self.user_b, "Private")
        self._auth_as(self.user_a)

        self.assertEqual(
            self.client.get(f"/api/v1/contexts/{other.id}").status_code, 404
        )
        self.assertEqual(
            self.client.get(f"/api/v1/contexts/{uuid.uuid4()}").status_code, 404
        )
        self.assertEqual(self.client.get("/api/v1/contexts/not-a-uuid").status_code, 422)


class TestCreateContext(ContextsTestCase):
    def test_create_trims_fields(self) -> None:
        self._auth_as(self.user_a)
        response = self.client.post(
            "/api/v1/contexts",
            json={
                "title": "  Code Review  ",
                "content": "  Focus on bugs and clarity.  ",
            },
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        uuid.UUID(body["id"])
        self.assertEqual(body["title"], "Code Review")
        self.assertEqual(body["content"], "Focus on bugs and clarity.")
        self.assertNotIn("is_builtin", body)
        self.assertIn("created_at", body)
        self.assertIn("updated_at", body)

    def test_create_rejects_empty_whitespace_and_overlong_fields(self) -> None:
        self._auth_as(self.user_a)
        cases = [
            {"title": "", "content": "Valid"},
            {"title": "   ", "content": "Valid"},
            {"title": "Valid", "content": ""},
            {"title": "Valid", "content": "   "},
            {"title": "x" * 201, "content": "Valid"},
            {"title": "Valid", "content": "y" * 10001},
        ]
        for payload in cases:
            with self.subTest(title_len=len(payload["title"]), content_len=len(payload["content"])):
                response = self.client.post("/api/v1/contexts", json=payload)
                self.assertEqual(response.status_code, 422)


class TestUpdateAndDeleteContext(ContextsTestCase):
    def test_patch_updates_only_supplied_fields(self) -> None:
        ctx = self._seed_context(self.user_a, "Original", "Original content")
        self._auth_as(self.user_a)

        resp_title = self.client.patch(
            f"/api/v1/contexts/{ctx.id}", json={"title": "  Renamed  "}
        )
        self.assertEqual(resp_title.status_code, 200)
        self.assertEqual(resp_title.json()["title"], "Renamed")
        self.assertEqual(resp_title.json()["content"], "Original content")

        resp_content = self.client.patch(
            f"/api/v1/contexts/{ctx.id}", json={"content": "  Updated content  "}
        )
        self.assertEqual(resp_content.status_code, 200)
        self.assertEqual(resp_content.json()["title"], "Renamed")
        self.assertEqual(resp_content.json()["content"], "Updated content")

    def test_patch_rejects_empty_body_and_other_users_context(self) -> None:
        other = self._seed_context(self.user_b, "Private")
        own = self._seed_context(self.user_a, "Mine")
        self._auth_as(self.user_a)

        self.assertEqual(
            self.client.patch(f"/api/v1/contexts/{own.id}", json={}).status_code, 422
        )
        self.assertEqual(
            self.client.patch(
                f"/api/v1/contexts/{other.id}", json={"title": "Hacked"}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/v1/contexts/{uuid.uuid4()}", json={"title": "Missing"}
            ).status_code,
            404,
        )

    def test_delete_own_context_and_protect_other_users(self) -> None:
        own = self._seed_context(self.user_a, "Mine")
        other = self._seed_context(self.user_b, "Private")
        self._auth_as(self.user_a)

        self.assertEqual(
            self.client.delete(f"/api/v1/contexts/{other.id}").status_code, 404
        )
        self.assertEqual(
            self.client.delete(f"/api/v1/contexts/{uuid.uuid4()}").status_code, 404
        )

        deleted = self.client.delete(f"/api/v1/contexts/{own.id}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(
            self.client.get(f"/api/v1/contexts/{own.id}").status_code, 404
        )
