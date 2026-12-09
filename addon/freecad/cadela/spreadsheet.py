from __future__ import annotations

from importlib import import_module
from typing import TypedDict

import FreeCAD as App

from .interchange import ExportedFile, _absolute_path, _export_file, _regular_file_size
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import spreadsheet as requests


class Cell(TypedDict):
    address: str
    alias: str | None
    content: str
    value: str | None
    truncated: bool


class Cells(ObjectIdentity):
    valid: bool
    status: str
    cells: list[Cell]


_PREVIEW = 512


def require_sheet(document: App.Document, sheet_id: str) -> App.DocumentObject:
    sheet = require_object(document, sheet_id)
    if not sheet.isDerivedFrom("Spreadsheet::Sheet"):
        raise CommandError("invalid_spreadsheet", f"{sheet_id!r} is not a Spreadsheet.")
    return sheet


def create_spreadsheet(request: requests.CreateSpreadsheet) -> ObjectIdentity:
    document = require_document(request.document_id)
    import_module("Spreadsheet")
    with undoable_transaction(document, "Cadela: Create spreadsheet"):
        sheet = document.addObject("Spreadsheet::Sheet", "Spreadsheet")
        if request.label is not None:
            sheet.Label = request.label
        document.recompute()
        return object_identity(document, sheet)


def import_spreadsheet_csv(request: requests.ImportSpreadsheetCsv) -> ObjectIdentity:
    document = require_document(request.document_id)
    path = _absolute_path(request.path, (".csv",))
    try:
        _regular_file_size(path)
    except OSError as error:
        raise CommandError(
            "import_failed", f"Could not read the CSV file: {error}"
        ) from error
    import_module("Spreadsheet")
    with undoable_transaction(document, "Cadela: Import spreadsheet CSV"):
        sheet = document.addObject("Spreadsheet::Sheet", "Spreadsheet")
        if request.label is not None:
            sheet.Label = request.label
        if not sheet.importFile(str(path), ",", '"', "\\"):
            raise CommandError(
                "import_failed", "FreeCAD could not import the CSV file."
            )
        document.recompute()
        if not sheet.isValid():
            raise CommandError("import_failed", sheet.getStatusString())
        return object_identity(document, sheet)


def export_spreadsheet_csv(request: requests.ExportSpreadsheetCsv) -> ExportedFile:
    sheet = require_sheet(require_document(request.document_id), request.sheet_id)
    if not sheet.isValid():
        raise CommandError(
            "export_failed", "Resolve the spreadsheet's formula errors first."
        )
    with _export_file(request.path, (".csv",)) as (staged, destination):
        if not sheet.exportFile(str(staged), ",", '"', "\\"):
            raise CommandError(
                "export_failed", "FreeCAD could not export the spreadsheet."
            )
        size = _regular_file_size(staged)
    return {
        "document_id": sheet.Document.Name,
        "object_id": sheet.Name,
        "path": str(destination),
        "size_bytes": size,
    }


def copy_parameter_table(request: requests.CopyParameterTable) -> ObjectIdentity:
    source = require_sheet(require_document(request.document_id), request.sheet_id)
    destination = require_document(request.destination_document_id)
    if not source.isValid() or source.OutList:
        raise CommandError(
            "invalid_parameter_table",
            "Use a valid sheet without links to other objects.",
        )
    with undoable_transaction(destination, "Cadela: Copy parameter table"):
        sheet = destination.copyObject(source, False)
        if request.label is not None:
            sheet.Label = request.label
        destination.recompute()
        if not sheet.isValid() or sheet.OutList:
            raise CommandError(
                "invalid_parameter_table",
                "The copy did not resolve its formulas locally.",
            )
        return object_identity(destination, sheet)


def _cell(sheet: App.DocumentObject, address: str) -> Cell:
    content = sheet.getContents(address)
    value = str(sheet.get(address)) if content else None
    return {
        "address": address,
        "alias": sheet.getAlias(address),
        "content": content[:_PREVIEW],
        "value": value[:_PREVIEW] if value is not None else None,
        "truncated": len(content) > _PREVIEW
        or (value is not None and len(value) > _PREVIEW),
    }


def _cells(sheet: App.DocumentObject, addresses: tuple[str, ...]) -> Cells:
    return {
        **object_identity(sheet.Document, sheet),
        "valid": sheet.isValid(),
        "status": sheet.getStatusString()[:_PREVIEW],
        "cells": [_cell(sheet, address) for address in addresses],
    }


def read_spreadsheet_cells(request: requests.ReadSpreadsheetCells) -> Cells:
    sheet = require_sheet(require_document(request.document_id), request.sheet_id)
    return _cells(sheet, request.addresses)


def set_spreadsheet_cells(request: requests.SetSpreadsheetCells) -> Cells:
    document = require_document(request.document_id)
    sheet = require_sheet(document, request.sheet_id)
    dependents = [obj for obj in sheet.InListRecursive if obj.isValid()]
    # FreeCAD keeps the formula error status after restoring cells on abort.
    with undoable_transaction(
        document, "Cadela: Edit spreadsheet cells", refresh_on_abort=sheet
    ):
        for edit in request.cells:
            try:
                if edit.content is not None:
                    sheet.set(edit.address, edit.content)
                if edit.alias is not None:
                    if edit.alias and not sheet.getContents(edit.address):
                        raise ValueError("Enter cell content before naming it.")
                    sheet.setAlias(edit.address, edit.alias)
                    if sheet.getAlias(edit.address) != (edit.alias or None):
                        raise ValueError("FreeCAD did not accept the requested alias.")
            except (RuntimeError, ValueError) as error:
                raise CommandError(
                    "spreadsheet_edit_failed", f"{edit.address}: {error}"
                ) from error
        document.recompute()
        for obj in (sheet, *dependents):
            if not obj.isValid():
                raise CommandError(
                    "spreadsheet_edit_failed", f"{obj.Name}: {obj.getStatusString()}"
                )
        return _cells(sheet, tuple(edit.address for edit in request.cells))
