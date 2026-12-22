# Implementation Guide: FastAPI Auth (Email/Password + Google Login)

This is a step-by-step guide to implement **Strategy 1 (first-party auth)** in this repo (`personal-ai-backend`) on your own, tailored to the current FastAPI + SQLAlchemy 2.x + PostgreSQL + `uv` setup (and mapped to concepts you already know from Prisma + TypeScript).

> **Repo note:** All links are relative to this repo (`personal-ai-backend`), and every step below is checked against the code as of this revision.
>
> **Housekeeping:** This guide is tracked in `concepts/`; `.gitignore` no longer ignores that directory, so no move or ignore change is needed.

---

## How to follow this guide (important)

Earlier versions dumped a whole file in one code block. This version builds each file **piece by piece**:

1. Do **one numbered part at a time** (e.g. `3.1`, then `3.2`). Each block is small enough to read in one sitting.
2. Parts are **cumulative**. When a part says "append to the file", paste it below what you already wrote. When it says "add inside `ClassName`", insert those lines at the end of that class body.
3. Stop at every **▶ Checkpoint** and run the command. It proves the current piece works before you add more.
4. Only move to the next **Step** when its checkpoint passes. This way, if something breaks, you know exactly which small piece caused it.

Mental model of the whole feature (read this once, then forget it until Step 11):

```text
Browser  →  route (HTTP, sets/clears HttpOnly cookies)  →  service (rules)  →  models (DB tables)
                ↑                                               ↓
                └── CurrentUserDep reads access_token from HttpOnly cookie

register/login/google → service writes users + auth_identities + refresh_tokens; route sets cookies
refresh/logout         → route reads refresh_token cookie; service rotates/revokes row; route updates cookies
/me                    → dependency decodes the access_token cookie and loads the user from DB
```

---

## Current status (verified against the code)

| Step                     | Status         | Evidence / what is left                                                                                                                                                                                             |
| :----------------------- | :------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1. Packages              | ✅ Done        | All required packages are in `pyproject.toml` (`uv sync` to install)                                                                                                                                                |
| 2. Settings + `.env`     | ✅ Done        | `jwt_secret_key`, `jwt_algorithm`, `access_token_expire_minutes`, `refresh_token_expire_days`, `google_client_id` already in `app/core/config.py`; keys present in `.env`, `.env.example`, and `docker-compose.yml` |
| 3. ORM models            | ✅ Done        | `User`, `AuthIdentity`, and `RefreshToken` are implemented in `app/models/auth.py` and exported from `app/models/__init__.py` (mapper check passes)                                                                 |
| 4. Alembic migrations    | ✅ Done        | `alembic/` initialized (`env.py` configured and `c04b79a6226e_add_auth_tables.py` applied at `head`; `alembic check` clean). Note: `docker-compose.yml` still needs `alembic upgrade head` prepended for containers. |
| 5. Security helpers      | ✅ Done        | `app/core/security.py` implements `hash_password`, `verify_password`, `create_access_token`, `decode_access_token`, `generate_refresh_token`, and `hash_refresh_token` (checkpoint passes)                        |
| 6. Pydantic schemas      | ❌ Todo        | No `app/schemas/auth.py`                                                                                                                                                                                            |
| 7. Auth service          | ❌ Todo        | `app/services/` only has an empty `__init__.py`                                                                                                                                                                     |
| 8. `CurrentUserDep`      | ❌ Todo        | `app/api/dependencies.py` has only `SettingsDep` and `DbDep`                                                                                                                                                        |
| 9. Auth routes           | ❌ Todo        | No `app/api/routes/auth.py`; `app/api/router.py` only includes `health`                                                                                                                                             |
| 10. Google Cloud Console | ⚠️ External    | Requires your own OAuth client ID (a placeholder value is already in `.env`)                                                                                                                                        |
| 11. Verification tests   | ❌ Todo        | No auth tests yet; existing `tests/test_main.py::test_root` was stale but has been fixed (all 3 current tests pass)                                                                                                 |

---

## Step 1: Install Packages ✅ Already done

Dependencies are already declared in [`pyproject.toml`](../pyproject.toml), so just sync your environment:

```bash
uv sync
```

| Package                    | Purpose                                              | TS / Prisma Equivalent       |
| :------------------------- | :--------------------------------------------------- | :--------------------------- |
| `pwdlib[argon2]`           | Argon2 password hashing & verification               | `argon2`                     |
| `PyJWT`                    | Create & verify JWT access tokens                    | `jose` / `jsonwebtoken`      |
| `google-auth` + `requests` | Verify Google ID tokens against Google's public keys | `google-auth-library`        |
| `alembic`                  | Database schema migrations                           | `prisma migrate`             |
| `pydantic[email]`          | `EmailStr` validation in Pydantic schemas            | `zod`'s `z.string().email()` |

> **Note:** If you later switch from the Google **ID token** flow to the server-side **OAuth2 Authorization Code** redirect flow, add `authlib` (and `httpx`) with `uv add authlib httpx`.
>
> **Name check:** `pyproject.toml` says `name = "personal-ai-backend"`, which matches the repo folder and [`README.md`](../README.md). Nothing to rename.

---

## Step 2: Read the Auth Settings ✅ Already done

No code to write — just know what exists. [`app/core/config.py`](../app/core/config.py) already has:

```python
class Settings(BaseSettings):
    # ... existing fields (environment, app_name, ..., database_url) ...

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    google_client_id: str
```

[`.env.example`](../.env.example) documents the matching variables, your local `.env` has real values, and [`docker-compose.yml`](../docker-compose.yml) passes them into the `api` container:

```env
JWT_SECRET_KEY=your-secret-key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=30
GOOGLE_CLIENT_ID=your-google-client-id
```

- `jwt_secret_key` and `google_client_id` have **no defaults**, so the app refuses to start if either is missing. Current `.env` has both set.
- Generate a fresh secret with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` and keep `.env` out of Git (`.gitignore` already covers it).
- Small template inconsistency: `.env.example` sets `POSTGRES_PORT=5433` but `DATABASE_URL=...@localhost:5432/...`. Your local `.env` uses `5432` for both; make the example match.

**▶ Checkpoint:** `uv run python -c "from app.core.config import get_settings; s = get_settings(); print(s.jwt_algorithm, s.access_token_expire_minutes)"`

---

## Step 3: Build the SQLAlchemy Models (`app/models/auth.py`) ✅ Done

We build three tables like Prisma `User` + `Account` + `RefreshToken`:

1. **`users`** — internal identity (one row per person).
2. **`auth_identities`** — login methods (`"email"` or `"google"`), unique per `(provider, provider_user_id)`.
3. **`refresh_tokens`** — hashed opaque refresh tokens so logout and revocation work.

[`app/core/database.py`](../app/core/database.py) already defines `Base(DeclarativeBase)`, `engine`, and `SessionLocal` — import `Base` from there.

**Ordering rule (important):** define a table before adding any relationship that points to it. `User.identities` and `User.refresh_tokens` are added in **3.5**, after the `auth_identities` and `refresh_tokens` classes exist. SQLAlchemy resolves the string class names when the mappers are first configured (e.g. on model instantiation), so declaring those relationships in 3.2 leaves the model broken until 3.5. The FK columns themselves live on the child tables in 3.3/3.4, not on `users`.

### 3.1 Imports + the `users` identity columns

**Replace** the current stub in [`app/models/auth.py`](../app/models/auth.py) with this. All imports are included now because parts 3.2–3.5 will use them; adding them once avoids editing the top of the file repeatedly.

```python
import uuid  # Used for UUID primary key defaults and type hints
from datetime import datetime  # Used for created_at/updated_at type hints

from sqlalchemy import (
    Boolean,          # Used for bool columns
    DateTime,         # Used for timestamp columns
    ForeignKey,       # Used for user_id FK in child tables
    Integer,          # Used for token_version
    String,           # Used for text columns
    UniqueConstraint, # Used in AuthIdentity __table_args__
    func,             # Used for server_default=func.now()
)
from sqlalchemy.dialects.postgresql import UUID  # Postgres UUID column type
from sqlalchemy.orm import Mapped, mapped_column, relationship  # SQLAlchemy 2.x typed ORM API

from app.core.database import Base  # Declarative base for all models


class User(Base):  # Base (from app.core.database)
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(  # Mapped/mapped_column (from sqlalchemy.orm), uuid.UUID (from uuid)
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4  # UUID (from sqlalchemy.dialects.postgresql)
    )
    email: Mapped[str] = mapped_column(
        String(320), unique=True, index=True, nullable=False  # String (from sqlalchemy)
    )
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    email_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False  # Boolean (from sqlalchemy)
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    token_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False  # Integer (from sqlalchemy)
    )
```

Why: `Mapped[type] = mapped_column(...)` is SQLAlchemy 2.x's typed column style. `unique=True` on `email` gives us the "one account per email" rule at the DB level. `token_version` lets us invalidate all existing access JWTs for a user at once (e.g. on "logout everywhere" or password reset) by incrementing it.

### 3.2 Add timestamps to `User`

**Append these lines inside `User`**, below `is_active`:

```python
    created_at: Mapped[datetime] = mapped_column(  # datetime (from datetime), Mapped/mapped_column (from sqlalchemy.orm)
        DateTime(timezone=True), server_default=func.now(), nullable=False  # DateTime/func (from sqlalchemy)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
```

Why: `server_default=func.now()` lets PostgreSQL fill timestamps; `onupdate` refreshes `updated_at` on changes. No relationships go here yet — the tables they point to are not defined until 3.3/3.4 (see the ordering rule above).

**▶ Checkpoint:** `uv run python -c "from app.models.auth import User; u = User(email='me@example.com'); print(User.__tablename__, u.email)"` → `users me@example.com`

Instantiating `User` (not just importing it) makes SQLAlchemy configure the mappers, so this checkpoint would fail if a relationship to an undefined class were added here.

### 3.3 Append the `auth_identities` table

**Append to the file** (outside `User`, at column 0):

```python
class AuthIdentity(Base):  # Base (from app.core.database)
    __tablename__ = "auth_identities"
    __table_args__ = (
        UniqueConstraint(  # UniqueConstraint (from sqlalchemy)
            "provider", "provider_user_id", name="uq_auth_provider_user"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(  # Mapped/mapped_column (from sqlalchemy.orm), uuid.UUID (from uuid)
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4  # UUID (from sqlalchemy.dialects.postgresql)
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),  # ForeignKey (from sqlalchemy)
        index=True,
        nullable=False,
    )
    # "email" or "google"
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # String (from sqlalchemy)
    # For "email": normalized lowercase email. For "google": Google's `sub`.
    provider_user_id: Mapped[str] = mapped_column(String(320), nullable=False)
    # Only populated when provider == "email"
    password_hash: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(  # datetime (from datetime)
        DateTime(timezone=True), server_default=func.now(), nullable=False  # DateTime/func (from sqlalchemy)
    )

    user: Mapped["User"] = relationship(back_populates="identities")  # relationship (from sqlalchemy.orm)
```

Why: one `User` can have an email identity _and_ a Google identity. The unique constraint stops the same Google `sub` being linked twice. The `user_id` FK column is created here, on `auth_identities` — not on `users`. `back_populates="identities"` names the `User.identities` attribute added in 3.5, once both sides exist.

### 3.4 Append the `refresh_tokens` table

**Append to the file:**

```python
class RefreshToken(Base):  # Base (from app.core.database)
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(  # Mapped/mapped_column (from sqlalchemy.orm), uuid.UUID (from uuid)
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4  # UUID (from sqlalchemy.dialects.postgresql)
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),  # ForeignKey (from sqlalchemy)
        index=True,
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False  # String (from sqlalchemy)
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False  # DateTime (from sqlalchemy)
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False  # func (from sqlalchemy)
    )

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")  # relationship (from sqlalchemy.orm)
```

Why: we store only a SHA-256 hash of the opaque token. A database leak then cannot be replayed as a login. `revoked_at` is how logout and rotation invalidate old tokens. As in 3.3, the `user_id` FK lives on this table; the matching `User.refresh_tokens` attribute is added in 3.5.

### 3.5 Wire up `User` relationships and export the models

**Go back to `User`** in [`app/models/auth.py`](../app/models/auth.py) and append these lines inside the class, below `updated_at` (the two classes they reference now exist):

```python
    identities: Mapped[list["AuthIdentity"]] = relationship(  # relationship (from sqlalchemy.orm)
        back_populates="user", cascade="all, delete-orphan"
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(  # relationship (from sqlalchemy.orm)
        back_populates="user", cascade="all, delete-orphan"
    )
```

Why: this is the first point where all three classes are defined, so both sides of `back_populates` resolve and the mappers can be configured safely.

**Then replace** the empty [`app/models/__init__.py`](../app/models/__init__.py) with:

```python
from app.models.auth import AuthIdentity, RefreshToken, User  # Import models so Alembic sees them on Base.metadata

__all__ = ["User", "AuthIdentity", "RefreshToken"]
```

Why: Alembic imports `app.models`, and this makes all three classes register on `Base.metadata`.

**▶ Checkpoint:** `uv run python -c "from sqlalchemy.orm import configure_mappers; from app.core.database import Base; from app.models import User, AuthIdentity, RefreshToken; configure_mappers(); print(sorted(Base.metadata.tables)); print(User.identities.property.mapper.class_.__name__, User.refresh_tokens.property.mapper.class_.__name__)"` → `['auth_identities', 'refresh_tokens', 'users']` then `AuthIdentity RefreshToken`

---

## Step 4: Create the Alembic Migration ✅ Done

`alembic` is installed, but there is no `alembic/` directory yet. Do these four sub-steps in order.

### 4.1 Initialize Alembic

```bash
uv run alembic init alembic
```

This creates `alembic.ini`, `alembic/env.py`, and a `versions/` folder. Look at `alembic/env.py` before editing — it already has an import section and a `target_metadata` line.

### 4.2 Add imports near the top of `alembic/env.py`

**Add** below the existing imports:

```python
from app.core.config import get_settings  # get_settings() reads DB URL from settings
from app.core.database import Base  # Base.metadata is Alembic's target metadata
import app.models  # noqa: F401 — registers tables on Base.metadata
```

### 4.3 Point Alembic at our metadata and DB URL

**Replace** the generated `target_metadata = None` line with:

```python
settings = get_settings()  # get_settings() (from app.core.config)
config.set_main_option("sqlalchemy.url", settings.database_url)  # uses DATABASE_URL from settings
target_metadata = Base.metadata  # Base.metadata (from app.core.database)
```

### 4.4 Generate and apply the migration (one command at a time)

Autogenerate and `upgrade` both need a running Postgres (`docker compose up -d db`).

```bash
uv run alembic revision --autogenerate -m "add auth tables"
```

Open the new file in `alembic/versions/` and confirm it creates all three tables. Then:

```bash
uv run alembic upgrade head
```

**▶ Checkpoint:** `uv run alembic current` → shows the new revision ID.

> **Important for Docker:** [`docker-compose.yml`](../docker-compose.yml) currently starts the API with `fastapi dev/run` only. Nothing creates the tables, so auth routes will fail with "relation does not exist" in containers until migrations run. Prepend the migration step to the `api` command, e.g. `uv run --no-sync alembic upgrade head && exec uv run --no-sync fastapi run ...` (the `.venv` is already baked into the image by the [`Dockerfile`](../Dockerfile)).

---

## Step 5: Build `app/core/security.py` (pure helpers, no DB) ✅ Done

Create the file in four small pieces. These functions know nothing about users or sessions — they only hash and encode/decode.

### 5.1 Imports + password hashing

```python
import hashlib  # Used in hash_refresh_token (Step 5.4)
import secrets  # Used in generate_refresh_token
import uuid  # Used for user.id type hint
from datetime import datetime, timedelta, timezone  # Used for timestamps

import jwt  # Used in create_access_token and decode_access_token
from pwdlib import PasswordHash  # Used for Argon2 password hashing

from app.core.config import Settings  # Provides jwt_secret_key, jwt_algorithm, etc.


password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:  # password: str
    return password_hash.hash(password)  # password_hash (from pwdlib)


def verify_password(plain_password: str, hashed_password: str) -> bool:  # plain_password, hashed_password: str
    return password_hash.verify(plain_password, hashed_password)  # password_hash.verify (from pwdlib)
```

Why: `PasswordHash.recommended()` uses Argon2. Never store the raw password; `verify_password` compares a login attempt against the stored hash.

### 5.2 Create an access token

**Append:**

```python
def create_access_token(
    user_id: uuid.UUID, token_version: int, settings: Settings  # user_id: uuid.UUID (from uuid), settings: Settings (from app.core.config)
) -> str:
    now = datetime.now(timezone.utc)  # datetime, timezone (from datetime)
    expire = now + timedelta(minutes=settings.access_token_expire_minutes)  # timedelta (from datetime)
    payload = {
        "sub": str(user_id),
        "ver": token_version,
        "type": "access",
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(  # jwt (imported as `import jwt`, from PyJWT)
        payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm
    )
```

Why: the JWT carries the user ID (`sub`), `token_version` (`ver`), and an expiry. It is signed with your secret, so clients cannot edit it without detection.

### 5.3 Decode and check an access token

**Append:**

```python
def decode_access_token(
    token: str, settings: Settings  # settings: Settings (from app.core.config)
) -> dict:
    payload = jwt.decode(  # jwt.decode (imported as `import jwt`, from PyJWT)
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Invalid token type")  # jwt.InvalidTokenError (from PyJWT)
    return payload
```

`PyJWT` validates `exp` automatically on decode; the explicit `type` check prevents a future refresh token from being used as an access token.

### 5.4 Refresh-token helpers

**Append:**

```python
def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)  # secrets.token_urlsafe (from secrets)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()  # hashlib.sha256 (from hashlib)
```

Why: the raw token goes to the client; only its hash goes into Postgres (Step 3.4).

**▶ Checkpoint:** `uv run python -c "from app.core.config import get_settings; from app.core.security import hash_password, verify_password; h = hash_password('secret123'); print(verify_password('secret123', h), verify_password('wrong', h))"` → `True False`

---

## Step 6: Build `app/schemas/auth.py` (request/response shapes)

Create the file in three pieces. Pydantic validates incoming JSON before it reaches your service, and strips extra fields from responses.

Because tokens are stored in `HttpOnly` cookies (not returned in JSON), there is **no `TokenResponse` (`token_type: "bearer"`) or `RefreshRequest`** — login/register endpoints return `UserRead` directly, and `/refresh` and `/logout` read `refresh_token` from the cookie.

### 6.1 Email/password request schemas

```python
import uuid  # Used in UserRead.id below

from pydantic import BaseModel, ConfigDict, EmailStr, Field  # BaseModel (class base), ConfigDict (model config), EmailStr (validated email field), Field (field constraints)


class RegisterRequest(BaseModel):  # BaseModel (from pydantic)
    email: EmailStr  # EmailStr (from pydantic)
    password: str = Field(min_length=8, max_length=128)  # Field (from pydantic)
    full_name: str | None = Field(default=None, max_length=200)  # Field (from pydantic)


class LoginRequest(BaseModel):  # BaseModel (from pydantic)
    email: EmailStr  # EmailStr (from pydantic)
    password: str = Field(min_length=1, max_length=128)  # Field (from pydantic)
```

### 6.2 Google request schema

**Append:**

```python
class GoogleLoginRequest(BaseModel):  # BaseModel (from pydantic)
    id_token: str = Field(min_length=1)  # Field (from pydantic)
```

### 6.3 Response schema

**Append:**

```python
class UserRead(BaseModel):  # BaseModel (from pydantic)
    model_config = ConfigDict(from_attributes=True)  # ConfigDict (from pydantic)

    id: uuid.UUID  # uuid (imported at top)
    email: EmailStr  # EmailStr (from pydantic)
    full_name: str | None
    avatar_url: str | None
    email_verified: bool
    is_active: bool
```

`from_attributes=True` lets FastAPI build `UserRead` directly from the SQLAlchemy `User` object in `/register`, `/login`, `/google`, and `/me`.

**Response-shape decision:** this repo currently mixes two conventions — [`app/main.py`](../app/main.py) wraps `/` in `RootResponse` (`success`/`status_code`/`data`), while [`app/api/routes/health.py`](../app/api/routes/health.py) returns plain `HealthResponse`. Auth routes in Step 9 follow the **plain** convention (like `health`), so clients read `UserRead` directly from the body while tokens live in `HttpOnly` cookies. If you want a global envelope later, make `RootResponse` generic and wrap `UserRead` inside `data`.

**▶ Checkpoint:** `uv run python -c "from app.schemas.auth import RegisterRequest; print(RegisterRequest(email='Me@Example.com', password='secret123').email)"` → `Me@example.com` (Pydantic validates the address).

---

## Step 7: Build `app/services/auth_service.py` (business rules)

Create the file in nine small pieces. Add each function below the previous one. The order matters: every function uses only helpers you have already written.

### 7.1 Imports + `TokenPair` + email normalization

```python
from dataclasses import dataclass  # Used to define TokenPair return type
from datetime import datetime, timedelta, timezone  # Used for timestamp handling

from fastapi import HTTPException, status  # Used for HTTP error responses
from google.auth.transport import requests as google_requests  # Used to create Request object for verify_oauth2_token
from google.oauth2 import id_token as google_id_token  # Used to verify Google ID token
from sqlalchemy import select, update  # Used for DB selects/updates
from sqlalchemy.orm import Session  # Used as db parameter type

from app.core.config import Settings  # Provides JWT secrets, expiry, Google client ID
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.auth import AuthIdentity, RefreshToken, User  # Used for DB operations with auth tables
from app.schemas.auth import LoginRequest, RegisterRequest  # Used as payload types for register/login endpoints


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()
```

Why: `TokenPair` keeps HTTP/cookie details out of the service layer — routes receive the pair and attach them as `HttpOnly` cookies. `normalize_email` ensures `Me@Example.com` and `me@example.com` cannot register twice.

### 7.2 `issue_tokens` — the shared token-pair factory

**Append:**

```python
def issue_tokens(db: Session, user: User, settings: Settings) -> TokenPair:  # db: Session (from sqlalchemy.orm), user: User (from app.models.auth), settings: Settings (from app.core.config)
    access_token = create_access_token(user.id, user.token_version, settings)  # create_access_token (from app.core.security)
    raw_refresh = generate_refresh_token()  # generate_refresh_token (from app.core.security)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),  # hash_refresh_token (from app.core.security)
            expires_at=datetime.now(timezone.utc)  # datetime (from datetime), timezone (from datetime)
            + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    db.commit()
    db.refresh(user)
    return TokenPair(access_token=access_token, refresh_token=raw_refresh)
```

This is used by every login path. The commit persists both the user (if new) and the refresh-token row, and `db.refresh(user)` ensures `user` attributes are loaded for `UserRead`.

### 7.3 `register_with_email`

**Append:**

```python
def register_with_email(
    db: Session, payload: RegisterRequest, settings: Settings  # db: Session (from sqlalchemy.orm), payload: RegisterRequest (from app.schemas.auth), settings: Settings (from app.core.config)
) -> tuple[User, TokenPair]:
    email = normalize_email(payload.email)  # normalize_email (defined in this file)
    existing = db.scalar(select(User).where(User.email == email))  # User (from app.models.auth)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )  # HTTPException, status (from fastapi)

    user = User(email=email, full_name=payload.full_name)  # User (from app.models.auth)
    db.add(user)
    db.flush()  # assigns user.id before we create the identity
    db.add(
        AuthIdentity(
            user_id=user.id,
            provider="email",
            provider_user_id=email,
            password_hash=hash_password(payload.password),  # hash_password (from app.core.security)
        )
    )
    tokens = issue_tokens(db, user, settings)  # issue_tokens (from this file)
    return user, tokens
```

Note: `db.flush()` sends the INSERT to get the generated UUID but does not commit — `issue_tokens` commits everything together.

### 7.4 `login_with_email`

**Append:**

```python
def login_with_email(
    db: Session, payload: LoginRequest, settings: Settings  # db: Session (from sqlalchemy.orm), payload: LoginRequest (from app.schemas.auth), settings: Settings (from app.core.config)
) -> tuple[User, TokenPair]:
    email = normalize_email(payload.email)  # normalize_email (defined in this file)
    identity = db.scalar(
        select(AuthIdentity).where(
            AuthIdentity.provider == "email",
            AuthIdentity.provider_user_id == email,
        )
    )  # User (from app.models.auth)
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password",
    )  # HTTPException, status (from fastapi)
    if identity is None or identity.password_hash is None:
        raise invalid
    if not verify_password(payload.password, identity.password_hash):
        raise invalid  # verify_password (from app.core.security)
    
    user = db.get(User, identity.user_id)  # User (from app.models.auth)
    if user is None or not user.is_active:
        raise invalid
    tokens = issue_tokens(db, user, settings)  # issue_tokens (from this file)
    return user, tokens
```

Why: unknown email and wrong password both return the _same_ 401 message, so an attacker cannot enumerate registered emails.

### 7.5 `_resolve_google_user` — find or create the user

**Append:**

```python
def _resolve_google_user(db: Session, claims: dict) -> User:  # db: Session (from sqlalchemy.orm)
    email = normalize_email(claims["email"])  # normalize_email (defined in this file)
    google_sub = claims["sub"]
    identity = db.scalar(
        select(AuthIdentity).where(
            AuthIdentity.provider == "google",
            AuthIdentity.provider_user_id == google_sub,
        )
    )  # AuthIdentity (from app.models.auth)
    if identity is not None:
        user = db.get(User, identity.user_id)  # User (from app.models.auth)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Google account",
            )  # HTTPException, status (from fastapi)
        return user

    # First Google login: link to an existing email account or create one.
    user = db.scalar(select(User).where(User.email == email))  # User (from app.models.auth)
    if user is None:
        user = User(
            email=email,
            full_name=claims.get("name"),
            avatar_url=claims.get("picture"),
            email_verified=True,
        )  # User (from app.models.auth)
        db.add(user)
        db.flush()
    elif not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Verify your email before linking a Google account",
        )  # HTTPException, status (from fastapi)

    db.add(
        AuthIdentity(
            user_id=user.id,
            provider="google",
            provider_user_id=google_sub,
        )  # AuthIdentity (from app.models.auth)
    )
    return user
```

Why: Google's `sub` is the stable ID — never link on email alone without checking verification.

### 7.6 `login_with_google` — verify the ID token, then issue tokens

**Append:**

```python
def login_with_google(
    db: Session, id_token: str, settings: Settings  # db: Session (from sqlalchemy.orm), settings: Settings (from app.core.config)
) -> tuple[User, TokenPair]:
    try:
        claims = google_id_token.verify_oauth2_token(  # google_id_token (from google.oauth2)
            id_token,
            google_requests.Request(),  # google_requests (from google.auth.transport.requests)
            settings.google_client_id,
        )
    except ValueError as exc:
        raise HTTPException(  # HTTPException, status (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token",
        ) from exc

    if claims.get("email_verified") is not True:
        raise HTTPException(  # HTTPException, status (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google email is not verified",
        )

    user = _resolve_google_user(db, claims)  # _resolve_google_user (defined in this file)
    if not user.is_active:
        raise HTTPException(  # HTTPException, status (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive",
        )
    tokens = issue_tokens(db, user, settings)  # issue_tokens (defined in this file)
    return user, tokens
```

The `audience` argument is `settings.google_client_id`, so a token issued to a different app is rejected.

### 7.7 `rotate_refresh_token`

**Append:**

```python
def rotate_refresh_token(
    db: Session, raw_token: str, settings: Settings  # db: Session (from sqlalchemy.orm), settings: Settings (from app.core.config)
) -> TokenPair:
    invalid = HTTPException(  # HTTPException, status (from fastapi)
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid refresh token",
    )
    token_row = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(raw_token)  # hash_refresh_token (from app.core.security)
        )
    )
    now = datetime.now(timezone.utc)  # datetime (from datetime), timezone (from datetime)
    if (
        token_row is None
        or token_row.revoked_at is not None
        or token_row.expires_at < now
    ):
        raise invalid

    user = db.get(User, token_row.user_id)  # User (from app.models.auth)
    if user is None or not user.is_active:
        raise invalid

    token_row.revoked_at = now
    return issue_tokens(db, user, settings)  # issue_tokens (defined in this file)
```

Why: rotation revokes the old row and issues a new pair, so a stolen refresh token is single-use.

### 7.8 `revoke_refresh_token` (logout)

**Append:**

```python
def revoke_refresh_token(db: Session, raw_token: str) -> None:  # db: Session (from sqlalchemy.orm)
    token_row = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(raw_token)  # hash_refresh_token (from app.core.security)
        )
    )
    if token_row is not None and token_row.revoked_at is None:
        token_row.revoked_at = datetime.now(timezone.utc)  # datetime (from datetime), timezone (from datetime)
        db.commit()
```

### 7.9 `revoke_all_user_tokens` (logout everywhere)

**Append:**

```python
def revoke_all_user_tokens(db: Session, user: User) -> None:  # db: Session (from sqlalchemy.orm), user: User (from app.models.auth)
    user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(timezone.utc))  # datetime (from datetime), timezone (from datetime)
    )
    db.commit()
```

Why: incrementing `user.token_version` immediately invalidates every active 15-minute access JWT, and revoking all `RefreshToken` rows prevents any device from refreshing.

**▶ Checkpoint:** `uv run python -c "from app.services import auth_service as a; print(all(callable(getattr(a, n)) for n in ['issue_tokens', 'register_with_email', 'login_with_email', 'login_with_google', 'rotate_refresh_token', 'revoke_refresh_token', 'revoke_all_user_tokens']))"` → `True`.

> **Security note on account linking:** auto-linking a Google login to an existing email/password account is dangerous if that account was never verified — an attacker could pre-register the victim's email. Part 7.5 refuses to link when `email_verified` is false; keep that rule unless you implement a deliberate verification flow.

---

## Step 8: Add `CurrentUserDep` to `app/api/dependencies.py`

This dependency reads the `access_token` `HttpOnly` cookie and turns it into a `User` object. Extend the existing file in three pieces.

### 8.1 New imports

**Add** these imports at the top of [`app/api/dependencies.py`](../app/api/dependencies.py) (the `SettingsDep`/`DbDep` aliases and `Settings`, `get_settings`, `SessionLocal`, `Session`, `Generator`, `Depends`, `Annotated` are already there):

```python
import uuid  # Used to convert token sub to UUID in get_current_user

import jwt  # Used to catch jwt.InvalidTokenError in get_current_user
from fastapi import Cookie, HTTPException, status  # Cookie (cookie param), HTTPException/status (error responses)

from app.core.security import decode_access_token  # decode_access_token (validate access token)
from app.models.auth import User  # User (return type and lookup model)
```

### 8.2 `get_current_user`

**Append:**

```python
def get_current_user(
    db: DbDep,  # DbDep (from app/api/dependencies.py, already imported)
    settings: SettingsDep,  # SettingsDep (from app/api/dependencies.py, already imported)
    access_token: Annotated[str | None, Cookie()] = None,  # Cookie() (from fastapi), Annotated (already imported)
) -> User:  # User (from app.models.auth)
    unauthorized = HTTPException(  # HTTPException, status (from fastapi)
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
    )
    if access_token is None:
        raise unauthorized

    try:
        payload = decode_access_token(access_token, settings)  # decode_access_token (from app.core.security)
        user_id = uuid.UUID(payload["sub"])  # uuid (imported at top)
    except (jwt.InvalidTokenError, KeyError, ValueError):  # jwt.InvalidTokenError (imported as `import jwt`)
        raise unauthorized

    user = db.get(User, user_id)  # User (from app.models.auth)
    if (
        user is None
        or not user.is_active
        or payload.get("ver") != user.token_version
    ):
        raise unauthorized
    return user
```

The `Annotated[str | None, Cookie()] = None` parameter tells FastAPI to read the `access_token` cookie from the incoming request before calling this function.

### 8.3 The dependency alias

**Append:**

```python
CurrentUserDep = Annotated[User, Depends(get_current_user)]  # Annotated/Depends (already imported), User (from app.models.auth), get_current_user (defined above)
```

Now any route can write `current_user: CurrentUserDep` and receive the authenticated `User`.

**▶ Checkpoint:** `uv run python -c "from app.api.dependencies import CurrentUserDep; print('dependency ok')"`

---

## Step 9: Add the Auth Routes

Create one new file in four pieces, then register it in the aggregator router.

### 9.1 File skeleton + cookie helpers

Create [`app/api/routes/auth.py`](../app/api/routes/auth.py) with:

```python
from typing import Annotated  # Used for cookie param annotations in refresh/logout

from fastapi import APIRouter, Cookie, HTTPException, Response, status  # Router, cookie parsing, responses, HTTP errors/status codes

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep  # Injects current user, DB session, and settings
from app.core.config import Settings  # Settings type for cookie helper signatures
from app.schemas.auth import (
    GoogleLoginRequest,  # Body for POST /google
    LoginRequest,        # Body for POST /login
    RegisterRequest,     # Body for POST /register
    UserRead,            # Response model for auth endpoints
)
from app.services import auth_service  # Business logic layer called by routes
from app.services.auth_service import TokenPair  # Type for token pair passed to cookie helpers

router = APIRouter(prefix="/auth", tags=["auth"])  # APIRouter (from fastapi)


def _is_secure_cookie(settings: Settings) -> bool:  # Settings (from app.core.config)
    return settings.environment == "production" and not settings.debug


def _set_auth_cookies(
    response: Response, tokens: TokenPair, settings: Settings  # Response (from fastapi), TokenPair (from app.services.auth_service), Settings (from app.core.config)
) -> None:
    secure = _is_secure_cookie(settings)
    response.set_cookie(  # Response.set_cookie (from fastapi)
        key="access_token",
        value=tokens.access_token,
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key="refresh_token",
        value=tokens.refresh_token,
        max_age=settings.refresh_token_expire_days * 86400,
        httponly=True,
        secure=secure,
        samesite="lax",
        path=f"{settings.api_v1_prefix}/auth",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:  # Response (from fastapi), Settings (from app.core.config)
    secure = _is_secure_cookie(settings)
    response.delete_cookie(  # Response.delete_cookie (from fastapi)
        "access_token", path="/", samesite="lax", secure=secure
    )
    response.delete_cookie(
        "refresh_token",
        path=f"{settings.api_v1_prefix}/auth",
        samesite="lax",
        secure=secure,
    )
```

Keep routes thin: they only validate input, call a service function, and set/clear `HttpOnly` cookies. Scoping `refresh_token` to `path=f"{settings.api_v1_prefix}/auth"` means the browser only sends it to auth endpoints, not every API call.

### 9.2 Register and login endpoints

**Append:**

```python
@router.post(
    "/register",
    response_model=UserRead,  # UserRead (from app.schemas.auth)
    status_code=status.HTTP_201_CREATED,  # status (from fastapi)
)
def register(
    payload: RegisterRequest,  # RegisterRequest (from app.schemas.auth)
    response: Response,        # Response (from fastapi)
    db: DbDep,                 # DbDep (from app.api.dependencies)
    settings: SettingsDep,     # SettingsDep (from app.api.dependencies)
) -> UserRead:
    user, tokens = auth_service.register_with_email(db, payload, settings)  # auth_service.register_with_email (from app.services)
    _set_auth_cookies(response, tokens, settings)  # _set_auth_cookies (defined above)
    return user


@router.post("/login", response_model=UserRead)  # UserRead (from app.schemas.auth)
def login(
    payload: LoginRequest,   # LoginRequest (from app.schemas.auth)
    response: Response,      # Response (from fastapi)
    db: DbDep,               # DbDep (from app.api.dependencies)
    settings: SettingsDep,   # SettingsDep (from app.api.dependencies)
) -> UserRead:
    user, tokens = auth_service.login_with_email(db, payload, settings)  # auth_service.login_with_email (from app.services)
    _set_auth_cookies(response, tokens, settings)  # _set_auth_cookies (defined above)
    return user
```

### 9.3 Google, refresh, and logout endpoints

**Append:**

```python
@router.post("/google", response_model=UserRead)  # UserRead (from app.schemas.auth)
def google_login(
    payload: GoogleLoginRequest,  # GoogleLoginRequest (from app.schemas.auth)
    response: Response,           # Response (from fastapi)
    db: DbDep,                    # DbDep (from app.api.dependencies)
    settings: SettingsDep,        # SettingsDep (from app.api.dependencies)
) -> UserRead:
    user, tokens = auth_service.login_with_google(  # auth_service.login_with_google (from app.services)
        db, payload.id_token, settings
    )
    _set_auth_cookies(response, tokens, settings)  # _set_auth_cookies (defined above)
    return user


@router.post("/refresh", status_code=status.HTTP_204_NO_CONTENT)  # status (from fastapi)
def refresh(
    response: Response,                                # Response (from fastapi)
    db: DbDep,                                         # DbDep (from app.api.dependencies)
    settings: SettingsDep,                             # SettingsDep (from app.api.dependencies)
    refresh_token: Annotated[str | None, Cookie()] = None,  # Annotated (from typing), Cookie (from fastapi)
) -> None:
    if refresh_token is None:
        raise HTTPException(  # HTTPException, status (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )
    tokens = auth_service.rotate_refresh_token(db, refresh_token, settings)  # auth_service.rotate_refresh_token (from app.services)
    _set_auth_cookies(response, tokens, settings)  # _set_auth_cookies (defined above)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)  # status (from fastapi)
def logout(
    response: Response,                                # Response (from fastapi)
    db: DbDep,                                         # DbDep (from app.api.dependencies)
    settings: SettingsDep,                             # SettingsDep (from app.api.dependencies)
    refresh_token: Annotated[str | None, Cookie()] = None,  # Annotated (from typing), Cookie (from fastapi)
) -> None:
    if refresh_token is not None:
        auth_service.revoke_refresh_token(db, refresh_token)  # auth_service.revoke_refresh_token (from app.services)
    _clear_auth_cookies(response, settings)  # _clear_auth_cookies (defined above)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)  # status (from fastapi)
def logout_all(
    response: Response,           # Response (from fastapi)
    current_user: CurrentUserDep, # CurrentUserDep (from app.api.dependencies)
    db: DbDep,                    # DbDep (from app.api.dependencies)
    settings: SettingsDep,        # SettingsDep (from app.api.dependencies)
) -> None:
    auth_service.revoke_all_user_tokens(db, current_user)  # auth_service.revoke_all_user_tokens (from app.services)
    _clear_auth_cookies(response, settings)  # _clear_auth_cookies (defined above)
```

### 9.4 The `/me` endpoint

**Append:**

```python
@router.get("/me", response_model=UserRead)  # UserRead (from app.schemas.auth)
def read_me(current_user: CurrentUserDep) -> UserRead:  # CurrentUserDep (from app.api.dependencies)
    return current_user
```

Notice there is no `db` parameter here — `CurrentUserDep` already loads the user from the DB.

### 9.5 Register the router

Edit [`app/api/router.py`](../app/api/router.py): add `auth` to the import and one `include_router` line.

```python
from fastapi import APIRouter  # APIRouter (from fastapi)

from app.api.routes import auth, health  # auth/health route modules

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
```

[`app/main.py`](../app/main.py) already mounts `api_router` with `prefix=settings.api_v1_prefix`, so **no change is needed there**. Start the app with `uv run fastapi dev` and open `/docs` — you should see:

- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `POST /api/v1/auth/google`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `POST /api/v1/auth/logout-all`
- `GET /api/v1/auth/me`

There is currently **no `CORSMiddleware`** in `app/main.py`. For a web frontend on another origin (e.g., `http://localhost:3000`), add `CORSMiddleware` with explicit `allow_origins` and `allow_credentials=True` (never `["*"]` with credentials), and configure your frontend client to send cookies (`credentials: "include"` in `fetch`, `withCredentials: true` in `axios`). If your frontend and API are on **different domains** in production, switch `samesite="none"` with `secure=True`.

---

## Step 10: Google Cloud Console Setup ⚠️ External

1. Go to Google Cloud Console → **APIs & Services → Credentials**.
2. Configure the **OAuth consent screen**.
3. Create an **OAuth 2.0 Client ID** (type: _Web application_).
4. Add your frontend origin(s) to **Authorized JavaScript origins** (e.g., `http://localhost:3000` for dev).
5. Copy the **Client ID** into `GOOGLE_CLIENT_ID` in `.env` (and configure the same Client ID in your frontend Google Sign-In button). Currently `.env` holds a placeholder — replace it before testing real Google logins.

---

## Step 11: Verify Everything

### 11.1 Checkpoints you already ran

| After part | Quick check                                                 |
| :--------- | :---------------------------------------------------------- |
| 2          | Settings load (`jwt_algorithm`, expiry)                     |
| 3.2        | Instantiating `User` works (mappers configure)              |
| 3.5        | Three tables registered + both `User` relationships resolve |
| 4.4        | `alembic current` shows a revision                          |
| 5.4        | `verify_password` returns `True` / `False` correctly        |
| 6.3        | `RegisterRequest` normalizes/validates an email             |
| 7.9        | All service functions import                                |
| 8.3        | `CurrentUserDep` imports                                    |
| 9.5        | `/docs` lists all seven auth routes                         |

### 11.2 Pre-flight

- [ ] Run `uv sync`, then `uv run alembic upgrade head` against a running Postgres (`docker compose up -d db`).
- [x] Fixed the stale [`tests/test_main.py`](../tests/test_main.py) `test_root` assertion to expect the current `RootResponse` body (all 3 existing tests pass).
- [ ] Add `tests/test_auth.py` using `TestClient`, `app.dependency_overrides[get_db]`, and mocked `google_id_token.verify_oauth2_token` so tests need no real DB or Google calls.
- [x] This guide is already tracked in `concepts/` (`.gitignore` no longer ignores it).

### 11.3 Auth behavior checklist

- [ ] `POST /api/v1/auth/register` creates `users` + `auth_identities` + `refresh_tokens`, sets `access_token` and `refresh_token` `HttpOnly` cookies, and returns `UserRead`.
- [ ] Registering the same email (even with different casing) returns `409`.
- [ ] `POST /api/v1/auth/login` succeeds with right password (sets `HttpOnly` cookies, returns `UserRead`) and returns `401` with wrong password or unknown email.
- [ ] `GET /api/v1/auth/me` returns `401` without an `access_token` cookie, `401` with a tampered/expired cookie, and `200` with a valid `access_token` cookie.
- [ ] `POST /api/v1/auth/refresh` reads the `refresh_token` cookie, sets a rotated cookie pair, returns `204`, and rejects reusing the old refresh token.
- [ ] `POST /api/v1/auth/logout` revokes the refresh token and clears both auth cookies so subsequent `/refresh` fails with `401`.
- [ ] `POST /api/v1/auth/logout-all` increments `token_version`, revokes all refresh tokens, and clears both cookies so existing access JWTs and refresh tokens fail with `401`.
- [ ] `POST /api/v1/auth/google` rejects an invalid token or wrong `aud` (mock `verify_oauth2_token` in unit tests).
- [ ] For a browser frontend on a different origin, add `CORSMiddleware` in `app/main.py` with explicit `allow_origins` and `allow_credentials=True` (never `*` with credentials), and add CSRF protection if needed for cross-site mutations.

Final command:

```bash
uv run python -m unittest discover -s tests
```
