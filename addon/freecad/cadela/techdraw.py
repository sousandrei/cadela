from __future__ import annotations

from importlib import import_module
from math import isfinite
from pathlib import Path
from time import monotonic, sleep
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from .interchange import ExportedFile, _export_file, _regular_file_size
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import techdraw as requests


class DrawingView(ObjectIdentity):
    page_id: str
    projection_ids: list[str]


class DrawingDimension(ObjectIdentity):
    view_id: str | None
    references: list[str]
    broken_references: list[str]
    valid: bool
    status: str
    value_mm: float | None


class DrawingPage(ObjectIdentity):
    width_mm: float
    height_mm: float
    title_block: dict[str, str]
    views: list[ObjectIdentity]
    dimensions: list[DrawingDimension]
    truncated: bool


class DrawingEdge(TypedDict):
    reference: str
    length_mm: float
    center_mm: tuple[float, float]


class DrawingEdges(ObjectIdentity):
    edges: list[DrawingEdge]
    next_offset: int | None


_ORIENTATIONS = {
    "front": ((0, -1, 0), (1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "right": ((1, 0, 0), (0, 1, 0)),
    "isometric": ((1, -1, 1), (1, 1, 0)),
}
_DIMENSIONS = {
    "distance": "Distance",
    "horizontal": "DistanceX",
    "vertical": "DistanceY",
    "radius": "Radius",
    "diameter": "Diameter",
}


def _page(request: requests.DrawingPageTarget) -> App.DocumentObject:
    page = require_object(require_document(request.document_id), request.page_id)
    if not page.isDerivedFrom("TechDraw::DrawPage") or page.Template is None:
        raise CommandError(
            "invalid_drawing_page", "Choose a TechDraw page with a template."
        )
    return page


def _part_view(document: App.Document, view_id: str) -> App.DocumentObject:
    view = require_object(document, view_id)
    if not view.isDerivedFrom("TechDraw::DrawViewPart"):
        raise CommandError("invalid_drawing_view", "Choose a TechDraw part projection.")
    return view


def _on_page(page: App.DocumentObject, view_id: str) -> App.DocumentObject:
    view = _part_view(page.Document, view_id)
    if view not in page.Views and not any(
        entry.isDerivedFrom("TechDraw::DrawProjGroup") and view in entry.Views
        for entry in page.Views
    ):
        raise CommandError(
            "invalid_drawing_view", "Choose a source view on this drawing page."
        )
    return view


def _ready(views: list[App.DocumentObject]) -> None:
    deadline = monotonic() + 5.0
    while True:
        Gui.updateGui()
        for view in views:
            if not view.isValid():
                raise CommandError(
                    "drawing_view_failed", f"{view.Name}: {view.getStatusString()}"
                )
        if all(view.getVisibleEdges() for view in views):
            return
        if monotonic() >= deadline:
            raise CommandError(
                "drawing_view_empty", "FreeCAD did not produce visible projected edges."
            )
        sleep(0.01)


def _projected_reference(view: App.DocumentObject, name: str) -> bool:
    if not name:
        return bool(view.getVisibleEdges())
    try:
        if name.startswith("Edge"):
            shape = view.getEdgeBySelection(name)
        elif name.startswith("Vertex"):
            shape = view.getVertexBySelection(name)
        else:
            return False
        return shape is not None and not shape.isNull()
    except (RuntimeError, ValueError, IndexError):
        return False


def _dimension(dimension: App.DocumentObject) -> DrawingDimension:
    links = dimension.References2D
    view = links[0][0] if links else None
    refs = [name for _, names in links for name in names if name]
    broken = [
        name or "(whole view)"
        for source, names in links
        for name in names
        if source is None or not _projected_reference(source, name)
    ]
    valid = dimension.isValid() and view is not None and not broken
    status = dimension.getStatusString()
    value = None
    if valid:
        try:
            raw = dimension.getRawValue()
            if dimension.Type in (
                "Distance",
                "DistanceX",
                "DistanceY",
                "DistanceZ",
                "Radius",
                "Diameter",
            ) and isfinite(raw):
                value = raw
        except (RuntimeError, ValueError) as error:
            valid, status = False, str(error)
    elif broken or view is None:
        status = "A projected reference is missing."
    return {
        **object_identity(dimension.Document, dimension),
        "view_id": view.Name if view is not None else None,
        "references": refs[:24],
        "broken_references": broken[:24],
        "valid": valid,
        "status": status[:512],
        "value_mm": value,
    }


def _page_info(page: App.DocumentObject) -> DrawingPage:
    fields = page.Template.EditableTexts
    views = page.Views
    return {
        **object_identity(page.Document, page),
        "width_mm": page.PageWidth,
        "height_mm": page.PageHeight,
        "title_block": {key: fields[key][:512] for key in sorted(fields)[:40]},
        "views": [object_identity(page.Document, entry) for entry in views[:60]],
        "dimensions": [
            _dimension(entry)
            for entry in views[:60]
            if entry.isDerivedFrom("TechDraw::DrawViewDimension")
        ],
        "truncated": len(views) > 60 or len(fields) > 40,
    }


def create_drawing_page(request: requests.CreateDrawingPage) -> DrawingPage:
    doc = require_document(request.document_id)
    import_module("TechDraw")
    root = Path(App.getResourceDir()) / "Mod" / "TechDraw" / "Templates"
    size = request.size.upper()
    path = next(
        (
            candidate
            for candidate in (
                root / "ISO" / f"{size}_Landscape_ISO5457_minimal.svg",
                root / f"{size}_LandscapeTD.svg",
            )
            if candidate.is_file()
        ),
        None,
    )
    if path is None:
        raise CommandError(
            "drawing_template_missing",
            f"FreeCAD has no editable {size} landscape template.",
        )
    with undoable_transaction(doc, "Cadela: Create drawing page"):
        page = doc.addObject("TechDraw::DrawPage", "Drawing")
        if request.label is not None:
            page.Label = request.label
        template = doc.addObject("TechDraw::DrawSVGTemplate", "DrawingTemplate")
        template.Template = str(path)
        page.Template = template
        page.KeepUpdated = True
        doc.recompute()
        return _page_info(page)


def inspect_drawing_page(request: requests.DrawingPageTarget) -> DrawingPage:
    return _page_info(_page(request))


def set_drawing_title_block(request: requests.SetDrawingTitleBlock) -> DrawingPage:
    page = _page(request)
    texts = dict(page.Template.EditableTexts)
    missing = request.fields.keys() - texts.keys()
    if missing:
        raise CommandError(
            "unknown_title_field",
            f"Unknown title fields: {', '.join(sorted(missing))}.",
        )
    with undoable_transaction(page.Document, "Cadela: Edit drawing title block"):
        page.Template.EditableTexts = {**texts, **request.fields}
        page.Document.recompute()
        return _page_info(page)


def _add_view(page: App.DocumentObject, kind: str) -> App.DocumentObject:
    view = page.Document.addObject(f"TechDraw::{kind}", kind.removeprefix("Draw"))
    page.addView(view)
    return view


def _orient(view: App.DocumentObject, orientation: str) -> None:
    direction, horizontal = _ORIENTATIONS[orientation]
    view.Direction = App.Vector(*direction)
    view.XDirection = App.Vector(*horizontal)


def _new_projection(
    page: App.DocumentObject, options: requests.Projection | requests.ProjectionGroup
) -> tuple[App.DocumentObject, list[App.DocumentObject]]:
    source = require_object(page.Document, options.object_id)
    require_shape(source)
    if isinstance(options, requests.Projection):
        view = _add_view(page, "DrawViewPart")
        view.Source = [source]
        _orient(view, options.orientation)
        return view, []
    view = _add_view(page, "DrawProjGroup")
    view.Source = [source]
    angle = "first angle" if options.first_angle else "third angle"
    view.ProjectionType = next(
        item
        for item in view.getEnumerationsOfProperty("ProjectionType")
        if item.casefold() == angle
    )
    front = view.addProjection("Front")
    _orient(front, "front")
    return view, [
        front,
        *(view.addProjection(name.title()) for name in options.projections),
    ]


def _new_derived_view(
    page: App.DocumentObject, options: requests.Section | requests.Detail
) -> App.DocumentObject:
    base = _on_page(page, options.base_view_id)
    _ready([base])
    if isinstance(options, requests.Section):
        view = _add_view(page, "DrawViewSection")
        view.BaseView = base
        view.Source = base.Source
        horizontal = base.XDirection
        vertical = base.Direction.cross(horizontal)
        directions = {
            "right": -horizontal,
            "left": horizontal,
            "up": -vertical,
            "down": vertical,
        }
        normal = directions[options.direction]
        view.SectionDirection = options.direction.title()
        view.SectionNormal = normal
        view.Direction = normal
        view.XDirection = (
            vertical.cross(normal)
            if options.direction in ("left", "right")
            else horizontal
        )
        view.SectionOrigin = App.Vector(*options.origin_mm)
        view.SectionSymbol = options.mark
    else:
        view = _add_view(page, "DrawViewDetail")
        view.BaseView = base
        view.Source = base.Source
        view.AnchorPoint = App.Vector(*options.center_mm, 0)
        view.Radius = options.radius_mm
        view.Reference = options.mark
    return view


def create_drawing_view(request: requests.CreateDrawingView) -> DrawingView:
    page = _page(request)
    doc = page.Document
    options = request.view
    with undoable_transaction(doc, "Cadela: Create drawing view"):
        children = []
        if isinstance(options, (requests.Projection, requests.ProjectionGroup)):
            view, children = _new_projection(page, options)
        else:
            view = _new_derived_view(page, options)
        if request.scale is not None:
            view.ScaleType = "Custom"
            view.Scale = request.scale
        view.X, view.Y = request.position_mm
        doc.recompute()
        _ready(children or [view])
        return {
            **object_identity(doc, view),
            "page_id": page.Name,
            "projection_ids": [child.Name for child in children],
        }


def inspect_drawing_view(request: requests.InspectDrawingView) -> DrawingEdges:
    doc = require_document(request.document_id)
    view = _part_view(doc, request.view_id)
    _ready([view])
    total = len(view.getVisibleEdges())
    end = min(total, request.offset + min(30, max(1, request.limit)))
    edges: list[DrawingEdge] = []
    for index in range(request.offset, end):
        edge = view.getEdgeByIndex(index)
        if edge is not None and not edge.isNull():
            center = edge.CenterOfMass
            edges.append(
                {
                    "reference": f"Edge{index}",
                    "length_mm": edge.Length,
                    "center_mm": (center.x, center.y),
                }
            )
    return {
        **object_identity(doc, view),
        "edges": edges,
        "next_offset": end if end < total else None,
    }


def add_drawing_dimension(request: requests.AddDrawingDimension) -> DrawingDimension:
    page = _page(request)
    doc = page.Document
    view = _on_page(page, request.view_id)
    _ready([view])
    if any(not _projected_reference(view, ref) for ref in request.references):
        raise CommandError(
            "invalid_drawing_reference",
            "A projected edge or vertex does not exist in this view.",
        )
    if request.kind in ("radius", "diameter"):
        import Part

        if len(request.references) != 1 or not request.references[0].startswith("Edge"):
            raise CommandError(
                "invalid_drawing_reference", "Choose one projected circular edge."
            )
        if not isinstance(
            view.getEdgeBySelection(request.references[0]).Curve, Part.Circle
        ):
            raise CommandError(
                "invalid_drawing_reference",
                "Choose a projected circle or circular arc.",
            )
    with undoable_transaction(doc, "Cadela: Add drawing dimension"):
        if request.kind in ("extent_x", "extent_y"):
            dim = import_module("TechDraw").makeExtentDim(
                view, [], int(request.kind == "extent_y")
            )
        else:
            if not request.references:
                raise CommandError(
                    "invalid_drawing_reference",
                    "Supply the projected edges or vertices to dimension.",
                )
            dim = _add_view(page, "DrawViewDimension")
            dim.Type = _DIMENSIONS[request.kind]
            dim.References2D = [(view, list(request.references))]
        dim.X, dim.Y = request.position_mm
        doc.recompute()
        result = _dimension(dim)
        if not result["valid"] or result["value_mm"] is None:
            raise CommandError("drawing_dimension_failed", result["status"])
        return result


def add_drawing_annotation(request: requests.AddDrawingAnnotation) -> ObjectIdentity:
    page = _page(request)
    with undoable_transaction(page.Document, "Cadela: Add drawing annotation"):
        annotation = _add_view(page, "DrawViewAnnotation")
        annotation.Text = request.text.splitlines()
        annotation.X, annotation.Y = request.position_mm
        page.Document.recompute()
        return object_identity(page.Document, annotation)


def export_drawing(request: requests.ExportDrawing) -> ExportedFile:
    page = _page(request)
    gui = import_module("TechDrawGui")
    with _export_file(request.path, (".svg", ".pdf")) as (staged, destination):
        # Native PDF printing requires the page's GUI view to exist before printing.
        page.ViewObject.show()
        Gui.updateGui()
        export = gui.exportPageAsPdf if staged.suffix == ".pdf" else gui.exportPageAsSvg
        export(page, str(staged))
        size = _regular_file_size(staged)
    return {
        "document_id": page.Document.Name,
        "object_id": page.Name,
        "path": str(destination),
        "size_bytes": size,
    }
