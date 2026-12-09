from dataclasses import dataclass
from re import fullmatch
from typing import Literal

from .arguments import (
    CommandError,
    dimension,
    label,
    nonempty_string,
    number,
    parameters,
    request_parser,
    tagged_kind,
    vector,
)


@dataclass(frozen=True)
class CreateDrawingPage:
    document_id: str
    size: Literal["a4", "a3"]
    label: str | None = None


@dataclass(frozen=True)
class DrawingPageTarget:
    document_id: str
    page_id: str


@dataclass(frozen=True)
class SetDrawingTitleBlock(DrawingPageTarget):
    fields: dict[str, str]


@dataclass(frozen=True)
class Projection:
    kind: Literal["projection"]
    object_id: str
    orientation: Literal["front", "top", "right", "isometric"]


@dataclass(frozen=True)
class ProjectionGroup:
    kind: Literal["projection_group"]
    object_id: str
    projections: tuple[str, ...]
    first_angle: bool = False


@dataclass(frozen=True)
class Section:
    kind: Literal["section"]
    base_view_id: str
    origin_mm: tuple[float, float, float]
    direction: Literal["left", "right", "up", "down"]
    mark: str


@dataclass(frozen=True)
class Detail:
    kind: Literal["detail"]
    base_view_id: str
    center_mm: tuple[float, float]
    radius_mm: float
    mark: str


@dataclass(frozen=True)
class CreateDrawingView(DrawingPageTarget):
    position_mm: tuple[float, float]
    view: Projection | ProjectionGroup | Section | Detail
    scale: float | None = None


@dataclass(frozen=True)
class AddDrawingDimension(DrawingPageTarget):
    view_id: str
    kind: Literal[
        "extent_x",
        "extent_y",
        "distance",
        "horizontal",
        "vertical",
        "radius",
        "diameter",
    ]
    position_mm: tuple[float, float]
    references: tuple[str, ...] = ()


@dataclass(frozen=True)
class AddDrawingAnnotation(DrawingPageTarget):
    text: str
    position_mm: tuple[float, float]


@dataclass(frozen=True)
class InspectDrawingView:
    document_id: str
    view_id: str
    offset: int = 0
    limit: int = 20


@dataclass(frozen=True)
class ExportDrawing(DrawingPageTarget):
    path: str


def _point(value: object) -> tuple[float, float]:
    args = parameters(value, "x", "y")
    return number(args["x"], "x"), number(args["y"], "y")


def _fields(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or not 1 <= len(value) <= 24:
        raise CommandError("invalid_arguments", "Supply 1 to 24 editable title fields.")
    if any(
        not isinstance(text, str) or len(text) > 120 or "\0" in text
        for text in value.values()
    ):
        raise CommandError(
            "invalid_arguments",
            "Title field values must be text of up to 120 characters.",
        )
    return value


def _projections(value: object) -> tuple[str, ...]:
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 5
        or any(
            entry not in ("top", "bottom", "left", "right", "rear") for entry in value
        )
    ):
        raise CommandError("invalid_arguments", "Use 1 to 5 orthographic projections.")
    if len(set(value)) != len(value):
        raise CommandError("invalid_arguments", "Choose distinct projections.")
    return tuple(value)


def _references(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > 2:
        raise CommandError(
            "invalid_arguments", "Supply at most two projected references."
        )
    refs = tuple(nonempty_string(item, "reference") for item in value)
    if any(
        fullmatch(r"(?:Edge|Vertex)(?:0|[1-9][0-9]{0,9})", ref) is None for ref in refs
    ):
        raise CommandError(
            "invalid_arguments", "Use numbered TechDraw edges or vertices."
        )
    return refs


_views = {
    "projection": request_parser(Projection),
    "projection_group": request_parser(ProjectionGroup, projections=_projections),
    "section": request_parser(Section, origin_mm=vector),
    "detail": request_parser(
        Detail, center_mm=_point, radius_mm=lambda value: dimension(value, "radius_mm")
    ),
}


def _view(value: object) -> Projection | ProjectionGroup | Section | Detail:
    return _views[tagged_kind(value, tuple(_views))](value)


Mutation = (
    CreateDrawingPage
    | SetDrawingTitleBlock
    | CreateDrawingView
    | AddDrawingDimension
    | AddDrawingAnnotation
    | ExportDrawing
)
Request = Mutation | DrawingPageTarget | InspectDrawingView
PARSERS = {
    "create_drawing_page": request_parser(CreateDrawingPage, label=label),
    "inspect_drawing_page": request_parser(DrawingPageTarget),
    "set_drawing_title_block": request_parser(SetDrawingTitleBlock, fields=_fields),
    "create_drawing_view": request_parser(
        CreateDrawingView,
        position_mm=_point,
        view=_view,
        scale=lambda value: dimension(value, "scale"),
    ),
    "add_drawing_dimension": request_parser(
        AddDrawingDimension, position_mm=_point, references=_references
    ),
    "add_drawing_annotation": request_parser(AddDrawingAnnotation, position_mm=_point),
    "inspect_drawing_view": request_parser(InspectDrawingView),
    "export_drawing": request_parser(ExportDrawing),
}
