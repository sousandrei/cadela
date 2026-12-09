from dataclasses import dataclass

from .arguments import dimension, finite_number, nonempty_string, parameters


def _coordinate(value: object, name: str) -> float:
    return finite_number(value, f"{name} must be a finite coordinate in millimeters.")


@dataclass(frozen=True)
class CreateRectangleSketch:
    document_id: str
    body_id: str
    width_mm: float
    height_mm: float


@dataclass(frozen=True)
class CreateCircleSketch:
    document_id: str
    body_id: str
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float


def parse_create_rectangle_sketch(params: object) -> CreateRectangleSketch:
    args = parameters(params, "document_id", "body_id", "width_mm", "height_mm")
    return CreateRectangleSketch(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        dimension(args["width_mm"], "width_mm"),
        dimension(args["height_mm"], "height_mm"),
    )


def parse_create_circle_sketch(params: object) -> CreateCircleSketch:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "center_x_mm",
        "center_y_mm",
        "diameter_mm",
    )
    return CreateCircleSketch(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        _coordinate(args["center_x_mm"], "center_x_mm"),
        _coordinate(args["center_y_mm"], "center_y_mm"),
        dimension(args["diameter_mm"], "diameter_mm"),
    )
