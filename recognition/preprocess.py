"""preprocess — 도면 이미지 전처리 파이프라인.

① PDF → 이미지 변환 (pdf2image)
② deskew — Hough 기반 기울기 보정 (0.5° 이하 스킵)
③ DPI 부족 시 업스케일 (INTER_CUBIC, 최대 4배)
④ 이진화 — 트랙별 방법 선택
⑤ Morphology Close — 끊긴 선 연결
⑥ Thinning — 선 두께 1~2px 통일

blueprint3d-plan.md §3-1 기반 구현.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import cv2
import numpy as np


# ── PDF → 이미지 ──────────────────────────────────────────────────────────────

def pdf_to_image(pdf_path: Path, dpi: int = 300, page: int = 0) -> np.ndarray:
    """PDF 첫 번째(또는 지정) 페이지를 BGR numpy 배열로 반환.

    pdf2image(poppler) 필요.
    """
    from pdf2image import convert_from_path  # lazy import

    pages = convert_from_path(str(pdf_path), dpi=dpi, first_page=page + 1,
                               last_page=page + 1)
    if not pages:
        raise ValueError(f"PDF 변환 실패: {pdf_path}")
    pil_img = pages[0]
    # PIL RGB → OpenCV BGR
    bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    return bgr


# ── deskew ────────────────────────────────────────────────────────────────────

def deskew(image: np.ndarray) -> tuple[np.ndarray, float]:
    """Hough 기반 기울기 감지 → 회전 보정.

    Returns
    -------
    (보정된 이미지, skew_angle_degrees)
    0.5° 이하이면 원본 그대로 반환.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    lines = cv2.HoughLines(edges, 1, np.pi / 180, threshold=150)
    if lines is None:
        return image, 0.0

    angles: list[float] = []
    for line in lines:
        rho, theta = line[0]
        # 수평/수직에 가까운 선만 사용 (45° 이내)
        angle_deg = np.degrees(theta) - 90.0
        if abs(angle_deg) <= 45.0:
            angles.append(angle_deg)

    if not angles:
        return image, 0.0

    # 이상치 제거 후 중앙값
    q1, q3 = float(np.percentile(angles, 25)), float(np.percentile(angles, 75))
    iqr = q3 - q1
    filtered = [a for a in angles if q1 - 1.5 * iqr <= a <= q3 + 1.5 * iqr]
    skew = float(np.median(filtered)) if filtered else 0.0

    if abs(skew) < 0.5:
        return image, skew

    h, w = image.shape[:2]
    center = (w / 2, h / 2)
    M = cv2.getRotationMatrix2D(center, skew, 1.0)
    corrected = cv2.warpAffine(image, M, (w, h),
                                flags=cv2.INTER_CUBIC,
                                borderMode=cv2.BORDER_REPLICATE)
    return corrected, skew


# ── DPI 업스케일 ──────────────────────────────────────────────────────────────

def _avg_line_length(gray: np.ndarray) -> float:
    """평균 선분 길이 추정 (HoughLinesP 기반)."""
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=30,
                             minLineLength=20, maxLineGap=5)
    if lines is None or len(lines) == 0:
        return 100.0  # 기본값
    lengths = [np.hypot(l[0][2] - l[0][0], l[0][3] - l[0][1]) for l in lines]
    return float(np.mean(lengths))


def upscale_if_needed(image: np.ndarray, target_avg_len: int = 50,
                      max_scale: float = 4.0) -> np.ndarray:
    """평균 선분 길이가 target_avg_len px 미만이면 업스케일."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    avg_len = _avg_line_length(gray)
    if avg_len >= target_avg_len:
        return image
    scale = min(target_avg_len / max(avg_len, 1.0), max_scale)
    new_w = int(image.shape[1] * scale)
    new_h = int(image.shape[0] * scale)
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_CUBIC)


# ── 이진화 ────────────────────────────────────────────────────────────────────

def binarize(gray: np.ndarray, track: Literal["cad", "sketch"]) -> np.ndarray:
    """트랙에 따라 이진화 방법을 선택해 반환 (흰색=선, 검정=배경)."""
    if track == "cad":
        # CAD: 화이트 배경, 선명한 선
        binary = cv2.adaptiveThreshold(
            gray, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            blockSize=15, C=8,
        )
    else:
        # 손그림: 조명 불균일
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        _, binary = cv2.threshold(blur, 0, 255,
                                  cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return binary


def morphology_close(binary: np.ndarray, kernel_size: int = 2) -> np.ndarray:
    """Morphology Close — 끊긴 선 연결."""
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_size, kernel_size))
    return cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=1)


def thinning(binary: np.ndarray) -> np.ndarray:
    """Zhang-Suen Thinning — 선 두께 1~2px 통일."""
    try:
        return cv2.ximgproc.thinning(binary)
    except AttributeError:
        # opencv-contrib 없는 환경 대응: erosion으로 대체
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        return cv2.erode(binary, kernel, iterations=1)


# ── 통합 파이프라인 ───────────────────────────────────────────────────────────

def preprocess(
    image: np.ndarray,
    track: Literal["cad", "sketch"],
    *,
    do_deskew: bool = True,
    do_upscale: bool = True,
    do_thinning: bool = True,
) -> tuple[np.ndarray, float]:
    """전처리 전체 파이프라인.

    Returns
    -------
    (binary: np.ndarray, skew_angle: float)
    """
    # 그레이스케일 확보
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image

    # 1) deskew
    skew = 0.0
    if do_deskew:
        corrected_color = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        corrected_color, skew = deskew(corrected_color)
        gray = cv2.cvtColor(corrected_color, cv2.COLOR_BGR2GRAY)

    # 2) 업스케일
    if do_upscale:
        gray_img = upscale_if_needed(gray)
        gray = gray_img if gray_img.ndim == 2 else cv2.cvtColor(gray_img, cv2.COLOR_BGR2GRAY)

    # 3) 이진화
    binary = binarize(gray, track)

    # 4) Morphology Close
    binary = morphology_close(binary)

    # 5) Thinning
    if do_thinning:
        binary = thinning(binary)

    return binary, skew
