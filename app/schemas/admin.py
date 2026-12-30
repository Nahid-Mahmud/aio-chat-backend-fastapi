import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

UserRole = Literal["user", "admin"]

FEATURE_FLAG_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


class AdminUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str | None
    avatar_url: str | None
    email_verified: bool
    is_active: bool
    role: UserRole
    created_at: datetime
    updated_at: datetime


class AdminUserListResponse(BaseModel):
    items: list[AdminUserRead]
    total: int
    page: int
    page_size: int


class AdminUserUpdate(BaseModel):
    is_active: bool | None = None
    role: UserRole | None = None


class FeatureFlagCreate(BaseModel):
    key: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    enabled: bool = False

    @field_validator("key", mode="before")
    @classmethod
    def normalize_and_validate_key(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Flag key must be a string")
        normalized = value.strip().lower()
        if not FEATURE_FLAG_KEY_PATTERN.fullmatch(normalized):
            raise ValueError(
                "Flag key must be 2-64 chars, start with a letter or digit, "
                "and contain only lowercase letters, digits, hyphens, or underscores"
            )
        return normalized


class FeatureFlagUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None


class FeatureFlagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    name: str
    description: str | None
    enabled: bool
    created_at: datetime
    updated_at: datetime
