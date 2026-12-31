# Issues and improvement plan

- **Written:** 2026-12-31, from a recruiter-style review of both repos
- **Score at review:** 7.5/10 for a junior to lower-mid full-stack portfolio project
- **Goal:** 8.5+
- `frontend/` means `personal-ai-chatbot/`; `backend/` means `aio-chat-backend-fastapi/`

**What was checked:** most of the core backend was read, the frontend was only skimmed, and the app was not run in a browser. All 174 backend tests passed, and frontend typecheck and lint were clean. Expect more frontend issues than are listed here.

## Order of work

| # | Task | Priority | Size |
|---|---|---|---|
| 1 | Fix the frontend README and homepage copy | High | Small |
| 2 | Add a demo video, screenshots and live link | High | Small to medium |
| 3 | Add rate limiting | High | Medium |
| 4 | Add CI to both repos | High | Small |
| 5 | Fix the blocking database call in chat | High | Small |
| 6 | Add email verification | Medium | Medium |
| 7 | Harden refresh tokens and registration | Medium | Medium |
| 8 | Test against real Postgres | Medium | Medium |
| 9 | Add frontend tests | Medium | Medium |
| 10 | Make video imports survive a restart | Medium | Medium |
| 11 | Clean up the frontend repo | Medium | Small |
| 12 | Save chat history on the server | Low | Large |

Tasks 1, 2, 4 and 11 change the first impression most. Do them before sending out applications.

## High priority

### 1. Frontend README and homepage copy are out of date

**Problem:** AI calls and login moved to the backend, but the text still describes the old app. Someone following the README cannot get it running.

- `frontend/README.md` asks for `OPENROUTER_API_KEY` and describes `src/app/api/chat/route.ts`, which no longer exists. The Docker commands pass the same unused key.
- It never says that the backend is required, or mentions `NEXT_PUBLIC_BACKEND_URL`, which `.env.example` does have.
- `src/components/home/About.tsx:18` and `src/data/features.ts:74` promise no account gate, but chat requires login.
- `src/data/features.ts:56` and `:74` say contexts stay in the browser. They are now stored by the backend.
- `src/components/home/WorkspacePreview.tsx:52` still shows `/api/chat`.

**Done when:**
- [ ] A new person can run both repos using only the READMEs
- [ ] No text mentions the old route, the old key or account-free use
- [ ] Each README links to the other repo

### 2. No demo in either README

**Problem:** many recruiters will not clone the project, so they never see the notebook feature.

**Do:**
- Record 45-60 seconds: paste a YouTube link, ask a question, click a citation, then show normal chat.
- Upload the MP4 through GitHub's README editor (10 MB limit on a free plan).
- Add 2-3 screenshots, a simple architecture diagram and a live link.
- When deploying, test video import on the server early. YouTube may block its IP; the backend already has proxy settings for this.

**Done when:**
- [ ] The video, screenshots and live link are near the top of the frontend README
- [ ] No API keys or personal emails are visible in the recording

### 3. No rate limiting

**Problem:** passwords can be guessed without limit, and one user can use up the shared OpenRouter quota.

**Do:**
- Limit `/auth/login`, `/auth/register` and `/auth/google` by IP. Limit login by email too.
- Limit `/chat`, `/chat/title`, notebook chat and adding or retrying videos by user.
- Return `429` with a `Retry-After` header, and show a clear message in the frontend.
- Use a shared store such as Redis if the API runs more than one process. In-memory counters are separate for each process.
- Behind a proxy, make sure the real client IP is used.

**Done when:**
- [ ] Tests cover a blocked request and a request allowed after the wait

### 4. No CI

**Problem:** neither repo has a `.github` folder, so nothing shows that the checks pass.

**Do:** add a GitHub Actions workflow to each repo, run on push and pull request.
- Backend: `uv sync --frozen`, then `uv run python -m unittest discover -s tests`. Consider adding Ruff.
- Frontend: install, typecheck, lint and build.

**Done when:**
- [ ] Both workflows pass and each README shows the badge

### 5. Chat route can block other requests

**Problem:** `create_chat_completion` in `backend/app/api/routes/chat.py` is `async`, but calls `context_service.get_context` directly. That is a synchronous database query, so a slow one holds up every request in that process.

**Do:** wrap the call in `run_in_threadpool`. The notebook chat route already does this.

**Done when:**
- [ ] No `async` route makes a direct synchronous database call

## Medium priority

### 6. Email verification does not exist

**Problem:** accounts made with email and password start unverified, and users have no way to change that. If they later use Google with the same email, `backend/app/services/auth_service.py:152` tells them to verify first, which is impossible.

**Do:** send a single-use, expiring link, store only the token's hash, and add verify and resend endpoints. Password reset can reuse the same parts.

Keep the current rule that blocks linking to unverified accounts. It prevents account takeover.

**Done when:**
- [ ] A user can register, verify, then sign in with Google to the same account

### 7. Refresh token and registration gaps

All in `backend/app/services/auth_service.py`:

- **Reuse is not detected.** A revoked token is rejected, but the other sessions stay active. Reuse can mean a token was stolen, so revoke the sessions that came from it.
- **Refresh can race.** Two requests at the same moment can both read the token as valid and each get a new pair. Lock the row or use one conditional `UPDATE`.
- **Registration can race.** Two sign-ups with the same email can both pass the check. The second then hits the database constraint and is not handled as a `409`. Catch `IntegrityError`, as `source_service.create_source` does.
- **Login timing differs.** Unknown emails return before any password hashing, so response time can reveal which emails exist. Verify against a dummy hash.

Two browser tabs may refresh together, so allow for that before treating reuse as theft.

**Done when:**
- [ ] Each case has a test

### 8. Tests do not use a real database

**Problem:** no test setup for a real Postgres database was found. Vector search, constraints, cascades and migrations can break while the tests still pass.

**Do:** add a small integration suite using the `pgvector` image, and run it in CI. Cover:
- [ ] `alembic upgrade head` on an empty database
- [ ] Vector search returns the closest chunk, only from the chosen videos
- [ ] A user cannot read another user's notebooks or contexts
- [ ] Deleting a notebook removes its videos and chunks

### 9. No frontend tests

**Do:** start with logic that is easy to break, using Vitest:
- [ ] `src/lib/remarkCitations.ts`
- [ ] `src/lib/chatPayload.ts`
- [ ] `src/lib/authRedirect.ts`, including links to outside sites
- [ ] `src/lib/sanitizeMermaid.ts`

Then add one Playwright test: log in, open a notebook, ask a question and see a citation. Use a fake AI response.

### 10. Video imports are lost on restart

**Problem:** imports use FastAPI `BackgroundTasks`, which run inside the API process. If it restarts, the video stays pending or processing until the user retries after the stale timeout.

**Do:** the smallest fix is to requeue stale imports at startup. A separate worker with a job queue is stronger, and worth it only if the app gets real traffic.

**Done when:**
- [ ] Restarting the API during an import still ends in ready or failed without user action

### 11. Frontend repo is cluttered

**Problem:** about 3,600 tracked files are AI tool files in `.agents`, `.claude` or `.impeccable`. They bury about 130 project files and distract from your own work. The repo also tracks both `package-lock.json` and `pnpm-lock.yaml`.

**Do:**
- Stop tracking tool files you do not need to share: add them to `.gitignore`, then use `git rm -r --cached`. This keeps your local copies.
- Keep `pnpm-lock.yaml`, which the Dockerfile uses, and remove `package-lock.json`.
- Consider splitting `src/components/chat/ChatMessageItem.tsx` (710 lines).

**Done when:**
- [ ] The repo's front page mostly shows project files, with one lockfile

## Low priority

### 12. Chat history lives only in the browser

**Problem:** normal chats are saved in `localStorage`, so they do not follow the user to another device. Also check whether logging out and into another account on the same browser shows the first user's chats. If it does, treat that as a high-priority privacy bug.

**Do:** store conversations and messages in the backend, and decide what happens to existing local chats.

## Interview preparation

Be ready to explain these without notes:

- Why refresh tokens are rotated, and what happens if one is stolen
- Why Google login is not linked to an unverified email account
- When the app sends the full transcript instead of using vector search
- What happens to a video import if the server restarts
- What you would change first for 10,000 users
- Which parts AI tools helped with, and how you checked the result
