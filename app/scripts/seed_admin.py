import argparse
import getpass
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.auth import AuthIdentity, User
from app.services.auth_service import normalize_email

MIN_PASSWORD_LENGTH = 8


def seed_admin(
    db: Session,
    email: str,
    password: str | None = None,
    full_name: str | None = None,
) -> tuple[User, bool]:
    """Create an admin user or promote an existing user idempotently.

    Returns (user, created).
    """
    normalized_email = normalize_email(email)
    user = db.scalar(select(User).where(User.email == normalized_email))

    if user is not None:
        if password is not None and len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
            )

        user.role = "admin"
        user.is_active = True
        user.email_verified = True
        if full_name is not None:
            user.full_name = full_name

        if password is not None:
            password_hash = hash_password(password)
            identity = db.scalar(
                select(AuthIdentity).where(
                    AuthIdentity.provider == "email",
                    AuthIdentity.provider_user_id == normalized_email,
                )
            )
            if identity is not None:
                identity.password_hash = password_hash
            else:
                db.add(
                    AuthIdentity(
                        user_id=user.id,
                        provider="email",
                        provider_user_id=normalized_email,
                        password_hash=password_hash,
                    )
                )

        db.commit()
        db.refresh(user)
        return user, False

    if password is None or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")

    user = User(
        email=normalized_email,
        full_name=full_name,
        role="admin",
        email_verified=True,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        AuthIdentity(
            user_id=user.id,
            provider="email",
            provider_user_id=normalized_email,
            password_hash=hash_password(password),
        )
    )
    db.commit()
    db.refresh(user)
    return user, True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a new admin user or promote an existing user to admin."
    )
    parser.add_argument(
        "--email",
        default=None,
        help="Admin email address (defaults to ADMIN_EMAIL from env)",
    )
    parser.add_argument(
        "--password",
        default=None,
        help=(
            "Password (defaults to ADMIN_PASSWORD from env; prompted interactively "
            "when creating a new user if omitted)"
        ),
    )
    parser.add_argument(
        "--full-name",
        default=None,
        help="Optional display name (defaults to ADMIN_FULL_NAME from env)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    raw_email = args.email or settings.admin_email
    if not raw_email or not raw_email.strip():
        print(
            "error: email is required via --email or ADMIN_EMAIL in env",
            file=sys.stderr,
        )
        return 1

    normalized_email = normalize_email(raw_email)
    password = args.password if args.password is not None else (settings.admin_password or None)
    full_name = args.full_name if args.full_name is not None else (settings.admin_full_name or None)

    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == normalized_email))
        if existing is None and password is None:
            password = getpass.getpass("Admin password: ")

        try:
            user, created = seed_admin(
                db,
                email=normalized_email,
                password=password,
                full_name=full_name,
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    action = "created" if created else "promoted"
    print(f"{action} admin: {user.email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
