from fastapi import APIRouter

from app.api.dependencies import DbDep
from app.services import admin_service

router = APIRouter(prefix="/flags", tags=["flags"])


@router.get("", response_model=dict[str, bool])
def get_flags(db: DbDep) -> dict[str, bool]:
    return admin_service.get_flags_map(db)
