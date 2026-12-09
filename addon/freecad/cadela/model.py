from __future__ import annotations

from typing import TypedDict

import FreeCAD as App

from .protocol import (
    Command,
    CommandError,
    CreateBox,
    CreateDocument,
    InspectObject,
    Request,
)


class DocumentInfo(TypedDict):
    document_id: str
    label: str


class DocumentList(TypedDict):
    documents: list[DocumentInfo]


class Dimensions(TypedDict):
    length: float
    width: float
    height: float


class ObjectInfo(TypedDict):
    document_id: str
    object_id: str
    label: str
    type_id: str
    dimensions_mm: Dimensions | None


Result = DocumentInfo | DocumentList | ObjectInfo


def execute(request: Request) -> Result | None:
    if request is Command.LIST_DOCUMENTS:
        return {
            "documents": [_document_info(doc) for doc in App.listDocuments().values()]
        }
    if isinstance(request, CreateDocument):
        return _document_info(App.newDocument(request.label))
    if isinstance(request, CreateBox):
        return _create_box(request)
    if isinstance(request, InspectObject):
        document = _document(request.document_id)
        obj = document.getObject(request.object_id)
        if obj is None:
            raise CommandError(
                "object_not_found",
                f"Object {request.object_id!r} is not in document {request.document_id!r}.",
            )
        return _object_info(document, obj)
    return None


def _document(document_id: str) -> App.Document:
    document = App.listDocuments().get(document_id)
    if document is None:
        raise CommandError(
            "document_not_found", f"Document {document_id!r} is not open."
        )
    return document


def _document_info(document: App.Document) -> DocumentInfo:
    return {"document_id": document.Name, "label": document.Label}


def _object_info(document: App.Document, obj: App.DocumentObject) -> ObjectInfo:
    dimensions: Dimensions | None = None
    if obj.TypeId == "Part::Box":
        dimensions = {
            "length": obj.Length.Value,
            "width": obj.Width.Value,
            "height": obj.Height.Value,
        }
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "label": obj.Label,
        "type_id": obj.TypeId,
        "dimensions_mm": dimensions,
    }


def _create_box(request: CreateBox) -> ObjectInfo:
    document = _document(request.document_id)
    if document.HasPendingTransaction:
        raise CommandError(
            "document_busy", "Finish the active edit in FreeCAD and retry."
        )

    document.openTransaction("Cadela: Create box")
    try:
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
        result = _object_info(document, box)
        document.commitTransaction()
    except Exception:
        try:
            document.abortTransaction()
        except Exception as error:  # noqa: BLE001 -- Preserve the modeling error if rollback also fails.
            App.Console.PrintError(
                f"Cadela could not roll back box creation: {error}\n"
            )
        raise
    return result
