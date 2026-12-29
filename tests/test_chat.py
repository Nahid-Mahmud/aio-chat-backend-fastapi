import json
import unittest
import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from app.api.dependencies import get_db
from app.core.ai_models import MAX_IMAGE_DATA_URL_CHARS, MAX_PDF_DATA_URL_CHARS
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.auth import User
from app.models.context import ChatContext
from app.services import chat_service
from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionChunk

from tests.test_contexts import FakeContextSession


def _make_chunk(
    content: str | None = None,
    **extra: object,
) -> ChatCompletionChunk:
    delta: dict[str, object] = {}
    if content is not None:
        delta["content"] = content
    delta.update(extra)
    return ChatCompletionChunk.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "openrouter/free",
            "choices": [{"index": 0, "delta": delta}],
        }
    )


class _FakeAsyncStream:
    def __init__(self, chunks: list[ChatCompletionChunk]) -> None:
        self._chunks = list(chunks)
        self.closed = False

    def __aiter__(self) -> "_FakeAsyncStream":
        self._iter = iter(self._chunks)
        return self

    async def __anext__(self) -> ChatCompletionChunk:
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc

    async def close(self) -> None:
        self.closed = True


class TestChunkToNdjsonLines(unittest.TestCase):
    def test_content_delta(self) -> None:
        lines = chat_service.chunk_to_ndjson_lines(_make_chunk(content="hello"))
        self.assertEqual(
            lines, [json.dumps({"type": "content", "text": "hello"}) + "\n"]
        )

    def test_reasoning_string(self) -> None:
        lines = chat_service.chunk_to_ndjson_lines(_make_chunk(reasoning="think"))
        self.assertEqual(
            lines, [json.dumps({"type": "reasoning", "text": "think"}) + "\n"]
        )

    def test_reasoning_content(self) -> None:
        lines = chat_service.chunk_to_ndjson_lines(
            _make_chunk(reasoning_content="plan")
        )
        self.assertEqual(
            lines, [json.dumps({"type": "reasoning", "text": "plan"}) + "\n"]
        )

    def test_reasoning_details_text_and_summary(self) -> None:
        chunk = _make_chunk(
            reasoning_details=[{"text": "step 1 "}, {"summary": "step 2"}, "skip", {}]
        )
        lines = chat_service.chunk_to_ndjson_lines(chunk)
        self.assertEqual(
            lines,
            [json.dumps({"type": "reasoning", "text": "step 1 step 2"}) + "\n"],
        )

    def test_empty_choices(self) -> None:
        chunk = ChatCompletionChunk.model_validate(
            {
                "id": "chatcmpl-empty",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "openrouter/free",
                "choices": [],
            }
        )
        self.assertEqual(chat_service.chunk_to_ndjson_lines(chunk), [])


class ChatRouteTestCase(unittest.TestCase):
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
            openrouter_api_key="test-openrouter-key",
        )
        app.dependency_overrides[get_db] = self._override_get_db
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

        self.user_a = User(email="alice@example.com", is_active=True, token_version=1)
        self.user_b = User(email="bob@example.com", is_active=True, token_version=1)
        self.db.add(self.user_a)
        self.db.add(self.user_b)
        self.db.commit()

    def _override_get_db(self) -> Generator[FakeContextSession, None, None]:
        try:
            yield self.db
        finally:
            self.db.rollback()

    def _auth_as(self, user: User) -> None:
        token = create_access_token(user.id, user.token_version, self.settings)
        self.client.cookies.clear()
        self.client.cookies.set("access_token", token, path="/")


class TestChatRoute(ChatRouteTestCase):
    def test_requires_authentication(self) -> None:
        self.client.cookies.clear()
        response = self.client.post(
            "/api/v1/chat",
            json={
                "model": "openrouter/free",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        self.assertEqual(response.status_code, 401)

    def test_rejects_unsupported_model_with_400(self) -> None:
        self._auth_as(self.user_a)
        response = self.client.post(
            "/api/v1/chat",
            json={
                "model": "unknown/model",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "Selected model is not supported."})

    def test_rejects_invalid_role_and_assistant_multipart_with_422(self) -> None:
        self._auth_as(self.user_a)
        cases = [
            {
                "model": "openrouter/free",
                "messages": [{"role": "tool", "content": "hi"}],
            },
            {
                "model": "openrouter/free",
                "messages": [
                    {"role": "assistant", "content": [{"type": "text", "text": "hi"}]}
                ],
            },
        ]
        for body in cases:
            with self.subTest(body=body):
                self.assertEqual(
                    self.client.post("/api/v1/chat", json=body).status_code, 422
                )

    def test_rejects_attachment_count_violations_with_400(self) -> None:
        self._auth_as(self.user_a)
        img = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
        pdf = {
            "type": "file",
            "file": {
                "filename": "doc.pdf",
                "file_data": "data:application/pdf;base64,AAAA",
            },
        }
        cases = [
            [{"role": "user", "content": [img] * 5}],
            [
                {"role": "user", "content": [img] * 4},
                {"role": "user", "content": [img] * 4},
                {"role": "user", "content": [img]},
            ],
            [{"role": "user", "content": [pdf, pdf]}],
        ]
        for messages in cases:
            with self.subTest(count=len(messages)):
                resp = self.client.post(
                    "/api/v1/chat",
                    json={"model": "openrouter/free", "messages": messages},
                )
                self.assertEqual(resp.status_code, 400)
                self.assertIn("error", resp.json())

    def test_rejects_total_attachment_payload_over_budget_with_413(self) -> None:
        self._auth_as(self.user_a)
        img_prefix = "data:image/png;base64,"
        pdf_prefix = "data:application/pdf;base64,"
        big_img = {
            "type": "image_url",
            "image_url": {
                "url": img_prefix + "A" * (MAX_IMAGE_DATA_URL_CHARS - len(img_prefix))
            },
        }
        big_pdf = {
            "type": "file",
            "file": {
                "filename": "big.pdf",
                "file_data": pdf_prefix
                + "A" * (MAX_PDF_DATA_URL_CHARS - len(pdf_prefix)),
            },
        }
        resp = self.client.post(
            "/api/v1/chat",
            json={
                "model": "openrouter/free",
                "messages": [{"role": "user", "content": [big_img, big_img, big_pdf]}],
            },
        )
        self.assertEqual(resp.status_code, 413)
        self.assertIn("error", resp.json())

    def test_streams_ndjson_and_closes_resources(self) -> None:
        self._auth_as(self.user_a)
        fake_stream = _FakeAsyncStream(
            [
                _make_chunk(reasoning="thinking..."),
                _make_chunk(content="hello "),
                _make_chunk(content="world"),
            ]
        )
        fake_client = AsyncMock()

        with (
            patch.object(
                chat_service, "create_openrouter_client", return_value=fake_client
            ),
            patch.object(
                chat_service,
                "open_openrouter_stream",
                new=AsyncMock(return_value=fake_stream),
            ),
        ):
            response = self.client.post(
                "/api/v1/chat",
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": "hi"}],
                    "reasoning": {"enabled": True},
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("application/x-ndjson", response.headers["content-type"])
        lines = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(
            lines,
            [
                {"type": "reasoning", "text": "thinking..."},
                {"type": "content", "text": "hello "},
                {"type": "content", "text": "world"},
            ],
        )
        self.assertTrue(fake_stream.closed)
        fake_client.close.assert_awaited_once()

    def test_propagates_upstream_error_status(self) -> None:
        self._auth_as(self.user_a)
        fake_client = AsyncMock()

        with (
            patch.object(
                chat_service, "create_openrouter_client", return_value=fake_client
            ),
            patch.object(
                chat_service,
                "open_openrouter_stream",
                new=AsyncMock(
                    side_effect=chat_service.OpenRouterProxyError("Rate limit", 429)
                ),
            ),
        ):
            response = self.client.post(
                "/api/v1/chat",
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json(), {"error": "Rate limit"})
        fake_client.close.assert_awaited_once()

    def test_context_id_prepends_system_message_and_enforces_ownership(self) -> None:
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=UTC)
        own_ctx = ChatContext(
            user_id=self.user_a.id,
            title="Own",
            content="Be concise.",
            created_at=now,
            updated_at=now,
        )
        other_ctx = ChatContext(
            user_id=self.user_b.id,
            title="Other",
            content="Secret.",
            created_at=now,
            updated_at=now,
        )
        self.db.add(own_ctx)
        self.db.add(other_ctx)
        self.db.commit()

        self._auth_as(self.user_a)
        self.assertEqual(
            self.client.post(
                "/api/v1/chat",
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": "hi"}],
                    "context_id": str(other_ctx.id),
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/chat",
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": "hi"}],
                    "context_id": str(uuid.uuid4()),
                },
            ).status_code,
            404,
        )

        open_mock = AsyncMock(
            return_value=_FakeAsyncStream([_make_chunk(content="ok")])
        )
        fake_client = AsyncMock()
        with (
            patch.object(
                chat_service, "create_openrouter_client", return_value=fake_client
            ),
            patch.object(chat_service, "open_openrouter_stream", new=open_mock),
        ):
            response = self.client.post(
                "/api/v1/chat",
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": "hi"}],
                    "context_id": str(own_ctx.id),
                },
            )

        self.assertEqual(response.status_code, 200)
        sent_messages = open_mock.call_args.kwargs["messages"]
        self.assertEqual(
            sent_messages[0],
            {"role": "system", "content": "Context information: Be concise."},
        )
