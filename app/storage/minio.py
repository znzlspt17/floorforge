"""MinIO 어댑터 — put/get/presign/delete + 로깅."""
from __future__ import annotations

import io
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from minio import Minio

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)


class MinioStorage:
    def __init__(self) -> None:
        endpoint = urlparse(settings.minio_endpoint)
        self._client = Minio(
            endpoint.netloc or endpoint.path,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=endpoint.scheme == "https",
        )
        self._public = Minio(
            urlparse(settings.minio_public_endpoint).netloc,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=urlparse(settings.minio_public_endpoint).scheme == "https",
        )
        self._bucket = settings.minio_bucket
        self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        if not self._client.bucket_exists(self._bucket):
            self._client.make_bucket(self._bucket)
            log.info("storage.bucket_created", bucket=self._bucket)

    def put_bytes(self, key: str, data: bytes, mime: str) -> int:
        self._client.put_object(
            self._bucket,
            key,
            io.BytesIO(data),
            length=len(data),
            content_type=mime,
        )
        log.info("storage.put", key=key, bytes=len(data), mime=mime)
        return len(data)

    def put_file(self, key: str, path: str | Path, mime: str) -> int:
        result = self._client.fput_object(self._bucket, key, str(path), content_type=mime)
        size = self._client.stat_object(self._bucket, key).size
        log.info("storage.put_file", key=key, etag=result.etag, bytes=size)
        return size or 0

    def get_bytes(self, key: str) -> bytes:
        resp = self._client.get_object(self._bucket, key)
        try:
            data = resp.read()
        finally:
            resp.close()
            resp.release_conn()
        log.debug("storage.get", key=key, bytes=len(data))
        return data

    def delete(self, key: str) -> None:
        self._client.remove_object(self._bucket, key)
        log.info("storage.delete", key=key)

    def presign_get(self, key: str, expires_seconds: int = 600) -> str:
        url = self._public.presigned_get_object(
            self._bucket, key, expires=timedelta(seconds=expires_seconds)
        )
        log.debug("storage.presign", key=key, ttl=expires_seconds)
        return url


@lru_cache
def get_storage() -> MinioStorage:
    return MinioStorage()
