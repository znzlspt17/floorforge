"""classify_drawing() — 도면을 CAD / 손그림으로 자동 분류.

4개 신호의 가중 합산으로 CAD score(0~1)를 계산하고,
0.65 이상이면 "cad", 미만이면 "sketch"로 판정한다.

blueprint3d-plan.md §3-0 기반 구현.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np


@dataclass
class DrawingClassification:
    track: Literal["cad", "sketch"]
    confidence: float           # 0~1, 1이 확신
    signals: dict[str, float]   # 각 신호 점수 (디버그용)


# ── 신호 함수들 ────────────────────────────────────────────────────────────────

def _line_straightness_score(gray: np.ndarray) -> float:
    """HoughLinesP 선분들의 수직 편차가 작을수록 높은 점수(CAD)."""
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=40,
                             minLineLength=30, maxLineGap=5)
    if lines is None or len(lines) < 5:
        return 0.5  # 정보 부족 → 중립

    deviations: list[float] = []
    for line in lines:
        x1, y1, x2, y2 = line[0]
        length = max(np.hypot(x2 - x1, y2 - y1), 1)
        # 선분 위에서 픽셀을 샘플링해 수직 편차를 측정
        steps = max(int(length / 5), 2)
        xs = np.linspace(x1, x2, steps).astype(int)
        ys = np.linspace(y1, y2, steps).astype(int)
        xs = np.clip(xs, 0, gray.shape[1] - 1)
        ys = np.clip(ys, 0, gray.shape[0] - 1)
        intensities = gray[ys, xs].astype(float)
        deviations.append(float(np.std(intensities)))

    mean_dev = float(np.mean(deviations))
    # 편차가 0에 가까울수록 직선 → score 높음
    score = max(0.0, 1.0 - mean_dev / 128.0)
    return float(np.clip(score, 0, 1))


def _stroke_width_variance(gray: np.ndarray) -> float:
    """선 두께의 분산이 작을수록 CAD(균일). 반환: variance 비율(낮을수록 CAD)."""
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    dist = cv2.distanceTransform(binary, cv2.DIST_L2, 5)
    # 선 위 픽셀(dist > 0)의 두께 분포
    stroke_px = dist[dist > 0.5]
    if len(stroke_px) < 50:
        return 0.3  # 중립
    cv_val = float(np.std(stroke_px) / (np.mean(stroke_px) + 1e-6))
    return float(np.clip(cv_val, 0, 1))


def _edge_sharpness(gray: np.ndarray) -> float:
    """Laplacian 분산으로 엣지 선명도 측정 (>500이면 선명한 CAD)."""
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    return float(lap.var())


def _text_regularity_score(gray: np.ndarray) -> float:
    """PaddleOCR 없이 간단하게 추정: 흰 직사각형 영역 비율."""
    # 텍스트 영역: 작은 컨투어 중 종횡비가 텍스트스러운 것
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    text_like = 0
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if 5 < w < 200 and 5 < h < 50 and 0.1 < h / (w + 1e-6) < 2.0:
            text_like += 1
    total = max(len(contours), 1)
    ratio = text_like / total
    # CAD 도면은 텍스트 박스가 수평 정렬 → ratio 높음
    return float(np.clip(ratio * 2, 0, 1))


# ── 메인 함수 ─────────────────────────────────────────────────────────────────

_WEIGHTS = {
    "straightness":      0.35,
    "stroke_uniformity": 0.30,
    "sharpness":         0.20,
    "text_regularity":   0.15,
}


def classify_drawing(image: np.ndarray) -> DrawingClassification:
    """BGR 또는 그레이스케일 이미지를 CAD / 손그림으로 분류한다.

    Parameters
    ----------
    image : np.ndarray
        OpenCV 로 읽은 이미지 (BGR 또는 그레이)
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image

    sharpness_raw = _edge_sharpness(gray)
    variance = _stroke_width_variance(gray)

    signals = {
        "straightness":      _line_straightness_score(gray),
        "stroke_uniformity": float(np.clip(1.0 - variance, 0, 1)),
        "sharpness":         float(np.clip(sharpness_raw / 500.0, 0, 1)),
        "text_regularity":   _text_regularity_score(gray),
    }

    cad_score = sum(signals[k] * _WEIGHTS[k] for k in signals)
    track: Literal["cad", "sketch"] = "cad" if cad_score > 0.55 else "sketch"
    confidence = float(abs(cad_score - 0.5) * 2)

    return DrawingClassification(
        track=track,
        confidence=float(np.clip(confidence, 0, 1)),
        signals=signals,
    )
