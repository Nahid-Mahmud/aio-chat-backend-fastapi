# Personal AI Backend (FastAPI) — Complete Deep-Dive Guide (All WH Questions Answered)

This guide explains **every single file**, **every line of code**, and **every FastAPI concept** in `personal-ai-backend` from scratch.

For each file, we answer all core **WH questions**:

- **What** is it?
- **Why** does it exist? (and what problem happens without it?)
- **Where** does it live and where is it referenced?
- **When** does it run or get read?
- **Who** (or which tool) uses it?
- **How** does it work line-by-line (plus concrete examples & common mistakes)?

---

## Table of Contents

1. [FastAPI Foundations (If You're Brand New)](#1-fastapi-foundations-if-youre-brand-new)
2. [Project Overview & Folder Tree](#2-project-overview--folder-tree)
3. [Mermaid Diagrams (Relationships & Runtime Flows)](#3-mermaid-diagrams-relationships--runtime-flows)
4. [Every File Explained (Full WH Breakdown)](#4-every-file-explained-full-wh-breakdown)
   - [Root & Configuration Files](#41-root--configuration-files)
   - [Application Entry Point (`app/main.py`)](#42-application-entry-point)
   - [Core Layer (`app/core/config.py`)](#43-core-layer)
   - [API Layer (`app/api/router.py`, `health.py`, `dependencies.py`)](#44-api-layer)
   - [Schemas Layer (`app/schemas/common.py`)](#45-schemas-layer)
   - [Empty Packages & Placeholder Folders (`__init__.py`, `models/`, `services/`)](#46-empty-packages--placeholder-folders)
   - [Tests (`tests/test_main.py`)](#47-tests)
   - [Developer Tooling (`.agents/`)](#48-developer-tooling)
5. [Beginner WH FAQ (Common Questions & Gotchas)](#5-beginner-wh-faq-common-questions--gotchas)
6. [Step-by-Step Recipe: Adding a New Feature (`/api/v1/chat`)](#6-step-by-step-recipe-adding-a-new-feature-apiv1chat)
7. [Commands Cheat Sheet](#7-commands-cheat-sheet)

---

## 1. FastAPI Foundations (If You're Brand New)

Before diving into individual files, here is the mental model of the technologies used in this repo:

| Term                                 | What Is It?                                                                                                                                                       | Why Is It Used Here?                                                                                                           |
| :----------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------- |
| **FastAPI**                          | A modern Python web framework for building HTTP APIs.                                                                                                             | Fast to write, fast to run, uses standard Python type hints to validate data and auto-generate API docs.                       |
| **ASGI & Uvicorn**                   | **ASGI** is the Python standard for async web servers. **Uvicorn** is the server program that listens on a port (e.g. `8000`) and hands HTTP requests to FastAPI. | Python code alone doesn't listen on network sockets — Uvicorn receives the HTTP request and calls your `app` in `app/main.py`. |
| **Pydantic**                         | A data validation and serialization library used inside FastAPI.                                                                                                  | Turns JSON into typed Python objects (and Python objects back into JSON) while catching wrong types automatically.             |
| **Pydantic Settings**                | An extension of Pydantic (`pydantic_settings`) for app configuration.                                                                                             | Safely reads `.env` files and OS environment variables into typed Python fields.                                               |
| **OpenAPI / Swagger UI**             | A standard JSON format describing every endpoint, input, and output.                                                                                              | FastAPI automatically generates `/openapi.json`, `/docs` (interactive Swagger UI), and `/redoc`.                               |
| **uv**                               | A very fast Python package and project manager.                                                                                                                   | Reads `pyproject.toml`, resolves exact versions into `uv.lock`, manages `.venv/`, and runs commands via `uv run`.              |
| **Dependency Injection (`Depends`)** | A pattern where FastAPI automatically creates/fetches shared objects (settings, DB sessions, current user) and passes them into route functions.                  | Keeps routes clean, avoids duplicated setup code, and makes unit testing easy.                                                 |

### When Does Code Execute? (Crucial Concept!)

New developers often confuse **when** things run. There are **3 distinct phases**:

1. **Install / Setup Time** — When you run `uv sync`, `uv` reads `pyproject.toml` and `uv.lock` to install packages into `.venv/`.
2. **Import / Startup Time** — When you run `uv run fastapi dev` (or when tests do `from app.main import app`), Python executes top-level code in `app/main.py`, `app/core/config.py`, `app/api/router.py`, and `app/api/routes/health.py` **once** to build the app and register all routes.
3. **Request Time** — Every time a client sends an HTTP request like `GET /api/v1/health`, FastAPI runs **only** the matching route function (like `health_check()`), plus any `Depends(...)` dependencies attached to it.

---

## 2. Project Overview & Folder Tree

This project (`personal-ai-backend` / `AIO Chat Backend`) is a clean FastAPI starter skeleton. Currently it serves two endpoints:

| Method | Full URL         | Handler                                        | Response Body                                | HTTP Status |
| :----- | :--------------- | :--------------------------------------------- | :------------------------------------------- | :---------- |
| `GET`  | `/`              | `root()` in `app/main.py`                      | `{"message": "Welcome to AIO Chat Backend"}` | `200 OK`    |
| `GET`  | `/api/v1/health` | `health_check()` in `app/api/routes/health.py` | `{"status": "ok"}`                           | `200 OK`    |

Plus 3 built-in documentation endpoints generated automatically by FastAPI:

- `GET /docs` — Interactive Swagger UI (try calling endpoints in your browser)
- `GET /redoc` — Clean read-only documentation UI
- `GET /openapi.json` — Raw OpenAPI 3.x specification JSON

```text
personal-ai-backend/
├── .agents/                    # Local AI assistant skills (ignored by FastAPI runtime)
├── .env.example                # Template showing supported environment variables
├── .gitignore                  # Rules telling Git which files not to commit
├── pyproject.toml              # Project metadata, Python version, deps, FastAPI entrypoint
├── README.md                   # Short project title
├── uv.lock                     # Auto-generated exact dependency lockfile
├── app/                        # Main Python application package
│   ├── __init__.py             # Marks `app` as a Python package
│   ├── main.py                 # Creates the FastAPI `app`, attaches routers, defines `/`
│   ├── api/                    # Everything related to HTTP routes & dependencies
│   │   ├── __init__.py         # Marks `app.api` as a Python package
│   │   ├── dependencies.py     # Reusable FastAPI `Depends(...)` aliases (`SettingsDep`)
│   │   ├── router.py           # Aggregates all feature routers into `api_router`
│   │   └── routes/             # Feature-specific route files
│   │       ├── __init__.py     # Marks `app.api.routes` as a Python package
│   │       └── health.py       # Defines `GET /health` (mounted at `/api/v1/health`)
│   ├── core/                   # App-wide infrastructure & config
│   │   ├── __init__.py         # Marks `app.core` as a Python package
│   │   └── config.py           # `Settings` class & cached `get_settings()` helper
│   ├── models/                 # Empty placeholder for database models (tables)
│   │   └── __init__.py         # Marks `app.models` as a Python package
│   ├── schemas/                # Pydantic request/response JSON shapes
│   │   ├── __init__.py         # Marks `app.schemas` as a Python package
│   │   └── common.py           # `MessageResponse` and `HealthResponse`
│   └── services/               # Empty placeholder for business logic / AI calls
│       └── __init__.py         # Marks `app.services` as a Python package
└── tests/                      # Automated tests
    ├── __init__.py             # Marks `tests` as a Python package
    └── test_main.py            # `unittest` + `TestClient` tests for `/` & `/api/v1/health`
```

---

## 3. Mermaid Diagrams (Relationships & Runtime Flows)

### 3.1 File & Import Relationship Map

- **Solid arrows (`-->`)** = actual Python `import` statements in the code right now.
- **Dashed arrows (`-.->`)** = config/tool pointers, runtime file reads, or planned future connections.

```mermaid
flowchart TD
    subgraph Root["Project Root & Config"]
        pyproject["pyproject.toml\n(entrypoint: app.main:app)"]
        uvlock["uv.lock\n(pinned versions)"]
        envex[".env.example\n(committed template)"]
        env[".env\n(local secrets, NOT in git)"]
        gitignore[".gitignore"]
        readme["README.md"]
    end

    subgraph AppPkg["app/ (Application Package)"]
        main["app/main.py\n(FastAPI instance + GET /)"]

        subgraph Core["app/core/"]
            config["app/core/config.py\n(Settings + get_settings)"]
        end

        subgraph API["app/api/"]
            router["app/api/router.py\n(api_router)"]
            deps["app/api/dependencies.py\n(SettingsDep)"]
            subgraph Routes["app/api/routes/"]
                health["app/api/routes/health.py\n(router + GET /health)"]
            end
        end

        subgraph Schemas["app/schemas/"]
            common["app/schemas/common.py\n(MessageResponse, HealthResponse)"]
        end

        subgraph Future["Empty Placeholder Layers"]
            models["app/models/__init__.py\n(future DB tables)"]
            services["app/services/__init__.py\n(future business logic)"]
        end
    end

    subgraph Tests["tests/"]
        test_main["tests/test_main.py\n(TestMainRoutes)"]
    end

    %% Tool & config connections
    pyproject -.->|"tells FastAPI CLI to load"| main
    uvlock -.->|"locks exact versions for"| pyproject
    envex -.->|"you copy this to create"| env
    env -.->|"read at startup by"| config
    gitignore -.->|"keeps out of Git"| env

    %% Python imports
    main -->|"imports api_router"| router
    main -->|"imports get_settings"| config
    main -->|"imports MessageResponse"| common

    router -->|"imports health"| health
    health -->|"imports HealthResponse"| common

    deps -->|"imports Settings, get_settings"| config
    deps -.->|"ready to inject into future routes"| health

    test_main -->|"imports app"| main

    %% Future growth
    health -.->|"future routes call"| services
    services -.->|"future logic reads/writes"| models
```

---

### 3.2 Startup Time vs Request Time (`GET /api/v1/health`)

```mermaid
sequenceDiagram
    autonumber
    participant Dev as Developer / Server
    participant CLI as FastAPI CLI (Uvicorn)
    participant Main as app/main.py
    participant Config as app/core/config.py
    participant Router as app/api/router.py
    participant Health as app/api/routes/health.py
    participant Schema as app/schemas/common.py
    participant Client as Browser / curl / Frontend

    rect rgb(235, 245, 255)
        Note over Dev,Health: PHASE A — STARTUP / IMPORT TIME (happens ONCE)
        Dev->>CLI: uv run fastapi dev
        CLI->>Main: Read pyproject.toml -> import app.main:app
        Main->>Config: settings = get_settings()
        Config-->>Main: Cached Settings object (from .env + defaults)
        Main->>Main: app = FastAPI(title, version, debug)
        Main->>Router: import api_router
        Router->>Health: import health.router (prefix="/health")
        Main->>Main: app.include_router(api_router, prefix="/api/v1")
        CLI-->>Dev: Listening on http://127.0.0.1:8000
    end

    rect rgb(235, 255, 240)
        Note over Client,Schema: PHASE B — REQUEST TIME (happens on EVERY call)
        Client->>CLI: GET /api/v1/health
        CLI->>Main: Dispatch to FastAPI app
        Main->>Router: Strip "/api/v1", forward "/health"
        Router->>Health: Match prefix "/health" + GET ""
        Health->>Schema: Create HealthResponse(status="ok")
        Schema-->>Main: Validate & serialize -> {"status": "ok"}
        Main-->>CLI: HTTP 200 OK + JSON body
        CLI-->>Client: {"status": "ok"}
    end
```

---

### 3.3 Configuration & Dependency Injection Flow

```mermaid
flowchart LR
    osenv["OS Environment Vars\n(highest priority)"] --> settings["Settings(BaseSettings)\napp/core/config.py"]
    envfile[".env file\n(second priority)"] --> settings
    defaults["Class Defaults\n(lowest priority)"] --> settings
    settings --> cache["get_settings()\n@lru_cache (runs once)"]
    cache -->|"direct call at startup"| main["app/main.py\ntitle, version, debug, api_v1_prefix"]
    cache -->|"wrapped in Depends()"| dep["SettingsDep\napp/api/dependencies.py"]
    dep -.->|"auto-injected parameter\nfor future routes"| future_route["Any route handler\n(settings: SettingsDep)"]
```

---

### 3.4 How Testing Works (`tests/test_main.py`)

```mermaid
sequenceDiagram
    participant Runner as unittest runner
    participant Test as TestMainRoutes (test_main.py)
    participant TC as TestClient(app)
    participant App as FastAPI app (in memory)

    Runner->>Test: Run setUp()
    Test->>TC: self.client = TestClient(app)
    Runner->>Test: Run test_health()
    Test->>TC: self.client.get("/api/v1/health")
    TC->>App: Simulated HTTP request (NO real port / NO Uvicorn!)
    App-->>TC: HTTP 200 + {"status": "ok"}
    TC-->>Test: response object
    Test->>Test: assertEqual(status_code, 200)
    Test->>Test: assertEqual(json(), {"status": "ok"})
```

---

### 3.5 Layered Architecture (How Future Features Fit In)

```mermaid
flowchart TD
    client["HTTP Client (Frontend / Mobile / curl)"] --> routes["Routes Layer\napp/api/routes/*.py\n(handle URL, HTTP method, status codes)"]
    routes --> deps["Dependencies Layer\napp/api/dependencies.py\n(auth, settings, DB session)"]
    routes --> schemas["Schemas Layer\napp/schemas/*.py\n(validate JSON input & output)"]
    routes --> services["Services Layer\napp/services/*.py\n(AI calls, business rules)"]
    services --> models["Models Layer\napp/models/*.py\n(database tables & queries)"]
    deps --> core["Core Layer\napp/core/config.py\n(app settings & env vars)"]
```

---

## 4. Every File Explained (Full WH Breakdown)

### 4.1 Root & Configuration Files

#### `pyproject.toml`

```toml
[project]
name = "personal-ai-backend"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "fastapi[standard]>=0.168.3",
]

[tool.fastapi]
entrypoint = "app.main:app"
```

- **What:** The single standard configuration file for a modern Python project (replaces older `requirements.txt` + `setup.py`).
- **Why:** Declares what Python version you need, what libraries to install, and where FastAPI can find your app object.
- **Where:** Project root (`personal-ai-backend/pyproject.toml`).
- **When:** Read whenever you run `uv sync`, `uv add`, `uv run`, or `fastapi dev` / `fastapi run`.
- **Who uses it:** `uv`, Python packaging tools, and the FastAPI CLI.
- **How each line works:**
  - `name = "personal-ai-backend"` — Package name for the project.
  - `version = "0.1.0"` — Project version.
  - `requires-python = ">=3.12"` — Prevents accidentally running with older Python (like 3.10) that may lack newer features.
  - `"fastapi[standard]>=0.168.3"` — The `[standard]` extra is a bundle. Instead of only installing bare FastAPI, it also installs **Uvicorn** (server), **fastapi-cli** (`fastapi dev`), **pydantic-settings** (used in `config.py`), **httpx** (used by `TestClient`), and **email-validator** / templates / etc.
  - `[tool.fastapi]` → `entrypoint = "app.main:app"` — Means: _"look inside module `app.main` (file `app/main.py`) and grab the variable named `app`."_ Without this, you'd have to type `uv run fastapi dev app/main.py` every time.

---

#### `uv.lock`

- **What:** A ~323 KB auto-generated lockfile listing the **exact** resolved versions and download hashes of FastAPI and every library FastAPI depends on.
- **Why:** `pyproject.toml` only says `>=0.168.3` (a range). Without a lockfile, your laptop might get version `0.168.3` and a server next month might get `0.175.0` and break. `uv.lock` guarantees everyone gets identical dependencies.
- **Where:** Project root.
- **When:** Updated automatically when you run `uv add <pkg>`, `uv remove <pkg>`, or `uv lock`. Read when you run `uv sync`.
- **Who uses it:** `uv` (and Git commits it so teammates get the exact same environment).
- **How to handle it:** Never edit it by hand. Commit it to Git.

---

#### `.env.example`

```dotenv
APP_NAME="AIO Chat Backend"
APP_VERSION="0.1.0"
API_V1_PREFIX="/api/v1"
DEBUG=false
```

- **What:** A sample environment variable file with safe placeholder/default values.
- **Why:** Real `.env` files often contain secrets (API keys, database passwords) and must **never** be committed to Git. `.env.example` lets teammates know which variables exist without leaking secrets.
- **Where:** Project root.
- **When:** Used during project setup when a developer copies it: `cp .env.example .env`.
- **Who uses it:** Developers and deployment docs. FastAPI does **not** read `.env.example` directly — it reads `.env`!
- **How it maps to code:** Notice the names are `UPPER_SNAKE_CASE` (`APP_NAME`, `API_V1_PREFIX`). In `app/core/config.py`, the fields are `lower_snake_case` (`app_name`, `api_v1_prefix`). Pydantic Settings matches them **case-insensitively**.

---

#### `.gitignore`

- **What:** A list of filename patterns telling Git what to ignore.
- **Why:** Prevents accidentally committing:
  - Generated cache files (`__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`)
  - Your local virtual environment (`.venv/`, `venv/`) — huge and OS-specific
  - Secrets (`.env`, `.env.*`, `*.pem`, `*.key`)
  - Local logs & SQLite databases (`*.log`, `*.db`, `*.sqlite3`)
  - Editor & OS clutter (`.vscode/`, `.idea/`, `.DS_Store`, `Thumbs.db`)
- **Where:** Project root.
- **When:** Every time you run `git status`, `git add`, or `git commit`.
- **Who uses it:** Git.
- **How the sneaky rule works:**
  ```gitignore
  .env
  .env.*
  !.env.example
  ```

  - Line 1 ignores `.env`.
  - Line 2 ignores `.env.local`, `.env.prod`, etc.
  - Line 3 starts with `!`, which **negates** the rule so `.env.example` _is_ tracked by Git!

---

#### `README.md`

```markdown
# aio-chat-backend-fastapi
```

- **What:** The Markdown overview file shown on the project's repository page.
- **Why:** Gives humans a quick intro to the repo. Right now it only has the title; you can later add setup steps, env vars, and API usage examples.
- **Where:** Project root.
- **When:** Viewed by developers on GitHub/GitLab or in their editor.
- **Who uses it:** Humans (not Python or FastAPI).

---

### 4.2 Application Entry Point

#### `app/main.py`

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
    return MessageResponse(message="Welcome to AIO Chat Backend")
```

- **What:** The **main entry point** of the backend. It creates the `FastAPI` application object (`app`), plugs in routers, and defines the root `/` endpoint.
- **Why:** FastAPI/Uvicorn needs one central ASGI object (`app`) to route all incoming HTTP requests through.
- **Where:** `app/main.py`. Referenced by `pyproject.toml` (`app.main:app`) and `tests/test_main.py` (`from app.main import app`).
- **When:** Top-level code runs **once** at startup/import time. `root()` runs **only** when a client requests `GET /`.
- **Who uses it:** Uvicorn / FastAPI CLI (in dev/prod) and `TestClient` (in tests).
- **How each line works:**
  1. `from fastapi import FastAPI` — Imports the framework class.
  2. `from app.api.router import api_router` — Imports the combined router containing all `/api/v1/...` routes.
  3. `from app.core.config import get_settings` — Imports the cached settings loader.
  4. `from app.schemas.common import MessageResponse` — Imports the Pydantic response schema for `/`.
  5. `settings = get_settings()` — Loads configuration values from env vars / `.env` / defaults.
  6. `app = FastAPI(title=..., version=..., debug=...)` — Creates the app instance:
     - `title` sets the header shown in `/docs`.
     - `version` sets the version badge shown in `/docs`.
     - `debug=True` shows detailed error tracebacks in HTTP responses during development (keep `False` in production so internals don't leak!).
  7. `app.include_router(api_router, prefix=settings.api_v1_prefix)` — Mounts every route inside `api_router` under `/api/v1`.
     - So if `health.py` defines `/health`, it becomes `/api/v1/health`.
     - Using a prefix makes future API versioning (`/api/v2`) effortless.
  8. `@app.get("/", tags=["root"])` — Tells FastAPI: _"When an HTTP `GET` request arrives for `/`, call the function below."_ `tags=["root"]` groups it under a `"root"` section in Swagger UI (`/docs`).
  9. `def root() -> MessageResponse:` — The return annotation `-> MessageResponse` does **3 jobs at once**:
     - Validates the returned data matches `MessageResponse` (`message: str`).
     - Converts it to JSON (`{"message": "Welcome to AIO Chat Backend"}`).
     - Documents the exact JSON schema in `/docs` and `/openapi.json`.
- **Common beginner mistake:** Returning a dict with a typo like `{"msg": "hi"}` when the return type is `MessageResponse` — FastAPI will catch it and raise a validation error (`ResponseValidationError`) instead of silently sending broken JSON to the frontend!

---

### 4.3 Core Layer

#### `app/core/config.py`

```python
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AIO Chat Backend"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    debug: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

- **What:** Centralized, type-safe application configuration loader.
- **Why:** Instead of scattering raw `os.getenv("DEBUG")` calls everywhere (which always return strings or `None`, leading to bugs like `bool("false") == True`!), `Settings` parses and validates every config value in **one** place.
- **Where:** `app/core/config.py`. Imported by `app/main.py` and `app/api/dependencies.py`.
- **When:** `get_settings()` actually constructs `Settings()` the **first** time it is called (at startup when `app/main.py` runs `settings = get_settings()`). Every subsequent call returns the cached object instantly.
- **Who uses it:** `app/main.py` directly, and future route handlers via `SettingsDep`.
- **How each line works:**
  - `class Settings(BaseSettings):` — Inheriting from `BaseSettings` gives it automatic env var & `.env` loading.
  - **Priority order (highest wins):**
    1. OS environment variables (e.g., `DEBUG=true uv run fastapi dev`)
    2. Values inside `.env`
    3. Default values written in the class (e.g., `debug: bool = False`)
  - `env_file=".env"` — Tells Pydantic to load `.env` from the current working directory if it exists. (If `.env` doesn't exist, it does **not** crash — it just falls back to OS env vars and defaults!)
  - `env_file_encoding="utf-8"` — Safely reads UTF-8 characters (like accents/emojis).
  - `extra="ignore"` — If `.env` contains extra variables not defined in `Settings` (e.g., `OPENAI_API_KEY` added by another tool), Pydantic ignores them instead of raising an error.
  - `debug: bool = False` — Automatically converts `"false"`, `"0"`, `"no"` → Python `False`, and `"true"`, `"1"`, `"yes"` → Python `True`. If someone writes `DEBUG=banana`, Pydantic immediately raises a clear validation error at startup!
  - `@lru_cache` — From Python's built-in `functools`. "Least Recently Used cache" remembers the return value of `get_settings()`. Because `get_settings()` takes no arguments, it runs **once** and reuses the same `Settings` instance forever (until the server restarts).

---

### 4.4 API Layer

#### `app/api/router.py`

```python
from fastapi import APIRouter

from app.api.routes import health

api_router = APIRouter()
api_router.include_router(health.router)
```

- **What:** A central aggregator router that collects all feature routers under `app/api/routes/`.
- **Why:** Right now there is only 1 route file (`health.py`). When your app grows to 15 route files (`auth.py`, `users.py`, `chat.py`, `messages.py`, `files.py`, etc.), `app/main.py` stays tiny and clean — it only includes `api_router` once!
- **Where:** `app/api/router.py`. Imported by `app/main.py`.
- **When:** Runs once at startup/import time.
- **Who uses it:** `app/main.py`.
- **How it works:**
  - `api_router = APIRouter()` creates an empty router container.
  - `api_router.include_router(health.router)` registers all routes from `health.py` inside `api_router`.
  - Then `app/main.py` mounts `api_router` with `prefix="/api/v1"`.

---

#### `app/api/routes/health.py`

```python
from fastapi import APIRouter

from app.schemas.common import HealthResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")
```

- **What:** Defines the health-check endpoint (`GET /api/v1/health`).
- **Why:** Every production backend needs a lightweight health endpoint so Docker, Kubernetes, load balancers, uptime monitors, and _you_ can quickly check if the API is alive and responding.
- **Where:** `app/api/routes/health.py`. Imported by `app/api/router.py`.
- **When:** `router` is created once at startup. `health_check()` runs on **every** `GET /api/v1/health` request.
- **Who uses it:** Monitoring tools, deployment platforms, frontend startup checks, and `tests/test_main.py`.
- **How the URL path is assembled:**
  ```text
  app/main.py     → app.include_router(api_router, prefix="/api/v1")
  health.py       → router = APIRouter(prefix="/health", tags=["health"])
  health.py       → @router.get("")
  ─────────────────────────────────────────────────────────────────────
  Combined URL    → GET /api/v1/health
  ```
- **Why `@router.get("")` instead of `@router.get("/")`?**
  - If you wrote `@router.get("/")`, the full path would become `/api/v1/health/` (with a trailing slash). Calling `/api/v1/health` would trigger a `307 Temporary Redirect` to `/api/v1/health/`. Using `""` matches `/api/v1/health` directly with `200 OK`!
- **Why `tags=["health"]`?**
  - Groups all endpoints in this router under the **"health"** section in Swagger UI (`/docs`).

---

#### `app/api/dependencies.py`

```python
from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings

SettingsDep = Annotated[Settings, Depends(get_settings)]
```

- **What:** Defines reusable **FastAPI Dependency Injection** type aliases.
- **Why:**
  1. Avoids repeating `settings: Annotated[Settings, Depends(get_settings)]` in every route file — you just write `settings: SettingsDep`.
  2. Makes **testing** cleaner: tests can replace `get_settings` via `app.dependency_overrides[get_settings] = fake_settings` without editing any route or `.env` file!
- **Where:** `app/api/dependencies.py`. Currently **not imported anywhere yet** — it is intentionally set up as a ready-to-use building block for your future routes.
- **When:** Executed at request time for any route that declares a `settings: SettingsDep` parameter.
- **Who uses it:** Future route functions in `app/api/routes/*.py`.
- **How `Annotated[Settings, Depends(get_settings)]` breaks down:**
  - `Settings` → Tells Python & your editor (VS Code/Pyright/Mypy) the **type** of the parameter (so you get autocomplete like `settings.app_name`!).
  - `Depends(get_settings)` → Tells FastAPI: _"Before running this route function, call `get_settings()` and pass its return value into this parameter."_
  - `Annotated[...]` → Standard Python wrapper (from `typing`) that attaches FastAPI's `Depends(...)` metadata _next to_ the type hint cleanly.
- **Example of using it in a future route:**

  ```python
  from app.api.dependencies import SettingsDep

  @router.get("/info")
  def info(settings: SettingsDep) -> dict[str, str]:
      return {"app": settings.app_name, "version": settings.app_version}
  ```

---

### 4.5 Schemas Layer

#### `app/schemas/common.py`

```python
from typing import Any, Optional
from pydantic import BaseModel


class MessageResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str


class RootResponse(BaseModel):
    success: bool = True
    status_code: int = 200
    data: dict[str, Any] = {}
    meta_data: Optional[dict[str, Any]] = None
```

- **What:** Shared **Pydantic schemas** defining exact JSON shapes for API responses.
- **Why:**
  - **Contract:** Guarantees your API always returns the promised fields and types.
  - **Security:** If you later pass a database object containing a `password_hash` field into a response model that doesn't declare `password_hash`, FastAPI automatically **strips** it out before sending the response.
  - **Documentation:** Automatically generates exact example JSON and field types in `/docs` and `/openapi.json`.
- **Where:** `app/schemas/common.py`.
  - `MessageResponse` is imported by `app/main.py`.
  - `RootResponse` is imported by `app/main.py` (used by `root()`).
  - `HealthResponse` is imported by `app/api/routes/health.py`.
- **When:** Class definitions load once at startup; instantiation (`HealthResponse(status="ok")`) and validation happen on every request.
- **Who uses it:** FastAPI (validation, JSON serialization, OpenAPI generation) and your route functions.
- **Why is it named `common.py`?** Because `MessageResponse` and `HealthResponse` are generic, reusable shapes not tied to a specific feature like `chat.py` or `user.py`.

---

### 4.6 Empty Packages & Placeholder Folders

Every empty `__init__.py` file exists for a specific reason in Python:

| File                         | What Is Inside | Why It Exists                                                                                                                                           |
| :--------------------------- | :------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `app/__init__.py`            | Empty          | Tells Python `app` is a regular package so imports like `from app.main import app` work cleanly.                                                        |
| `app/core/__init__.py`       | Empty          | Marks `app.core` as a package (`from app.core.config import ...`).                                                                                      |
| `app/api/__init__.py`        | Empty          | Marks `app.api` as a package (`from app.api.router import ...`).                                                                                        |
| `app/api/routes/__init__.py` | Empty          | Marks `app.api.routes` as a package (`from app.api.routes import health`).                                                                              |
| `app/schemas/__init__.py`    | Empty          | Marks `app.schemas` as a package (`from app.schemas.common import ...`).                                                                                |
| `app/models/__init__.py`     | Empty          | **Placeholder folder** for future **database models** (e.g., SQLAlchemy / SQLModel classes representing tables like `User`, `Conversation`, `Message`). |
| `app/services/__init__.py`   | Empty          | **Placeholder folder** for future **business logic** (e.g., calling Gemini/OpenAI APIs, saving chat history, token counting).                           |
| `tests/__init__.py`          | Empty          | Marks `tests` as a package so `python -m unittest discover -s tests` reliably finds test modules.                                                       |

> **Golden Rule — `models/` vs `schemas/` vs `services/` vs `routes/`:**
>
> - **Routes** (`app/api/routes/`): _"What URL was called, what HTTP status code do we return?"_ (keep thin!)
> - **Schemas** (`app/schemas/`): _"What does the incoming/outgoing JSON look like?"_ (Pydantic `BaseModel`)
> - **Services** (`app/services/`): _"What actual work does the app do?"_ (AI logic, calculations, external API calls)
> - **Models** (`app/models/`): _"How is data stored in the database?"_ (DB tables & columns)

---

### 4.7 Tests

#### `tests/test_main.py`

```python
import unittest

from fastapi.testclient import TestClient

from app.main import app


class TestMainRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_root(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"message": "Welcome to AIO Chat Backend"})

    def test_health(self) -> None:
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
```

- **What:** Automated unit tests verifying both current endpoints.
- **Why:** Lets you refactor or add new features and immediately confirm you didn't break existing routes.
- **Where:** `tests/test_main.py`.
- **When:** Whenever you manually run `uv run python -m unittest discover -s tests` (or in CI/CD before deploying).
- **Who uses it:** Developers and automated pipelines.
- **How it works:**
  - `unittest.TestCase`: Built into Python's standard library — no extra test framework needed.
  - `TestClient(app)`: Provided by FastAPI (uses `httpx` under the hood). It sends fake HTTP requests directly into your `app` in memory — **no real network port or Uvicorn server is needed**, so tests run in milliseconds!
  - `setUp(self)`: Automatically runs before _each_ `test_*` method so every test starts with a clean `self.client`.
  - `test_root` / `test_health`: Call `GET /` and `GET /api/v1/health`, then assert both the HTTP status code (`200`) and exact JSON response body.

---

### 4.8 Developer Tooling

#### `.agents/`

- **What:** Local AI agent skill definitions (e.g., `fastapi` and `library-skills`).
- **Why:** Helps coding assistants follow up-to-date FastAPI best practices when working in this repo.
- **Where:** `.agents/skills/`.
- **When / Who:** Used only by AI coding tools — **never** imported, served, or executed by FastAPI at runtime.

---

## 5. Beginner WH FAQ (Common Questions & Gotchas)

### Q1: What is the difference between `FastAPI()` and `APIRouter()`?

- `FastAPI()` (in `app/main.py`) is the **whole web application**. There is usually only **one** per project.
- `APIRouter()` (in `router.py` and `health.py`) is a **mini-router** used to organize endpoints by feature into separate files. You plug routers into `app` using `app.include_router(...)`.

### Q2: Why does `health_check()` return `HealthResponse(status="ok")` instead of `{"status": "ok"}`?

- Returning `HealthResponse(status="ok")` gives you editor autocomplete, immediate type checking if you misspell a field name (e.g., `statuz="ok"` fails loudly), and clear documentation in `/docs`.

### Q3: What is the difference between `def foo() -> HealthResponse:` and `@router.get("", response_model=HealthResponse)`?

- In modern FastAPI (with Python 3.12+), writing the return type annotation `-> HealthResponse` works just like `response_model=HealthResponse` **and** keeps Python type checkers (Mypy/Pyright) happy too. You don't need to repeat both when they're the same type.

### Q4: What happens if I edit `.env` while `fastapi dev` is running?

- Because `get_settings()` is wrapped in `@lru_cache`, the values are cached in memory for the lifetime of the Python process.
- With `fastapi dev`, Uvicorn watches `.py` files for auto-reload, not always `.env`. Restart `fastapi dev` (Ctrl+C, then run again) if a `.env` change doesn't seem to apply.

### Q5: What happens if `.env` has a typo?

- Wrong variable name (e.g., `APP_NMAE="Test"`): Silently ignored because `extra="ignore"`. The app keeps using the default `"AIO Chat Backend"`.
- Wrong value type (e.g., `DEBUG=maybe`): Raises a Pydantic `ValidationError` immediately at startup telling you `DEBUG` could not be parsed as a boolean.

### Q6: Should I write `def` or `async def` for FastAPI routes?

- If your route does **blocking/sync** work (or just returns a simple object like `health_check()`), use regular **`def`** — FastAPI automatically runs `def` routes in a threadpool so they don't block other requests.
- If your route uses `await` (e.g., calling an async HTTP client to an LLM API or an async database driver), use **`async def`**.

### Q7: What is the difference between `fastapi dev` and `fastapi run`?

- `uv run fastapi dev`: **Development mode** — enables auto-reload on file changes, listens on `127.0.0.1:8000` (localhost only).
- `uv run fastapi run`: **Production mode** — disables auto-reload, binds to `0.0.0.0:8000` (accessible externally in containers/servers).

### Q8: Why is `API_V1_PREFIX` in `.env` instead of hardcoded?

- Hardcoding `"/api/v1"` works too, but putting it in `Settings` lets you change the prefix in one place (or per environment/deployment) without touching `app/main.py`.

---

## 6. Step-by-Step Recipe: Adding a New Feature (`/api/v1/chat`)

Here is exactly how every layer of this project works together when you add a real endpoint:

1. **Create schema** — `app/schemas/chat.py`:

   ```python
   from pydantic import BaseModel

   class ChatRequest(BaseModel):
       prompt: str

   class ChatResponse(BaseModel):
       reply: str
   ```

2. **Create service** — `app/services/chat.py`:
   ```python
   def generate_reply(prompt: str) -> str:
       return f"You said: {prompt}"
   ```
3. **Create route** — `app/api/routes/chat.py`:

   ```python
   from fastapi import APIRouter

   from app.schemas.chat import ChatRequest, ChatResponse
   from app.services.chat import generate_reply

   router = APIRouter(prefix="/chat", tags=["chat"])

   @router.post("")
   def chat(payload: ChatRequest) -> ChatResponse:
       return ChatResponse(reply=generate_reply(payload.prompt))
   ```

4. **Register route** — edit `app/api/router.py`:

   ```python
   from fastapi import APIRouter

   from app.api.routes import chat, health

   api_router = APIRouter()
   api_router.include_router(health.router)
   api_router.include_router(chat.router)
   ```

5. **Write test** — `tests/test_chat.py`:

   ```python
   import unittest
   from fastapi.testclient import TestClient
   from app.main import app

   class TestChatRoutes(unittest.TestCase):
       def setUp(self) -> None:
           self.client = TestClient(app)

       def test_chat(self) -> None:
           response = self.client.post("/api/v1/chat", json={"prompt": "hi"})
           self.assertEqual(response.status_code, 200)
           self.assertEqual(response.json(), {"reply": "You said: hi"})
   ```

---

## 7. Commands Cheat Sheet

| Goal                                                     | Command                                       |
| :------------------------------------------------------- | :-------------------------------------------- |
| Install/sync dependencies                                | `uv sync`                                     |
| Start dev server (with auto-reload)                      | `uv run fastapi dev`                          |
| Start production server                                  | `uv run fastapi run`                          |
| Run all unit tests                                       | `uv run python -m unittest discover -s tests` |
| Add a new package (updates `pyproject.toml` + `uv.lock`) | `uv add <package-name>`                       |
| Open Swagger UI (while dev server runs)                  | `http://127.0.0.1:8000/docs`                  |
| Open ReDoc (while dev server runs)                       | `http://127.0.0.1:8000/redoc`                 |
