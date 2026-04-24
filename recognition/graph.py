"""FloorPlanGraph — 도면 인식 결과의 중간 표현(IR).

WallSegment / Opening / RoomPolygon 을 하나의 그래프 구조로 통합하고
scale_factor(px→mm)와 치수 딕셔너리를 함께 보관한다.

단위 규약
---------
- 좌표 (p1, p2, center, vertices): **픽셀(px)** — 원본 이미지 기준
- 두께·너비·치수: **mm**
- scale_factor: px → mm 변환 계수 (= mm / px)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass
class WallSegment:
    """벽 하나의 중심선 선분."""
    p1: tuple[float, float]        # 시작점 (px)
    p2: tuple[float, float]        # 끝점   (px)
    thickness: float = 150.0       # 두께 (mm) — OCR/페어링 전까진 기본값
    material: str = "unknown"      # 재질 이름

    @property
    def length_px(self) -> float:
        dx = self.p2[0] - self.p1[0]
        dy = self.p2[1] - self.p1[1]
        return (dx * dx + dy * dy) ** 0.5

    def length_mm(self, scale: float) -> float:
        return self.length_px * scale


@dataclass
class Opening:
    """문(door) 또는 창문(window)."""
    center: tuple[float, float]    # 중심점 (px)
    width: float                   # 너비 (mm)
    type: Literal["door", "window"]
    confidence: float = 1.0        # 0~1 (갭+심볼 합의 신뢰도)


@dataclass
class RoomPolygon:
    """방 하나의 경계 폴리곤."""
    vertices: list[tuple[float, float]]  # 순서대로 px 좌표
    label: str | None = None             # 방 이름 (OCR 추출 시)

    def area_px2(self) -> float:
        """Shoelace 공식으로 픽셀² 면적."""
        n = len(self.vertices)
        if n < 3:
            return 0.0
        s = 0.0
        for i in range(n):
            x1, y1 = self.vertices[i]
            x2, y2 = self.vertices[(i + 1) % n]
            s += x1 * y2 - x2 * y1
        return abs(s) / 2.0


@dataclass
class FloorPlanGraph:
    """도면 인식 결과 전체를 담는 중간 표현."""
    walls: list[WallSegment] = field(default_factory=list)
    openings: list[Opening] = field(default_factory=list)
    rooms: list[RoomPolygon] = field(default_factory=list)
    dimensions: dict[str, float] = field(default_factory=dict)  # mm 단위
    scale_factor: float | None = None   # px → mm (None=미결정)
    track_used: Literal["cad", "sketch", "pdf_native"] = "cad"
    warnings: list[str] = field(default_factory=list)

    # ── 편의 프로퍼티 ──────────────────────────────────────────────

    def wall_count(self) -> int:
        return len(self.walls)

    def has_scale(self) -> bool:
        return self.scale_factor is not None and self.scale_factor > 0

    def add_warning(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)

    # ── 직렬화 ────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "track_used": self.track_used,
            "scale_factor": self.scale_factor,
            "warnings": self.warnings,
            "walls": [
                {
                    "p1": list(w.p1),
                    "p2": list(w.p2),
                    "thickness": w.thickness,
                    "material": w.material,
                }
                for w in self.walls
            ],
            "openings": [
                {
                    "center": list(o.center),
                    "width": o.width,
                    "type": o.type,
                    "confidence": o.confidence,
                }
                for o in self.openings
            ],
            "rooms": [
                {
                    "vertices": [list(v) for v in r.vertices],
                    "label": r.label,
                }
                for r in self.rooms
            ],
            "dimensions": self.dimensions,
        }

    def save_json(self, path: Path | str) -> Path:
        p = Path(path)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    @classmethod
    def from_dict(cls, d: dict) -> "FloorPlanGraph":
        g = cls(
            track_used=d.get("track_used", "cad"),
            scale_factor=d.get("scale_factor"),
            warnings=d.get("warnings", []),
            dimensions=d.get("dimensions", {}),
        )
        for w in d.get("walls", []):
            g.walls.append(WallSegment(
                p1=tuple(w["p1"]),
                p2=tuple(w["p2"]),
                thickness=w.get("thickness", 150.0),
                material=w.get("material", "unknown"),
            ))
        for o in d.get("openings", []):
            g.openings.append(Opening(
                center=tuple(o["center"]),
                width=o["width"],
                type=o["type"],
                confidence=o.get("confidence", 1.0),
            ))
        for r in d.get("rooms", []):
            g.rooms.append(RoomPolygon(
                vertices=[tuple(v) for v in r["vertices"]],
                label=r.get("label"),
            ))
        return g
