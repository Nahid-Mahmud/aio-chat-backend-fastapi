# Implementation Guide: FastAPI AI Chat (OpenRouter Streaming + Context)

This is a step-by-step guide to implement **AI chat completion streaming** in this repo (`personal-ai-backend`) on your own, tailored to the current FastAPI + SQLAlchemy 2.x + PostgreSQL + `uv` setup (and mapped to concepts you already know from Next.js + TypeScript in `personal-ai-chatbot`).

> **Repo note:** All backend links are relative to this repo (`aio-chat-backend-fastapi`). Frontend references point to the sibling repo `personal-ai-chatbot`. Every contract, limit, and line below is checked against the current code of both repos.

---

## How to follow this guide (important)

This guide is built to be done **one small piece at a time**.

1. Do **one numbered part at a time** (e.g. `4.1`, then `4.2`). Each block is small enough to read in one sitting.
2. Parts are **cumulative**. When a part says "append to the file", paste it below what you already wrote. When it says "replace", replace only that part.
3. Stop at every **▶ Checkpoint** and run it. It proves the current piece works before you add more.
4. For the endpoint work (Steps 4–6), follow the **build order** below: schemas → service helpers → streaming function → route → router registration → tests.

### Build order (do in this order)

1. **Step 1 — Package**: install `openai` (`AsyncOpenAI` SDK — handles SSE streaming & errors for us)
2. **Step 2 — Settings**: add OpenRouter env vars to `app/core/config.py`, `.env`, `.env.example`, `docker-compose.yml`
3. **Step 3 — Constants**: create `app/core/ai_models.py` (model allowlist + attachment budgets)
4. **Step 4 — Schemas**: create `app/schemas/chat.py` (mirror `src/types/chat.ts` & `src/app/api/chat/route.ts`)
5. **Step 5 — Service**: create `app/services/chat_service.py` (reasoning extractor, `AsyncOpenAI` stream → NDJSON)
6. **Step 6 — Route**: create `app/api/routes/chat.py` + wire into `app/api/router.py`
7. **Step 7 — Tests**: create `tests/test_chat.py` (no real API key spent)
8. **Step 8 — Frontend cutover**: update `personal-ai-chatbot/src/utils/callOpenRouter.ts`

Mental model of the whole feature:

```text
Current (frontend-only AI proxy in personal-ai-chatbot):
  Browser (useChatSession → callOpenRouter)
      │  POST /api/chat  (JSON: model, messages, reasoning)
      ▼
  Next.js Route Handler (src/app/api/chat/route.ts)
      │  POST https://openrouter.ai/api/v1/chat/completions  (stream: true)
      ▼
  OpenRouter SSE ("data: {...}\n\n") → NDJSON → Browser ReadableStream

Target (backend-owned AI proxy in aio-chat-backend-fastapi):
  Browser (useChatSession → callOpenRouter, credentials: "include")
      │  POST /api/v1/chat  (HttpOnly access_token cookie + JSON body)
      ▼
  route (app/api/routes/chat.py)  →  validates cookie (CurrentUserDep) + Pydantic body
      │                                     ↓
      │                              service (app/services/chat_service.py)
      │                                     ├── optional: load ChatContext from DB via context_id
      │                                     └── AsyncOpenAI.chat.completions.create(stream=True)
      ▼                                     ↓
  Browser ReadableStream  ←  StreamingResponse (application/x-ndjson)  ←  chunk mapper
```

---

## Current status (verified against the code)

| Step | Status | Evidence / what is left |
| :--- | :----- | :---------------------- |
| Existing: Auth (`CurrentUserDep`) | ✅ Ready | Cookie-based JWT auth in [`app/api/dependencies.py`](../app/api/dependencies.py). |
| Existing: Contexts CRUD | ✅ Ready | `/api/v1/contexts` + `context_service.get_context` in [`app/services/context_service.py`](../app/services/context_service.py). |
| Existing: CORS with credentials | ✅ Ready | `CORSMiddleware` in [`app/main.py`](../app/main.py) allows `settings.cors_origins` with `allow_credentials=True`. |
| 1. `openai` package | ✅ Done | Added to [`pyproject.toml`](../pyproject.toml) and `uv.lock` (run `uv sync` locally if `.venv` is out of date). |
| 2. OpenRouter settings + `.env` | ✅ Done | Present in [`app/core/config.py`](../app/core/config.py), `.env`, [`.env.example`](../.env.example), and [`docker-compose.yml`](../docker-compose.yml). |
| 3. Model allowlist & limits | ✅ Done | Implemented in [`app/core/ai_models.py`](../app/core/ai_models.py). |
| 4. Pydantic schemas | ✅ Done | Implemented in [`app/schemas/chat.py`](../app/schemas/chat.py). |
| 5. Chat service | ✅ Done | Implemented in [`app/services/chat_service.py`](../app/services/chat_service.py). |
| 6. Chat route + router wiring | ✅ Done | Implemented in [`app/api/routes/chat.py`](../app/api/routes/chat.py) and registered in [`app/api/router.py`](../app/api/router.py). |
| 7. Verification tests | ✅ Written | [`tests/test_chat.py`](../tests/test_chat.py) implemented (run `uv run pytest tests/test_chat.py`). |
| 8. Frontend cutover | ✅ Done | Wired via RTK Query (`src/redux/features/chat/chat.api.ts`), `callOpenRouter.ts`, and `useChatSession.ts` (`${NEXT_PUBLIC_BACKEND_URL}/chat`, `credentials: "include"`, `context_id`). Old `src/app/api/chat/route.ts` and frontend `OPENROUTER_API_KEY` removed. |

---

## Reference: Frontend Contract (verified in `personal-ai-chatbot`)

Before writing backend code, here is the exact contract the frontend currently uses:

| Frontend file | Responsibility |
| :--- | :--- |
| `src/app/api/chat/route.ts` | Validates `messages`, `model`, `reasoning`, attachment counts/sizes; calls OpenRouter; converts SSE → NDJSON |
| `src/data/models.ts` | `AI_MODELS` allowlist (currently only `"openrouter/free"`) and `DEFAULT_MODEL_ID` |
| `src/types/chat.ts` | `ChatApiMessage`, `ChatApiContentPart`, and `StreamChunk` types |
| `src/lib/chatPayload.ts` | Builds message list, prepends `system` message from selected context, encodes images/PDFs as base64 data URLs |
| `src/utils/callOpenRouter.ts` | Calls `POST /api/chat`, reads NDJSON line by line, accumulates `content` + `reasoning`, calls `onChunk` |
| `src/lib/createAssistantStream.ts` | Batches chunks with `requestAnimationFrame`, tracks `reasoningDurationMs`, dispatches Redux actions |
| `src/hooks/useChatSession.ts` | Orchestrates `sendMessage`, `regenerate`, `editAndResend`, `stop` (`AbortController`), context lookup |
| `src/utils/getFriendlyErrorMessage.ts` | Maps HTTP status codes (`400`, `401`, `403`, `404`, `413`, `429`, `5xx`) into user-safe messages |

### Request shape (`POST /api/v1/chat`)

```json
{
  "model": "openrouter/free",
  "messages": [
    { "role": "system", "content": "Context information: ..." },
    { "role": "user", "content": "Hello" },
    {
      "role": "user",
      "content": [
        { "type": "text", "text": "Summarize this" },
        { "type": "image_url", "image_url": { "url": "data:image/png;base64,..." } },
        { "type": "file", "file": { "filename": "doc.pdf", "file_data": "data:application/pdf;base64,..." } }
      ]
    }
  ],
  "reasoning": { "enabled": true }
}
```

### Validation limits (from `src/app/api/chat/route.ts`)

| Limit | Value | Status code |
| :--- | :--- | :--- |
| Max text length (string or text part) | `100_000` chars | `400` in the current Next.js proxy; `422` with the proposed Pydantic schemas |
| Max single image data URL | `1_500_000` chars | `400` in the current Next.js proxy; `422` with the proposed Pydantic schemas |
| Max single PDF data URL | `2_850_000` chars | `400` in the current Next.js proxy; `422` with the proposed Pydantic schemas |
| Max PDF filename length | `255` chars (non-empty after trimming) | `400` in the current Next.js proxy; `422` with the proposed Pydantic schemas |
| Max images per message / per request | `4` / `8` | `400` in the current Next.js proxy; `400` with the proposed route budget checks |
| Max PDFs per message / per request | `1` / `1` | `400` in the current Next.js proxy; `400` with the proposed route budget checks |
| Max total attachment chars per request | `5_000_000` chars | `413` |

The proposed FastAPI implementation preserves the frontend's `400` status for model and attachment-count errors, and `413` for the total attachment budget. Pydantic validation errors (for example, invalid roles or malformed content parts) use FastAPI's default `422`; this is a deliberate status-code difference unless you add a custom validation exception handler.

### Response stream format (`application/x-ndjson`)

Headers: `Content-Type: application/x-ndjson; charset=utf-8`, `Cache-Control: no-cache, no-transform`

Each line is one JSON object followed by `\n`:

```json
{"type": "reasoning", "text": "Let me think..."}
{"type": "content", "text": "Here is "}
{"type": "content", "text": "the answer."}
```

### Error body shape

`callOpenRouter.ts` reads `data?.error`. The route's explicit model and attachment-budget errors return `{"error": "..."}`. FastAPI's default Pydantic validation response uses `{"detail": [...]}`; the frontend falls back to a status-based message when `error` is absent.

---

## Step 1: Install `openai`

Add `openai` to [`pyproject.toml`](../pyproject.toml):

```bash
uv add openai
```

| Package | Purpose | TS / Next.js Equivalent |
| :--- | :--- | :--- |
| `openai` (`AsyncOpenAI`) | Async OpenAI-compatible SDK with built-in SSE streaming, retries, and typed errors | native `fetch()` + manual SSE loop |
| `StreamingResponse` (FastAPI) | Sends yielded chunks to the client as they arrive | `new Response(readableStream)` |
| `pydantic` (already installed) | Validates JSON request body and content parts | manual sanitizers / `zod` |

Why:
- `requests` (already installed for `google-auth`) is synchronous and **blocks** FastAPI's event loop during a multi-second AI stream.
- `AsyncOpenAI` uses `httpx` under the hood, parses SSE `data: ` frames and `[DONE]` automatically, handles retries/timeouts, and gives typed errors (`APIStatusError`, `APIConnectionError`).
- **Important:** Use **Chat Completions API** (`client.chat.completions.create(..., stream=True)`), **not** the Responses API — OpenRouter's endpoint (`https://openrouter.ai/api/v1/chat/completions`) uses Chat Completions API.

**▶ Checkpoint:** `uv run python -c "import openai; print(openai.__version__)"`

---

## Step 2: Add OpenRouter Settings

### 2.1 Add fields to `app/core/config.py`

In [`app/core/config.py`](../app/core/config.py), append these fields inside `Settings` (below `google_client_id`):

```python
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_site_url: str = "http://localhost:3000"
    openrouter_app_title: str = "Personal Chatbot"
```

Why: the empty-string default lets the backend start without an OpenRouter key, while the chat endpoint returns a clear `500` if a request is made before the key is configured. This keeps unrelated backend routes usable during local setup.

### 2.2 Add matching variables to `.env`, `.env.example`, and `docker-compose.yml`

Add to `.env` (real key) and [`.env.example`](../.env.example) (placeholder):

```env
OPENROUTER_API_KEY=your-openrouter-api-key
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_SITE_URL=http://localhost:3000
OPENROUTER_APP_TITLE="Personal Chatbot"
```

Add under `services.api.environment` in [`docker-compose.yml`](../docker-compose.yml):

```yaml
      OPENROUTER_API_KEY: ${OPENROUTER_API_KEY}
      OPENROUTER_BASE_URL: ${OPENROUTER_BASE_URL:-https://openrouter.ai/api/v1}
      OPENROUTER_SITE_URL: ${OPENROUTER_SITE_URL:-http://localhost:3000}
      OPENROUTER_APP_TITLE: ${OPENROUTER_APP_TITLE:-Personal Chatbot}
```

**▶ Checkpoint:** `uv run python -c "from app.core.config import get_settings; s = get_settings(); print(s.openrouter_base_url, bool(s.openrouter_api_key))"`

---

## Step 3: Create `app/core/ai_models.py` (allowlist + limits)

Create [`app/core/ai_models.py`](../app/core/ai_models.py) with the exact constants from `personal-ai-chatbot/src/data/models.ts` and `src/app/api/chat/route.ts`:

```python
ALLOWED_MODELS: frozenset[str] = frozenset({  # mirrors AI_MODELS in frontend src/data/models.ts
    "openrouter/free",
})

ALLOWED_REASONING_EFFORTS: frozenset[str] = frozenset({
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
})

MAX_TEXT_PART_CHARS = 100_000
MAX_IMAGE_DATA_URL_CHARS = 1_500_000
MAX_PDF_DATA_URL_CHARS = 2_850_000
MAX_FILENAME_CHARS = 255
MAX_IMAGES_PER_MESSAGE = 4
MAX_TOTAL_IMAGES_IN_REQUEST = 8
MAX_PDFS_PER_MESSAGE = 1
MAX_TOTAL_PDFS_IN_REQUEST = 1
MAX_TOTAL_ATTACHMENT_CHARS_IN_REQUEST = 5_000_000
```

Why: keeping the allowlist and budgets in one file prevents drift between schemas, service, and tests. When you add a new model later, update both this file and `src/data/models.ts`.

**▶ Checkpoint:** `uv run python -c "from app.core.ai_models import ALLOWED_MODELS; print(ALLOWED_MODELS)"` → `frozenset({'openrouter/free'})`

---

## Step 4: Build `app/schemas/chat.py` (request shapes)

Create [`app/schemas/chat.py`](../app/schemas/chat.py) in three small pieces. This replaces the manual `sanitizeContentPart`, `sanitizeReasoning`, and `sanitizeMessages` functions from `src/app/api/chat/route.ts`.

### 4.1 Imports + content part schemas

```python
import re  # Used for base64 image/PDF data URL regex validation
import uuid  # Used for optional context_id
from typing import Annotated, Literal  # Discriminated union for content parts

from pydantic import (
    BaseModel,        # Base schema class
    ConfigDict,       # Model config (extra="ignore")
    Field,            # Length/discriminator constraints
    field_validator,  # Single-field validation
    model_validator,  # Cross-field validation (role vs content)
)

from app.core.ai_models import (
    ALLOWED_REASONING_EFFORTS,
    MAX_FILENAME_CHARS,
    MAX_IMAGE_DATA_URL_CHARS,
    MAX_IMAGES_PER_MESSAGE,
    MAX_PDF_DATA_URL_CHARS,
    MAX_PDFS_PER_MESSAGE,
    MAX_TEXT_PART_CHARS,
    MAX_TOTAL_ATTACHMENT_CHARS_IN_REQUEST,
    MAX_TOTAL_IMAGES_IN_REQUEST,
    MAX_TOTAL_PDFS_IN_REQUEST,
)

DATA_IMAGE_URL_RE = re.compile(r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$")
DATA_PDF_URL_RE = re.compile(r"^data:application/pdf;base64,[A-Za-z0-9+/=]+$")


class TextContentPart(BaseModel):  # BaseModel (from pydantic)
    type: Literal["text"]  # Literal (from typing)
    text: str = Field(max_length=MAX_TEXT_PART_CHARS)  # Field (from pydantic)


class ImageUrlObject(BaseModel):
    url: str = Field(max_length=MAX_IMAGE_DATA_URL_CHARS)

    @field_validator("url")  # field_validator (from pydantic)
    @classmethod
    def validate_data_url(cls, value: str) -> str:
        if not DATA_IMAGE_URL_RE.match(value):
            raise ValueError(
                "Image URL must match the supported base64 data URL syntax (PNG, JPEG, WebP, or GIF)."
            )
        return value


class ImageContentPart(BaseModel):
    type: Literal["image_url"]
    image_url: ImageUrlObject


class FileObject(BaseModel):
    filename: str = Field(min_length=1, max_length=MAX_FILENAME_CHARS)
    file_data: str = Field(max_length=MAX_PDF_DATA_URL_CHARS)

    @field_validator("filename")
    @classmethod
    def strip_filename(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("PDF filename must be a non-empty string.")
        if len(stripped) > MAX_FILENAME_CHARS:
            raise ValueError(f"PDF filename must be at most {MAX_FILENAME_CHARS} characters.")
        return stripped

    @field_validator("file_data")
    @classmethod
    def validate_pdf_data_url(cls, value: str) -> str:
        if not DATA_PDF_URL_RE.match(value):
            raise ValueError("PDF file_data must match the base64 PDF data URL syntax.")
        return value


class FileContentPart(BaseModel):
    type: Literal["file"]
    file: FileObject


ChatContentPart = Annotated[  # Annotated (from typing)
    TextContentPart | ImageContentPart | FileContentPart,
    Field(discriminator="type"),  # Pydantic picks the matching class from part["type"]
]
```

Why: `Field(discriminator="type")` is Pydantic's equivalent of TypeScript's discriminated union (`ChatApiContentPart` in `src/types/chat.ts`). Invalid types and data URLs that fail the same prefix/allowed-character regex used by the frontend are rejected before touching OpenRouter. This regex does not decode the payload or prove that its base64 padding is valid.

### 4.2 Append `ReasoningConfig` and `ChatMessage`

**Append to the file:**

```python
class ReasoningConfig(BaseModel):  # BaseModel (from pydantic)
    model_config = ConfigDict(extra="ignore")  # ConfigDict (from pydantic)

    enabled: bool | None = None
    effort: str | None = None
    max_tokens: int | None = None

    def to_openrouter_dict(self) -> dict[str, bool | str | int]:
        # Precedence matches frontend sanitizeReasoning(): enabled -> effort -> max_tokens
        if self.enabled is not None:
            return {"enabled": self.enabled}
        if self.effort in ALLOWED_REASONING_EFFORTS:
            return {"effort": self.effort}
        if self.max_tokens is not None and self.max_tokens > 0:
            return {"max_tokens": self.max_tokens}
        return {"enabled": False}


class ChatMessage(BaseModel):
    role: Literal["assistant", "user", "system"]  # Literal (from typing)
    content: str | list[ChatContentPart]

    @model_validator(mode="after")  # model_validator (from pydantic)
    def validate_content_shape(self) -> "ChatMessage":
        if isinstance(self.content, str):
            if len(self.content) > MAX_TEXT_PART_CHARS:
                raise ValueError("Message content exceeds maximum length.")
            return self

        if self.role != "user" or len(self.content) == 0:
            raise ValueError("Multipart content is only allowed for non-empty user messages.")
        return self
```

Why: `assistant` and `system` messages must stay plain strings; only `user` messages may carry image/PDF parts (exact same rule as `src/app/api/chat/route.ts`).

### 4.3 Append `PayloadTooLargeError` and `ChatCompletionRequest`

**Append to the file:**

```python
class PayloadTooLargeError(ValueError):
    """Raised when total attachment payload exceeds the 5,000,000 char budget (HTTP 413)."""


class ChatCompletionRequest(BaseModel):  # BaseModel (from pydantic)
    model: str
    messages: list[ChatMessage] = Field(min_length=1)  # Field (from pydantic)
    reasoning: ReasoningConfig | None = None
    context_id: uuid.UUID | None = None  # optional: load ChatContext server-side

    def check_attachment_budgets(self) -> None:
        total_images = 0
        total_pdfs = 0
        total_media_chars = 0

        for message in self.messages:
            if isinstance(message.content, str):
                continue

            msg_images = 0
            msg_pdfs = 0
            for part in message.content:
                if isinstance(part, ImageContentPart):
                    msg_images += 1
                    total_images += 1
                    total_media_chars += len(part.image_url.url)
                    if msg_images > MAX_IMAGES_PER_MESSAGE:
                        raise ValueError(
                            f"At most {MAX_IMAGES_PER_MESSAGE} images are allowed per message."
                        )
                    if total_images > MAX_TOTAL_IMAGES_IN_REQUEST:
                        raise ValueError("Too many images in request.")
                elif isinstance(part, FileContentPart):
                    msg_pdfs += 1
                    total_pdfs += 1
                    total_media_chars += len(part.file.file_data)
                    if msg_pdfs > MAX_PDFS_PER_MESSAGE:
                        raise ValueError(
                            f"At most {MAX_PDFS_PER_MESSAGE} PDF is allowed per message."
                        )
                    if total_pdfs > MAX_TOTAL_PDFS_IN_REQUEST:
                        raise ValueError("At most 1 PDF is allowed per request.")

                if total_media_chars > MAX_TOTAL_ATTACHMENT_CHARS_IN_REQUEST:
                    raise PayloadTooLargeError("Total attachment payload exceeds limit.")
```

Why: FastAPI turns Pydantic `ValidationError` into HTTP `422`. Keeping `check_attachment_budgets()` as a separate call lets the route return **`413`** for total size violations (which the frontend maps to a friendly attachment-too-large message in `getFriendlyErrorMessage.ts`) and **`400`** for count violations. Other schema errors, including invalid roles and malformed data URLs, remain `422` unless you add a custom exception handler.

**▶ Checkpoint:** `uv run python -c "from app.schemas.chat import ChatCompletionRequest; r = ChatCompletionRequest(model='openrouter/free', messages=[{'role':'user','content':'hi'}]); r.check_attachment_budgets(); print(r.model, len(r.messages))"` → `openrouter/free 1`

---

## Step 5: Build `app/services/chat_service.py` (`AsyncOpenAI` + OpenRouter)

Create [`app/services/chat_service.py`](../app/services/chat_service.py) in four small pieces. Pure helpers first, async streaming last — just like `security.py` before `auth_service.py`.

### 5.1 Imports, error class, and reasoning extractor

```python
import json  # Used to encode NDJSON lines
from collections.abc import AsyncIterator  # Return type for streaming generator
from typing import Any  # OpenRouter message/reasoning dicts

import openai  # Typed OpenAI SDK errors (APIStatusError, APIConnectionError)
from openai import AsyncOpenAI, AsyncStream  # Async client & stream types
from openai.types.chat import ChatCompletionChunk  # Typed streaming chunk

from app.core.config import Settings  # OpenRouter key, base URL, headers
from app.schemas.chat import ChatCompletionRequest  # Validated request schema


class OpenRouterProxyError(Exception):
    """Raised before streaming begins, carrying the HTTP status to return to the client."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def extract_reasoning_delta(delta: Any) -> str:
    # OpenAI's ChoiceDelta model doesn't declare OpenRouter's reasoning fields,
    # so Pydantic stores them in delta.model_extra.
    extra = getattr(delta, "model_extra", None)
    if not isinstance(extra, dict):
        return ""

    if isinstance(extra.get("reasoning"), str):
        return extra["reasoning"]
    if isinstance(extra.get("reasoning_content"), str):
        return extra["reasoning_content"]

    details = extra.get("reasoning_details")
    if isinstance(details, list):
        parts: list[str] = []
        for item in details:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item.get("summary"), str):
                parts.append(item["summary"])
        return "".join(parts)

    return ""
```

Why: different models behind `openrouter/free` emit reasoning under `reasoning`, `reasoning_content`, or `reasoning_details`. Reading `delta.model_extra` captures all three, matching `extractReasoningDelta()` in `src/app/api/chat/route.ts`.

### 5.2 Append chunk mapper and request builder helpers

**Append to the file:**

```python
def chunk_to_ndjson_lines(chunk: ChatCompletionChunk) -> list[str]:  # ChatCompletionChunk (from openai.types.chat)
    if not chunk.choices:
        return []

    delta = chunk.choices[0].delta
    lines: list[str] = []

    reasoning_text = extract_reasoning_delta(delta)  # defined in 5.1
    if reasoning_text:
        lines.append(json.dumps({"type": "reasoning", "text": reasoning_text}) + "\n")

    if isinstance(delta.content, str) and delta.content:
        lines.append(json.dumps({"type": "content", "text": delta.content}) + "\n")

    return lines


def build_messages_and_reasoning(
    request: ChatCompletionRequest,  # ChatCompletionRequest (from app.schemas.chat)
    system_context: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, bool | str | int]]:
    messages: list[dict[str, Any]] = []
    if system_context:
        messages.append(
            {"role": "system", "content": f"Context information: {system_context}"}
        )

    for msg in request.messages:
        messages.append(msg.model_dump(exclude_none=True))

    reasoning = (
        request.reasoning.to_openrouter_dict()
        if request.reasoning is not None
        else {"enabled": False}
    )
    return messages, reasoning


def create_openrouter_client(settings: Settings) -> AsyncOpenAI:  # Settings (from app.core.config)
    return AsyncOpenAI(  # AsyncOpenAI (from openai)
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key,
        timeout=120.0,  # prevent timeout when reasoning models pause before first token
        default_headers={
            "HTTP-Referer": settings.openrouter_site_url,
            "X-Title": settings.openrouter_app_title,
        },
    )
```

Why: notice how much simpler this is than manual SSE parsing — `AsyncOpenAI` hands us typed `ChatCompletionChunk` objects directly, so `chunk_to_ndjson_lines` only maps `delta.content` + `delta.model_extra` into NDJSON lines.

**▶ Checkpoint:** `uv run python -c "from openai.types.chat import ChatCompletionChunk; from app.services.chat_service import chunk_to_ndjson_lines; c = ChatCompletionChunk.model_validate({'id':'1','object':'chat.completion.chunk','created':0,'model':'openrouter/free','choices':[{'index':0,'delta':{'content':'hi'}}]}); print(chunk_to_ndjson_lines(c))"` → `['{"type": "content", "text": "hi"}\n']`

### 5.3 Append `open_openrouter_stream` and `iter_ndjson_stream`

**Append to the file:**

```python
async def open_openrouter_stream(
    client: AsyncOpenAI,  # AsyncOpenAI (from openai)
    settings: Settings,  # Settings (from app.core.config)
    model: str,
    messages: list[dict[str, Any]],
    reasoning: dict[str, bool | str | int],
) -> AsyncStream[ChatCompletionChunk]:  # AsyncStream (from openai)
    if not settings.openrouter_api_key:
        raise OpenRouterProxyError(
            "Server OpenRouter API key is not configured (OPENROUTER_API_KEY).",
            status_code=500,
        )

    try:
        return await client.chat.completions.create(
            model=model,
            messages=messages,
            stream=True,
            extra_body={"reasoning": reasoning},  # OpenRouter extension field
        )
    except openai.APIStatusError as exc:  # non-2xx HTTP status (401, 404, 429, 5xx)
        message = exc.message or f"OpenRouter request failed with status {exc.status_code}"
        if isinstance(exc.body, dict):
            nested = exc.body.get("error")
            if isinstance(nested, dict) and isinstance(nested.get("message"), str):
                message = nested["message"]
        raise OpenRouterProxyError(message, status_code=exc.status_code) from exc
    except openai.APIConnectionError as exc:  # network / DNS / timeout failure
        raise OpenRouterProxyError(
            str(exc) or "Failed to reach OpenRouter.", status_code=502
        ) from exc


async def iter_ndjson_stream(
    client: AsyncOpenAI,  # AsyncOpenAI (from openai)
    stream: AsyncStream[ChatCompletionChunk],  # AsyncStream (from openai)
) -> AsyncIterator[str]:  # AsyncIterator (from collections.abc)
    try:
        async for chunk in stream:
            for line in chunk_to_ndjson_lines(chunk):  # defined in 5.2
                yield line
    finally:
        await stream.close()
        await client.close()
```

Why:
- `open_openrouter_stream` runs **before** FastAPI returns `StreamingResponse`. If OpenRouter returns `429`, `404`, `401`, or `5xx` while opening the stream, `openai.APIStatusError` is caught and the browser gets that status code + JSON error instead of a broken `200 OK` stream. Errors after the response stream has started cannot change its HTTP status; the client will observe a truncated/failed stream.
- `extra_body={"reasoning": reasoning}` passes OpenRouter's `reasoning` config cleanly through the OpenAI SDK.
- The `finally` block guarantees both the stream and the `AsyncOpenAI` client close even when the user clicks **Stop** (`AbortController.abort()`).

**▶ Checkpoint:** `uv run python -c "from app.services.chat_service import open_openrouter_stream, iter_ndjson_stream; print('ok')"` → `ok`

---

## Step 6: Create the Route (`app/api/routes/chat.py`) and Wire It

### 6.1 Create `app/api/routes/chat.py`

```python
from fastapi import APIRouter  # APIRouter (from fastapi)
from fastapi.responses import JSONResponse, StreamingResponse  # streaming + error JSON responses

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep  # existing auth/db/settings deps
from app.core.ai_models import ALLOWED_MODELS
from app.schemas.chat import ChatCompletionRequest, PayloadTooLargeError  # schemas from Step 4
from app.services import chat_service, context_service  # chat_service (Step 5) + existing context_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("")
async def create_chat_completion(
    payload: ChatCompletionRequest,  # ChatCompletionRequest (from app.schemas.chat)
    db: DbDep,  # DbDep (from app.api.dependencies)
    settings: SettingsDep,  # SettingsDep (from app.api.dependencies)
    current_user: CurrentUserDep,  # CurrentUserDep (from app.api.dependencies)
):
    # The schema validates model as a string; this allowlist check returns 400 to match the frontend.
    if payload.model not in ALLOWED_MODELS:
        return JSONResponse(
            status_code=400,
            content={"error": "Selected model is not supported."}
        )

    try:
        payload.check_attachment_budgets()
    except PayloadTooLargeError as exc:  # PayloadTooLargeError (from app.schemas.chat)
        return JSONResponse(status_code=413, content={"error": str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})

    system_context: str | None = None
    if payload.context_id is not None:
        ctx = context_service.get_context(db, current_user, payload.context_id)  # existing helper (404 if not owned)
        system_context = ctx.content

    messages, reasoning = chat_service.build_messages_and_reasoning(
        payload, system_context=system_context
    )
    client = chat_service.create_openrouter_client(settings)

    try:
        stream = await chat_service.open_openrouter_stream(
            client=client,
            settings=settings,
            model=payload.model,
            messages=messages,
            reasoning=reasoning,
        )
    except chat_service.OpenRouterProxyError as exc:
        await client.close()
        return JSONResponse(status_code=exc.status_code, content={"error": exc.message})

    return StreamingResponse(  # StreamingResponse (from fastapi.responses)
        chat_service.iter_ndjson_stream(client, stream),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Content-Type": "application/x-ndjson; charset=utf-8",
        },
    )
```

Why:
- `CurrentUserDep` protects the route using the existing `access_token` `HttpOnly` cookie — no duplicate auth logic.
- `context_service.get_context` is reused directly, so ownership check (`404` if another user's `context_id`) comes for free.
- `timeout=120.0` (in `create_openrouter_client`) keeps reasoning models from timing out while thinking before the first token.
- `X-Accel-Buffering: no` stops reverse proxies (e.g., Nginx) from buffering the stream.
- DB work happens **once before streaming starts**, so the DB session isn't held busy while tokens trickle in.

### 6.2 Register the router in `app/api/router.py`

Edit [`app/api/router.py`](../app/api/router.py):

```python
from fastapi import APIRouter

from app.api.routes import auth, chat, contexts, health  # add chat

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(contexts.router)
api_router.include_router(chat.router)  # add this line
```

No change needed in [`app/main.py`](../app/main.py) (it already mounts `api_router` under `settings.api_v1_prefix`, so the final URL is `POST /api/v1/chat`).

**▶ Checkpoint (route visible + auth enforced):** The unauthenticated request below is local and does not contact OpenRouter. The authenticated request that follows will call the live OpenRouter API and may use provider resources.
```bash
curl -i -X POST http://127.0.0.1:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"model":"openrouter/free","messages":[{"role":"user","content":"hi"}]}'
```
Expect: `401 Unauthorized` (`{"detail":"Could not validate credentials"}`). With a valid `access_token` cookie (`-b cookies.txt`), expect `200 OK` with `content-type: application/x-ndjson` and streaming JSON lines, assuming the OpenRouter key is configured and the upstream accepts the request.

---

## Step 7: Write Tests (`tests/test_chat.py`)

Test everything **without** spending real OpenRouter credits:

- **`chunk_to_ndjson_lines` unit tests**: `content` delta, `reasoning` string, `reasoning_content`, `reasoning_details` (`text` and `summary`) via `model_extra`, empty `choices`.
- **Schema validation tests**: unsupported model (HTTP `400` from the route's explicit `ALLOWED_MODELS` check — Pydantic would give `422`), invalid role (HTTP `422` from Pydantic), multipart content on `assistant` message, >4 images per message, >8 total images, >1 PDF, and `PayloadTooLargeError` (HTTP `413`) when total attachment chars > `5_000_000`.
- **Auth test**: `POST /api/v1/chat` without `access_token` cookie returns `401`.
- **Streaming happy path**: monkeypatch `chat_service.open_openrouter_stream` to return a fake async iterator of `ChatCompletionChunk`s (with a no-op `close()`); assert `200`, `content-type: application/x-ndjson`, and exact NDJSON output lines.
- **Upstream error propagation**: monkeypatch `open_openrouter_stream` to raise `OpenRouterProxyError("Rate limit", status_code=429)`; assert route returns `429` with `{"error": "Rate limit"}`.

**▶ Checkpoint:** `uv run pytest tests/test_chat.py`

---

## Step 8: Connect the Frontend (cutover in `personal-ai-chatbot`)

When the backend route passes all checks above:

1. In `personal-ai-chatbot/src/utils/callOpenRouter.ts`:
   - Switch `fetch("/api/chat", ...)` to `fetch(\`${process.env.NEXT_PUBLIC_BACKEND_URL}/chat\`, { ..., credentials: "include" })` (trimming trailing slashes).
   - Keep native `fetch` here (Axios in browsers does not expose a true `ReadableStream` reader easily).
   - Optionally retry once on `401` via `axiosInstance.post("/auth/refresh")` to match Axios interceptor behavior.
   - Wrap `callOpenRouter` in `src/redux/features/chat/chat.api.ts` using RTK Query `queryFn` (`useSendChatMessageMutation`) so `useChatSession.ts` uses standard Redux Toolkit Query lifecycle/abort handling while keeping native `fetch` streaming.
   - Optionally pass `context_id` in the body and remove `systemContext` from `buildApiMessages`.
2. Confirm `CORS_ORIGINS` in backend `.env` includes the frontend origin (e.g., `http://localhost:3000`). Browser requests must use `credentials: "include"`, and CORS must allow that explicit origin with credentials. The current auth cookies are `Secure` and `SameSite=Lax`; use HTTPS in deployment and keep frontend/backend same-site (or put them behind a same-origin proxy). Cross-site deployments need a deliberate cookie and CSRF design; changing CORS alone is not enough.
3. Keep `NEXT_PUBLIC_BACKEND_URL=http://localhost:8000/api/v1` in frontend `.env.local` / `.env.example` (matching `axios.ts` and `context.api.ts`). Do **not** append `/api/v1` a second time in the fetch path.
4. Verify streaming, reasoning, image/PDF attachments, and Stop button end-to-end in the browser.
5. Remove `src/app/api/chat/route.ts` and `OPENROUTER_API_KEY` from frontend `.env.local` / `.env.example`.

**▶ Checkpoint:** Send a message with a saved context and an image in the UI; confirm Network tab shows `POST http://localhost:8000/api/v1/chat` returning `200` with `application/x-ndjson`.

---

## Common pitfalls

1. **Using Responses API instead of Chat Completions API:** OpenRouter uses `/chat/completions`, so stick with `client.chat.completions.create(..., stream=True)`.
2. **Short timeout for reasoning models:** Keep `timeout=120.0` in `create_openrouter_client()` so models that pause before the first token don't time out.
3. **Returning `StreamingResponse` before checking upstream errors:** Once streaming starts, HTTP status is locked at `200`. Await `open_openrouter_stream` first so errors returned while opening the upstream request can use their status code (`429`, `404`, `401`, `5xx`). Errors during iteration happen after headers are sent and cannot be converted into a JSON error response with a new status.
4. **Leaking connections on Stop/abort:** Close both `stream` and `client` in `iter_ndjson_stream`'s `finally` block and `await client.close()` in the route's `except` block.
5. **Proxy buffering:** Keep `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no` so chunks stream immediately.
6. **Missing `credentials: "include"` on frontend `fetch`:** Without it, the browser won't send the `HttpOnly` `access_token` cookie and every call returns `401`.
7. **Wrong status for payload too large:** Pydantic raises `422`. Calling `check_attachment_budgets()` in the route ensures `PayloadTooLargeError` returns `413`, matching `getFriendlyErrorMessage.ts`.

---

## Where to go next

Once this streaming proxy is live:
- **DB persistence for chats:** Add `conversations` and `messages` tables + Alembic migration to replace `redux-persist` (`src/redux/features/chatSlice.ts`).
- **Object storage for attachments:** Move images/PDFs off browser IndexedDB (`src/lib/imageStorage.ts`) to S3/R2.
- **Per-user rate limiting:** Guard `POST /api/v1/chat` before opening to public users.
