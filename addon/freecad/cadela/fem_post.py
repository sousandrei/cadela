from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from importlib import import_module
from math import cos, hypot, tau
from time import monotonic
from typing import Any, TypedDict

import FreeCAD as App

try:
    from PySide6.QtCore import QTimer
except ImportError:
    from PySide2.QtCore import QTimer

from . import document_files, fem_frames, fem_results
from .native import require_document, require_object, undoable_transaction
from .protocol import CommandError
from .protocol import fem as fem_requests
from .protocol import fem_post as requests

FIELDS: dict[requests.Field, tuple[str, str, str]] = {
    "displacement": ("Displacement", "displacement_mm", "mm"),
    "mode_shape": ("Displacement", "mode_shape", "solver_normalized"),
    "von_mises": ("von Mises Stress", "von_mises_mpa", "MPa"),
    "temperature": ("Temperature", "temperature_k", "K"),
}
NATIVE_VALUES: dict[requests.Field, tuple[float, str]] = {
    "displacement": (1000.0, "m"),
    "mode_shape": (1000.0, "1"),
    "von_mises": (1e-6, "Pa"),
    "temperature": (1.0, "K"),
}


class Pipeline(TypedDict):
    document_id: str
    pipeline_id: str
    output_id: str
    result_ids: list[str]
    filter_ids: list[str]
    run_id: str
    input_revision: str
    mesh_revision: str
    gmsh_version: str
    calculix_version: str
    element_order: int
    field: requests.Field
    unit: str
    displayed_field: str
    visible: bool
    frame: fem_frames.Frame | None
    frame_index: int
    frame_count: int
    point_count: int
    cell_count: int
    bounds_mm: tuple[float, ...] | None
    playing: bool
    stale: bool


@dataclass
class Playback:
    pipeline: App.DocumentObject
    index: int
    interval: float
    due: float


@dataclass(frozen=True)
class ModePlayback:
    pipeline: App.DocumentObject
    warp: App.DocumentObject
    warp_id: str
    factor: float
    started: float
    period: float


class _PlaybackObserver:
    def slotStartSaveDocument(self, document: App.Document, _path: str) -> None:
        for key in list(_playing):
            if key[0] == document.Name and isinstance(_playing[key], ModePlayback):
                _cancel_playback(key)


_playing: dict[tuple[str, str], Playback | ModePlayback] = {}
_timer: QTimer | None = None
_observer = _PlaybackObserver()


@cache
def available() -> bool:
    if "BUILD_FEM_VTK_PYTHON" not in getattr(App, "__cmake__", ()):
        return False
    try:
        native = import_module("Fem")
        core = import_module("vtkmodules.vtkCommonCore")
        if native.getVtkVersion() != core.vtkVersion.GetVTKVersion():
            return False
        if not native.isVtkCompatible(core.vtkBitArray()):
            return False
        import_module("vtkmodules.vtkCommonDataModel")
    except (AttributeError, ImportError, RuntimeError):
        return False
    return True


def _require_vtk() -> None:
    if not available():
        raise CommandError(
            "fem_post_unavailable",
            "Use a FreeCAD build with compatible native FEM and VTK Python bindings.",
        )


def _require_pipeline(args: requests.Inspect) -> App.DocumentObject:
    _require_vtk()
    obj = require_object(require_document(args.document_id), args.pipeline_id)
    if obj.TypeId != "Fem::FemPostPipeline" or not hasattr(obj, "CadelaResultSources"):
        raise CommandError(
            "invalid_fem_pipeline", "Select a Cadela FEM result pipeline."
        )
    return obj


def _output(pipeline: App.DocumentObject) -> App.DocumentObject:
    return pipeline.getLastPostObject() or pipeline


def _dataset(output: App.DocumentObject) -> Any:
    data = output.getDataSet()
    if data is None:
        raise CommandError(
            "fem_post_unavailable", "FreeCAD could not evaluate this pipeline."
        )
    return data


def _frame_index(pipeline: App.DocumentObject) -> int:
    if len(pipeline.CadelaResultIds) <= 1:
        return 0
    return pipeline.getEnumerationsOfProperty("Frame").index(pipeline.Frame)


def _info(pipeline: App.DocumentObject) -> Pipeline:
    result_ids = pipeline.CadelaResultIds
    sources = {source.Name: source for source in pipeline.CadelaResultSources}
    index = _frame_index(pipeline)
    result = sources.get(result_ids[index])
    output = _output(pipeline)
    data = _dataset(output)
    points = data.GetNumberOfPoints()
    return {
        "document_id": pipeline.Document.Name,
        "pipeline_id": pipeline.Name,
        "output_id": output.Name,
        "result_ids": result_ids,
        "filter_ids": [obj.Name for obj in pipeline.getFilter()],
        "run_id": pipeline.CadelaRunId,
        "input_revision": pipeline.CadelaInputRevision,
        "mesh_revision": pipeline.CadelaMeshRevision,
        "gmsh_version": pipeline.CadelaGmshVersion,
        "calculix_version": pipeline.CadelaCalculixVersion,
        "element_order": pipeline.CadelaElementOrder,
        "field": pipeline.CadelaField,
        "unit": FIELDS[pipeline.CadelaField][2],
        "displayed_field": output.ViewObject.Field,
        "visible": output.ViewObject.Visibility,
        "frame": fem_results._frame(result) if result is not None else None,
        "frame_index": index,
        "frame_count": len(result_ids),
        "point_count": points,
        "cell_count": data.GetNumberOfCells(),
        "bounds_mm": tuple(data.GetBounds()) if points else None,
        "playing": (pipeline.Document.Name, pipeline.Name) in _playing,
        "stale": any(
            name not in sources or fem_results._stale(sources[name])
            for name in result_ids
        ),
    }


def _load_frames(
    pipeline: App.DocumentObject, results: list[App.DocumentObject]
) -> None:
    if len(results) == 1:
        pipeline.load(results[0])
        return
    frames = [fem_results._frame(obj) for obj in results]
    if any(frame is None for frame in frames):
        raise CommandError(
            "invalid_fem_pipeline",
            "Save explicit frames from one run before creating a series.",
        )
    timed = all(frame is not None and frame["kind"] == "increment" for frame in frames)
    values = [
        frame["time_s" if timed else "mode"] for frame in frames if frame is not None
    ]
    if any(value is None for value in values) or len(set(values)) != len(results):
        raise CommandError(
            "invalid_fem_pipeline", "Choose distinct time steps or modes from one run."
        )
    pairs = sorted(
        (float(value), obj)
        for value, obj in zip(values, results, strict=True)
        if value is not None
    )
    results[:] = [obj for _, obj in pairs]
    pipeline.load(
        results,
        [value for value, _ in pairs],
        App.Units.Unit("s" if timed else ""),
        "Time" if timed else "Mode",
    )
    labels = pipeline.getEnumerationsOfProperty("Frame")
    if len(set(labels)) != len(results):
        pipeline.load(
            results, list(range(1, len(results) + 1)), App.Units.Unit(""), "Frame"
        )


def _add_filter(
    pipeline: App.DocumentObject, kind: str, name: str
) -> App.DocumentObject:
    obj = pipeline.Document.addObject(kind, name)
    pipeline.addObject(obj)
    return obj


def _refresh(pipeline: App.DocumentObject) -> None:
    pipeline.recomputeChildren()
    pipeline.Document.recompute()


def _display(pipeline: App.DocumentObject) -> None:
    output = _output(pipeline)
    field = FIELDS[pipeline.CadelaField][0]
    output.ViewObject.DisplayMode = "Surface"
    if _dataset(output).GetNumberOfPoints():
        output.ViewObject.Field = field
    pipeline.ViewObject.updateColorBars()


def create(args: requests.Create) -> Pipeline:
    _require_vtk()
    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    results = [
        fem_results._saved(fem_requests.InspectSavedFemResult(args.document_id, name))
        for name in args.result_ids
    ]
    first = results[0]
    array, saved_field, _ = FIELDS[args.field]
    for obj in results:
        if (
            obj.CadelaRunId != first.CadelaRunId
            or obj.CadelaMeshRevision != first.CadelaMeshRevision
            or obj.CadelaInputRevision != first.CadelaInputRevision
            or saved_field
            not in getattr(
                obj, "CadelaFrameFields", ["displacement_mm", "von_mises_mpa"]
            )
        ):
            raise CommandError(
                "invalid_fem_pipeline",
                "Choose saved frames from one run that contain the requested field.",
            )
        if args.warp_scale is not None and not (
            obj.DisplacementVectors
            and (obj.Eigenmode > 0) == (args.field == "mode_shape")
        ):
            raise CommandError(
                "invalid_fem_pipeline",
                "Warping requires a compatible displacement or mode vector.",
            )
    with undoable_transaction(document, "Create FEM result pipeline"):
        pipeline = document.addObject("Fem::FemPostPipeline", "CadelaFemPipeline")
        _load_frames(pipeline, results)
        for kind, name, value in (
            ("LinkList", "CadelaResultSources", results),
            ("StringList", "CadelaResultIds", [obj.Name for obj in results]),
            ("String", "CadelaRunId", first.CadelaRunId),
            ("String", "CadelaInputRevision", first.CadelaInputRevision),
            ("String", "CadelaMeshRevision", first.CadelaMeshRevision),
            ("String", "CadelaGmshVersion", first.CadelaGmshVersion),
            ("String", "CadelaCalculixVersion", first.CadelaCalculixVersion),
            ("Integer", "CadelaElementOrder", first.CadelaElementOrder),
            ("String", "CadelaField", args.field),
        ):
            pipeline.addProperty(f"App::Property{kind}", name, "Cadela")
            setattr(pipeline, name, value)
            pipeline.setEditorMode(name, 1)
        _refresh(pipeline)
        if not _dataset(pipeline).GetPointData().GetArray(array):
            raise CommandError(
                "fem_post_unavailable",
                "The native result pipeline did not load the requested field.",
            )
        if args.warp_scale is not None:
            warp = _add_filter(
                pipeline, "Fem::FemPostWarpVectorFilter", "CadelaFemWarp"
            )
            _refresh(pipeline)
            warp.Vector = "Displacement"
            warp.Factor = args.warp_scale
        if args.scalar_minimum is not None:
            clip = _add_filter(
                pipeline, "Fem::FemPostScalarClipFilter", "CadelaFemScalarClip"
            )
            _refresh(pipeline)
            clip.Scalars = array
            threshold = args.scalar_minimum / NATIVE_VALUES[args.field][0]
            clip.Value = threshold
            if clip.Value != threshold:
                raise CommandError(
                    "invalid_fem_pipeline",
                    "The clipping threshold is outside the native field range.",
                )
        if args.plane is not None:
            plane = document.addObject("Fem::FemPostPlaneFunction", "CadelaFemPlane")
            plane.PlaneOrigin = App.Vector(*args.plane.origin_mm)
            length = hypot(*args.plane.normal)
            if length <= 1e-12:
                raise CommandError(
                    "invalid_fem_pipeline", "Use a nonzero plane normal."
                )
            plane.PlaneNormal = App.Vector(
                *(value / length for value in args.plane.normal)
            )
            pipeline.addObject(plane)
            section = args.plane.mode == "section"
            cut = _add_filter(
                pipeline,
                "Fem::FemPostCutFilter" if section else "Fem::FemPostClipFilter",
                "CadelaFemSection" if section else "CadelaFemPlaneClip",
            )
            cut.Function = plane
            if not section:
                cut.CutCells = True
                cut.InsideOut = args.plane.mode == "clip_negative"
        _refresh(pipeline)
        output = _output(pipeline)
        for obj in [pipeline, *pipeline.getFilter()]:
            obj.ViewObject.Visibility = obj == output
        _display(pipeline)
        return _info(pipeline)


def inspect(args: requests.Inspect) -> Pipeline:
    return _info(_require_pipeline(args))


def _set(pipeline: App.DocumentObject, index: int) -> None:
    if len(pipeline.CadelaResultIds) > 1:
        pipeline.Frame = index
        _refresh(pipeline)
        _display(pipeline)


def set_frame(args: requests.SetFrame) -> Pipeline:
    global _timer

    pipeline = _require_pipeline(args)
    document_files._ensure_idle(pipeline.Document)
    count = len(pipeline.CadelaResultIds)
    interval = args.playback_interval_ms
    period = args.mode_period_ms
    if not 0 <= args.index < count or (
        interval is not None
        and (not 200 <= interval <= 5000 or args.index + 1 >= count)
    ):
        raise CommandError(
            "invalid_fem_result_frame",
            "Select a valid pipeline frame or start playback before the final frame.",
        )
    warp = None
    if period is not None:
        warp = next(
            (
                obj
                for obj in pipeline.getFilter()
                if obj.TypeId == "Fem::FemPostWarpVectorFilter"
            ),
            None,
        )
        if (
            interval is not None
            or not 500 <= period <= 5000
            or pipeline.CadelaField != "mode_shape"
            or warp is None
            or not warp.Factor
        ):
            raise CommandError(
                "invalid_fem_result_frame",
                "Use a warped mode-shape pipeline and a period from 500 to 5000 ms.",
            )
    key = args.document_id, args.pipeline_id
    _cancel_playback(key)
    _set(pipeline, args.index)
    now = monotonic()
    if interval is not None:
        seconds = interval / 1000
        _playing[key] = Playback(pipeline, args.index, seconds, now + seconds)
    elif period is not None and warp is not None:
        _playing[key] = ModePlayback(
            pipeline, warp, warp.Name, warp.Factor, now, period / 1000
        )
    if key in _playing:
        if _timer is None:
            _timer = QTimer()
            _timer.timeout.connect(advance_animations)
            App.addDocumentObserver(_observer)
        if not _timer.isActive():
            _timer.start(50)
    return _info(pipeline)


def _cancel_playback(key: tuple[str, str]) -> None:
    playback = _playing.pop(key, None)
    if isinstance(playback, ModePlayback):
        document = App.listDocuments().get(key[0])
        if (
            document is not None
            and document.getObject(key[1]) == playback.pipeline
            and document.getObject(playback.warp_id) == playback.warp
        ):
            playback.warp.Factor = playback.factor
            _refresh(playback.pipeline)


def advance_animations() -> None:
    now = monotonic()
    for (document_id, name), playback in list(_playing.items()):
        if isinstance(playback, Playback) and now < playback.due:
            continue
        key = document_id, name
        document = App.listDocuments().get(document_id)
        if document is None or document.getObject(name) != playback.pipeline:
            _playing.pop(key)
            continue
        try:
            document_files._ensure_idle(document)
        except CommandError:
            continue
        try:
            if isinstance(playback, ModePlayback):
                phase = (now - playback.started) / playback.period
                if phase >= 1 or document.getObject(playback.warp_id) != playback.warp:
                    _cancel_playback(key)
                else:
                    playback.warp.Factor = playback.factor * cos(tau * phase)
                    _refresh(playback.pipeline)
                continue
            playback.index += 1
            _set(playback.pipeline, playback.index)
        except (CommandError, RuntimeError, ValueError):
            _cancel_playback(key)
            continue
        if playback.index + 1 >= len(playback.pipeline.CadelaResultIds):
            _playing.pop(key)
        playback.due = now + playback.interval
    if not _playing and _timer is not None:
        _timer.stop()


def stop_animations() -> None:
    global _timer

    for key in list(_playing):
        _cancel_playback(key)
    if _timer is not None:
        _timer.stop()
        _timer.deleteLater()
        _timer = None
        App.removeDocumentObserver(_observer)
