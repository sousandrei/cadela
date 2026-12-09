from dataclasses import dataclass
from typing import TypeVar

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


@dataclass(frozen=True)
class GetDocument:
    document_id: str | None


@dataclass(frozen=True)
class DocumentTarget:
    document_id: str


class ActivateDocument(DocumentTarget):
    pass


class CloseDocument(DocumentTarget):
    pass


class DiscardDocument(DocumentTarget):
    pass


class UndoDocument(DocumentTarget):
    pass


class RedoDocument(DocumentTarget):
    pass


class RecomputeDocument(DocumentTarget):
    pass


_Target = TypeVar("_Target", bound=DocumentTarget)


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


def parse_get_document(params: object) -> GetDocument:
    args = parameters(params, optional=("document_id",))
    document_id = args.get("document_id")
    return GetDocument(
        nonempty_string(document_id, "document_id") if document_id is not None else None
    )


def parse_document_target(params: object, target: type[_Target]) -> _Target:
    args = parameters(params, "document_id")
    return target(nonempty_string(args["document_id"], "document_id"))
