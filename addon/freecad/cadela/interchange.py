from __future__ import annotations

import errno
import os
from collections.abc import Generator
from contextlib import contextmanager, suppress
from math import radians
from pathlib import Path
from shutil import copyfileobj
from stat import S_ISREG
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, TypedDict

from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    transaction,
)
from .protocol import CommandError
from .protocol import interchange as requests

if TYPE_CHECKING:
    import FreeCAD as App
    import Part

_STEP_SUFFIXES = (".step", ".stp")
_STL_SUFFIXES = (".stl",)


class StepImport(ObjectIdentity):
    path: str
    solid_count: int


class ExportedFile(TypedDict):
    document_id: str
    object_id: str
    path: str
    size_bytes: int


class StlExport(ExportedFile):
    triangle_count: int
    closed: bool


def _absolute_path(value: str, suffixes: tuple[str, ...]) -> Path:
    path = Path(value)
    if not path.is_absolute() or path.suffix.casefold() not in suffixes:
        raise CommandError(
            "invalid_path", f"Use an absolute path ending in {' or '.join(suffixes)}."
        )
    return path


def _regular_file_size(path: Path) -> int:
    status = path.stat()
    if not S_ISREG(status.st_mode) or status.st_size == 0:
        raise OSError("Expected a non-empty regular file.")
    return status.st_size


def import_step(request: requests.ImportStep) -> StepImport:
    import Part

    path = _absolute_path(request.path, _STEP_SUFFIXES)
    document = require_document(request.document_id)
    if getattr(document, "Partial", False):
        raise CommandError(
            "document_partial", "Open the full document in FreeCAD before importing."
        )
    try:
        _regular_file_size(path)
        shape = Part.read(str(path))
        if shape is None or shape.isNull():
            raise ValueError("The STEP file contains no geometry.")
    except FileNotFoundError as error:
        raise CommandError(
            "file_not_found", f"STEP file does not exist: {path}"
        ) from error
    except (OSError, RuntimeError, ValueError, Part.OCCError) as error:
        raise CommandError(
            "import_failed", f"FreeCAD could not read {path}: {error}"
        ) from error

    with transaction(document, "Cadela: Import STEP"):
        obj = document.addObject("Part::Feature", "StepImport")
        obj.Label = path.stem[:256]
        obj.Shape = shape
        document.recompute()
        if not obj.isValid() or obj.Shape.isNull():
            raise CommandError(
                "import_failed", "FreeCAD could not add the imported geometry."
            )
        return {
            **object_identity(document, obj),
            "path": str(path),
            "solid_count": len(obj.Shape.Solids),
        }


def _export_shape(obj: App.DocumentObject) -> Part.Shape:
    shape = require_shape(obj).copy()
    if hasattr(obj, "getGlobalPlacement") and hasattr(obj, "Placement"):
        # Preserve the shape's own placement while lifting it out of its parent container.
        shape.Placement = (
            obj.getGlobalPlacement() * obj.Placement.inverse() * shape.Placement
        )
    return shape


def _publish(source: Path, destination: Path) -> None:
    if os.name == "nt":
        source.rename(destination)
        return
    try:
        os.link(source, destination)
        return
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.ENOTSUP, errno.ENOSYS):
            raise

    # Filesystems without hard links still support exclusive creation.
    with source.open("rb") as contents, destination.open("xb") as output:
        try:
            copyfileobj(contents, output)
            output.flush()
        except OSError:
            with suppress(OSError):
                output.close()
            with suppress(OSError):
                destination.unlink()
            raise


@contextmanager
def _export_file(
    value: str, suffixes: tuple[str, ...]
) -> Generator[tuple[Path, Path], None, None]:
    requested = _absolute_path(value, suffixes)
    try:
        destination = requested.parent.resolve(strict=True) / requested.name
        if os.path.lexists(destination):
            raise FileExistsError(destination)
        with TemporaryDirectory(
            prefix=".cadela-export-", dir=destination.parent
        ) as directory:
            staged = Path(directory) / f"export{requested.suffix.casefold()}"
            yield staged, destination
            _publish(staged, destination)
    except FileExistsError as error:
        raise CommandError(
            "file_exists", f"Export requires a new filename: {requested}"
        ) from error
    except OSError as error:
        raise CommandError(
            "export_failed", f"Could not write {requested}: {error}"
        ) from error


def export_step(request: requests.ExportStep) -> ExportedFile:
    import Part

    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    with _export_file(request.path, _STEP_SUFFIXES) as (staged, destination):
        try:
            _export_shape(obj).exportStep(str(staged))
        except (RuntimeError, ValueError, Part.OCCError) as error:
            raise CommandError(
                "export_failed", f"FreeCAD could not export STEP: {error}"
            ) from error
        size = _regular_file_size(staged)
        with staged.open("rb") as contents:
            header = contents.read(13)
            contents.seek(max(0, size - 128))
            if header != b"ISO-10303-21;" or not contents.read().rstrip().endswith(
                b"END-ISO-10303-21;"
            ):
                raise OSError("FreeCAD produced an incomplete STEP file.")
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "path": str(destination),
        "size_bytes": size,
    }


def export_stl(request: requests.ExportStl) -> StlExport:
    import MeshPart

    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    with _export_file(request.path, _STL_SUFFIXES) as (staged, destination):
        try:
            mesh = MeshPart.meshFromShape(
                Shape=_export_shape(obj),
                LinearDeflection=request.linear_deflection_mm,
                AngularDeflection=radians(request.angular_deflection_deg),
                Relative=False,
            )
            triangles = mesh.CountFacets
            if triangles == 0:
                raise ValueError("The object produced no mesh triangles.")
            closed = mesh.isSolid()
            mesh.write(str(staged), "STL")
        except (RuntimeError, ValueError) as error:
            raise CommandError(
                "export_failed", f"FreeCAD could not export STL: {error}"
            ) from error
        size = _regular_file_size(staged)
        if size != 84 + 50 * triangles:
            raise OSError("The binary STL size does not match the triangle count.")
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "path": str(destination),
        "size_bytes": size,
        "triangle_count": triangles,
        "closed": closed,
    }
