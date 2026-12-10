from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from math import ceil
from typing import TYPE_CHECKING, TypedDict

import FreeCAD as App

from .protocol import CommandError

if TYPE_CHECKING:
    from .protocol.cam import ThreeAxisOptions

ROUGHING = {"rough_3d", "pocket_3d"}
FINISHING = {"surface_3d", "waterline", "planar_surface"}
SURFACE_PATTERNS = {
    "line": "Line",
    "zigzag": "ZigZag",
    "circular": "Circular",
    "circular_zigzag": "CircularZigZag",
    "offset": "Offset",
    "spiral": "Spiral",
}
WATERLINE_ALGORITHMS = {
    "drop_cutter": "OCL Dropcutter",
    "adaptive": "OCL Adaptive",
    "experimental": "Experimental",
}
PLANAR_STRATEGIES = {
    "surface_scan": "SurfaceScan",
    "waterline": "Waterline",
    "z_level_hybrid": "ZLevelHybrid",
}
Z_LEVEL_PATTERNS = {
    "none": "None",
    "line": "Line",
    "zigzag": "ZigZag",
    "offset": "Offset",
    "adaptive": "Adaptive",
    "grid": "Grid",
}


class Settings(TypedDict, total=False):
    radial_stock_mm: float
    axial_stock_mm: float
    rest_machining: bool
    surface_pattern: str
    waterline_algorithm: str
    planar_strategy: str
    z_level_pattern: str
    adaptive_sampling: bool
    sample_interval_mm: float
    finishing_offset_mm: float


def finishing_strategies() -> list[str]:
    try:
        import_module("Path")
    except (ImportError, OSError):
        return []
    strategies = []
    planar = find_spec("Path.Op.PlanarSurface") is not None
    if planar:
        strategies.append("planar_z_level_hybrid")
    try:
        try:
            ocl = import_module("ocl")
        except ImportError:
            ocl = import_module("opencamlib")
    except (ImportError, OSError):
        return strategies
    strategies.append("waterline_experimental")
    if hasattr(ocl, "PathDropCutter"):
        strategies.extend(("surface_3d", "waterline_drop_cutter"))
        if planar:
            strategies.append("planar_surface_scan")
    if planar and hasattr(ocl, "Waterline"):
        strategies.append("planar_waterline")
    if planar and hasattr(ocl, "AdaptivePathDropCutter"):
        strategies.append("planar_surface_scan_adaptive")
    if hasattr(ocl, "AdaptiveWaterline"):
        strategies.append("waterline_adaptive")
        if planar:
            strategies.append("planar_waterline_adaptive")
    return strategies


def check_strategy(
    kind: str,
    algorithm: str = "drop_cutter",
    planar_strategy: str = "surface_scan",
    *,
    adaptive_sampling: bool = False,
) -> None:
    strategy = {
        "waterline": f"waterline_{algorithm}",
        "planar_surface": f"planar_{planar_strategy}",
    }.get(kind, kind)
    if kind == "planar_surface" and adaptive_sampling:
        strategy += "_adaptive"
    if strategy not in finishing_strategies():
        raise CommandError(
            "cam_operation_unavailable",
            f"{strategy} is unavailable in this FreeCAD build. Check inspect_capabilities for finishing and OpenCAMLib support.",
        )


def check_sampling(
    x_length: float, y_length: float, interval: float, *, levels: int = 1
) -> None:
    if not 0.05 <= interval <= 5 or (
        (ceil(x_length / interval) + 1) * (ceil(y_length / interval) + 1) * levels
        > 2_000_000
    ):
        raise CommandError(
            "cam_sampling_limit",
            "Use a larger finishing sample interval or a smaller setup model.",
        )


def configure(op: App.DocumentObject, kind: str, options: ThreeAxisOptions) -> None:
    if kind in ROUGHING:
        op.ModelAwareExperiment = True
        op.ZStockToLeave = options.axial_stock_mm or 0
    if kind in ROUGHING or kind == "adaptive":
        op.Side = "Inside"
        op.OperationType = "Clearing"
        op.StockToLeave = options.radial_stock_mm or 0
    if hasattr(op, "UseRestMachining"):
        op.UseRestMachining = options.rest_machining or False
    if kind in FINISHING:
        interval = options.sample_interval_mm or 1
        op.SampleInterval = interval
        op.DepthOffset = options.finishing_offset_mm or 0
        if kind == "planar_surface":
            strategy = options.planar_strategy or "surface_scan"
            op.Strategy = PLANAR_STRATEGIES[strategy]
            op.AdaptiveSampling = options.adaptive_sampling or False
            op.MinSampleInterval = interval / 4
            op.LayerMode = "Single-pass" if strategy == "surface_scan" else "Multi-pass"
            op.CutPattern = SURFACE_PATTERNS[options.surface_pattern or "line"]
            op.CutPatternZLevel = Z_LEVEL_PATTERNS[options.z_level_pattern or "none"]
            return
        op.BoundaryEnforcement = True
        op.OptimizeStepOverTransitions = False
        if kind == "surface_3d":
            op.ScanType = "Planar"
            op.LayerMode = "Single-pass"
            op.CutPattern = SURFACE_PATTERNS[options.surface_pattern or "line"]
        else:
            op.Algorithm = WATERLINE_ALGORITHMS[
                options.waterline_algorithm or "drop_cutter"
            ]
            op.LayerMode = "Multi-pass"
            op.MinSampleInterval = interval / 4


def settings(op: App.DocumentObject, kind: str) -> Settings:
    result: Settings = {}
    if kind in ROUGHING or (kind == "adaptive" and op.StockToLeave.Value):
        result["radial_stock_mm"] = op.StockToLeave.Value
    if kind in ROUGHING:
        result["axial_stock_mm"] = op.ZStockToLeave.Value
    if getattr(op, "UseRestMachining", False):
        result["rest_machining"] = True
    if kind == "planar_surface" and getattr(op, "CadelaExplicit3D", False):
        strategy = next(
            (key for key, value in PLANAR_STRATEGIES.items() if value == op.Strategy),
            "surface_scan",
        )
        result["planar_strategy"] = strategy
        result["sample_interval_mm"] = op.SampleInterval.Value
        result["finishing_offset_mm"] = op.DepthOffset.Value
        if strategy == "z_level_hybrid":
            result["z_level_pattern"] = next(
                (
                    key
                    for key, value in Z_LEVEL_PATTERNS.items()
                    if value == op.CutPatternZLevel
                ),
                "none",
            )
        else:
            result["adaptive_sampling"] = op.AdaptiveSampling
            if strategy == "surface_scan":
                result["surface_pattern"] = next(
                    (
                        key
                        for key, value in SURFACE_PATTERNS.items()
                        if value == op.CutPattern
                    ),
                    "line",
                )
    elif kind in FINISHING - {"planar_surface"}:
        result["sample_interval_mm"] = op.SampleInterval.Value
        result["finishing_offset_mm"] = op.DepthOffset.Value
        if kind == "surface_3d":
            result["surface_pattern"] = next(
                (
                    key
                    for key, value in SURFACE_PATTERNS.items()
                    if value == op.CutPattern
                ),
                "line",
            )
        else:
            result["waterline_algorithm"] = next(
                (
                    key
                    for key, value in WATERLINE_ALGORITHMS.items()
                    if value == op.Algorithm
                ),
                "drop_cutter",
            )
    return result
