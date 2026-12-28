import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.context import ChatContext
from app.schemas.context import ContextCreate, ContextUpdate


def list_contexts(db: Session, user: User) -> list[ChatContext]:
    stmt = (
        select(ChatContext)
        .where(ChatContext.user_id == user.id)
        .order_by(ChatContext.created_at.asc())
    )
    return list(db.scalars(stmt).all())


def get_context(db: Session, user: User, context_id: uuid.UUID) -> ChatContext:
    ctx = db.get(ChatContext, context_id)
    if ctx is None or ctx.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Context not found",
        )
    return ctx


def create_context(db: Session, user: User, payload: ContextCreate) -> ChatContext:
    ctx = ChatContext(
        user_id=user.id,
        title=payload.title,
        content=payload.content,
    )
    db.add(ctx)
    db.commit()
    db.refresh(ctx)
    return ctx


def update_context(
    db: Session, user: User, context_id: uuid.UUID, payload: ContextUpdate
) -> ChatContext:
    ctx = get_context(db, user, context_id)
    if payload.title is not None:
        ctx.title = payload.title
    if payload.content is not None:
        ctx.content = payload.content
    db.commit()
    db.refresh(ctx)
    return ctx


def delete_context(db: Session, user: User, context_id: uuid.UUID) -> None:
    ctx = get_context(db, user, context_id)
    db.delete(ctx)
    db.commit()
