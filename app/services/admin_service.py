import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.feature_flag import FeatureFlag
from app.schemas.admin import (
    AdminUserListResponse,
    AdminUserRead,
    AdminUserUpdate,
    FeatureFlagCreate,
    FeatureFlagUpdate,
    UserRole,
)
from app.services import auth_service


def list_users(
    db: Session,
    *,
    search: str | None = None,
    role: UserRole | None = None,
    is_active: bool | None = None,
    page: int = 1,
    page_size: int = 20,
) -> AdminUserListResponse:
    filters = []
    if search is not None and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(
            or_(User.email.ilike(pattern), User.full_name.ilike(pattern))
        )
    if role is not None:
        filters.append(User.role == role)
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))

    total = db.scalar(select(func.count(User.id)).where(*filters)) or 0
    users = list(
        db.scalars(
            select(User)
            .where(*filters)
            .order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return AdminUserListResponse(
        items=[AdminUserRead.model_validate(user) for user in users],
        total=total,
        page=page,
        page_size=page_size,
    )


def update_user(
    db: Session,
    admin_user: User,
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    fields = payload.model_fields_set
    for field in ("is_active", "role"):
        if field in fields and getattr(payload, field) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field} cannot be null",
            )

    if target.id == admin_user.id and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot deactivate your own account",
        )
    if target.id == admin_user.id and payload.role == "user":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove your own admin role",
        )

    if target.role == "admin" and target.is_active:
        demoting = payload.role == "user"
        deactivating = payload.is_active is False
        if demoting or deactivating:
            active_admins = (
                db.scalar(
                    select(func.count(User.id)).where(
                        User.role == "admin",
                        User.is_active.is_(True),
                    )
                )
                or 0
            )
            if active_admins <= 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot remove or deactivate the last active admin",
                )

    was_active = target.is_active
    if payload.is_active is not None:
        target.is_active = payload.is_active
    if payload.role is not None:
        target.role = payload.role

    if was_active and not target.is_active:
        auth_service.revoke_all_user_tokens(db, target)
    else:
        db.commit()

    db.refresh(target)
    return target


def _get_flag(db: Session, flag_id: uuid.UUID) -> FeatureFlag:
    flag = db.get(FeatureFlag, flag_id)
    if flag is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feature flag not found",
        )
    return flag


def list_flags(db: Session) -> list[FeatureFlag]:
    return list(db.scalars(select(FeatureFlag).order_by(FeatureFlag.key.asc())).all())


def get_flags_map(db: Session) -> dict[str, bool]:
    flags = list_flags(db)
    return {flag.key: flag.enabled for flag in flags}


def create_flag(db: Session, payload: FeatureFlagCreate) -> FeatureFlag:
    existing = db.scalar(select(FeatureFlag).where(FeatureFlag.key == payload.key))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Feature flag key already exists",
        )

    flag = FeatureFlag(
        key=payload.key,
        name=payload.name,
        description=payload.description,
        enabled=payload.enabled,
    )
    db.add(flag)
    db.commit()
    db.refresh(flag)
    return flag


def update_flag(
    db: Session,
    flag_id: uuid.UUID,
    payload: FeatureFlagUpdate,
) -> FeatureFlag:
    flag = _get_flag(db, flag_id)

    fields = payload.model_fields_set
    for field in ("name", "enabled"):
        if field in fields and getattr(payload, field) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field} cannot be null",
            )

    if payload.name is not None:
        flag.name = payload.name
    if "description" in fields:
        flag.description = payload.description
    if payload.enabled is not None:
        flag.enabled = payload.enabled

    db.commit()
    db.refresh(flag)
    return flag


def delete_flag(db: Session, flag_id: uuid.UUID) -> None:
    flag = _get_flag(db, flag_id)
    db.delete(flag)
    db.commit()
