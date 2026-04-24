"""RQ 큐 헬퍼.

모델별 전용 큐 (`runs:<model_id>`)를 사용하여 각 GPU 워커가 자기 모델 작업만
픽업하도록 라우팅한다. `get_queue()`는 기본 `runs` 큐(하위호환/테스트용).
"""
from __future__ import annotations

from functools import lru_cache

import redis
from rq import Queue

from app.core.config import settings


@lru_cache
def _conn() -> redis.Redis:
    return redis.from_url(settings.redis_url)


@lru_cache
def get_queue(name: str | None = None) -> Queue:
    return Queue(
        name or settings.rq_queue_name,
        connection=_conn(),
        default_timeout=60 * 60,
        result_ttl=3600,
        failure_ttl=86400,
    )


def queue_for_model(model_id: str) -> Queue:
    """해당 모델 전용 큐를 반환. 워커는 `rq worker runs:<model_id>`로 구독."""
    return get_queue(f"{settings.rq_queue_name}:{model_id}")
