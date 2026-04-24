"""ocr — PaddleOCR + 치수선 감지 + scale_factor 결정 트리.

파이프라인:
① pdfplumber로 PDF-native 벡터 경로 직접 파싱 (scale 즉시 확정)
② 이미지에서 축척 표기(1:100 등) 텍스트 파싱
③ 치수선(화살표 포함 가는 선) 감지 → 텍스트↔치수선 매핑
④ scale_factor 결정 트리 (축척표기 > 치수선매핑 > None)

blueprint3d-plan.md §3-5 기반 구현.
"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from recognition.graph import FloorPlanGraph


# ── 1. PaddleOCR 래퍼 ────────────────────────────────────────────────────────

_OCR_ENGINE = None  # 싱글톤


def _get_ocr():
    global _OCR_ENGINE  # noqa: PLW0603
    if _OCR_ENGINE is None:
        try:
            from paddleocr import PaddleOCR  # lazy import (무거움)
            _OCR_ENGINE = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        except Exception:  # noqa: BLE001
            _OCR_ENGINE = None
    return _OCR_ENGINE


def _run_ocr_tesseract(image: np.ndarray) -> list[tuple[str, float, list]]:
    """pytesseract 폴백 OCR (PaddleOCR 실패 시 사용)."""
    try:
        import pytesseract  # lazy import
        # 척도 표기(1/60, 1:100 등) 추출에 특화된 설정
        lang = "kor+eng"
        try:
            data = pytesseract.image_to_data(
                image, lang=lang,
                config="--psm 11 --oem 1",
                output_type=pytesseract.Output.DICT,
            )
        except Exception:  # kor 팩 없으면 eng 단독
            data = pytesseract.image_to_data(
                image, lang="eng",
                config="--psm 11 --oem 1",
                output_type=pytesseract.Output.DICT,
            )
        items: list[tuple[str, float, list]] = []
        for i, text in enumerate(data["text"]):
            if not text.strip():
                continue
            conf_val = int(data["conf"][i])
            if conf_val < 0:
                continue
            conf = conf_val / 100.0
            x = data["left"][i]; y = data["top"][i]
            w_t = data["width"][i]; h_t = data["height"][i]
            bbox = [[x, y], [x + w_t, y], [x + w_t, y + h_t], [x, y + h_t]]
            items.append((text.strip(), conf, bbox))
        return items
    except Exception:  # noqa: BLE001
        return []


def _run_ocr(image: np.ndarray) -> list[tuple[str, float, list]]:
    """PaddleOCR로 텍스트 박스 추출.

    Returns
    -------
    list of (text, confidence, bbox_quad)
    bbox_quad: [[x1,y1],[x2,y2],[x3,y3],[x4,y4]]
    """
    ocr = _get_ocr()
    if ocr is None:
        return _run_ocr_tesseract(image)
    try:
        result = ocr.ocr(image, cls=True)
        if not result or not result[0]:
            return []
        items: list[tuple[str, float, list]] = []
        for line in result[0]:
            bbox, (text, conf) = line
            items.append((str(text), float(conf), bbox))
        return items
    except Exception:  # noqa: BLE001
        return []


# ── 2. 축척 표기 파싱 ─────────────────────────────────────────────────────────

_SCALE_PATTERNS = [
    r'1\s*[:/]\s*(\d+)',
    r'S\s*=\s*1\s*[:/]\s*(\d+)',
    r'SCALE\s*1\s*[:/]\s*(\d+)',
    r'축척\s*1\s*[:/]\s*(\d+)',
]


def parse_scale_notation(ocr_texts: list[str], dpi: int = 300) -> float | None:
    """'1:100', 'S=1:50', '축척 1:200' 등을 파싱해 scale_factor 반환.

    scale_factor = (25.4mm/in) / dpi * ratio  (px → mm)
    """
    for text in ocr_texts:
        for pattern in _SCALE_PATTERNS:
            m = re.search(pattern, text.upper())
            if m:
                ratio = int(m.group(1))
                return (25.4 / dpi) * ratio
    return None


# ── 3. 치수선(화살표 있는 선분) 감지 ─────────────────────────────────────────

def _has_arrowhead(binary: np.ndarray, endpoint: tuple[int, int],
                   search_radius: int = 15) -> bool:
    """끝점 주변 ROI에서 45°선(화살촉) 패턴 확인."""
    x, y = endpoint
    h, w = binary.shape[:2]
    x1, y1 = max(0, x - search_radius), max(0, y - search_radius)
    x2, y2 = min(w, x + search_radius), min(h, y + search_radius)
    roi = binary[y1:y2, x1:x2]
    if roi.size == 0:
        return False
    lines = cv2.HoughLines(roi, 1, np.pi / 180, threshold=8)
    if lines is None:
        return False
    angles = [float(np.degrees(l[0][1])) for l in lines]
    return any(30 < a < 60 or 120 < a < 150 for a in angles)


def detect_dimension_lines(binary: np.ndarray) -> list[tuple[int, int, int, int]]:
    """양 끝에 화살표가 있는 치수선을 감지."""
    lines = cv2.HoughLinesP(binary, 1, np.pi / 180,
                             threshold=25, minLineLength=40, maxLineGap=3)
    if lines is None:
        return []
    dim_lines: list[tuple[int, int, int, int]] = []
    for line in lines:
        x1, y1, x2, y2 = (int(v) for v in line[0])
        if (_has_arrowhead(binary, (x1, y1)) or
                _has_arrowhead(binary, (x2, y2))):
            dim_lines.append((x1, y1, x2, y2))
    return dim_lines


# ── 4. 텍스트 ↔ 치수선 매핑 ───────────────────────────────────────────────────

def _point_to_segment_dist(px: float, py: float,
                            x1: float, y1: float,
                            x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return float(np.hypot(px - x1, py - y1))
    t = max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return float(np.hypot(px - proj_x, py - proj_y))


def _parse_mm_value(text: str) -> float | None:
    """OCR 텍스트에서 mm 단위 숫자 추출.

    예: '3000', '1,200', '2.4m' → 숫자 (mm)
    """
    text = text.strip().replace(",", "").replace(" ", "")
    # 'm' 단위 처리
    m_match = re.fullmatch(r'(\d+\.?\d*)m', text, re.IGNORECASE)
    if m_match:
        return float(m_match.group(1)) * 1000.0
    # 순수 숫자 (mm 가정 — 건축도면 치수 범위: 100~10000mm)
    num_match = re.fullmatch(r'(\d+\.?\d*)', text)
    if num_match:
        val = float(num_match.group(1))
        if 100 <= val <= 30000:
            return val
    return None


def map_text_to_dimension(
    ocr_items: list[tuple[str, float, list]],
    dim_lines: list[tuple[int, int, int, int]],
    max_dist: float = 25.0,
) -> list[dict]:
    """텍스트 박스를 가장 가까운 치수선에 매핑.

    Returns
    -------
    list of {"value_mm": float, "span_px": float}
    """
    mappings: list[dict] = []
    for text, conf, bbox in ocr_items:
        value_mm = _parse_mm_value(text)
        if value_mm is None:
            continue
        # 텍스트 중심
        quad = np.array(bbox, dtype=float)
        tcx, tcy = float(quad[:, 0].mean()), float(quad[:, 1].mean())

        best_line = None
        best_dist = float('inf')
        for x1, y1, x2, y2 in dim_lines:
            dist = _point_to_segment_dist(tcx, tcy, x1, y1, x2, y2)
            if dist < max_dist and dist < best_dist:
                best_dist = dist
                best_line = (x1, y1, x2, y2)

        if best_line is not None:
            span_px = float(np.hypot(best_line[2] - best_line[0],
                                     best_line[3] - best_line[1]))
            if span_px > 0:
                mappings.append({"value_mm": value_mm, "span_px": span_px})
    return mappings


# ── 5. scale_factor 결정 트리 ─────────────────────────────────────────────────

def determine_scale_factor(
    image: np.ndarray,
    binary: np.ndarray,
    dpi: int = 300,
) -> tuple[float | None, str]:
    """scale_factor (px→mm) 와 결정 방법을 반환.

    Returns
    -------
    (scale_factor or None, method: "notation" | "dimension_line" | "fallback")
    """
    # OCR 실행
    ocr_items = _run_ocr(image)
    texts = [t for t, _, _ in ocr_items]

    # 1순위: 축척 표기 파싱
    scale = parse_scale_notation(texts, dpi=dpi)
    if scale is not None:
        return scale, "notation"

    # 2순위: 치수선 매핑
    # OCR bbox는 원본(image) 좌표, dim_lines는 binary 좌표 → OCR bbox를 binary 좌표계로 변환
    dim_lines = detect_dimension_lines(binary)
    iy, ix = image.shape[:2]
    by, bx = binary.shape[:2]
    scale_x = bx / ix if ix > 0 else 1.0
    scale_y = by / iy if iy > 0 else 1.0
    ocr_items_binary = [
        (text, conf, [[p[0] * scale_x, p[1] * scale_y] for p in bbox])
        for text, conf, bbox in ocr_items
    ]
    mappings = map_text_to_dimension(ocr_items_binary, dim_lines, max_dist=200.0)
    if mappings:
        ratios = [m["value_mm"] / m["span_px"] for m in mappings if m["span_px"] > 0]
        # 유효 범위 필터: 0.5~100 mm/px (1:20~1:4000 범위)
        ratios = [r for r in ratios if 0.5 <= r <= 100.0]
        if ratios:
            median_scale = float(np.median(ratios))
            return median_scale, "dimension_line"

    # 3순위: 1:100 축척 추정 (한국 건축 평면도 기본값)
    estimated = (25.4 / dpi) * 100.0
    return estimated, "estimated_1_100"


# ── 6. PDF-native 벡터 경로 직접 추출 ────────────────────────────────────────

def extract_pdf_native(pdf_path: Path) -> FloorPlanGraph | None:
    """pdfplumber로 PDF 벡터 경로를 직접 파싱.

    벡터 경로(lines+rects) 100개 이상이면 WallSegment 변환 후 FloorPlanGraph 반환.
    이미지 PDF이면 None 반환 (래스터 트랙으로 폴백).
    """
    try:
        import pdfplumber  # lazy import
    except ImportError:
        return None

    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            page = pdf.pages[0]
            lines = page.lines or []
            rects = page.rects or []
            curves = page.curves or []
    except Exception:  # noqa: BLE001
        return None

    total_paths = len(lines) + len(rects) + len(curves)
    if total_paths < 100:
        return None  # 벡터 경로 부족 → 래스터 트랙으로

    from recognition.graph import WallSegment

    graph = FloorPlanGraph(track_used="pdf_native")

    for line in lines:
        try:
            x0, y0 = float(line["x0"]), float(line["y0"])
            x1, y1 = float(line["x1"]), float(line["y1"])
            graph.walls.append(WallSegment(p1=(x0, y0), p2=(x1, y1)))
        except (KeyError, TypeError, ValueError):
            continue

    for rect in rects:
        try:
            x0, y0 = float(rect["x0"]), float(rect["y0"])
            x1, y1 = float(rect["x1"]), float(rect["y1"])
            # rect → 4개 선분으로 분해
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            for i in range(4):
                p1, p2 = corners[i], corners[(i + 1) % 4]
                graph.walls.append(WallSegment(p1=p1, p2=p2))
        except (KeyError, TypeError, ValueError):
            continue

    # PDF 좌표는 pt 단위 (1pt = 25.4/72 mm)
    graph.scale_factor = 25.4 / 72.0
    return graph


# ── 7. 그래프에 OCR 결과 적용 ────────────────────────────────────────────────

def enrich_with_ocr(
    image: np.ndarray,
    binary: np.ndarray,
    graph: FloorPlanGraph,
    dpi: int = 300,
) -> FloorPlanGraph:
    """FloorPlanGraph에 OCR 기반 scale_factor 및 치수 정보를 추가."""
    if graph.has_scale():
        return graph  # 이미 확정된 경우 (PDF-native 등)

    scale, method = determine_scale_factor(image, binary, dpi=dpi)
    if scale is not None:
        graph.scale_factor = scale
        # cad_track(scale=1.0) 호출 시 추가된 fallback warning 제거
        if "scale_factor_fallback" in graph.warnings:
            graph.warnings.remove("scale_factor_fallback")
    else:
        graph.add_warning("scale_factor_fallback")

    # 치수 텍스트 수집
    ocr_items = _run_ocr(image)
    for text, conf, _ in ocr_items:
        val = _parse_mm_value(text)
        if val and conf > 0.6:
            graph.dimensions[text.strip()] = val

    return graph
