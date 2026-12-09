from dataclasses import dataclass

from .arguments import CommandError, dimension, nonempty_string, parameters


@dataclass(frozen=True)
class ImportStep:
    document_id: str
    path: str


@dataclass(frozen=True)
class ExportStep:
    document_id: str
    object_id: str
    path: str


@dataclass(frozen=True)
class ExportStl:
    document_id: str
    object_id: str
    path: str
    linear_deflection_mm: float
    angular_deflection_deg: float


def parse_import_step(params: object) -> ImportStep:
    args = parameters(params, "document_id", "path")
    return ImportStep(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["path"], "path"),
    )


def parse_export_step(params: object) -> ExportStep:
    args = parameters(params, "document_id", "object_id", "path")
    return ExportStep(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        nonempty_string(args["path"], "path"),
    )


def parse_export_stl(params: object) -> ExportStl:
    args = parameters(
        params,
        "document_id",
        "object_id",
        "path",
        "linear_deflection_mm",
        "angular_deflection_deg",
    )
    linear = dimension(args["linear_deflection_mm"], "linear_deflection_mm")
    angular = args["angular_deflection_deg"]
    if (
        not isinstance(angular, (float, int))
        or isinstance(angular, bool)
        or not 0 < angular <= 180
    ):
        raise CommandError(
            "invalid_arguments",
            "angular_deflection_deg must be greater than 0 and at most 180 degrees.",
        )
    return ExportStl(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        nonempty_string(args["path"], "path"),
        linear,
        float(angular),
    )
