import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "production"
    app_name: str = "AIO Chat Backend"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    debug: bool = False
    database_url: str
    
    cors_origins: Annotated[list[str], NoDecode] = []

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    google_client_id: str

    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_site_url: str = "http://localhost:3000"
    openrouter_app_title: str = "Personal Chatbot"

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = ".cache/fastembed"

    # Optional: only needed if YouTube blocks your server's IP.
    youtube_proxy_username: str = ""
    youtube_proxy_password: str = ""

    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_name: str = ""
    r2_presigned_url_ttl_seconds: int = 900

    admin_email: str | None = None
    admin_password: str | None = None
    admin_full_name: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("cors_origins JSON value must be a list")
                items = parsed
            else:
                items = raw.split(",")
        elif isinstance(value, (list, tuple)):
            items = list(value)
        else:
            raise ValueError("cors_origins must be a list or string")  # noqa: TRY004

        origins: list[str] = []
        for item in items:
            if not isinstance(item, str):
                raise ValueError("Each CORS origin must be a string")  # noqa: TRY004
            origin = item.strip().rstrip("/")
            if not origin:
                continue
            if origin == "*":
                raise ValueError(
                    "Wildcard '*' is not allowed in cors_origins when credentials are enabled"
                )
            origins.append(origin)
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
