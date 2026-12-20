# Authentication Strategies for FastAPI (Email/Password + Google Login)

This guide explains the main strategies for adding **email/password** and **Google login** to `personal-ai-backend`, grounded in your existing FastAPI + SQLAlchemy + PostgreSQL + `pydantic-settings` architecture.

---

## Mental Model: Separate "Who You Are" from "How You Prove It"

A common mistake is putting `password_hash` and `google_id` on a single `users` table and treating them as mutually exclusive. Instead, split **identity** from **login method**:

```text
users (internal identity: id, email, name, is_active, created_at)
   │
   └──< auth_identities (provider: "email" | "google", provider_user_id, password_hash?)
```

```mermaid
flowchart LR
    email["Email + Password"] --> verify["Auth Service<br/>(verify credentials)"]
    google["Google Sign-In"] --> verify
    verify --> user["users table<br/>(one internal User)"]
    user --> token["Your Backend Issues<br/>Access + Refresh Token"]
    token --> routes["Protected Routes<br/>(CurrentUserDep)"]
```

- One `User` can have **only email/password**, **only Google**, or **both** linked to the same account.
- Once either login method succeeds, your backend issues **its own session or token**.
- Protected routes never care _how_ the user logged in — they only ask `CurrentUserDep` for the authenticated `User`.

---

## Comparing the 3 Strategies

| Strategy                           | Best For                                                                                                                 | Libraries / Tools                                                                                                                              | Trade-off                                                                              |
| :--------------------------------- | :----------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------- |
| **1. First-party (roll your own)** | Full control over your database, users, and cost; learning how auth works; fitting cleanly into SQLAlchemy + PostgreSQL. | `pwdlib[argon2]`, `PyJWT`, `google-auth` (ID token verification) or `authlib` (OAuth2 code flow).                                              | You own password reset, email verification, refresh token rotation, and rate limiting. |
| **2. Managed Auth Provider**       | Shipping fast without maintaining security plumbing (emails, MFA, social providers).                                     | **Supabase Auth**, **Clerk**, **Auth0**, or **Firebase Auth**. FastAPI verifies the provider's JWT via JWKS and maps `sub` → your `users` row. | External dependency, vendor lock-in, and pricing at scale.                             |
| **3. FastAPI Auth Library**        | Quick scaffolding with prebuilt routes on top of SQLAlchemy.                                                             | `fastapi-users` (supports email/password + OAuth).                                                                                             | Faster setup, harder to customize once your flows diverge from library defaults.       |

---

## How Each Login Flow Works (Strategy 1)

### Email / Password

1. **Register (`POST /api/v1/auth/register`):**
   - Validate email and password with a Pydantic schema.
   - Hash the password with Argon2 via `pwdlib[argon2]`.
   - Create a `users` row and an `auth_identities` row with `provider="email"`.
   - Trigger email verification before trusting the email for account linking.
2. **Login (`POST /api/v1/auth/login`):**
   - Look up the `auth_identities` row by email (`provider="email"`).
   - Verify the password hash in constant time.
   - Issue a short-lived access token and a refresh token (stored hashed in PostgreSQL).

### Google Login — Two Patterns

- **ID Token flow (SPA / Mobile):**
  1. Frontend uses the Google Sign-In SDK to get a Google `id_token`.
  2. Frontend sends `POST /api/v1/auth/google` with that `id_token`.
  3. FastAPI verifies the signature, `aud` (your Google Client ID), `iss`, and `email_verified` using `google-auth`.
  4. Backend finds or creates the `User` + `auth_identities(provider="google", provider_user_id=sub)`.
  5. Backend issues your app's own access + refresh tokens.

- **OAuth2 Authorization Code flow (Web redirect):**
  1. Frontend navigates to `GET /api/v1/auth/google/login`.
  2. Backend redirects the browser to Google (including CSRF `state` and PKCE).
  3. Google redirects back to `GET /api/v1/auth/google/callback?code=...&state=...`.
  4. Backend verifies `state`, exchanges `code` for Google tokens, validates the ID token, and finds/creates the user.
  5. Backend issues your app's tokens and redirects to the frontend.

---

## Session & Token Strategy

| Client Type              | Recommended Transport                         | Why                                                                                                      |
| :----------------------- | :-------------------------------------------- | :------------------------------------------------------------------------------------------------------- |
| **Web apps (browser)**   | `HttpOnly`, `Secure`, `SameSite=Lax` cookies  | JavaScript cannot read the token (reduces XSS risk). Pair with CSRF protection on state-changing routes. |
| **Mobile / API clients** | `Authorization: Bearer <access_token>` header | Standard for non-browser clients; store refresh token in OS secure storage.                              |

**Recommended token lifetimes:**

- **Access token (JWT):** Short-lived (e.g., 15 minutes). Verified statelessly on each request.
- **Refresh token:** Longer-lived (e.g., 7–30 days), generated randomly, stored as a **hash** in PostgreSQL (e.g., a `refresh_tokens` table) so you can rotate and revoke tokens on logout or compromise.

---

## How This Fits Into `personal-ai-backend`

Your project already uses a clean structure (`pyproject.toml`, `app/core/config.py`, `app/api/dependencies.py`, `app/api/router.py`). Here is where each auth piece belongs:

- **`app/core/config.py`** — Add settings loaded from `.env`:
  - `jwt_secret_key` (at least 32 random bytes)
  - `jwt_algorithm` (e.g., `"HS256"`)
  - `access_token_expire_minutes`
  - `refresh_token_expire_days`
  - `google_client_id` (and `google_client_secret` if using the redirect code flow)
- **`app/models/`** — SQLAlchemy 2.x models for `User`, `AuthIdentity`, and `RefreshToken`.
- **`app/schemas/`** — Pydantic request/response models (e.g., `RegisterRequest`, `LoginRequest`, `GoogleLoginRequest`, `TokenResponse`, `UserRead`).
- **`app/services/`** — Business logic kept out of route handlers:
  - Password hashing & verification (`pwdlib[argon2]`)
  - JWT creation & decoding (`PyJWT`)
  - Google ID token verification (`google-auth`)
  - Account lookup / creation / safe linking
- **`app/api/routes/auth.py`** — Thin `APIRouter(prefix="/auth", tags=["auth"])` registered in `app/api/router.py`.
- **`app/api/dependencies.py`** — Reusable `CurrentUserDep` matching your existing `SettingsDep` and `DbDep` pattern:

```python
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: DbDep,
    settings: SettingsDep,
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    # 1. Verify JWT signature and expiration using settings.jwt_secret_key
    # 2. Extract user_id from the "sub" claim
    # 3. Query active User from db (raise 401 if missing or inactive)
    ...


CurrentUserDep = Annotated[User, Depends(get_current_user)]
```

Routes then protect themselves cleanly:

```python
@router.get("/me", response_model=UserRead)
def read_me(current_user: CurrentUserDep) -> UserRead:
    return current_user
```

---

## Common Pitfalls

1. **Auto-linking accounts without checking `email_verified`:** Only link a Google login to an existing email/password account when Google reports `email_verified: true` (and ideally your email/password account is also verified) to prevent account takeover.
2. **Using `passlib` on Python 3.12+:** `passlib` is unmaintained and frequently breaks with newer `bcrypt` versions. Prefer `pwdlib[argon2]`.
3. **Stateless-only logout:** A raw JWT stays valid until it expires. Keep access tokens short-lived and store hashed refresh tokens in PostgreSQL so logout and revocation actually work.
4. **Hardcoding secrets or using weak signing keys:** Always load secrets from `.env` via `pydantic-settings` and generate strong random keys.
5. **Forgetting to check `is_active` and `aud`/`iss`:** Always verify the user is still active in your DB (or revoke sessions on ban), and verify both `aud` (your Client ID) and `iss` on Google ID tokens.

---

## Recommendation

For `personal-ai-backend` (already wired to SQLAlchemy + PostgreSQL), **Strategy 1 (first-party auth with `users` + `auth_identities`, `pwdlib[argon2]`, `PyJWT`, DB-backed refresh tokens, and Google ID token verification)** is the cleanest fit if you want full control with no external auth vendor.

If you'd rather skip building email verification, password reset emails, and MFA yourself, **Strategy 2 (Supabase Auth or Clerk)** removes most of that boilerplate.
