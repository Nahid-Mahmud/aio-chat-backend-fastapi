# AIO Chat Backend

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.168+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16_+_pgvector-4169E1?logo=postgresql&logoColor=white)](https://github.com/pgvector/pgvector)
[![uv](https://img.shields.io/badge/Package_Manager-uv-DE5FE9)](https://docs.astral.sh/uv/)

REST and streaming backend API for **AIO Chat** — built with FastAPI, SQLAlchemy 2.x, Alembic, and PostgreSQL with `pgvector`. Provides authentication, streaming AI chat via OpenRouter, saved system contexts, admin feature flags, and source-grounded RAG notebooks for YouTube videos and PDFs.

> **Note:** This version is not hosted — run it on your local machine.

## Repositories

- **Frontend:** [Nahid-Mahmud/personal-ai-chatbot](https://github.com/Nahid-Mahmud/personal-ai-chatbot)
- **Backend:** [Nahid-Mahmud/aio-chat-backend-fastapi](https://github.com/Nahid-Mahmud/aio-chat-backend-fastapi)

## Table of Contents

- [Architecture](#architecture)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Prerequisites](#prerequisites)
- [Getting Started](#getting-started)
- [Environment Variables](#environment-variables)
- [Project Structure](#project-structure)
- [API Endpoints](#api-endpoints)
- [Example: YouTube Notebook Chat](#example-youtube-notebook-chat)
- [Running Tests](#running-tests)
- [Additional Documentation](#additional-documentation)
- [Security Notes](#security-notes)
- [Contributing](#contributing)

## Architecture

```mermaid
flowchart LR
    Client["Next.js Frontend\n(localhost:3000)"] -->|"/api/v1/*"| API["FastAPI Backend\n(localhost:8000)"]
    API --> DB[("PostgreSQL 16\n+ pgvector")]
    API --> OpenRouter["OpenRouter API"]
    API --> Embed["FastEmbed\n(local model)"]
    API --> YT["YouTube Transcripts"]
    API --> R2["Cloudflare R2\n(PDF storage)"]
```

## Features

- **Authentication & Sessions**: Account registration/login (Argon2 password hashing), Google OAuth ID token verification, JWT access tokens, rotating refresh tokens, and logout / logout-all.
- **Streaming AI Chat**: OpenRouter-backed streaming chat and automatic chat title generation.
- **Saved Contexts**: Full CRUD for per-user reusable system contexts.
- **Source-Grounded Notebooks (RAG)**:
  - Add YouTube URLs (`youtube-transcript-api`) or upload PDFs (`pymupdf` + Cloudflare R2 private bucket with presigned URLs).
  - Background ingestion pipeline: extraction, chunking, local embeddings (`fastembed`), and vector indexing in `pgvector`.
  - Real-time ingestion status updates via Server-Sent Events (SSE).
  - Streamed answers grounded in selected sources with timestamped YouTube links and PDF citation metadata.
- **Admin & Feature Flags**: Role-protected endpoints to manage users and toggle feature flags.
- **Health & Observability**: Service (`/health`) and database (`/health/db`) health check endpoints, plus security headers and strict CORS configuration.

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| Framework | FastAPI (`fastapi[standard]`), Pydantic Settings |
| Language & Tooling | Python 3.12+, `uv` |
| Database & Migrations | PostgreSQL 16, `pgvector`, SQLAlchemy 2.x, Alembic, `psycopg[binary]` |
| AI & RAG | OpenRouter (`openai` SDK), `fastembed` (`BAAI/bge-small-en-v1.5`), `youtube-transcript-api`, `pymupdf` |
| Storage | Cloudflare R2 (`boto3` S3-compatible client with presigned URLs) |
| Auth & Security | PyJWT, `pwdlib[argon2]`, `google-auth` |
| Containers | Docker, Docker Compose (with optional Adminer `dev` profile) |

## Prerequisites

- **Docker & Docker Compose** (recommended for running PostgreSQL + `pgvector` and/or the API)
- **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)** (if running the API outside Docker)
- **OpenRouter API Key** (required for chat and notebook answers)
- **Google OAuth Client ID** (required for Google Sign-In)
- **Cloudflare R2 credentials** (optional; required only for PDF notebook uploads)

## Getting Started

### 1. Clone and Configure

```bash
git clone https://github.com/Nahid-Mahmud/aio-chat-backend-fastapi.git
cd aio-chat-backend-fastapi
cp .env.example .env
```

Fill in the required variables in `.env` (at minimum `JWT_SECRET_KEY`, `GOOGLE_CLIENT_ID`, and `OPENROUTER_API_KEY`).

### 2. Run with Docker Compose (Recommended)

Starts PostgreSQL 16 (`pgvector`) and the FastAPI server. Database migrations run automatically on container startup.

```bash
docker compose up --build
```

- Set `ENVIRONMENT=development` in `.env` to run `fastapi dev` with hot reload (`./app` mounted).
- Set `ENVIRONMENT=production` (default) to run `fastapi run`.
- To include **Adminer** (`http://localhost:8080`) for inspecting PostgreSQL, set `COMPOSE_PROFILES=dev` or run:

  ```bash
  docker compose --profile dev up --build
  ```

### 3. Run Locally with `uv`

Install dependencies:

```bash
uv sync
```

Start PostgreSQL and apply migrations:

```bash
docker compose up -d db
uv run alembic upgrade head
```

*(Optional)* Bootstrap an admin user using `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `ADMIN_FULL_NAME` from `.env`:

```bash
uv run python -m app.scripts.seed_admin
```

Start the API server with auto-reload:

```bash
uv run fastapi dev app/main.py
```

Or run without reload:

```bash
uv run fastapi run app/main.py --host 0.0.0.0 --port 8000
```

Interactive OpenAPI docs are available when `ENVIRONMENT=development`:
- Swagger UI: [http://localhost:8000/docs](http://localhost:8000/docs)
- ReDoc: [http://localhost:8000/redoc](http://localhost:8000/redoc)

## Environment Variables

See [`.env.example`](.env.example) for the complete template.

### Application & CORS

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `production` | Runtime mode (`development` or `production`). |
| `APP_NAME` | `AIO Chat Backend` | Title shown in OpenAPI docs. |
| `APP_VERSION` | `0.1.0` | Application version. |
| `API_V1_PREFIX` | `/api/v1` | Prefix for all v1 routes. |
| `DEBUG` | `false` | Enable FastAPI debug mode. |
| `CORS_ORIGINS` | `http://localhost:3000` | Explicit allowed origins (comma-separated or JSON array; never `*` with credentials). |
| `API_PORT` | `8000` | Host port mapped to container port `8000`. |

### Database & Dev Tools

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@localhost:5432/aio_chat` | SQLAlchemy PostgreSQL connection string. |
| `POSTGRES_USER` | `postgres` | PostgreSQL user (Docker Compose). |
| `POSTGRES_PASSWORD` | `postgres` | PostgreSQL password (Docker Compose). |
| `POSTGRES_DB` | `aio_chat` | Database name (Docker Compose). |
| `POSTGRES_PORT` | `5432` | Host port mapped to Postgres `5432`. |
| `COMPOSE_PROFILES` | *(empty)* | Set to `dev` to start optional services (Adminer). |
| `ADMINER_PORT` | `8080` | Host port mapped to Adminer `8080`. |

### Authentication & AI

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `JWT_SECRET_KEY` | *(required)* | Secret key used to sign JWTs. |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token TTL (minutes). |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Refresh token TTL (days). |
| `GOOGLE_CLIENT_ID` | *(required)* | Google OAuth 2.0 client ID. |
| `OPENROUTER_API_KEY` | *(required for chat)* | OpenRouter API key. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter API base URL. |
| `OPENROUTER_SITE_URL` | `http://localhost:3000` | `HTTP-Referer` sent to OpenRouter. |
| `OPENROUTER_APP_TITLE` | `Personal Chatbot` | `X-Title` sent to OpenRouter. |

### Notebooks, Embeddings & Storage

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Local FastEmbed model used for notebook retrieval. |
| `EMBEDDING_CACHE_DIR` | `.cache/fastembed` | Local cache directory for embedding model files. |
| `YOUTUBE_PROXY_USERNAME` | *(empty)* | Optional Webshare proxy username if YouTube blocks the host IP. |
| `YOUTUBE_PROXY_PASSWORD` | *(empty)* | Optional Webshare proxy password. |
| `R2_ACCOUNT_ID` | *(empty)* | Cloudflare R2 account ID (for PDF sources). |
| `R2_ACCESS_KEY_ID` | *(empty)* | Cloudflare R2 access key ID. |
| `R2_SECRET_ACCESS_KEY` | *(empty)* | Cloudflare R2 secret access key. |
| `R2_BUCKET_NAME` | *(empty)* | Private R2 bucket name. |
| `R2_PRESIGNED_URL_TTL_SECONDS` | `900` | Presigned URL expiry in seconds. |

### Admin Bootstrap (Optional)

| Variable | Description |
| :--- | :--- |
| `ADMIN_EMAIL` | Email for `app.scripts.seed_admin`. |
| `ADMIN_PASSWORD` | Password for `app.scripts.seed_admin`. |
| `ADMIN_FULL_NAME` | Full name for `app.scripts.seed_admin`. |

## Project Structure

```text
.
├── alembic/                      # Database migrations
├── app/
│   ├── api/
│   │   ├── dependencies.py       # Shared deps (DbDep, CurrentUserDep, AdminUserDep, SettingsDep)
│   │   ├── router.py             # Versioned API router (/api/v1)
│   │   └── routes/               # admin, auth, chat, contexts, flags, health, notebooks
│   ├── core/                     # Settings, DB, security, middleware, AI model limits
│   ├── models/                   # SQLAlchemy ORM models
│   ├── schemas/                  # Pydantic request/response schemas
│   ├── scripts/
│   │   └── seed_admin.py         # Admin bootstrap script
│   ├── services/                 # Business logic (auth, chat, chunking, embedding, ingestion, PDF, R2, retrieval, SSE, YouTube)
│   └── main.py                   # FastAPI entrypoint
├── concepts/                     # Architecture notes and implementation guides
├── docs/                         # Run guides and planning notes
├── tests/                        # Unit tests (unittest + TestClient)
├── .env.example
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

## API Endpoints

The API listens on `http://localhost:8000`. All routes below are prefixed with `/api/v1` except `/`, `/docs`, and `/redoc`.

### Health & Auth

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Welcome response |
| `GET` | `/health`, `/health/db` | Service and database health checks |
| `POST` | `/auth/register`, `/auth/login`, `/auth/google` | Register or sign in |
| `POST` | `/auth/refresh`, `/auth/logout`, `/auth/logout-all` | Refresh or revoke sessions |
| `GET` | `/auth/me` | Current authenticated user |

### Chat & Contexts

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `POST` | `/chat` | Stream an AI response |
| `POST` | `/chat/title` | Generate a conversation title |
| `GET`, `POST` | `/contexts` | List or create system contexts |
| `GET`, `PATCH`, `DELETE` | `/contexts/{context_id}` | Read, update, or delete a context |

### Notebooks & Sources

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET`, `POST` | `/notebooks` | List or create notebooks |
| `GET`, `PATCH`, `DELETE` | `/notebooks/{notebook_id}` | Read, update, or delete a notebook |
| `GET`, `POST` | `/notebooks/{notebook_id}/sources` | List sources or add a YouTube URL |
| `POST` | `/notebooks/{notebook_id}/sources/upload` | Upload a PDF source |
| `GET` | `/notebooks/{notebook_id}/sources/events` | Stream source status updates (SSE) |
| `GET`, `PATCH`, `DELETE` | `/notebooks/{notebook_id}/sources/{source_id}` | Read, update selection, or delete a source |
| `GET` | `/notebooks/{notebook_id}/sources/{source_id}/url` | Get a presigned URL for a PDF source |
| `POST` | `/notebooks/{notebook_id}/sources/{source_id}/retry` | Retry a failed or stuck source |
| `POST` | `/notebooks/{notebook_id}/chat` | Stream a grounded answer from selected sources |

### Flags & Admin

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/flags` | Read active feature flags |
| `GET` | `/admin/users` | List users (admin only) |
| `PATCH` | `/admin/users/{user_id}` | Update a user (admin only) |
| `GET`, `POST` | `/admin/flags` | List or create feature flags (admin only) |
| `PATCH`, `DELETE` | `/admin/flags/{flag_id}` | Update or delete a feature flag (admin only) |

## Example: YouTube Notebook Chat

1. Create a notebook with `POST /api/v1/notebooks`.
2. Add a captioned video with `POST /api/v1/notebooks/{notebook_id}/sources`:

   ```json
   {
     "url": "https://youtu.be/aircAruvnKk"
   }
   ```

3. Poll `GET /api/v1/notebooks/{notebook_id}/sources` (or subscribe to `/sources/events`) until `status` is `ready`.
4. Query the notebook with `POST /api/v1/notebooks/{notebook_id}/chat`:

   ```json
   {
     "model": "openrouter/free",
     "source_ids": ["SOURCE_ID"],
     "messages": [
       { "role": "user", "content": "What is a neuron in this video?" }
     ]
   }
   ```

The response streams JSON lines — the first line provides cited sources with timestamped links, followed by the generated answer chunks.

## Running Tests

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

## Security Notes

- Never commit `.env` or secret credentials to version control.
- Use a strong, randomly generated `JWT_SECRET_KEY`.
- Never set `CORS_ORIGINS=*` when credentials are enabled; list explicit origins instead.

## Contributing

Contributions are welcome. Open an issue or submit a pull request with a clear description of your changes.
