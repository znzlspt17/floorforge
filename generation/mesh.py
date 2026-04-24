"""generation/mesh — 2D FloorPlanGraph → 3D 메쉬(.glb) 생성.

함수 목록:
    wall_to_mesh()         WallSegment → trimesh.Trimesh (직육면체)
    room_to_slab()         RoomPolygon → trimesh.Trimesh (수평 슬라브)
    floor_plan_to_glb()    FloorPlanGraph → .glb 파일 출력

좌표계 규약 (blueprint3d-plan.md §4-A)
--------------------------------------
- 평면도 img_x  →  3D x (그대로)
- 평면도 img_y  →  3D z (flip: z = -img_y / 1000)
- 층 높이 방향  →  3D y (위가 +)
- 단위: 미터(m), GLB 표준 → /1000 from mm
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh

from recognition.graph import FloorPlanGraph, RoomPolygon, WallSegment


# ── 재질 색상 팔레트 ──────────────────────────────────────────────────────────

_COLORS = {
    "wall":   np.array([200, 200, 200, 255], dtype=np.uint8),
    "slab":   np.array([180, 160, 140, 255], dtype=np.uint8),
    "door":   np.array([150, 100,  60, 255], dtype=np.uint8),
    "window": np.array([100, 160, 220, 255], dtype=np.uint8),
}


# ── wall_to_mesh ──────────────────────────────────────────────────────────────

def wall_to_mesh(
    wall: WallSegment,
    scale: float,
    height_mm: float = 2700.0,
) -> trimesh.Trimesh:
    """WallSegment → 직육면체 메쉬 (8꼭짓점).

    Parameters
    ----------
    wall : WallSegment
        p1, p2 는 px 단위. thickness 는 mm.
    scale : float
        px → mm 변환 계수.
    height_mm : float
        벽 높이 (mm), 기본 2700mm.
    """
    # px → m
    p1m = np.array([wall.p1[0] * scale / 1000, 0.0, -wall.p1[1] * scale / 1000])
    p2m = np.array([wall.p2[0] * scale / 1000, 0.0, -wall.p2[1] * scale / 1000])
    direction = p2m - p1m
    length = float(np.linalg.norm(direction))
    if length < 1e-6:
        return trimesh.Trimesh()  # 길이 0 → 빈 메쉬

    unit = direction / length
    # xz 평면에서 90° 회전 (법선 방향 = 두께 방향)
    normal = np.array([-unit[2], 0.0, unit[0]])

    thickness_m = max(wall.thickness, 50.0) / 1000.0
    height_m = height_mm / 1000.0
    half_t = normal * thickness_m / 2.0

    bottom = [
        p1m - half_t,  # 0
        p1m + half_t,  # 1
        p2m + half_t,  # 2
        p2m - half_t,  # 3
    ]
    top = [v + np.array([0.0, height_m, 0.0]) for v in bottom]
    vertices = np.array(bottom + top, dtype=float)

    faces = np.array([
        # 바닥 (y=0)
        [0, 2, 1], [0, 3, 2],
        # 천장 (y=height)
        [4, 5, 6], [4, 6, 7],
        # 앞면 (normal 방향)
        [0, 1, 5], [0, 5, 4],
        # 뒷면
        [2, 3, 7], [2, 7, 6],
        # 우측
        [1, 2, 6], [1, 6, 5],
        # 좌측
        [3, 0, 4], [3, 4, 7],
    ], dtype=np.int64)

    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    mesh.visual.face_colors = np.tile(_COLORS["wall"], (len(faces), 1))
    return mesh


# ── room_to_slab ─────────────────────────────────────────────────────────────

def room_to_slab(
    room: RoomPolygon,
    scale: float,
    y_level_mm: float = 0.0,
    thickness_mm: float = 150.0,
) -> trimesh.Trimesh | None:
    """RoomPolygon → 수평 슬라브 메쉬.

    Returns None if polygon is invalid or too small.
    """
    from shapely.geometry import Polygon  # lazy import

    if len(room.vertices) < 3:
        return None

    # px → mm
    poly_mm = [(v[0] * scale, v[1] * scale) for v in room.vertices]
    try:
        poly = Polygon(poly_mm)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.area < 100:  # 0.01m² 이하는 무시
            return None
    except Exception:  # noqa: BLE001
        return None

    try:
        slab = trimesh.creation.extrude_polygon(poly, height=thickness_mm / 1000.0)
    except Exception:  # noqa: BLE001
        return None

    # 좌표 변환: Shapely는 (x, y) → Trimesh extrude는 (x, y_shapely, z)
    # img_y → 3D z = -img_y
    # 현재: slab vertices (x_mm/1000, z_trimesh, y_trimesh)
    # 목표: (3D_x, 3D_y, 3D_z) = (x_mm/1000, y_level, -z_mm/1000)
    verts = slab.vertices.copy()
    # extrude_polygon: x=shape_x, y=shape_y, z=height_axis
    # shape coords are in mm here, need to convert to m
    verts[:, 0] = verts[:, 0] / 1000.0     # x: mm → m
    verts[:, 1] = verts[:, 1] / 1000.0     # y_shapely: mm → m (will be z in 3D)
    # swap y ↔ z to go from extrude convention to 3D convention
    verts[:, [1, 2]] = verts[:, [2, 1]]
    # flip img_y → 3D_z
    verts[:, 2] = -verts[:, 1]
    verts[:, 1] = verts[:, 2]   # broken — redo properly
    # Reset and do it cleanly:
    # After extrude_polygon:  vertex = (poly_x_mm, poly_y_mm, height_m)
    # We want 3D:             (poly_x/1000, y_level_m + height_m, -poly_y/1000)
    verts = slab.vertices.copy()
    new_verts = np.zeros_like(verts)
    new_verts[:, 0] = verts[:, 0] / 1000.0         # 3D x = poly_x / 1000
    new_verts[:, 1] = verts[:, 2] + y_level_mm / 1000.0  # 3D y = height + floor level
    new_verts[:, 2] = -verts[:, 1] / 1000.0         # 3D z = -poly_y / 1000
    slab.vertices = new_verts
    slab.visual.face_colors = np.tile(_COLORS["slab"], (len(slab.faces), 1))
    return slab


# ── floor_plan_to_glb ─────────────────────────────────────────────────────────

def floor_plan_to_glb(
    graph: FloorPlanGraph,
    output_path: str | Path,
    wall_height_mm: float = 2700.0,
) -> Path:
    """FloorPlanGraph → .glb 파일 출력.

    scale_factor 가 None 이면 픽셀=mm (경고 배너용 플래그 포함).

    Returns
    -------
    Path of written .glb file.
    """
    scale = graph.scale_factor if graph.has_scale() else 1.0
    meshes: list[trimesh.Trimesh] = []

    # 1. 벽 압출
    for wall in graph.walls:
        m = wall_to_mesh(wall, scale=scale, height_mm=wall_height_mm)
        if len(m.vertices) > 0:
            meshes.append(m)

    # 2. 바닥 슬라브 + 천장 슬라브
    for room in graph.rooms:
        # 바닥
        slab = room_to_slab(room, scale=scale, y_level_mm=0.0)
        if slab is not None and len(slab.vertices) > 0:
            meshes.append(slab)
        # 천장 (벽 높이만큼 위)
        ceiling = room_to_slab(room, scale=scale,
                                y_level_mm=wall_height_mm, thickness_mm=100.0)
        if ceiling is not None and len(ceiling.vertices) > 0:
            ceiling.visual.face_colors = np.tile(
                np.array([220, 220, 220, 200], dtype=np.uint8), (len(ceiling.faces), 1)
            )
            meshes.append(ceiling)

    if not meshes:
        # 빈 씬이라도 내보내기 (에러 방지)
        scene = trimesh.Scene()
    else:
        scene = trimesh.Scene(meshes)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    scene.export(str(output_path), file_type="glb")
    return output_path


# ── 좌표계 검증 헬퍼 ──────────────────────────────────────────────────────────

def validate_mesh_bounds(
    mesh: trimesh.Trimesh,
    expected_max_m: float = 200.0,
) -> list[str]:
    """메쉬 바운딩 박스가 합리적인지 검증. 이상하면 경고 메시지 반환."""
    warnings: list[str] = []
    if len(mesh.vertices) == 0:
        warnings.append("mesh is empty")
        return warnings
    bounds = mesh.bounds
    size = bounds[1] - bounds[0]
    max_dim = float(np.max(np.abs(size)))
    if max_dim > expected_max_m:
        warnings.append(
            f"mesh dimension {max_dim:.1f}m exceeds expected {expected_max_m}m "
            f"— scale_factor may be wrong"
        )
    if max_dim < 0.01:
        warnings.append("mesh is too small — likely px unit not converted to m")
    return warnings
