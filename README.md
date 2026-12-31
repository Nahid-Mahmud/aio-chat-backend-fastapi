# AIO Chat Backend (`personal-ai-backend`)

Backend API service for AIO Chat built with FastAPI, SQLAlchemy 2.x, and PostgreSQL, managed with `uv`.

It provides user accounts, streaming AI chat through OpenRouter, saved chat contexts, an admin API with feature flags, and notebooks that answer questions about YouTube videos with links to the matching moments.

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
├── alembic/                  # Database migrations
├── app/
│   ├── api/
│   │   ├── dependencies.py   # Shared dependencies (DbDep, CurrentUserDep, AdminUserDep, SettingsDep)
│   │   ├── router.py         # Versioned API router (/api/v1)
│   │   └── routes/           # admin, auth, chat, contexts, flags, health, notebooks
│   ├── core/                 # Settings, database, security, middleware, AI model limits
│   ├── models/               # SQLAlchemy ORM models
│   ├── schemas/              # Pydantic request and response schemas
│   ├── scripts/
│   │   └── seed_admin.py     # Creates or promotes an admin user
│   ├── services/             # Business logic layer
│   └── main.py               # FastAPI application entrypoint
├── concepts/                 # Architecture notes and implementation guides
├── docs/                     # Run and command guide
├── tests/                    # Unit tests using unittest and TestClient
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
| `CORS_ORIGINS` | Allowed browser origins, separated by commas | `http://localhost:3000` |
| `DATABASE_URL` | SQLAlchemy PostgreSQL connection string | `postgresql+psycopg://postgres:postgres@localhost:5432/aio_chat` |
| `POSTGRES_USER` | PostgreSQL user (Docker Compose) | `postgres` |
| `POSTGRES_PASSWORD` | PostgreSQL password (Docker Compose) | `postgres` |
| `POSTGRES_DB` | PostgreSQL database name (Docker Compose) | `aio_chat` |
| `POSTGRES_PORT` | Host port mapped to Postgres `5432` | `5432` |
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

Start PostgreSQL and apply the migrations:

```bash
docker compose up -d db
uv run alembic upgrade head
```

Create an admin user (optional). The script reads the `ADMIN_*` values in `.env`:

```bash
uv run python -m app.scripts.seed_admin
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

Start PostgreSQL 16 and the FastAPI service. The `api` container applies the migrations when it starts:

```bash
docker compose up --build
```

- When `ENVIRONMENT=development`, the `api` container runs `fastapi dev` with `./app` mounted for hot reload.
- When `ENVIRONMENT=production` (default), it runs `fastapi run`.

## API Endpoints

The API runs on `http://localhost:8000`. All paths except `/`, `/docs` and `/redoc` start with `/api/v1`.

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Welcome response |
| `GET` | `/health`, `/health/db` | Service and database checks |
| `POST` | `/auth/register`, `/auth/login`, `/auth/google` | Create an account or sign in |
| `POST` | `/auth/refresh`, `/auth/logout`, `/auth/logout-all` | Renew or end sessions |
| `GET` | `/auth/me` | Current user |
| `POST` | `/chat` | Stream an AI answer |
| `POST` | `/chat/title` | Generate a chat title |
| `GET`, `POST` | `/contexts` | List or create chat contexts |
| `GET`, `PATCH`, `DELETE` | `/contexts/{context_id}` | Read, change or delete a context |
| `GET` | `/flags` | Feature flags |
| `GET` | `/admin/users` | List users (admin only) |
| `PATCH` | `/admin/users/{user_id}` | Change a user (admin only) |
| `GET`, `POST` | `/admin/flags` | List or create feature flags (admin only) |
| `PATCH`, `DELETE` | `/admin/flags/{flag_id}` | Change or delete a feature flag (admin only) |
| `GET`, `POST` | `/notebooks` | List or create notebooks |
| `GET`, `PATCH`, `DELETE` | `/notebooks/{notebook_id}` | Read, rename or delete a notebook |
| `GET`, `POST` | `/notebooks/{notebook_id}/sources` | List videos or add a YouTube link |
| `GET` | `/notebooks/{notebook_id}/sources/events` | Stream source status change events (SSE) |
| `GET`, `PATCH`, `DELETE` | `/notebooks/{notebook_id}/sources/{source_id}` | Check, select or remove a video |
| `POST` | `/notebooks/{notebook_id}/sources/{source_id}/retry` | Retry a failed or stuck video |
| `POST` | `/notebooks/{notebook_id}/chat` | Stream an answer from the selected videos |

When `ENVIRONMENT=development`, interactive docs are at `/docs` (Swagger UI) and `/redoc`.

### Ask a YouTube video a question

1. Create a notebook with `POST /notebooks`.
2. Add a video that has captions with `POST /notebooks/{notebook_id}/sources` and the body `{"url": "https://youtu.be/aircAruvnKk"}`.
3. Call `GET` on the same path until the video's `status` is `ready`.
4. Send the question to `POST /notebooks/{notebook_id}/chat`:

```json
{
  "model": "openrouter/free",
  "source_ids": ["SOURCE_ID"],
  "messages": [{"role": "user", "content": "What is a neuron in this video?"}]
}
```

The response is a stream of JSON lines. The first line lists the sources with timestamped links, and the next lines contain the answer.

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
- [Alembic Migration Flow](concepts/alembic-migration-flow.md)
- [CORS](concepts/cors.md)
- [Security Headers](concepts/security-headers.md)
- [Authentication Strategies](concepts/authentication-strategies.md)
- [Authentication Implementation Guide](concepts/authentication-implementation-guide.md)
- [AI Chat Implementation Guide](concepts/ai-chat-implementation-guide.md)
- [Admin Dashboard Implementation Guide](concepts/admin-dashboard-implementation-guide.md)
- [YouTube Notebook Implementation Guide](concepts/youtube-notebook-implementation-guide.md)
