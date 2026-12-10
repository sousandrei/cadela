from __future__ import annotations

from importlib import import_module
from math import isclose, isfinite
from pathlib import Path
from typing import Any, TypedDict

import FreeCAD as App

from . import document_files, fem
from .interchange import _absolute_path, _export_file, _regular_file_size
from .native import (
    require_document,
    require_object,
    require_subelement,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import fem as fem_requests
from .protocol import fem_mesh as requests

_SUFFIXES = (".unv",)
_MAX_FILE_BYTES = 128 * 1024 * 1024
_KINDS = {"Vertex": "Node", "Edge": "Edge", "Face": "Face", "Solid": "Volume"}
_SUPPORTED_GROUPS = frozenset(_KINDS.values())


class Bounds(TypedDict):
    minimum: fem.Vector
    maximum: fem.Vector


class ElementCounts(TypedDict):
    edges: int
    faces: int
    volumes: int
    tetrahedra: int
    hexahedra: int
    prisms: int
    pyramids: int


class MeshGroup(TypedDict):
    group_id: int
    name: str
    kind: str
    entity_count: int


class MeshInfo(TypedDict):
    document_id: str
    mesh_id: str | None
    run_id: str | None
    nodes: int
    elements: ElementCounts
    bounds_mm: Bounds
    group_count: int
    groups: list[MeshGroup]
    groups_truncated: bool


class MeshEntity(TypedDict):
    entity_id: int
    node_ids: list[int]
    positions_mm: list[fem.Vector]


class GroupPage(TypedDict):
    group: MeshGroup
    members: list[MeshEntity]
    next_offset: int | None


class GeometryGroup(TypedDict):
    document_id: str
    analysis_id: str
    group_id: str
    name: str
    source_id: str
    elements: list[str]


class MeshImport(TypedDict):
    path: str
    mesh: MeshInfo


class MeshExport(TypedDict):
    path: str
    size_bytes: int
    mesh: MeshInfo


class MeshWithSet(TypedDict):
    document_id: str
    mesh_id: str
    group: MeshGroup


def _mesh(obj: App.DocumentObject) -> Any:
    mesh = getattr(obj, "FemMesh", None)
    if mesh is None:
        raise CommandError("invalid_fem_mesh", "Choose a native FEM mesh object.")
    return mesh


def _source(args: requests.InspectFemMesh) -> tuple[Any, str | None, str | None]:
    document = require_document(args.document_id)
    if isinstance(args.source, requests.RunMesh):
        job = fem._job(fem_requests.RunTarget(document.Name, args.source.run_id))
        if job.mesh_snapshot is None:
            raise CommandError(
                "fem_mesh_unavailable",
                "Wait for the retained run to finish generating its mesh.",
            )
        return job.mesh_snapshot, None, job.run_id
    obj = require_object(document, args.source.mesh_id)
    return _mesh(obj), obj.Name, None


def _bounds(mesh: Any) -> Bounds:
    box = mesh.BoundBox
    return {
        "minimum": (box.XMin, box.YMin, box.ZMin),
        "maximum": (box.XMax, box.YMax, box.ZMax),
    }


def _counts(mesh: Any) -> ElementCounts:
    return {
        "edges": mesh.EdgeCount,
        "faces": mesh.FaceCount,
        "volumes": mesh.VolumeCount,
        "tetrahedra": mesh.TetraCount,
        "hexahedra": mesh.HexaCount,
        "prisms": mesh.PrismCount,
        "pyramids": mesh.PyramidCount,
    }


def _check_mesh(mesh: Any) -> None:
    bounds = _bounds(mesh)
    if not 0 < mesh.NodeCount <= fem.MAX_NODES or not all(
        isfinite(value) for value in (*bounds["minimum"], *bounds["maximum"])
    ):
        raise CommandError(
            "invalid_fem_mesh", f"Use a finite mesh with 1 to {fem.MAX_NODES} nodes."
        )


def _group(mesh: Any, group_id: int) -> MeshGroup:
    return {
        "group_id": group_id,
        "name": mesh.getGroupName(group_id),
        "kind": mesh.getGroupElementType(group_id).lower(),
        "entity_count": len(mesh.getGroupElements(group_id)),
    }


def _info(
    document_id: str, mesh: Any, mesh_id: str | None, run_id: str | None
) -> MeshInfo:
    _check_mesh(mesh)
    groups = sorted(mesh.Groups)
    return {
        "document_id": document_id,
        "mesh_id": mesh_id,
        "run_id": run_id,
        "nodes": mesh.NodeCount,
        "elements": _counts(mesh),
        "bounds_mm": _bounds(mesh),
        "group_count": len(groups),
        "groups": [_group(mesh, group) for group in groups[:100]],
        "groups_truncated": len(groups) > 100,
    }


def inspect(args: requests.InspectFemMesh) -> MeshInfo:
    mesh, mesh_id, run_id = _source(args)
    return _info(args.document_id, mesh, mesh_id, run_id)


def read_group(args: requests.ReadFemMeshGroup) -> GroupPage:
    mesh, _, _ = _source(args)
    if args.group_id not in mesh.Groups:
        raise CommandError(
            "mesh_group_not_found", "Select a group ID from inspect_fem_mesh."
        )
    group = _group(mesh, args.group_id)
    entities = sorted(mesh.getGroupElements(args.group_id))
    kind = mesh.getGroupElementType(args.group_id)
    end = args.offset + min(50, max(1, args.limit))
    members: list[MeshEntity] = []
    for entity in entities[args.offset : end]:
        if kind == "Node":
            nodes = [entity]
        elif kind == "All":
            nodes = []
        else:
            nodes = list(mesh.getElementNodes(entity))
        members.append(
            {
                "entity_id": entity,
                "node_ids": nodes,
                "positions_mm": [fem._vector(mesh.getNodeById(node)) for node in nodes],
            }
        )
    return {
        "group": group,
        "members": members,
        "next_offset": end if end < len(entities) else None,
    }


def _read_unv(path: Path) -> Any:
    try:
        if _regular_file_size(path) > _MAX_FILE_BYTES:
            raise CommandError(
                "fem_mesh_file_too_large", "Use a UNV mesh file up to 128 MiB."
            )
        mesh = import_module("Fem").FemMesh()
        mesh.read(str(path))
    except (OSError, RuntimeError, ValueError) as error:
        raise CommandError(
            "fem_mesh_read_failed", f"FreeCAD could not read {path.name}: {error}"
        ) from error
    _check_mesh(mesh)
    return mesh


def import_mesh(args: requests.ImportFemMesh) -> MeshImport:
    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    path = _absolute_path(args.path, _SUFFIXES)
    mesh = _read_unv(path)
    with undoable_transaction(document, "Import UNV FEM mesh"):
        obj = document.addObject("Fem::FemMeshObject", "ImportedFemMesh")
        obj.Label = path.stem
        obj.FemMesh = mesh
        document.recompute()
        return {
            "path": str(path),
            "mesh": _info(document.Name, obj.FemMesh, obj.Name, None),
        }


def _manifest(mesh: Any) -> list[tuple[str, str, int]]:
    return sorted(
        (
            mesh.getGroupName(group),
            mesh.getGroupElementType(group),
            len(mesh.getGroupElements(group)),
        )
        for group in mesh.Groups
        if mesh.getGroupElementType(group) in _SUPPORTED_GROUPS
    )


def export_mesh(args: requests.ExportFemMesh) -> MeshExport:
    mesh, mesh_id, run_id = _source(args)
    _check_mesh(mesh)
    with _export_file(args.path, _SUFFIXES) as (staged, path):
        try:
            mesh.write(str(staged), False)
        except (OSError, RuntimeError, ValueError) as error:
            raise CommandError(
                "fem_mesh_write_failed", f"FreeCAD could not write UNV: {error}"
            ) from error
        restored = _read_unv(staged)
        bounds = _bounds(mesh)
        restored_bounds = _bounds(restored)
        if (
            restored.NodeCount != mesh.NodeCount
            or _counts(restored) != _counts(mesh)
            or _manifest(restored) != _manifest(mesh)
            or not all(
                isclose(old, new, rel_tol=1e-10, abs_tol=1e-9)
                for old, new in zip(
                    bounds["minimum"] + bounds["maximum"],
                    restored_bounds["minimum"] + restored_bounds["maximum"],
                    strict=True,
                )
            )
        ):
            raise CommandError(
                "fem_mesh_exchange_loss",
                "UNV round-trip changed mesh counts, supported groups, or dimensions.",
            )
        size = _regular_file_size(staged)
        output = _info(args.document_id, mesh, mesh_id, run_id)
    return {"path": str(path), "size_bytes": size, "mesh": output}


def configure_geometry_group(
    mesh: App.DocumentObject,
    source: App.DocumentObject,
    name: str,
    elements: tuple[str, ...],
    existing: App.DocumentObject | None = None,
) -> App.DocumentObject:
    import ObjectsFem

    group = (
        existing
        if existing is not None
        else ObjectsFem.makeMeshGroup(
            mesh.Document, mesh, use_label=True, name="CadelaMeshGroup"
        )
    )
    if not hasattr(group, "CadelaMeshGroup"):
        group.addProperty("App::PropertyBool", "CadelaMeshGroup", "Cadela")
        group.CadelaMeshGroup = True
        group.setEditorMode("CadelaMeshGroup", 1)
    group.UseLabel = True
    group.Label = name
    group.References = [(source, list(elements))]
    return group


def set_geometry_group(args: requests.SetFemMeshGroup) -> GeometryGroup:
    setup = fem.analysis_setup(
        fem_requests.InspectFemAnalysis(args.document_id, args.analysis_id)
    )
    document = setup.analysis.Document
    document_files._ensure_idle(document)
    groups: list[App.DocumentObject] = setup.mesh.MeshGroupList
    existing = next((obj for obj in groups if obj.Name == args.group_id), None)
    if args.group_id is not None and existing is None:
        raise CommandError(
            "mesh_group_not_found",
            "Choose a geometry group belonging to this analysis.",
        )
    if existing is None and len(groups) >= 32:
        raise CommandError(
            "fem_mesh_group_limit", "An analysis supports up to 32 geometry groups."
        )
    if any(
        (obj.Label if obj.UseLabel else obj.Name).casefold() == args.name.casefold()
        for obj in groups
        if obj != existing
    ):
        raise CommandError(
            "mesh_group_name_conflict", "Choose a distinct mesh group name."
        )
    for name in args.elements:
        require_subelement(setup.source, name)
    with undoable_transaction(document, "Set FEM geometry group"):
        group = configure_geometry_group(
            setup.mesh, setup.source, args.name, args.elements, existing
        )
        document.recompute()
        return {
            "document_id": document.Name,
            "analysis_id": setup.analysis.Name,
            "group_id": group.Name,
            "name": group.Label,
            "source_id": setup.source.Name,
            "elements": list(args.elements),
        }


def add_set(args: requests.AddFemMeshSet) -> MeshWithSet:
    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    obj = require_object(document, args.mesh_id)
    if obj.TypeId != "Fem::FemMeshObject":
        raise CommandError(
            "invalid_fem_mesh",
            "Choose an independent imported or derived FEM mesh.",
        )
    mesh = _mesh(obj)
    available = getattr(
        mesh,
        {"node": "Nodes", "edge": "Edges", "face": "Faces", "volume": "Volumes"}[
            args.kind
        ],
    )
    if not set(args.entity_ids).issubset(available):
        raise CommandError(
            "mesh_entity_not_found",
            f"Every selected entity must be a mesh {args.kind}.",
        )
    if mesh.GroupCount >= 100 or any(
        mesh.getGroupName(group).casefold() == args.name.casefold()
        for group in mesh.Groups
    ):
        raise CommandError(
            "mesh_group_name_conflict",
            "Use a unique name on a mesh with fewer than 100 groups.",
        )
    with undoable_transaction(document, "Add FEM mesh entity set"):
        edited = mesh.copy()
        group = edited.addGroup(args.name, args.kind.title())
        edited.addGroupElements(group, list(args.entity_ids))
        if set(edited.getGroupElements(group)) != set(args.entity_ids):
            raise CommandError(
                "mesh_group_failed",
                "FreeCAD did not store the specified mesh entities.",
            )
        derived = document.addObject("Fem::FemMeshObject", "FemMeshWithSet")
        derived.Label = f"Mesh with {args.name}"
        derived.FemMesh = edited
        document.recompute()
        return {
            "document_id": document.Name,
            "mesh_id": derived.Name,
            "group": _group(derived.FemMesh, group),
        }


def snapshot_mesh(mesh_object: App.DocumentObject, source: App.DocumentObject) -> Any:
    mesh = mesh_object.FemMesh.copy()
    groups = {mesh.getGroupName(group): group for group in mesh.Groups}
    for definition in mesh_object.MeshGroupList:
        if not getattr(definition, "CadelaMeshGroup", False) or definition.Suppressed:
            continue
        elements = [name for _, names in definition.References for name in names]
        kinds = {_KINDS.get(name.rstrip("0123456789")) for name in elements}
        label_prefix = definition.Label.rstrip("0123456789")
        if (
            len(kinds) != 1
            or None in kinds
            or any(obj != source for obj, _ in definition.References)
            or (label_prefix != definition.Label and label_prefix in _KINDS)
        ):
            raise CommandError(
                "invalid_fem_mesh_group",
                f"Set {definition.Label} to one kind of geometry on the meshed source and use a distinct name.",
            )
        kind = _KINDS[elements[0].rstrip("0123456789")]
        ids = set()
        for name in elements:
            if kind == "Node":
                members = mesh.getNodesByVertex(require_subelement(source, name))
            elif name in groups and mesh.getGroupElementType(groups[name]) == kind:
                members = mesh.getGroupElements(groups[name])
            else:
                members = ()
            if not members:
                raise CommandError(
                    "fem_mesh_group_empty",
                    f"Gmsh did not create any {kind.lower()} entities for {name} in {definition.Label}.",
                )
            ids.update(members)
        if definition.Label in groups:
            mesh.removeGroup(groups[definition.Label])
        group = mesh.addGroup(definition.Label, kind)
        mesh.addGroupElements(group, sorted(ids))
    return mesh
