from __future__ import annotations

from math import isclose, isfinite
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from .protocol import CommandError

if TYPE_CHECKING:
    from .fem import Job


class Frame(TypedDict):
    index: int
    kind: Literal["static", "increment", "modal", "buckling"]
    fields: list[str]
    time_s: float | None
    mode: int | None
    frequency_hz: float | None
    load_factor: float | None


class Frames(TypedDict):
    stale: bool
    total: int
    next_offset: int | None
    frames: list[Frame]


def describe(job: Job, results: list[dict[str, Any]]) -> list[Frame]:
    frames: list[Frame] = []
    eigen = job.eigen_solution or {}
    frequencies = {
        row["mode"]: row["frequency_hz"] for row in eigen.get("frequencies", [])
    }
    factors = iter(eigen.get("buckling_factors", []))
    for index, result in enumerate(results):
        frame: Frame = {
            "index": index,
            "kind": "static",
            "fields": [],
            "time_s": None,
            "mode": None,
            "frequency_hz": None,
            "load_factor": None,
        }
        time = result.get("time", float("nan"))
        if job.analysis_type == "frequency":
            number = result.get("number", float("nan"))
            if not isfinite(number) or number not in frequencies:
                continue
            frame.update(
                kind="modal", mode=int(number), frequency_hz=frequencies[number]
            )
        elif job.analysis_type == "buckling":
            if not isfinite(time) or time == 0:
                continue
            factor = next(factors, None)
            if factor is None or not isclose(time, factor["load_factor"], rel_tol=1e-5):
                return []
            frame.update(
                kind="buckling", mode=factor["mode"], load_factor=factor["load_factor"]
            )
        elif (job.analysis_type == "thermomech" or job.track_increments) and isfinite(
            time
        ):
            frame.update(kind="increment", time_s=time)
        if frame["mode"] is not None:
            if result.get("disp"):
                frame["fields"].append("mode_shape")
        else:
            if result.get("disp"):
                frame["fields"].append("displacement_mm")
            if result.get("stress"):
                frame["fields"].append("von_mises_mpa")
            if result.get("temp"):
                frame["fields"].append("temperature_k")
        if frame["fields"]:
            frames.append(frame)
    return frames


def catalog(job: Job) -> list[Frame]:
    if job.frames:
        return job.frames
    if job.nodes and job.solver == "elmer":
        return [
            {
                "index": 0,
                "kind": "static",
                "fields": ["displacement_mm", "von_mises_mpa"],
                "time_s": None,
                "mode": None,
                "frequency_hz": None,
                "load_factor": None,
            }
        ]
    return []


def select(job: Job, index: int | None) -> Frame:
    frames = catalog(job)
    if index is None and frames:
        return frames[-1]
    for frame in frames:
        if frame["index"] == index:
            return frame
    raise CommandError(
        "invalid_fem_result_frame",
        "Choose a frame index returned by list_fem_result_frames.",
    )


def read_native(job: Job) -> Any:
    from feminout.importCcxFrdResults import read_frd_result

    path = job.deck.with_suffix(".frd") if job.deck else None
    if path is None or not path.is_file():
        raise CommandError(
            "fem_results_unavailable", "The retained native result is unavailable."
        )
    return read_frd_result(str(path))
