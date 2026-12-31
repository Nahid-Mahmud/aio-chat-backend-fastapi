import uuid
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai_models import FULL_TRANSCRIPT_MAX_CHARS, RETRIEVAL_TOP_K
from app.models.notebook import Notebook, NotebookSource, SourceChunk
from app.schemas.notebook import NotebookChatMessage
from app.services import embedding_service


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


def get_ready_sources(
    db: Session, notebook: Notebook, source_ids: list[uuid.UUID]
) -> list[NotebookSource]:
    unique_ids = set(source_ids)
    sources = list(
        db.scalars(
            select(NotebookSource).where(
                NotebookSource.notebook_id == notebook.id,
                NotebookSource.id.in_(unique_ids),
            )
        ).all()
    )
    if len(sources) != len(unique_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source not found"
        )
    if any(source.status != "ready" for source in sources):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Some selected sources are not ready yet",
        )
    return sources


def build_search_query(messages: list[NotebookChatMessage]) -> str:
    questions = [m.content.strip() for m in messages if m.role == "user"]
    return "\n".join(reversed(questions[-2:]))[:1_500]


def load_all_chunks(
    db: Session, source_ids: list[uuid.UUID]
) -> list[RetrievedChunk] | None:
    total_chars = db.scalar(
        select(func.coalesce(func.sum(func.char_length(SourceChunk.text)), 0)).where(
            SourceChunk.source_id.in_(source_ids)
        )
    )
    if total_chars > FULL_TRANSCRIPT_MAX_CHARS:
        return None

    rows = db.execute(
        select(SourceChunk, NotebookSource)
        .join(NotebookSource, SourceChunk.source_id == NotebookSource.id)
        .where(SourceChunk.source_id.in_(source_ids))
        .order_by(NotebookSource.created_at, NotebookSource.id, SourceChunk.chunk_index)
    ).all()
    return [_to_retrieved(chunk, source) for chunk, source in rows]


def _to_retrieved(chunk: SourceChunk, source: NotebookSource) -> RetrievedChunk:
    return RetrievedChunk(
        source_id=source.id,
        source_type=source.source_type,
        video_id=source.video_id,
        title=source.title,
        text=chunk.text,
        start_seconds=chunk.start_seconds,
        page_number=chunk.page_number,
        highlights=chunk.highlights,
    )


def search_chunks(
    db: Session,
    source_ids: list[uuid.UUID],
    query_vector: list[float],
    limit: int = RETRIEVAL_TOP_K,
) -> list[RetrievedChunk]:
    rows = db.execute(
        select(SourceChunk, NotebookSource)
        .join(NotebookSource, SourceChunk.source_id == NotebookSource.id)
        .where(SourceChunk.source_id.in_(source_ids))
        .order_by(SourceChunk.embedding.cosine_distance(query_vector))
        .limit(limit)
    ).all()
    return [_to_retrieved(chunk, source) for chunk, source in rows]


def retrieve(
    db: Session,
    notebook: Notebook,
    source_ids: list[uuid.UUID],
    messages: list[NotebookChatMessage],
) -> list[RetrievedChunk]:
    ready_ids = [s.id for s in get_ready_sources(db, notebook, source_ids)]
    everything = load_all_chunks(db, ready_ids)
    if everything is not None:
        return everything
    query_vector = embedding_service.embed_query(build_search_query(messages))
    return search_chunks(db, ready_ids, query_vector)
