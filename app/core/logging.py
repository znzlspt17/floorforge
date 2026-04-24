"""structlog 설정 — JSON, KST 시각, 시크릿 마스킹, 파일 회전."""
from __future__ import annotations

import logging
import logging.handlers
import os
import re
import sys
from typing import Any

import structlog

from app.core.config import settings
from app.core.kst import now_kst

_SECRET_PATTERN = re.compile(r"(password|secret|token|api_?key)", re.IGNORECASE)


def _mask_secrets(_, __, event_dict: dict[str, Any]) -> dict[str, Any]:
    for key in list(event_dict.keys()):
        if _SECRET_PATTERN.search(key):
            event_dict[key] = "***"
    return event_dict


def _add_kst_timestamp(_, __, event_dict: dict[str, Any]) -> dict[str, Any]:
    event_dict["ts"] = now_kst().isoformat(timespec="milliseconds")
    return event_dict


def _make_file_handler() -> logging.Handler | None:
    try:
        os.makedirs(settings.log_dir, exist_ok=True)
        path = os.path.join(settings.log_dir, settings.log_file)
        handler = logging.handlers.RotatingFileHandler(
            path,
            maxBytes=settings.log_file_max_bytes,
            backupCount=settings.log_file_backup_count,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(message)s"))
        return handler
    except Exception:  # noqa: BLE001
        return None


def configure_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)
    # 중복 추가 방지 (reload 대비)
    for h in list(root.handlers):
        root.removeHandler(h)

    stdout_handler = logging.StreamHandler(stream=sys.stdout)
    stdout_handler.setFormatter(logging.Formatter("%(message)s"))
    root.addHandler(stdout_handler)

    file_handler = _make_file_handler()
    if file_handler is not None:
        root.addHandler(file_handler)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            _add_kst_timestamp,
            _mask_secrets,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
