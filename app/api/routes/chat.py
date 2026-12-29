from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep
from app.core.ai_models import ALLOWED_MODELS
from app.schemas.chat import ChatCompletionRequest, PayloadTooLargeError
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
