import unittest
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.api.dependencies import get_db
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
