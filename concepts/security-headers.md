# Security Headers Middleware (FastAPI Equivalent of `helmet()`)

This project adds baseline HTTP security response headers with a lightweight, zero-dependency pure ASGI middleware—[`SecurityHeadersMiddleware`](../app/core/middleware.py)—registered in [`app/main.py`](../app/main.py).

If you are coming from Node.js/Express where `app.use(helmet())` bundles default response headers, this plays the same role without adding an extra package to `pyproject.toml`.

> **Quick clarification:** In a Node.js + Prisma + TypeScript project, `helmet()` is Express HTTP middleware rather than Prisma. In this stack, **FastAPI** replaces Express and **SQLAlchemy** replaces Prisma.

---

## Files Changed & Why

| File | Change | Why |
| :--- | :--- | :--- |
| `app/core/middleware.py` | Added `SecurityHeadersMiddleware`, `BASE_SECURITY_HEADERS`, `HSTS_HEADER_NAME`, `HSTS_HEADER_VALUE` | Pure ASGI middleware that injects baseline security headers on every HTTP response without `BaseHTTPMiddleware` overhead or external dependencies. |
| `app/main.py` | Registered `SecurityHeadersMiddleware` after `CORSMiddleware` | Runs outermost (Starlette LIFO order) so headers cover normal routes, errors (`404`/`422`), and `CORSMiddleware` `400` preflight rejections. |
| `tests/test_main.py` | Added `TestSecurityHeaders` | Verifies middleware order, headers on normal/404/preflight responses, environment-gated HSTS, header override preservation, and non-HTTP passthrough. |
| `concepts/security-headers.md` | Added this guide | Documents the mental model, header breakdown, request flow, intentional omissions, and verification steps. |

No changes were needed to `pyproject.toml`, `app/core/config.py`, `.env.example`, `Dockerfile`, or `docker-compose.yml`—HSTS reuses the existing `ENVIRONMENT` setting (`settings.environment`, defaulting to `"production"`).

---

## Mental Model

Think of HTTP security headers as **safety instructions stamped on every outgoing response** telling the browser how strictly to handle it:

```text
Express:  app.use(helmet())                ──► wraps every route, sets response headers
FastAPI:  app.add_middleware(              ──► wraps every ASGI HTTP request/response
              SecurityHeadersMiddleware,
              enable_hsts=...,
          )
```

Why pure ASGI (`__call__`) instead of `@app.middleware("http")`?

- FastAPI's `@app.middleware("http")` uses Starlette's `BaseHTTPMiddleware`, which adds an internal streaming wrapper and task overhead around every request.
- A pure ASGI middleware only intercepts the `http.response.start` message, mutates headers in place via `MutableHeaders`, and forwards everything else untouched.
- Non-HTTP scopes (`lifespan`, `websocket`) pass straight through without wrapping `send`.

---

## Headers Applied

| Header | Value | When Sent | What It Protects Against |
| :--- | :--- | :--- | :--- |
| `X-Content-Type-Options` | `nosniff` | Always | Stops browsers from guessing (MIME-sniffing) a response's content type away from `Content-Type` (e.g., treating text/JSON as executable script). |
| `X-Frame-Options` | `DENY` | Always | Stops other sites from embedding responses in `<iframe>` tags (clickjacking). |
| `Referrer-Policy` | `no-referrer` | Always | Prevents browsers from leaking URL/path information in the `Referer` header (matches Helmet's default). |
| `X-Permitted-Cross-Domain-Policies` | `none` | Always | Blocks legacy cross-domain policy files (Adobe Flash/Acrobat) from reading responses (matches Helmet's default). |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` | Only when `ENVIRONMENT=production` (case-insensitive) | Tells browsers to use HTTPS exclusively for 1 year across this domain and its subdomains (HSTS). |

### Preserving route-specific overrides

`SecurityHeadersMiddleware` uses `headers.setdefault(name, value)`:

- If a route or inner middleware did not set a header, the safe default is added.
- If a specific endpoint explicitly sets its own header (for example, `X-Frame-Options: SAMEORIGIN` on an embeddable HTML route), that value is kept instead of overwritten.

---

## Middleware Registration & Ordering (`app/main.py`)

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Register after CORSMiddleware so it wraps outermost (LIFO) and covers preflight responses too.
app.add_middleware(
    SecurityHeadersMiddleware,
    enable_hsts=settings.environment.lower() == "production",
)
```

Starlette builds its middleware stack in **LIFO order** (each `add_middleware()` call inserts at index `0` of `app.user_middleware`). The **last** middleware registered is the **outermost** wrapper:

1. Incoming request enters `SecurityHeadersMiddleware` first.
2. `SecurityHeadersMiddleware` wraps `send` with `send_with_security_headers` and calls `CORSMiddleware`.
3. `CORSMiddleware` either short-circuits (`OPTIONS` preflight) or forwards into the FastAPI router.
4. When any response emits `http.response.start`, `send_with_security_headers` stamps the security headers before bytes leave the server.

---

## Request Flow

```mermaid
flowchart TD
    Req["Incoming ASGI event"] --> IsHttp{"scope['type'] == 'http'?"}
    IsHttp -->|No| Pass["Call inner app directly (lifespan, websocket)"]
    IsHttp -->|Yes| Wrap["Wrap send() with send_with_security_headers()"]
    Wrap --> Cors["CORSMiddleware"]
    Cors -->|Disallowed OPTIONS preflight| Preflight400["400 Disallowed CORS origin"]
    Cors -->|Allowed OPTIONS preflight| Preflight200["200 OK + Access-Control-Allow-*"]
    Cors -->|Regular request| Route["FastAPI route handler / 404 / 422"]
    Preflight400 --> Start["http.response.start intercepted"]
    Preflight200 --> Start
    Route --> Start
    Start --> Apply["MutableHeaders.setdefault() applies BASE_SECURITY_HEADERS (+ HSTS in production)"]
    Apply --> Out["Response sent to client"]
```

---

## Comparison With `helmet()` Defaults (What Was Intentionally Left Out)

| Helmet Default | Status Here | Reason |
| :--- | :--- | :--- |
| `X-Content-Type-Options: nosniff` | **Enabled** | Safe for all JSON APIs and responses. |
| `X-Frame-Options` | **Enabled (`DENY`)** | Stricter than Helmet's `SAMEORIGIN`; API endpoints should not be framed. |
| `Referrer-Policy: no-referrer` | **Enabled** | Safe default matching Helmet. |
| `X-Permitted-Cross-Domain-Policies: none` | **Enabled** | Safe default matching Helmet. |
| `Strict-Transport-Security` | **Enabled in production only** | Avoids pinning `http://localhost` to HTTPS during local development. |
| `Content-Security-Policy` (CSP) | **Omitted for now** | Mostly protects HTML documents. A strict default like `default-src 'self'` breaks FastAPI's Swagger UI (`/docs`) and ReDoc (`/redoc`), which load CDN scripts/styles and inline JS. Add CSP later at your reverse proxy or only on HTML routes (or exempt `/docs`, `/redoc`, `/openapi.json`). |
| `Cross-Origin-Resource-Policy: same-origin` | **Omitted for now** | JSON `fetch` calls are governed by CORS, not `CORP`, but `CORP: same-origin` blocks cross-origin frontends from embedding images, downloads, or static assets served by the API. |
| `Cross-Origin-Opener-Policy: same-origin` | **Omitted for now** | Only isolates browser document windows (relevant to HTML pages / popup flows, not JSON API responses). |
| `Origin-Agent-Cluster: ?1` | **Omitted for now** | Browser document process-isolation hint; no effect on JSON API responses. |
| `X-DNS-Prefetch-Control: off` | **Omitted for now** | Applies to HTML `<link>`/`<a>` navigation rather than JSON APIs. |
| `X-Download-Options: noopen` | **Omitted for now** | Legacy IE8 file-download header; modern browsers ignore it. |
| `X-XSS-Protection: 0` | **Omitted for now** | Only turns off the deprecated legacy IE/old-Chrome XSS Auditor. |
| Remove `X-Powered-By` | **Not needed / different header** | FastAPI does not send `X-Powered-By`. However, **Uvicorn sends `Server: uvicorn`** by default—see below. |

### Hiding `Server: uvicorn`

The `fastapi run` CLI wrapper used in [`Dockerfile`](../Dockerfile) and [`docker-compose.yml`](../docker-compose.yml) does not expose Uvicorn's `--no-server-header` flag. To remove or replace `Server: uvicorn`, use one of:

- **Reverse proxy (recommended in production):** Strip or override the `Server` header in Nginx, Caddy, Traefik, or Cloudflare.
- **Direct Uvicorn command:** Replace `fastapi run app/main.py ...` with:
  ```bash
  uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-server-header
  ```

---

## Common Pitfalls

- **Registering `SecurityHeadersMiddleware` *before* `CORSMiddleware`:** Because Starlette wraps middleware in LIFO order, placing it before `CORSMiddleware` leaves `400` preflight rejections without security headers.
- **Sending HSTS on local HTTP:** Never force `Strict-Transport-Security` on `http://localhost` during development; browsers cache it and can refuse plain HTTP requests afterward. [`.env.example`](../.env.example) currently defaults to `ENVIRONMENT=production`, so set `ENVIRONMENT=development` in your local `.env`.
- **Adding global strict CSP blindly:** If you later add `Content-Security-Policy`, test `/docs` and `/redoc`—or disable docs in production / exempt those paths.
- **Expecting headers to replace other defenses:** Just like `helmet()`, this is **defense-in-depth**. Keep `CORSMiddleware` ([`concepts/cors.md`](./cors.md)), `HttpOnly`/`SameSite`/`Secure` cookies ([`app/api/routes/auth.py`](../app/api/routes/auth.py)), CSRF protection (if using cross-site cookies), and rate limiting in place.
- **Production reverse proxy duplication:** If Nginx/Caddy/Cloudflare also sets these headers, make sure the values agree (or let the proxy own `Strict-Transport-Security` so you do not send conflicting policies).

---

## Alternative Options (When You Might Switch)

- **[`secure`](https://pypi.org/project/secure/) package (`uv add secure`):** Choose this if you want a prebuilt Helmet-style preset and typed header builders (e.g., `ContentSecurityPolicy`) via `Secure.with_default_headers()` and `SecureASGIMiddleware`.
- **Reverse proxy / CDN headers:** Choose this when multiple services share one edge gateway and you want security headers (plus `Server` stripping and TLS termination) configured in one place.
- **Built-in Starlette security middlewares:** FastAPI also ships `TrustedHostMiddleware` (blocks spoofed `Host` headers) and `HTTPSRedirectMiddleware` (redirects `http://` → `https://`) if your deployment needs them at the app layer rather than the proxy.

---

## Verification

### Automated tests

```bash
uv run python -m unittest discover -s tests -v
```

`TestSecurityHeaders` in [`tests/test_main.py`](../tests/test_main.py) verifies:

- `SecurityHeadersMiddleware` is registered outermost (before `CORSMiddleware` in `app.user_middleware`).
- Base headers are set on `GET /`, `GET /api/v1/health`, `404` responses, and disallowed `OPTIONS` preflight (`400`) responses.
- `Strict-Transport-Security` is sent when `ENVIRONMENT=production` and omitted when `ENVIRONMENT=development`.
- Existing response headers set by an inner handler are preserved (`setdefault`).
- Non-HTTP ASGI scopes (`lifespan`) pass straight through untouched.

### Manual `curl` checks

With the server running:

```bash
# Inspect headers on health endpoint
curl -i http://localhost:8000/api/v1/health

# Expected in production (ENVIRONMENT=production):
#   x-content-type-options: nosniff
#   x-frame-options: DENY
#   referrer-policy: no-referrer
#   x-permitted-cross-domain-policies: none
#   strict-transport-security: max-age=31536000; includeSubDomains
```

In development (`ENVIRONMENT=development`), the four base headers should appear and `strict-transport-security` should be absent.

---

## Related Files

- [`app/core/middleware.py`](../app/core/middleware.py) — `SecurityHeadersMiddleware` implementation
- [`app/main.py`](../app/main.py) — middleware registration and ordering
- [`app/core/config.py`](../app/core/config.py) — `Settings.environment`
- [`tests/test_main.py`](../tests/test_main.py) — `TestSecurityHeaders` and `TestCors`
- [`concepts/cors.md`](./cors.md) — CORS setup and request flow
