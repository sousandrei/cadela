from __future__ import annotations

from importlib import import_module
from math import hypot, isfinite, sqrt
from typing import Any, TypedDict

from . import fem, fem_results
from .fem_post import (
    FIELDS,
    NATIVE_VALUES,
    Pipeline,
    _dataset,
    _info,
    _output,
    _require_pipeline,
)
from .interchange import _export_file
from .protocol import CommandError
from .protocol import fem_post as requests


class Exported(TypedDict):
    path: str
    size_bytes: int
    field_unit: str
    scale_to_query_unit: float
    pipeline: Pipeline


class Extremum(TypedDict):
    position_mm: fem.Vector
    value: list[float]
    magnitude: float


class Sample(TypedDict):
    position_mm: fem.Vector
    value: list[float] | None
    reference_value: list[float] | None
    difference_magnitude: float | None


class Integral(TypedDict):
    measure: str
    size: float
    value: list[float]


class Query(TypedDict):
    pipeline: Pipeline
    reference: Pipeline | None
    minimum: Extremum | None
    maximum: Extremum | None
    samples: list[Sample]
    rms_difference: float | None
    integral: Integral | None
    source_summary: fem.Summary | None


def _extrema(
    data: Any, array: Any, scale: float
) -> tuple[Extremum | None, Extremum | None]:
    if data.GetNumberOfPoints() == 0:
        return None, None
    minimum: Extremum | None = None
    maximum: Extremum | None = None
    for index in range(array.GetNumberOfTuples()):
        value = [component * scale for component in array.GetTuple(index)]
        if not all(isfinite(component) for component in value):
            raise CommandError(
                "invalid_fem_pipeline", "The native field contains a nonfinite value."
            )
        magnitude = value[0] if len(value) == 1 else hypot(*value)
        if minimum is None or magnitude < minimum["magnitude"]:
            minimum = {
                "position_mm": data.GetPoint(index),
                "value": value,
                "magnitude": magnitude,
            }
        if maximum is None or magnitude > maximum["magnitude"]:
            maximum = {
                "position_mm": data.GetPoint(index),
                "value": value,
                "magnitude": magnitude,
            }
    return minimum, maximum


def _sample(
    data: Any, array_name: str, points: tuple[requests.Point, ...], scale: float
) -> list[list[float] | None]:
    if not points or not data.GetNumberOfCells():
        return [None for _ in points]
    vtk_points = import_module("vtkmodules.vtkCommonCore").vtkPoints()
    vtk_points.SetDataTypeToDouble()
    for point in points:
        vtk_points.InsertNextPoint(*point)
    sample_points = import_module("vtkmodules.vtkCommonDataModel").vtkPolyData()
    sample_points.SetPoints(vtk_points)
    probe = import_module("vtkmodules.vtkFiltersCore").vtkProbeFilter()
    probe.SetInputData(sample_points)
    probe.SetSourceData(data)
    probe.Update()
    values = probe.GetOutput().GetPointData()
    valid = values.GetArray("vtkValidPointMask")
    field = values.GetArray(array_name)
    if field is None or valid is None:
        return [None for _ in points]
    return [
        [component * scale for component in field.GetTuple(index)]
        if valid.GetTuple1(index)
        else None
        for index in range(len(points))
    ]


def _integral(data: Any, array_name: str, scale: float) -> Integral | None:
    if not data.GetNumberOfCells():
        return None
    integrate = import_module("vtkmodules.vtkFiltersParallel").vtkIntegrateAttributes()
    integrate.SetInputData(data)
    integrate.Update()
    output = integrate.GetOutput()
    field = output.GetPointData().GetArray(array_name)
    for native, unit in (("Volume", "mm^3"), ("Area", "mm^2"), ("Length", "mm")):
        measure = output.GetCellData().GetArray(native)
        if measure is not None and field is not None:
            return {
                "measure": unit,
                "size": measure.GetTuple1(0),
                "value": [component * scale for component in field.GetTuple(0)],
            }
    return None


def query(args: requests.Query) -> Query:
    pipeline = _require_pipeline(args)
    info = _info(pipeline)
    data = _dataset(_output(pipeline))
    array_name = FIELDS[info["field"]][0]
    scale = NATIVE_VALUES[info["field"]][0]
    array = data.GetPointData().GetArray(array_name)
    if array is None and info["point_count"]:
        raise CommandError(
            "invalid_fem_pipeline", "The pipeline output is missing the selected field."
        )
    minimum, maximum = _extrema(data, array, scale)
    samples = _sample(data, array_name, args.points_mm, scale)
    reference = None
    reference_samples: list[list[float] | None] = [None for _ in args.points_mm]
    if args.reference_pipeline_id is not None:
        other = _require_pipeline(
            requests.Inspect(args.document_id, args.reference_pipeline_id)
        )
        reference = _info(other)
        if reference["field"] != info["field"] or info["field"] == "mode_shape":
            raise CommandError(
                "invalid_fem_pipeline",
                "Compare pipelines with the same physical field. Eigenvectors have solver-dependent signs and scales.",
            )
        reference_samples = _sample(
            _dataset(_output(other)), array_name, args.points_mm, scale
        )
    rows: list[Sample] = []
    differences = []
    for point, value, baseline in zip(
        args.points_mm, samples, reference_samples, strict=True
    ):
        difference = None
        if value is not None and baseline is not None:
            difference = hypot(*(a - b for a, b in zip(value, baseline, strict=True)))
            differences.append(difference)
        rows.append(
            {
                "position_mm": point,
                "value": value,
                "reference_value": baseline,
                "difference_magnitude": difference,
            }
        )
    result = pipeline.Document.getObject(info["result_ids"][info["frame_index"]])
    return {
        "pipeline": info,
        "reference": reference,
        "minimum": minimum,
        "maximum": maximum,
        "samples": rows,
        "rms_difference": hypot(*differences) / sqrt(len(differences))
        if differences
        else None,
        "integral": _integral(data, array_name, scale) if args.integrate else None,
        "source_summary": fem_results._info(result)["result"]
        if result is not None
        else None,
    }


def export(args: requests.Export) -> Exported:
    pipeline = _require_pipeline(args)
    info = _info(pipeline)

    data = _dataset(_output(pipeline))
    convert = import_module("vtkmodules.vtkFiltersCore").vtkAppendFilter()
    convert.AddInputData(data)
    convert.Update()
    grid = convert.GetOutput()
    scale, native_unit = NATIVE_VALUES[info["field"]]
    metadata = {
        "RunId": info["run_id"],
        "InputRevision": info["input_revision"],
        "MeshRevision": info["mesh_revision"],
        "GmshVersion": info["gmsh_version"],
        "CalculixVersion": info["calculix_version"],
        "ElementOrder": str(info["element_order"]),
        "Field": info["field"],
        "FieldUnit": native_unit,
        "QueryUnit": info["unit"],
        "ScaleToQueryUnit": str(scale),
        "LengthUnit": "mm",
        "Stale": str(info["stale"]).lower(),
    }
    if (frame := info["frame"]) is not None:
        metadata["FrameIndex"] = str(frame["index"])
        metadata["FrameKind"] = frame["kind"]
        for key in ("time_s", "mode", "frequency_hz", "load_factor"):
            if (value := frame[key]) is not None:
                metadata[key] = str(value)
    string_array = import_module("vtkmodules.vtkCommonCore").vtkStringArray
    for key, value in metadata.items():
        field = string_array()
        field.SetName(f"Cadela_{key}")
        field.InsertNextValue(value)
        grid.GetFieldData().AddArray(field)
    with _export_file(args.path, (".vtu",)) as (staged, path):
        writer = import_module("vtkmodules.vtkIOXML").vtkXMLUnstructuredGridWriter()
        writer.SetFileName(str(staged))
        writer.SetInputData(grid)
        if writer.Write() != 1 or writer.GetErrorCode() or not staged.stat().st_size:
            raise CommandError(
                "export_failed", "VTK could not write the current result frame."
            )
    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "field_unit": native_unit,
        "scale_to_query_unit": scale,
        "pipeline": info,
    }
