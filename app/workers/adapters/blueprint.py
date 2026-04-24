"""BlueprintAdapter — 도면(이미지/PDF) → 3D .glb 변환 어댑터.

파이프라인:
① PDF-native 직접 추출 시도 (벡터 경로 100개+)
② 이미지 분류 (CAD vs 손그림)
③ 전처리 (deskew, 업스케일, 이진화, thinning)
④ CAD 트랙 인식 (Hough + DBSCAN + 벽페어링 + 개구부)
⑤ OCR scale_factor 보강
⑥ 3D 생성 → .glb 출력
⑦ FloorPlanGraph JSON 저장 → artifact 등록
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from app.workers.adapters import register
from app.workers.base import AdapterInput, AdapterResult, BaseAdapter

# ── 파이프라인 단계별 시각화 헬퍼 ────────────────────────────────────────────

_STEP_ROOM_COLORS = [
    (255, 100, 100), (100, 255, 100), (100, 100, 255),
    (255, 220,  60), (200,  60, 255), ( 60, 220, 200),
]


def _save_step(work_dir: Path, step_num: int, name: str, img: np.ndarray) -> dict:
    """단계 이미지를 저장하고 artifact dict 반환."""
    kind = f"pipeline_step_{step_num:02d}_{name}"
    path = work_dir / f"step_{step_num:02d}_{name}.png"
    cv2.imwrite(str(path), img)
    return {"kind": kind, "local_path": path, "mime": "image/png"}


def _vis_classify(image: np.ndarray, track: str, confidence: float) -> np.ndarray:
    vis = image.copy()
    h, w = vis.shape[:2]
    label = f"Track: {track.upper()}  ({confidence:.0%})"
    overlay = vis.copy()
    cv2.rectangle(overlay, (8, 8), (min(w - 8, 440), 68), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, vis, 0.45, 0, vis)
    cv2.putText(vis, label, (18, 50), cv2.FONT_HERSHEY_SIMPLEX,
                1.1, (0, 240, 80), 2, cv2.LINE_AA)
    return vis


def _vis_walls(binary: np.ndarray, walls: list) -> np.ndarray:
    vis = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if binary.ndim == 2 else binary.copy()
    for wall in walls:
        x1, y1 = int(wall.p1[0]), int(wall.p1[1])
        x2, y2 = int(wall.p2[0]), int(wall.p2[1])
        cv2.line(vis, (x1, y1), (x2, y2), (0, 120, 255), 3, cv2.LINE_AA)
        cv2.circle(vis, (x1, y1), 4, (0, 220, 255), -1)
        cv2.circle(vis, (x2, y2), 4, (0, 220, 255), -1)
    h, _ = vis.shape[:2]
    cv2.putText(vis, f"Walls: {len(walls)}", (18, h - 18),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 120, 255), 2, cv2.LINE_AA)
    return vis


def _vis_rooms(binary: np.ndarray, walls: list, rooms: list) -> np.ndarray:
    vis = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if binary.ndim == 2 else binary.copy()
    for i, room in enumerate(rooms):
        pts = np.array([[int(v[0]), int(v[1])] for v in room.vertices], dtype=np.int32)
        if len(pts) >= 3:
            color = _STEP_ROOM_COLORS[i % len(_STEP_ROOM_COLORS)]
            overlay = vis.copy()
            cv2.fillPoly(overlay, [pts], color)
            cv2.addWeighted(overlay, 0.35, vis, 0.65, 0, vis)
            cv2.polylines(vis, [pts], True, color, 2, cv2.LINE_AA)
    for wall in walls:
        x1, y1 = int(wall.p1[0]), int(wall.p1[1])
        x2, y2 = int(wall.p2[0]), int(wall.p2[1])
        cv2.line(vis, (x1, y1), (x2, y2), (210, 210, 210), 2, cv2.LINE_AA)
    h, _ = vis.shape[:2]
    cv2.putText(vis, f"Rooms: {len(rooms)}", (18, h - 18),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    return vis


def _vis_ocr(image: np.ndarray, graph) -> np.ndarray:  # type: ignore[type-arg]
    vis = image.copy()
    h, w = vis.shape[:2]
    overlay = vis.copy()
    cv2.rectangle(overlay, (8, 8), (min(w - 8, 540), 108), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, vis, 0.45, 0, vis)
    sf = graph.scale_factor
    sf_text = f"scale_factor: {sf:.3f} mm/px" if sf else "scale_factor: unknown"
    dims_text = f"dimensions: {len(graph.dimensions)} items"
    warns_text = "warnings: " + (", ".join(graph.warnings[:3]) if graph.warnings else "none")
    cv2.putText(vis, sf_text,    (18, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.82, (0, 220, 255), 2, cv2.LINE_AA)
    cv2.putText(vis, dims_text,  (18, 66), cv2.FONT_HERSHEY_SIMPLEX, 0.70, (200, 200, 200), 1, cv2.LINE_AA)
    cv2.putText(vis, warns_text, (18, 92), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (180, 180, 100), 1, cv2.LINE_AA)
    return vis


class BlueprintAdapter(BaseAdapter):
    name = "blueprint"
    requires_gpus = 0
    profile: Literal["light", "mid", "heavy"] = "mid"
    approx_size_gb: float = 0.5
    min_vram_gb: int = 0

    def warmup(self) -> None:
        """필요 패키지 import 체크 (실패 시 경고만)."""
        try:
            import cv2  # noqa: F401
            import trimesh  # noqa: F401
            import shapely  # noqa: F401
        except ImportError as e:
            import structlog
            structlog.get_logger().warning("blueprint.warmup.import_missing", error=str(e))

    def run(self, inp: AdapterInput) -> AdapterResult:  # type: ignore[override]
        from recognition.classify import classify_drawing
        from recognition.preprocess import pdf_to_image, preprocess
        from recognition.cad_track import cad_track
        from recognition.ocr import enrich_with_ocr, extract_pdf_native
        from generation.mesh import floor_plan_to_glb

        image_path: Path = inp["image_path"]
        work_dir: Path = inp.get("work_dir", image_path.parent)
        params: dict = inp.get("params", {})
        logger = inp.get("logger")

        wall_height_mm: float = float(params.get("wall_height_mm", 2700))
        track_hint: str = params.get("track_hint", "auto")

        t0 = time.monotonic()

        # ── 1. 이미지 로드 ──────────────────────────────────────────────────
        mime = params.get("mime", "")
        is_pdf = str(image_path).endswith(".pdf") or "pdf" in mime

        image: np.ndarray | None = None
        graph = None

        if is_pdf:
            # PDF-native 시도
            graph = extract_pdf_native(image_path)
            if graph is None:
                # 래스터 폴백
                try:
                    image = pdf_to_image(image_path, dpi=300)
                except Exception:  # noqa: BLE001
                    if logger:
                        logger.warning("blueprint.pdf_raster_failed")
                    image = None

        if image is None and not is_pdf:
            raw = image_path.read_bytes()
            arr = np.frombuffer(raw, dtype=np.uint8)
            image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError(f"이미지 로드 실패: {image_path}")

        # ── 2. 인식 파이프라인 (PDF-native가 아닌 경우) ─────────────────────
        if graph is None and image is not None:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image

            # 분류
            clf = classify_drawing(image)
            effective_track = clf.track
            if track_hint in ("cad", "sketch"):
                effective_track = track_hint  # type: ignore[assignment]

            if logger:
                logger.info("blueprint.classify", track=effective_track,
                            confidence=round(clf.confidence, 3))

            # ── pipeline step 수집 (이후 단계별 append)
            pipeline_steps: list[dict] = []
            try:
                pipeline_steps.append(_save_step(work_dir, 1, "original", image))
                pipeline_steps.append(_save_step(work_dir, 2, "classify",
                                                  _vis_classify(image, effective_track, clf.confidence)))
            except Exception:  # noqa: BLE001
                pass

            # 전처리
            binary, skew = preprocess(image, effective_track)

            # 저장 (prepped.png → runner가 자동 수집)
            prepped_path = work_dir / "prepped.png"
            cv2.imwrite(str(prepped_path), binary)

            try:
                vis_pre = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if binary.ndim == 2 else binary.copy()
                pipeline_steps.append(_save_step(work_dir, 3, "preprocess", vis_pre))
            except Exception:  # noqa: BLE001
                pass

            # CAD 트랙 (손그림은 동일 파이프라인으로 처리, v2에서 분리)
            gray_orig = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
            # binary와 해상도/회전 동기화: deskew 각도 적용 + 업스케일 맞춤
            if abs(skew) >= 0.5:
                h_g, w_g = gray_orig.shape
                M = cv2.getRotationMatrix2D((w_g / 2, h_g / 2), skew, 1.0)
                gray_orig = cv2.warpAffine(gray_orig, M, (w_g, h_g),
                                           flags=cv2.INTER_CUBIC,
                                           borderMode=cv2.BORDER_REPLICATE)
            if gray_orig.shape[:2] != binary.shape[:2]:
                gray_orig = cv2.resize(gray_orig, (binary.shape[1], binary.shape[0]),
                                       interpolation=cv2.INTER_CUBIC)
            graph = cad_track(binary, binary.shape, scale=1.0,
                               gray_image=gray_orig, track=effective_track)
            graph.track_used = effective_track

            try:
                pipeline_steps.append(_save_step(work_dir, 4, "walls",
                                                  _vis_walls(binary, graph.walls)))
                pipeline_steps.append(_save_step(work_dir, 5, "rooms",
                                                  _vis_rooms(binary, graph.walls, graph.rooms)))
            except Exception:  # noqa: BLE001
                pass

            # OCR scale_factor 보강
            graph = enrich_with_ocr(image, binary, graph)

            try:
                pipeline_steps.append(_save_step(work_dir, 6, "ocr",
                                                  _vis_ocr(image, graph)))
            except Exception:  # noqa: BLE001
                pass

        else:
            pipeline_steps = []

        if graph is None:
            raise RuntimeError("도면 인식 실패: graph is None")

        if logger:
            logger.info("blueprint.graph_built",
                        walls=graph.wall_count(),
                        scale_factor=graph.scale_factor,
                        warnings=graph.warnings)

        # ── 3. 3D 생성 ───────────────────────────────────────────────────────
        glb_path = work_dir / "floor_plan.glb"
        floor_plan_to_glb(graph, output_path=glb_path, wall_height_mm=wall_height_mm)

        # ── 4. graph.json 저장 ───────────────────────────────────────────────
        graph_json_path = work_dir / "graph.json"
        graph.save_json(graph_json_path)

        elapsed_ms = int((time.monotonic() - t0) * 1000)

        # GLB 메시 vertex/face 수 집계
        mesh_vertices = 0
        mesh_faces = 0
        try:
            import trimesh as _trimesh
            _scene = _trimesh.load(str(glb_path))
            if hasattr(_scene, "geometry"):
                mesh_vertices = sum(len(g.vertices) for g in _scene.geometry.values())
                mesh_faces = sum(len(g.faces) for g in _scene.geometry.values())
            elif hasattr(_scene, "vertices"):
                mesh_vertices = len(_scene.vertices)
                mesh_faces = len(_scene.faces)
        except Exception:
            pass

        artifacts = [
            {
                "kind": "mesh_glb",
                "local_path": glb_path,
                "mime": "model/gltf-binary",
            },
            {
                "kind": "log",
                "local_path": graph_json_path,
                "mime": "application/json",
            },
            *pipeline_steps,
        ]

        return AdapterResult(
            artifacts=artifacts,
            metrics={
                "elapsed_ms": elapsed_ms,
                "mesh_vertices": mesh_vertices,
                "mesh_faces": mesh_faces,
            },
        )


@register("blueprint")
def _() -> BlueprintAdapter:
    return BlueprintAdapter()
