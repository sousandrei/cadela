from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from importlib import import_module
from math import ceil, radians
from types import SimpleNamespace

import FreeCAD as App

from . import cam, cam_machine, cam_post, cam_rotary
from .protocol import CommandError

MAX_POSES = 12_000


@dataclass(frozen=True)
class RotaryMove:
    index: int
    rapid: bool
    start: App.Vector
    target: App.Vector
    angles: tuple[float, float]
    poses: list[tuple[App.Vector, App.Vector]]


def continuous_moves(
    op: App.DocumentObject,
    clearance: float,
    axis: str,
    resolution: float | None,
    tool_extent: float,
    *,
    cutting_only: bool = False,
) -> Iterator[RotaryMove]:
    pivot = App.Vector(1, 0, 0) if axis == "a" else App.Vector(0, 1, 0)
    up = App.Vector(0, 0, 1)
    letter = axis.upper()
    other_axes = {"A", "B", "C"} - {letter}
    position = App.Vector(0, 0, clearance)
    angle = 0.0
    used = 0
    for index, command in enumerate(cam._motion(op), 1):
        if command.Name not in {"G0", "G1"}:
            raise CommandError(
                "invalid_cam_path", "Continuous rotary review requires linear moves."
            )
        params = command.Parameters
        if params.keys() & other_axes:
            raise CommandError(
                "invalid_cam_path",
                "The path commands a rotary axis absent from this setup.",
            )
        end = App.Vector(
            *(
                params.get(letter, value)
                for letter, value in zip("XYZ", position, strict=True)
            )
        )
        turn = params.get(letter, angle)
        rapid = command.Name == "G0"
        poses = []
        if resolution is not None and not (cutting_only and rapid):
            linear = end - position
            sweep = linear.Length + abs(radians(turn - angle)) * (
                max(position.cross(pivot).Length, end.cross(pivot).Length) + tool_extent
            )
            count = max(1, ceil(sweep / resolution))
            used += count + 1
            if used > MAX_POSES:
                raise CommandError(
                    "cam_rotary_sample_limit",
                    "Use a coarser resolution or smaller rotary operation.",
                )
            for sample in range(count + 1):
                fraction = sample / count
                inverse = App.Rotation(pivot, -(angle + (turn - angle) * fraction))
                poses.append(
                    (inverse.multVec(position + linear * fraction), inverse.multVec(up))
                )
        yield RotaryMove(index, rapid, position, end, (angle, turn), poses)
        position, angle = end, turn


def indexed_path(op: App.DocumentObject, plane, assigned: cam_machine.Assignment):
    machine = cam_post.machine_config(
        assigned.profile.postprocessor, "mm", assigned.profile
    )
    rotation = import_module("Path.Base.Generator.rotation")
    native = import_module("Path.Base.Util")
    direction = plane.Rotation.multVec(App.Vector(0, 0, 1))
    angles, reason = cam_rotary.solve_table_pose(machine, direction)
    if angles is None:
        raise CommandError("cam_rotary_limit", reason)
    chain = rotation.build_kinematic_chain(machine)
    turn = App.Placement(App.Vector(), rotation.compute_rotation_matrix(chain, angles))
    transform = turn * plane
    return SimpleNamespace(
        Name=op.Name, Path=native.applyPlacementToPath(transform, op.Path)
    ), transform
