import uuid
from datetime import UTC, datetime, timedelta
from pathlib import PurePath

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.ai_models import (
    MAX_NOTEBOOK_PDF_BYTES,
    MAX_SOURCES_PER_NOTEBOOK,
    MAX_SOURCES_PER_QUESTION,
    STALE_INGESTION_MINUTES,
)
from app.core.config import Settings
from app.models.auth import User
from app.models.notebook import NotebookSource
from app.schemas.notebook import SourceCreate, SourceUpdate
from app.services import notebook_service, storage_service, youtube_service
from app.services.youtube_service import YouTubeError


def create_source(
    db: Session, user: User, notebook_id: uuid.UUID, payload: SourceCreate
) -> NotebookSource:
    notebook = notebook_service.get_notebook(db, user, notebook_id)

    try:
        video_id = youtube_service.extract_video_id(payload.url)
    except YouTubeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message
        ) from exc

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

    source = NotebookSource(
        notebook_id=notebook.id,
        video_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title=youtube_service.default_title(video_id),
        status="pending",
    )
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This video is already in the notebook",
        ) from exc
    db.refresh(source)
    return source


def list_sources(
    db: Session, user: User, notebook_id: uuid.UUID
) -> list[NotebookSource]:
    notebook = notebook_service.get_notebook(db, user, notebook_id)
    stmt = (
        select(NotebookSource)
        .where(NotebookSource.notebook_id == notebook.id)
        .order_by(NotebookSource.created_at.asc())
    )
    return list(db.scalars(stmt).all())


def get_source(
    db: Session, user: User, notebook_id: uuid.UUID, source_id: uuid.UUID
) -> NotebookSource:
    notebook = notebook_service.get_notebook(db, user, notebook_id)
    source = db.get(NotebookSource, source_id)
    if source is None or source.notebook_id != notebook.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source not found"
        )
    return source


def has_selection_room(db: Session, notebook_id: uuid.UUID) -> bool:
    count = db.scalar(
        select(func.count(NotebookSource.id)).where(
            NotebookSource.notebook_id == notebook_id,
            NotebookSource.is_selected.is_(True),
        )
    )
    return (count or 0) < MAX_SOURCES_PER_QUESTION


def update_source(
    db: Session,
    user: User,
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: SourceUpdate,
) -> NotebookSource:
    source = get_source(db, user, notebook_id, source_id)
    if payload.is_selected and not source.is_selected:
        if source.status != "ready":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only ready sources can be selected",
            )
        if not has_selection_room(db, source.notebook_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"At most {MAX_SOURCES_PER_QUESTION} sources can be selected",
            )
    source.is_selected = payload.is_selected
    db.commit()
    db.refresh(source)
    return source


def retry_source(
    db: Session, user: User, notebook_id: uuid.UUID, source_id: uuid.UUID
) -> NotebookSource:
    source = get_source(db, user, notebook_id, source_id)
    now = datetime.now(UTC)
    is_stuck = (
        source.status in {"pending", "processing"}
        and source.updated_at < now - timedelta(minutes=STALE_INGESTION_MINUTES)
    )
    if source.status != "failed" and not is_stuck:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only failed or stuck sources can be retried",
        )
    source.status = "pending"
    source.error_message = None
    source.updated_at = now
    db.commit()
    db.refresh(source)
    return source


def _clean_file_title(filename: str | None, extension: str) -> str:
    raw = PurePath(filename or f"document.{extension}").name.strip()
    suffix = f".{extension}"
    if raw.lower().endswith(suffix):
        raw = raw[: -len(suffix)]
    cleaned = raw.strip() or "Document"
    return cleaned[:300]


def _read_upload_bytes(upload: UploadFile, max_bytes: int) -> bytes:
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
                detail="File must be 10 MB or smaller",
            )
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded file is empty",
        )
    return data


def _detect_file_type(data: bytes) -> tuple[str, str, str]:
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf", "pdf"
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail="Unsupported file type. Only PDF files are supported.",
    )


def create_file_source(
    db: Session,
    user: User,
    notebook_id: uuid.UUID,
    upload: UploadFile,
    settings: Settings,
) -> NotebookSource:
    notebook = notebook_service.get_notebook(db, user, notebook_id)
    data = _read_upload_bytes(upload, MAX_NOTEBOOK_PDF_BYTES)
    source_type, mime_type, extension = _detect_file_type(data)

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
    storage_key = storage_service.build_object_key(
        str(notebook.id), str(source_id), extension
    )
    try:
        storage_service.upload_object(settings, storage_key, data, mime_type)
    except storage_service.StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
        ) from exc

    source = NotebookSource(
        id=source_id,
        notebook_id=notebook.id,
        source_type=source_type,
        title=_clean_file_title(upload.filename, extension),
        storage_key=storage_key,
        mime_type=mime_type,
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


def delete_source(
    db: Session,
    user: User,
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    settings: Settings,
) -> None:
    source = get_source(db, user, notebook_id, source_id)
    storage_key = source.storage_key
    db.delete(source)
    db.commit()
    if storage_key:
        storage_service.delete_object(settings, storage_key)
