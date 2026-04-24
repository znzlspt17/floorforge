"""job/run 스키마."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from app.core.kst import to_kst

JobStatus = Literal["queued", "running", "done", "failed", "partial"]
RunStatus = Literal["queued", "running", "done", "failed"]


# pydantic v2: datetime 필드에 공통 KST 직렬화기를 Annotated 타입으로 주입
KstDateTime = Annotated[
    datetime,
    PlainSerializer(
        lambda d: to_kst(d).isoformat(timespec="seconds"),
        return_type=str,
        when_used="json",
    ),
]


class _KstModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RunOut(_KstModel):
    id: uuid.UUID
    model_id: str
    status: RunStatus
    requires_gpus: int
    started_at: KstDateTime | None = None
    finished_at: KstDateTime | None = None
    elapsed_ms: int | None = None
    vram_peak_mb: int | None = None
    metrics: dict = Field(default_factory=dict)
    params: dict = Field(default_factory=dict)
    error: str | None = None
    artifact_url: str | None = None
    preprocessed_url: str | None = None
    pipeline_steps: list["PipelineStepOut"] = Field(default_factory=list)


class PipelineStepOut(BaseModel):
    kind: str
    url: str
    label: str


class JobOut(_KstModel):
    id: uuid.UUID
    image_id: uuid.UUID
    status: JobStatus
    pinned: bool
    expires_at: KstDateTime
    created_at: KstDateTime
    updated_at: KstDateTime
    runs: list[RunOut] = Field(default_factory=list)
    source_url: str | None = None


class JobCreateOut(_KstModel):
    job_id: uuid.UUID
    runs: list[RunOut]


class JobPinIn(BaseModel):
    pinned: bool
