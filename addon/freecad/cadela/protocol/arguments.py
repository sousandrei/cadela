import math


class CommandError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def parameters(
    value: object, *fields: str, optional: tuple[str, ...] = ()
) -> dict[str, object]:
    if not isinstance(value, dict) or not set(fields) <= value.keys() <= set(
        fields + optional
    ):
        raise CommandError(
            "invalid_arguments", f"Expected parameters: {', '.join(fields)}."
        )
    return value


def nonempty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise CommandError("invalid_arguments", f"{name} must be a non-empty string.")
    return value


def label(value: object) -> str:
    label = nonempty_string(value, "label").strip()
    if len(label) > 128:
        raise CommandError("invalid_arguments", "label must be at most 128 characters.")
    return label


def dimension(value: object, name: str) -> float:
    message = f"{name} must be a finite positive dimension in millimeters."
    dimension = finite_number(value, message)
    if dimension <= 0:
        raise CommandError("invalid_arguments", message)
    return dimension


def finite_number(value: object, message: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise CommandError("invalid_arguments", message)
    try:
        dimension = float(value)
    except OverflowError as error:
        raise CommandError("invalid_arguments", message) from error
    if not math.isfinite(dimension):
        raise CommandError("invalid_arguments", message)
    return dimension
