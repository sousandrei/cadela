from __future__ import annotations

from pathlib import Path
from stat import S_ISREG
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from .native import require_document
from .protocol import CommandError, documents


class DocumentInfo(TypedDict):
    document_id: str
    label: str
    path: str | None


def info(document: App.Document) -> DocumentInfo:
    return {
        "document_id": document.Name,
        "label": document.Label,
        "path": document.FileName or None,
    }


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
    return {"documents": [info(doc) for doc in App.listDocuments().values()]}


def create_document(request: documents.CreateDocument) -> DocumentInfo:
    return info(App.newDocument(request.label))


def open_request(request: documents.OpenDocument) -> DocumentInfo:
    return open_document(request.path)


def save_request(request: documents.SaveDocument) -> DocumentInfo:
    return save(require_document(request.document_id))


def save_as_request(request: documents.SaveDocumentAs) -> DocumentInfo:
    return save_as(require_document(request.document_id), request.path)
