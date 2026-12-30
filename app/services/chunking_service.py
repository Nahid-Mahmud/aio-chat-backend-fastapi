import html
from dataclasses import dataclass

from app.core.ai_models import CHUNK_OVERLAP_CHARS, MAX_CHUNK_CHARS
from app.services.youtube_service import Snippet


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    start_seconds: float
    end_seconds: float


def _clean(text: str) -> str:
    return " ".join(html.unescape(text).split())


def _joined_length(window: list[Snippet]) -> int:
    return sum(len(s.text) for s in window) + max(len(window) - 1, 0)


def _overlap_tail(window: list[Snippet], overlap_chars: int) -> list[Snippet]:
    tail: list[Snippet] = []
    for snippet in reversed(window):
        if _joined_length([snippet, *tail]) > overlap_chars:
            break
        tail.insert(0, snippet)
    return tail


def _make_chunk(index: int, window: list[Snippet]) -> Chunk:
    return Chunk(
        index=index,
        text=" ".join(s.text for s in window),
        start_seconds=window[0].start,
        end_seconds=window[-1].start + window[-1].duration,
    )


def chunk_transcript(
    snippets: list[Snippet],
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    window: list[Snippet] = []

    for original in snippets:
        text = _clean(original.text)
        if not text:
            continue
        snippet = Snippet(text, original.start, original.duration)

        if window and _joined_length([*window, snippet]) > max_chars:
            chunks.append(_make_chunk(len(chunks), window))
            window = _overlap_tail(window, overlap_chars)
            while window and _joined_length([*window, snippet]) > max_chars:
                window.pop(0)
        window.append(snippet)

    if window:
        chunks.append(_make_chunk(len(chunks), window))
    return chunks
