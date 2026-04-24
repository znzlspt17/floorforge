"""Redis pub/sub로 Job 이벤트 방송."""
from __future__ import annotations

import json
import uuid
from functools import lru_cache

import redis

from app.core.config import settings
from app.core.kst import kst_isoformat, now_kst
from app.core.logging import get_logger

log = get_logger(__name__)


@lru_cache
def _client() -> redis.Redis:
    return redis.from_url(settings.redis_url, decode_responses=True)


def _channel(job_id: uuid.UUID | str) -> str:
    return f"job:{job_id}"


def publish_event(job_id: uuid.UUID | str, event: dict) -> int:
    payload = {"ts": kst_isoformat(now_kst()), **event}
    try:
        return int(_client().publish(_channel(job_id), json.dumps(payload)))
    except Exception as exc:  # noqa: BLE001
        log.warning("pubsub.publish_failed", job_id=str(job_id), err=str(exc), exc_info=True)
        return 0


def subscribe(job_id: uuid.UUID | str) -> redis.client.PubSub:
    ps = _client().pubsub(ignore_subscribe_messages=True)
    ps.subscribe(_channel(job_id))
    return ps
