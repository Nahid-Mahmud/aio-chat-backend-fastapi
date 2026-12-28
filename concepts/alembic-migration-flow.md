# Alembic Migration Flow

Alembic is a schema migration tool for SQLAlchemy that tracks, versions, and safely applies changes to your PostgreSQL database instead of recreating tables or relying on `Base.metadata.create_all()`.

> Grounded in this repository's installed versions: **Alembic `1.20.1`** and **SQLAlchemy `2.1.10`** with PostgreSQL 16 (`psycopg` v3).

---

## Mental Model: Git for Your Database Schema

Think of Alembic as **Git for your database tables**:

- **Your SQLAlchemy models (`app/models/`)** → your **working tree** (the schema you *want*).
- **`alembic/versions/*.py`** → your **commit history** (ordered Python scripts describing each step forward and backward).
- **The `alembic_version` table in PostgreSQL** → your **`HEAD` pointer** (stores the single revision ID currently applied to that database).
- **`alembic revision --autogenerate`** → **`git diff` + draft commit** (compares `Base.metadata` against the live DB and writes a migration script).
- **`alembic upgrade head`** → **fast-forward apply** (runs each unapplied `upgrade()` script in order and updates `alembic_version`).
- **`alembic downgrade -1`** → **rollback one step** (runs the current script's `downgrade()` function).

**Where the analogy breaks down:** Git commits replace snapshots of files, while database migrations mutate a live database full of real user data. Rolling back a migration that drops a column (`downgrade()`) recreates an empty column — it does **not** restore deleted rows.

---

## How Alembic Is Wired in This Repository

```text
.
├── alembic.ini                                    # CLI config, script path, logging, placeholder URL
├── alembic/
│   ├── env.py                                     # Bridge between Alembic, Settings, and Base.metadata
│   ├── script.py.mako                             # Template used when generating new revision files
│   └── versions/
│       └── c04b79a6226e_add_auth_tables.py        # Initial migration (users, auth_identities, refresh_tokens)
├── app/
│   ├── core/
│   │   ├── config.py                              # get_settings() reads DATABASE_URL from env / .env
│   │   └── database.py                            # Defines Base (DeclarativeBase)
│   └── models/
│       ├── __init__.py                            # Re-exports models so importing app.models registers them
│       └── auth.py                                # User, AuthIdentity, RefreshToken ORM models
├── Dockerfile                                     # Copies alembic.ini and alembic/ into the image
└── docker-compose.yml                             # Runs `alembic upgrade head` on api container startup
```

| File | Role |
| :--- | :--- |
| `alembic.ini` | Sets `script_location = %(here)s/alembic`, adds `.` to `sys.path` (`prepend_sys_path = .`), configures logging, and leaves a dummy `sqlalchemy.url` placeholder. |
| `alembic/env.py` | Imports `app.models`, reads the real `DATABASE_URL` via `get_settings()`, overrides `sqlalchemy.url`, sets `target_metadata = Base.metadata`, and executes migrations in offline or online mode. |
| `alembic/script.py.mako` | Jinja/Mako template defining every new revision's header (`revision`, `down_revision`, `branch_labels`, `depends_on`) and empty `upgrade()` / `downgrade()` functions. |
| `alembic/versions/` | Ordered chain of migration files linked via `revision` and `down_revision`. |
| `docker-compose.yml` | Runs `uv run --no-sync alembic upgrade head` after `db` passes its healthcheck, before starting `fastapi dev` or `fastapi run`, and bind-mounts `./alembic.ini` and `./alembic`. |

---

## End-to-End Migration Flow

```mermaid
flowchart TD
    models["1. Edit ORM models<br/>(app/models/*.py)"] --> exports["2. Export in app/models/__init__.py<br/>so Base.metadata sees them"]
    exports --> gen["3. Run: uv run alembic revision --autogenerate -m '...'"]
    gen --> envpy["alembic/env.py runs"]
    envpy --> cfg["Load settings.database_url<br/>+ set target_metadata = Base.metadata"]
    cfg --> diff["Compare Base.metadata vs live DB schema"]
    diff --> rev["4. Render alembic/script.py.mako<br/>into alembic/versions/rev_slug.py"]
    rev --> review["5. Manually review and edit<br/>upgrade() and downgrade()"]
    review --> up["6. Run: uv run alembic upgrade head<br/>(or restart Docker api container)"]
    up --> db["7. Execute SQL in transaction +<br/>update alembic_version table in PostgreSQL"]
```

---

## Step-by-Step: What Happens Inside `alembic/env.py`

Every Alembic command that touches the database or generates diffs runs `alembic/env.py`:

1. **Configure logging** from `alembic.ini` (`fileConfig(config.config_file_name)`).
2. **Register all ORM models** with `import app.models`.
   - Without this import, `Base.metadata` would be empty and `--autogenerate` would think every table should be dropped.
3. **Override the database URL** at runtime:
   ```python
   settings = get_settings()
   config.set_main_option("sqlalchemy.url", settings.database_url)
   target_metadata = Base.metadata
   ```
   - `alembic.ini` keeps the dummy `driver://user:pass@localhost/dbname` value so real credentials stay in `.env` or container environment variables.
4. **Choose execution mode** via `context.is_offline_mode()`:
   - **Online mode (`run_migrations_online`)** — Default. Builds a SQLAlchemy engine using `engine_from_config(..., poolclass=pool.NullPool)`, opens a connection, configures `context` with `connection` and `target_metadata`, and runs `context.run_migrations()` inside `context.begin_transaction()`.
     - `pool.NullPool` is intentional: a migration command is a short-lived CLI process, so it should open a connection, run, and close it immediately instead of keeping a pool alive.
   - **Offline mode (`run_migrations_offline`)** — Triggered by `--sql`. Does **not** connect to PostgreSQL; configures `context` with just `url`, `literal_binds=True`, and `dialect_opts={"paramstyle": "named"}`, and prints the SQL statements to stdout for review or manual execution.

---

## Concrete Trace: The Existing Auth Migration

In this repo, `alembic/versions/c04b79a6226e_add_auth_tables.py` was generated from `app/models/auth.py`:

- **Revision header:**
  - `revision = 'c04b79a6226e'` — unique ID for this migration.
  - `down_revision = None` — marks this as the very first migration (no parent). The next migration you generate will automatically have `down_revision = 'c04b79a6226e'`.
- **`upgrade()`** creates tables and indexes in dependency order (parent before foreign-key children):
  1. `users` + unique index `ix_users_email`
  2. `auth_identities` (FK `user_id` → `users.id` `ON DELETE CASCADE`, unique constraint `uq_auth_provider_user`) + index `ix_auth_identities_user_id`
  3. `refresh_tokens` (FK `user_id` → `users.id` `ON DELETE CASCADE`) + unique index `ix_refresh_tokens_token_hash` + index `ix_refresh_tokens_user_id`
- **`downgrade()`** drops them in **reverse order** (children and indexes before `users`) so PostgreSQL foreign-key constraints do not block rollback.

Notice one subtle mapping in `User.token_version` (`app/models/auth.py`):

```python
token_version: Mapped[int] = mapped_column(
    Integer, default=1, server_default="1", nullable=False
)
```

- `default=1` runs in Python (SQLAlchemy ORM inserts).
- `server_default="1"` becomes `server_default='1'` in PostgreSQL (`c04b79a6226e_add_auth_tables.py`), which matters when adding a `NOT NULL` column to a table that already has rows.

---

## Everyday Workflow & Commands

### Local Development (with `uv`)

```bash
# 1. Inspect current DB revision and migration history
uv run alembic current
uv run alembic history --verbose

# 2. Generate a new migration after editing app/models/
uv run alembic revision --autogenerate -m "describe schema change"

# 3. Review the generated file in alembic/versions/ before applying!

# 4. Apply all pending migrations
uv run alembic upgrade head

# 5. Preview SQL without touching the database (offline mode)
uv run alembic upgrade head --sql

# 6. Roll back one revision (or return to empty DB with `base`)
uv run alembic downgrade -1
```

### With Docker Compose

`docker-compose.yml` already runs migrations automatically whenever the `api` service starts:

```bash
uv run --no-sync alembic upgrade head
```

You can also run commands inside the running `api` container (where `DATABASE_URL` already points to `db:5432`):

```bash
docker compose exec api uv run --no-sync alembic current
docker compose exec api uv run --no-sync alembic revision --autogenerate -m "describe schema change"
docker compose exec api uv run --no-sync alembic upgrade head
```

> **Startup note:** Because `docker-compose.yml` mounts `./alembic:/app/alembic` and `./app:/app/app`, generating a migration inside `api` writes the new file straight to your local `alembic/versions/` folder.

---

## Common Pitfalls

1. **New model missing from `Base.metadata`:** If you create `app/models/chat.py` and forget to import it in `app/models/__init__.py`, `import app.models` in `alembic/env.py` never runs it. `--autogenerate` will silently skip your new table (or produce an empty migration).
2. **Trusting `--autogenerate` blindly:** Autogenerate compares current metadata against the DB snapshot and cannot tell the difference between renaming a column and dropping + recreating it. Always inspect the generated `upgrade()` and `downgrade()` before running `upgrade head`.
   - Also check `nullable=False` additions on populated tables (you usually need a `server_default` or a multi-step backfill).
3. **`DATABASE_URL` host / port mismatch:** Inside Docker Compose, the DB host is `db:5432`. Outside Docker (running `uv run alembic ...` on your host), `.env` must use `localhost` and the published `POSTGRES_PORT` (for example, `5433` in `.env.example` vs Compose's `5432` fallback).
4. **Editing an already-applied migration or creating multiple heads:** Once a migration has been applied to another developer's DB or production, treat it as immutable — create a follow-up revision instead. If two branches each add a migration pointing to the same `down_revision`, Alembic will report multiple heads until you combine them with `uv run alembic merge heads -m "merge heads"`.

---

## Where to Go Next

- **Project files:**
  - [alembic.ini](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/alembic.ini)
  - [env.py](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/alembic/env.py)
  - [script.py.mako](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/alembic/script.py.mako)
  - [c04b79a6226e_add_auth_tables.py](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/alembic/versions/c04b79a6226e_add_auth_tables.py)
  - [auth.py](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/app/models/auth.py)
  - [docker-compose.yml](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/docker-compose.yml)
- **Related project notes:**
  - [database-and-dependency-injection.md](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/concepts/database-and-dependency-injection.md)
  - [database.md](file:///home/nmdev/Desktop/codes/AIO/aio-chat-backend-fastapi/concepts/database.md)
- **Next concepts to explore:**
  - Data migrations (using `op.execute()` or SQLAlchemy Core tables inside `upgrade()`)
  - Naming conventions on `Base.metadata` (`MetaData(naming_convention=...)`) so constraint names stay deterministic across environments
  - Zero-downtime schema changes (expand → backfill → contract)
  - Official docs: https://alembic.sqlalchemy.org/en/latest/
