import asyncio
import importlib
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.main as app_main
from app.api.dependencies import get_db
from app.core.config import Settings, get_settings
from app.core.middleware import (
    BASE_SECURITY_HEADERS,
    HSTS_HEADER_NAME,
    HSTS_HEADER_VALUE,
    SecurityHeadersMiddleware,
)
from app.main import app


class TestMainRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_root(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "success": True,
                "status_code": 200,
                "data": {"message": "Welcome to AIO Chat Backend!"},
                "meta_data": None,
            },
        )

    def test_health(self) -> None:
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_db_health(self) -> None:
        mock_session = MagicMock()
        app.dependency_overrides[get_db] = lambda: mock_session
        try:
            response = self.client.get("/api/v1/health/db")
        finally:
            app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        mock_session.execute.assert_called_once()


class TestCors(unittest.TestCase):
    def _make_settings(self, **overrides: object) -> Settings:
        base: dict[str, object] = {
            "database_url": "postgresql+psycopg://u:p@localhost:5432/db",
            "jwt_secret_key": "test-secret",
            "google_client_id": "test-google-client-id",
        }
        base.update(overrides)
        return Settings(_env_file=None, **base)

    def test_cors_origins_parsing(self) -> None:
        self.assertEqual(self._make_settings().cors_origins, [])
        self.assertEqual(self._make_settings(cors_origins="").cors_origins, [])
        self.assertEqual(
            self._make_settings(
                cors_origins="http://localhost:3000/, https://app.example.com"
            ).cors_origins,
            ["http://localhost:3000", "https://app.example.com"],
        )
        self.assertEqual(
            self._make_settings(
                cors_origins='["http://localhost:3000", "https://app.example.com/"]'
            ).cors_origins,
            ["http://localhost:3000", "https://app.example.com"],
        )

    def test_cors_origins_env_comma_separated(self) -> None:
        with patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql+psycopg://u:p@localhost:5432/db",
                "JWT_SECRET_KEY": "test-secret",
                "GOOGLE_CLIENT_ID": "test-google-client-id",
                "CORS_ORIGINS": "http://localhost:3000,http://localhost:5173/",
            },
            clear=False,
        ):
            settings = Settings(_env_file=None)
        self.assertEqual(
            settings.cors_origins,
            ["http://localhost:3000", "http://localhost:5173"],
        )

    def test_cors_origins_rejects_wildcard(self) -> None:
        for bad in ("*", '["*"]', ["https://app.example.com", "*"]):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self._make_settings(cors_origins=bad)

    def test_cors_middleware_registered(self) -> None:
        cors_entries = [m for m in app.user_middleware if m.cls is CORSMiddleware]
        self.assertEqual(len(cors_entries), 1)
        self.assertTrue(cors_entries[0].kwargs["allow_credentials"])
        self.assertEqual(
            cors_entries[0].kwargs["allow_origins"], get_settings().cors_origins
        )

    def test_cors_preflight_and_headers(self) -> None:
        allowed = "http://localhost:3000"
        disallowed = "https://evil.example"
        try:
            with patch.dict(os.environ, {"CORS_ORIGINS": allowed}, clear=False):
                get_settings.cache_clear()
                reloaded = importlib.reload(app_main)
                client = TestClient(reloaded.app)

                preflight_ok = client.options(
                    "/api/v1/auth/login",
                    headers={
                        "Origin": allowed,
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )
                self.assertEqual(preflight_ok.status_code, 200)
                self.assertEqual(
                    preflight_ok.headers.get("access-control-allow-origin"), allowed
                )
                self.assertEqual(
                    preflight_ok.headers.get("access-control-allow-credentials"), "true"
                )

                get_ok = client.get("/api/v1/health", headers={"Origin": allowed})
                self.assertEqual(get_ok.status_code, 200)
                self.assertEqual(
                    get_ok.headers.get("access-control-allow-origin"), allowed
                )
                self.assertEqual(
                    get_ok.headers.get("access-control-allow-credentials"), "true"
                )

                preflight_bad = client.options(
                    "/api/v1/auth/login",
                    headers={
                        "Origin": disallowed,
                        "Access-Control-Request-Method": "POST",
                    },
                )
                self.assertEqual(preflight_bad.status_code, 400)
                self.assertIsNone(
                    preflight_bad.headers.get("access-control-allow-origin")
                )

                get_bad = client.get("/api/v1/health", headers={"Origin": disallowed})
                self.assertEqual(get_bad.status_code, 200)
                self.assertIsNone(get_bad.headers.get("access-control-allow-origin"))
        finally:
            get_settings.cache_clear()
            importlib.reload(app_main)


class TestSecurityHeaders(unittest.TestCase):
    def _assert_base_headers(self, headers: object) -> None:
        for name, expected in BASE_SECURITY_HEADERS.items():
            self.assertEqual(headers.get(name.lower()), expected)

    def test_security_headers_middleware_outermost(self) -> None:
        classes = [m.cls for m in app.user_middleware]
        self.assertIn(SecurityHeadersMiddleware, classes)
        self.assertIn(CORSMiddleware, classes)
        # Starlette inserts each added middleware at index 0, so the outermost sits first.
        self.assertLess(
            classes.index(SecurityHeadersMiddleware),
            classes.index(CORSMiddleware),
        )

    def test_headers_applied_in_production_and_preflight(self) -> None:
        try:
            with patch.dict(
                os.environ,
                {"ENVIRONMENT": "production", "CORS_ORIGINS": "http://localhost:3000"},
                clear=False,
            ):
                get_settings.cache_clear()
                reloaded = importlib.reload(app_main)
                client = TestClient(reloaded.app)

                for path, expected_status in (
                    ("/", 200),
                    ("/api/v1/health", 200),
                    ("/does-not-exist", 404),
                ):
                    with self.subTest(path=path):
                        response = client.get(path)
                        self.assertEqual(response.status_code, expected_status)
                        self._assert_base_headers(response.headers)
                        self.assertEqual(
                            response.headers.get(HSTS_HEADER_NAME.lower()),
                            HSTS_HEADER_VALUE,
                        )

                preflight_bad = client.options(
                    "/api/v1/auth/login",
                    headers={
                        "Origin": "https://evil.example",
                        "Access-Control-Request-Method": "POST",
                    },
                )
                self.assertEqual(preflight_bad.status_code, 400)
                self._assert_base_headers(preflight_bad.headers)
                self.assertEqual(
                    preflight_bad.headers.get(HSTS_HEADER_NAME.lower()),
                    HSTS_HEADER_VALUE,
                )
        finally:
            get_settings.cache_clear()
            importlib.reload(app_main)

    def test_hsts_disabled_outside_production(self) -> None:
        try:
            with patch.dict(os.environ, {"ENVIRONMENT": "development"}, clear=False):
                get_settings.cache_clear()
                reloaded = importlib.reload(app_main)
                client = TestClient(reloaded.app)

                response = client.get("/api/v1/health")
                self.assertEqual(response.status_code, 200)
                self._assert_base_headers(response.headers)
                self.assertIsNone(response.headers.get(HSTS_HEADER_NAME.lower()))
        finally:
            get_settings.cache_clear()
            importlib.reload(app_main)

    def test_existing_header_not_overwritten(self) -> None:
        sent_messages: list[dict[str, object]] = []

        async def inner_app(scope: object, receive: object, send: object) -> None:
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"x-frame-options", b"SAMEORIGIN")],
                }
            )
            await send({"type": "http.response.body", "body": b""})

        async def fake_receive() -> dict[str, object]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def fake_send(message: dict[str, object]) -> None:
            sent_messages.append(message)

        middleware = SecurityHeadersMiddleware(inner_app, enable_hsts=False)
        asyncio.run(middleware({"type": "http"}, fake_receive, fake_send))

        start_headers = dict(sent_messages[0]["headers"])
        self.assertEqual(start_headers[b"x-frame-options"], b"SAMEORIGIN")
        self.assertEqual(start_headers[b"x-content-type-options"], b"nosniff")

    def test_non_http_scope_passthrough(self) -> None:
        seen_send: list[object] = []

        async def inner_app(scope: object, receive: object, send: object) -> None:
            seen_send.append(send)

        async def fake_receive() -> dict[str, object]:
            return {"type": "lifespan.startup"}

        async def fake_send(message: dict[str, object]) -> None:
            pass

        middleware = SecurityHeadersMiddleware(inner_app, enable_hsts=True)
        asyncio.run(middleware({"type": "lifespan"}, fake_receive, fake_send))

        self.assertIs(seen_send[0], fake_send)


class TestApiDocsVisibility(unittest.TestCase):
    def test_docs_enabled_in_development(self) -> None:
        try:
            with patch.dict(os.environ, {"ENVIRONMENT": "development"}, clear=False):
                get_settings.cache_clear()
                reloaded = importlib.reload(app_main)
                client = TestClient(reloaded.app)

                for path in ("/docs", "/redoc", "/openapi.json"):
                    with self.subTest(path=path):
                        response = client.get(path)
                        self.assertEqual(response.status_code, 200)
        finally:
            get_settings.cache_clear()
            importlib.reload(app_main)

    def test_docs_disabled_in_production(self) -> None:
        try:
            with patch.dict(os.environ, {"ENVIRONMENT": "production"}, clear=False):
                get_settings.cache_clear()
                reloaded = importlib.reload(app_main)
                client = TestClient(reloaded.app)

                for path in ("/docs", "/redoc", "/openapi.json"):
                    with self.subTest(path=path):
                        response = client.get(path)
                        self.assertEqual(response.status_code, 404)
        finally:
            get_settings.cache_clear()
            importlib.reload(app_main)


class TestStartup(unittest.TestCase):
    def test_model_is_loaded_before_the_first_request(self) -> None:
        with patch.object(app_main, "get_embedding_model") as load_model:
            with TestClient(app_main.app):
                load_model.assert_called_once_with()

    def test_api_starts_when_the_model_cannot_load(self) -> None:
        with (
            patch.object(app_main, "get_embedding_model", side_effect=OSError("offline")),
            self.assertLogs("app.main", level="ERROR"),
            TestClient(app_main.app) as client,
        ):
            self.assertEqual(client.get("/").status_code, 200)
