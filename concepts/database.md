# Database Setup Guide

This project connects to PostgreSQL using **SQLAlchemy 2.0** and **psycopg (v3)**.

## Files Changed & Why

| File                              | Change                                                                        | Why                                                                                                                                                                                                                 |
| --------------------------------- | ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pyproject.toml` (and `uv.lock`)  | Added `sqlalchemy` and `psycopg[binary]`                                      | Provides the SQLAlchemy 2.0 ORM/Core layer and the PostgreSQL v3 driver (`psycopg`) needed for Python to talk to PostgreSQL.                                                                                        |
| `app/core/config.py`              | Added `database_url: str` to `Settings`                                       | Reads `DATABASE_URL` from `.env` or environment variables at startup. No hardcoded default is kept in code so credentials and host details never live in source control.                                            |
| `.env.example` (and local `.env`) | Added `DATABASE_URL=postgresql+psycopg://...`                                 | Documents the required environment variable for local development outside Docker and supplies it to `Settings`.                                                                                                     |
| `docker-compose.yml`              | Changed `DATABASE_URL` scheme from `postgresql://` to `postgresql+psycopg://` | SQLAlchemy treats bare `postgresql://` as `psycopg2` by default. Specifying `+psycopg` tells SQLAlchemy to use the installed `psycopg` (v3) driver.                                                                 |
| `app/core/database.py` _(new)_    | Created `engine`, `SessionLocal`, and `Base`                                  | Centralizes the database connection pool (`pool_pre_ping=True` checks dropped connections before use), the session factory (`autocommit=False`, `autoflush=False`), and the `DeclarativeBase` class for ORM models. |
| `app/api/dependencies.py`         | Added `get_db()` and `DbDep`                                                  | Provides a per-request `Session` via FastAPI's `Depends` and guarantees `db.close()` runs in a `finally` block after each request finishes.                                                                         |
| `app/api/routes/health.py`        | Added `GET /api/v1/health/db`                                                 | Keeps `/api/v1/health` as a lightweight app liveness check while adding `/api/v1/health/db` to execute `SELECT 1` and verify live PostgreSQL connectivity (returning `503` on `SQLAlchemyError`).                   |
| `tests/test_main.py`              | Added `test_db_health`                                                        | Tests `/api/v1/health/db` using `app.dependency_overrides[get_db]` with a mock session so the suite can verify route behavior without requiring a running database.                                                 |

---

## Configuration

`Settings` in `app/core/config.py` requires `DATABASE_URL` from `.env` or environment variables (there is no hardcoded default in the codebase). For local development, `.env` should define:

```text
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/aio_chat
```

When running via Docker Compose (`docker-compose.yml`), `DATABASE_URL` is automatically constructed using the `db` service hostname:

```text
postgresql+psycopg://${POSTGRES_USER:-postgres}:${POSTGRES_PASSWORD:-postgres}@db:5432/${POSTGRES_DB:-aio_chat}
```

---

## Using the Database in Routes

Inject `DbDep` into any FastAPI path operation to receive a scoped `Session` that automatically closes after the request completes:

```python
from fastapi import APIRouter
from sqlalchemy import text

from app.api.dependencies import DbDep

router = APIRouter()


@router.get("/example")
def example(db: DbDep) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "connected"}
```

---

## Defining ORM Models

Subclass `Base` from `app/core/database.py` in `app/models/`:

```python
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
```

---

## Verifying Connectivity

1. Start PostgreSQL (and the API) with Docker Compose:
   ```bash
   docker compose up --build
   ```
2. Check the database health endpoint:
   ```bash
   curl http://localhost:8000/api/v1/health/db
   ```

   - Returns `200 OK` (`{"status": "ok"}`) when PostgreSQL is reachable.
   - Returns `503 Service Unavailable` if the database connection fails.
