"""storage 패키지 — MinIO 어댑터."""
from app.storage.minio import MinioStorage, get_storage

__all__ = ["MinioStorage", "get_storage"]
