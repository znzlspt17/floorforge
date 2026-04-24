"""audit_log 테이블 (§9.9.6)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models._mixins import created_at, uuid_pk
from app.db.session import Base


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = uuid_pk()
    event: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # upload.received | upload.validated | upload.stored | upload.registered |
    # job.created | run.started | run.finished | run.failed |
    # pin.set | pin.unset | job.deleted | retention.expired
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    request_id: Mapped[str | None] = mapped_column(String(64), index=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = created_at()
