from __future__ import annotations

from pathlib import Path
from stat import S_ISREG
from typing import Literal, TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from .native import ObjectIdentity, object_identity, private_documents, require_document
from .protocol import CommandError, documents


class DocumentInfo(TypedDict):
    document_id: str
    label: str
    path: str | None


class DocumentState(DocumentInfo):
    active: bool
    modified: bool | None
    undo_count: int
    redo_count: int
    needs_recompute: bool


class DocumentClose(TypedDict):
    document_id: str
    state: Literal["close_requested"]


class DiscardedDocument(TypedDict):
    document_id: str
    state: Literal["closed"]


def info(document: App.Document) -> DocumentInfo:
    return {
        "document_id": document.Name,
        "label": document.Label,
        "path": document.FileName or None,
    }


def _gui_document(document_id: str) -> Gui.Document | None:
    try:
        return Gui.getDocument(document_id)
    except NameError:
        return None


def _state(document: App.Document) -> DocumentState:
    gui_document = _gui_document(document.Name)
    return {
        **info(document),
        "active": document == App.ActiveDocument,
        "modified": gui_document.Modified if gui_document is not None else None,
        "undo_count": document.UndoCount,
        "redo_count": document.RedoCount,
        "needs_recompute": document.mustExecute(),
    }


def get_document(request: documents.GetDocument) -> DocumentState:
    document = (
        App.ActiveDocument
        if request.document_id is None
        else require_document(request.document_id)
    )
    if document is None:
        raise CommandError("no_active_document", "FreeCAD has no active document.")
    return _state(document)


def _activate(document: App.Document) -> None:
    gui_document = _gui_document(document.Name)
    if gui_document is None or gui_document.activeView() is None:
        raise CommandError("view_unavailable", "The document has no open FreeCAD view.")
    Gui.setActiveDocument(document.Name)
    if Gui.ActiveDocument != gui_document or App.ActiveDocument != document:
        raise CommandError(
            "activation_failed", "FreeCAD could not activate the document."
        )


def activate_document(request: documents.ActivateDocument) -> DocumentState:
    document = require_document(request.document_id)
    _activate(document)
    return _state(document)


def _ensure_idle(document: App.Document) -> None:
    gui_document = _gui_document(document.Name)
    if document.HasPendingTransaction or (
        gui_document is not None and gui_document.getInEdit() is not None
    ):
        raise CommandError(
            "document_busy", "Finish the active edit in FreeCAD and retry."
        )


def _ensure_closeable(document: App.Document) -> None:
    _ensure_idle(document)
    gui_document = _gui_document(document.Name)
    if gui_document is None or gui_document.activeView() is None:
        raise CommandError("view_unavailable", "The document has no open FreeCAD view.")
    if not document.isClosable():
        raise CommandError(
            "document_not_closable", "FreeCAD cannot close this document now."
        )


def prepare_close(request: documents.CloseDocument) -> App.Document:
    document = require_document(request.document_id)
    _ensure_closeable(document)
    return document


def discard_document(request: documents.DiscardDocument) -> DiscardedDocument:
    document = require_document(request.document_id)
    _ensure_closeable(document)
    document_id = document.Name
    App.closeDocument(document_id)
    if App.listDocuments().get(document_id) is not None:
        raise CommandError("close_failed", "FreeCAD did not close the document.")
    return {"document_id": document_id, "state": "closed"}


def close_document(document: App.Document) -> None:
    _ensure_closeable(document)
    document_id = document.Name
    gui_document = Gui.getDocument(document_id)
    if not gui_document.Modified:
        # Closing a TechDraw tab first changes visibility and can make a saved document dirty.
        App.closeDocument(document_id)
        if App.listDocuments().get(document_id) is not None:
            raise CommandError(
                "close_failed", "FreeCAD did not close the saved document."
            )
        return
    view_count = len(gui_document.mdiViewsOfType("Gui::MDIView"))
    while True:
        _activate(document)
        Gui.runCommand("Std_CloseActiveWindow")
        if view_count <= 1 or App.listDocuments().get(document_id) != document:
            return
        remaining = len(gui_document.mdiViewsOfType("Gui::MDIView"))
        if remaining >= view_count:
            return
        view_count = remaining


def change_history(
    request: documents.UndoDocument | documents.RedoDocument,
) -> DocumentState:
    document = require_document(request.document_id)
    _ensure_idle(document)
    undo = isinstance(request, documents.UndoDocument)
    action = "undo" if undo else "redo"
    count = document.UndoCount if undo else document.RedoCount
    if count == 0:
        raise CommandError(f"no_{action}", f"The document has no step to {action}.")
    if undo:
        document.undo()
    else:
        document.redo()
    remaining = document.UndoCount if undo else document.RedoCount
    if remaining >= count:
        raise CommandError(
            f"{action}_failed", f"FreeCAD could not {action} the transaction."
        )
    document.recompute()
    return _state(document)


def open_document(value: str) -> DocumentInfo:
    path = _path(value)
    try:
        if not S_ISREG(path.stat().st_mode):
            raise CommandError("invalid_path", "Open requires a regular .FCStd file.")
        path = path.resolve(strict=True)
    except FileNotFoundError as error:
        raise CommandError(
            "file_not_found", f"FreeCAD file does not exist: {path}"
        ) from error
    except OSError as error:
        raise CommandError(
            "file_open_failed", f"Could not access {path}: {error}"
        ) from error

    for document in App.listDocuments().values():
        if document.FileName and _same_file(path, Path(document.FileName)):
            return info(document)

    try:
        document = App.openDocument(str(path))
    except (OSError, RuntimeError, ValueError) as error:
        raise CommandError(
            "file_open_failed", f"FreeCAD could not open {path}: {error}"
        ) from error
    if document is None:
        raise CommandError("file_open_failed", f"FreeCAD could not open {path}.")
    return info(document)


def save(document: App.Document) -> DocumentInfo:
    if not document.FileName:
        raise CommandError(
            "document_has_no_path",
            "Use save_document_as for an unsaved document.",
        )
    _ensure_saveable(document)
    path = _path(document.FileName)
    try:
        document.save()
        _verify_saved(path)
    except (OSError, RuntimeError, ValueError) as error:
        raise CommandError(
            "file_save_failed", f"FreeCAD could not save {path}: {error}"
        ) from error
    return _finish_save(document)


def save_as(document: App.Document, value: str) -> DocumentInfo:
    _ensure_saveable(document)
    path = _path(value)
    try:
        path = path.parent.resolve() / path.name
        path.lstat()
    except FileNotFoundError:
        pass
    except OSError as error:
        raise CommandError(
            "file_save_failed", f"Could not access {path}: {error}"
        ) from error
    else:
        raise CommandError("file_exists", f"Save As requires a new filename: {path}")

    for other in App.listDocuments().values():
        if other.FileName and Path(other.FileName).resolve() == path:
            raise CommandError(
                "file_in_use", f"A FreeCAD document is already using {path}."
            )

    previous_path, previous_label = document.FileName, document.Label
    try:
        document.saveAs(str(path))
        _verify_saved(path)
    except Exception as error:
        try:
            if document.FileName != previous_path:
                document.FileName = previous_path
            if document.Label != previous_label:
                document.Label = previous_label
        except (OSError, RuntimeError, ValueError) as restore_error:
            App.Console.PrintError(
                f"Cadela could not restore the previous document filename: {restore_error}\n"
            )
        raise CommandError(
            "file_save_failed", f"FreeCAD could not save {path}: {error}"
        ) from error
    return _finish_save(document)


def _path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute() or path.suffix.casefold() != ".fcstd":
        raise CommandError("invalid_path", "Use an absolute path ending in .FCStd.")
    return path


def _same_file(path: Path, other: Path) -> bool:
    try:
        return path.samefile(other)
    except OSError:
        return False


def _ensure_saveable(document: App.Document) -> None:
    if document.HasPendingTransaction:
        raise CommandError(
            "document_busy", "Finish the active edit in FreeCAD and retry."
        )
    if getattr(document, "Partial", False):
        raise CommandError(
            "document_partial", "Open the full document in FreeCAD before saving."
        )


def _verify_saved(path: Path) -> None:
    status = path.stat()
    if not S_ISREG(status.st_mode) or status.st_size == 0:
        raise OSError("the saved file is missing or empty")


def _finish_save(document: App.Document) -> DocumentInfo:
    gui_document = Gui.getDocument(document.Name)
    if gui_document is not None:
        gui_document.Modified = False
    return info(document)


class DocumentList(TypedDict):
    documents: list[DocumentInfo]


def list_documents() -> DocumentList:
    return {
        "documents": [
            info(doc)
            for name, doc in App.listDocuments().items()
            if name not in private_documents
        ]
    }


def create_document(request: documents.CreateDocument) -> DocumentInfo:
    return info(App.newDocument(request.label))


def open_request(request: documents.OpenDocument) -> DocumentInfo:
    return open_document(request.path)


def save_request(request: documents.SaveDocument) -> DocumentInfo:
    return save(require_document(request.document_id))


def save_as_request(request: documents.SaveDocumentAs) -> DocumentInfo:
    return save_as(require_document(request.document_id), request.path)


class RecomputeFailure(ObjectIdentity):
    status: str


class RecomputeReport(TypedDict):
    document_id: str
    recomputed_count: int
    needs_recompute: bool
    failure_count: int
    failures: list[RecomputeFailure]
    error: str | None


def recompute_document(request: documents.RecomputeDocument) -> RecomputeReport:
    document = require_document(request.document_id)
    _ensure_idle(document)
    error = None
    count = 0
    try:
        count = document.recompute()
    except (RuntimeError, ValueError) as failure:
        error = str(failure)[:512]
    invalid = [obj for obj in document.Objects if not obj.isValid()]
    return {
        "document_id": document.Name,
        "recomputed_count": max(count, 0),
        "needs_recompute": document.mustExecute(),
        "failure_count": len(invalid),
        "failures": [
            {**object_identity(document, obj), "status": obj.getStatusString()[:256]}
            for obj in invalid[:50]
        ],
        "error": error,
    }
