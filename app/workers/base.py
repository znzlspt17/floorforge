"""BaseAdapter 인터페이스 (workflow.md §9.10.1)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Protocol, TypedDict, runtime_checkable

import structlog


class AdapterInput(TypedDict, total=False):
    image_path: Path
    params: dict
    work_dir: Path
    run_id: str
    logger: structlog.stdlib.BoundLogger
    extra_image_paths: list[Path]


ArtifactKind = Literal[
    "mesh_glb",
    "mesh_ply",
    "point_ply",
    "gaussians_ply",
    "input_preprocessed",
    "thumbnail",
    "log",
]


class Artifact(TypedDict):
    kind: ArtifactKind
    local_path: Path
    mime: str


class AdapterMetrics(TypedDict, total=False):
    elapsed_ms: int
    vram_peak_mb: int
    mesh_vertices: int
    mesh_faces: int
    surface_method: str  # VGGT 전용


class AdapterResult(TypedDict):
    artifacts: list[Artifact]
    metrics: AdapterMetrics


@runtime_checkable
class BaseAdapter(Protocol):
    name: str
    requires_gpus: int            # 1 | 2
    profile: Literal["light", "mid", "heavy"]
    approx_size_gb: float
    min_vram_gb: int

    def warmup(self) -> None: ...
    def run(self, inp: AdapterInput) -> AdapterResult: ...
