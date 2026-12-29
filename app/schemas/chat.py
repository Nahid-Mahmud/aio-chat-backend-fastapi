import re
import uuid
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.core.ai_models import (
    ALLOWED_REASONING_EFFORTS,
    MAX_FILENAME_CHARS,
    MAX_IMAGE_DATA_URL_CHARS,
    MAX_IMAGES_PER_MESSAGE,
    MAX_PDF_DATA_URL_CHARS,
    MAX_PDFS_PER_MESSAGE,
    MAX_TEXT_PART_CHARS,
    MAX_TOTAL_ATTACHMENT_CHARS_IN_REQUEST,
    MAX_TOTAL_IMAGES_IN_REQUEST,
    MAX_TOTAL_PDFS_IN_REQUEST,
)

DATA_IMAGE_URL_RE = re.compile(
    r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$"
)
DATA_PDF_URL_RE = re.compile(r"^data:application/pdf;base64,[A-Za-z0-9+/=]+$")


class TextContentPart(BaseModel):
    type: Literal["text"]
    text: str = Field(max_length=MAX_TEXT_PART_CHARS)


class ImageUrlObject(BaseModel):
    url: str = Field(max_length=MAX_IMAGE_DATA_URL_CHARS)

    @field_validator("url")
    @classmethod
    def validate_data_url(cls, value: str) -> str:
        if not DATA_IMAGE_URL_RE.match(value):
            raise ValueError(
                "Image URL must match the supported base64 data URL syntax (PNG, JPEG, WebP, or GIF)."
            )
        return value


class ImageContentPart(BaseModel):
    type: Literal["image_url"]
    image_url: ImageUrlObject


class FileObject(BaseModel):
    filename: str = Field(min_length=1, max_length=MAX_FILENAME_CHARS)
    file_data: str = Field(max_length=MAX_PDF_DATA_URL_CHARS)

    @field_validator("filename")
    @classmethod
    def strip_filename(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("PDF filename must be a non-empty string.")
        if len(stripped) > MAX_FILENAME_CHARS:
            raise ValueError(
                f"PDF filename must be at most {MAX_FILENAME_CHARS} characters."
            )
        return stripped

    @field_validator("file_data")
    @classmethod
    def validate_pdf_data_url(cls, value: str) -> str:
        if not DATA_PDF_URL_RE.match(value):
            raise ValueError("PDF file_data must match the base64 PDF data URL syntax.")
        return value


class FileContentPart(BaseModel):
    type: Literal["file"]
    file: FileObject


ChatContentPart = Annotated[
    TextContentPart | ImageContentPart | FileContentPart,
    Field(discriminator="type"),
]


class ReasoningConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool | None = None
    effort: str | None = None
    max_tokens: int | None = None

    def to_openrouter_dict(self) -> dict[str, bool | str | int]:
        if self.enabled is not None:
            return {"enabled": self.enabled}
        if self.effort in ALLOWED_REASONING_EFFORTS:
            return {"effort": self.effort}
        if self.max_tokens is not None and self.max_tokens > 0:
            return {"max_tokens": self.max_tokens}
        return {"enabled": False}


class ChatMessage(BaseModel):
    role: Literal["assistant", "user", "system"]
    content: str | list[ChatContentPart]

    @model_validator(mode="after")
    def validate_content_shape(self) -> "ChatMessage":
        if isinstance(self.content, str):
            if len(self.content) > MAX_TEXT_PART_CHARS:
                raise ValueError("Message content exceeds maximum length.")
            return self

        if self.role != "user" or len(self.content) == 0:
            raise ValueError(
                "Multipart content is only allowed for non-empty user messages."
            )
        return self


class PayloadTooLargeError(ValueError):
    """Raised when total attachment payload exceeds the budget (HTTP 413)."""


MAX_TITLE_INPUT_CHARS = 2_000
MAX_TITLE_OUTPUT_CHARS = 60


class ChatTitleRequest(BaseModel):
    model: str
    user_message: str = Field(max_length=MAX_TITLE_INPUT_CHARS)
    assistant_message: str = Field(default="", max_length=MAX_TITLE_INPUT_CHARS)
    attachment_names: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_has_input(self) -> "ChatTitleRequest":
        if (
            not self.user_message.strip()
            and not self.assistant_message.strip()
            and not any(name.strip() for name in self.attachment_names)
        ):
            raise ValueError(
                "Provide message text or attachment names to generate a title."
            )
        return self


class ChatTitleResponse(BaseModel):
    title: str


class ChatCompletionRequest(BaseModel):
    model: str
    messages: list[ChatMessage] = Field(min_length=1)
    reasoning: ReasoningConfig | None = None
    context_id: uuid.UUID | None = None

    def check_attachment_budgets(self) -> None:
        total_images = 0
        total_pdfs = 0
        total_media_chars = 0

        for message in self.messages:
            if isinstance(message.content, str):
                continue

            msg_images = 0
            msg_pdfs = 0
            for part in message.content:
                if isinstance(part, ImageContentPart):
                    msg_images += 1
                    total_images += 1
                    total_media_chars += len(part.image_url.url)
                    if msg_images > MAX_IMAGES_PER_MESSAGE:
                        raise ValueError(
                            f"At most {MAX_IMAGES_PER_MESSAGE} images are allowed per message."
                        )
                    if total_images > MAX_TOTAL_IMAGES_IN_REQUEST:
                        raise ValueError("Too many images in request.")
                elif isinstance(part, FileContentPart):
                    msg_pdfs += 1
                    total_pdfs += 1
                    total_media_chars += len(part.file.file_data)
                    if msg_pdfs > MAX_PDFS_PER_MESSAGE:
                        raise ValueError(
                            f"At most {MAX_PDFS_PER_MESSAGE} PDF is allowed per message."
                        )
                    if total_pdfs > MAX_TOTAL_PDFS_IN_REQUEST:
                        raise ValueError("At most 1 PDF is allowed per request.")

                if total_media_chars > MAX_TOTAL_ATTACHMENT_CHARS_IN_REQUEST:
                    raise PayloadTooLargeError(
                        "Total attachment payload exceeds limit."
                    )
