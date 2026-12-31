# Project Run & Commands Guide

Quick reference for setting up, running, migrating, and testing **AIO Chat Backend** (`personal-ai-backend`).

> Grounded in this repo's configuration (`pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `alembic/env.py`, `app/main.py`, `app/core/config.py`) and installed CLI versions (**FastAPI CLI `0.0.34`**, **Alembic `1.20.1`**, **SQLAlchemy `2.1.10`**).

---

## 1. First-Time Setup

### Prerequisites

- Python `>=3.12`
- [`uv`](https://docs.astral.sh/uv/)
- Docker & Docker Compose (for PostgreSQL or running the full stack in containers)

### Install Dependencies & Create `.env`

```bash
# Install dependencies from uv.lock into .venv
uv sync

# Create your local environment file
cp .env.example .env
```

Edit `.env` before starting the app. Required settings in [`app/core/config.py`](../app/core/config.py) have no code defaults:

| Variable | Notes |
| :--- | :--- |
| `ENVIRONMENT` | `development` or `production` (default: `production`). Controls `/docs`/`/redoc`/`/openapi.json` visibility, HSTS header, Docker startup command, and cookie `Secure` flag (with `DEBUG`). |
| `DATABASE_URL` | Must use the `postgresql+psycopg://` scheme (psycopg v3). For local runs against Docker Compose Postgres, match `POSTGRES_PORT` (e.g., `localhost:5433` if `POSTGRES_PORT=5433`). |
| `POSTGRES_PORT` | Host port mapped to container port `5432` (`.env.example` uses `5433`; Compose fallback is `5432`). |
| `CORS_ORIGINS` | Comma-separated string or JSON list of explicit origins (e.g., `http://localhost:3000`). Wildcard `*` is rejected at startup because credentials are enabled. |
| `JWT_SECRET_KEY` | Secret key used to sign JWTs (replace the placeholder in `.env.example`). |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID (replace the placeholder in `.env.example`). |
| `COMPOSE_PROFILES` | Leave empty for default services (`db`, `api`), or set to `dev` to include optional dev tools (Adminer). |

> **Local development tip:** `.env.example` defaults to `ENVIRONMENT=production`. Set `ENVIRONMENT=development` in your local `.env` so Swagger UI (`/docs`), ReDoc (`/redoc`), and OpenAPI JSON (`/openapi.json`) are enabled and HSTS (`Strict-Transport-Security`) is disabled on `http://localhost`.

---

## 2. Running the Server Locally (with `uv`)

Make sure PostgreSQL is reachable at `DATABASE_URL` (for example, start only the database container with `docker compose up -d db`).

### Development Server (Auto-Reload)

```bash
# Uses [tool.fastapi] entrypoint = "app.main:app" in pyproject.toml
uv run fastapi dev

# Or pass the file path explicitly
uv run fastapi dev app/main.py

# Custom host/port (defaults: 127.0.0.1:8000)
uv run fastapi dev app/main.py --host 0.0.0.0 --port 8000
```

- Listens on `http://127.0.0.1:8000` by default with auto-reload enabled.
- Interactive API docs (only when `ENVIRONMENT=development`):
  - Swagger UI: `http://127.0.0.1:8000/docs`
  - ReDoc: `http://127.0.0.1:8000/redoc`
  - OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

### Production Server

```bash
# Standard production run (defaults: 0.0.0.0:8000, --no-reload)
uv run fastapi run app/main.py --host 0.0.0.0 --port 8000

# Multiple worker processes (cannot be combined with --reload)
uv run fastapi run app/main.py --host 0.0.0.0 --port 8000 --workers 4

# Optional: hide the `Server: uvicorn` header by running uvicorn directly
uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-server-header
```

- Ensure `ENVIRONMENT=production` and `DEBUG=false` in `.env` or container env vars so HSTS and `Secure` cookies are enabled and API docs (`/docs`, `/redoc`, `/openapi.json`) return `404`.
- Before serving a new release, apply database migrations (see Section 4).

---

## 3. Running with Docker Compose

In [`docker-compose.yml`](../docker-compose.yml):

- **`db`** runs PostgreSQL 16 with pgvector (`pgvector/pgvector:1.0.0-pg16-bookworm`) with a `pg_isready` healthcheck and persistent `postgres_pgvector_data` volume.
- **`api`** waits for `db` to be healthy, runs `uv run --no-sync alembic upgrade head`, then starts `fastapi dev` when `ENVIRONMENT=development` or `fastapi run` otherwise. It overrides `DATABASE_URL` to connect to `db:5432`.
- **`adminer`** (optional database UI) belongs to the `dev` profile and binds to `127.0.0.1:${ADMINER_PORT:-8080}`.

### Common Docker Commands

```bash
# Build and start db + api in the foreground
docker compose up --build

# Start in detached (background) mode
docker compose up --build -d

# Start db + api + Adminer (dev profile)
docker compose --profile dev up --build -d

# Start ONLY PostgreSQL (useful when running FastAPI locally with `uv run fastapi dev`)
docker compose up -d db

# Check container status and health
docker compose ps

# Follow logs (all services or only api)
docker compose logs -f
docker compose logs -f api

# Restart the api service (also re-runs `alembic upgrade head`)
docker compose restart api

# Open a shell inside the api container
docker compose exec api sh

# Open psql inside the PostgreSQL container
docker compose exec db psql -U postgres -d aio_chat

# Stop containers (keeps database data volume)
docker compose down

# Stop containers AND delete the named volumes (DESTRUCTIVE: wipes local DB and the model cache)
docker compose down -v
```

### Building Standalone Docker Targets

[`Dockerfile`](../Dockerfile) defines two stages (`development` and `production`):

```bash
docker build --target development -t aio-chat-backend:dev .
docker build --target production -t aio-chat-backend:prod .
```

---

## 4. SQLAlchemy & Alembic Command Flow

### Mental Model

- **SQLAlchemy** (`app/core/database.py`, `app/models/`) defines your Python ORM models, `Base` metadata, `engine`, and `SessionLocal`.
- **Alembic** (`alembic.ini`, `alembic/env.py`, `alembic/versions/`) versions and applies schema changes to PostgreSQL (think of it as Git for your database schema). Do **not** use `Base.metadata.create_all()` instead of migrations.

```text
Edit app/models/*.py
  ──► Export model in app/models/__init__.py
  ──► uv run alembic revision --autogenerate -m "..."
  ──► Review generated file in alembic/versions/
  ──► uv run alembic upgrade head   (or restart Docker `api`)
```

> **Why export in `app/models/__init__.py`?** [`alembic/env.py`](../alembic/env.py) runs `import app.models` so every model registers on `Base.metadata`. If a new model file isn't imported there, `--autogenerate` will not see it.

### Local Migration Commands (with `uv`)

```bash
# 1. Inspect current DB revision and full history
uv run alembic current
uv run alembic history --verbose

# 2. Generate a new migration after changing app/models/
uv run alembic revision --autogenerate -m "describe schema change"

# 3. Create an empty manual migration (e.g., for data backfills)
uv run alembic revision -m "describe manual change"

# 4. Preview the SQL that would run without modifying PostgreSQL (offline mode)
uv run alembic upgrade head --sql

# 5. Apply all pending migrations
uv run alembic upgrade head

# 6. Roll back one revision (or use `base` to downgrade all migrations)
uv run alembic downgrade -1

# 7. If two branches created diverging migrations (multiple heads)
uv run alembic heads
uv run alembic merge heads -m "merge heads"
```

> **Always review generated migrations** before applying. Autogenerate cannot distinguish a column rename from a drop + add, and adding a `nullable=False` column to an existing table with rows usually needs a `server_default` or backfill.

### Migration Commands Inside Docker Compose

Because `docker-compose.yml` bind-mounts `./alembic` and `./app`, generating a migration inside the `api` container writes the new file straight to your local `alembic/versions/` folder and already uses `db:5432` as the database host:

```bash
docker compose exec api uv run --no-sync alembic current
docker compose exec api uv run --no-sync alembic revision --autogenerate -m "describe schema change"
docker compose exec api uv run --no-sync alembic upgrade head
docker compose exec api uv run --no-sync alembic downgrade -1
```

### Quick SQLAlchemy Connectivity Check (Python One-Liner)

```bash
uv run python -c "from sqlalchemy import text; from app.core.database import SessionLocal; db = SessionLocal(); print(db.execute(text('SELECT 1')).scalar_one()); db.close()"
```

---

## 5. Running Tests

Tests live in `tests/` and use Python's built-in `unittest` module (for example `tests/test_main.py`, `tests/test_auth.py` and `tests/test_notebooks.py`).

```bash
# Run the full test suite with verbose output
uv run python -m unittest discover -s tests -v

# Run a single test module
uv run python -m unittest tests.test_main -v
uv run python -m unittest tests.test_auth -v

# Run a single test class
uv run python -m unittest tests.test_main.TestSecurityHeaders -v
uv run python -m unittest tests.test_auth.TestLoginRoute -v

# Run a single test method
uv run python -m unittest tests.test_main.TestMainRoutes.<test_method> -v
```

Available test classes:

- **`tests/test_main.py`:** `TestMainRoutes`, `TestCors`, `TestSecurityHeaders`, `TestApiDocsVisibility`
- **`tests/test_auth.py`:** `TestAuthCookies`, `TestRegisterRoute`, `TestLoginRoute`, `TestReadMeAndAccessToken`, `TestRefreshRoute`, `TestLogoutRoutes`, `TestGoogleLoginRoute`
- **`tests/test_notebooks.py`:** `TestNotebookRoutes`, `TestSourceRoutes`, `TestChatRoute`, `TestIngestSource`, `TestRetrieval` and others. These tests don't contact YouTube, OpenRouter or the database.

---

## 6. Dependency Management (`uv`)

```bash
# Install / sync environment from uv.lock
uv sync

# Add a runtime dependency (updates pyproject.toml and uv.lock)
uv add <package>

# Remove a dependency
uv remove <package>

# Regenerate uv.lock without installing
uv lock

# Run a command using the existing .venv without re-syncing (used in Docker)
uv run --no-sync <command>
```

---

## 7. Quick Verification & Key Endpoints

With the server running on `http://localhost:8000`:

```bash
# Root endpoint
curl -i http://localhost:8000/

# Liveness check (no DB query)
curl -i http://localhost:8000/api/v1/health

# Database connectivity check (runs SELECT 1; 200 OK or 503 on failure)
curl -i http://localhost:8000/api/v1/health/db
```

Registered route groups ([`app/api/router.py`](../app/api/router.py)):

- `GET /` — root welcome response
- `GET /api/v1/health`, `GET /api/v1/health/db` — health checks
- `/api/v1/auth/*` — `POST /register`, `POST /login`, `GET /me`, `POST /refresh`, `POST /logout`, `POST /logout-all`, `POST /google`
- `/api/v1/notebooks/*`: notebook routes, `/{notebook_id}/sources` for YouTube videos, `GET /{notebook_id}/sources/events` for live SSE updates, `POST /{notebook_id}/chat` for questions
- `GET /docs`, `GET /redoc`, `GET /openapi.json` — enabled only when `ENVIRONMENT=development`

---

## 8. Common Pitfalls

- **`DATABASE_URL` port mismatch:** `.env.example` sets `POSTGRES_PORT=5433` while `DATABASE_URL` uses `localhost:5432`. When running FastAPI or Alembic on your host against Docker Postgres, update the port in `.env`'s `DATABASE_URL` to match `POSTGRES_PORT` (`5433`).
- **`/docs` returns `404`:** Expected when `ENVIRONMENT=production` (the default). Set `ENVIRONMENT=development` in `.env` for local API docs.
- **CORS startup error:** `CORS_ORIGINS=*` fails validation in `Settings.parse_cors_origins` because credentials (`HttpOnly` cookies) are enabled. Use explicit origins like `http://localhost:3000`.
- **Empty autogenerated migration:** Confirm the new model is imported and exported in [`app/models/__init__.py`](../app/models/__init__.py).
- **Cookie not stored over plain HTTP locally:** Auth cookies set `Secure` when `ENVIRONMENT=production` and `DEBUG=false`. Use `ENVIRONMENT=development` for local `http://localhost` development.
- **First start is slow:** the API downloads the embedding model (65 MB) before it accepts requests and saves it in `EMBEDDING_CACHE_DIR`. Later starts load the saved copy. If the download fails, the API still starts and the next notebook request tries again. Docker keeps its own copy in the `fastembed_cache` volume.
- **A video stays on `processing`:** the server stopped during the job. After 15 minutes, call `POST /api/v1/notebooks/{notebook_id}/sources/{source_id}/retry`.

---

## Related Notes

- [README.md](../README.md) — project overview and tech stack
- [database.md](../concepts/database.md) — SQLAlchemy + `psycopg` v3 setup
- [alembic-migration-flow.md](../concepts/alembic-migration-flow.md) — deep dive into how Alembic works in this repo
- [cors.md](../concepts/cors.md) — CORS configuration and preflight flow
- [security-headers.md](../concepts/security-headers.md) — security headers middleware and HSTS behavior
