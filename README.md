# AIO Chat Backend (`personal-ai-backend`)

Backend API service for AIO Chat built with FastAPI, SQLAlchemy 2.x, and PostgreSQL, managed with `uv`.

## Tech Stack

- **Framework:** FastAPI (`fastapi[standard]`)
- **Language:** Python 3.12+
- **ORM & Migrations:** SQLAlchemy 2.x, Alembic, `psycopg[binary]` (PostgreSQL 16 with `pgvector`)
- **Notebook feature:** `youtube-transcript-api`, `fastembed` (local embeddings), OpenRouter for answers
- **Auth & Security:** PyJWT, `pwdlib[argon2]`, `google-auth`
- **Configuration:** `pydantic-settings` (loaded from `.env`)
- **Package Manager & Runtime:** `uv`, Docker & Docker Compose

## Project Structure

```text
.
├── app/
│   ├── api/
│   │   ├── dependencies.py   # Shared FastAPI dependencies (e.g., DbDep / get_db)
│   │   ├── router.py         # Versioned API router (/api/v1)
│   │   └── routes/
│   │       └── health.py     # Health check endpoints
│   ├── core/
│   │   ├── config.py         # Pydantic Settings configuration
│   │   └── database.py       # SQLAlchemy engine, SessionLocal, and Base
│   ├── models/
│   │   └── auth.py           # SQLAlchemy ORM models
│   ├── schemas/
│   │   └── common.py         # Shared Pydantic response schemas
│   ├── services/             # Business logic layer
│   └── main.py               # FastAPI application entrypoint
├── concepts/                 # Architecture and design notes
├── docs/                     # Project documentation
├── tests/
│   └── test_main.py          # Unit tests using unittest and TestClient
├── .env.example              # Example environment variables
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

## Getting Started

### 1. Configure Environment Variables

Copy `.env.example` to `.env` and update the values for your environment:

```bash
cp .env.example .env
```

Key environment variables (`app/core/config.py`):

| Variable | Description | Default / Example |
| :--- | :--- | :--- |
| `ENVIRONMENT` | Runtime mode (`development` or `production`) | `production` |
| `APP_NAME` | Application title in OpenAPI docs | `AIO Chat Backend` |
| `APP_VERSION` | Application version | `0.1.0` |
| `API_V1_PREFIX` | Base prefix for v1 API routes | `/api/v1` |
| `DEBUG` | Enable FastAPI debug mode | `false` |
| `DATABASE_URL` | SQLAlchemy PostgreSQL connection string | `postgresql+psycopg://postgres:postgres@localhost:5432/aio_chat` |
| `POSTGRES_USER` | PostgreSQL user (Docker Compose) | `postgres` |
| `POSTGRES_PASSWORD` | PostgreSQL password (Docker Compose) | `postgres` |
| `POSTGRES_DB` | PostgreSQL database name (Docker Compose) | `aio_chat` |
| `POSTGRES_PORT` | Host port mapped to Postgres `5432` | `5433` (`.env.example`) / `5432` (Compose default) |
| `API_PORT` | Host port mapped to API `8000` | `8000` |
| `JWT_SECRET_KEY` | Secret key for signing JWTs | *(required)* |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token TTL in minutes | `15` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token TTL in days | `30` |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID | *(required)* |
| `OPENROUTER_API_KEY` | OpenRouter key for chat and notebook answers | *(required for chat)* |
| `EMBEDDING_MODEL` | Local embedding model for notebook search | `BAAI/bge-small-en-v1.5` |
| `EMBEDDING_CACHE_DIR` | Folder for the downloaded model (65 MB) | `.cache/fastembed` |
| `YOUTUBE_PROXY_USERNAME`, `YOUTUBE_PROXY_PASSWORD` | Webshare proxy, if YouTube blocks the server | *(empty)* |

### 2. Run Locally with `uv`

Install dependencies:

```bash
uv sync
```

Start the development server (with auto-reload):

```bash
uv run fastapi dev app/main.py
```

Or run in production mode:

```bash
uv run fastapi run app/main.py --host 0.0.0.0 --port 8000
```

### 3. Run with Docker Compose

Start PostgreSQL 16 and the FastAPI service:

```bash
docker compose up --build
```

- When `ENVIRONMENT=development`, the `api` container runs `fastapi dev` with `./app` mounted for hot reload.
- When `ENVIRONMENT=production` (default), it runs `fastapi run`.

## API Endpoints

Once running on `http://localhost:8000`:

- `GET /` — Root welcome response (`RootResponse`)
- `GET /api/v1/health` — Service liveness check (`{"status": "ok"}`)
- `GET /api/v1/health/db` — Database connectivity check (`SELECT 1`)
- `/api/v1/notebooks/*`: notebooks, their YouTube sources, and chat with those sources
- `GET /docs` — Swagger UI (OpenAPI documentation)
- `GET /redoc` — ReDoc API documentation

## Running Tests

Run the test suite with `unittest`:

```bash
uv run python -m unittest discover -s tests
```

## Additional Documentation

- [Project Run & Commands Guide](docs/project-run-guide.md)
- [Project Explanation](concepts/PROJECT_EXPLANATION.md)
- [App Entrypoint](concepts/APP_MAIN_ENTRYPOINT.md)
- [Database Setup](concepts/database.md)
- [Database & Dependency Injection](concepts/database-and-dependency-injection.md)
- [Authentication Strategies](concepts/authentication-strategies.md)
- [Authentication Implementation Guide](concepts/authentication-implementation-guide.md)
- [YouTube Notebook Implementation Guide](concepts/youtube-notebook-implementation-guide.md)
