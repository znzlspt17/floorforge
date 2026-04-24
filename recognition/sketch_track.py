"""sketch_track — 손그림 도면 트랙 (v2 구현 예정).

MVP: CAD 트랙으로 폴백. CubiCasa5K 파인튜닝은 blueprint3d-plan.md §3-4 참조.
"""
from __future__ import annotations

import cv2
import numpy as np

from recognition.cad_track import cad_track
from recognition.graph import FloorPlanGraph


def sketch_track(binary: np.ndarray, image_shape: tuple[int, int],
                 scale: float = 1.0) -> FloorPlanGraph:
    """손그림 도면 인식.

    MVP에서는 CAD 트랙으로 처리하고 track_used만 "sketch"로 표시.
    v2에서 CubiCasa5K 세그멘테이션 모델로 교체 예정.
    """
    graph = cad_track(binary, image_shape, scale=scale)
    graph.track_used = "sketch"
    graph.add_warning("sketch_track_fallback_to_cad")
    return graph
