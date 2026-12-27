# CORS Setup & Request Flow

This project handles Cross-Origin Resource Sharing (CORS) with FastAPI/Starlette's `CORSMiddleware` and explicit origin configuration loaded through `Settings`.

Because authentication uses `HttpOnly` cookies ([`app/api/routes/auth.py`](../app/api/routes/auth.py)), credentialed CORS is enabled (`allow_credentials=True`) and wildcard origins (`*`) are rejected at startup.

---

## Files Changed & Why

| File                 | Change                                                                                       | Why                                                                                                                                                                                                      |
| :------------------- | :------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `app/core/config.py` | Added `cors_origins: Annotated[list[str], NoDecode] = []` and `parse_cors_origins` validator | Loads explicit allowed origins from `.env` or environment variables, supports comma-separated strings and JSON arrays, normalizes whitespace/trailing slashes, defaults safely to `[]`, and rejects `*`. |
| `app/main.py`        | Added `CORSMiddleware` to `app`                                                              | Handles `OPTIONS` preflight requests and attaches `Access-Control-Allow-*` headers to allowed cross-origin responses.                                                                                    |
| `.env.example`       | Added `CORS_ORIGINS=http://localhost:3000`                                                   | Documents the env var format for local development.                                                                                                                                                      |
| `docker-compose.yml` | Passed `CORS_ORIGINS: ${CORS_ORIGINS:-}` to `api`                                            | Forwards host `.env` / shell values into the Docker container without failing when unset.                                                                                                                |
| `tests/test_main.py` | Added `TestCors`                                                                             | Covers parsing, env loading, wildcard rejection, middleware registration, and allowed/disallowed preflight and `GET` responses.                                                                          |

---

## Configuration

`Settings` in [`app/core/config.py`](../app/core/config.py) defaults `cors_origins` to `[]` (fail-closed: no cross-origin browser requests are allowed until configured).

Set `CORS_ORIGINS` in your local `.env` or deployment environment using either format:

```env
# Comma-separated (recommended)
CORS_ORIGINS=http://localhost:3000,http://localhost:5173

# Or JSON array
CORS_ORIGINS=["http://localhost:3000","https://app.example.com"]
```

### Parsing & validation rules (`parse_cors_origins`)

`NoDecode` disables `pydantic-settings`'s JSON-only decoding for `list[str]` so the `mode="before"` validator can accept both formats:

- Empty or whitespace-only string → `[]`
- String starting with `[` → parsed via `json.loads()` (must be a JSON list of strings)
- Any other string → split on `,`
- Each entry is trimmed of whitespace and trailing `/` (browsers never send a trailing slash in `Origin`)
- Empty entries are skipped
- `*` raises a `ValueError` because wildcard origins cannot be used with `allow_credentials=True`

---

## Middleware Setup (`app/main.py`)

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

| Option              | Value                   | Effect                                                                                             |
| :------------------ | :---------------------- | :------------------------------------------------------------------------------------------------- |
| `allow_origins`     | `settings.cors_origins` | Exact-match allowlist (`origin in self.allow_origins`).                                            |
| `allow_credentials` | `True`                  | Sends `Access-Control-Allow-Credentials: true` so browsers allow cookies on cross-origin requests. |
| `allow_methods`     | `["*"]`                 | Expands internally to all HTTP methods in Starlette's `ALL_METHODS`.                               |
| `allow_headers`     | `["*"]`                 | Echoes back requested headers during preflight (`Access-Control-Allow-Headers`).                   |

---

## Request Flow

CORS is enforced by the **browser**, not by the backend against non-browser clients (`curl`, Postman, server-to-server calls).

```mermaid
flowchart TD
    Req["Incoming HTTP request"] --> CheckPreflight{"Has Origin, method == OPTIONS, and Access-Control-Request-Method?"}

    CheckPreflight -->|Yes| Preflight["CORSMiddleware.preflight_response() (route does NOT run)"]
    Preflight --> PreflightCheck{"Origin in allow_origins (+ method and headers valid)?"}
    PreflightCheck -->|Yes| PreflightOK["200 OK + Allow-Origin, Allow-Credentials, Allow-Methods, Allow-Headers, Max-Age, Vary"]
    PreflightCheck -->|No| PreflightFail["400 Disallowed CORS origin (no Allow-Origin; browser aborts actual request)"]

    CheckPreflight -->|No| Actual["CORSMiddleware.simple_response() (route handler executes)"]
    Actual --> Send{"send() inspects http.response.start"}
    Send --> HasOrigin{"Origin present and allowed?"}
    HasOrigin -->|Yes| AllowResp["Echo Allow-Origin + Allow-Credentials: true + Vary: Origin"]
    HasOrigin -->|No| OmitResp["Omit Allow-Origin + Vary: Origin (Allow-Credentials still set if Origin was sent)"]
```

### 1. Preflight request (Path A)

Triggered automatically by the browser before non-simple requests (for example, `POST /api/v1/auth/login` with `Content-Type: application/json`):

1. Browser sends `OPTIONS /api/v1/auth/login` with `Origin`, `Access-Control-Request-Method: POST`, and `Access-Control-Request-Headers: content-type`.
2. Starlette's `CORSMiddleware.__call__` checks:
   ```python
   origin is not None and method == "OPTIONS" and "access-control-request-method" in headers
   ```
3. `preflight_response()` short-circuits the request—your FastAPI route does **not** run.
4. **Allowed origin:** returns `200 OK` with `Access-Control-Allow-Origin: <origin>`, `Access-Control-Allow-Credentials: true`, `Access-Control-Allow-Methods`, mirrored `Access-Control-Allow-Headers`, `Access-Control-Max-Age: 600` (cached for 10 minutes by the browser), and `Vary`.
5. **Disallowed origin:** returns `400` (`Disallowed CORS origin`) with no `Access-Control-Allow-Origin`. The browser cancels the request and never sends the `POST`.

### 2. Actual or simple request (Path B)

Runs for simple requests (e.g., `GET /api/v1/health`) and for the real request after a preflight succeeds:

1. `simple_response()` forwards the request to your FastAPI route handler and wraps `send()`.
2. When `http.response.start` is emitted:
   - If `Origin` is present, Starlette adds `simple_headers` (`Access-Control-Allow-Credentials: true`).
   - **Allowed origin:** `allow_explicit_origin()` echoes the exact `Access-Control-Allow-Origin: <origin>` (never `*`) and appends `Vary: Origin`. The browser lets JS read the response.
   - **Disallowed origin:** `Access-Control-Allow-Origin` is omitted and `Vary: Origin` is appended. The route handler still executed, but the browser blocks JS from reading the response.

### 3. Requests without an `Origin` header (Path C)

Same-origin calls, `curl`, and tests that omit `Origin` pass straight through to FastAPI. Starlette still appends `Vary: Origin` on `http.response.start` so shared caches do not mix CORS and non-CORS responses.

---

## Frontend & Cookie Auth Requirements

Because auth tokens live in `HttpOnly` cookies ([`app/api/routes/auth.py`](../app/api/routes/auth.py)):

- **Frontend opt-in is required** so the browser sends and stores cookies:

  ```js
  // fetch
  fetch("http://localhost:8000/api/v1/auth/login", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

  // axios
  axios.post("http://localhost:8000/api/v1/auth/login", payload, {
    withCredentials: true,
  });
  ```

- **`SameSite` still applies:** `_set_auth_cookies` sets `samesite="lax"`, which works for same-site origins (e.g., `http://localhost:3000` → `http://localhost:8000`, or `https://app.example.com` → `https://api.example.com`). If your production frontend and backend use different registrable domains, browsers will still withhold cookies on cross-site XHR/`fetch` even when CORS passes—you would need `samesite="none"` with `secure=True` (HTTPS) plus CSRF protection for state-changing routes.

---

## Common Pitfalls

- **CORS is not authentication or firewalling:** Non-preflight requests from disallowed origins still execute the route handler; the browser only blocks JavaScript from reading the response. Keep auth and CSRF defenses on endpoints.
- **Wildcard `*` breaks credentialed CORS:** `Settings` rejects `*` immediately so misconfiguration fails at startup instead of silently accepting arbitrary origins.
- **Trailing slashes break exact matching:** Starlette compares `origin in self.allow_origins` literally; `parse_cors_origins` strips trailing `/` automatically.
- **Unset `CORS_ORIGINS` blocks all browser cross-origin calls:** Check `.env` (and `docker-compose.yml` env forwarding) if a local frontend sees missing `Access-Control-Allow-Origin` headers.

---

## Verification

### Automated tests

```bash
uv run python -m unittest discover -s tests -v
```

`TestCors` in [`tests/test_main.py`](../tests/test_main.py) verifies config parsing, env loading, wildcard rejection, middleware registration, and both allowed and disallowed `OPTIONS`/`GET` responses.

### Manual `curl` checks

Start the server with `CORS_ORIGINS=http://localhost:3000` set in `.env`, then run:

```bash
# Allowed preflight (expect 200 OK + Access-Control-Allow-Origin: http://localhost:3000)
curl -i -X OPTIONS http://localhost:8000/api/v1/auth/login \
  -H "Origin: http://localhost:3000" \
  -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: content-type"

# Disallowed preflight (expect 400 Disallowed CORS origin, no Access-Control-Allow-Origin)
curl -i -X OPTIONS http://localhost:8000/api/v1/auth/login \
  -H "Origin: https://evil.example" \
  -H "Access-Control-Request-Method: POST"

# Allowed GET (expect 200 OK + Access-Control-Allow-Origin + Access-Control-Allow-Credentials: true)
curl -i http://localhost:8000/api/v1/health \
  -H "Origin: http://localhost:3000"
```

---

## Related Files

- [`app/core/config.py`](../app/core/config.py) — `Settings.cors_origins` and `parse_cors_origins`
- [`app/main.py`](../app/main.py) — `CORSMiddleware` registration
- [`app/api/routes/auth.py`](../app/api/routes/auth.py) — `HttpOnly` cookie attributes (`samesite`, `secure`)
- [`tests/test_main.py`](../tests/test_main.py) — `TestCors`
- [`concepts/authentication-implementation-guide.md`](../concepts/authentication-implementation-guide.md) — auth & CORS checklist
