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
    document.recompute()
    if (
        not sketch.isValid()
        or not sketch.FullyConstrained
        or not sketch.Shape.isClosed()
    ):
        raise CommandError(
            "sketch_failed",
            "FreeCAD could not solve a closed, fully constrained rectangle.",
        )
    return (
        sketch,
        sketch.getDatum(width_constraint).Value,
        sketch.getDatum(height_constraint).Value,
    )


def create_pad(
    document: App.Document,
    body: App.DocumentObject,
    sketch: App.DocumentObject,
    thickness: float,
) -> App.DocumentObject:
    members = [member.Name for member in body.Group]
    if not sketch.isDerivedFrom("Sketcher::SketchObject") or sketch.Name not in members:
        raise CommandError(
            "invalid_profile", f"Use a sketch that belongs to body {body.Name!r}."
        )
    tip = body.Tip
    if (
        tip is not None
        and tip.Name in members
        and members.index(sketch.Name) < members.index(tip.Name)
    ):
        raise CommandError(
            "invalid_profile", "Use a sketch at or after the body's current tip."
        )
    if not sketch.isValid() or sketch.Shape.isNull() or not sketch.Shape.isClosed():
        raise CommandError(
            "invalid_profile", "The Pad profile must be a valid, closed sketch."
        )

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
