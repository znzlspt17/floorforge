"""
E2E 통합 테스트 — FloorForge Blueprint 파이프라인

실행:
  pytest tests/test_blueprint_e2e.py -v
  또는 docker 내:
  docker compose run --rm gateway uv run pytest tests/test_blueprint_e2e.py -v

환경 변수 (선택):
  GATEWAY_URL  — default http://100.95.34.69:18081
  API_KEY      — API 인증 키
  TEST_PDF     — 실제 도면 PDF 경로 (없으면 합성 PNG 사용)
"""

import io
import json
import os
import time
import pytest
import requests

GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://100.95.34.69:18081")
API_KEY = os.environ.get("API_KEY", "")
TEST_PDF = os.environ.get("TEST_PDF", "")
POLL_TIMEOUT = int(os.environ.get("POLL_TIMEOUT", "180"))

HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}


# ─────────────────────────── helpers ────────────────────────────

def _make_synthetic_png() -> bytes:
    """간단한 합성 평면도 PNG (흰 바탕 + 검은 직사각형 방)."""
    try:
        import numpy as np
        import cv2

        img = np.ones((800, 600, 3), dtype=np.uint8) * 255
        # 외벽
        cv2.rectangle(img, (50, 50), (550, 750), (0, 0, 0), 8)
        # 내벽 — 방 구분
        cv2.line(img, (300, 50), (300, 750), (0, 0, 0), 4)
        cv2.line(img, (50, 400), (550, 400), (0, 0, 0), 4)
        # 개구부 — 문 흉내 (gap)
        cv2.line(img, (50, 200), (50, 260), (255, 255, 255), 10)

        _, buf = cv2.imencode(".png", img)
        return buf.tobytes()
    except ImportError:
        pass

    # Pillow fallback — 항상 유효한 PNG 반환
    from PIL import Image, ImageDraw
    import io as _io

    img = Image.new("RGB", (600, 800), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    # 외벽
    draw.rectangle([50, 50, 550, 750], outline=(0, 0, 0), width=8)
    # 내벽
    draw.line([(300, 50), (300, 750)], fill=(0, 0, 0), width=4)
    draw.line([(50, 400), (550, 400)], fill=(0, 0, 0), width=4)
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _poll_job(job_id: str, timeout: int = POLL_TIMEOUT) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = requests.get(f"{GATEWAY_URL}/api/jobs/{job_id}", headers=HEADERS, timeout=10)
        r.raise_for_status()
        data = r.json()
        status = data.get("status")
        if status in ("done", "failed"):
            return data
        time.sleep(3)
    raise TimeoutError(f"Job {job_id} 미완 (timeout={timeout}s)")


# ─────────────────────────── tests ──────────────────────────────

class TestHealth:
    def test_health_ok(self):
        r = requests.get(f"{GATEWAY_URL}/api/health", timeout=5)
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert data["components"]["postgres"] == "ok"
        assert data["components"]["redis"] == "ok"

    def test_blueprint_worker_present(self):
        r = requests.get(f"{GATEWAY_URL}/api/health", timeout=5)
        data = r.json()
        workers = data.get("workers", {})
        bp_workers = [
            v for v in workers.values()
            if "blueprint" in v.get("queues", "")
        ]
        assert len(bp_workers) >= 1, "runs:blueprint 워커가 없습니다"


class TestBlueprintJob:
    def _submit(self, payload: bytes, filename: str = "test.png") -> str:
        files = {"file": (filename, io.BytesIO(payload), "image/png")}
        data = {"adapter": "blueprint"}
        r = requests.post(
            f"{GATEWAY_URL}/api/jobs",
            headers=HEADERS,
            files=files,
            data=data,
            timeout=30,
        )
        assert r.status_code in (200, 201, 202), f"submit failed: {r.status_code} {r.text}"
        return r.json()["job_id"]

    def test_submit_and_queued(self):
        png = _make_synthetic_png()
        job_id = self._submit(png)
        assert job_id, "job_id가 비어 있음"

        r = requests.get(f"{GATEWAY_URL}/api/jobs/{job_id}", headers=HEADERS, timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert data["status"] in ("queued", "running", "done")

    @pytest.mark.slow
    def test_e2e_synthetic_png(self):
        """합성 PNG → 파이프라인 실행 → done 상태 확인"""
        png = _make_synthetic_png()
        job_id = self._submit(png, "synthetic.png")
        result = _poll_job(job_id)

        assert result["status"] == "done", (
            f"Job failed. runs: {json.dumps(result.get('runs', []), ensure_ascii=False, indent=2)}"
        )

        # 아티팩트 확인 — API 응답은 artifact_url 필드로 제공
        runs = result.get("runs", [])
        glb_keys = [
            run.get("artifact_url") for run in runs
            if run.get("artifact_url")
        ]
        assert len(glb_keys) > 0, (
            f"GLB 아티팩트 없음. runs={json.dumps(runs, ensure_ascii=False)}"
        )

    @pytest.mark.slow
    def test_e2e_real_pdf(self):
        """실제 도면 PDF (TEST_PDF 환경변수 필요)"""
        if not TEST_PDF:
            pytest.skip("TEST_PDF 환경변수 미설정")
        with open(TEST_PDF, "rb") as f:
            payload = f.read()

        files = {"file": (os.path.basename(TEST_PDF), io.BytesIO(payload), "application/pdf")}
        data = {"adapter": "blueprint"}
        r = requests.post(
            f"{GATEWAY_URL}/api/jobs",
            headers=HEADERS,
            files=files,
            data=data,
            timeout=60,
        )
        assert r.status_code in (200, 201, 202)
        job_id = r.json()["job_id"]

        result = _poll_job(job_id, timeout=300)
        assert result["status"] == "done", f"Real PDF job failed: {result}"

    # ── 실제 도면 파일 (tests/resources/) ──────────────────────────

    def _submit_file(self, filepath: str) -> str:
        """로컬 파일 경로로 도면 제출."""
        import mimetypes
        mime = mimetypes.guess_type(filepath)[0] or "application/octet-stream"
        with open(filepath, "rb") as f:
            payload = f.read()
        files = {"file": (os.path.basename(filepath), io.BytesIO(payload), mime)}
        data = {"adapter": "blueprint"}
        r = requests.post(
            f"{GATEWAY_URL}/api/jobs",
            headers=HEADERS,
            files=files,
            data=data,
            timeout=60,
        )
        assert r.status_code in (200, 201, 202), (
            f"submit failed: {r.status_code} {r.text}"
        )
        return r.json()["job_id"]

    def _assert_glb_in_artifacts(self, result: dict, label: str):
        assert result["status"] == "done", (
            f"[{label}] Job failed.\n"
            + json.dumps(result.get("runs", []), ensure_ascii=False, indent=2)
        )
        # API 응답: artifact_url 필드에 GLB 다운로드 URL이 들어있음
        runs = result.get("runs", [])
        glb_keys = [
            run.get("artifact_url") for run in runs
            if run.get("artifact_url")
        ]
        assert len(glb_keys) > 0, (
            f"[{label}] GLB 아티팩트 없음. runs={json.dumps(runs, ensure_ascii=False)}"
        )

    @pytest.mark.slow
    def test_e2e_digital_png(self):
        """CAD 스타일 디지털 도면 PNG → GLB 생성 확인"""
        filepath = os.path.join(os.path.dirname(__file__), "resources", "1-digital.png")
        if not os.path.exists(filepath):
            pytest.skip(f"파일 없음: {filepath}")
        job_id = self._submit_file(filepath)
        result = _poll_job(job_id, timeout=POLL_TIMEOUT)
        self._assert_glb_in_artifacts(result, "1-digital.png")

    @pytest.mark.slow
    def test_e2e_hand_jpg(self):
        """손그림 도면 JPG → GLB 생성 확인"""
        filepath = os.path.join(os.path.dirname(__file__), "resources", "1-hand.jpg")
        if not os.path.exists(filepath):
            pytest.skip(f"파일 없음: {filepath}")
        job_id = self._submit_file(filepath)
        result = _poll_job(job_id, timeout=POLL_TIMEOUT)
        self._assert_glb_in_artifacts(result, "1-hand.jpg")

    @pytest.mark.slow
    def test_e2e_image2_png(self):
        """도면 PNG #2 → GLB 생성 확인"""
        filepath = os.path.join(os.path.dirname(__file__), "resources", "2-image.png")
        if not os.path.exists(filepath):
            pytest.skip(f"파일 없음: {filepath}")
        job_id = self._submit_file(filepath)
        result = _poll_job(job_id, timeout=POLL_TIMEOUT)
        self._assert_glb_in_artifacts(result, "2-image.png")

    def test_invalid_file_rejected(self):
        """지원하지 않는 파일 형식 업로드 → 400"""
        files = {"file": ("test.exe", io.BytesIO(b"MZ\x90\x00"), "application/octet-stream")}
        data = {"adapter": "blueprint"}
        r = requests.post(
            f"{GATEWAY_URL}/api/jobs",
            headers=HEADERS,
            files=files,
            data=data,
            timeout=10,
        )
        # 400 또는 422 (FastAPI validation)
        assert r.status_code in (400, 422), f"expected error, got {r.status_code}"


class TestGraphUnit:
    """recognition.graph 단위 테스트 (gateway 컨테이너 내 실행 가능)"""

    def test_wall_segment_length(self):
        from recognition.graph import WallSegment
        w = WallSegment(p1=(0, 0), p2=(3, 4))
        assert abs(w.length_px - 5.0) < 1e-6

    def test_floor_plan_graph_counts(self):
        from recognition.graph import FloorPlanGraph, WallSegment, Opening, RoomPolygon
        g = FloorPlanGraph()
        g.walls.append(WallSegment((0, 0), (100, 0)))
        g.walls.append(WallSegment((100, 0), (100, 100)))
        g.openings.append(Opening(center=(50, 0), width=900.0, type="door"))
        g.rooms.append(RoomPolygon(vertices=[(0, 0), (100, 0), (100, 100), (0, 100)], label="거실"))

        assert g.wall_count() == 2
        assert len(g.openings) == 1
        assert len(g.rooms) == 1

    def test_floor_plan_graph_serialization(self):
        import json
        from recognition.graph import FloorPlanGraph, WallSegment
        g = FloorPlanGraph(scale_factor=1.5, track_used="cad")
        g.walls.append(WallSegment((0, 0), (200, 0), thickness=200.0))
        d = g.to_dict()
        g2 = FloorPlanGraph.from_dict(d)

        assert g2.scale_factor == 1.5
        assert g2.track_used == "cad"
        assert g2.wall_count() == 1
        assert abs(g2.walls[0].length_px - 200.0) < 1e-6
