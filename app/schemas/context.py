import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ContextCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10000)


class ContextUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=10000)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "ContextUpdate":
        if self.title is None and self.content is None:
            raise ValueError("At least one of 'title' or 'content' must be provided")
        return self


class ContextRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    content: str
    created_at: datetime
    updated_at: datetime
