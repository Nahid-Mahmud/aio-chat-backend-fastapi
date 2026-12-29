import json
import re
from collections.abc import AsyncIterator
from typing import Any

import openai
from openai import AsyncOpenAI, AsyncStream
from openai.types.chat import ChatCompletionChunk

from app.core.config import Settings
from app.schemas.chat import MAX_TITLE_OUTPUT_CHARS, ChatCompletionRequest

TITLE_SYSTEM_PROMPT = (
    "Generate a concise, meaningful chat title (3 to 6 words) summarizing the conversation topic. "
    "Return ONLY the title text. No quotes, no trailing punctuation, no markdown, no prefixes like 'Title:'."
)


class OpenRouterProxyError(Exception):
    """Raised before streaming begins, carrying the HTTP status to return to the client."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def extract_reasoning_delta(delta: Any) -> str:
    extra = getattr(delta, "model_extra", None)
    if not isinstance(extra, dict):
        return ""

    if isinstance(extra.get("reasoning"), str):
        return extra["reasoning"]
    if isinstance(extra.get("reasoning_content"), str):
        return extra["reasoning_content"]

    details = extra.get("reasoning_details")
    if not isinstance(details, list):
        return ""

    parts: list[str] = []
    for item in details:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("text"), str):
            parts.append(item["text"])
        elif isinstance(item.get("summary"), str):
            parts.append(item["summary"])
    return "".join(parts)


def chunk_to_ndjson_lines(chunk: ChatCompletionChunk) -> list[str]:
    if not chunk.choices:
        return []

    delta = chunk.choices[0].delta
    lines: list[str] = []

    reasoning_text = extract_reasoning_delta(delta)
    if reasoning_text:
        lines.append(json.dumps({"type": "reasoning", "text": reasoning_text}) + "\n")

    if isinstance(delta.content, str) and delta.content:
        lines.append(json.dumps({"type": "content", "text": delta.content}) + "\n")

    return lines


def build_messages_and_reasoning(
    request: ChatCompletionRequest,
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


def create_openrouter_client(settings: Settings) -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key,
        timeout=120.0,
        default_headers={
            "HTTP-Referer": settings.openrouter_site_url,
            "X-Title": settings.openrouter_app_title,
        },
    )


def _extract_api_error_message(exc: openai.APIError, fallback: str) -> str:
    if isinstance(exc.body, dict):
        nested = exc.body.get("error")
        if isinstance(nested, dict) and isinstance(nested.get("message"), str):
            return nested["message"]
    return exc.message or fallback


def _raise_api_status_error(exc: openai.APIStatusError) -> None:
    message = _extract_api_error_message(
        exc, f"OpenRouter request failed with status {exc.status_code}"
    )
    raise OpenRouterProxyError(message, status_code=exc.status_code) from exc


async def open_openrouter_stream(
    client: AsyncOpenAI,
    settings: Settings,
    model: str,
    messages: list[dict[str, Any]],
    reasoning: dict[str, bool | str | int],
) -> AsyncStream[ChatCompletionChunk]:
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
            extra_body={"reasoning": reasoning},
        )
    except openai.APIStatusError as exc:
        _raise_api_status_error(exc)
    except openai.APIConnectionError as exc:
        raise OpenRouterProxyError(
            str(exc) or "Failed to reach OpenRouter.", status_code=502
        ) from exc


async def iter_ndjson_stream(
    client: AsyncOpenAI,
    stream: AsyncStream[ChatCompletionChunk],
) -> AsyncIterator[str]:
    try:
        async for chunk in stream:
            for line in chunk_to_ndjson_lines(chunk):
                yield line
    except openai.APIStatusError as exc:
        message = _extract_api_error_message(
            exc, f"OpenRouter request failed with status {exc.status_code}"
        )
        yield json.dumps(
            {"type": "error", "error": message, "status": exc.status_code}
        ) + "\n"
    except openai.APITimeoutError as exc:
        message = _extract_api_error_message(exc, "OpenRouter request timed out.")
        yield json.dumps({"type": "error", "error": message, "status": 504}) + "\n"
    except (openai.APIConnectionError, openai.APIError) as exc:
        message = _extract_api_error_message(exc, "OpenRouter stream failed.")
        yield json.dumps({"type": "error", "error": message, "status": 502}) + "\n"
    finally:
        await stream.close()
        await client.close()


def sanitize_generated_title(raw: str, max_chars: int = MAX_TITLE_OUTPUT_CHARS) -> str:
    stripped = raw.strip()
    if not stripped:
        return ""
    cleaned = stripped.splitlines()[0]
    cleaned = re.sub(r"^(title\s*:\s*)", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip(" \"'`#*_-.")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0] or cleaned[:max_chars]
    return cleaned.strip()


async def generate_chat_title(
    client: AsyncOpenAI,
    settings: Settings,
    model: str,
    user_message: str,
    assistant_message: str = "",
    attachment_names: list[str] | None = None,
) -> str:
    if not settings.openrouter_api_key:
        raise OpenRouterProxyError(
            "Server OpenRouter API key is not configured (OPENROUTER_API_KEY).",
            status_code=500,
        )

    parts: list[str] = []
    if attachment_names:
        cleaned_names = [name.strip() for name in attachment_names if name.strip()]
        if cleaned_names:
            parts.append(f"Attachments: {', '.join(cleaned_names)}")
    if user_message.strip():
        parts.append(f"User: {user_message.strip()}")
    if assistant_message.strip():
        parts.append(f"Assistant: {assistant_message.strip()}")

    try:
        completion = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": TITLE_SYSTEM_PROMPT},
                {"role": "user", "content": "\n\n".join(parts)},
            ],
            max_tokens=32,
            temperature=0.3,
            extra_body={"reasoning": {"enabled": False}},
            timeout=15.0,
        )
    except openai.APIStatusError as exc:
        _raise_api_status_error(exc)
    except openai.APIConnectionError as exc:
        raise OpenRouterProxyError(
            str(exc) or "Failed to reach OpenRouter.", status_code=502
        ) from exc

    raw = (completion.choices[0].message.content or "") if completion.choices else ""
    return sanitize_generated_title(raw)
