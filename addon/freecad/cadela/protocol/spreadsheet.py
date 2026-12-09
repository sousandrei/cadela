from dataclasses import dataclass
from re import fullmatch

from .arguments import CommandError, label, request_parser


@dataclass(frozen=True)
class CreateSpreadsheet:
    document_id: str
    label: str | None = None


@dataclass(frozen=True)
class ReadSpreadsheetCells:
    document_id: str
    sheet_id: str
    addresses: tuple[str, ...]


@dataclass(frozen=True)
class CellEdit:
    address: str
    content: str | None = None
    alias: str | None = None


@dataclass(frozen=True)
class SetSpreadsheetCells:
    document_id: str
    sheet_id: str
    cells: tuple[CellEdit, ...]


@dataclass(frozen=True)
class ImportSpreadsheetCsv:
    document_id: str
    path: str
    label: str | None = None


@dataclass(frozen=True)
class ExportSpreadsheetCsv:
    document_id: str
    sheet_id: str
    path: str


@dataclass(frozen=True)
class CopyParameterTable:
    document_id: str
    sheet_id: str
    destination_document_id: str
    label: str | None = None


def _address(value: object) -> str:
    match = (
        fullmatch(r"[A-Z]{1,2}([1-9][0-9]{0,4})", value)
        if isinstance(value, str)
        else None
    )
    if match is None or int(match[1]) > 16384:
        raise CommandError(
            "invalid_arguments", "Use a cell address from A1 through ZZ16384."
        )
    return match[0]


def _batch(value: object) -> list[object]:
    if not isinstance(value, list) or not 1 <= len(value) <= 16:
        raise CommandError("invalid_arguments", "Supply 1 to 16 cell entries.")
    return value


def _addresses(value: object) -> tuple[str, ...]:
    return tuple(_address(item) for item in _batch(value))


def _content(value: object) -> str:
    if not isinstance(value, str) or len(value) > 256 or "\0" in value:
        raise CommandError(
            "invalid_arguments",
            "Use at most 256 characters of cell content without null bytes.",
        )
    return value


def _alias(value: object) -> str:
    if not isinstance(value, str) or (
        value and fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", value) is None
    ):
        raise CommandError("invalid_arguments", "Use an alias identifier.")
    return value


_edit = request_parser(CellEdit, address=_address, content=_content, alias=_alias)


def _edits(value: object) -> tuple[CellEdit, ...]:
    edits = tuple(_edit(item) for item in _batch(value))
    if len({edit.address for edit in edits}) != len(edits) or any(
        edit.content is None and edit.alias is None for edit in edits
    ):
        raise CommandError(
            "invalid_arguments", "Supply one edit per cell with content or an alias."
        )
    return edits


Mutation = (
    CreateSpreadsheet | SetSpreadsheetCells | ImportSpreadsheetCsv | CopyParameterTable
)
Request = Mutation | ReadSpreadsheetCells | ExportSpreadsheetCsv

PARSERS = {
    "create_spreadsheet": request_parser(CreateSpreadsheet, label=label),
    "read_spreadsheet_cells": request_parser(
        ReadSpreadsheetCells, addresses=_addresses
    ),
    "set_spreadsheet_cells": request_parser(SetSpreadsheetCells, cells=_edits),
    "import_spreadsheet_csv": request_parser(ImportSpreadsheetCsv, label=label),
    "export_spreadsheet_csv": request_parser(ExportSpreadsheetCsv),
    "copy_parameter_table": request_parser(CopyParameterTable, label=label),
}
