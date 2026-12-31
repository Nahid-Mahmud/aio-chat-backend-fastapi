from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import Settings


class StorageError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _require_r2_settings(settings: Settings) -> None:
    if not all(
        [
            settings.r2_account_id,
            settings.r2_access_key_id,
            settings.r2_secret_access_key,
            settings.r2_bucket_name,
        ]
    ):
        raise StorageError("Object storage (R2) is not configured on the server.")


@lru_cache(maxsize=1)
def _build_client(endpoint_url: str, access_key: str, secret_key: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def get_client(settings: Settings):
    _require_r2_settings(settings)
    endpoint = f"https://{settings.r2_account_id}.r2.cloudflarestorage.com"
    return _build_client(
        endpoint,
        settings.r2_access_key_id,
        settings.r2_secret_access_key,
    )


def build_object_key(notebook_id: str, source_id: str, extension: str) -> str:
    return f"notebooks/{notebook_id}/{source_id}.{extension}"


def upload_object(
    settings: Settings, key: str, data: bytes, content_type: str
) -> None:
    client = get_client(settings)
    client.put_object(
        Bucket=settings.r2_bucket_name,
        Key=key,
        Body=data,
        ContentType=content_type,
    )


def download_object(settings: Settings, key: str) -> bytes:
    client = get_client(settings)
    try:
        response = client.get_object(Bucket=settings.r2_bucket_name, Key=key)
        return response["Body"].read()
    except ClientError as exc:
        raise StorageError("Could not read file from storage.") from exc


def delete_object(settings: Settings, key: str) -> None:
    client = get_client(settings)
    client.delete_object(Bucket=settings.r2_bucket_name, Key=key)


def create_presigned_get_url(
    settings: Settings, key: str, content_type: str | None = None
) -> str:
    client = get_client(settings)
    params = {"Bucket": settings.r2_bucket_name, "Key": key}
    if content_type:
        params["ResponseContentType"] = content_type
    return client.generate_presigned_url(
        "get_object",
        Params=params,
        ExpiresIn=settings.r2_presigned_url_ttl_seconds,
    )
