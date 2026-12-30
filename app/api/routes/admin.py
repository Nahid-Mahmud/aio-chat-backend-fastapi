import uuid

from fastapi import APIRouter, Query, status

from app.api.dependencies import AdminUserDep, DbDep
from app.schemas.admin import (
    AdminUserListResponse,
    AdminUserRead,
    AdminUserUpdate,
    FeatureFlagCreate,
    FeatureFlagRead,
    FeatureFlagUpdate,
    UserRole,
)
from app.services import admin_service

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=AdminUserListResponse)
def list_users(
    _admin: AdminUserDep,
    db: DbDep,
    search: str | None = None,
    role: UserRole | None = None,
    is_active: bool | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> AdminUserListResponse:
    return admin_service.list_users(
        db,
        search=search,
        role=role,
        is_active=is_active,
        page=page,
        page_size=page_size,
    )


@router.patch("/users/{user_id}", response_model=AdminUserRead)
def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    admin: AdminUserDep,
    db: DbDep,
) -> AdminUserRead:
    return admin_service.update_user(db, admin, user_id, payload)


@router.get("/flags", response_model=list[FeatureFlagRead])
def list_flags(_admin: AdminUserDep, db: DbDep) -> list[FeatureFlagRead]:
    return admin_service.list_flags(db)


@router.post(
    "/flags", response_model=FeatureFlagRead, status_code=status.HTTP_201_CREATED
)
def create_flag(
    payload: FeatureFlagCreate,
    _admin: AdminUserDep,
    db: DbDep,
) -> FeatureFlagRead:
    return admin_service.create_flag(db, payload)


@router.patch("/flags/{flag_id}", response_model=FeatureFlagRead)
def update_flag(
    flag_id: uuid.UUID,
    payload: FeatureFlagUpdate,
    _admin: AdminUserDep,
    db: DbDep,
) -> FeatureFlagRead:
    return admin_service.update_flag(db, flag_id, payload)


@router.delete("/flags/{flag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_flag(
    flag_id: uuid.UUID,
    _admin: AdminUserDep,
    db: DbDep,
) -> None:
    admin_service.delete_flag(db, flag_id)
