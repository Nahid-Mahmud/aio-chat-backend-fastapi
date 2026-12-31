import logging
import uuid

from sqlalchemy import delete, update

from app.core.config import Settings
from app.core.database import SessionLocal
from app.models.notebook import NotebookSource, SourceChunk
from app.services import (
    chunking_service,
    embedding_service,
    pdf_service,
    source_events,
    source_service,
    storage_service,
    youtube_service,
)
from app.services.chunking_service import Chunk
from app.services.pdf_service import PdfChunk, PdfError
from app.services.storage_service import StorageError
from app.services.youtube_service import YouTubeError

logger = logging.getLogger(__name__)


def _claim(source_id: uuid.UUID) -> tuple[str, str | None, str | None] | None:
    """Move pending → processing. Return (source_type, video_id, storage_key), or None."""
    with SessionLocal() as db:
        row = db.execute(
            update(NotebookSource)
            .where(NotebookSource.id == source_id, NotebookSource.status == "pending")
            .values(status="processing", error_message=None)
            .returning(
                NotebookSource.source_type,
                NotebookSource.video_id,
                NotebookSource.storage_key,
                NotebookSource.notebook_id,
            )
        ).one_or_none()
        db.commit()
    if row is None:
        return None
    source_events.publish(row.notebook_id)
    return row.source_type, row.video_id, row.storage_key


def _mark_failed(source_id: uuid.UUID, message: str) -> None:
    with SessionLocal() as db:
        notebook_id = db.scalar(
            update(NotebookSource)
            .where(NotebookSource.id == source_id)
            .values(status="failed", error_message=message)
            .returning(NotebookSource.notebook_id)
        )
        db.commit()
    if notebook_id is not None:  # deleted source
        source_events.publish(notebook_id)


def _save_result(
    source_id: uuid.UUID,
    title: str,
    language_code: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    with SessionLocal() as db:
        source = db.get(NotebookSource, source_id, with_for_update=True)
        if source is None:
            return  # the user deleted it while we were working
        db.execute(delete(SourceChunk).where(SourceChunk.source_id == source_id))
        db.add_all(
            SourceChunk(
                source_id=source_id,
                chunk_index=chunk.index,
                text=chunk.text,
                start_seconds=chunk.start_seconds,
                end_seconds=chunk.end_seconds,
                embedding=vector,
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        )
        source.title = title
        source.language_code = language_code
        source.status = "ready"
        source.is_selected = source_service.has_selection_room(db, source.notebook_id)
        source.error_message = None
        notebook_id = source.notebook_id  # read before commit
        db.commit()
    source_events.publish(notebook_id)


def _save_pdf_result(
    source_id: uuid.UUID,
    page_count: int,
    chunks: list[PdfChunk],
    vectors: list[list[float]],
) -> None:
    with SessionLocal() as db:
        source = db.get(NotebookSource, source_id, with_for_update=True)
        if source is None:
            return
        db.execute(delete(SourceChunk).where(SourceChunk.source_id == source_id))
        db.add_all(
            SourceChunk(
                source_id=source_id,
                chunk_index=chunk.index,
                text=chunk.text,
                page_number=chunk.page_number,
                highlights=chunk.highlights,
                embedding=vector,
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        )
        source.page_count = page_count
        source.status = "ready"
        source.is_selected = source_service.has_selection_room(db, source.notebook_id)
        source.error_message = None
        notebook_id = source.notebook_id
        db.commit()
    source_events.publish(notebook_id)


def ingest_source(source_id: uuid.UUID, settings: Settings) -> None:
    claimed = _claim(source_id)
    if claimed is None:
        return
    source_type, video_id, storage_key = claimed

    try:
        if source_type == "youtube":
            if not video_id:
                raise YouTubeError("Missing video ID for this source.")
            transcript = youtube_service.fetch_transcript(video_id, settings)
            chunks = chunking_service.chunk_transcript(transcript.snippets)
            if not chunks:
                raise YouTubeError("This video's captions are empty.")
            vectors = embedding_service.embed_passages([c.text for c in chunks])
            title = youtube_service.fetch_title(video_id)
            _save_result(source_id, title, transcript.language_code, chunks, vectors)
        elif source_type == "pdf":
            if not storage_key:
                raise StorageError("Missing PDF file in storage.")
            data = storage_service.download_object(settings, storage_key)
            page_count, chunks = pdf_service.extract_pdf_chunks(data)
            vectors = embedding_service.embed_passages([c.text for c in chunks])
            _save_pdf_result(source_id, page_count, chunks, vectors)
    except (YouTubeError, PdfError, StorageError) as exc:
        _mark_failed(source_id, exc.message)
    except Exception:
        logger.exception("Ingestion failed for source %s", source_id)
        _mark_failed(source_id, "Something went wrong while processing this source.")
