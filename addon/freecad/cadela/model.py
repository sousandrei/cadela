from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from heapq import nsmallest
from typing import TypedDict

import FreeCAD as App

from . import document_files, part_design, properties, view
from .protocol import (
    CaptureView,
    Command,
    CommandError,
    CreateBody,
    CreateBox,
    CreateCircleSketch,
    CreateDocument,
    CreatePad,
    CreateRectangleSketch,
    GetSelection,
    InspectObject,
    ListObjects,
    MeasureObject,
    OpenDocument,
    PocketThroughAll,
    Request,
    SaveDocument,
    SaveDocumentAs,
    SetProperty,
)


class DocumentList(TypedDict):
    documents: list[document_files.DocumentInfo]


class Dimensions(TypedDict):
    length: float
    width: float
    height: float


class ObjectIdentity(TypedDict):
    document_id: str
    object_id: str
    label: str
    label_truncated: bool
    type_id: str


class ObjectInfo(ObjectIdentity):
    dimensions_mm: Dimensions | None


class ObjectInspection(ObjectInfo):
    properties: list[properties.PropertyInfo]
    properties_truncated: bool


class ObjectList(TypedDict):
    objects: list[ObjectIdentity]
    next_cursor: str | None


class PropertyChange(TypedDict):
    document_id: str
    object_id: str
    property: properties.PropertyInfo
    changed: bool


class RectangleSketch(ObjectIdentity):
    body_id: str
    width_mm: float
    height_mm: float
    fully_constrained: bool


class Pad(ObjectIdentity):
    body_id: str
    sketch_id: str
    thickness_mm: float


class CircleSketch(ObjectIdentity):
    body_id: str
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float
    fully_constrained: bool


class Pocket(ObjectIdentity):
    body_id: str
    sketch_id: str
    reversed: bool


Result = (
    document_files.DocumentInfo
    | DocumentList
    | ObjectInfo
    | ObjectInspection
    | ObjectList
    | PropertyChange
    | view.Capture
    | view.Measurement
    | view.Selection
    | ObjectIdentity
    | RectangleSketch
    | Pad
    | CircleSketch
    | Pocket
)


def execute(request: Request) -> Result | None:
    if request is Command.LIST_DOCUMENTS:
        return {
            "documents": [
                document_files.info(doc) for doc in App.listDocuments().values()
            ]
        }
    if isinstance(request, CreateDocument):
        return document_files.info(App.newDocument(request.label))
    if isinstance(request, OpenDocument):
        return document_files.open_document(request.path)
    if isinstance(request, SaveDocument):
        return document_files.save(_document(request.document_id))
    if isinstance(request, SaveDocumentAs):
        return document_files.save_as(_document(request.document_id), request.path)
    if isinstance(request, CreateBox):
        return _create_box(request)
    if isinstance(request, ListObjects):
        return _list_objects(request)
    if isinstance(request, InspectObject):
        document = _document(request.document_id)
        obj = _object(document, request.object_id)
        preview, truncated = properties.inspect(obj, request.property_names)
        return {
            **_object_info(document, obj),
            "properties": preview,
            "properties_truncated": truncated,
        }
    if isinstance(request, SetProperty):
        return _set_property(request)
    if isinstance(request, CaptureView):
        return view.capture(
            _document(request.document_id), request.width, request.height
        )
    if isinstance(request, MeasureObject):
        document = _document(request.document_id)
        return view.measure(document, _object(document, request.object_id))
    if isinstance(request, GetSelection):
        document = (
            _document(request.document_id)
            if request.document_id is not None
            else App.ActiveDocument
        )
        return view.selection(document)
    if isinstance(request, CreateBody):
        document = _document(request.document_id)
        with _transaction(document, "Cadela: Create body"):
            return _object_identity(
                document, part_design.create_body(document, request.label)
            )
    if isinstance(request, CreateRectangleSketch):
        document = _document(request.document_id)
        body = _body(document, request.body_id)
        with _transaction(document, "Cadela: Create rectangle sketch"):
            sketch, width, height = part_design.create_rectangle_sketch(
                document, body, request.width_mm, request.height_mm
            )
            return {
                **_object_identity(document, sketch),
                "body_id": body.Name,
                "width_mm": width,
                "height_mm": height,
                "fully_constrained": sketch.FullyConstrained,
            }
    if isinstance(request, CreatePad):
        document = _document(request.document_id)
        body = _body(document, request.body_id)
        sketch = _object(document, request.sketch_id)
        with _transaction(document, "Cadela: Pad sketch"):
            pad = part_design.create_pad(document, body, sketch, request.thickness_mm)
            return {
                **_object_identity(document, pad),
                "body_id": body.Name,
                "sketch_id": sketch.Name,
                "thickness_mm": pad.Length.Value,
            }
    if isinstance(request, CreateCircleSketch):
        document = _document(request.document_id)
        body = _body(document, request.body_id)
        with _transaction(document, "Cadela: Create circle sketch"):
            sketch, x, y, diameter = part_design.create_circle_sketch(
                document,
                body,
                request.center_x_mm,
                request.center_y_mm,
                request.diameter_mm,
            )
            return {
                **_object_identity(document, sketch),
                "body_id": body.Name,
                "center_x_mm": x,
                "center_y_mm": y,
                "diameter_mm": diameter,
                "fully_constrained": sketch.FullyConstrained,
            }
    if isinstance(request, PocketThroughAll):
        document = _document(request.document_id)
        body = _body(document, request.body_id)
        sketch = _object(document, request.sketch_id)
        with _transaction(document, "Cadela: Pocket through all"):
            pocket = part_design.pocket_through_all(
                document, body, sketch, request.reversed
            )
            return {
                **_object_identity(document, pocket),
                "body_id": body.Name,
                "sketch_id": sketch.Name,
                "reversed": pocket.Reversed,
            }
    return None


def _document(document_id: str) -> App.Document:
    document = App.listDocuments().get(document_id)
    if document is None:
        raise CommandError(
            "document_not_found", f"Document {document_id!r} is not open."
        )
    return document


def _object(document: App.Document, object_id: str) -> App.DocumentObject:
    obj = document.getObject(object_id)
    if obj is None:
        raise CommandError(
            "object_not_found",
            f"Object {object_id!r} is not in document {document.Name!r}.",
        )
    return obj


def _body(document: App.Document, body_id: str) -> App.DocumentObject:
    body = _object(document, body_id)
    if not body.isDerivedFrom("PartDesign::Body"):
        raise CommandError(
            "invalid_body", f"Object {body_id!r} is not a Part Design body."
        )
    return body


def _object_identity(document: App.Document, obj: App.DocumentObject) -> ObjectIdentity:
    label = obj.Label
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "label": label[:256],
        "label_truncated": len(label) > 256,
        "type_id": obj.TypeId,
    }


def _list_objects(request: ListObjects) -> ObjectList:
    document = _document(request.document_id)
    after = ""
    if request.cursor is not None:
        current_document, separator, after = request.cursor.partition(":")
        if current_document != document.Name or not separator or not after:
            raise CommandError(
                "invalid_cursor",
                "Use a cursor returned for this document by freecad_list_objects.",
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
        "objects": [_object_identity(document, obj) for obj in page],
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
    return {**_object_identity(document, obj), "dimensions_mm": dimensions}


def _create_box(request: CreateBox) -> ObjectInfo:
    document = _document(request.document_id)
    with _transaction(document, "Cadela: Create box"):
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


def _set_property(request: SetProperty) -> PropertyChange:
    document = _document(request.document_id)
    obj = _object(document, request.object_id)
    name = request.property_name
    previous = properties.require_editable(obj, name)
    value = properties.coerce(obj, previous, request.value)
    updated = previous
    changed = previous["value"] != value
    if changed:
        with _transaction(document, f"Cadela: Set {name}"):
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


@contextmanager
def _transaction(document: App.Document, label: str) -> Generator[None, None, None]:
    if document.HasPendingTransaction:
        raise CommandError(
            "document_busy", "Finish the active edit in FreeCAD and retry."
        )

    document.openTransaction(label)
    try:
        yield
        document.commitTransaction()
    except Exception:
        try:
            document.abortTransaction()
        except Exception as error:  # noqa: BLE001 -- Preserve the modeling error if rollback also fails.
            App.Console.PrintError(f"Cadela could not roll back {label}: {error}\n")
        raise
