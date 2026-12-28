from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.middleware import SecurityHeadersMiddleware
from app.schemas.common import RootResponse

settings = get_settings()
is_dev = settings.environment.lower() == "development"

app = FastAPI(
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
