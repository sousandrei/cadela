from __future__ import annotations

import FreeCAD as App

from .native import ObjectIdentity, object_identity, require_document, transaction
from .part_design import require_body
from .protocol import CommandError
from .protocol import sketcher as requests


class RectangleSketch(ObjectIdentity):
    body_id: str
    width_mm: float
    height_mm: float
    fully_constrained: bool


class CircleSketch(ObjectIdentity):
    body_id: str
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float
    fully_constrained: bool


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


def rectangle_sketch(request: requests.CreateRectangleSketch) -> RectangleSketch:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    with transaction(document, "Cadela: Create rectangle sketch"):
        sketch, width, height = create_rectangle_sketch(
            document, body, request.width_mm, request.height_mm
        )
        return {
            **object_identity(document, sketch),
            "body_id": body.Name,
            "width_mm": width,
            "height_mm": height,
            "fully_constrained": sketch.FullyConstrained,
        }


def circle_sketch(request: requests.CreateCircleSketch) -> CircleSketch:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    with transaction(document, "Cadela: Create circle sketch"):
        sketch, x, y, diameter = create_circle_sketch(
            document,
            body,
            request.center_x_mm,
            request.center_y_mm,
            request.diameter_mm,
        )
        return {
            **object_identity(document, sketch),
            "body_id": body.Name,
            "center_x_mm": x,
            "center_y_mm": y,
            "diameter_mm": diameter,
            "fully_constrained": sketch.FullyConstrained,
        }
