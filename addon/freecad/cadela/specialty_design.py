from __future__ import annotations

from importlib import import_module
from math import isfinite
from types import ModuleType, SimpleNamespace
from typing import TypedDict

import FreeCAD as App

from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    undoable_transaction,
)
from .part_design import _finish_feature, create_body, require_body
from .protocol import CommandError
from .protocol import part_design_specialty as requests


class Shaft(ObjectIdentity):
    body_id: str
    profile_id: str
    length_mm: float


class ShaftSample(TypedDict):
    position_mm: float
    force_n: tuple[float, float, float]
    moment_nm: tuple[float, float, float]


class ShaftAnalysis(ObjectIdentity):
    length_mm: float
    samples: list[ShaftSample]


def _native_module(name: str) -> ModuleType:
    try:
        return import_module(name)
    except ImportError as error:
        raise CommandError(
            "specialty_unavailable",
            f"This FreeCAD installation cannot load {name}: {error}",
        ) from error


def _profile(
    document: App.Document,
    request: requests.CreateInvoluteGear | requests.CreateSprocket,
) -> ObjectIdentity:
    body = require_body(document, request.body_id)
    gear = isinstance(request, requests.CreateInvoluteGear)
    native = _native_module("InvoluteGearFeature" if gear else "SprocketFeature")
    name = "InvoluteGear" if gear else "Sprocket"
    with undoable_transaction(
        document, f"Cadela: Create {name}", refresh_on_abort=body
    ):
        profile = body.newObject("Part::Part2DObjectPython", name)
        if isinstance(request, requests.CreateInvoluteGear):
            native._InvoluteGear(profile)
            native._ViewProviderInvoluteGear(profile.ViewObject)
            profile.ExternalGear = not request.internal
            profile.Modules = request.module_mm
            profile.PressureAngle = request.pressure_angle_deg
            profile.HighPrecision = request.high_precision
            if request.addendum_coefficient is not None:
                profile.AddendumCoefficient = request.addendum_coefficient
            elif request.internal:
                profile.AddendumCoefficient = 0.6
            if request.dedendum_coefficient is not None:
                profile.DedendumCoefficient = request.dedendum_coefficient
            if request.root_fillet_coefficient is not None:
                profile.RootFilletCoefficient = request.root_fillet_coefficient
            profile.ProfileShiftCoefficient = request.profile_shift_coefficient
        else:
            native.Sprocket(profile)
            native.ViewProviderSprocket(profile.ViewObject)
            profile.Pitch = request.pitch_mm
            profile.RollerDiameter = request.roller_diameter_mm
            if request.thickness_mm is not None:
                profile.Thickness = request.thickness_mm
        profile.NumberOfTeeth = request.teeth
        if request.label is not None:
            profile.Label = request.label
        document.recompute()
        shape = require_shape(profile)
        if not profile.isValid() or not shape.isClosed() or not shape.isValid():
            raise CommandError(
                "profile_failed", f"{name} did not produce a valid closed profile."
            )
        return object_identity(document, profile)


def _shaft(document: App.Document, request: requests.CreateSteppedShaft) -> Shaft:
    import Part
    import Sketcher

    radius = request.bore_mm / 2
    points = []
    length = 0.0
    for segment in request.segments:
        outer = segment.diameter_mm / 2
        points.append((length, outer))
        length += segment.length_mm
        points.append((length, outer))
    points.extend(((length, radius), (0.0, radius)))

    with undoable_transaction(document, "Cadela: Create stepped shaft"):
        body = create_body(document, request.label or "Shaft")
        sketch = body.newObject("Sketcher::SketchObject", "ShaftProfile")
        sketch.addProperty("App::PropertyInteger", "CadelaShaftSegments", "Shaft")
        sketch.CadelaShaftSegments = len(request.segments)
        sketch.setEditorMode("CadelaShaftSegments", 1)
        sketch.addProperty("App::PropertyBool", "CadelaShaftBored", "Shaft")
        sketch.CadelaShaftBored = radius > 0
        sketch.setEditorMode("CadelaShaftBored", 1)
        connections = list(zip(points, [*points[1:], points[0]], strict=True))
        sketch.addGeometry(
            [
                Part.LineSegment(App.Vector(*start, 0), App.Vector(*end, 0))
                for start, end in connections
            ],
            False,
        )
        for index, (start, end) in enumerate(connections):
            sketch.addConstraint(
                Sketcher.Constraint(
                    "Coincident", index, 2, (index + 1) % len(points), 1
                )
            )
            sketch.addConstraint(
                Sketcher.Constraint(
                    "Horizontal" if start[1] == end[1] else "Vertical", index
                )
            )
        sketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 1, -2))
        for index, segment in enumerate(request.segments, 1):
            edge = 2 * (index - 1)
            axial = sketch.addConstraint(
                Sketcher.Constraint("DistanceX", edge, segment.length_mm)
            )
            sketch.renameConstraint(axial, f"Length{index}")
            radial = sketch.addConstraint(
                Sketcher.Constraint("DistanceY", edge, 1, segment.diameter_mm / 2)
            )
            sketch.renameConstraint(radial, f"Radius{index}")
        inner_edge = len(points) - 2
        if radius:
            bore = sketch.addConstraint(
                Sketcher.Constraint("DistanceY", inner_edge, 1, radius)
            )
            sketch.renameConstraint(bore, "BoreRadius")
        else:
            sketch.addConstraint(
                Sketcher.Constraint("PointOnObject", inner_edge, 1, -1)
            )
        document.recompute()
        if not sketch.isValid() or not sketch.FullyConstrained:
            raise CommandError(
                "shaft_profile_failed",
                f"The shaft profile failed to solve: {sketch.getStatusString()}",
            )
        shaft = body.newObject("PartDesign::Revolution", "SteppedShaft")
        shaft.Profile = sketch
        shaft.ReferenceAxis = (sketch, ["H_Axis"])
        shaft.Angle = 360
        _finish_feature(document, body, None, shaft)
        sketch.Visibility = False
        return {
            **object_identity(document, shaft),
            "body_id": body.Name,
            "profile_id": sketch.Name,
            "length_mm": length,
        }


class _ShaftAnalysisCallbacks:
    def updateButton(self, _column: int, _row: int, _enabled: bool) -> None:
        pass

    def updateButtons(self, _column: int, _enabled: bool) -> None:
        pass


def _analyze(
    document: App.Document, request: requests.AnalyzeSteppedShaft
) -> ShaftAnalysis:
    shaft = require_object(document, request.shaft_id)
    if (
        shaft.TypeId != "PartDesign::Revolution"
        or not shaft.isValid()
        or not require_shape(shaft).Solids
    ):
        raise CommandError(
            "invalid_shaft", "Choose a recomputed stepped shaft Revolution."
        )
    profile, _ = shaft.Profile
    if profile is None or "CadelaShaftSegments" not in profile.PropertiesList:
        raise CommandError(
            "invalid_shaft", "Choose a shaft created with create_stepped_shaft."
        )
    reference, elements = shaft.ReferenceAxis
    if reference != profile or list(elements) != ["H_Axis"] or shaft.Angle.Value != 360:
        raise CommandError(
            "invalid_shaft",
            "The shaft must make a full revolution around its profile's horizontal axis.",
        )
    count = profile.CadelaShaftSegments
    if not 2 <= count <= 24:
        raise CommandError(
            "invalid_shaft",
            "The native shaft solver requires at least two segments for a fixed end and a midpoint load.",
        )
    bore = profile.getDatum("BoreRadius").Value * 2 if profile.CadelaShaftBored else 0
    lengths = [
        profile.getDatum(f"Length{index}").Value for index in range(1, count + 1)
    ]
    diameters = [
        profile.getDatum(f"Radius{index}").Value * 2 for index in range(1, count + 1)
    ]
    if any(length <= 0 for length in lengths) or any(
        diameter <= bore for diameter in diameters
    ):
        raise CommandError(
            "invalid_shaft",
            "Use positive segment lengths and diameters larger than the bore.",
        )
    length = sum(lengths)
    positions = request.samples_mm
    if not positions:
        start = 0.0
        midpoints = []
        for span in lengths:
            midpoints.append(start + span / 2)
            start += span
        positions = tuple(midpoints)
    if any(not 0 <= position <= length for position in positions):
        raise CommandError("invalid_sample", "Every sample must lie on the shaft.")
    fixed = 0 if request.fixed_end == "start" else count - 1
    if any(
        not 0 <= load.segment < count or load.segment == fixed for load in request.loads
    ):
        raise CommandError(
            "invalid_load",
            "Apply each midpoint load to a segment other than the fixed end segment.",
        )

    native = _native_module("WizardShaft.Shaft")
    # The wizard constructor creates document objects and owns interactive plot callbacks.
    solver = native.Shaft.__new__(native.Shaft)
    solver.parent = _ShaftAnalysisCallbacks()
    solver.segments = [
        native.ShaftSegment(span, diameter, bore)
        for span, diameter in zip(lengths, diameters, strict=True)
    ]
    solver.F, solver.M, solver.w, solver.sigmaN, solver.sigmaB = (
        [None] * 3 for _ in range(5)
    )
    solver.segments[fixed].constraintType = "Fixed"
    for load in request.loads:
        segment = solver.segments[load.segment]
        segment.constraintType = "Force"
        segment.constraint = SimpleNamespace(
            DirectionVector=App.Vector(*load.force_n), Force=1.0
        )
    try:
        solver.equilibrium()
    except ImportError as error:
        raise CommandError(
            "shaft_solver_unavailable",
            "The native shaft solver requires NumPy in FreeCAD.",
        ) from error
    forces = [component for component in solver.F if component is not None]
    moments = [component for component in solver.M if component is not None]
    if len(forces) != 3 or len(moments) != 3:
        raise CommandError(
            "shaft_solver_failed",
            "FreeCAD could not solve force and moment equilibrium.",
        )
    samples: list[ShaftSample] = []
    for position in positions:
        x = position / 1000
        fx, fy, fz = (float(component.value(x)) for component in forces)
        mx, mz, my = (float(component.value(x)) for component in moments)
        if not all(isfinite(value) for value in (fx, fy, fz, mx, my, mz)):
            raise CommandError(
                "shaft_solver_failed", "FreeCAD returned a nonfinite section result."
            )
        samples.append(
            {
                "position_mm": position,
                "force_n": (fx, fy, fz),
                "moment_nm": (mx, my, mz),
            }
        )
    return {**object_identity(document, shaft), "length_mm": length, "samples": samples}


def execute(request: requests.Request) -> ObjectIdentity | Shaft | ShaftAnalysis:
    document = require_document(request.document_id)
    if isinstance(request, requests.CreateSteppedShaft):
        return _shaft(document, request)
    if isinstance(request, requests.AnalyzeSteppedShaft):
        return _analyze(document, request)
    return _profile(document, request)
