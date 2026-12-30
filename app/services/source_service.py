import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.ai_models import (
    MAX_SOURCES_PER_NOTEBOOK,
    MAX_SOURCES_PER_QUESTION,
    STALE_INGESTION_MINUTES,
)
from app.models.auth import User
from app.models.notebook import NotebookSource
from app.schemas.notebook import SourceCreate, SourceUpdate
from app.services import notebook_service, youtube_service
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


def delete_source(
    db: Session, user: User, notebook_id: uuid.UUID, source_id: uuid.UUID
) -> None:
    source = get_source(db, user, notebook_id, source_id)
    db.delete(source)
    db.commit()
