# AIO Chat Backend — Entry Point & Connectivity Reference

This document explains `app/main.py` — the application entry point — and every connection it establishes: imports, configuration, routing, schemas, networking, Docker, database, and testing.

---

## 1. Entry Point Overview (`app/main.py`)

`app/main.py` is the **single FastAPI application object** that Uvicorn / the FastAPI CLI loads and serves. Everything else in the app connects through it.

```python
from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import get_settings
from app.schemas.common import MessageResponse

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/", tags=["root"])
def root() -> MessageResponse:
    return MessageResponse(message="Welcome to AIO Chat Backend!")
```

| Line(s) | Purpose | Connects To |
|---------|---------|-------------|
| `1` | Import FastAPI framework class | `fastapi` package (uv) |
| `3` | Import aggregated API router | `app/api/router.py` |
| `4` | Import cached settings loader | `app/core/config.py` |
| `5` | Import root response schema | `app/schemas/common.py` |
| `7` | Load configuration once | `.env` + OS env vars + defaults |
| `9–13` | Instantiate `FastAPI` ASGI app | Uvicorn server (port 8000) |
| `15` | Mount all `/api/v1/*` routes | `app/api/router.py` → `app/api/routes/health.py` |
| `18–20` | Define `GET /` endpoint | Browser, curl, frontend, `TestClient` |

---

## 2. Connectivity Diagram

### 2.1 Import / Module Connectivity (startup)

```mermaid
flowchart TD
    subgraph Runtime["ASGI Runtime / Uvicorn"]
        uvicorn["Uvicorn / fastapi CLI\n(listens :8000)"]
    end

    subgraph Entrypoint["app/main.py (this file)"]
        main["app = FastAPI()\nGET / root handler"]
    end

    subgraph Core["app/core/config.py"]
        cfg["Settings + get_settings()\nreads .env & env vars"]
    end

    subgraph API["app/api/"]
        router["app/api/router.py\n(api_router)"]
        deps["app/api/dependencies.py\n(SettingsDep)"]
        subgraph Routes["app/api/routes/"]
            health["app/api/routes/health.py\nGET /health"]
        end
    end

    subgraph Schemas["app/schemas/"]
        common["app/schemas/common.py\nMessageResponse, HealthResponse"]
    end

    subgraph Env["Configuration Sources"]
        osenv["OS environment variables"]
        envfile[".env (local, gitignored)"]
        ex[".env.example (committed template)"]
        defaults["Class defaults in config.py"]
    end

    subgraph Infra["Infrastructure"]
        docker["Docker / docker-compose.yml\napi + db services"]
        pg["Postgres 16 (db service:5432)"]
    end

    uvicorn -.->|"loads app.main:app"| main
    main -->|imports| router
    main -->|imports| cfg
    main -->|imports| common
    router -->|imports| health
    health -->|imports| common
    deps -->|imports| cfg
    cfg -->|reads at startup| osenv
    cfg -->|reads at startup| envfile
    cfg -.->|fallback| defaults
    docker -->|"api service mounts"| main
    docker -->|"db service"| pg
```

### 2.2 URL Path Connectivity

```
Client request
    │
    ▼
Uvicorn (:8000)                         app/main.py
    │                                  app.include_router(api_router,
    │                                      prefix="/api/v1")  ← mount point
    ▼                                  ──────────────────────────────
GET /  ────────────────────────────────► root() → {"message": "..."}
GET /api/v1/health ─────────────────────► router.py strips "/api/v1"
                                          │
                                          ▼
                                    app/api/routes/health.py
                                    router = APIRouter(prefix="/health")
                                    @router.get("")  → health_check()
                                          │
                                          ▼
                                    {"status": "ok"} (200 OK)
```

### 2.3 Request vs Startup Connectivity

| Phase | What runs | Connectivity established | When |
|-------|-----------|-------------------------|------|
| **Startup / import** | `app/main.py` top-level code | `app` object built, routers mounted, `settings` loaded from `.env`/env vars/defaults | Once, when server starts or tests import `app` |
| **Request** | Matching route handler only | `GET /` → `root()`; `GET /api/v1/health` → `health_check()` | Every HTTP request |

---

## 3. Configuration Connectivity (`Settings`)

`app/main.py` calls `get_settings()` at line 7. `get_settings` lives in `app/core/config.py` and is cached with `@lru_cache`, so it loads configuration **once** at startup.

**Priority order (highest wins):**

1. OS environment variables (e.g. `DEBUG=true uv run fastapi dev`)
2. `.env` file in project root
3. Class defaults in `app/core/config.py`

Mapped fields used by `main.py`:

| Setting | Source in `main.py` | Default | Used for |
|---------|---------------------|---------|----------|
| `app_name` | `settings.app_name` | `"AIO Chat Backend"` | FastAPI `title` (shown in `/docs`) |
| `app_version` | `settings.app_version` | `"0.1.0"` | FastAPI `version` |
| `debug` | `settings.debug` | `False` | FastAPI `debug` (tracebacks in errors) |
| `api_v1_prefix` | `settings.api_v1_prefix` | `"/api/v1"` | Router mount prefix |

`.env` variables (see `.env.example`):

```
ENVIRONMENT=production
APP_NAME="AIO Chat Backend"
APP_VERSION="0.1.0"
API_V1_PREFIX="/api/v1"
DEBUG=false

POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_DB=aio_chat
POSTGRES_PORT=5432
API_PORT=8000
```

`DATABASE_URL` is assembled in `docker-compose.yml` (line 32):

```
postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}
```

> Note: `DATABASE_URL` is injected into the `api` container but is **not yet read** by `app/main.py` or `config.py`. The `models/` and `services/` folders are empty placeholders for future database connectivity.

---

## 4. Network & Server Connectivity

### 4.1 Local development

```bash
uv sync                # install dependencies into .venv/
uv run fastapi dev     # dev server with auto-reload
```

- Binds to `127.0.0.1:8000` (localhost only)
- Auto-reloads on file changes
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

### 4.2 Production

```bash
uv run fastapi run     # production server, no auto-reload
```

- Binds to `0.0.0.0:8000` (accessible externally)

### 4.3 Docker connectivity (`docker-compose.yml`)

| Service | Image | Port mapping | Internal port | Notes |
|---------|-------|--------------|---------------|-------|
| `db` | `pgvector/pgvector:1.0.0-pg16-bookworm` | `${POSTGRES_PORT}:5432` (host:container) | `5432` | Postgres database |
| `api` | built from `Dockerfile` | `${API_PORT}:8000` | `8000` | FastAPI app |

**Inter-service connectivity:**
- The `api` container reaches Postgres at host `db` on port `5432` (Docker Compose service name).
- `depends_on: db: condition: service_healthy` ensures Postgres is ready (`pg_isready`) before `api` starts.
- The `api` container mounts `./app:/app/app` for live code reload in development.

**Container startup command (`docker-compose.yml` lines 39–44):**

- `ENVIRONMENT=development` → `fastapi dev app/main.py --host 0.0.0.0 --port 8000 --reload-dir /app/app`
- otherwise → `fastapi run app/main.py --host 0.0.0.0 --port 8000`

### 4.4 Dockerfile connectivity

```
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
EXPOSE 8000
```

- `EXPOSE 8000` documents the container port (must match docker-compose `API_PORT`).

---

## 5. Router & Endpoint Connectivity

`app/main.py` mounts `api_router` with `prefix="/api/v1"`. `api_router` aggregates feature routers.

Current routes:

| Method | Full path | Handler | Schema | Tags |
|--------|-----------|---------|--------|------|
| `GET` | `/` | `root()` in `app/main.py` | `MessageResponse` | `root` |
| `GET` | `/api/v1/health` | `health_check()` in `app/api/routes/health.py` | `HealthResponse` | `health` |
| `GET` | `/docs` | Swagger UI (auto) | — | — |
| `GET` | `/redoc` | ReDoc (auto) | — | — |
| `GET` | `/openapi.json` | OpenAPI spec (auto) | — | — |

Path assembly for health:

```
app/main.py       → prefix="/api/v1"
app/api/router.py → include_router(health.router)
app/api/routes/health.py → prefix="/health", @router.get("")
Result: GET /api/v1/health
```

`app/api/routes/health.py` uses `@router.get("")` (empty string) rather than `@router.get("/")` to avoid a trailing-slash redirect (`/api/v1/health` → `/api/v1/health/`).

---

## 6. Schema Connectivity

`app/main.py` imports `RootResponse` from `app/schemas/common.py`:

```python
class RootResponse(BaseModel):
    success: bool = True
    status_code: int = 200
    data: dict[str, Any] = {}
    meta_data: Optional[dict[str, Any]] = None
```

The `-> RootResponse` return annotation on `root()` does three things at once:
1. **Validates** the returned data matches `RootResponse`.
2. **Serializes** it to JSON: `{"success": true, "status_code": 200, "data": {"message": "Welcome to AIO Chat Backend!"}, "meta_data": null}`.
3. **Documents** the exact JSON schema in `/docs` and `/openapi.json`.

`HealthResponse` (used by `/api/v1/health`):

```python
class HealthResponse(BaseModel):
    status: str
```

---

## 7. Dependency Injection Connectivity

`app/api/dependencies.py` defines:

```python
from typing import Annotated
from fastapi import Depends
from app.core.config import Settings, get_settings

SettingsDep = Annotated[Settings, Depends(get_settings)]
```

This is **not yet imported** by `app/main.py`, but is ready for future routes:

```python
from app.api.dependencies import SettingsDep

@router.get("/info")
def info(settings: SettingsDep) -> dict[str, str]:
    return {"app": settings.app_name, "version": settings.app_version}
```

`Depends(get_settings)` tells FastAPI to call `get_settings()` (cached) and inject the `Settings` object into the route parameter before the handler runs.

---

## 8. Testing Connectivity

`tests/test_main.py` uses FastAPI's `TestClient`:

```python
from fastapi.testclient import TestClient
from app.main import app

self.client = TestClient(app)
self.client.get("/")          # → 200, {"message": "Welcome to AIO Chat Backend!"}
self.client.get("/api/v1/health")  # → 200, {"status": "ok"}
```

- `TestClient(app)` sends **simulated** HTTP requests directly into the `app` object in memory.
- **No real network port** and **no Uvicorn server** are needed.
- Tests run via: `uv run python -m unittest discover -s tests`

---

## 9. Future Connectivity Roadmap

Empty placeholder layers exist for extending connectivity:

| Layer | Folder | Purpose | Future connectivity |
|-------|--------|---------|---------------------|
| Models | `app/models/` | Database tables | SQLAlchemy/SQLModel models, `DATABASE_URL` from `config.py` |
| Services | `app/services/` | Business logic | LLM API calls (OpenAI/Gemini), chat persistence, token counting |
| Dependencies | `app/api/dependencies.py` | `Depends(...)` aliases | DB sessions, auth/current user, settings injection |

To add a new feature (e.g. `/api/v1/chat`):
1. Add schema in `app/schemas/chat.py`
2. Add logic in `app/services/chat.py`
3. Add route in `app/api/routes/chat.py`
4. Register in `app/api/router.py` via `api_router.include_router(chat.router)`
5. Add test in `tests/test_chat.py`

---

## 10. Commands Cheat Sheet

| Goal | Command |
|------|---------|
| Install / sync dependencies | `uv sync` |
| Start dev server (auto-reload) | `uv run fastapi dev` |
| Start production server | `uv run fastapi run` |
| Run all unit tests | `uv run python -m unittest discover -s tests` |
| Add a package | `uv add <package-name>` |
| Open Swagger UI (while running) | `http://127.0.0.1:8000/docs` |
| Open ReDoc | `http://127.0.0.1:8000/redoc` |
| Start full stack (api + db) | `docker compose up` |
| Stop full stack | `docker compose down` |

---

## 11. Key Files Summary

| File | Role in connectivity |
|------|---------------------|
| `app/main.py` | **Entry point** — creates `app`, mounts router, defines `GET /` |
| `app/core/config.py` | `Settings` + `get_settings()` — reads `.env`/env vars/defaults |
| `app/api/router.py` | Aggregates all feature routers into `api_router` |
| `app/api/routes/health.py` | `GET /health` (mounted at `/api/v1/health`) |
| `app/api/dependencies.py` | `SettingsDep` — ready for route dependency injection |
| `app/schemas/common.py` | `MessageResponse`, `HealthResponse` — JSON shapes |
| `pyproject.toml` | Declares `entrypoint = "app.main:app"` and dependencies |
| `.env.example` | Committed template of environment variables |
| `.env` | Local secrets (gitignored, not committed) |
| `docker-compose.yml` | Orchestrates `api` + `db` containers and ports |
| `Dockerfile` | Builds the `api` image, exposes port 8000 |
| `tests/test_main.py` | `TestClient` connectivity tests for `/` and `/api/v1/health` |
