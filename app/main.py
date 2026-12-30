import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.middleware import SecurityHeadersMiddleware
from app.schemas.common import RootResponse
from app.services.embedding_service import get_embedding_model

logger = logging.getLogger(__name__)

settings = get_settings()
is_dev = settings.environment.lower() == "development"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    """Load the embedding model before the API accepts requests."""
    try:
        await run_in_threadpool(get_embedding_model)
    except Exception:
        # Login and normal chat do not need the model, so the API still starts.
        logger.exception(
            "Embedding model not loaded; the next notebook request retries."
        )
    yield


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
    docs_url="/docs" if is_dev else None,
    redoc_url="/redoc" if is_dev else None,
    openapi_url="/openapi.json" if is_dev else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Register after CORSMiddleware so it wraps outermost (LIFO) and covers preflight responses too.
app.add_middleware(
    SecurityHeadersMiddleware,
    enable_hsts=settings.environment.lower() == "production",
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/", tags=["root"])
def root() -> RootResponse:
    return RootResponse(data={"message": "Welcome to AIO Chat Backend!"})
