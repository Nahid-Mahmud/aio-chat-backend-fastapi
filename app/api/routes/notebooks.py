import uuid
from collections.abc import AsyncIterator

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep
from app.core.ai_models import ALLOWED_MODELS
from app.schemas.notebook import (
    NotebookChatRequest,
    NotebookCreate,
    NotebookRead,
    NotebookUpdate,
    SourceCreate,
    SourceRead,
    SourceUpdate,
    SourceUrlRead,
)
from app.services import (
    chat_service,
    ingestion_service,
    notebook_chat_service,
    notebook_service,
    source_events,
    source_service,
    storage_service,
)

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


@router.post(
    "/{notebook_id}/sources/upload",
    response_model=SourceRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def upload_source(
    notebook_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: DbDep,
    settings: SettingsDep,
    current_user: CurrentUserDep,
    file: UploadFile = File(...),
) -> SourceRead:
    source = source_service.create_file_source(
        db, current_user, notebook_id, file, settings
    )
    background_tasks.add_task(ingestion_service.ingest_source, source.id, settings)
    return source


@router.get("/{notebook_id}/sources", response_model=list[SourceRead])
def list_sources(
    notebook_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> list[SourceRead]:
    return source_service.list_sources(db, current_user, notebook_id)


def check_notebook_access(
    notebook_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> None:
    notebook_service.get_notebook(db, current_user, notebook_id)
    db.close()  # release pool connection; stream holds no DB work


# Keep above "/{source_id}", or "events" parses as a UUID (422).
@router.get(
    "/{notebook_id}/sources/events",
    response_class=EventSourceResponse,
    dependencies=[Depends(check_notebook_access)],
)
async def stream_source_events(
    notebook_id: uuid.UUID,
) -> AsyncIterator[ServerSentEvent]:
    async for _ in source_events.stream_changes(notebook_id):
        yield ServerSentEvent(
            event="sources_changed", data={"notebook_id": str(notebook_id)}
        )


@router.get("/{notebook_id}/sources/{source_id}", response_model=SourceRead)
def get_source(
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    db: DbDep,
    current_user: CurrentUserDep,
) -> SourceRead:
    return source_service.get_source(db, current_user, notebook_id, source_id)


@router.get("/{notebook_id}/sources/{source_id}/url", response_model=SourceUrlRead)
def get_source_url(
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    db: DbDep,
    settings: SettingsDep,
    current_user: CurrentUserDep,
) -> SourceUrlRead:
    source = source_service.get_source(db, current_user, notebook_id, source_id)
    if not source.storage_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No file is stored for this source",
        )
    return SourceUrlRead(
        url=storage_service.create_presigned_get_url(
            settings, source.storage_key, source.mime_type
        ),
        title=source.title,
        page_count=source.page_count,
    )


@router.patch("/{notebook_id}/sources/{source_id}", response_model=SourceRead)
def update_source(
    notebook_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: SourceUpdate,
    db: DbDep,
    current_user: CurrentUserDep,
) -> SourceRead:
    return source_service.update_source(
        db, current_user, notebook_id, source_id, payload
    )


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
    settings: SettingsDep,
    current_user: CurrentUserDep,
) -> None:
    source_service.delete_source(db, current_user, notebook_id, source_id, settings)


@router.post("/{notebook_id}/chat")
async def ask_notebook(
    notebook_id: uuid.UUID,
    payload: NotebookChatRequest,
    db: DbDep,
    settings: SettingsDep,
    current_user: CurrentUserDep,
):
    if payload.model not in ALLOWED_MODELS:
        return JSONResponse(
            status_code=400, content={"error": "Selected model is not supported."}
        )

    messages, citations = await run_in_threadpool(
        notebook_chat_service.prepare_answer, db, current_user, notebook_id, payload
    )
    reasoning = (
        payload.reasoning.to_openrouter_dict()
        if payload.reasoning is not None
        else {"enabled": False}
    )

    client = chat_service.create_openrouter_client(settings)
    try:
        stream = await chat_service.open_openrouter_stream(
            client=client,
            settings=settings,
            model=payload.model,
            messages=messages,
            reasoning=reasoning,
        )
    except chat_service.OpenRouterProxyError as exc:
        await client.close()
        return JSONResponse(status_code=exc.status_code, content={"error": exc.message})

    return StreamingResponse(
        notebook_chat_service.iter_answer(client, stream, citations),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
