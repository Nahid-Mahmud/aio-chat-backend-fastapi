from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.auth import AuthIdentity, RefreshToken, User
from app.schemas.auth import LoginRequest, RegisterRequest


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


def login_with_email(
    db: Session, payload: LoginRequest, settings: Settings
) -> tuple[User, TokenPair]:
    normalized_email = normalize_email(payload.email)

    user_identity = db.scalar(
        select(AuthIdentity).where(
            AuthIdentity.provider == "email",
            AuthIdentity.provider_user_id == normalized_email,
        )
    )

    invalid_credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password",
    )

    if user_identity is None or user_identity.password_hash is None:
        raise invalid_credentials_error

    is_password_valid = verify_password(payload.password, user_identity.password_hash)

    if not is_password_valid:
        raise invalid_credentials_error

    user = db.get(User, user_identity.user_id)
    if user is None or not user.is_active:
        raise invalid_credentials_error

    return user, issue_tokens(db, user, settings)


def _resolve_google_user(db: Session, google_claims: dict) -> User:
    raw_email = google_claims.get("email")
    google_user_id = google_claims.get("sub")
    if (
        not isinstance(raw_email, str)
        or not raw_email.strip()
        or not isinstance(google_user_id, str)
        or not google_user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token",
        )

    normalized_email = normalize_email(raw_email)

    google_identity = db.scalar(
        select(AuthIdentity).where(
            AuthIdentity.provider == "google",
            AuthIdentity.provider_user_id == google_user_id,
        )
    )
    if google_identity is not None:
        linked_user = db.get(User, google_identity.user_id)
        if linked_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Google account",
            )
        return linked_user

    # First Google login: link to existing verified email account, or create a new user.
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        user = User(
            email=normalized_email,
            full_name=google_claims.get("name"),
            avatar_url=google_claims.get("picture"),
            email_verified=True,
        )
        db.add(user)
        db.flush()
    elif not user.email_verified:
        # Do NOT auto-link to an unverified email/password account.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Verify your email before linking a Google account",
        )

    db.add(
        AuthIdentity(
            user_id=user.id,
            provider="google",
            provider_user_id=google_user_id,
        )
    )
    return user


def login_with_google(
    db: Session,
    id_token: str,
    settings: Settings,
) -> tuple[User, TokenPair]:
    try:
        google_claims = google_id_token.verify_oauth2_token(
            id_token,
            google_requests.Request(),
            settings.google_client_id,
        )
    except ValueError as verification_error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token",
        ) from verification_error

    if google_claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google email is not verified",
        )

    user = _resolve_google_user(db, google_claims)
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive",
        )
    return user, issue_tokens(db, user, settings)


def rotate_refresh_token(
    db: Session,
    raw_token: str,
    settings: Settings,
) -> TokenPair:
    invalid_refresh_token_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid refresh token",
    )
    stored_refresh_token = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(raw_token)
        )
    )

    current_time = datetime.now(UTC)

    if (
        stored_refresh_token is None
        or stored_refresh_token.revoked_at is not None
        or stored_refresh_token.expires_at < current_time
    ):
        raise invalid_refresh_token_error

    user = db.get(User, stored_refresh_token.user_id)
    if user is None or not user.is_active:
        raise invalid_refresh_token_error

    stored_refresh_token.revoked_at = current_time

    return issue_tokens(db, user, settings)


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    stored_refresh_token = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(raw_token)
        )
    )
    if stored_refresh_token is not None and stored_refresh_token.revoked_at is None:
        stored_refresh_token.revoked_at = datetime.now(UTC)
        db.commit()


def revoke_all_user_tokens(db: Session, user: User) -> None:
    user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    db.commit()
