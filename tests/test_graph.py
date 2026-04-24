"""Day 2 — FloorPlanGraph 데이터클래스 테스트."""
import json
import tempfile
from pathlib import Path

import pytest

from recognition.graph import (
    FloorPlanGraph,
    Opening,
    RoomPolygon,
    WallSegment,
)


class TestWallSegment:
    def test_length_px(self):
        w = WallSegment(p1=(0, 0), p2=(300, 400))
        assert w.length_px == pytest.approx(500.0)

    def test_length_mm(self):
        w = WallSegment(p1=(0, 0), p2=(100, 0))
        # scale_factor = 0.5 → 50mm
        assert w.length_mm(0.5) == pytest.approx(50.0)

    def test_defaults(self):
        w = WallSegment(p1=(0, 0), p2=(1, 1))
        assert w.thickness == 150.0
        assert w.material == "unknown"


class TestOpening:
    def test_fields(self):
        o = Opening(center=(100, 200), width=900.0, type="door")
        assert o.type == "door"
        assert o.confidence == 1.0


class TestRoomPolygon:
    def test_area_square(self):
        r = RoomPolygon(vertices=[(0, 0), (100, 0), (100, 100), (0, 100)])
        assert r.area_px2() == pytest.approx(10000.0)

    def test_area_too_small(self):
        r = RoomPolygon(vertices=[(0, 0), (1, 0)])
        assert r.area_px2() == 0.0

    def test_label_none(self):
        r = RoomPolygon(vertices=[(0, 0)])
        assert r.label is None


class TestFloorPlanGraph:
    def _make_graph(self) -> FloorPlanGraph:
        g = FloorPlanGraph(scale_factor=0.5, track_used="cad")
        g.walls.append(WallSegment(p1=(0, 0), p2=(100, 0), thickness=200.0, material="concrete"))
        g.openings.append(Opening(center=(50, 0), width=900.0, type="door"))
        g.rooms.append(RoomPolygon(vertices=[(0, 0), (100, 0), (100, 80), (0, 80)], label="거실"))
        g.dimensions["width"] = 5000.0
        return g

    def test_wall_count(self):
        g = self._make_graph()
        assert g.wall_count() == 1

    def test_has_scale(self):
        g = self._make_graph()
        assert g.has_scale() is True

    def test_has_scale_none(self):
        g = FloorPlanGraph()
        assert g.has_scale() is False

    def test_add_warning_dedup(self):
        g = FloorPlanGraph()
        g.add_warning("scale_factor_fallback")
        g.add_warning("scale_factor_fallback")
        assert len(g.warnings) == 1

    def test_to_dict_round_trip(self):
        g = self._make_graph()
        d = g.to_dict()
        g2 = FloorPlanGraph.from_dict(d)
        assert len(g2.walls) == 1
        assert g2.walls[0].p1 == (0, 0)
        assert g2.walls[0].material == "concrete"
        assert len(g2.openings) == 1
        assert g2.openings[0].type == "door"
        assert len(g2.rooms) == 1
        assert g2.rooms[0].label == "거실"
        assert g2.scale_factor == pytest.approx(0.5)
        assert g2.track_used == "cad"

    def test_save_json(self, tmp_path):
        g = self._make_graph()
        p = g.save_json(tmp_path / "graph.json")
        assert p.exists()
        loaded = json.loads(p.read_text())
        assert loaded["track_used"] == "cad"
        assert len(loaded["walls"]) == 1
