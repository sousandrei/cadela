from __future__ import annotations

from typing import TYPE_CHECKING

from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    undoable_transaction,
)
from .objects import Placement, placement_info
from .protocol import CommandError
from .protocol import components as requests

if TYPE_CHECKING:
    import FreeCAD as App


class LinkedComponent(ObjectIdentity):
    source: ObjectIdentity | None
    placement: Placement
    inherits_source_placement: bool


def _link_info(document: App.Document, link: App.DocumentObject) -> LinkedComponent:
    source = link.getLinkedObject(False)
    return {
        **object_identity(document, link),
        "source": object_identity(source.Document, source)
        if source is not None and source != link
        else None,
        "placement": placement_info(link.LinkPlacement),
        "inherits_source_placement": link.LinkTransform,
    }


def create_linked_component(request: requests.CreateLinkedComponent) -> LinkedComponent:
    document = require_document(request.document_id)
    source_document = require_document(request.source_document_id)
    source = require_object(source_document, request.source_object_id)
    if source_document != document and not source_document.FileName:
        raise CommandError(
            "source_document_unsaved",
            "Save the source document before creating an external component link.",
        )
    require_shape(source)
    with undoable_transaction(document, "Cadela: Create linked component"):
        link = document.addObject("App::Link", "ComponentLink")
        try:
            link.setLink(source)
            link.LinkTransform = False
        except (RuntimeError, ValueError) as error:
            raise CommandError(
                "link_failed", f"FreeCAD could not create the component link: {error}"
            ) from error
        link.Label = request.label or source.Label
        document.recompute()
        if link.getLinkedObject(False) != source or not link.isValid():
            raise CommandError(
                "link_failed",
                f"FreeCAD did not resolve the component: {link.getStatusString()}",
            )
        require_shape(link)
        return _link_info(document, link)


def inspect_linked_component(
    request: requests.InspectLinkedComponent,
) -> LinkedComponent:
    document = require_document(request.document_id)
    link = require_object(document, request.object_id)
    if not link.isDerivedFrom("App::Link"):
        raise CommandError(
            "invalid_link", f"Object {link.Name!r} is not a FreeCAD App Link."
        )
    return _link_info(document, link)
