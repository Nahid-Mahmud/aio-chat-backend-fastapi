# How `database.py` Connects to `main.py` (and Dependency Injection)

This guide explains the core backend concepts behind how your FastAPI app connects to the database, using your actual project files as examples.

---

## The Big Picture

Think of your backend like a **restaurant**:

- **`app/main.py`** — the **front door** of the restaurant.
- **`app/api/router.py`** — the **hallway sign** directing guests to the right counter.
- **`app/api/routes/health.py`** — the **counter** that handles a specific request (like `/health/db`).
- **`app/core/database.py`** — the **storage room / fridge** where your data lives.
- **`app/api/dependencies.py`** — the **waiter** who fetches what a counter needs, hands it over, and cleans up afterward.

```mermaid
flowchart LR
    main["app/main.py<br/>(front door)"] --> router["app/api/router.py<br/>(hallway)"]
    router --> health["app/api/routes/health.py<br/>(endpoint)"]
    health --> deps["app/api/dependencies.py<br/>(waiter: get_db / DbDep)"]
    deps --> db["app/core/database.py<br/>(engine / SessionLocal)"]
```

So **`database.py` is connected to `main.py` indirectly** through this chain of imports and FastAPI's dependency injection.

---

## 1. Modules and Routers (Why Everything Isn't in `main.py`)

In Python, a **module** is just a `.py` file. When one file runs `from ... import ...`, it reuses code from another file instead of putting everything into one giant script.

FastAPI uses a **router** (`APIRouter`) to group related URLs into separate files:

1. In `app/api/routes/health.py`, a router groups the `/health` and `/health/db` endpoints:
   ```python
   router = APIRouter(prefix="/health", tags=["health"])
   ```
2. In `app/api/router.py`, that router is plugged into a central `api_router`:
   ```python
   api_router = APIRouter()
   api_router.include_router(health.router)
   ```
3. In `app/main.py`, `api_router` is plugged into the main FastAPI `app`:
   ```python
   app.include_router(api_router, prefix=settings.api_v1_prefix)
   ```

That is why `main.py` does not import `database.py` directly — it mounts the router, which eventually reaches the database.

---

## 2. Database Concepts in `app/core/database.py`

```python
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""
```

- **`engine`** — The **connection pool / phone line** to your database. It knows _where_ the database is (`settings.database_url`) and keeps reusable connections ready.
  - `pool_pre_ping=True` checks whether a connection is still alive before using it, avoiding errors if the database dropped an idle connection.
- **`SessionLocal`** — A **session factory**. A _session_ is like a single shopping basket or temporary conversation with the database for **one HTTP request**. Calling `SessionLocal()` creates a fresh session.
  - `autocommit=False` means changes aren't permanently saved until you explicitly commit.
  - `autoflush=False` gives you control over when pending SQL changes are sent to the database.
- **`Base`** — A blueprint parent class for your database tables. Later, when you define a model like `class User(Base):`, inheriting from `Base` tells SQLAlchemy that the class maps to a database table.

---

## 3. What Is Dependency Injection?

A **dependency** is simply _something a function needs in order to do its job_.
For example, `db_health_check` needs a database session (`db`) to run `SELECT 1`.

### Without Dependency Injection

Every endpoint would have to create and close its own database session manually:

```python
@router.get("/db")
def db_health_check():
    db = SessionLocal()  # manually create
    try:
        db.execute(text("SELECT 1"))
    finally:
        db.close()       # manually remember to close!
    return HealthResponse(status="ok")
```

With 50 endpoints, you would repeat that setup/cleanup 50 times. Forgetting `db.close()` even once leaks database connections and can eventually crash your app.

### With Dependency Injection

Instead of creating `db` itself, the endpoint declares _"I need a `db` session"_, and FastAPI **injects** (automatically provides) one:

```python
@router.get("/db")
def db_health_check(db: DbDep) -> HealthResponse:
    db.execute(text("SELECT 1"))
    ...
```

The endpoint doesn't care _how_ `db` is created or closed — it just uses it.

### Why It Matters

1. **No repetition** — write the setup/cleanup logic once in `get_db()`, reuse it in every endpoint.
2. **Guaranteed cleanup** — FastAPI runs the cleanup step after the endpoint finishes, even if an error is raised.
3. **Easy testing** — in tests, you can tell FastAPI to replace `get_db` with a fake or test database without modifying any endpoint code.

---

## 4. How `get_db()` and `DbDep` Work

From `app/api/dependencies.py`:

```python
def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request and ensure it is closed afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbDep = Annotated[Session, Depends(get_db)]
```

### How `yield` Works Step by Step

The `yield` keyword turns `get_db()` into a **generator** (a function that can pause and resume):

1. A request arrives at `/api/v1/health/db` (depending on `settings.api_v1_prefix`).
2. FastAPI calls `get_db()`, which creates `db = SessionLocal()`.
3. `get_db()` hits `yield db`, **pauses**, and hands `db` to `db_health_check`.
4. `db_health_check` executes `db.execute(text("SELECT 1"))` and returns a response.
5. FastAPI **resumes** `get_db()`, enters the `finally:` block, and calls `db.close()`.

### What `DbDep = Annotated[Session, Depends(get_db)]` Means

`DbDep` is a reusable type alias with two pieces of metadata:

- **`Session`** — tells your editor and type checker that `db` is a SQLAlchemy `Session`.
- **`Depends(get_db)`** — tells FastAPI to call `get_db()` to supply the value for that parameter.

Writing `db: DbDep` in an endpoint is clean shorthand for `db: Session = Depends(get_db)`.

---

## 5. Startup (Import) Time vs. Request Time

There are two distinct phases when running your backend:

- **Startup / import time** — When the server starts, Python loads `main.py` → `router.py` → `health.py` → `dependencies.py` → `database.py`. The `engine` and `SessionLocal` objects are created, ready for use.
- **Request time** — When a client hits `/api/v1/health/db`, FastAPI runs `get_db()`, opens a session, runs `SELECT 1`, returns the response, and closes the session.

### Extra Terms You May See Later

Neither of these is currently in `app/main.py`:

- **`lifespan`** — A FastAPI hook for code that runs once when the server starts up and once when it shuts down (e.g., warming up connections or checking database availability).
- **`Base.metadata.create_all()`** — A SQLAlchemy helper that creates tables from your `Base` models automatically. In production apps, teams usually use a migration tool like **Alembic** instead so schema changes are tracked safely.
