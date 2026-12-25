from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
)
from app.models.auth import AuthIdentity, RefreshToken, User
from app.schemas.auth import RegisterRequest


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def issue_tokens(db: Session, user: User, settings: Settings) -> TokenPair:
    access_token = create_access_token(user.id, user.token_version, settings)

    raw_refresh_token = generate_refresh_token()

    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh_token),
            expires_at=datetime.now(UTC)
            + timedelta(days=settings.refresh_token_expire_days),
        )
    )

    db.commit()
    db.refresh(user)
    return TokenPair(access_token=access_token, refresh_token=raw_refresh_token)


def register_with_email(
    db: Session, payload: RegisterRequest, settings: Settings
) -> tuple[User, TokenPair]:

    email = normalize_email(payload.email)
    existing = db.scalar(select(User).where(User.email == email))

    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already registered"
        )

    user = User(email=email, full_name=payload.full_name)
    db.add(user)
    db.flush()

    db.add(
        AuthIdentity(
            user_id=user.id,
            provider="email",
            provider_user_id=user.email,
            password_hash=hash_password(payload.password),
        )
    )
    return user, issue_tokens(db, user, settings)


def login_with_email():
    pass


def _resolve_google_user():
    pass


def login_with_google():
    pass


def rotate_refresh_token():
    pass


def revoke_refresh_token():
    pass


def revoke_all_user_tokens():
    pass
