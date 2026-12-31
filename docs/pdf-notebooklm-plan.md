# NotebookLM-Style PDF Sources: Step-by-Step Tutor Guide

> **Goal:** Add PDF upload, Cloudflare R2 storage, text extraction with line-merged normalized bounding boxes (`bbox`), vector embedding, and a NotebookLM-style click-to-highlight PDF viewer to your Notebooks feature.
>
> **Order of learning:** File upload & R2 storage comes **first and thorough**, followed by database schema changes, `pymupdf` parsing + line-merged `bbox` extraction, embedding & retrieval, and finally the frontend PDF viewer with crisp line highlights.

---

## Big Picture: What Happens to a PDF?

Before touching any code, picture the two journeys a PDF takes in your app:

```mermaid
flowchart LR
    subgraph Upload["Journey 1: Upload & Index"]
        A["Browser picks PDF"] --> B["POST /notebooks/{id}/sources/pdf"]
        B --> C["Validate magic bytes, size, count"]
        C --> D["Upload raw PDF to private R2 bucket"]
        D --> E["Save NotebookSource (status=pending)"]
        E --> F["BackgroundTask: extract pages + line bboxes"]
        F --> G["Chunk within each page + merge lines"]
        G --> H["Embed with BAAI/bge-small-en-v1.5 (384-d)"]
        H --> I["Save SourceChunks + highlights JSONB"]
        I --> J["Publish SSE sources_changed"]
    end

    subgraph View["Journey 2: Click Citation & Highlight"]
        K["User clicks [1] p.3"] --> L["GET /sources/{id}/url"]
        L --> M["Backend checks owner, signs R2 GET URL"]
        M --> N["Browser renders page 3 with react-pdf"]
        N --> O["Overlay soft highlight divs from bbox %"]
    end
```

### Why R2?
In chat-only RAG, you could throw away the PDF after embedding. Because you want the **NotebookLM experience** (clicking a citation opens the real PDF and highlights the exact lines), the browser needs to load the original file later. Storing raw PDFs in Postgres bloats backups and slows queries. Private object storage (Cloudflare R2) is cheap, S3-compatible, and keeps your database fast.

### Why keep using `BAAI/bge-small-en-v1.5`?
Your existing embedding service ([embedding_service.py](../app/services/embedding_service.py)) runs locally via `fastembed` and outputs 384-number vectors. It embeds **plain text**, so it works just as well for PDF paragraphs as for YouTube captions. No vector column resize needed.

---

## Part 1: File Upload & Cloudflare R2 Storage (Start Here)

This is the foundation. Take your time here so uploads are secure, reliable, and easy to debug.

### Step 1.1: Create your private R2 bucket & keys

**Why:** Keeping the bucket private ensures only the notebook's owner can ever download a PDF (through short-lived presigned URLs your FastAPI backend signs after checking auth).

1. In Cloudflare Dashboard -> **R2 Object Storage** -> **Create bucket** (e.g. `aio-notebook-sources`).
   - Do **not** enable public access.
2. Go to **Manage R2 API Tokens** -> **Create API token**:
   - Permission: **Object Read & Write** scoped only to that bucket.
   - Copy: `Account ID`, `Access Key ID`, `Secret Access Key`.
3. Add **CORS policy** on the bucket so `react-pdf` in the browser can fetch presigned PDF URLs:
   ```json
   [
     {
       "AllowedOrigins": ["http://localhost:3000"],
       "AllowedMethods": ["GET", "HEAD"],
       "AllowedHeaders": ["Range", "Content-Type"],
       "ExposeHeaders": ["Content-Length", "Content-Range", "Accept-Ranges"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```
   > **Tutor note:** `Range` and `Accept-Ranges` let `pdf.js` fetch only the pages it needs for large PDFs instead of downloading the whole file before showing page 1.

4. Add these variables to `aio-chat-backend-fastapi/.env` (and `.env.example`):
   ```env
   R2_ACCOUNT_ID=your_account_id
   R2_ACCESS_KEY_ID=your_access_key_id
   R2_SECRET_ACCESS_KEY=your_secret_access_key
   R2_BUCKET_NAME=aio-notebook-sources
   R2_PRESIGNED_URL_TTL_SECONDS=900
   ```

---

### Step 1.2: Install backend dependencies

**Why:** `boto3` speaks the S3 API that R2 uses. `pymupdf` (`import pymupdf`) extracts PDF text and exact line bounding boxes quickly. `python-multipart` lets FastAPI parse `multipart/form-data` file uploads.

```bash
cd aio-chat-backend-fastapi
uv add boto3 pymupdf python-multipart
```

*(If you use `pip` instead of `uv`, install those three and add them to `pyproject.toml`.)*

---

### Step 1.3: Add R2 settings to `app/core/config.py`

**Why:** Centralizing config with Pydantic means your app fails loudly with clear errors if a key is missing, instead of crashing later mid-upload.

In `app/core/config.py`, add:
```python
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_name: str = ""
    r2_presigned_url_ttl_seconds: int = 900
```

In `app/core/ai_models.py`, add upload limits right next to your existing notebook constants:
```python
MAX_NOTEBOOK_PDF_BYTES = 10 * 1024 * 1024  # 10 MB per PDF
MAX_PDF_PAGES = 150
PDF_CHUNK_MAX_CHARS = 700
PDF_CHUNK_OVERLAP_LINES = 1
```

> **Tutor note:** Notice `PDF_CHUNK_MAX_CHARS = 700` is intentionally smaller than your YouTube `MAX_CHUNK_CHARS = 1_200`. Smaller, paragraph-sized chunks make NotebookLM highlights crisp (3 to 8 lines) instead of painting half a page yellow.

---

### Step 1.4: Build `app/services/storage_service.py`

**Why:** Isolating `boto3` in one tiny service keeps the rest of your app clean and easy to test or swap (e.g. to MinIO or AWS S3 later).

Create `app/services/storage_service.py`:

```python
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import Settings


class StorageError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _require_r2_settings(settings: Settings) -> None:
    if not all([
        settings.r2_account_id,
        settings.r2_access_key_id,
        settings.r2_secret_access_key,
        settings.r2_bucket_name,
    ]):
        raise StorageError("Object storage (R2) is not configured on the server.")


@lru_cache(maxsize=1)
def _build_client(endpoint_url: str, access_key: str, secret_key: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def get_client(settings: Settings):
    _require_r2_settings(settings)
    endpoint = f"https://{settings.r2_account_id}.r2.cloudflarestorage.com"
    return _build_client(
        endpoint,
        settings.r2_access_key_id,
        settings.r2_secret_access_key,
    )


def build_pdf_key(notebook_id: str, source_id: str) -> str:
    return f"notebooks/{notebook_id}/{source_id}.pdf"


def upload_pdf(settings: Settings, key: str, data: bytes) -> None:
    client = get_client(settings)
    client.put_object(
        Bucket=settings.r2_bucket_name,
        Key=key,
        Body=data,
        ContentType="application/pdf",
    )


def download_pdf(settings: Settings, key: str) -> bytes:
    client = get_client(settings)
    try:
        response = client.get_object(Bucket=settings.r2_bucket_name, Key=key)
        return response["Body"].read()
    except ClientError as exc:
        raise StorageError("Could not read PDF from storage.") from exc


def delete_object(settings: Settings, key: str) -> None:
    client = get_client(settings)
    client.delete_object(Bucket=settings.r2_bucket_name, Key=key)


def create_presigned_get_url(settings: Settings, key: str) -> str:
    client = get_client(settings)
    return client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.r2_bucket_name,
            "Key": key,
            "ResponseContentType": "application/pdf",
        },
        ExpiresIn=settings.r2_presigned_url_ttl_seconds,
    )
```

> **Tutor note: Key design trick**
> We never use the user's filename inside the R2 key (`build_pdf_key`). User filenames can contain spaces, Unicode, or `../` path tricks. Using `notebooks/{notebook_id}/{source_id}.pdf` guarantees unique, collision-free, safe keys. The original filename is stored only as `title` in Postgres.

**Checkpoint 1:** Run a quick Python one-liner to confirm your R2 credentials work before moving on:
```bash
uv run python -c "
from app.core.config import get_settings
from app.services import storage_service
s = get_settings()
storage_service.upload_pdf(s, '_smoke/test.pdf', b'%PDF-1.4\ntest')
print(storage_service.create_presigned_get_url(s, '_smoke/test.pdf'))
storage_service.delete_object(s, '_smoke/test.pdf')
print('R2 OK')
"
```

---

### Step 1.5: Generalize the database schema for PDF sources + highlights

**Why:** Right now `NotebookSource` requires `video_id` and `url`, and `SourceChunk` requires `start_seconds` and `end_seconds`. We want one unified table that cleanly holds **both** YouTube videos and PDFs without breaking existing rows.

Update `app/models/notebook.py`:

- On `NotebookSource`:
  - Add `source_type: Mapped[str]` (`"youtube"` or `"pdf"`, default `"youtube"` with check constraint).
  - Make `video_id` and `url` **nullable**.
  - Add `storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)`.
  - Add `mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)`.
  - Add `file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)`.
  - Add `page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)`.
  - Keep `UniqueConstraint("notebook_id", "video_id", ...)` — Postgres allows multiple `NULL` values in a unique constraint, so PDFs won't collide with each other.
- On `SourceChunk`:
  - Make `start_seconds` and `end_seconds` **nullable**.
  - Add `page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)` (1-indexed).
  - Add `highlights: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)` (import `JSONB` from `sqlalchemy.dialects.postgresql`).

Generate and apply the Alembic migration:
```bash
uv run alembic revision --autogenerate -m "add pdf source fields and chunk highlights"
```
**Always inspect the generated migration** to make sure:
1. Existing YouTube rows get `source_type = 'youtube'` via `server_default='youtube'`.
2. `downgrade()` cleanly restores previous columns/constraints.

Then run:
```bash
uv run alembic upgrade head
```

> **Tutor note:** Reversible migrations matter. If you ever run `alembic downgrade -1`, your existing YouTube notebooks keep working.

---

### Step 1.6: Write the thorough PDF upload validation & route

**Why:** Never trust file extensions or `Content-Type` headers from a browser. Anyone can rename `script.exe` to `notes.pdf`. Always check:
1. Non-empty file.
2. Exact size <= `MAX_NOTEBOOK_PDF_BYTES` (read in bounded chunks so a 2 GB upload can't blow up RAM).
3. PDF magic bytes (`data.startswith(b"%PDF-")`).
4. Notebook source count < `MAX_SOURCES_PER_NOTEBOOK`.
5. Sanitized display title from filename (strip path separators, truncate to 300 chars).
6. Rollback safety: if the DB commit fails after uploading to R2, delete the R2 object so you don't leak orphan files.

In `app/services/source_service.py`, add `create_pdf_source`:

```python
import os
from pathlib import PurePath
from fastapi import UploadFile
from app.core.ai_models import MAX_NOTEBOOK_PDF_BYTES
from app.services import storage_service


def _clean_pdf_title(filename: str | None) -> str:
    raw = PurePath(filename or "document.pdf").name.strip()
    if raw.lower().endswith(".pdf"):
        raw = raw[:-4]
    cleaned = raw.strip() or "Document"
    return cleaned[:300]


def _read_and_validate_pdf(upload: UploadFile) -> bytes:
    max_bytes = MAX_NOTEBOOK_PDF_BYTES
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = upload.file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="PDF must be 10 MB or smaller",
            )
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded PDF is empty",
        )
    if not data.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The uploaded file is not a valid PDF document",
        )
    return data


def create_pdf_source(
    db: Session,
    user: User,
    notebook_id: uuid.UUID,
    upload: UploadFile,
    settings: Settings,
) -> NotebookSource:
    notebook = notebook_service.get_notebook(db, user, notebook_id)
    data = _read_and_validate_pdf(upload)

    count = db.scalar(
        select(func.count(NotebookSource.id)).where(
            NotebookSource.notebook_id == notebook.id
        )
    )
    if (count or 0) >= MAX_SOURCES_PER_NOTEBOOK:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A notebook can hold at most {MAX_SOURCES_PER_NOTEBOOK} sources",
        )

    source_id = uuid.uuid4()
    storage_key = storage_service.build_pdf_key(str(notebook.id), str(source_id))
    try:
        storage_service.upload_pdf(settings, storage_key, data)
    except storage_service.StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
        ) from exc

    source = NotebookSource(
        id=source_id,
        notebook_id=notebook.id,
        source_type="pdf",
        title=_clean_pdf_title(upload.filename),
        storage_key=storage_key,
        mime_type="application/pdf",
        file_size=len(data),
        status="pending",
    )
    db.add(source)
    try:
        db.commit()
    except Exception:
        db.rollback()
        storage_service.delete_object(settings, storage_key)
        raise
    db.refresh(source)
    return source
```

Also update `delete_source` in `app/services/source_service.py` to delete the R2 object **after** committing the DB delete (so a failed DB delete doesn't destroy the file).

In `app/api/routes/notebooks.py`, add two routes:
1. `POST /{notebook_id}/sources/pdf` (`status_code=202`, accepts `file: UploadFile = File(...)`, calls `create_pdf_source`, then enqueues `background_tasks.add_task(ingestion_service.ingest_source, source.id, settings)`).
2. `GET /{notebook_id}/sources/{source_id}/url` (checks ownership via `source_service.get_source`, ensures `source.storage_key` is set, returns `{"url": storage_service.create_presigned_get_url(settings, source.storage_key), "title": source.title, "page_count": source.page_count}`).

Update `SourceRead` in `app/schemas/notebook.py`:
- Add `source_type: Literal["youtube", "pdf"]`
- Make `video_id: str | None` and `url: str | None`
- Add `file_size: int | None` and `page_count: int | None`
- Do **not** expose `storage_key` to the client (keep internal bucket paths private).

**Checkpoint 2:** Test uploading a real PDF with `curl` or Swagger UI (`/docs`):
- Upload a valid PDF -> returns `202` with `source_type: "pdf"`, `status: "pending"`.
- Upload a renamed `.txt` file -> returns `422`.
- Upload an empty file -> returns `422`.
- Upload a file > 10 MB -> returns `413`.
- Call `GET /.../sources/{id}/url` -> opens the PDF in your browser.
- Call `DELETE /.../sources/{id}` -> row and R2 object are both gone.

---

### Step 1.7: Build the frontend PDF upload UI

**Why:** Before wiring highlights, verify the full upload -> status -> delete loop in the real app.

In `personal-ai-chatbot`:
1. Update `src/types/notebook.ts`:
   - Add `source_type: "youtube" | "pdf"`, `file_size: number | null`, `page_count: number | null`.
   - Make `video_id: string | null`, `url: string | null`.
2. In `src/redux/features/notebook/notebook.api.ts`, add:
   - `uploadNotebookPdfSource`: `POST /notebooks/${notebookId}/sources/pdf` with `FormData` (`formData.append("file", file)`).
     > **Tutor note:** Do **not** set a manual `Content-Type: multipart/form-data` header. Axios/fetch must set it automatically so the multipart boundary string is included.
   - `getNotebookSourceUrl`: `GET /notebooks/${notebookId}/sources/${sourceId}/url` returning `{ url: string; title: string; page_count: number | null }`.
3. Update `src/components/notebook/AddSourceForm.tsx`:
   - Keep the YouTube link input.
   - Add a clean **Upload PDF** button backed by a hidden `<input type="file" accept="application/pdf,.pdf" />`.
   - Reuse your existing validation mindset from `src/lib/pdfUtils.ts` (check `.pdf` extension/MIME, non-empty, <= 10 MB) for instant feedback before uploading.
   - Show upload spinner and inline error message (`role="alert"`).
4. Update `src/components/notebook/SourceItem.tsx`:
   - Show a `FileText` icon for PDFs (and subtle status text: `"Waiting"` / `"Reading PDF"` / `"Ready"`).
   - Clicking a PDF title opens the PDF viewer drawer (wired in Part 4) instead of an external `<a href>`.
   - Update wording from `"video"` to `"source"` where generic.

**Checkpoint 3:** Upload a PDF in the UI. Watch it appear immediately in `SourcesPanel`, update via your existing SSE stream (`sources_changed`), and delete cleanly.

---

## Part 2: PDF Extraction with Line-Merged Normalized `bbox` (The NotebookLM Secret Sauce)

Now for the fun part. Instead of fragile text-layer string matching, we extract **exact line rectangles** during ingestion.

### How `bbox` normalization works (2-minute mental model)

A PDF page might be `612 x 792` points (US Letter) or `595 x 842` points (A4). If you store raw pixel/point coordinates, resizing the browser or zooming breaks everything.

Instead, divide every rectangle by the page's width and height:
```text
x = rect.x0 / page_width     # 0.0 (left edge) to 1.0 (right edge)
y = rect.y0 / page_height    # 0.0 (top edge)  to 1.0 (bottom edge)
w = (rect.x1 - rect.x0) / page_width
h = (rect.y1 - rect.y0) / page_height
```

Then in React, rendering a highlight on top of ANY page size at ANY zoom is just CSS percentages:
```tsx
left: `${r.x * 100}%`, top: `${r.y * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%`
```

### Why merge adjacent line rects?
`pymupdf` gives you **spans** (pieces of text with the same font/style). A single line like `"Neural networks **learn** features."` is 3 separate spans! If you don't merge spans on the same line, you get ugly choppy boxes with gaps between bold and regular text.

Merging spans that share nearly the same `y0` (within a few points) turns them into **one smooth, continuous highlight bar per visual line** — just like NotebookLM.

### Step 2.1: Create `app/services/pdf_service.py`

```python
from dataclasses import dataclass

import pymupdf

from app.core.ai_models import MAX_PDF_PAGES, PDF_CHUNK_MAX_CHARS, PDF_CHUNK_OVERLAP_LINES


class PdfError(Exception):
    def __init__(self, message: str):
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
    """Merge rects that sit on the same visual line into single horizontal bars."""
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
        if block.get("type") != 0:  # skip image blocks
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
    idx = start_index

    def flush() -> None:
        nonlocal idx
        if not current:
            return
        text = " ".join(item.text for item in current).strip()
        rects = _merge_line_rects([item.rect for item in current])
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
            overlap = current[-PDF_CHUNK_OVERLAP_LINES:] if PDF_CHUNK_OVERLAP_LINES else []
            current = list(overlap)
            current_len = sum(len(item.text) for item in current) + max(0, len(current) - 1)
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
```

> **Tutor note:** Notice `doc.needs_pass` and the empty-text check. Scanned PDFs (photos of pages) fail loudly with a helpful message instead of silently producing 0 chunks.

---

## Part 3: Branch Ingestion, Retrieval & Citations

### Step 3.1: Update `app/services/ingestion_service.py`

In `ingest_source`:
1. Update `_claim` to return `(source_type, video_id, storage_key)`.
2. If `source_type == "youtube"`, run your existing YouTube flow untouched.
3. If `source_type == "pdf"`:
   - `data = storage_service.download_pdf(settings, storage_key)`
   - `page_count, chunks = pdf_service.extract_pdf_chunks(data)`
   - `vectors = embedding_service.embed_passages([c.text for c in chunks])`
   - Save `SourceChunk` rows with `page_number=c.page_number` and `highlights=c.highlights`, and set `source.page_count = page_count`, `source.status = "ready"`, `source.is_selected = has_selection_room(...)`.
   - Catch `PdfError` and `StorageError` to save their user-friendly messages via `_mark_failed`.

### Step 3.2: Update `app/services/retrieval_service.py`

Update `RetrievedChunk` so it works for both source types:
```python
@dataclass(frozen=True)
class RetrievedChunk:
    source_id: uuid.UUID
    source_type: str
    video_id: str | None
    title: str
    text: str
    start_seconds: float | None
    page_number: int | None
    highlights: list[dict[str, int | float]] | None
```

### Step 3.3: Update `app/services/notebook_chat_service.py`

1. Update `SYSTEM_PROMPT` to mention sources (videos or PDFs) instead of only YouTube videos.
2. In `build_messages`, format each excerpt label by type:
   - YouTube: `f"[{number}] {chunk.title} at {format_timestamp(chunk.start_seconds or 0)}"`
   - PDF: `f"[{number}] {chunk.title}, page {chunk.page_number}"`
3. In `build_citations`, return:
   ```python
   {
       "number": number,
       "source_id": str(chunk.source_id),
       "source_type": chunk.source_type,
       "title": chunk.title,
       "start_seconds": int(chunk.start_seconds) if chunk.start_seconds is not None else None,
       "page_number": chunk.page_number,
       "highlights": chunk.highlights,
       "url": (
           f"https://www.youtube.com/watch?v={chunk.video_id}&t={int(chunk.start_seconds or 0)}s"
           if chunk.source_type == "youtube" and chunk.video_id
           else None
       ),
       "text": chunk.text[:300],
   }
   ```

**Checkpoint 4:** Upload a PDF in your notebook, ask a question about it, and inspect the NDJSON `sources` line in browser DevTools -> Network. You should see `source_type: "pdf"`, `page_number`, and `highlights: [{page, x, y, w, h}, ...]`.

---

## Part 4: NotebookLM-Style PDF Viewer & Highlight Overlay (Frontend)

### Step 4.1: Install `react-pdf`

```bash
cd personal-ai-chatbot
pnpm add react-pdf
```

> **Tutor note:** `react-pdf` wraps `pdf.js` cleanly for React. Configure the worker URL once inside your client component:
> ```ts
> import { pdfjs } from "react-pdf";
> pdfjs.GlobalWorkerOptions.workerSrc = new URL(
>   "pdfjs-dist/build/pdf.worker.min.mjs",
>   import.meta.url,
> ).toString();
> ```
> Avoid loading the worker from a third-party CDN so it works offline and respects strict CSP headers.

### Step 4.2: Design the viewer with `deslop-ui` principles

Keep the UI calm, functional, and purposeful:
- **No decorative clutter:** Plain border divider separating chat and the PDF viewer pane (or `Sheet` on mobile), matching your existing `SourcesPanel` border style (`border-r border-border` / `border-l border-border`).
- **Clear toolbar:** Document title, current page indicator (`3 / 12`), zoom `-` / `+`, and close button.
- **Readable highlight style:** Soft warm translucent fill (`bg-amber-300/35 dark:bg-amber-400/25 rounded-[2px] pointer-events-none`) with a subtle scroll-into-view transition. No pulsing animations or glowing borders.
- **Accessible controls:** Every icon button has `aria-label` and keyboard focus ring (`focus-visible:ring-[3px] focus-visible:ring-ring/50`).

### Step 4.3: Create `src/components/notebook/PdfViewerPanel.tsx`

Responsibilities:
1. Receives `activeCitation: { sourceId: string; title: string; pageNumber?: number; highlights?: HighlightRect[] } | null` and `onClose: () => void`.
2. Calls `useGetNotebookSourceUrlQuery({ notebookId, sourceId })` to fetch the short-lived presigned R2 URL.
3. Renders `<Document file={url}>` and the pages with `<Page pageNumber={n} width={renderedWidth} />`.
4. For any page that has matching `highlights`, renders absolute-positioned `<div />` overlays using `left`, `top`, `width`, `height` percentages.
5. On citation change, scrolls the target page (and first highlight rect) smoothly into view inside the panel's scroll container. Respects `prefers-reduced-motion`.
6. Shows clear loading, error (with Retry button), and expired-URL recovery states.

### Step 4.4: Wire click-to-highlight in `CitationList.tsx` & `NotebookWorkspace.tsx`

1. In `personal-ai-chatbot/src/types/notebook.ts`:
   ```ts
   export interface HighlightRect {
     page: number;
     x: number;
     y: number;
     w: number;
     h: number;
   }
   ```
   Update `Citation` with `source_type: "youtube" | "pdf"`, `start_seconds: number | null`, `page_number: number | null`, `highlights: HighlightRect[] | null`, `url: string | null`.
2. In `CitationList.tsx`:
   - For YouTube citations: keep the external `<a href={citation.url}>` with timestamp.
   - For PDF citations: render a `<button>` showing the title and `p. {citation.page_number}`. Clicking calls `onOpenCitation(citation)`.
3. In `NotebookWorkspace.tsx`:
   - Hold `activeCitation` state.
   - When `activeCitation` is set:
     - On desktop (`lg:`): show `PdfViewerPanel` as a right-hand split pane (`w-[42%] max-w-2xl border-l border-border`).
     - On mobile: open `PdfViewerPanel` inside a `Sheet`.
   - Clicking a PDF title in `SourcesPanel` / `SourceItem` also sets `activeCitation` (with `pageNumber: 1`, no highlights) so users can browse any uploaded PDF directly.

---

## Final Verification Checklist

- [ ] **R2 smoke test:** Upload, presign, GET, DELETE work against your private bucket.
- [ ] **Validation:** Empty file, renamed non-PDF, oversized (>10 MB), password-protected PDF, and scanned image PDF all return clear error messages.
- [ ] **Migration:** `alembic upgrade head` and `alembic downgrade -1` succeed cleanly; existing YouTube notebooks still work identically.
- [ ] **Ingestion & SSE:** PDF goes `pending` -> `processing` -> `ready` live in the UI without refreshing.
- [ ] **RAG & citations:** Questions return accurate answers with `[1]` citations pointing to the exact PDF page number and line `highlights`.
- [ ] **Highlight precision:** Clicking a citation opens the PDF, scrolls to the right page, and paints smooth merged line bars directly over the quoted lines at 100%, 125%, and mobile widths.
- [ ] **Cleanup:** Deleting a PDF source removes both DB rows and the R2 object.
