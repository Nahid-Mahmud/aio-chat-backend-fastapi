from fastapi import APIRouter

from app.schemas.common import HealthResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")
