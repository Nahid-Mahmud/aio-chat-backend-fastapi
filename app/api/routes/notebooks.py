import uuid

from fastapi import APIRouter, BackgroundTasks, status

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep
from app.schemas.notebook import (
    NotebookCreate,
    NotebookRead,
    NotebookUpdate,
    SourceCreate,
    SourceRead,
)
from app.services import ingestion_service, notebook_service, source_service

router = APIRouter(prefix="/notebooks", tags=["notebooks"])


@router.post("", response_model=NotebookRead, status_code=status.HTTP_201_CREATED)
def create_notebook(
    payload: NotebookCreate, db: DbDep, current_user: CurrentUserDep
) -> NotebookRead:
    return notebook_service.create_notebook(db, current_user, payload)


@router.get("", response_model=list[NotebookRead])
def list_notebooks(db: DbDep, current_user: CurrentUserDep) -> list[NotebookRead]:
    return notebook_service.list_notebooks(db, current_user)


@router.get("/{notebook_id}", response_model=NotebookRead)
def get_notebook(
    notebook_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> NotebookRead:
    return notebook_service.get_notebook(db, current_user, notebook_id)


@router.patch("/{notebook_id}", response_model=NotebookRead)
def update_notebook(
    notebook_id: uuid.UUID,
    payload: NotebookUpdate,
    db: DbDep,
    current_user: CurrentUserDep,
) -> NotebookRead:
    return notebook_service.update_notebook(db, current_user, notebook_id, payload)


@router.delete("/{notebook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notebook(
    notebook_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> None:
    notebook_service.delete_notebook(db, current_user, notebook_id)


@router.post(
    "/{notebook_id}/sources",
    response_model=SourceRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_source(
    notebook_id: uuid.UUID,
    payload: SourceCreate,
    background_tasks: BackgroundTasks,
    db: DbDep,
    settings: SettingsDep,
    current_user: CurrentUserDep,
) -> SourceRead:
    source = source_service.create_source(db, current_user, notebook_id, payload)
    background_tasks.add_task(ingestion_service.ingest_source, source.id, settings)
    return source


@router.get("/{notebook_id}/sources", response_model=list[SourceRead])
def list_sources(
    notebook_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> list[SourceRead]:
    return source_service.list_sources(db, current_user, notebook_id)


@router.get("/{notebook_id}/sources/{source_id}", response_model=SourceRead)
def get_source(
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    db: DbDep,
    current_user: CurrentUserDep,
) -> SourceRead:
    return source_service.get_source(db, current_user, notebook_id, source_id)


@router.post(
    "/{notebook_id}/sources/{source_id}/retry",
    response_model=SourceRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_source(
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: DbDep,
    settings: SettingsDep,
    current_user: CurrentUserDep,
) -> SourceRead:
    source = source_service.retry_source(db, current_user, notebook_id, source_id)
    background_tasks.add_task(ingestion_service.ingest_source, source.id, settings)
    return source


@router.delete(
    "/{notebook_id}/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_source(
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    db: DbDep,
    current_user: CurrentUserDep,
) -> None:
    source_service.delete_source(db, current_user, notebook_id, source_id)
