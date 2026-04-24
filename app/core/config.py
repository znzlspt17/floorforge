"""환경 설정 (pydantic-settings)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # runtime
    log_level: str = "INFO"
    tz: str = "Asia/Seoul"

    # db
    postgres_dsn: str = "postgresql+psycopg://postgres:postgres@localhost:5432/floorforge"

    # redis / queue
    redis_url: str = "redis://redis:6379/0"
    rq_queue_name: str = "runs"

    # storage
    minio_endpoint: str = "http://minio:9000"
    minio_public_endpoint: str = "http://localhost:9000"
    minio_access_key: str = "CHANGE_ME"
    minio_secret_key: str = "CHANGE_ME"
    minio_bucket: str = "floorforge"

    # api
    api_key: str = "CHANGE_ME_AT_LEAST_32_CHARS_LONG_PLEASE"
    frontend_origin: str = "http://localhost:3000"

    # retention
    retention_days: int = 30
    pin_retention_days: int = 60
    audit_retention_days: int = 90

    # uploads
    upload_max_bytes: int = 100 * 1024 * 1024
    upload_min_edge: int = 256
    upload_max_edge: int = 8192
    upload_allowed_mime: tuple[str, ...] = Field(
        default=("image/png", "image/jpeg", "image/webp", "application/pdf")
    )

    # storage paths
    checkpoints_dir: str = "/data/checkpoints"

    # logging (file sink — 도커 볼륨 /app/logs 매핑됨)
    log_dir: str = "/app/logs"
    log_file: str = "gateway.log"
    log_file_max_bytes: int = 20 * 1024 * 1024  # 20 MB
    log_file_backup_count: int = 5

    # blueprint 전용 파라미터
    wall_height_default_mm: int = 2700


@lru_cache
def _build() -> Settings:
    return Settings()


settings: Settings = _build()
