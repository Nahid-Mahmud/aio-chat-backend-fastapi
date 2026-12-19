from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import DbDep
from app.schemas.common import HealthResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/db")
def db_health_check(db: DbDep) -> HealthResponse:
    """Verify database connectivity by executing a lightweight query."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed",
        ) from exc
    return HealthResponse(status="ok")
