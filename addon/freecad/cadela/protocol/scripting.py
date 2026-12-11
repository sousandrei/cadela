from dataclasses import dataclass

from .arguments import CommandError, nonempty_string, request_parser


@dataclass(frozen=True)
class RunPython:
    source: str
    document_id: str | None = None


def _source(value: object) -> str:
    source = nonempty_string(value, "source")
    try:
        size = len(source.encode("utf-8"))
    except UnicodeError as error:
        raise CommandError(
            "invalid_arguments", "Python source must be valid UTF-8."
        ) from error
    if size > 16 * 1024:
        raise CommandError("invalid_arguments", "Python source must be at most 16 KiB.")
    return source


parse = request_parser(RunPython, source=_source)
