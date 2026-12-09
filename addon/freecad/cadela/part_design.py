from __future__ import annotations

from importlib import import_module

import FreeCAD as App

from .protocol import CommandError


def create_body(document: App.Document, label: str | None) -> App.DocumentObject:
    import_module("PartDesign")
    body = document.addObject("PartDesign::Body", "Body")
    if label is not None:
        body.Label = label
    document.recompute()
    return body


def create_rectangle_sketch(
    document: App.Document, body: App.DocumentObject, width: float, height: float
) -> tuple[App.DocumentObject, float, float]:
    import Part
    import Sketcher

    sketch = _xy_sketch(body)
    points = (
        App.Vector(0, 0, 0),
        App.Vector(width, 0, 0),
        App.Vector(width, height, 0),
        App.Vector(0, height, 0),
    )
    sketch.addGeometry(
        [
            Part.LineSegment(point, points[(index + 1) % 4])
            for index, point in enumerate(points)
        ],
        False,
    )
    sketch.addConstraint(
        [
            *(
                Sketcher.Constraint("Coincident", side, 2, (side + 1) % 4, 1)
                for side in range(4)
            ),
            Sketcher.Constraint("Horizontal", 0),
            Sketcher.Constraint("Vertical", 1),
            Sketcher.Constraint("Horizontal", 2),
            Sketcher.Constraint("Vertical", 3),
            Sketcher.Constraint("Coincident", 0, 1, -1, 1),
        ]
    )
    width_constraint = sketch.addConstraint(
        Sketcher.Constraint("DistanceX", 0, 1, 0, 2, width)
    )
    height_constraint = sketch.addConstraint(
        Sketcher.Constraint("DistanceY", 1, 1, 1, 2, height)
    )
    sketch.renameConstraint(width_constraint, "Width")
    sketch.renameConstraint(height_constraint, "Height")
    _solve_sketch(document, sketch, "rectangle")
    return (
        sketch,
        sketch.getDatum(width_constraint).Value,
        sketch.getDatum(height_constraint).Value,
    )


def create_circle_sketch(
    document: App.Document,
    body: App.DocumentObject,
    x: float,
    y: float,
    diameter: float,
) -> tuple[App.DocumentObject, float, float, float]:
    import Part
    import Sketcher

    sketch = _xy_sketch(body)
    circle = sketch.addGeometry(
        Part.Circle(App.Vector(x, y, 0), App.Vector(0, 0, 1), diameter / 2), False
    )
    diameter_constraint = sketch.addConstraint(
        Sketcher.Constraint("Diameter", circle, diameter)
    )
    sketch.renameConstraint(diameter_constraint, "Diameter")

    if x == 0 and y == 0:
        sketch.addConstraint(Sketcher.Constraint("Coincident", circle, 3, -1, 1))
    else:
        for value, axis, origin_axis in ((x, "X", -2), (y, "Y", -1)):
            if value == 0:
                sketch.addConstraint(
                    Sketcher.Constraint("PointOnObject", circle, 3, origin_axis)
                )
            else:
                constraint = sketch.addConstraint(
                    Sketcher.Constraint(f"Distance{axis}", circle, 3, value)
                )
                sketch.renameConstraint(constraint, f"Center{axis}")

    _solve_sketch(document, sketch, "circle")
    center = sketch.getPoint(circle, 3)
    return sketch, center.x, center.y, sketch.getDatum(diameter_constraint).Value


def _xy_sketch(body: App.DocumentObject) -> App.DocumentObject:
    xy_plane = next(
        (
            feature
            for feature in body.Origin.OriginFeatures
            if feature.Role == "XY_Plane"
        ),
        None,
    )
    if xy_plane is None:
        raise CommandError(
            "plane_unavailable", f"Body {body.Name!r} has no XY origin plane."
        )
    sketch = body.newObject("Sketcher::SketchObject", "Sketch")
    sketch.AttachmentSupport = [(xy_plane, "")]
    sketch.MapMode = "FlatFace"
    return sketch


def _solve_sketch(
    document: App.Document, sketch: App.DocumentObject, shape: str
) -> None:
    document.recompute()
    if (
        not sketch.isValid()
        or not sketch.FullyConstrained
        or not sketch.Shape.isClosed()
    ):
        raise CommandError(
            "sketch_failed",
            f"FreeCAD could not solve a closed, fully constrained {shape}.",
        )


def create_pad(
    document: App.Document,
    body: App.DocumentObject,
    sketch: App.DocumentObject,
    thickness: float,
) -> App.DocumentObject:
    _preceding_features(body, sketch)
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile = sketch
    pad.Length = thickness
    document.recompute()
    if not pad.isValid() or pad.Shape.isNull() or len(pad.Shape.Solids) != 1:
        raise CommandError(
            "pad_failed",
            f"FreeCAD could not create one solid from the sketch: {pad.getStatusString()}",
        )
    sketch.ViewObject.Visibility = False
    return pad


def pocket_through_all(
    document: App.Document,
    body: App.DocumentObject,
    sketch: App.DocumentObject,
    reversed_direction: bool,
) -> App.DocumentObject:
    preceding = _preceding_features(body, sketch)
    base = next(
        (
            feature
            for feature in reversed(preceding)
            if feature.isDerivedFrom("PartDesign::Feature")
            and not feature.Shape.isNull()
            and feature.Shape.Solids
        ),
        None,
    )
    if base is None:
        raise CommandError(
            "no_base_solid", "Create a solid in the body before making a Pocket."
        )

    original_volume = base.Shape.Volume
    pocket = body.newObject("PartDesign::Pocket", "Pocket")
    pocket.Profile = sketch
    pocket.Type = "ThroughAll"
    pocket.Reversed = reversed_direction
    document.recompute()
    if not pocket.isValid() or pocket.Shape.isNull() or len(pocket.Shape.Solids) != 1:
        raise CommandError(
            "pocket_failed",
            f"FreeCAD could not cut one solid from the sketch: {pocket.getStatusString()}",
        )
    if not pocket.Shape.Volume < original_volume:
        raise CommandError(
            "empty_cut",
            "The Pocket did not remove material. Check the sketch and cut direction.",
        )
    sketch.ViewObject.Visibility = False
    return pocket


def _preceding_features(
    body: App.DocumentObject, sketch: App.DocumentObject
) -> list[App.DocumentObject]:
    members = list(body.Group)
    names = [member.Name for member in members]
    if not sketch.isDerivedFrom("Sketcher::SketchObject") or sketch.Name not in names:
        raise CommandError(
            "invalid_profile", f"Use a sketch that belongs to body {body.Name!r}."
        )
    tip = body.Tip
    position = names.index(sketch.Name)
    if tip is not None and tip.Name in names and position < names.index(tip.Name):
        raise CommandError(
            "invalid_profile", "Use a sketch at or after the body's current tip."
        )
    if not sketch.isValid() or sketch.Shape.isNull() or not sketch.Shape.isClosed():
        raise CommandError(
            "invalid_profile", "The profile must be a valid, closed sketch."
        )
    return members[:position]
