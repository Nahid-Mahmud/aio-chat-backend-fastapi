import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.ai_models import MAX_SOURCES_PER_QUESTION, MAX_TEXT_PART_CHARS
from app.schemas.chat import ReasoningConfig

SourceStatus = Literal["pending", "processing", "ready", "failed"]
SourceType = Literal["youtube", "pdf"]


class NotebookCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)


class NotebookUpdate(NotebookCreate):
    """Renaming needs the same single field as creating."""


class NotebookRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class SourceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    url: str = Field(min_length=1, max_length=500)


class SourceUpdate(BaseModel):
    is_selected: bool


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    notebook_id: uuid.UUID
    source_type: SourceType
    video_id: str | None
    url: str | None
    file_size: int | None
    page_count: int | None
    title: str
    language_code: str | None
    status: SourceStatus
    error_message: str | None
    is_selected: bool
    created_at: datetime
    updated_at: datetime


class SourceUrlRead(BaseModel):
    url: str
    title: str
    page_count: int | None


class NotebookChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_TEXT_PART_CHARS)


class NotebookChatRequest(BaseModel):
    model: str
    source_ids: list[uuid.UUID] = Field(
        min_length=1, max_length=MAX_SOURCES_PER_QUESTION
    )
    messages: list[NotebookChatMessage] = Field(min_length=1, max_length=200)
    reasoning: ReasoningConfig | None = None

    @model_validator(mode="after")
    def last_message_must_be_a_question(self) -> "NotebookChatRequest":
        last = self.messages[-1]
        if last.role != "user" or not last.content.strip():
            raise ValueError("The last message must be a non-empty user message.")
        return self
