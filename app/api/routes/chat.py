from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep
from app.core.ai_models import ALLOWED_MODELS
from app.schemas.chat import (
    ChatCompletionRequest,
    ChatTitleRequest,
    ChatTitleResponse,
    PayloadTooLargeError,
)
from app.services import chat_service, context_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("")
async def create_chat_completion(
    payload: ChatCompletionRequest,
    db: DbDep,
    settings: SettingsDep,
    current_user: CurrentUserDep,
):
    if payload.model not in ALLOWED_MODELS:
        return JSONResponse(
            status_code=400,
            content={"error": "Selected model is not supported."},
        )

    try:
        payload.check_attachment_budgets()
    except PayloadTooLargeError as exc:
        return JSONResponse(status_code=413, content={"error": str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})

    system_context: str | None = None
    if payload.context_id is not None:
        ctx = context_service.get_context(db, current_user, payload.context_id)
        system_context = ctx.content

    messages, reasoning = chat_service.build_messages_and_reasoning(
        payload, system_context=system_context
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
        chat_service.iter_ndjson_stream(client, stream),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Content-Type": "application/x-ndjson; charset=utf-8",
        },
    )


@router.post("/title", response_model=ChatTitleResponse)
async def create_chat_title(
    payload: ChatTitleRequest,
    settings: SettingsDep,
    current_user: CurrentUserDep,
):
    del current_user
    if payload.model not in ALLOWED_MODELS:
        return JSONResponse(
            status_code=400,
            content={"error": "Selected model is not supported."},
        )

    client = chat_service.create_openrouter_client(settings)
    try:
        title = await chat_service.generate_chat_title(
            client=client,
            settings=settings,
            model=payload.model,
            user_message=payload.user_message,
            assistant_message=payload.assistant_message,
            attachment_names=payload.attachment_names,
        )
    except chat_service.OpenRouterProxyError as exc:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.message})
    finally:
        await client.close()

    if not title:
        return JSONResponse(
            status_code=502,
            content={"error": "Model returned an empty title."},
        )

    return ChatTitleResponse(title=title)
