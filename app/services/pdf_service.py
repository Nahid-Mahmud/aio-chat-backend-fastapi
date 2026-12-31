from dataclasses import dataclass

import pymupdf

from app.core.ai_models import (
    MAX_PDF_PAGES,
    PDF_CHUNK_MAX_CHARS,
    PDF_CHUNK_OVERLAP_LINES,
)


class PdfError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class HighlightRect:
    page: int  # 1-indexed
    x: float
    y: float
    w: float
    h: float

    def to_dict(self) -> dict[str, int | float]:
        return {
            "page": self.page,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
        }


@dataclass(frozen=True)
class PdfLine:
    text: str
    rect: HighlightRect


@dataclass(frozen=True)
class PdfChunk:
    index: int
    page_number: int
    text: str
    highlights: list[dict[str, int | float]]


def _normalize_rect(
    bbox: tuple[float, float, float, float],
    page_number: int,
    page_width: float,
    page_height: float,
) -> HighlightRect:
    x0, y0, x1, y1 = bbox
    return HighlightRect(
        page=page_number,
        x=max(0.0, min(1.0, x0 / page_width)),
        y=max(0.0, min(1.0, y0 / page_height)),
        w=max(0.0, min(1.0, (x1 - x0) / page_width)),
        h=max(0.0, min(1.0, (y1 - y0) / page_height)),
    )


def _merge_line_rects(rects: list[HighlightRect]) -> list[HighlightRect]:
    if not rects:
        return []
    ordered = sorted(rects, key=lambda r: (r.page, r.y, r.x))
    merged = [ordered[0]]
    for current in ordered[1:]:
        prev = merged[-1]
        same_page = current.page == prev.page
        y_overlap = abs(current.y - prev.y) < max(prev.h, current.h) * 0.5
        if same_page and y_overlap:
            left = min(prev.x, current.x)
            top = min(prev.y, current.y)
            right = max(prev.x + prev.w, current.x + current.w)
            bottom = max(prev.y + prev.h, current.y + current.h)
            merged[-1] = HighlightRect(
                page=prev.page,
                x=left,
                y=top,
                w=right - left,
                h=bottom - top,
            )
        else:
            merged.append(current)
    return merged


def _extract_page_lines(page: pymupdf.Page, page_number: int) -> list[PdfLine]:
    width = page.rect.width
    height = page.rect.height
    if width <= 0 or height <= 0:
        return []

    raw = page.get_text("dict")
    lines: list[PdfLine] = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans).strip()
            if not text:
                continue
            bbox = line.get("bbox")
            if not bbox:
                continue
            lines.append(
                PdfLine(
                    text=text,
                    rect=_normalize_rect(bbox, page_number, width, height),
                )
            )
    return lines


def _chunk_page_lines(
    lines: list[PdfLine],
    page_number: int,
    start_index: int,
) -> list[PdfChunk]:
    chunks: list[PdfChunk] = []
    current: list[PdfLine] = []
    current_len = 0
    overlap_count = 0
    idx = start_index

    def flush() -> None:
        nonlocal idx
        if not current:
            return
        text = " ".join(item.text for item in current).strip()
        highlight_lines = current[overlap_count:] or current
        rects = _merge_line_rects([item.rect for item in highlight_lines])
        if text:
            chunks.append(
                PdfChunk(
                    index=idx,
                    page_number=page_number,
                    text=text,
                    highlights=[r.to_dict() for r in rects],
                )
            )
            idx += 1

    for line in lines:
        line_len = len(line.text) + (1 if current else 0)
        if current and current_len + line_len > PDF_CHUNK_MAX_CHARS:
            flush()
            overlap = (
                current[-PDF_CHUNK_OVERLAP_LINES:] if PDF_CHUNK_OVERLAP_LINES else []
            )
            current = list(overlap)
            overlap_count = len(overlap)
            current_len = sum(len(item.text) for item in current) + max(
                0, len(current) - 1
            )
        current.append(line)
        current_len += len(line.text) + (1 if len(current) > 1 else 0)

    flush()
    return chunks


def extract_pdf_chunks(data: bytes) -> tuple[int, list[PdfChunk]]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfError("Could not open this PDF file.") from exc

    with doc:
        if doc.needs_pass:
            raise PdfError("Password-protected PDFs are not supported yet.")
        if doc.page_count > MAX_PDF_PAGES:
            raise PdfError(f"PDFs are limited to {MAX_PDF_PAGES} pages.")

        chunks: list[PdfChunk] = []
        for page_idx in range(doc.page_count):
            page_number = page_idx + 1
            lines = _extract_page_lines(doc[page_idx], page_number)
            chunks.extend(_chunk_page_lines(lines, page_number, len(chunks)))

        if not chunks:
            raise PdfError(
                "No selectable text was found in this PDF. Scanned/image-only PDFs are not supported yet."
            )
        return doc.page_count, chunks
