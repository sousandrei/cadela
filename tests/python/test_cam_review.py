from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import Mock, patch

from tests.python.bridge_fixture import BridgeTestCase


class Vector(NamedTuple):
    x: float
    y: float
    z: float


def command(code: str, **parameters: float) -> SimpleNamespace:
    return SimpleNamespace(Name=code, Parameters=parameters)


class CamReviewTests(BridgeTestCase):
    def test_operation_rejects_replaced_native_tool_geometry(self) -> None:
        cam = self.bridge_module.model.cam_review.cam
        tool = SimpleNamespace(
            CadelaToolKind="drill", Tool=SimpleNamespace(ShapeType="Drill")
        )
        job = SimpleNamespace(Tools=SimpleNamespace(Group=[tool]))
        cam._check_operation_tool(job, "drill", tool)
        tool.Tool.ShapeType = "Endmill"
        with self.assertRaisesRegex(cam.CommandError, "Use a drill tool from this job"):
            cam._check_operation_tool(job, "drill", tool)

    def test_findings_stay_bounded_when_fixture_review_stops_early(self) -> None:
        review = self.bridge_module.model.cam_review
        job = SimpleNamespace(
            Name="Job", Document=SimpleNamespace(Name="Doc"), Fixtures=["G54"]
        )

        def finish(_job, _args, result, _operations):
            result["findings"].extend(
                review._finding("cam_fixture_collision", str(index))
                for index in range(review.MAX_FINDINGS + 1)
            )
            result["review_complete"] = False

        with (
            patch.object(review.cam, "_job", return_value=job),
            patch.object(review.document_files, "_ensure_idle"),
            patch.object(review.cam, "_source_revision"),
            patch.object(review.cam, "_stale", return_value=False),
            patch.object(review.cam, "_active_operations", return_value=[Mock()]),
            patch.object(
                review.cam_dressup,
                "chain",
                return_value=(SimpleNamespace(CadelaOperationKind="profile"), []),
            ),
            patch.object(review.cam, "_geometry_reviewed", return_value=True),
            patch.object(review.cam, "_stock_is_current", return_value=True),
            patch.object(review.cam, "_stock_checks"),
            patch.object(review, "_inspect_paths", side_effect=finish),
        ):
            result = review.review(SimpleNamespace(travel=None))

        self.assertFalse(result["review_complete"])
        self.assertEqual(len(result["findings"]), review.MAX_FINDINGS)

    def test_checks_rapid_between_operations(self) -> None:
        review = self.bridge_module.model.cam_review
        first = Mock(
            Name="Profile",
            Workplane=None,
            Path=SimpleNamespace(
                Commands=[
                    command("G0", X=0, Y=0, Z=5),
                    command("G1", Z=-1),
                    command("G0", Z=5),
                ]
            ),
        )
        second = Mock(
            Name="Drill",
            Workplane=None,
            Path=SimpleNamespace(
                Commands=[
                    command("G0", X=10, Y=0, Z=5),
                    command("G1", Z=-1),
                    command("G0", Z=5),
                ]
            ),
        )
        fixture = Mock()
        result = {"findings": [], "review_complete": True}

        def intersect(segment, _radius, _fixtures):
            if segment == (Vector(0, 0, 5), Vector(10, 0, 5)):
                yield "Clamp"

        with (
            patch.object(review.App, "Vector", Vector),
            patch.object(
                review.cam, "_active_operations", return_value=[first, second]
            ),
            patch.object(review.cam, "_fixture_ids", return_value=["Clamp"]),
            patch.object(review, "require_object", return_value=fixture),
            patch.object(review.cam, "_local_shape", return_value=fixture),
            patch.object(review.cam, "_path_problem", return_value=None),
            patch.object(review.cam, "_value", return_value=4),
            patch.object(review.cam_dressup, "chain", side_effect=lambda op: (op, [])),
            patch.object(review, "_fixture_hits", side_effect=intersect),
            patch.dict("sys.modules", {"Path": Mock(), "Path.Geom": Mock()}),
        ):
            review._inspect_paths(Mock(), SimpleNamespace(travel=None), result)

        (finding,) = result["findings"]
        self.assertEqual(finding["code"], "cam_fixture_collision")
        self.assertEqual(finding["fixture_id"], "Clamp")
        self.assertEqual(finding["operation_id"], "Drill")
        self.assertEqual(finding["move_index"], 1)

    def test_travel_only_rotary_review_does_not_sample_tool_poses(self) -> None:
        motion = self.bridge_module.model.cam_review.cam_rotary_motion
        op = SimpleNamespace(
            Path=SimpleNamespace(
                Commands=[command("G0", A=10_000), command("G1", A=10_002)]
            )
        )
        with patch.object(motion.App, "Vector", Vector):
            rapid, cut = motion.continuous_moves(op, 15, "a", None, 0)
            self.assertEqual(rapid.poses, [])
            self.assertEqual(cut.angles, (10_000, 10_002))
            op.Path.Commands = [command("G1", B=90)]
            with self.assertRaisesRegex(motion.CommandError, "axis absent"):
                next(motion.continuous_moves(op, 15, "a", None, 0))

    def test_drill_raises_before_traversing_and_keeps_retract_height(self) -> None:
        review = self.bridge_module.model.cam_review
        cycle = command("G83", X=10, Z=-4, R=5, Q=2)
        start = (0, 0, 2)
        operation = SimpleNamespace(
            Path=SimpleNamespace(Commands=[cycle, command("G0", X=20)])
        )
        with (
            patch.object(review.App, "Vector", Vector),
            patch.dict("sys.modules", {"Path": Mock(), "Path.Geom": Mock()}),
        ):
            drilling, next_move = review._moves(operation, start)
            self.assertEqual(next_move.start, (10, 0, 5))
            self.assertEqual(
                list(review._segments(drilling)),
                [
                    (Vector(0, 0, 2), Vector(0, 0, 5)),
                    (Vector(0, 0, 5), Vector(10, 0, 5)),
                    (Vector(10, 0, 5), Vector(10, 0, -4)),
                ],
            )
            cycle.Annotations = {"RetractMode": "G99"}
            drilling, next_move = review._moves(operation, (0, 0, 8))
            self.assertEqual(next_move.start, (10, 0, 5))
            self.assertEqual(
                next(review._segments(drilling)), (Vector(0, 0, 8), Vector(10, 0, 8))
            )
