from __future__ import annotations

from heapq import nsmallest
from typing import TypedDict

import FreeCAD as App

from . import properties
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    transaction,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import objects as requests


class Dimensions(TypedDict):
    length: float
    width: float
    height: float


class ObjectInfo(ObjectIdentity):
    dimensions_mm: Dimensions | None


class ObjectInspection(ObjectInfo):
    properties: list[properties.PropertyInfo]
    properties_truncated: bool
    placement: Placement | None
    visible: bool | None


class ObjectList(TypedDict):
    objects: list[ObjectIdentity]
    next_cursor: str | None


class PropertyChange(TypedDict):
    document_id: str
    object_id: str
    property: properties.PropertyInfo
    changed: bool


def list_objects(request: requests.ListObjects) -> ObjectList:
    document = require_document(request.document_id)
    after = ""
    if request.cursor is not None:
        current_document, separator, after = request.cursor.partition(":")
        if current_document != document.Name or not separator or not after:
            raise CommandError(
                "invalid_cursor",
                "Use a cursor returned for this document by list_objects.",
            )

    page = nsmallest(
        request.limit + 1,
        (obj for obj in document.Objects if obj.Name > after),
        key=lambda obj: obj.Name,
    )
    next_cursor = None
    if len(page) > request.limit:
        page.pop()
        next_cursor = f"{document.Name}:{page[-1].Name}"
    return {
        "objects": [object_identity(document, obj) for obj in page],
        "next_cursor": next_cursor,
    }


def _object_info(document: App.Document, obj: App.DocumentObject) -> ObjectInfo:
    dimensions: Dimensions | None = None
    if obj.TypeId == "Part::Box":
        dimensions = {
            "length": obj.Length.Value,
            "width": obj.Width.Value,
            "height": obj.Height.Value,
        }
    return {**object_identity(document, obj), "dimensions_mm": dimensions}


def create_box(request: requests.CreateBox) -> ObjectInfo:
    document = require_document(request.document_id)
    with transaction(document, "Cadela: Create box"):
        box = document.addObject("Part::Box", "Box")
        box.Length = request.length_mm
        box.Width = request.width_mm
        box.Height = request.height_mm
        document.recompute()
        if box.Shape.isNull():
            raise CommandError(
                "modeling_failed",
                "FreeCAD could not create a solid with those dimensions.",
            )
        return _object_info(document, box)


def set_property(request: requests.SetProperty) -> PropertyChange:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    name = request.property_name
    previous = properties.require_editable(obj, name)
    value = properties.coerce(obj, previous, request.value)
    updated = previous
    changed = previous["value"] != value
    if changed:
        with transaction(document, f"Cadela: Set {name}"):
            setattr(obj, name, value)
            document.recompute()
            if not obj.isValid() or (obj.TypeId == "Part::Box" and obj.Shape.isNull()):
                raise CommandError(
                    "modeling_failed",
                    f"FreeCAD could not recompute {obj.Name!r}: {obj.getStatusString()}",
                )
            updated = properties.describe(obj, name, previous["type_id"])
            if updated["value"] != value:
                raise CommandError(
                    "property_value_rejected",
                    f"FreeCAD did not accept the requested value for {name}.",
                )
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "property": updated,
        "changed": changed,
    }


def inspect_object(request: requests.InspectObject) -> ObjectInspection:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    preview, truncated = properties.inspect(obj, request.property_names)
    view = getattr(obj, "ViewObject", None)
    return {
        **_object_info(document, obj),
        "properties": preview,
        "properties_truncated": truncated,
        "placement": placement_info(obj.Placement)
        if hasattr(obj, "Placement")
        else None,
        "visible": view.Visibility if view is not None else None,
    }


class Translation(TypedDict):
    x: float
    y: float
    z: float


class Rotation(TypedDict):
    yaw: float
    pitch: float
    roll: float


class Placement(TypedDict):
    translation_mm: Translation
    rotation_deg: Rotation


class PlacementChange(TypedDict):
    document_id: str
    object_id: str
    placement: Placement
    changed: bool


class VisibilityChange(TypedDict):
    document_id: str
    object_id: str
    visible: bool
    changed: bool


class ObjectDependencies(TypedDict):
    document_id: str
    object_id: str
    dependencies: list[ObjectIdentity]
    dependencies_truncated: bool
    dependents: list[ObjectIdentity]
    dependents_truncated: bool


class DependencyTarget(TypedDict):
    document_id: str
    object_id: str


class DependencyNode(TypedDict):
    object_id: str
    dependencies: list[DependencyTarget]
    has_more_dependencies: bool


class DocumentDependencies(TypedDict):
    document_id: str
    nodes: list[DependencyNode]
    next_cursor: str | None


def inspect_document_dependencies(
    request: requests.ListObjects,
) -> DocumentDependencies:
    document = require_document(request.document_id)
    page = list_objects(
        requests.ListObjects(document.Name, min(request.limit, 24), request.cursor)
    )
    nodes: list[DependencyNode] = []
    for member in page["objects"]:
        obj = require_object(document, member["object_id"])
        links = obj.OutList
        nodes.append(
            {
                "object_id": obj.Name,
                "dependencies": [
                    {"document_id": link.Document.Name, "object_id": link.Name}
                    for link in links[:24]
                ],
                "has_more_dependencies": len(links) > 24,
            }
        )
    return {
        "document_id": document.Name,
        "nodes": nodes,
        "next_cursor": page["next_cursor"],
    }


def get_object_dependencies(request: requests.ObjectTarget) -> ObjectDependencies:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    dependencies = obj.OutList
    dependents = obj.InList
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "dependencies": [
            object_identity(other.Document, other) for other in dependencies[:50]
        ],
        "dependencies_truncated": len(dependencies) > 50,
        "dependents": [
            object_identity(other.Document, other) for other in dependents[:50]
        ],
        "dependents_truncated": len(dependents) > 50,
    }


def placement_info(value: App.Placement) -> Placement:
    point = value.Base
    yaw, pitch, roll = value.Rotation.getYawPitchRoll()
    return {
        "translation_mm": {"x": point.x, "y": point.y, "z": point.z},
        "rotation_deg": {"yaw": yaw, "pitch": pitch, "roll": roll},
    }


def _same_placement(first: App.Placement, second: App.Placement) -> bool:
    return (first.Base - second.Base).Length <= 1e-9 and first.Rotation.isSame(
        second.Rotation, 1e-10
    )


def set_object_placement(request: requests.SetObjectPlacement) -> PlacementChange:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    if not hasattr(obj, "Placement"):
        raise CommandError(
            "placement_unavailable", f"Object {obj.Name!r} has no placement."
        )
    if (
        not properties.is_editable(obj, "Placement")
        or any(path.startswith("Placement.") for path, _ in obj.ExpressionEngine)
        or getattr(obj, "MapMode", "Deactivated") != "Deactivated"
    ):
        raise CommandError(
            "placement_read_only",
            f"Object {obj.Name!r} has a driven or read-only placement.",
        )
    previous = obj.Placement
    target = App.Placement(
        App.Vector(*request.translation_mm)
        if request.translation_mm is not None
        else previous.Base,
        App.Rotation(*request.rotation_deg)
        if request.rotation_deg is not None
        else previous.Rotation,
    )
    changed = not _same_placement(previous, target)
    if changed:
        with transaction(document, "Cadela: Set placement"):
            obj.Placement = target
            document.recompute()
            if not obj.isValid() or not _same_placement(obj.Placement, target):
                raise CommandError(
                    "placement_rejected",
                    f"FreeCAD did not apply the requested placement of {obj.Name!r}.",
                )
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "placement": placement_info(obj.Placement),
        "changed": changed,
    }


def set_object_visibility(request: requests.SetObjectVisibility) -> VisibilityChange:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    view = getattr(obj, "ViewObject", None)
    if view is None:
        raise CommandError(
            "view_unavailable", f"Object {obj.Name!r} has no view provider."
        )
    changed = view.Visibility != request.visible
    if changed:
        view.Visibility = request.visible
        if view.Visibility != request.visible:
            raise CommandError(
                "visibility_rejected",
                f"FreeCAD did not change the visibility of {obj.Name!r}.",
            )
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "visible": view.Visibility,
        "changed": changed,
    }


def delete_object(request: requests.DeleteObject) -> ObjectIdentity:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    if getattr(obj, "Group", ()) or getattr(obj, "ElementList", ()):
        raise CommandError(
            "object_has_members",
            "Remove or move the object's members before deleting the container.",
        )

    owners = []
    blockers = []
    for dependent in obj.InList:
        containment = dependent.TypeId in (
            "App::DocumentObjectGroup",
            "App::Part",
            "PartDesign::Body",
        )
        if (
            containment
            and obj in dependent.Group
            and getattr(dependent, "BaseFeature", None) != obj
        ):
            owners.append(dependent)
            if getattr(dependent, "Tip", None) == obj:
                blockers.extend(
                    user
                    for user in dependent.InList
                    if user.TypeId not in ("App::DocumentObjectGroup", "App::Part")
                    or dependent not in user.Group
                )
        else:
            blockers.append(dependent)
    if blockers:
        names = ", ".join(
            sorted({f"{item.Document.Name}/{item.Name}" for item in blockers})[:10]
        )
        raise CommandError(
            "object_in_use",
            f"Other objects depend on {obj.Name!r}: {names}. Inspect dependencies before deleting it.",
        )

    identity = object_identity(document, obj)
    with undoable_transaction(document, "Cadela: Delete object"):
        for owner in owners:
            owner.removeObject(obj)
        document.removeObject(identity["object_id"])
        document.recompute()
        if document.getObject(identity["object_id"]) is not None:
            raise CommandError("delete_failed", "FreeCAD did not remove the object.")
    return identity
