"""RQ-callable 실행자.

파이프라인:
  1) DB에서 Run 로드 → status=running
  2) GPU 슬롯 획득 (requires_gpus>0일 때만)
  3) 이미지 MinIO에서 로컬 임시경로로 다운로드
  4) adapter.run() 호출
  5) artifact 업로드 → RunAsset 생성
  6) metrics/finished_at 기록 → status=done
  7) 실패 시 status=failed + error
  8) 공통: GPU 슬롯 해제, Job.status 롤업, 이벤트 publish
"""
from __future__ import annotations

import tempfile
import time
import traceback
import uuid
from pathlib import Path

from app.core.kst import now_kst
from app.core.logging import configure_logging, get_logger
from app.db import SessionLocal
from app.db.models import Job, Run, RunAsset
from app.services import audit
from app.services.pubsub import publish_event
from app.storage import get_storage
from app.workers.adapters import get_adapter

log = get_logger(__name__)

# work-horse(fork된 자식 프로세스)당 한 번만 로그 설정.
# prewarm --initializer 없는 워커(floorplan 등)도 첫 job 실행 시 파일 핸들러 생성.
_logging_configured = False


def _ensure_logging() -> None:
    global _logging_configured  # noqa: PLW0603
    if not _logging_configured:
        configure_logging()
        _logging_configured = True


def _rollup_job_status(session, job: Job) -> None:
    statuses = {r.status for r in job.runs}
    if statuses <= {"done"}:
        job.status = "done"
    elif statuses <= {"failed"}:
        job.status = "failed"
    elif "done" in statuses and "failed" in statuses and not (statuses - {"done", "failed"}):
        job.status = "partial"
    elif "running" in statuses:
        job.status = "running"
    else:
        job.status = "queued"


def execute_run(run_id: str) -> dict:
    _ensure_logging()
    rid = uuid.UUID(run_id)
    bound = log.bind(run_id=run_id)
    storage = get_storage()

    with SessionLocal() as session:
        run = session.get(Run, rid)
        if run is None:
            bound.error("run.not_found")
            return {"status": "error", "reason": "not_found"}

        run.status = "running"
        run.started_at = now_kst()
        session.flush()
        audit.record(session, event="run.started", job_id=run.job_id, run_id=run.id,
                     payload={"model_id": run.model_id})
        session.commit()
        publish_event(run.job_id, {"type": "run.started", "run_id": str(run.id),
                                   "model_id": run.model_id})

        image = run.job.image
        image_key = image.storage_key
        model_id = run.model_id
        run_params: dict = dict(run.params or {})

    # 추가 이미지 기능은 blueprint 어댑터에서 미사용 (Job 모델에 extra_image_ids 없음)
    extra_keys: list[str] = []

    # 어댑터 로드
    adapter = get_adapter(model_id)

    try:
        with tempfile.TemporaryDirectory(prefix=f"run-{rid}-") as tmp:
            work_dir = Path(tmp)
            # 입력 이미지 다운로드
            img_local = work_dir / "input"
            img_local.write_bytes(storage.get_bytes(image_key))

            extra_locals: list[Path] = []

            bound.info("adapter.warmup", name=adapter.name)
            adapter.warmup()

            t0 = time.monotonic()
            result = adapter.run({
                "image_path": img_local,
                "params": run_params,
                "work_dir": work_dir,
                "run_id": str(rid),
                "logger": bound,
                "extra_image_paths": extra_locals,
            })
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            # 어댑터가 남긴 전처리 이미지 자동 회수(있을 때만).
            # 대부분 어댑터는 `prepped.png`를 쓰고, VGGT는 멀티뷰로 `view_00.png`을 쓴다.
            artifacts = list(result["artifacts"])
            existing_kinds = {a["kind"] for a in artifacts}
            existing_names = {Path(a["local_path"]).name for a in artifacts}
            if "input_preprocessed" not in existing_kinds:
                for name in ("prepped.png", "view_00.png"):
                    cand = work_dir / name
                    if cand.exists() and cand.name not in existing_names:
                        artifacts.append({
                            "kind": "input_preprocessed",
                            "local_path": cand,
                            "mime": "image/png",
                        })
                        break

            # mesh_glb → thumbnail 자동 생성 (pyrender 사용 가능 시)
            if "thumbnail" not in existing_kinds:
                glb_art = next((a for a in artifacts if a["kind"] == "mesh_glb"), None)
                if glb_art is not None:
                    try:
                        from app.workers.postprocess import thumbnail as thumb_mod
                        thumb_path = work_dir / "preview.webp"
                        if thumb_mod.render(Path(glb_art["local_path"]), thumb_path):
                            artifacts.append({
                                "kind": "thumbnail",
                                "local_path": thumb_path,
                                "mime": "image/webp",
                            })
                    except (ImportError, ModuleNotFoundError):
                        pass  # postprocess 모듈 없으면 썸네일 생략

            # artifact 업로드
            uploaded: list[tuple[str, str, str, int]] = []  # kind, key, mime, size
            for art in artifacts:
                key = f"runs/{rid}/{art['local_path'].name}"
                size = storage.put_file(key, art["local_path"], art["mime"])
                uploaded.append((art["kind"], key, art["mime"], size))

            metrics = dict(result.get("metrics", {}))
            metrics.setdefault("elapsed_ms", elapsed_ms)

        with SessionLocal() as session:
            run = session.get(Run, rid)
            if run is None:
                return {"status": "error"}
            run.status = "done"
            run.finished_at = now_kst()
            run.elapsed_ms = metrics.get("elapsed_ms")
            run.vram_peak_mb = metrics.get("vram_peak_mb")
            run.metrics = metrics
            for kind, key, mime, size in uploaded:
                session.add(RunAsset(run_id=run.id, kind=kind, storage_key=key,
                                     mime=mime, bytes=size))
            _rollup_job_status(session, run.job)
            audit.record(session, event="run.succeeded", job_id=run.job_id, run_id=run.id,
                         payload={"artifacts": len(uploaded), **metrics})
            session.commit()
            publish_event(run.job_id, {"type": "run.done", "run_id": str(run.id),
                                       "metrics": metrics})
        return {"status": "done", "run_id": run_id, "metrics": metrics}

    except Exception as exc:  # noqa: BLE001
        bound.error("run.failed", error=str(exc), traceback=traceback.format_exc())
        _fail(rid, str(exc), tb=traceback.format_exc())
        return {"status": "failed", "reason": str(exc)}


def _fail(run_id: uuid.UUID, error: str, tb: str | None = None) -> None:
    with SessionLocal() as session:
        run = session.get(Run, run_id)
        if run is None:
            return
        run.status = "failed"
        run.finished_at = now_kst()
        run.error = error
        if tb:
            run.logs_tail = tb[-4000:]
        _rollup_job_status(session, run.job)
        audit.record(session, event="run.failed", job_id=run.job_id, run_id=run.id,
                     payload={"error": error})
        session.commit()
        publish_event(run.job_id, {"type": "run.failed", "run_id": str(run.id),
                                   "error": error})


def handle_run_failure(job, connection, exc_type, exc_value, tb) -> None:  # noqa: ARG001
    """RQ `on_failure` 콜백.

    work-horse 가 SIGSEGV 등으로 죽어 `execute_run` 내부 `try/except` 가
    실행되지 못한 경우에도 Run 을 failed 로 전이시킨다. 정상 예외 흐름에서는
    이미 `_fail` 이 호출되었으므로 상태가 이미 failed 면 no-op.
    """
    try:
        run_id_str = (job.kwargs or {}).get("run_id") or job.id
        rid = uuid.UUID(str(run_id_str))
    except Exception:  # noqa: BLE001
        return
    try:
        with SessionLocal() as session:
            run = session.get(Run, rid)
            if run is None or run.status in {"done", "failed"}:
                return
    except Exception:  # noqa: BLE001
        pass
    err_name = getattr(exc_type, "__name__", "") if exc_type else ""
    err_msg = str(exc_value) if exc_value else ""
    summary = f"work-horse terminated: {err_name} {err_msg}".strip() or "work-horse terminated"
    _fail(rid, summary, tb=(err_msg if isinstance(tb, str) else None))
