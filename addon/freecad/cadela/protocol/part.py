from collections.abc import Callable
from dataclasses import dataclass

from .arguments import CommandError, dimension, label, nonempty_string, parameters
from .mechanical import _choice, _flag, _kind, _number, _translation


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
    kind = _kind(value, tuple(dimensions))
    names = dimensions[kind]
    args = parameters(value, "kind", *names)
    if kind == "cone":
        first, second = (_number(args[name], name) for name in names[:2])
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
    label: str | None


@dataclass(frozen=True)
class CreatePartSketch:
    document_id: str
    plane: str
    offset_mm: float
    label: str | None


@dataclass(frozen=True)
class CreatePartGroup:
    document_id: str
    object_ids: tuple[str, ...]
    label: str | None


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
    solid: bool


@dataclass(frozen=True)
class RevolveShape:
    document_id: str
    object_id: str
    direction: tuple[float, float, float]
    center_mm: tuple[float, float, float] | None
    angle_deg: float
    solid: bool


@dataclass(frozen=True)
class BooleanShapes:
    document_id: str
    base_id: str
    tool_id: str
    operation: str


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
)


def parse_create_part_primitive(params: object) -> CreatePartPrimitive:
    args = parameters(params, "document_id", "primitive", optional=("label",))
    return CreatePartPrimitive(
        nonempty_string(args["document_id"], "document_id"),
        _primitive(args["primitive"]),
        label(args["label"]) if "label" in args else None,
    )


def parse_create_part_sketch(params: object) -> CreatePartSketch:
    args = parameters(params, "document_id", "plane", optional=("offset_mm", "label"))
    return CreatePartSketch(
        nonempty_string(args["document_id"], "document_id"),
        _choice(args["plane"], "plane", ("xy", "xz", "yz")),
        _number(args.get("offset_mm", 0), "offset_mm"),
        label(args["label"]) if "label" in args else None,
    )


def parse_create_part_group(params: object) -> CreatePartGroup:
    args = parameters(params, "document_id", "object_ids", optional=("label",))
    return CreatePartGroup(
        nonempty_string(args["document_id"], "document_id"),
        _ids(args["object_ids"]),
        label(args["label"]) if "label" in args else None,
    )


def parse_make_compound(params: object) -> MakeCompound:
    args = parameters(params, "document_id", "object_ids")
    return MakeCompound(
        nonempty_string(args["document_id"], "document_id"),
        _ids(args["object_ids"]),
    )


def parse_extrude_shape(params: object) -> ExtrudeShape:
    args = parameters(
        params,
        "document_id",
        "object_id",
        "direction",
        "length_mm",
        optional=("solid",),
    )
    return ExtrudeShape(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        _translation(args["direction"]),
        dimension(args["length_mm"], "length_mm"),
        _flag(args.get("solid", True), "solid"),
    )


def parse_revolve_shape(params: object) -> RevolveShape:
    args = parameters(
        params,
        "document_id",
        "object_id",
        "direction",
        "angle_deg",
        optional=("center_mm", "solid"),
    )
    return RevolveShape(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        _translation(args["direction"]),
        _translation(args["center_mm"]) if "center_mm" in args else None,
        _angle(args["angle_deg"]),
        _flag(args.get("solid", True), "solid"),
    )


def parse_boolean_shapes(params: object) -> BooleanShapes:
    args = parameters(params, "document_id", "base_id", "tool_id", "operation")
    return BooleanShapes(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["base_id"], "base_id"),
        nonempty_string(args["tool_id"], "tool_id"),
        _choice(args["operation"], "operation", ("fuse", "cut", "common")),
    )


def parse_section_shapes(params: object) -> SectionShapes:
    args = parameters(params, "document_id", "base_id", "tool_id")
    return SectionShapes(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["base_id"], "base_id"),
        nonempty_string(args["tool_id"], "tool_id"),
    )


def parse_slice_shape(params: object) -> SliceShape:
    args = parameters(params, "document_id", "base_id", "tool_id")
    return SliceShape(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["base_id"], "base_id"),
        nonempty_string(args["tool_id"], "tool_id"),
    )


def parse_refine_shape(params: object) -> RefineShape:
    args = parameters(params, "document_id", "object_id")
    return RefineShape(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
    )


def parse_import_step_objects(params: object) -> ImportStepObjects:
    args = parameters(params, "document_id", "path")
    return ImportStepObjects(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["path"], "path"),
    )


def parse_export_step_objects(params: object) -> ExportStepObjects:
    args = parameters(params, "document_id", "object_ids", "path")
    return ExportStepObjects(
        nonempty_string(args["document_id"], "document_id"),
        _ids(args["object_ids"]),
        nonempty_string(args["path"], "path"),
    )


def parse_import_iges(params: object) -> ImportIges:
    args = parameters(params, "document_id", "path")
    return ImportIges(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["path"], "path"),
    )


def parse_export_iges(params: object) -> ExportIges:
    args = parameters(params, "document_id", "object_id", "path")
    return ExportIges(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        nonempty_string(args["path"], "path"),
    )


PARSERS: dict[str, Callable[[object], Request]] = {
    "create_part_primitive": parse_create_part_primitive,
    "create_part_sketch": parse_create_part_sketch,
    "create_part_group": parse_create_part_group,
    "make_compound": parse_make_compound,
    "extrude_shape": parse_extrude_shape,
    "revolve_shape": parse_revolve_shape,
    "boolean_shapes": parse_boolean_shapes,
    "section_shapes": parse_section_shapes,
    "slice_shape": parse_slice_shape,
    "refine_shape": parse_refine_shape,
    "import_step_objects": parse_import_step_objects,
    "export_step_objects": parse_export_step_objects,
    "import_iges": parse_import_iges,
    "export_iges": parse_export_iges,
}
