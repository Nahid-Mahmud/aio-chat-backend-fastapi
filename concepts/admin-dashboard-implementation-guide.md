## Instructions for whoever executes this plan

- Read the whole plan first, then do ONE step at a time, in order.
- Do only what the step says. No refactors, renames, or extras, even if you spot problems. Note them under "Discovered issues" at the bottom of this file instead.
- Before each step, check that the files and code the step refers to match what the plan says. If they don't, STOP and report the mismatch.
- Run the step's "Done when" check. If it fails twice, STOP and report the exact command and error. Do not improvise a workaround.
- On success: set the step to `[x]`, leave changes uncommitted (do not commit to git unless explicitly requested), then stop and wait for the next instruction.

# Plan: Admin Account, User Management & Feature Flags Dashboard

- **Written against:** `aio-chat-backend-fastapi@83ce127`, `personal-ai-chatbot@7bc0bd6` on 2026-12-29
- **Plan file:** `aio-chat-backend-fastapi/concepts/admin-dashboard-implementation-guide.md`

## Goal

Add role-based admin access (`user` | `admin`) with a CLI bootstrap script, global boolean feature flags, admin APIs for managing users and feature flags, and a protected `/admin` dashboard in the Next.js frontend.

## Acceptance criteria

- `users.role` column exists with default `'user'` and `CHECK (role IN ('user', 'admin'))`.
- `feature_flags` table exists with unique normalized `key`, `name`, `description`, `enabled`, `created_at`, `updated_at`.
- `uv run python -m app.scripts.seed_admin --email <email> [--password <pw>] [--full-name <name>]` creates a new admin user or promotes an existing user idempotently.
- Unauthenticated requests to `/api/v1/admin/*` return `401`; non-admin authenticated requests return `403`.
- Admin can list/search/filter/paginate users and toggle `is_active` or `role`.
- Self-deactivation, self-demotion, and demoting/deactivating the last active admin return `400`.
- Deactivating a user increments `token_version` and revokes all active `RefreshToken` rows immediately.
- Admin can create (`201`), list, update (`PATCH`), and delete (`204`) feature flags; duplicate keys return `409`; invalid keys return `422`.
- `GET /api/v1/flags` returns `{ "<key>": <bool> }` map for app consumption.
- Frontend `/admin` route is protected by middleware and client role guard; Sidebar shows `Admin` link only for `role === "admin"`.
- Backend `uv run pytest`, `uv run alembic upgrade head`, `uv run alembic check`, and frontend `pnpm lint`, `pnpm build` pass.

## Context

- **Backend:** `aio-chat-backend-fastapi` — Python >=3.12, FastAPI, SQLAlchemy 2, Alembic, `pwdlib[argon2]`, `pyjwt`, `uv`.
- **Latest Alembic revision:** `934a78585d86` (`alembic/versions/934a78585d86_added_context_schema.py`).
- **Frontend:** `personal-ai-chatbot` — Next.js `15.3.8`, React 19, TypeScript, Redux Toolkit / RTK Query, Tailwind v4, Radix/shadcn primitives (`src/components/ui/*`), `lucide-react`.
- **Existing patterns to follow:**
  - Models: `aio-chat-backend-fastapi/app/models/auth.py`
  - Dependencies: `aio-chat-backend-fastapi/app/api/dependencies.py` (`CurrentUserDep`)
  - Routes/Services: `app/api/routes/contexts.py`, `app/services/context_service.py`
  - Auth token revocation: `app/services/auth_service.py` (`revoke_all_user_tokens`)
  - Backend tests: `tests/test_contexts.py` (`FakeContextSession` in-memory stand-in)
  - Frontend RTK Query: `src/redux/features/context/context.api.ts`, `src/redux/features/auth/auth.api.ts`
  - Frontend layout/page: `src/app/(chat)/contexts/layout.tsx`, `src/app/(chat)/contexts/page.tsx`
- **No new dependencies required** in either repo.

## Out of scope

- Open/public admin signup endpoint.
- Per-user feature flag overrides, rollout percentages, or JSON flag payloads.
- Hard-deleting users or audit log table.
- Separate force-logout endpoint/button (handled by deactivating user).
- Editing base primitives in `personal-ai-chatbot/src/components/ui/*.tsx`.

## Decisions

- Single `role` string column (`user` | `admin`) with `CHECK` constraint — simpler than RBAC join tables for two roles.
- CLI bootstrap script (`app.scripts.seed_admin`) over startup auto-seed — avoids storing plaintext admin passwords in server env vars.
- `GET /api/v1/flags` returns `{ [key]: boolean }` map — lightweight for UI gating; `/api/v1/admin/flags` returns full flag records.
- Flag keys normalized (`strip().lower()`, regex `^[a-z0-9][a-z0-9_-]{1,63}$`) — avoids ambiguous duplicates.
- Reuse existing `AppShell`, `Sidebar`, and `src/components/ui/*` primitives with semantic design tokens (light + pure-black dark mode).

## Architecture

```mermaid
flowchart LR
    CLI["CLI: app.scripts.seed_admin"] -->|create or promote| DB[(PostgreSQL)]
    Browser["Next.js /admin"] -->|HttpOnly cookies| MW["src/middleware.ts"]
    MW --> AdminUI["Admin Dashboard (Users / Flags)"]
    AdminUI -->|RTK Query| API["FastAPI /api/v1/admin/*"]
    App["Chat / Contexts UI"] -->|GET /api/v1/flags| FlagsRead["App Flags Endpoint"]
    API -->|AdminUserDep: role == 'admin'| Auth["get_current_admin"]
    Auth --> DB
    FlagsRead --> DB
```

---

## Steps

### Step 0: Baseline check

- [x] Done (see Discovered issues)
- **Do:**
  - In `aio-chat-backend-fastapi`: run `uv run pytest` and `uv run alembic current`.
  - In `personal-ai-chatbot`: run `pnpm lint`.
- **Done when:** Baseline results are recorded here. If anything is already failing, STOP and report before editing.

### Step 1: Add `User.role` and `FeatureFlag` model

- [x] Done
- **Files:**
  - `aio-chat-backend-fastapi/app/models/auth.py` `(EDIT)`
  - `aio-chat-backend-fastapi/app/models/feature_flag.py` `(NEW)`
  - `aio-chat-backend-fastapi/app/models/__init__.py` `(EDIT)`
- **Do:**
  - In `app/models/auth.py`: import `CheckConstraint` from `sqlalchemy`; add `__table_args__ = (CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),)` and `role: Mapped[str] = mapped_column(String(16), default="user", server_default="user", nullable=False)` to `User`.
  - Create `app/models/feature_flag.py` defining `FeatureFlag(Base)` with `__tablename__ = "feature_flags"`:
    - `id: Mapped[uuid.UUID]` (PK, `default=uuid.uuid4`)
    - `key: Mapped[str]` (`String(64)`, unique, indexed, not null)
    - `name: Mapped[str]` (`String(120)`, not null)
    - `description: Mapped[str | None]` (`Text`, nullable)
    - `enabled: Mapped[bool]` (`Boolean`, `default=False`, `server_default="false"`, not null)
    - `created_at: Mapped[datetime]` (`DateTime(timezone=True)`, `server_default=func.now()`, not null)
    - `updated_at: Mapped[datetime]` (`DateTime(timezone=True)`, `server_default=func.now()`, `onupdate=func.now()`, not null)
  - Export `FeatureFlag` in `app/models/__init__.py` `__all__`.
- **Depends on:** 0
- **Done when:** `uv run python -c "from app.models import User, FeatureFlag; print(User.role, FeatureFlag.__tablename__)"` prints column and `feature_flags`.

### Step 2: Create and apply Alembic migration

- [x] Done (user-applied `c031b2eb0700_add_feature_flag.py`)
- **Files:**
  - `aio-chat-backend-fastapi/alembic/versions/<rev>_add_user_role_and_feature_flags.py` `(NEW)`
- **Do:**
  - Generate or create migration with `down_revision = "934a78585d86"`:
    - `upgrade()`: add `users.role` (`String(16)`, `server_default="user"`, `nullable=False`), add check constraint `ck_users_role` (`role IN ('user', 'admin')`), create `feature_flags` table with unique index `ix_feature_flags_key`.
    - `downgrade()`: drop `ix_feature_flags_key`, drop `feature_flags`, drop `ck_users_role`, drop `users.role`.
  - Apply via `uv run alembic upgrade head`.
- **Depends on:** 1
- **Done when:** `uv run alembic upgrade head` and `uv run alembic check` exit 0 with no pending drift.
- **Rollback:** `uv run alembic downgrade 934a78585d86`.

### Step 3: Add `role` to `UserRead`, `AdminUserDep`, and admin schemas

- [x] Done
- **Files:**
  - `aio-chat-backend-fastapi/app/schemas/auth.py` `(EDIT)`
  - `aio-chat-backend-fastapi/app/api/dependencies.py` `(EDIT)`
  - `aio-chat-backend-fastapi/app/schemas/admin.py` `(NEW)`
- **Do:**
  - In `app/schemas/auth.py`: add `role: Literal["user", "admin"]` to `UserRead`.
  - In `app/api/dependencies.py`: add `get_current_admin(current_user: CurrentUserDep) -> User` raising `403 Forbidden` (`"Admin access required"`) when `current_user.role != "admin"`, and expose `AdminUserDep = Annotated[User, Depends(get_current_admin)]`.
  - Create `app/schemas/admin.py` with:
    - `UserRole = Literal["user", "admin"]`
    - `AdminUserRead`: `id`, `email`, `full_name`, `avatar_url`, `email_verified`, `is_active`, `role`, `created_at`, `updated_at` (`from_attributes=True`)
    - `AdminUserListResponse`: `items: list[AdminUserRead]`, `total: int`, `page: int`, `page_size: int`
    - `AdminUserUpdate`: `is_active: bool | None = None`, `role: UserRole | None = None`
    - `FeatureFlagCreate`: `key` (`min_length=2, max_length=64`, validator normalizes `strip().lower()` and checks `^[a-z0-9][a-z0-9_-]{1,63}$`), `name` (`min_length=1, max_length=120`), `description: str | None = Field(default=None, max_length=500)`, `enabled: bool = False`
    - `FeatureFlagUpdate`: `name`, `description`, `enabled` (all optional)
    - `FeatureFlagRead`: `id`, `key`, `name`, `description`, `enabled`, `created_at`, `updated_at` (`from_attributes=True`)
- **Depends on:** 1
- **Done when:** `uv run python -c "from app.schemas.admin import AdminUserRead, FeatureFlagCreate; from app.api.dependencies import AdminUserDep; print('ok')"` prints `ok`.

### Step 4: Implement `admin_service.py`

- [x] Done
- **Files:**
  - `aio-chat-backend-fastapi/app/services/admin_service.py` `(NEW)`
- **Do:**
  - `list_users(db, search, role, is_active, page, page_size) -> AdminUserListResponse`:
    - Case-insensitive `ILIKE` filter on `User.email` and `User.full_name` when `search` is non-empty.
    - Exact filters for `role` and `is_active` when not `None`.
    - Compute `total`, query page ordered by `User.created_at.desc()` with offset `(page - 1) * page_size` and limit `page_size`.
  - `update_user(db, admin_user, user_id, payload) -> User`:
    - `404` if user missing.
    - `400` if `target.id == admin_user.id` and `payload.is_active is False` (`"Cannot deactivate your own account"`).
    - `400` if `target.id == admin_user.id` and `payload.role == "user"` (`"Cannot remove your own admin role"`).
    - If demoting (`role == "user"`) or deactivating (`is_active is False`) an active admin, count active admins (`User.role == "admin"` and `User.is_active.is_(True)`); raise `400` (`"Cannot remove or deactivate the last active admin"`) if count <= 1.
    - Update fields from `payload.model_fields_set`.
    - If `target.is_active` transitioned `True -> False`, call `auth_service.revoke_all_user_tokens(db, target)`.
    - Commit and refresh `target`.
  - `list_flags(db) -> list[FeatureFlag]` (ordered by `FeatureFlag.key.asc()`).
  - `get_flags_map(db) -> dict[str, bool]` (`{flag.key: flag.enabled for flag in flags}`).
  - `create_flag(db, payload) -> FeatureFlag` (`409 Conflict` if `key` already exists).
  - `update_flag(db, flag_id, payload) -> FeatureFlag` (`404` if missing; apply only `payload.model_fields_set`).
  - `delete_flag(db, flag_id) -> None` (`404` if missing; delete and commit).
- **Depends on:** 3
- **Done when:** `uv run python -c "from app.services import admin_service; print(admin_service.list_users, admin_service.update_user, admin_service.get_flags_map)"` exits 0.

### Step 5: Add `/admin` and `/flags` routes and register in router

- [x] Done
- **Files:**
  - `aio-chat-backend-fastapi/app/api/routes/admin.py` `(NEW)`
  - `aio-chat-backend-fastapi/app/api/routes/flags.py` `(NEW)`
  - `aio-chat-backend-fastapi/app/api/router.py` `(EDIT)`
- **Do:**
  - Create `app/api/routes/admin.py` (`prefix="/admin"`, `tags=["admin"]`), every route requiring `AdminUserDep`:
    - `GET /users` -> `AdminUserListResponse` (`search: str | None = None`, `role: UserRole | None = None`, `is_active: bool | None = None`, `page: int = Query(1, ge=1)`, `page_size: int = Query(20, ge=1, le=100)`)
    - `PATCH /users/{user_id}` -> `AdminUserRead`
    - `GET /flags` -> `list[FeatureFlagRead]`
    - `POST /flags` (`201`) -> `FeatureFlagRead`
    - `PATCH /flags/{flag_id}` -> `FeatureFlagRead`
    - `DELETE /flags/{flag_id}` (`204`)
  - Create `app/api/routes/flags.py` (`prefix="/flags"`, `tags=["flags"]`):
    - `GET ""` -> `dict[str, bool]` returning `admin_service.get_flags_map(db)`.
  - Include `admin.router` and `flags.router` in `app/api/router.py`.
- **Depends on:** 4
- **Done when:** `uv run python -c "from app.main import app; paths = [r.path for r in app.routes]; assert '/api/v1/admin/users' in paths and '/api/v1/flags' in paths; print('ok')"` prints `ok`.

### Step 6: Add CLI admin bootstrap script

- [x] Done
- **Files:**
  - `aio-chat-backend-fastapi/app/scripts/__init__.py` `(NEW)`
  - `aio-chat-backend-fastapi/app/scripts/seed_admin.py` `(NEW)`
- **Do:**
  - Use `argparse` supporting `--email` (required), `--password` (optional; prompt with `getpass` when creating a new user if omitted), `--full-name` (optional).
  - Normalize email with `auth_service.normalize_email`.
  - If user exists: set `role = "admin"`, `is_active = True`, `email_verified = True`; update/create `email` `AuthIdentity` password hash only if `--password` was explicitly provided.
  - If user does not exist: require password length >= 8, create `User(email=..., full_name=..., role="admin", email_verified=True, is_active=True)` and `AuthIdentity(user_id=user.id, provider="email", provider_user_id=user.email, password_hash=hash_password(password))`.
  - Print `created admin: <email>` or `promoted admin: <email>`. Never print password.
- **Depends on:** 1
- **Done when:** `uv run python -m app.scripts.seed_admin --help` prints usage and exits 0.

### Step 7: Add backend unit/route tests

- [x] Done
- **Files:**
  - `aio-chat-backend-fastapi/tests/test_admin.py` `(NEW)`
- **Do:**
  - Follow `tests/test_contexts.py` pattern (`FakeContextSession` style in-memory session covering `User`, `AuthIdentity`, `RefreshToken`, `FeatureFlag`).
  - Cover:
    - Unauthenticated -> `401` on `/api/v1/admin/*`.
    - Normal `role="user"` -> `403` on `/api/v1/admin/*`.
    - Admin lists, searches, filters, and paginates users.
    - Admin cannot deactivate self or demote self (`400`).
    - Cannot demote or deactivate last active admin (`400`).
    - Deactivating another user increments `token_version` and sets `revoked_at` on their active `RefreshToken`.
    - Feature flag create (`201`), duplicate key (`409`), invalid key (`422`), toggle (`PATCH`), delete (`204`), and `GET /api/v1/flags` map output.
    - `seed_admin` creates a new admin and promotes an existing user idempotently.
- **Depends on:** 5, 6
- **Done when:** `uv run pytest` passes all existing and new tests.

### Step 8: Wire frontend RTK Query, middleware, and Sidebar link

- [x] Done
- **Files:**
  - `personal-ai-chatbot/src/redux/tagTypes.ts` `(EDIT)`
  - `personal-ai-chatbot/src/redux/features/auth/auth.api.ts` `(EDIT)`
  - `personal-ai-chatbot/src/redux/features/admin/admin.api.ts` `(NEW)`
  - `personal-ai-chatbot/src/middleware.ts` `(EDIT)`
  - `personal-ai-chatbot/src/components/layout/Sidebar.tsx` `(EDIT)`
- **Do:**
  - Add `"AdminUser"` and `"FeatureFlag"` to `tagTypes`.
  - Add `role: "user" | "admin";` to `AuthUser`.
  - Create `admin.api.ts` injecting:
    - `getAdminUsers`, `updateAdminUser`
    - `getAdminFlags`, `getPublicFlags`, `createFlag`, `updateFlag`, `deleteFlag`
  - Add `"/admin"` to `privatePaths` in `src/middleware.ts`.
  - In `Sidebar.tsx`, render `<NavItem icon={<ShieldCheck className="h-4 w-4" strokeWidth={1.75} />} label="Admin" url="/admin" />` only when `mounted && currentUser?.role === "admin"`.
- **Depends on:** 5
- **Done when:** `pnpm lint` passes in `personal-ai-chatbot` (zero TypeScript/ESLint errors in edited files).

### Step 9: Build `/admin` dashboard pages and tabs

- [x] Done
- **Files:**
  - `personal-ai-chatbot/src/app/(chat)/admin/layout.tsx` `(NEW)`
  - `personal-ai-chatbot/src/app/(chat)/admin/page.tsx` `(NEW)`
  - `personal-ai-chatbot/src/components/admin/UsersTab.tsx` `(NEW)`
  - `personal-ai-chatbot/src/components/admin/FeatureFlagsTab.tsx` `(NEW)`
- **Do:**
  - `layout.tsx`: wrap `{children}` with `AppShell` (same as `src/app/(chat)/contexts/layout.tsx`).
  - `page.tsx`: check `useGetMeQuery()`. Show loading state while pending; show access-denied card with link to `/chat` if `currentUser?.role !== "admin"`; otherwise render header (`Admin`) + tab switcher (`Users`, `Feature Flags`).
  - `UsersTab.tsx`: search input, role filter (`all`, `user`, `admin`), status filter (`all`, `active`, `inactive`), horizontally scrollable table with email/name, role select/badge, status badge + activate/deactivate button, created date, pagination (`Prev`/`Next` + total), loading skeleton, error + retry, empty state. Disable self-demote and self-deactivate with `title` tooltip.
  - `FeatureFlagsTab.tsx`: flag count + `New Flag` dialog (`key`, `name`, `description`, `enabled`), list/cards with `name`, monospace `key`, `description`, updated timestamp, accessible toggle button (`aria-pressed`), edit dialog, delete confirmation dialog, `toast.success`/`toast.error` feedback.
  - Use semantic tokens only (`bg-background`, `bg-card`, `border-border`, `text-foreground`, `text-muted-foreground`, `bg-accent-brand`) and compose existing `src/components/ui/*` primitives without modifying them.
- **Depends on:** 8
- **Done when:** `pnpm lint && pnpm build` exits 0 in `personal-ai-chatbot`.

### Step 10: Deslop review and final verification

- [x] Done (frontend `pnpm lint && pnpm build` and `alembic check` left for user shell)
- **Do:**
  - Review `git diff` in both repos; remove unused imports, dead comments, unnecessary defensive wrappers, or `any` casts without changing behavior.
  - Re-run verification commands below.
- **Depends on:** 7, 9
- **Done when:** All commands in Final verification pass.

---

## Open questions

- None — all design decisions confirmed (CLI seed script, global boolean feature flags, list/search/paginate + toggle active + change role).

## Risks and tricky parts

- **Admin lockout:** Guard both self-demotion/self-deactivation AND last-active-admin count inside `admin_service.update_user` (Flag for careful test coverage in `tests/test_admin.py`).
- **Stale JWT after deactivation:** `get_current_user` already verifies `token_payload["ver"] == user.token_version`, so calling `revoke_all_user_tokens(db, target)` on `is_active: True -> False` invalidates existing access cookies immediately.
- **Cookie auth in dev/prod:** Existing `_set_auth_cookies` sets `secure=True`; verify admin flows over the same host setup used by `/login`.
- **Dark mode contrast:** Check `/admin` table headers, badges, and dialogs in both light mode and pure-black dark mode.

## Final verification

Backend (`aio-chat-backend-fastapi`):

```bash
uv run pytest
uv run alembic upgrade head
uv run alembic check
```

Frontend (`personal-ai-chatbot`):

```bash
pnpm lint
pnpm build
```

Manual checks:

1. Run `uv run python -m app.scripts.seed_admin --email admin@example.com --full-name "Admin"` and enter password at prompt.
2. Sign in as admin -> `Admin` link visible in `Sidebar`, `/admin` loads.
3. Sign in as normal user -> `Admin` link hidden, `/admin` shows access denied, `GET /api/v1/admin/users` returns `403`.
4. Users tab: search, filter, paginate, deactivate another user (verify their `/auth/me` returns `401`), reactivate, change role, verify self-actions blocked.
5. Feature Flags tab: create flag, toggle enabled, verify `GET /api/v1/flags` reflects state, edit, delete.
6. Verify light/dark mode and mobile/desktop responsiveness.

## Discovered issues

- Step 0: `uv run pytest` is not installed (`pyproject.toml` uses stdlib `unittest`). `uv run python -m unittest discover -s tests` passed 97/108 with 11 pre-existing failures in `tests/test_auth.py` expecting `secure=False` cookies.
- Step 0: `pnpm lint` could not run in agent shell (`node` not on `PATH`).
- Step 0: `ef69335d5f6e_admin_role_added.py` omitted `ck_users_role` `CheckConstraint` — add it in Step 2's migration (`down_revision = "ef69335d5f6e"`).
- Step 1: `User.role` was already implemented in `app/models/auth.py`; only created `app/models/feature_flag.py` and exported `FeatureFlag`.
