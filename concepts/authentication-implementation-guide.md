# Implementation Guide: FastAPI Auth (Email/Password + Google Login)

This is a step-by-step guide to implement **Strategy 1 (first-party auth)** in this repo (`personal-ai-backend`) on your own, tailored to the current FastAPI + SQLAlchemy 2.x + PostgreSQL + `uv` setup (and mapped to concepts you already know from Prisma + TypeScript).

> **Repo note:** All links are relative to this repo (`personal-ai-backend`), and every step below is checked against the code as of this revision.
>
> **Housekeeping:** This guide is tracked in `concepts/`; `.gitignore` no longer ignores that directory, so no move or ignore change is needed.

---

## How to follow this guide (important)

This guide is built to be done **one small piece / one route at a time**.

1. Do **one numbered part at a time** (e.g. `R1.1`, then `R1.2`). Each block is small enough to read in one sitting.
2. Parts are **cumulative**. When a part says "append to the file", paste it below what you already wrote. When it says "replace the stub", replace only that function.
3. Stop at every **▶ Checkpoint** and run it. It proves the current piece works before you add more.
4. For auth work (Step 7 onward), follow the **route order** below. Each route = service function + route handler + test. Don't implement all service functions at once.

### Route order (do in this order)

1. **R1 Register** — `POST /auth/register` (first end-to-end write path; sets cookies)
2. **R2 Login** — `POST /auth/login` (verifies password + reuses cookie helper)
3. **R3 Me** — `GET /auth/me` (adds `CurrentUserDep` / cookie auth reading)
4. **R4 Refresh** — `POST /auth/refresh` (token rotation)
5. **R5 Logout** — `POST /auth/logout` (revoke one refresh token + clear cookies)
6. **R6 Logout-all** — `POST /auth/logout-all` (revoke all sessions)
7. **R7 Google** — `POST /auth/google` (external provider; do last)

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

| Step | Status | Evidence / what is left |
| :--- | :----- | :---------------------- |
| 1. Packages | ✅ Done | All required packages are in `pyproject.toml` (`uv sync` to install). |
| 2. Settings + `.env` | ✅ Done | `jwt_secret_key`, `jwt_algorithm`, `access_token_expire_minutes`, `refresh_token_expire_days`, `google_client_id` in `app/core/config.py`; keys present in `.env`, `.env.example`, and `docker-compose.yml`. |
| 3. ORM models | ✅ Done | `User`, `AuthIdentity`, `RefreshToken` implemented in `app/models/auth.py` and exported from `app/models/__init__.py` (mapper check passes). |
| 4. Alembic migrations | ✅ Done | `alembic/env.py` configured; migration `c04b79a6226e_add_auth_tables.py` exists. `docker-compose.yml` already runs `alembic upgrade head` before starting the API. |
| 5. Security helpers | ✅ Done | `app/core/security.py` implements `hash_password`, `verify_password`, `create_access_token`, `decode_access_token`, `generate_refresh_token`, `hash_refresh_token` (checkpoint passes). |
| 6. Pydantic schemas | ✅ Done | `app/schemas/auth.py` defines `RegisterRequest`, `LoginRequest`, `GoogleLoginRequest`, `UserRead` (checkpoint passes). |
| 7. Auth service | 🟡 Partial | `app/services/auth_service.py` has `TokenPair`, `normalize_email`, `issue_tokens`, `register_with_email`, `login_with_email` implemented; `_resolve_google_user`, `login_with_google`, `rotate_refresh_token`, `revoke_refresh_token`, `revoke_all_user_tokens` are stubs (`pass`). |
| 8. `CurrentUserDep` | ❌ Todo | `app/api/dependencies.py` has only `SettingsDep` and `DbDep`. |
| 9. Auth routes | ❌ Todo | No `app/api/routes/auth.py`; `app/api/router.py` only includes `health`. |
| 10. Google Cloud Console | ⚠️ External | Requires your own OAuth client ID (placeholder value in `.env`). |
| 11. Verification tests | ❌ Todo | No auth tests yet. Existing `tests/test_main.py` is up to date (3 tests pass). |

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

## Step 6: Build `app/schemas/auth.py` (request/response shapes) ✅ Done

[`app/schemas/auth.py`](../app/schemas/auth.py) is in place. Pydantic validates incoming JSON before it reaches your service.

Because tokens are stored in `HttpOnly` cookies (not returned in JSON), there is **no `TokenResponse` (`token_type: "bearer"`) or `RefreshRequest`** — login/register/google endpoints return `UserRead` directly, and `/refresh` and `/logout` read `refresh_token` from the cookie.

Current file (matches what you built):

```python
import uuid  # Used in UserRead.id

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class GoogleLoginRequest(BaseModel):
    id_token: str = Field(min_length=1)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str | None
    avatar_url: str | None
    email_verified: bool
    is_active: bool
```

Notes:
- `from_attributes=True` lets FastAPI build `UserRead` directly from a SQLAlchemy `User` object.
- `RegisterRequest` requires `password` length >= 8; `LoginRequest` only requires non-empty (so you don't block old passwords by accident).

**Response-shape decision:** [`app/main.py`](../app/main.py) wraps `/` in `RootResponse` (`success`/`status_code`/`data`), while [`app/api/routes/health.py`](../app/api/routes/health.py) returns plain `HealthResponse`. Auth routes in Step 9 follow the **plain** convention (like `health`): clients read `UserRead` from the body and tokens from `HttpOnly` cookies.

**▶ Checkpoint (passed):** `uv run python -c "from app.schemas.auth import RegisterRequest; print(RegisterRequest(email='Me@Example.com', password='secret123').email)"` → `Me@example.com`.

---

## Step 7: Build `app/services/auth_service.py` (business rules) — route by route

You already have the file skeleton in place: `TokenPair`, `normalize_email`, and `issue_tokens` are done, and the other functions are stubs. **Do not replace the file.** Fill in one function at a time (each function unlocks a route in Step 9).

Current state of [`app/services/auth_service.py`](../app/services/auth_service.py) (what you have now):

```python
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.models.auth import RefreshToken, User


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def issue_tokens(db: Session, user: User, settings: Settings):
    access_token = create_access_token(user.id, user.token_version, settings)
    raw_refresh_token = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh_token),
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    db.commit()
    db.refresh(user)
    return TokenPair(access_token=access_token, refresh_token=raw_refresh_token)


def register_with_email():
    pass

def login_with_email():
    pass

def _resolve_google_user():
    pass

def login_with_google():
    pass

def rotate_refresh_token():
    pass

def revoke_refresh_token():
    pass

def revoke_all_user_tokens():
    pass
```

Notes on what you already have (keep it):
- `datetime.now(UTC)` is the modern Python 3.12+ form (equivalent to `timezone.utc` used earlier in the guide). Both are fine.
- `issue_tokens` commits and refreshes the user, then returns a `TokenPair`. That means callers must `db.flush()` (not commit) before calling it when they need `user.id` assigned.
- Small improvement you can make now (optional): add return/type hints `-> TokenPair` to `issue_tokens` and `frozen=True` to `@dataclass` so the pair is immutable.

### 7.1 Add imports you'll need for the remaining functions

**Edit the top of the file** (add these; keep your existing imports):

```python
from fastapi import HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy import select, update

from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,      # NEW (for register/login password checks)
    hash_refresh_token,
    verify_password,    # NEW
)
from app.models.auth import AuthIdentity, RefreshToken, User  # add AuthIdentity
from app.schemas.auth import LoginRequest, RegisterRequest    # NEW
```

Why: each next function uses only these. Add them now so you don't fight missing-name errors mid-way.

Why: `TokenPair` keeps HTTP/cookie details out of the service layer — routes receive the pair and attach them as `HttpOnly` cookies. `normalize_email` ensures `Me@Example.com` and `me@example.com` cannot register twice.

### 7.2 `issue_tokens` — already done ✅

You already implemented this. It creates the access JWT, creates a raw refresh token, stores only its hash in `refresh_tokens`, commits, and returns `TokenPair`.

Quick check:

```bash
uv run python -c "from app.services.auth_service import issue_tokens, normalize_email, TokenPair; print(normalize_email(' A@B.COM '))"
# a@b.com
```

> From here on: **one route at a time**. For each route, add the service function it needs, then add the route, then test that route. Don't jump ahead.

---

## Route 1: `POST /auth/register` (create account)

### R1.1 Service: fill in `register_with_email`

**Replace** the `register_with_email` stub in `app/services/auth_service.py` with:

```python
def register_with_email(
    db: Session,  # Session (from sqlalchemy.orm)
    payload: RegisterRequest,  # RegisterRequest (from app.schemas.auth)
    settings: Settings,  # Settings (from app.core.config)
) -> tuple[User, TokenPair]:  # User (from app.models.auth), TokenPair (defined in this file)
    email = normalize_email(payload.email)  # normalize_email (defined in this file)
    existing = db.scalar(select(User).where(User.email == email))  # select (from sqlalchemy), User (from app.models.auth)
    if existing is not None:
        raise HTTPException(  # HTTPException (from fastapi)
            status_code=status.HTTP_409_CONFLICT,  # status (from fastapi)
            detail="Email already registered",
        )

    user = User(email=email, full_name=payload.full_name)  # User (from app.models.auth)
    db.add(user)
    db.flush()  # assigns user.id before we create the identity

    db.add(
        AuthIdentity(  # AuthIdentity (from app.models.auth)
            user_id=user.id,
            provider="email",
            provider_user_id=email,
            password_hash=hash_password(payload.password),  # hash_password (from app.core.security)
        )
    )
    return user, issue_tokens(db, user, settings)  # issue_tokens (defined in this file)
```

Why this shape:
- `normalize_email` prevents `Me@Example.com` / `me@example.com` duplicates.
- `db.flush()` gets `user.id` without committing; `issue_tokens` does the final commit.
- Password is hashed (`hash_password`) before storing.

**▶ Checkpoint:** `uv run python -c "from app.services.auth_service import register_with_email; print(register_with_email.__name__)"` -> `register_with_email`

### R1.2 Route file: create `app/api/routes/auth.py` with cookie helpers + register route

Create [`app/api/routes/auth.py`](../app/api/routes/auth.py). This first version contains only the cookie helpers and the register endpoint:

```python
from fastapi import APIRouter, Response, status  # APIRouter/Response/status (from fastapi)

from app.api.dependencies import DbDep, SettingsDep  # DbDep/SettingsDep (from app.api.dependencies)
from app.core.config import Settings  # Settings (from app.core.config)
from app.schemas.auth import RegisterRequest, UserRead  # RegisterRequest/UserRead (from app.schemas.auth)
from app.services import auth_service  # auth_service (from app.services)
from app.services.auth_service import TokenPair  # TokenPair (from app.services.auth_service)

router = APIRouter(prefix="/auth", tags=["auth"])  # APIRouter (from fastapi)


def _is_secure_cookie(settings: Settings) -> bool:  # Settings (from app.core.config)
    # secure cookie in real production; relaxed for local debug
    return settings.environment == "production" and not settings.debug


def _set_auth_cookies(
    response: Response,  # Response (from fastapi)
    tokens: TokenPair,  # TokenPair (from app.services.auth_service)
    settings: Settings,  # Settings (from app.core.config)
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
    response.delete_cookie("access_token", path="/", samesite="lax", secure=secure)  # Response.delete_cookie (from fastapi)
    response.delete_cookie(
        "refresh_token",
        path=f"{settings.api_v1_prefix}/auth",
        samesite="lax",
        secure=secure,
    )


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)  # UserRead (from app.schemas.auth), status (from fastapi)
def register(
    payload: RegisterRequest,  # RegisterRequest (from app.schemas.auth)
    response: Response,  # Response (from fastapi)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
) -> UserRead:  # UserRead (from app.schemas.auth)
    user, tokens = auth_service.register_with_email(db, payload, settings)  # auth_service.register_with_email (from app.services.auth_service)
    _set_auth_cookies(response, tokens, settings)
    return user
```

Why:
- Route is thin: validate input (Pydantic) -> call service -> set cookies -> return `UserRead`.
- `access_token` cookie is sent to `/` (all API calls). `refresh_token` cookie is scoped to `/api/v1/auth` so it is only sent to auth endpoints.
- `HttpOnly` means browser JS cannot read the tokens.

### R1.3 Wire the router

Edit [`app/api/router.py`](../app/api/router.py):

```python
from fastapi import APIRouter  # APIRouter (from fastapi)

from app.api.routes import auth, health  # auth/health route modules

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
```

No change needed in `app/main.py` (it already mounts `api_router` under `settings.api_v1_prefix`).

**▶ Checkpoint (route visible):** run `uv run fastapi dev` and open `/docs` — you should see `POST /api/v1/auth/register`.

**▶ Manual test (needs running Postgres + migrated DB):**
```bash
curl -i -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"secret123","full_name":"Me"}'
```
Expect: `201`, JSON body is the user (no tokens in body), response has `Set-Cookie: access_token=...` and `Set-Cookie: refresh_token=...`.

---

## Route 2: `POST /auth/login` (email + password)

### R2.1 Service: fill in `login_with_email`

**Replace** the `login_with_email` stub:

```python
def login_with_email(
    db: Session,  # Session (from sqlalchemy.orm)
    payload: LoginRequest,  # LoginRequest (from app.schemas.auth)
    settings: Settings,  # Settings (from app.core.config)
) -> tuple[User, TokenPair]:  # User (from app.models.auth), TokenPair (defined in this file)
    normalized_email = normalize_email(payload.email)  # normalize_email (defined in this file)
    user_identity = db.scalar(
        select(AuthIdentity).where(  # select (from sqlalchemy), AuthIdentity (from app.models.auth)
            AuthIdentity.provider == "email",
            AuthIdentity.provider_user_id == normalized_email,
        )
    )

    invalid_credentials_error = HTTPException(  # HTTPException (from fastapi)
        status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
        detail="Invalid email or password",
    )
    if user_identity is None or user_identity.password_hash is None:
        raise invalid_credentials_error
    is_password_valid = verify_password(payload.password, user_identity.password_hash)  # verify_password (from app.core.security)
    if not is_password_valid:
        raise invalid_credentials_error

    user = db.get(User, user_identity.user_id)  # User (from app.models.auth)
    if user is None or not user.is_active:
        raise invalid_credentials_error

    return user, issue_tokens(db, user, settings)  # issue_tokens (defined in this file)
```

Why:
- Same error for unknown email and wrong password (prevents email enumeration).
- Checks `is_active` so disabled accounts cannot log in.

### R2.2 Route: append login endpoint

**Append** to `app/api/routes/auth.py` (and add `LoginRequest` to the schema import at the top):

```python
@router.post("/login", response_model=UserRead)  # UserRead (from app.schemas.auth)
def login(
    payload: LoginRequest,  # LoginRequest (from app.schemas.auth)
    response: Response,  # Response (from fastapi)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
) -> UserRead:  # UserRead (from app.schemas.auth)
    user, token_pair = auth_service.login_with_email(db, payload, settings)  # auth_service.login_with_email (from app.services.auth_service)
    _set_auth_cookies(response, token_pair, settings)
    return user
```

Update the import line at the top of `auth.py` to include `LoginRequest`:

```python
from app.schemas.auth import LoginRequest, RegisterRequest, UserRead  # LoginRequest/RegisterRequest/UserRead (from app.schemas.auth)
```

**▶ Checkpoint:** `/docs` shows `POST /api/v1/auth/login`. Wrong password returns `401` with `"Invalid email or password"`; correct password returns `200` + sets cookies.

---

## Route 3: `GET /auth/me` (current user) — needs `CurrentUserDep`

This route needs a dependency that reads the `access_token` cookie. Build the dependency first, then the route.

### R3.1 Dependency: add `get_current_user` / `CurrentUserDep`

Edit [`app/api/dependencies.py`](../app/api/dependencies.py). Add imports and the dependency:

```python
import uuid  # uuid (stdlib) for converting JWT sub -> UUID
from collections.abc import Generator
from typing import Annotated  # Annotated (from typing)

import jwt  # jwt (PyJWT) for InvalidTokenError
from fastapi import Cookie, Depends, HTTPException, status  # Cookie/Depends/HTTPException/status (from fastapi)
from sqlalchemy.orm import Session  # Session (from sqlalchemy.orm)

from app.core.config import Settings, get_settings  # Settings/get_settings (from app.core.config)
from app.core.database import SessionLocal  # SessionLocal (from app.core.database)
from app.core.security import decode_access_token  # decode_access_token (from app.core.security)
from app.models.auth import User  # User (from app.models.auth)

SettingsDep = Annotated[Settings, Depends(get_settings)]  # Settings (from app.core.config), Depends (from fastapi)


def get_db() -> Generator[Session, None, None]:  # Session (from sqlalchemy.orm)
    """Yield a database session per request and ensure it is closed afterward."""
    db = SessionLocal()  # SessionLocal (from app.core.database)
    try:
        yield db
    finally:
        db.close()


DbDep = Annotated[Session, Depends(get_db)]  # Session (from sqlalchemy.orm), Depends (from fastapi)


def get_current_user(
    db: DbDep,  # DbDep (defined above)
    settings: SettingsDep,  # SettingsDep (defined above)
    access_token: Annotated[str | None, Cookie()] = None,  # Cookie (from fastapi), Annotated (from typing)
) -> User:  # User (from app.models.auth)
    unauthorized_error = HTTPException(  # HTTPException (from fastapi)
        status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
        detail="Could not validate credentials",
    )
    if access_token is None:
        raise unauthorized_error

    try:
        token_payload = decode_access_token(access_token, settings)  # decode_access_token (from app.core.security)
        user_id = uuid.UUID(token_payload["sub"])  # uuid (stdlib)
    except (jwt.InvalidTokenError, KeyError, ValueError):  # jwt.InvalidTokenError (from PyJWT)
        raise unauthorized_error

    user = db.get(User, user_id)  # User (from app.models.auth)
    if user is None or not user.is_active or token_payload.get("ver") != user.token_version:
        raise unauthorized_error
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]  # User (from app.models.auth), Depends (from fastapi)
```

Why:
- Reads `access_token` from the `HttpOnly` cookie (FastAPI maps the `access_token` param name to the cookie).
- Rejects missing/invalid/expired token, missing user, inactive user, or token-version mismatch.

**▶ Checkpoint:** `uv run python -c "from app.api.dependencies import CurrentUserDep; print('ok')"` -> `ok`

### R3.2 Route: append `/me`

Append to `app/api/routes/auth.py` (and add `CurrentUserDep` to imports):

```python
from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep  # CurrentUserDep/DbDep/SettingsDep (from app.api.dependencies)
```

```python
@router.get("/me", response_model=UserRead)  # UserRead (from app.schemas.auth)
def read_me(current_user: CurrentUserDep) -> UserRead:  # CurrentUserDep (from app.api.dependencies), UserRead (from app.schemas.auth)
    return current_user
```

**▶ Checkpoint:** after login (cookies set), `GET /api/v1/auth/me` returns `200` with the user. Without cookie / with tampered cookie returns `401`.

---

## Route 4: `POST /auth/refresh` (rotate refresh token)

### R4.1 Service: fill in `rotate_refresh_token`

**Replace** the `rotate_refresh_token` stub:

```python
def rotate_refresh_token(
    db: Session,  # Session (from sqlalchemy.orm)
    raw_token: str,
    settings: Settings,  # Settings (from app.core.config)
) -> TokenPair:  # TokenPair (defined in this file)
    invalid_refresh_token_error = HTTPException(  # HTTPException (from fastapi)
        status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
        detail="Invalid refresh token",
    )
    stored_refresh_token = db.scalar(
        select(RefreshToken).where(  # select (from sqlalchemy), RefreshToken (from app.models.auth)
            RefreshToken.token_hash == hash_refresh_token(raw_token)  # hash_refresh_token (from app.core.security)
        )
    )
    current_time = datetime.now(UTC)  # datetime/UTC (from datetime)
    if (
        stored_refresh_token is None
        or stored_refresh_token.revoked_at is not None
        or stored_refresh_token.expires_at < current_time
    ):
        raise invalid_refresh_token_error

    user = db.get(User, stored_refresh_token.user_id)  # User (from app.models.auth)
    if user is None or not user.is_active:
        raise invalid_refresh_token_error

    stored_refresh_token.revoked_at = current_time  # revoke old token (rotation)
    return issue_tokens(db, user, settings)  # issue_tokens (defined in this file)
```

Why: rotation makes refresh tokens single-use. Reusing an old/revoked token fails.

### R4.2 Route: append refresh endpoint

Add imports in `auth.py`:

```python
from typing import Annotated  # Annotated (from typing)

from fastapi import APIRouter, Cookie, HTTPException, Response, status  # Cookie/HTTPException/Response/status (from fastapi)
```

Append route:

```python
@router.post("/refresh", status_code=status.HTTP_204_NO_CONTENT)  # status (from fastapi)
def refresh(
    response: Response,  # Response (from fastapi)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
    refresh_token: Annotated[str | None, Cookie()] = None,  # Annotated (from typing), Cookie (from fastapi)
) -> None:
    if refresh_token is None:
        raise HTTPException(  # HTTPException (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
            detail="Missing refresh token",
        )
    new_token_pair = auth_service.rotate_refresh_token(db, refresh_token, settings)  # auth_service.rotate_refresh_token (from app.services.auth_service)
    _set_auth_cookies(response, new_token_pair, settings)
```

**▶ Checkpoint:** call `/refresh` with the `refresh_token` cookie set -> `204` + new cookies. Reuse the old refresh token -> `401`.

---

## Route 5: `POST /auth/logout` (revoke current refresh token)

### R5.1 Service: fill in `revoke_refresh_token`

```python
def revoke_refresh_token(db: Session, raw_token: str) -> None:  # Session (from sqlalchemy.orm)
    stored_refresh_token = db.scalar(
        select(RefreshToken).where(  # select (from sqlalchemy), RefreshToken (from app.models.auth)
            RefreshToken.token_hash == hash_refresh_token(raw_token)  # hash_refresh_token (from app.core.security)
        )
    )
    if stored_refresh_token is not None and stored_refresh_token.revoked_at is None:
        stored_refresh_token.revoked_at = datetime.now(UTC)  # datetime/UTC (from datetime)
        db.commit()
```

### R5.2 Route: append logout endpoint

```python
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)  # status (from fastapi)
def logout(
    response: Response,  # Response (from fastapi)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
    refresh_token: Annotated[str | None, Cookie()] = None,  # Annotated (from typing), Cookie (from fastapi)
) -> None:
    if refresh_token is not None:
        auth_service.revoke_refresh_token(db, refresh_token)  # auth_service.revoke_refresh_token (from app.services.auth_service)
    _clear_auth_cookies(response, settings)
```

**▶ Checkpoint:** `/logout` returns `204`, clears cookies, and a subsequent `/refresh` with the old token fails `401`.

---

## Route 6: `POST /auth/logout-all` (revoke all sessions)

Requires `CurrentUserDep` (Route 3).

### R6.1 Service: fill in `revoke_all_user_tokens`

```python
def revoke_all_user_tokens(db: Session, user: User) -> None:  # Session (from sqlalchemy.orm), User (from app.models.auth)
    user.token_version += 1
    db.execute(
        update(RefreshToken)  # update (from sqlalchemy), RefreshToken (from app.models.auth)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))  # datetime/UTC (from datetime)
    )
    db.commit()
```

Why: bumping `token_version` invalidates all existing access JWTs (the `/me` dependency checks `ver`). Revoking refresh rows prevents minting new access tokens.

### R6.2 Route: append logout-all endpoint

```python
@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)  # status (from fastapi)
def logout_all(
    response: Response,  # Response (from fastapi)
    current_user: CurrentUserDep,  # CurrentUserDep (from app.api.dependencies)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
) -> None:
    auth_service.revoke_all_user_tokens(db, current_user)  # auth_service.revoke_all_user_tokens (from app.services.auth_service)
    _clear_auth_cookies(response, settings)
```

**▶ Checkpoint:** after logout-all, old access cookie -> `/me` returns `401`; old refresh cookie -> `/refresh` returns `401`.

---

## Route 7: `POST /auth/google` (Google ID token login)

Do this last; it depends on external Google setup (Step 10) and is the trickiest flow.

### R7.1 Service: fill in `_resolve_google_user`

```python
def _resolve_google_user(db: Session, google_claims: dict) -> User:  # Session (from sqlalchemy.orm), User (from app.models.auth)
    normalized_email = normalize_email(google_claims["email"])  # normalize_email (defined in this file)
    google_user_id = google_claims["sub"]

    google_identity = db.scalar(
        select(AuthIdentity).where(  # select (from sqlalchemy), AuthIdentity (from app.models.auth)
            AuthIdentity.provider == "google",
            AuthIdentity.provider_user_id == google_user_id,
        )
    )
    if google_identity is not None:
        linked_user = db.get(User, google_identity.user_id)  # User (from app.models.auth)
        if linked_user is None:
            raise HTTPException(  # HTTPException (from fastapi)
                status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
                detail="Invalid Google account",
            )
        return linked_user

    # First Google login: link to existing verified email account, or create a new user.
    user = db.scalar(select(User).where(User.email == normalized_email))  # select (from sqlalchemy), User (from app.models.auth)
    if user is None:
        user = User(  # User (from app.models.auth)
            email=normalized_email,
            full_name=google_claims.get("name"),
            avatar_url=google_claims.get("picture"),
            email_verified=True,
        )
        db.add(user)
        db.flush()
    elif not user.email_verified:
        # Do NOT auto-link to an unverified email/password account.
        raise HTTPException(  # HTTPException (from fastapi)
            status_code=status.HTTP_409_CONFLICT,  # status (from fastapi)
            detail="Verify your email before linking a Google account",
        )

    db.add(
        AuthIdentity(  # AuthIdentity (from app.models.auth)
            user_id=user.id,
            provider="google",
            provider_user_id=google_user_id,
        )
    )
    return user
```

Why: link by Google's stable `sub`, not by email alone. Refuse linking to an unverified local account (prevents account-takeover by pre-registration).

### R7.2 Service: fill in `login_with_google`

```python
def login_with_google(
    db: Session,  # Session (from sqlalchemy.orm)
    id_token: str,
    settings: Settings,  # Settings (from app.core.config)
) -> tuple[User, TokenPair]:  # User (from app.models.auth), TokenPair (defined in this file)
    try:
        google_claims = google_id_token.verify_oauth2_token(  # google_id_token (from google.oauth2)
            id_token,
            google_requests.Request(),  # google_requests (from google.auth.transport)
            settings.google_client_id,
        )
    except ValueError as verification_error:
        raise HTTPException(  # HTTPException (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
            detail="Invalid Google token",
        ) from verification_error

    if google_claims.get("email_verified") is not True:
        raise HTTPException(  # HTTPException (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
            detail="Google email is not verified",
        )

    user = _resolve_google_user(db, google_claims)  # _resolve_google_user (defined in this file)
    if not user.is_active:
        raise HTTPException(  # HTTPException (from fastapi)
            status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
            detail="Account is inactive",
        )
    return user, issue_tokens(db, user, settings)  # issue_tokens (defined in this file)
```

### R7.3 Route: append google endpoint

Add `GoogleLoginRequest` to imports, then append:

```python
@router.post("/google", response_model=UserRead)  # UserRead (from app.schemas.auth)
def google_login(
    payload: GoogleLoginRequest,  # GoogleLoginRequest (from app.schemas.auth)
    response: Response,  # Response (from fastapi)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
) -> UserRead:  # UserRead (from app.schemas.auth)
    user, token_pair = auth_service.login_with_google(db, payload.id_token, settings)  # auth_service.login_with_google (from app.services.auth_service)
    _set_auth_cookies(response, token_pair, settings)
    return user
```

**▶ Checkpoint:** in unit tests, mock `google_id_token.verify_oauth2_token` to return claims and assert a user+cookies are created. Real end-to-end requires Step 10 (real Google client ID).

---

## Step 8: `CurrentUserDep` (done inside Route 3)

Step 8 is intentionally folded into **Route 3** above so you build it exactly when the `/me` route needs it. If you already did Route 3, Step 8 is done.

**▶ Checkpoint:** `uv run python -c "from app.api.dependencies import CurrentUserDep; print('ok')"`

---

## Step 9: Auth routes (done route-by-route above)

Routes are added one at a time in Routes 1-7. When finished, `app/api/routes/auth.py` should expose:

- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `GET  /api/v1/auth/me`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `POST /api/v1/auth/logout-all`
- `POST /api/v1/auth/google`

And `app/api/router.py` must include `auth.router`.

> CORS note (when you add a browser frontend on another origin): add `CORSMiddleware` in `app/main.py` with explicit `allow_origins` and `allow_credentials=True` (never `*` with credentials). Frontend must send credentials (`fetch` `credentials: "include"` / axios `withCredentials: true`). For cross-site cookie use in production, use `samesite="none"` + `secure=True`.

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
