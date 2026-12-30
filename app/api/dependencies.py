import uuid
from collections.abc import Generator
from typing import Annotated

import jwt
from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.core.security import decode_access_token
from app.models.auth import User

SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request and ensure it is closed afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbDep = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbDep, settings: SettingsDep, access_token: Annotated[str | None, Cookie()] = None
) -> User:
    unauthorized_error = HTTPException(  # HTTPException (from fastapi)
        status_code=status.HTTP_401_UNAUTHORIZED,  # status (from fastapi)
        detail="Could not validate credentials",
    )

    if access_token is None:
        raise unauthorized_error

    try:
        token_payload = decode_access_token(access_token, settings=settings)
        user_id = uuid.UUID(token_payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        raise unauthorized_error

    user = db.get(User, user_id)

    if (
        user is None
        or not user.is_active
        or token_payload.get("ver") != user.token_version
    ):
        raise unauthorized_error

    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def get_current_admin(current_user: CurrentUserDep) -> User:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


AdminUserDep = Annotated[User, Depends(get_current_admin)]
