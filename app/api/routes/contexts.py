import uuid

from fastapi import APIRouter, status

from app.api.dependencies import CurrentUserDep, DbDep
from app.schemas.context import ContextCreate, ContextRead, ContextUpdate
from app.services import context_service

router = APIRouter(prefix="/contexts", tags=["contexts"])


@router.get("", response_model=list[ContextRead])
def list_contexts(db: DbDep, current_user: CurrentUserDep) -> list[ContextRead]:
    return context_service.list_contexts(db, current_user)


@router.get("/{context_id}", response_model=ContextRead)
def get_context(
    context_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> ContextRead:
    return context_service.get_context(db, current_user, context_id)


@router.post("", response_model=ContextRead, status_code=status.HTTP_201_CREATED)
def create_context(
    payload: ContextCreate, db: DbDep, current_user: CurrentUserDep
) -> ContextRead:
    return context_service.create_context(db, current_user, payload)


@router.patch("/{context_id}", response_model=ContextRead)
def update_context(
    context_id: uuid.UUID,
    payload: ContextUpdate,
    db: DbDep,
    current_user: CurrentUserDep,
) -> ContextRead:
    return context_service.update_context(db, current_user, context_id, payload)


@router.delete("/{context_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_context(
    context_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> None:
    context_service.delete_context(db, current_user, context_id)
