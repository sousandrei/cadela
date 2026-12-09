from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import TypedDict

import FreeCAD as App

from .protocol import CommandError


class ObjectIdentity(TypedDict):
    document_id: str
    object_id: str
    label: str
    label_truncated: bool
    type_id: str


def require_document(document_id: str) -> App.Document:
    document = App.listDocuments().get(document_id)
    if document is None:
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
def transaction(document: App.Document, label: str) -> Generator[None, None, None]:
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
