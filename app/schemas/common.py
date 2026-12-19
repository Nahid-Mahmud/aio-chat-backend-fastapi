from typing import Any

from pydantic import BaseModel


class MessageResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str


class RootResponse(BaseModel):
    success: bool = True
    status_code: int = 200
    data: dict[str, Any] = {}
    meta_data: dict[str, Any] | None = None
