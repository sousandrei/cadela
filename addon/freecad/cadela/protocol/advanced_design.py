from dataclasses import dataclass
from math import isfinite
from typing import Literal

from .arguments import (
    CommandError,
    dimension,
    element_name,
    nonempty_string,
    request_parser,
    tagged_kind,
)


@dataclass(frozen=True)
class BodyTarget:
    document_id: str
    body_id: str


@dataclass(frozen=True)
class LoftProfiles(BodyTarget):
    profile_ids: tuple[str, ...]
    subtractive: bool = False
    ruled: bool = False
    feature_id: str | None = None


@dataclass(frozen=True)
class SweepProfile(BodyTarget):
    profile_id: str
    path_id: str
    guide_id: str | None = None
    section_ids: tuple[str, ...] = ()
    subtractive: bool = False
    feature_id: str | None = None


@dataclass(frozen=True)
class ShellThickness(BodyTarget):
    base_id: str
    faces: tuple[str, ...]
    thickness_mm: float
    outward: bool = False
    feature_id: str | None = None


@dataclass(frozen=True)
class DraftFaces(BodyTarget):
    base_id: str
    faces: tuple[str, ...]
    neutral_face: str
    angle_deg: float
    reversed: bool = False
    feature_id: str | None = None


@dataclass(frozen=True)
class LinearStep:
    kind: Literal["linear"]
    axis: Literal["x", "y", "z"]
    spacing_mm: float
    occurrences: int
    reversed: bool = False


@dataclass(frozen=True)
class PolarStep:
    kind: Literal["polar"]
    axis: Literal["x", "y", "z"]
    angle_deg: float
    occurrences: int
    reversed: bool = False


@dataclass(frozen=True)
class MirrorStep:
    kind: Literal["mirror"]
    plane: Literal["xy", "xz", "yz"]
    occurrences = 2


@dataclass(frozen=True)
class ScaleStep:
    kind: Literal["scale"]
    factor: float
    occurrences: int


PatternStep = LinearStep | PolarStep | MirrorStep | ScaleStep


@dataclass(frozen=True)
class MultiTransform(BodyTarget):
    feature_id: str
    steps: tuple[PatternStep, ...]


def _references(value: object, min_count: int, max_count: int) -> tuple[str, ...]:
    if not isinstance(value, list) or not min_count <= len(value) <= max_count:
        raise CommandError(
            "invalid_arguments", f"Supply {min_count} to {max_count} references."
        )
    ids = tuple(nonempty_string(item, "reference") for item in value)
    if len(set(ids)) != len(ids):
        raise CommandError("invalid_arguments", "Use distinct references.")
    return ids


def _face(value: object) -> str:
    face = element_name(value)
    if not face.startswith("Face"):
        raise CommandError("invalid_arguments", "Use a numbered face.")
    return face


def _faces(value: object) -> tuple[str, ...]:
    return tuple(_face(item) for item in _references(value, 1, 16))


def _angle(value: object, maximum: float) -> float:
    angle = dimension(value, "angle_deg")
    if angle > maximum or angle == 90 == maximum:
        raise CommandError(
            "invalid_arguments", "The angle is outside the feature's supported range."
        )
    return angle


_STEP_PARSERS = {
    "linear": request_parser(
        LinearStep, spacing_mm=lambda value: dimension(value, "spacing_mm")
    ),
    "polar": request_parser(PolarStep, angle_deg=lambda value: _angle(value, 360)),
    "mirror": request_parser(MirrorStep),
    "scale": request_parser(ScaleStep, factor=lambda value: dimension(value, "factor")),
}


def _steps(value: object) -> tuple[PatternStep, ...]:
    if not isinstance(value, list) or not 2 <= len(value) <= 4:
        raise CommandError("invalid_arguments", "Supply 2 to 4 pattern steps.")
    steps: list[PatternStep] = []
    total = 1
    for raw in value:
        kind = tagged_kind(raw, tuple(_STEP_PARSERS))
        step = _STEP_PARSERS[kind](raw)
        if not 2 <= step.occurrences <= 100:
            raise CommandError(
                "invalid_arguments", "Each pattern needs 2 to 100 occurrences."
            )
        total *= step.occurrences
        if total > 100 or (
            isinstance(step, LinearStep)
            and not isfinite(step.spacing_mm * (step.occurrences - 1))
        ):
            raise CommandError(
                "invalid_arguments",
                "Use a finite span and at most 100 combined occurrences.",
            )
        steps.append(step)
    return tuple(steps)


Request = LoftProfiles | SweepProfile | ShellThickness | DraftFaces | MultiTransform

PARSERS = {
    "loft_profiles": request_parser(
        LoftProfiles, profile_ids=lambda value: _references(value, 2, 12)
    ),
    "sweep_profile": request_parser(
        SweepProfile, section_ids=lambda value: _references(value, 0, 11)
    ),
    "shell_thickness": request_parser(
        ShellThickness,
        faces=_faces,
        thickness_mm=lambda value: dimension(value, "thickness_mm"),
    ),
    "draft_faces": request_parser(
        DraftFaces,
        faces=_faces,
        neutral_face=_face,
        angle_deg=lambda value: _angle(value, 90),
    ),
    "multi_transform": request_parser(MultiTransform, steps=_steps),
}
