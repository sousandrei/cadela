import re
from dataclasses import dataclass
from typing import Literal

from .arguments import (
    CommandError,
    dimension,
    nonempty_string,
    request_parser,
    tagged_kind,
)
from .fem import _items, _mesh_order, _run_id


@dataclass(frozen=True)
class RunMesh:
    kind: Literal["run"]
    run_id: str


@dataclass(frozen=True)
class ObjectMesh:
    kind: Literal["object"]
    mesh_id: str


@dataclass(frozen=True)
class GeometryGroupDefinition:
    name: str
    elements: tuple[str, ...]


@dataclass(frozen=True)
class BoundaryLayer:
    edges: tuple[str, ...]
    layers: int
    first_thickness_mm: float
    growth_ratio: float


@dataclass(frozen=True)
class StartFemMesh:
    document_id: str
    object_id: str
    max_element_size_mm: float
    mesher: Literal["gmsh", "netgen"] = "gmsh"
    element_order: Literal[1, 2] = 1
    hex_divisions: int | None = None
    groups: tuple[GeometryGroupDefinition, ...] = ()
    boundary_layer: BoundaryLayer | None = None


@dataclass(frozen=True)
class InspectFemMesh:
    document_id: str
    source: RunMesh | ObjectMesh


@dataclass(frozen=True)
class ReadFemMeshGroup(InspectFemMesh):
    group_id: int
    offset: int = 0
    limit: int = 25


@dataclass(frozen=True)
class ImportFemMesh:
    document_id: str
    path: str


@dataclass(frozen=True)
class ExportFemMesh(InspectFemMesh):
    path: str


@dataclass(frozen=True)
class SetFemMeshGroup:
    document_id: str
    analysis_id: str
    name: str
    elements: tuple[str, ...]
    group_id: str | None = None


@dataclass(frozen=True)
class AddFemMeshSet:
    document_id: str
    mesh_id: str
    name: str
    kind: Literal["node", "edge", "face", "volume"]
    entity_ids: tuple[int, ...]


_run = request_parser(RunMesh, run_id=_run_id)
_object = request_parser(ObjectMesh)


def _source(value: object) -> RunMesh | ObjectMesh:
    return (
        _run(value)
        if tagged_kind(value, ("run", "object")) == "run"
        else _object(value)
    )


def _element(value: object) -> str:
    name = nonempty_string(value, "geometry element")
    if re.fullmatch(r"(?:Vertex|Edge|Face|Solid)[1-9][0-9]{0,8}", name) is None:
        raise CommandError(
            "invalid_arguments", "Use a numbered vertex, edge, face, or solid."
        )
    return name


def _name(value: object) -> str:
    name = nonempty_string(value, "mesh group name")
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,47}", name) is None:
        raise CommandError(
            "invalid_arguments", "Use a mesh group identifier of up to 48 characters."
        )
    return name


def _entity(value: object) -> int:
    if type(value) is not int or not 1 <= value < 2**31:
        raise CommandError("invalid_arguments", "Use positive mesh entity IDs.")
    return value


Mutation = ImportFemMesh | SetFemMeshGroup | AddFemMeshSet | StartFemMesh
Request = Mutation | InspectFemMesh | ReadFemMeshGroup | ExportFemMesh
PARSERS = {
    "start_fem_mesh": request_parser(
        StartFemMesh,
        max_element_size_mm=lambda value: dimension(value, "max_element_size_mm"),
        element_order=_mesh_order,
        groups=_items(
            request_parser(
                GeometryGroupDefinition, name=_name, elements=_items(_element, 1, 32)
            ),
            0,
            16,
        ),
        boundary_layer=request_parser(
            BoundaryLayer,
            edges=_items(_element, 1, 16),
            first_thickness_mm=lambda value: dimension(value, "first_thickness_mm"),
        ),
    ),
    "inspect_fem_mesh": request_parser(InspectFemMesh, source=_source),
    "read_fem_mesh_group": request_parser(ReadFemMeshGroup, source=_source),
    "import_fem_mesh": request_parser(ImportFemMesh),
    "export_fem_mesh": request_parser(ExportFemMesh, source=_source),
    "set_fem_mesh_group": request_parser(
        SetFemMeshGroup, name=_name, elements=_items(_element, 1, 32)
    ),
    "add_fem_mesh_set": request_parser(
        AddFemMeshSet, name=_name, entity_ids=_items(_entity, 1, 2048)
    ),
}
