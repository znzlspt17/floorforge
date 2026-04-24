"""cad_track — CAD 도면 전용 인식 파이프라인.

① HoughLinesP → 선분 추출
② DBSCAN(각도+위치 피처) → 선분 클러스터링
③ 벽 페어링 → WallSegment (두 병렬 선 → 중심선 + 두께)
④ 교차점 스냅핑 (T자·L자·십자)
⑤ 갭 기반 개구부 감지 (+ 원호/심볼 보조)
⑥ FloorPlanGraph 반환

blueprint3d-plan.md §3-2, §3-3 기반 구현.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    pass

from recognition.graph import FloorPlanGraph, Opening, WallSegment


# ── 타입 별칭 ─────────────────────────────────────────────────────────────────
LineXY = tuple[int, int, int, int]   # (x1, y1, x2, y2)


# ── 1. HoughLinesP ───────────────────────────────────────────────────────────

def _extract_lines(binary: np.ndarray,
                   min_length: int = 30,
                   max_gap: int = 20) -> list[LineXY]:
    """이진화 이미지에서 Hough 선분을 추출한다."""
    lines = cv2.HoughLinesP(
        binary, 1, np.pi / 180,
        threshold=40,
        minLineLength=min_length,
        maxLineGap=max_gap,
    )
    if lines is None:
        return []
    return [(int(l[0][0]), int(l[0][1]), int(l[0][2]), int(l[0][3])) for l in lines]


# ── 2. DBSCAN 클러스터링 ─────────────────────────────────────────────────────

def _line_angle(x1: int, y1: int, x2: int, y2: int) -> float:
    """선분의 각도 (0~180°)."""
    return float(np.degrees(np.arctan2(y2 - y1, x2 - x1)) % 180)


def _line_to_feature(line: LineXY, eps_dist: float, eps_angle: float) -> list[float]:
    """선분을 (정규화된 각도, 법선 거리)로 표현 — 같은 직선 위 선분은 가까운 피처값.

    cx/cy 기반이면 한 벽의 양 끝 선분이 다른 클러스터로 분리된다.
    법선 거리(원점에서 직선까지 수직 거리)를 쓰면 공선 선분이 같은 클러스터에 묶인다.
    """
    x1, y1, x2, y2 = line
    angle = _line_angle(x1, y1, x2, y2)
    dx, dy = x2 - x1, y2 - y1
    length = max(np.hypot(dx, dy), 1e-6)
    # 법선 방향 단위벡터
    nx, ny = -dy / length, dx / length
    # 원점에서 직선까지의 법선 거리 (선분 중점 기준)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    d = cx * nx + cy * ny
    return [angle / eps_angle, d / eps_dist]


def _cluster_lines(lines: list[LineXY],
                   image_width: int) -> dict[int, list[LineXY]]:
    """DBSCAN으로 선분을 클러스터링. 반환: {label: [line, ...]}"""
    from sklearn.cluster import DBSCAN  # lazy import

    if not lines:
        return {}

    # 적응형 eps — A1 도면 기준 15mm 오차 허용
    px_per_mm = image_width / 841.0
    eps_dist  = max(5.0, px_per_mm * 15)
    eps_angle = 4.0  # degree

    features = np.array([_line_to_feature(l, eps_dist, eps_angle) for l in lines])
    labels = DBSCAN(eps=1.0, min_samples=1).fit_predict(features)

    clusters: dict[int, list[LineXY]] = {}
    for label, line in zip(labels, lines):
        clusters.setdefault(int(label), []).append(line)
    return clusters


# ── 3. 벽 페어링 ─────────────────────────────────────────────────────────────

def _representative_line(lines: list[LineXY]) -> tuple[float, float, float, float]:
    """클러스터의 대표 선분 (가장 긴 선분 기준). _merge_lines_in_cluster 내부용."""
    best = max(lines, key=lambda l: np.hypot(l[2] - l[0], l[3] - l[1]))
    return (float(best[0]), float(best[1]), float(best[2]), float(best[3]))


def _merge_lines_in_cluster(lines: list[LineXY]) -> tuple[float, float, float, float]:
    """클러스터 내 모든 선분을 하나의 긴 선분으로 병합.

    가장 긴 선분의 방향벡터를 기준으로 모든 점을 투영해
    전체 범위(t_min ~ t_max)를 포괄하는 선분을 반환한다.
    """
    best = max(lines, key=lambda l: np.hypot(l[2] - l[0], l[3] - l[1]))
    x1r, y1r, x2r, y2r = float(best[0]), float(best[1]), float(best[2]), float(best[3])
    dx, dy = x2r - x1r, y2r - y1r
    llen = max(np.hypot(dx, dy), 1e-6)
    ux, uy = dx / llen, dy / llen

    # 모든 끝점을 대표 방향으로 투영
    ts: list[float] = []
    for line in lines:
        for px, py in [(line[0], line[1]), (line[2], line[3])]:
            ts.append((px - x1r) * ux + (py - y1r) * uy)

    t_min, t_max = min(ts), max(ts)
    return (
        x1r + ux * t_min,
        y1r + uy * t_min,
        x1r + ux * t_max,
        y1r + uy * t_max,
    )


def _project_point_on_line(px: float, py: float,
                            x1: float, y1: float,
                            x2: float, y2: float) -> float:
    """점 (px,py)를 선분 (x1y1→x2y2)에 투영한 거리 (부호 있음)."""
    dx, dy = x2 - x1, y2 - y1
    length = max(np.hypot(dx, dy), 1e-6)
    nx, ny = -dy / length, dx / length   # 법선 방향
    return float((px - x1) * nx + (py - y1) * ny)


def _pair_walls(cluster_lines: list[LineXY],
                max_wall_thickness_mm: float = 500.0,
                scale: float = 1.0) -> WallSegment:
    """클러스터 내 선분들을 벽으로 합성.

    병렬 선 2개가 있으면 페어 → 두께 계산.
    단선이면 기본 두께 적용.
    """
    rep = _merge_lines_in_cluster(cluster_lines)
    x1, y1, x2, y2 = rep
    length = float(np.hypot(x2 - x1, y2 - y1))
    if length < 1:
        return WallSegment(p1=(x1, y1), p2=(x2, y2))

    # 각 선분을 대표 선분의 법선 방향으로 투영
    projections: list[float] = []
    for line in cluster_lines:
        for px, py in [(line[0], line[1]), (line[2], line[3])]:
            projections.append(_project_point_on_line(px, py, x1, y1, x2, y2))

    proj_arr = np.array(projections)
    q25, q75 = float(np.percentile(proj_arr, 25)), float(np.percentile(proj_arr, 75))

    if scale > 0:
        gap_mm = (q75 - q25) * scale
    else:
        gap_mm = q75 - q25

    if 0 < gap_mm < max_wall_thickness_mm:
        # 두 그룹 → 페어
        thickness = gap_mm
        offset = (q25 + q75) / 2   # 중심으로 이동
    else:
        # 단선
        thickness = 150.0  # 기본값 (mm)
        offset = 0.0

    # 중심선 이동
    dx, dy = x2 - x1, y2 - y1
    length = max(np.hypot(dx, dy), 1e-6)
    nx, ny = -dy / length, dx / length
    cx1 = x1 + nx * offset
    cy1 = y1 + ny * offset
    cx2 = x2 + nx * offset
    cy2 = y2 + ny * offset

    return WallSegment(
        p1=(cx1, cy1),
        p2=(cx2, cy2),
        thickness=max(thickness, 50.0),
    )


# ── 4. 교차점 스냅핑 ─────────────────────────────────────────────────────────

def _segment_endpoints(walls: list[WallSegment]) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for w in walls:
        pts.extend([w.p1, w.p2])
    return pts


def _snap_endpoints(walls: list[WallSegment], snap_radius: float = 10.0) -> list[WallSegment]:
    """가까운 끝점들을 클러스터 중심으로 스냅."""
    pts = _segment_endpoints(walls)
    if not pts:
        return walls

    arr = np.array(pts)
    snapped: dict[int, tuple[float, float]] = {}
    used: list[bool] = [False] * len(arr)

    for i, p in enumerate(arr):
        if used[i]:
            continue
        cluster_idx = [i]
        for j in range(i + 1, len(arr)):
            if not used[j]:
                if np.hypot(arr[j][0] - p[0], arr[j][1] - p[1]) < snap_radius:
                    cluster_idx.append(j)
        center_x = float(np.mean([arr[k][0] for k in cluster_idx]))
        center_y = float(np.mean([arr[k][1] for k in cluster_idx]))
        for k in cluster_idx:
            snapped[k] = (center_x, center_y)
            used[k] = True

    result: list[WallSegment] = []
    for idx, w in enumerate(walls):
        p1 = snapped.get(idx * 2, w.p1)
        p2 = snapped.get(idx * 2 + 1, w.p2)
        result.append(WallSegment(p1=p1, p2=p2,
                                  thickness=w.thickness, material=w.material))
    return result


# ── 5. 갭 기반 개구부 감지 ───────────────────────────────────────────────────

def _line_length(x1: float, y1: float, x2: float, y2: float) -> float:
    return float(np.hypot(x2 - x1, y2 - y1))


def _detect_openings_on_cluster(cluster_lines: list[LineXY],
                                 scale: float) -> list[Opening]:
    """한 클러스터(같은 방향 선분 묶음) 내에서 갭을 찾아 개구부를 감지."""
    if scale <= 0 or len(cluster_lines) < 2:
        return []

    # 대표 선분 방향으로 정렬 (시작점 기준)
    rep = _representative_line(cluster_lines)
    x1r, y1r, x2r, y2r = rep
    dx, dy = x2r - x1r, y2r - y1r
    llen = max(np.hypot(dx, dy), 1e-6)
    ux, uy = dx / llen, dy / llen  # 단위벡터

    # 각 선분을 대표 방향으로 투영해 [start, end] 구간으로 변환
    intervals: list[tuple[float, float]] = []
    for seg in cluster_lines:
        sx, sy = seg[0], seg[1]
        ex, ey = seg[2], seg[3]
        t1 = (sx - x1r) * ux + (sy - y1r) * uy
        t2 = (ex - x1r) * ux + (ey - y1r) * uy
        intervals.append((min(t1, t2), max(t1, t2)))

    intervals.sort(key=lambda iv: iv[0])

    # 갭 계산
    openings: list[Opening] = []
    for i in range(len(intervals) - 1):
        end_px = intervals[i][1]
        start_px = intervals[i + 1][0]
        gap_px = start_px - end_px
        gap_mm = gap_px * scale

        if gap_mm < 600:
            continue  # 노이즈
        if gap_mm > 2400:
            continue  # 다른 벽

        gap_center_t = (end_px + start_px) / 2
        cx = x1r + ux * gap_center_t
        cy = y1r + uy * gap_center_t

        opening_type = "door" if gap_mm < 1100 else "window"
        openings.append(Opening(
            center=(float(cx), float(cy)),
            width=gap_mm,
            type=opening_type,
            confidence=0.8,
        ))
    return openings


def _arc_in_gap(binary: np.ndarray, center: tuple[float, float],
                radius_range: tuple[int, int] = (30, 80)) -> bool:
    """갭 ROI 안에서 원호(문 기호) 감지."""
    cx, cy = int(center[0]), int(center[1])
    r_min, r_max = radius_range
    roi_size = r_max * 2
    x1 = max(0, cx - roi_size)
    y1 = max(0, cy - roi_size)
    x2 = min(binary.shape[1], cx + roi_size)
    y2 = min(binary.shape[0], cy + roi_size)
    roi = binary[y1:y2, x1:x2]
    if roi.size == 0:
        return False
    circles = cv2.HoughCircles(
        roi, cv2.HOUGH_GRADIENT, dp=1.5,
        minDist=r_min, param1=50, param2=20,
        minRadius=r_min, maxRadius=r_max,
    )
    return circles is not None


# ── 6. 공간 분할(방 폴리곤) 간이 추출 ─────────────────────────────────────────

def _extract_rooms_from_binary(
        binary: np.ndarray,
        min_area_ratio: float = 0.005,
) -> list[list[tuple[float, float]]]:
    """이진화(thinning) 이미지에서 닫힌 방 영역 추출.

    thinning 후 binary: walls=흰색(1px), rooms/배경=검은색
    잘못된 접근: 바로 반전 후 CLOSE → 1px 벽이 채워져 모든 방이 합쳐짐
    올바른 접근:
      1) 벽을 먼저 팽창(dilate) → 두꺼운 장벽
      2) 반전 → 방 영역이 독립적인 흰색 섬(island)으로 분리
      3) 작은 노이즈 제거(OPEN)
      4) 컨투어 추출
    """
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))

    # 1. 벽 팽창 — 1px 벽을 ~10px 두께로 만들어 방 사이 장벽 확보
    dilated = cv2.dilate(binary, kernel, iterations=2)

    # 2. 반전 → 방 영역(흰색) + 외부 영역(흰색), 벽(검은색)
    inv = cv2.bitwise_not(dilated)

    # 3. 작은 노이즈 제거
    cleaned = cv2.morphologyEx(inv, cv2.MORPH_OPEN, kernel, iterations=1)

    # 4. 컨투어 추출
    contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rooms: list[list[tuple[float, float]]] = []
    img_area = binary.shape[0] * binary.shape[1]

    h_img, w_img = binary.shape[:2]
    for cnt in contours:
        area = cv2.contourArea(cnt)
        # 너무 작은(노이즈) 또는 너무 큰(건물 외부 전체) 영역 제외
        if area < img_area * min_area_ratio or area > img_area * 0.85:
            continue
        # 무게중심이 가장자리 10% 이내이면서 면적 5% 이상 → 외곽 틀 영역 제외
        M_cnt = cv2.moments(cnt)
        if M_cnt["m00"] > 0:
            cx = M_cnt["m10"] / M_cnt["m00"]
            cy = M_cnt["m01"] / M_cnt["m00"]
            near_edge = (
                cx < w_img * 0.10 or cx > w_img * 0.88
                or cy < h_img * 0.10 or cy > h_img * 0.90
            )
            if near_edge and area > img_area * 0.03:
                continue
        # 폴리곤 근사
        epsilon = 0.02 * cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, epsilon, True)
        verts = [(float(p[0][0]), float(p[0][1])) for p in approx]
        if len(verts) >= 4:
            rooms.append(verts)

    return rooms


# ── 6b. 원본 그레이스케일 기반 (CAD 특화) ─────────────────────────────────────

def _extract_wall_mask_cad(gray: np.ndarray) -> np.ndarray:
    """회색 범위(80-230) → MORPH_OPEN으로 얇은 가구 선 제거 → 두꺼운 벽만 남김."""
    h, w = gray.shape
    wall_candidates = cv2.inRange(gray, 80, 230)
    min_thick = max(4, w // 150)
    kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (min_thick, min_thick))
    wall_mask = cv2.morphologyEx(wall_candidates, cv2.MORPH_OPEN, kernel_open, iterations=2)
    kernel_close = cv2.getStructuringElement(cv2.MORPH_RECT, (min_thick * 4, min_thick * 4))
    wall_mask = cv2.morphologyEx(wall_mask, cv2.MORPH_CLOSE, kernel_close, iterations=1)
    return wall_mask


def _extract_rooms_flood_fill(
        gray: np.ndarray,
        wall_mask: np.ndarray,
        min_area_ratio: float = 0.005,
) -> list:
    """connectedComponents 기반 방 감지.

    밝은 픽셀(>225)에서 wall_mask 영역을 제외 → 연결 영역 분석.
    테두리에 닿는 컴포넌트(외부 배경)를 제거하고 나머지를 방으로 인식.
    """
    h, w = gray.shape
    img_area = h * w
    bright = (gray > 225).astype(np.uint8) * 255
    room_candidates = cv2.bitwise_and(bright, cv2.bitwise_not(wall_mask))
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(room_candidates)

    border_labels: set[int] = set()
    border_labels.update(int(v) for v in labels[0, :])
    border_labels.update(int(v) for v in labels[h - 1, :])
    border_labels.update(int(v) for v in labels[:, 0])
    border_labels.update(int(v) for v in labels[:, w - 1])
    border_labels.discard(0)

    rooms = []
    for label in range(1, num_labels):
        if label in border_labels:
            continue
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < img_area * min_area_ratio or area > img_area * 0.85:
            continue
        mask = ((labels == label) * 255).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        cnt = max(contours, key=cv2.contourArea)
        epsilon = 0.01 * cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, epsilon, True)
        if len(approx) >= 4:
            rooms.append([(float(p[0][0]), float(p[0][1])) for p in approx])
    return rooms


def _wall_mask_to_lines(wall_mask: np.ndarray, min_length: int = 30) -> list:
    """벽 마스크 골격화 → HoughLinesP로 선분 추출."""
    try:
        skeleton = cv2.ximgproc.thinning(wall_mask)
    except AttributeError:
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        skeleton = wall_mask.copy()
        for _ in range(6):
            eroded = cv2.erode(skeleton, kernel)
            if cv2.countNonZero(eroded) == 0:
                break
            skeleton = eroded
    lines = cv2.HoughLinesP(skeleton, 1, np.pi / 180,
                             threshold=max(15, min_length // 2),
                             minLineLength=min_length,
                             maxLineGap=15)
    if lines is None:
        return []
    return [(int(l[0][0]), int(l[0][1]), int(l[0][2]), int(l[0][3])) for l in lines]


# ── 메인 함수 ─────────────────────────────────────────────────────────────────

def cad_track(binary: np.ndarray, image_shape: tuple[int, int],
              scale: float = 1.0, gray_image: np.ndarray | None = None,
              track: str = "cad") -> FloorPlanGraph:
    """CAD 트랙 인식 전체 파이프라인.

    Parameters
    ----------
    binary : np.ndarray
        전처리(binarize + thinning)된 이미지 (흰=선, 검=배경)
    image_shape : (height, width)
        원본 이미지 크기 (업스케일 후 기준)
    scale : float
        px → mm 변환 계수 (OCR 이전에는 잠정값 1.0 사용)
    gray_image : np.ndarray | None
        원본 그레이스케일 이미지 (있으면 CAD 특화 파이프라인 활성화)

    Returns
    -------
    FloorPlanGraph
        walls / openings / rooms 채워진 그래프
    """
    h, w = image_shape[:2]
    graph = FloorPlanGraph(track_used="cad")

    # 트랙별 파라미터 조정
    is_sketch = (track == "sketch")
    # sketch: 가구·치수선 필터링 위해 최소 선분 길이를 더 길게
    min_wall_len = max(60, w // 15) if is_sketch else max(30, w // 40)
    # sketch: 방 최소 면적 2.5%, CAD: 0.5%
    min_room_area_ratio = 0.025 if is_sketch else 0.005
    # sketch: 방 최대 개수 제한
    max_rooms = 10 if is_sketch else 50

    # CAD 특화 파이프라인: 원본 gray에서 두꺼운 벽만 추출
    wall_mask = None
    use_image_pipeline = False
    if gray_image is not None and not is_sketch:
        wall_mask = _extract_wall_mask_cad(gray_image)
        wall_ratio = cv2.countNonZero(wall_mask) / (h * w)
        use_image_pipeline = wall_ratio > 0.01

    # 1. Hough 선분 — min_length를 트랙별로 조정
    if use_image_pipeline and wall_mask is not None:
        lines = _wall_mask_to_lines(wall_mask, min_length=min_wall_len)
    else:
        lines = _extract_lines(binary, min_length=min_wall_len, max_gap=25)
    if not lines:
        graph.add_warning("no_lines_detected")
        return graph

    # 1b. 외곽 테두리/치수선 필터 — 이미지 가장자리 8% 이내에 양쪽 끝점이 모두 있는 선분 제거
    edge_mx = w * 0.08
    edge_my = h * 0.08

    def _near_edge(x: float, y: float) -> bool:
        return x < edge_mx or x > w - edge_mx or y < edge_my or y > h - edge_my

    lines = [
        l for l in lines
        if not (_near_edge(l[0], l[1]) and _near_edge(l[2], l[3]))
    ]
    if not lines:
        graph.add_warning("no_lines_after_border_filter")
        return graph

    # 1c. 각도 필터: 수평(±20°) 또는 수직(±20°) 방향 선분만 유지 (대각선 노이즈 제거)
    import math as _math

    def _ortho(x1: float, y1: float, x2: float, y2: float) -> bool:
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx == 0 and dy == 0:
            return False
        angle = _math.degrees(_math.atan2(dy, dx))
        return angle <= 20 or angle >= 70

    lines = [l for l in lines if _ortho(l[0], l[1], l[2], l[3])]

    # 1d. 스팬 필터: 수평선 > 58%w, 수직선 > 65%h 는 치수선/타이틀 블록 라인으로 간주
    _max_h_span = w * 0.58   # 수평 최대 허용 길이
    _max_v_span = h * 0.65   # 수직 최대 허용 길이

    def _span_ok(x1: float, y1: float, x2: float, y2: float) -> bool:
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        length = (dx * dx + dy * dy) ** 0.5
        if dx == 0 and dy == 0:
            return False
        angle = _math.degrees(_math.atan2(dy, dx))
        if angle <= 20:            # near-horizontal
            return length <= _max_h_span
        return length <= _max_v_span   # near-vertical

    lines = [l for l in lines if _span_ok(l[0], l[1], l[2], l[3])]

    if not lines:
        graph.add_warning("no_lines_after_ortho_filter")
        return graph

    # 2. DBSCAN 클러스터링
    clusters = _cluster_lines(lines, image_width=w)

    # 3. 벽 페어링 + 개구부 감지
    walls: list[WallSegment] = []
    openings: list[Opening] = []

    for label, cluster_lines in clusters.items():
        if label == -1:
            continue  # noise

        wall = _pair_walls(cluster_lines, scale=scale)
        # 너무 짧은 선분 무시 (노이즈)
        if wall.length_px < max(15, w // 100):
            continue
        walls.append(wall)

        # 개구부
        gaps = _detect_openings_on_cluster(cluster_lines, scale=scale)
        for gap in gaps:
            # 심볼(원호) 보조 검증
            if _arc_in_gap(binary, gap.center):
                gap = Opening(center=gap.center, width=gap.width,
                              type="door", confidence=1.0)
            openings.append(gap)

    # 4. 교차점 스냅핑
    walls = _snap_endpoints(walls, snap_radius=max(8, w // 120))

    # 5. 방 폴리곤 (간이)
    from recognition.graph import RoomPolygon
    # gray 이미지가 있으면 flood_fill 먼저 시도 (wall_mask 없어도 빈 마스크로 동작)
    if gray_image is not None:
        _wm = wall_mask if wall_mask is not None else np.zeros(gray_image.shape[:2], dtype=np.uint8)
        room_verts_list = _extract_rooms_flood_fill(gray_image, _wm,
                                                    min_area_ratio=min_room_area_ratio)
        if not room_verts_list:
            room_verts_list = _extract_rooms_from_binary(binary,
                                                         min_area_ratio=min_room_area_ratio)
    else:
        room_verts_list = _extract_rooms_from_binary(binary,
                                                     min_area_ratio=min_room_area_ratio)
    # 면적 기준 상위 N개만 유지
    if len(room_verts_list) > max_rooms:
        from shapely.geometry import Polygon as _Poly
        def _area(verts: list) -> float:
            try:
                return _Poly(verts).area
            except Exception:
                return 0.0
        room_verts_list = sorted(room_verts_list, key=_area, reverse=True)[:max_rooms]
    rooms = [RoomPolygon(vertices=verts) for verts in room_verts_list]

    graph.walls = walls
    graph.openings = openings
    graph.rooms = rooms
    graph.scale_factor = scale if scale != 1.0 else None

    if not walls:
        graph.add_warning("no_walls_extracted")
    if scale == 1.0 or scale is None:
        graph.add_warning("scale_factor_fallback")

    return graph
