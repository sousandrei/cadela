from dataclasses import dataclass

from .arguments import label, nonempty_string, parameters


@dataclass(frozen=True)
class CreateDocument:
    label: str


@dataclass(frozen=True)
class OpenDocument:
    path: str


@dataclass(frozen=True)
class SaveDocument:
    document_id: str


@dataclass(frozen=True)
class SaveDocumentAs:
    document_id: str
    path: str


def parse_create_document(params: object) -> CreateDocument:
    args = parameters(params, "label")
    return CreateDocument(label(args["label"]))


def parse_open_document(params: object) -> OpenDocument:
    args = parameters(params, "path")
    return OpenDocument(nonempty_string(args["path"], "path"))


def parse_save_document(params: object) -> SaveDocument:
    args = parameters(params, "document_id")
    return SaveDocument(nonempty_string(args["document_id"], "document_id"))


def parse_save_document_as(params: object) -> SaveDocumentAs:
    args = parameters(params, "document_id", "path")
    return SaveDocumentAs(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["path"], "path"),
    )
