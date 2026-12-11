from math import pi
from types import SimpleNamespace

from tests.python.bridge_fixture import BridgeTestCase


class CamMachineTests(BridgeTestCase):
    def test_rotary_travel_checks_posted_arc_extrema(self) -> None:
        post = self.bridge_module.model.cam_post
        axis = SimpleNamespace(letter="a", minimum_deg=-120, maximum_deg=120)
        assigned = SimpleNamespace(
            profile=SimpleNamespace(
                rotary=SimpleNamespace(axes=[axis], park_machine_z_mm=60)
            ),
            work_offset="G54",
            travel=SimpleNamespace(
                minimum_mm=(-2, -2, -2),
                maximum_mm=(2, 0.5, 65),
                work_origin_machine_mm=(0, 0, 0),
            ),
        )
        start = "G21 G17 G90 G54\nG53 G0 Z60\nG0 A0\nG0 X-1 Y0 Z0\n"
        for arc in ("G2 X1 Y0 I1 J0", "G2 X1 Y0 R1", "G2\nX1 Y0 I1 J0", "G3 I1 J0"):
            with (
                self.subTest(arc=arc),
                self.assertRaisesRegex(post.CommandError, "Posted machine Y reaches 1"),
            ):
                post.check_modal_output(
                    start + arc + "\nM2\n", "linuxcnc", "mm", assigned
                )
        post.check_modal_output(
            start + "G3 X1 Y0 I1 J0\nM2\n", "linuxcnc", "mm", assigned
        )

    def test_wrapped_rotary_preserves_both_directions_at_zero(self) -> None:
        post = self.bridge_module.model.cam_post
        program = "G0 A0\nG1 A350\nG1 A360\nG1 A370\nG1 A360\nG1 A350\n(A370)\n"
        self.assertEqual(
            post.wrap_rotary_output(program, "A"),
            "G0 A0\nG1 A350\nG1 A0\nG1 A10\nG1 A-0\nG1 A-350\n(A370)\n",
        )

    def test_rotary_cut_duration_is_independent_of_inches(self) -> None:
        post = self.bridge_module.model.cam_post
        metric = "G0 X0 Y0 Z10\nG1 A90 F100\nG1 X5 F100\n"
        inch = "G0 X0 Y0 Z1\nG1 A90 F10\nG1 X0.5 F10\n"
        outputs = [post.rotary_inverse_feed(program, "A") for program in (metric, inch)]
        for output in outputs:
            rate = output.split("G93\nG1 A90 F")[1].splitlines()[0]
            self.assertAlmostEqual(float(rate), 20 / pi)
            self.assertIn("G94 F", output)

    def test_removed_machine_cannot_fall_back_to_implicit_post(self) -> None:
        machine = self.bridge_module.model.cam_machine
        job = SimpleNamespace(CadelaMachine=None, CadelaMachineAssigned=True)
        with self.assertRaisesRegex(
            machine.CommandError, "assigned machine was removed"
        ):
            machine.assignment(job)
        job.CadelaMachineAssigned = False
        self.assertIsNone(machine.assignment(job))

    def test_posted_axis_is_checked_after_inch_rounding(self) -> None:
        post = self.bridge_module.model.cam_post
        assigned = SimpleNamespace(
            work_offset="G55",
            travel=SimpleNamespace(
                minimum_mm=(-10, -10, -10),
                maximum_mm=(0.50, 10, 10),
                work_origin_machine_mm=(0, 0, 0),
            ),
        )
        with self.assertRaisesRegex(post.CommandError, "Posted machine X"):
            post.check_modal_output(
                "G90 G55\nG1 X0.020\nM2", "linuxcnc", "inch", assigned
            )

    def test_dynapath_text_is_not_read_as_machine_motion(self) -> None:
        post = self.bridge_module.model.cam_post
        assigned = SimpleNamespace(
            work_offset="G55",
            travel=SimpleNamespace(
                minimum_mm=(-10, -10, -10),
                maximum_mm=(10, 10, 10),
                work_origin_machine_mm=(0, 0, 0),
            ),
        )
        program = "(T)PROJECT: X1000 G28 G70$\nG90 G71\nE02\nG0X1Y2Z3\nM2"
        post.check_units(program, "dynapath", "mm")
        post.check_modal_output(program, "dynapath", "mm", assigned)
        with self.assertRaisesRegex(post.CommandError, "coordinate change"):
            post.check_modal_output(
                program.replace("G0X1", "G52 X1"), "dynapath", "mm", assigned
            )
