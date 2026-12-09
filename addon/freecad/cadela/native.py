from __future__ import annotations

from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING, TypedDict

import FreeCAD as App

from .protocol import CommandError

if TYPE_CHECKING:
    import Part

private_documents: set[str] = set()


class ObjectIdentity(TypedDict):
    document_id: str
    object_id: str
    label: str
    label_truncated: bool
    type_id: str


def require_document(document_id: str) -> App.Document:
    document = App.listDocuments().get(document_id)
    if document is None or document_id in private_documents:
        raise CommandError(
            "document_not_found", f"Document {document_id!r} is not open."
        )
    return document


def require_object(document: App.Document, object_id: str) -> App.DocumentObject:
    obj = document.getObject(object_id)
    if obj is None:
        raise CommandError(
            "object_not_found",
            f"Object {object_id!r} is not in document {document.Name!r}.",
        )
    return obj


def object_identity(document: App.Document, obj: App.DocumentObject) -> ObjectIdentity:
    label = obj.Label
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "label": label[:256],
        "label_truncated": len(label) > 256,
        "type_id": obj.TypeId,
    }


@contextmanager
def transaction(
    document: App.Document,
    label: str,
    *,
    refresh_on_abort: App.DocumentObject | None = None,
) -> Generator[None, None, None]:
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
            if refresh_on_abort is not None:
                refresh_on_abort.touch()
                document.recompute()
        except Exception as error:  # noqa: BLE001 -- Preserve the modeling error if rollback also fails.
            App.Console.PrintError(f"Cadela could not roll back {label}: {error}\n")
        raise


def require_shape(obj: App.DocumentObject) -> Part.Shape:
    if getattr(obj, "TypeId", None) in (
        "App::Link",
        "App::LinkPython",
        "App::Part",
        "Assembly::AssemblyObject",
        "Assembly::AssemblyLink",
    ):
        import Part

        shape = Part.getShape(obj)
    else:
        shape = getattr(obj, "Shape", None)
    if shape is None or not hasattr(shape, "isNull") or shape.isNull():
        raise CommandError(
            "shape_unavailable", f"Object {obj.Name!r} has no measurable shape."
        )
    return shape


def require_subelement(obj: App.DocumentObject, name: str) -> Part.Shape:
    shape = require_shape(obj)
    try:
        element = shape.getElement(name)
    except (AttributeError, IndexError, RuntimeError, ValueError) as error:
        raise CommandError(
            "subelement_not_found", f"Object {obj.Name!r} has no {name}."
        ) from error
    if element is None or element.isNull():
        raise CommandError(
            "subelement_not_found", f"Object {obj.Name!r} has no {name}."
        )
    return element


def shape_in_document(obj: App.DocumentObject) -> Part.Shape:
    shape = require_shape(obj).copy()
    if hasattr(obj, "getGlobalPlacement") and hasattr(obj, "Placement"):
        # Preserve the shape's own placement while lifting it out of its parent container.
        shape.Placement = (
            obj.getGlobalPlacement() * obj.Placement.inverse() * shape.Placement
        )
    return shape


def undoable_transaction(
    document: App.Document,
    label: str,
    *,
    refresh_on_abort: App.DocumentObject | None = None,
) -> AbstractContextManager[None]:
    if not document.UndoMode:
        raise CommandError(
            "undo_disabled",
            "Enable Undo in FreeCAD to apply edits that can be rolled back.",
        )
    return transaction(document, label, refresh_on_abort=refresh_on_abort)
