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
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    self._make_settings(cors_origins=bad)

    def test_cors_middleware_registered(self) -> None:
        cors_entries = [m for m in app.user_middleware if m.cls is CORSMiddleware]
        self.assertEqual(len(cors_entries), 1)
        self.assertTrue(cors_entries[0].kwargs["allow_credentials"])
        self.assertEqual(cors_entries[0].kwargs["allow_origins"], get_settings().cors_origins)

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
