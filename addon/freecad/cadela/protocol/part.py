from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal

from .arguments import (
    CommandError,
    dimension,
    element_name,
    index,
    label,
    nonempty_string,
    number,
    parameters,
    request_parser,
    tagged_kind,
    vector,
)


@dataclass(frozen=True)
class Primitive:
    kind: str
    dimensions: tuple[float, ...]


def _primitive(value: object) -> Primitive:
    dimensions = {
        "box": ("length_mm", "width_mm", "height_mm"),
        "cylinder": ("radius_mm", "height_mm"),
        "cone": ("radius1_mm", "radius2_mm", "height_mm"),
        "sphere": ("radius_mm",),
        "plane": ("length_mm", "width_mm"),
    }
    kind = tagged_kind(value, tuple(dimensions))
    names = dimensions[kind]
    args = parameters(value, "kind", *names)
    if kind == "cone":
        first, second = (number(args[name], name) for name in names[:2])
        if min(first, second) < 0 or max(first, second) == 0:
            raise CommandError(
                "invalid_arguments",
                "Cone radii must be nonnegative and at least one must be positive.",
            )
        return Primitive(
            kind, (first, second, dimension(args["height_mm"], "height_mm"))
        )
    return Primitive(kind, tuple(dimension(args[name], name) for name in names))


def _angle(value: object) -> float:
    angle = dimension(value, "angle_deg")
    if angle > 360:
        raise CommandError(
            "invalid_arguments", "angle_deg must be at most 360 degrees."
        )
    return angle


def _ids(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= 32:
        raise CommandError("invalid_arguments", "Supply 1 to 32 object IDs.")
    ids = tuple(nonempty_string(item, "object ID") for item in value)
    if len(set(ids)) != len(ids):
        raise CommandError("invalid_arguments", "Object IDs must be distinct.")
    return ids


@dataclass(frozen=True)
class CreatePartPrimitive:
    document_id: str
    primitive: Primitive
    label: str | None = None


@dataclass(frozen=True)
class CreatePartSketch:
    document_id: str
    plane: Literal["xy", "xz", "yz"]
    offset_mm: float = 0
    label: str | None = None


@dataclass(frozen=True)
class CreatePartGroup:
    document_id: str
    object_ids: tuple[str, ...]
    label: str | None = None


@dataclass(frozen=True)
class MakeCompound:
    document_id: str
    object_ids: tuple[str, ...]


@dataclass(frozen=True)
class ExtrudeShape:
    document_id: str
    object_id: str
    direction: tuple[float, float, float]
    length_mm: float
    solid: bool = True


@dataclass(frozen=True)
class RevolveShape:
    document_id: str
    object_id: str
    direction: tuple[float, float, float]
    angle_deg: float
    center_mm: tuple[float, float, float] | None = None
    solid: bool = True


@dataclass(frozen=True)
class BooleanShapes:
    document_id: str
    base_id: str
    tool_id: str
    operation: Literal["fuse", "cut", "common"]


@dataclass(frozen=True)
class SectionShapes:
    document_id: str
    base_id: str
    tool_id: str


@dataclass(frozen=True)
class SliceShape:
    document_id: str
    base_id: str
    tool_id: str


@dataclass(frozen=True)
class RefineShape:
    document_id: str
    object_id: str


@dataclass(frozen=True)
class ImportStepObjects:
    document_id: str
    path: str


@dataclass(frozen=True)
class ExportStepObjects:
    document_id: str
    object_ids: tuple[str, ...]
    path: str


@dataclass(frozen=True)
class ImportIges:
    document_id: str
    path: str


@dataclass(frozen=True)
class ExportIges:
    document_id: str
    object_id: str
    path: str


@dataclass(frozen=True)
class DefeatureShape:
    document_id: str
    object_id: str
    faces: tuple[str, ...]


@dataclass(frozen=True)
class FinishShapeEdges:
    document_id: str
    object_id: str
    edges: tuple[str, ...]
    operation: Literal["fillet", "chamfer"]
    size_mm: float


@dataclass(frozen=True)
class OffsetShape:
    document_id: str
    object_id: str
    kind: Literal["planar", "spatial"]
    distance_mm: float
    join: Literal["arc", "intersection"] = "arc"
    fill: bool = False


@dataclass(frozen=True)
class LoftPart:
    document_id: str
    profile_ids: tuple[str, ...]
    solid: bool = True
    ruled: bool = False
    closed: bool = False


@dataclass(frozen=True)
class SweepPart:
    document_id: str
    profile_ids: tuple[str, ...]
    path_id: str
    path_edges: tuple[str, ...] = ()
    solid: bool = True
    frenet: bool = True


@dataclass(frozen=True)
class BooleanFragments:
    document_id: str
    object_ids: tuple[str, ...]


@dataclass(frozen=True)
class FilterCompound:
    document_id: str
    object_id: str
    child_indices: tuple[int, ...]


@dataclass(frozen=True)
class ImportBrep:
    document_id: str
    path: str


@dataclass(frozen=True)
class ExportBrep:
    document_id: str
    object_id: str
    path: str


def _elements(value: object, *, kind: str) -> tuple[str, ...]:
    names = _ids(value)
    if any(not element_name(name).startswith(kind) for name in names):
        raise CommandError("invalid_arguments", f"Use numbered {kind} names.")
    return names


def _child_indices(value: object) -> tuple[int, ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= 32:
        raise CommandError("invalid_arguments", "Supply 1 to 32 child indices.")
    indices = tuple(index(item, "child index") for item in value)
    if len(set(indices)) != len(indices):
        raise CommandError("invalid_arguments", "Child indices must be distinct.")
    return indices


Request = (
    CreatePartPrimitive
    | CreatePartSketch
    | CreatePartGroup
    | MakeCompound
    | ExtrudeShape
    | RevolveShape
    | BooleanShapes
    | SectionShapes
    | SliceShape
    | RefineShape
    | ImportStepObjects
    | ExportStepObjects
    | ImportIges
    | ExportIges
    | DefeatureShape
    | FinishShapeEdges
    | OffsetShape
    | LoftPart
    | SweepPart
    | BooleanFragments
    | FilterCompound
    | ImportBrep
    | ExportBrep
)


PARSERS: dict[str, Callable[[object], Request]] = {
    "create_part_primitive": request_parser(
        CreatePartPrimitive, primitive=_primitive, label=label
    ),
    "create_part_sketch": request_parser(CreatePartSketch, label=label),
    "create_part_group": request_parser(CreatePartGroup, object_ids=_ids, label=label),
    "make_compound": request_parser(MakeCompound, object_ids=_ids),
    "extrude_shape": request_parser(
        ExtrudeShape, direction=vector, length_mm=partial(dimension, name="length_mm")
    ),
    "revolve_shape": request_parser(
        RevolveShape, direction=vector, center_mm=vector, angle_deg=_angle
    ),
    "boolean_shapes": request_parser(BooleanShapes),
    "section_shapes": request_parser(SectionShapes),
    "slice_shape": request_parser(SliceShape),
    "refine_shape": request_parser(RefineShape),
    "import_step_objects": request_parser(ImportStepObjects),
    "export_step_objects": request_parser(ExportStepObjects, object_ids=_ids),
    "import_iges": request_parser(ImportIges),
    "export_iges": request_parser(ExportIges),
    "defeature_shape": request_parser(
        DefeatureShape, faces=partial(_elements, kind="Face")
    ),
    "finish_shape_edges": request_parser(
        FinishShapeEdges,
        edges=partial(_elements, kind="Edge"),
        size_mm=partial(dimension, name="size_mm"),
    ),
    "offset_shape": request_parser(OffsetShape),
    "loft_part": request_parser(LoftPart, profile_ids=_ids),
    "sweep_part": request_parser(
        SweepPart, profile_ids=_ids, path_edges=partial(_elements, kind="Edge")
    ),
    "boolean_fragments": request_parser(BooleanFragments, object_ids=_ids),
    "filter_compound": request_parser(FilterCompound, child_indices=_child_indices),
    "import_brep": request_parser(ImportBrep),
    "export_brep": request_parser(ExportBrep),
}
