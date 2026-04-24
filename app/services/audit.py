"""감사 로그 기록 헬퍼."""
from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import AuditLog

log = get_logger(__name__)


def record(
    session: Session,
    *,
    event: str,
    actor: str = "system",
    job_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    entry = AuditLog(
        event=event,
        actor=actor,
        request_id=request_id,
        job_id=job_id,
        run_id=run_id,
        payload=payload or {},
    )
    session.add(entry)
    session.flush()
    log.info(event, audit_id=str(entry.id), job_id=str(job_id) if job_id else None,
             run_id=str(run_id) if run_id else None, **(payload or {}))
