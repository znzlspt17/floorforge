"""어댑터 레지스트리.

모델 id → BaseAdapter 구현체 팩토리.
"""
from __future__ import annotations

from collections.abc import Callable

from app.workers.base import BaseAdapter

_REGISTRY: dict[str, Callable[[], BaseAdapter]] = {}
_INSTANCES: dict[str, BaseAdapter] = {}  # 싱글톤 캐시 — warmup() 효과 유지용


def register(model_id: str):
    def deco(factory: Callable[[], BaseAdapter]) -> Callable[[], BaseAdapter]:
        _REGISTRY[model_id] = factory
        return factory
    return deco


def get_adapter(model_id: str) -> BaseAdapter:
    if model_id not in _REGISTRY:
        raise KeyError(f"adapter not registered: {model_id}")
    if model_id not in _INSTANCES:
        _INSTANCES[model_id] = _REGISTRY[model_id]()
    return _INSTANCES[model_id]


def registered_ids() -> list[str]:
    return sorted(_REGISTRY)


# blueprint 어댑터 로드 (사이드이펙트로 register 호출)
try:
    from app.workers.adapters import blueprint  # noqa: F401
except Exception:  # noqa: BLE001
    pass
