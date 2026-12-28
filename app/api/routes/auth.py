from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status

from app.api.dependencies import CurrentUserDep, DbDep, SettingsDep
from app.core.config import Settings
from app.schemas.auth import GoogleLoginRequest, LoginRequest, RegisterRequest, UserRead
from app.services import auth_service
from app.services.auth_service import TokenPair

router = APIRouter(prefix="/auth", tags=["auth"])


def _is_secure_cookie(settings: Settings) -> bool:
    return settings.environment == "production" and not settings.debug


def _set_auth_cookies(
    response: Response, tokens: TokenPair, settings: Settings
) -> None:
    secure = _is_secure_cookie(settings)

    response.set_cookie(
        key="access_token",
        value=tokens.access_token,
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )

    response.set_cookie(
        key="refresh_token",
        value=tokens.refresh_token,
        max_age=settings.refresh_token_expire_days * 86400,
        httponly=True,
        secure=secure,
        samesite="lax",
        path=f"{settings.api_v1_prefix}/auth",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    secure = _is_secure_cookie(settings)
    response.delete_cookie("access_token", path="/", samesite="lax", secure=secure)
    response.delete_cookie(
        "refresh_token",
        path=f"{settings.api_v1_prefix}/auth",
        samesite="lax",
        secure=secure,
    )


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    response: Response,
    db: DbDep,  # type: ignore[valid-type]
    settings: SettingsDep,  # type: ignore
) -> UserRead:
    user, tokens = auth_service.register_with_email(db, payload, settings)
    _set_auth_cookies(response, tokens, settings)
    return user


@router.post("/login", response_model=UserRead, status_code=status.HTTP_200_OK)
def login(
    payload: LoginRequest, response: Response, db: DbDep, settings: SettingsDep
) -> UserRead:
    user, token_pair = auth_service.login_with_email(db, payload, settings)
    _set_auth_cookies(response, token_pair, settings)
    return user


@router.get("/me", response_model=UserRead)
def read_me(current_user: CurrentUserDep) -> UserRead:
    return current_user


@router.post("/refresh", status_code=status.HTTP_204_NO_CONTENT)
def refresh(
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie()] = None,
) -> None:
    if refresh_token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )
    new_token_pair = auth_service.rotate_refresh_token(db, refresh_token, settings)

    _set_auth_cookies(response, new_token_pair, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie()] = None,
) -> None:
    if refresh_token is not None:
        auth_service.revoke_refresh_token(db, refresh_token)
    _clear_auth_cookies(response, settings)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(
    response: Response,
    current_user: CurrentUserDep,
    db: DbDep,
    settings: SettingsDep,
) -> None:
    auth_service.revoke_all_user_tokens(db, current_user)
    _clear_auth_cookies(response, settings)


@router.post("/google", response_model=UserRead)
def google_login(
    payload: GoogleLoginRequest,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
) -> UserRead:
    user, token_pair = auth_service.login_with_google(db, payload.id_token, settings)
    _set_auth_cookies(response, token_pair, settings)
    return user
