"""jobs 라우터.

업로드 검증 → image 레코드 → job + runs 생성 → RQ enqueue → 응답.
PATCH(pin), DELETE, GET, WS, /artifacts redirect 포함.
"""
from __future__ import annotations

import hashlib
import io
import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    status,
)
from fastapi import Path as FPath
from fastapi.responses import RedirectResponse
from PIL import Image as PILImage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import ApiKeyDep
from app.core.config import settings
from app.core.kst import now_kst
from app.core.logging import get_logger
from app.db import get_session
from app.db.models import Image, Job, Run, RunAsset
from app.schemas.job import JobCreateOut, JobOut, JobPinIn, PipelineStepOut, RunOut
from app.services import audit
from app.services.queue import get_queue
from app.storage import get_storage

router = APIRouter(tags=["jobs"])
log = get_logger(__name__)

_STEP_LABELS: dict[str, str] = {
    "pipeline_step_01_original":   "① 원본",
    "pipeline_step_02_classify":   "② 도면 분류",
    "pipeline_step_03_preprocess": "③ 이진화",
    "pipeline_step_04_walls":      "④ 벽 검출",
    "pipeline_step_05_rooms":      "⑤ 방 검출",
    "pipeline_step_06_ocr":        "⑥ OCR 치수",
}


# ───────── helpers ─────────

def _validate_image(blob: bytes, mime: str) -> tuple[int, int]:
    if len(blob) > settings.upload_max_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE: too large")
    if mime not in settings.upload_allowed_mime:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE: mime not allowed")
    try:
        # double-check via Pillow
        PILImage.open(io.BytesIO(blob)).verify()
        img = PILImage.open(io.BytesIO(blob))
        w, h = img.size
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"INVALID_IMAGE: {exc}") from exc
    long_edge = max(w, h)
    if long_edge < settings.upload_min_edge or long_edge > settings.upload_max_edge:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE: resolution out of range")
    return w, h


def _serialize_run(session: Session, run: Run) -> RunOut:
    artifact_url = None
    preprocessed_url = None
    if run.status == "done":
        glb = next((a for a in run.assets if a.kind == "mesh_glb"), None)
        if glb is not None:
            artifact_url = f"/api/artifacts/{run.id}/mesh_glb"
    pre = next((a for a in run.assets if a.kind == "input_preprocessed"), None)
    if pre is not None:
        preprocessed_url = f"/api/artifacts/{run.id}/input_preprocessed"

    steps = [
        PipelineStepOut(
            kind=a.kind,
            url=f"/api/artifacts/{run.id}/{a.kind}",
            label=_STEP_LABELS.get(a.kind, a.kind.replace("_", " ")),
        )
        for a in sorted(
            (a for a in run.assets if a.kind.startswith("pipeline_step_")),
            key=lambda a: a.kind,
        )
    ]

    out = RunOut.model_validate(run, from_attributes=True)
    out.artifact_url = artifact_url
    out.preprocessed_url = preprocessed_url
    out.pipeline_steps = steps
    return out


def _serialize_job(session: Session, job: Job) -> JobOut:
    out = JobOut.model_validate(job, from_attributes=True)
    out.runs = [_serialize_run(session, r) for r in job.runs]
    out.source_url = f"/api/images/{job.image_id}"
    return out


# ───────── routes ─────────

def _ingest_image(session: Session, blob: bytes, mime: str) -> Image:
    """sha256 dedupe 후 Image row 반환 (신규면 MinIO put)."""
    sha = hashlib.sha256(blob).hexdigest()
    existing = session.scalar(select(Image).where(Image.sha256 == sha))
    if existing is not None:
        audit.record(session, event="upload.deduped", payload={"image_id": str(existing.id)})
        return existing
    ext = (mime or "image/png").split("/")[-1]
    key = f"inputs/{sha[:2]}/{sha}.{ext}"
    size = get_storage().put_bytes(key, blob, mime or "image/png")
    audit.record(session, event="upload.stored", payload={"key": key, "bytes": size})
    # verify image dims for DB
    pil = PILImage.open(io.BytesIO(blob))
    w, h = pil.size
    img = Image(
        sha256=sha,
        storage_key=key,
        mime=mime or "image/png",
        width=w,
        height=h,
        bytes=size,
    )
    session.add(img)
    session.flush()
    audit.record(session, event="upload.registered", payload={"image_id": str(img.id)})
    return img


@router.post("/jobs", response_model=JobCreateOut, status_code=201, dependencies=[ApiKeyDep])
async def create_job(
    file: Annotated[UploadFile, File(description="도면 이미지 또는 PDF")],
    wall_height_mm: Annotated[int, Form()] = 2700,
    track_hint: Annotated[str, Form()] = "auto",  # "auto" | "cad" | "sketch"
    session: Session = Depends(get_session),
) -> JobCreateOut:
    # ── primary image/pdf
    blob = await file.read()
    mime = file.content_type or "image/png"
    audit.record(
        session,
        event="upload.received",
        payload={"filename": file.filename, "bytes": len(blob)},
    )
    if mime == "application/pdf":
        if len(blob) > settings.upload_max_bytes:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_FILE: too large")
        if mime not in settings.upload_allowed_mime:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_FILE: mime not allowed")
        width, height = 0, 0
    else:
        width, height = _validate_image(blob, mime)
    audit.record(session, event="upload.validated", payload={"width": width, "height": height})
    primary_img = _ingest_image(session, blob, mime)

    # job
    expires = now_kst() + timedelta(days=settings.retention_days)
    job = Job(image_id=primary_img.id, status="queued", expires_at=expires)
    session.add(job)
    session.flush()
    audit.record(session, event="job.created", job_id=job.id,
                 payload={"track_hint": track_hint, "wall_height_mm": wall_height_mm})

    # run — 단일 어댑터
    run = Run(
        job_id=job.id,
        model_id="blueprint",
        status="queued",
        requires_gpus=0,
        params={"wall_height_mm": wall_height_mm, "track_hint": track_hint},
    )
    session.add(run)
    session.flush()

    # enqueue
    q = get_queue("runs:blueprint")
    q.enqueue(
        "app.workers.runner.execute_run",
        kwargs={"run_id": str(run.id)},
        job_id=str(run.id),
        description=f"blueprint:{run.id}",
    )
    session.commit()
    return JobCreateOut(job_id=job.id, runs=[_serialize_run(session, run)])


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(
    pinned: bool | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    session: Session = Depends(get_session),
) -> list[JobOut]:
    stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if pinned is not None:
        stmt = stmt.where(Job.pinned == pinned)
    if status_filter:
        stmt = stmt.where(Job.status == status_filter)
    return [_serialize_job(session, j) for j in session.scalars(stmt).all()]


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, session: Session = Depends(get_session)) -> JobOut:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return _serialize_job(session, job)


@router.patch("/jobs/{job_id}", response_model=JobOut, dependencies=[ApiKeyDep])
def pin_job(job_id: uuid.UUID, body: JobPinIn, session: Session = Depends(get_session)) -> JobOut:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    job.pinned = body.pinned
    base_days = settings.pin_retention_days if body.pinned else settings.retention_days
    job.expires_at = job.created_at + timedelta(days=base_days)
    session.flush()
    audit.record(
        session,
        event="pin.set" if body.pinned else "pin.unset",
        job_id=job.id,
        payload={"expires_at": job.expires_at.isoformat()},
    )
    session.commit()
    return _serialize_job(session, job)


@router.delete("/jobs/{job_id}", status_code=204, dependencies=[ApiKeyDep])
def delete_job(job_id: uuid.UUID, session: Session = Depends(get_session)) -> None:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    storage = get_storage()
    keys: list[str] = []
    for run in job.runs:
        for asset in run.assets:
            keys.append(asset.storage_key)
    for k in keys:
        try:
            storage.delete(k)
        except Exception as exc:  # noqa: BLE001
            log.warning("storage.delete_failed", key=k, err=str(exc))
    audit.record(session, event="job.deleted", job_id=job.id, payload={"asset_count": len(keys)})
    session.delete(job)
    session.commit()


@router.get("/images/{image_id}")
def image_redirect(
    image_id: uuid.UUID = FPath(...),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    img = session.get(Image, image_id)
    if img is None:
        raise HTTPException(404, "image not found")
    url = get_storage().presign_get(img.storage_key, expires_seconds=600)
    return RedirectResponse(url=url, status_code=302)


@router.get("/artifacts/{run_id}/{kind}")
def artifact_redirect(
    run_id: uuid.UUID = FPath(...),
    kind: str = FPath(...),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    asset = session.scalar(
        select(RunAsset).where(RunAsset.run_id == run_id, RunAsset.kind == kind)
    )
    if asset is None:
        raise HTTPException(404, "asset not found")
    url = get_storage().presign_get(asset.storage_key, expires_seconds=600)
    return RedirectResponse(url=url, status_code=302)


@router.websocket("/ws/jobs/{job_id}")
async def ws_job(ws: WebSocket, job_id: uuid.UUID) -> None:
    await ws.accept()
    import asyncio
    import json as _json

    from starlette.websockets import WebSocketDisconnect

    from app.services.pubsub import subscribe
    ps = subscribe(job_id)
    try:
        await ws.send_json({"type": "hello", "job_id": str(job_id)})
    except (WebSocketDisconnect, RuntimeError):
        # 클라이언트가 즉시 연결을 끊는 경우(Strict mode 재마운트 등) 조용히 종료
        try:
            ps.close()
        except Exception:  # noqa: BLE001
            pass
        return
    try:
        while True:
            msg = ps.get_message(timeout=0.5)
            if msg and msg.get("type") == "message":
                try:
                    await ws.send_json(_json.loads(msg["data"]))
                except (WebSocketDisconnect, RuntimeError):
                    break
                except Exception:  # noqa: BLE001
                    try:
                        await ws.send_text(str(msg["data"]))
                    except Exception:  # noqa: BLE001
                        break
            await asyncio.sleep(0.05)
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            ps.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass
