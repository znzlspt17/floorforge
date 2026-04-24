"""헬스/메트릭."""
from __future__ import annotations

import redis
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.kst import now_kst
from app.db import get_session

router = APIRouter(tags=["health"])


@router.get("/health")
def health(session: Session = Depends(get_session)) -> dict:
    components: dict[str, str] = {}

    try:
        session.execute(text("SELECT 1"))
        components["postgres"] = "ok"
    except Exception as exc:  # noqa: BLE001
        components["postgres"] = f"fail: {exc.__class__.__name__}"

    try:
        r = redis.from_url(settings.redis_url, socket_timeout=2)
        r.ping()
        components["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        components["redis"] = f"fail: {exc.__class__.__name__}"

    workers: dict[str, dict] = {}
    gpus: dict[str, int] = {}
    try:
        r = redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2)
        for key in r.scan_iter(match="rq:worker:*"):
            data = r.hgetall(key)
            worker_id = key.split(":", 2)[2]
            workers[worker_id] = {
                "queues": data.get("queues", ""),
                "state": data.get("state", ""),
                "hostname": data.get("hostname", ""),
                "last_heartbeat": data.get("last_heartbeat", ""),
            }
        # GPU 실시간 사용량 (gpu_sampler가 SET 해둔 값)
        for key in r.scan_iter(match="gpu:used_mb:*"):
            idx = key.split(":")[-1]
            val = r.get(key)
            if val is not None:
                gpus[idx] = int(val)
    except Exception:
        pass

    return {
        "status": "ok" if all(v == "ok" for v in components.values()) else "degraded",
        "ts": now_kst().isoformat(timespec="seconds"),
        "components": components,
        "workers": workers,
        "gpu_used_mb": gpus,
    }
