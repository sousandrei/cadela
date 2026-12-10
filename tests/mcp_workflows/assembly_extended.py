import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


def _vector(x: float = 0, y: float = 0, z: float = 0) -> dict[str, float]:
    return {"x": x, "y": y, "z": z}


def _rotation(pitch: float = 0, roll: float = 0) -> dict[str, float]:
    return {"yaw": 0, "pitch": pitch, "roll": roll}


class _Fixture:
    def __init__(self, client: Client, label: str) -> None:
        self.client = client
        self.doc = {
            "document_id": client.call("create_document", label=label)["document_id"]
        }
        self.source = client.call(
            "create_part_primitive",
            **self.doc,
            primitive={"kind": "box", "length_mm": 4, "width_mm": 4, "height_mm": 4},
        )["object_id"]

    def assembly(self, label: str) -> dict[str, str]:
        target = {
            **self.doc,
            "assembly_id": self.client.call("create_assembly", **self.doc, label=label)[
                "object_id"
            ],
        }
        base = self.component(target)
        self.client.call(
            "set_component_grounded", **target, component_id=base, grounded=True
        )
        return target

    def component(self, target: dict[str, str], **placement: Any) -> str:
        component = self.client.call(
            "insert_assembly_component",
            **target,
            source_object_id=self.source,
        )["object_id"]
        if placement:
            self.client.call(
                "set_object_placement", **self.doc, object_id=component, **placement
            )
        return component

    def joint(
        self,
        target: dict[str, str],
        kind: str,
        first: str,
        second: str,
        *,
        first_options: dict[str, Any] | None = None,
        second_options: dict[str, Any] | None = None,
        **settings: Any,
    ) -> dict[str, Any]:
        return self.client.call(
            "create_assembly_joint",
            **target,
            joint={
                "kind": kind,
                "first": {"component_id": first, **(first_options or {})},
                "second": {"component_id": second, **(second_options or {})},
                **settings,
            },
        )

    def placement(self, target: dict[str, str], component: str) -> dict[str, Any]:
        return next(
            item["placement"]
            for item in self.client.call("inspect_assembly", **target)["components"]
            if item["object_id"] == component
        )

    def solve(self, target: dict[str, str]) -> None:
        result = self.client.call("solve_assembly", **target)
        assert result["applied"], result


def _pose_index(poses: list[dict[str, Any]], joint: str) -> dict[str, Any]:
    return next(pose for pose in poses if pose["joint_id"] == joint)


def _delta(frames: list[dict[str, Any]], joint: str, key: str) -> float:
    return (
        _pose_index(frames[-1]["joints"], joint)[key]
        - _pose_index(frames[0]["joints"], joint)[key]
    )


def _near(actual: float, expected: float) -> None:
    assert math.isclose(actual, expected, abs_tol=1e-5), (actual, expected)


def assembly_extended_joints_workflow(client: Client, directory: Path) -> None:
    fixture = _Fixture(client, "Native Joints")
    for kind, settings in (
        ("ball", {}),
        ("distance", {"distance_mm": 9}),
        ("parallel", {}),
        ("perpendicular", {}),
        ("angle", {"angle_deg": 35}),
    ):
        target = fixture.assembly(kind)
        base = client.call("inspect_assembly", **target)["components"][0]["object_id"]
        member = fixture.component(
            target,
            translation_mm=_vector(x=0 if kind == "distance" else 3, z=14),
            rotation_deg=_rotation(pitch=0 if kind == "distance" else 25),
        )
        connector = {"subelement": "Face6"} if kind == "distance" else None
        joint = fixture.joint(
            target,
            kind,
            base,
            member,
            first_options=connector,
            second_options=connector,
            **settings,
        )
        assert joint["valid"] and joint["kind"] == kind, joint
        fixture.solve(target)
        placement = fixture.placement(target, member)
        if kind == "ball":
            _near(math.dist(tuple(placement["translation_mm"].values()), (0, 0, 0)), 0)
            _near(placement["rotation_deg"]["pitch"], 25)
        elif kind == "distance":
            _near(abs(placement["translation_mm"]["z"]), 9)
        else:
            rot = placement["rotation_deg"]
            alignment = math.cos(math.radians(rot["pitch"])) * math.cos(
                math.radians(rot["roll"])
            )
            if kind == "parallel":
                _near(abs(alignment), 1)
            else:
                _near(alignment, math.cos(math.radians(settings.get("angle_deg", 90))))

    rack_set = fixture.assembly("Rack and pinion")
    base = client.call("inspect_assembly", **rack_set)["components"][0]["object_id"]
    rack = fixture.component(rack_set, translation_mm=_vector(x=10, z=12))
    pinion = fixture.component(rack_set, translation_mm=_vector(z=12))
    rack_axis = _rotation(roll=-90)
    rail = fixture.joint(
        rack_set,
        "slider",
        base,
        rack,
        first_options={
            "translation_mm": _vector(x=10, z=12),
            "rotation_deg": rack_axis,
        },
        second_options={"rotation_deg": rack_axis},
    )["object_id"]
    hinge = fixture.joint(
        rack_set,
        "revolute",
        base,
        pinion,
        first_options={"translation_mm": _vector(z=12)},
    )["object_id"]
    coupling = fixture.joint(
        rack_set,
        "rack_pinion",
        rack,
        pinion,
        first_options={"rotation_deg": rack_axis},
        coupling={"kind": "rack_pinion", "pitch_radius_mm": 10},
    )
    fixture.solve(rack_set)
    sweep = client.call(
        "sample_assembly_motion",
        **rack_set,
        driver_joint_id=hinge,
        track_joint_ids=[rail],
        clearance_pairs=[{"first_component_id": base, "second_component_id": rack}],
        drive={"kind": "angular", "delta_deg": 45},
        samples=5,
    )
    _near(abs(_delta(sweep["frames"], rail, "position_mm")), 10 * math.pi / 4)
    assert all(
        frame["clearances"][0]["status"] == "separated" for frame in sweep["frames"]
    ), sweep

    belt_set = fixture.assembly("Belt")
    base = client.call("inspect_assembly", **belt_set)["components"][0]["object_id"]
    first = fixture.component(belt_set, translation_mm=_vector(z=12))
    second = fixture.component(belt_set, translation_mm=_vector(x=30, z=12))
    input_joint, output_joint = (
        fixture.joint(
            belt_set, "revolute", base, part, first_options={"translation_mm": place}
        )["object_id"]
        for part, place in ((first, _vector(z=12)), (second, _vector(x=30, z=12)))
    )
    belt = fixture.joint(
        belt_set,
        "belt",
        first,
        second,
        coupling={"kind": "belt", "first_radius_mm": 8, "second_radius_mm": 4},
    )
    fixture.solve(belt_set)
    sweep = client.call(
        "sample_assembly_motion",
        **belt_set,
        driver_joint_id=input_joint,
        track_joint_ids=[output_joint],
        drive={"kind": "angular", "delta_deg": 30},
        samples=5,
    )
    _near(_delta(sweep["frames"], output_joint, "angle_deg"), 60)

    path = str(directory / "Native Joints.FCStd")
    client.call("save_document_as", **fixture.doc, path=path)
    close_document(client, fixture.doc["document_id"])
    reopened = client.call("open_document", path=path)["document_id"]
    for target, joint in ((rack_set, coupling), (belt_set, belt)):
        restored = client.call(
            "inspect_assembly_joint",
            **{**target, "document_id": reopened},
            joint_id=joint["object_id"],
        )
        assert restored["coupling"] == joint["coupling"], restored
    close_document(client, reopened)


def assembly_saved_simulation_workflow(client: Client, directory: Path) -> None:
    fixture = _Fixture(client, "Saved Simulations")
    target = fixture.assembly("Independently Driven Guides")
    base = client.call("inspect_assembly", **target)["components"][0]["object_id"]
    slider = fixture.component(target, translation_mm=_vector(z=10))
    shaft = fixture.component(target, translation_mm=_vector(x=20))
    rail = fixture.joint(target, "slider", base, slider)["object_id"]
    hinge = fixture.joint(
        target, "revolute", base, shaft, first_options={"translation_mm": _vector(x=20)}
    )["object_id"]
    fixture.solve(target)
    configured = client.call(
        "create_assembly_simulation",
        **target,
        label="Linear and Angular",
        duration_s=1,
        samples=101,
        drivers=[
            {"joint_id": rail, "drive": {"kind": "linear", "delta_mm": 12}},
            {"joint_id": hinge, "drive": {"kind": "angular", "delta_deg": 60}},
        ],
    )
    assert configured["end_s"] == 1 and configured["step_s"] == 0.01
    args = {"simulation_id": configured["object_id"]}
    initial = client.call("run_assembly_simulation", **target, **args)["frames"]
    assert len(initial) in (101, 102), len(initial)
    _near(_delta(initial, rail, "position_mm"), 12)
    _near(_delta(initial, hinge, "angle_deg"), 60)
    _near(fixture.placement(target, slider)["translation_mm"]["z"], 10)
    path = str(directory / "Saved Simulation.FCStd")
    client.call("save_document_as", **fixture.doc, path=path)
    close_document(client, fixture.doc["document_id"])
    reopened = client.call("open_document", path=path)["document_id"]
    target["document_id"] = reopened
    listed = client.call("inspect_assembly", **target)["simulations"]
    assert [item["object_id"] for item in listed] == [configured["object_id"]], listed
    saved = client.call("inspect_assembly_simulation", **target, **args)
    assert (
        saved["drivers"] == configured["drivers"]
        and saved["step_s"] == configured["step_s"]
    )
    restored = client.call("run_assembly_simulation", **target, **args)["frames"]
    assert len(restored) == len(initial)
    for before, after in zip(initial, restored, strict=True):
        for joint in (rail, hinge):
            for measure in ("position_mm", "angle_deg"):
                _near(
                    _pose_index(before["joints"], joint)[measure],
                    _pose_index(after["joints"], joint)[measure],
                )
    assert not client.call("get_document", document_id=reopened)["modified"]
    close_document(client, reopened)
