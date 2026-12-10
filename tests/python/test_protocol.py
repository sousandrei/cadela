import unittest

from addon.freecad.cadela.protocol import CommandError, decode_request
from addon.freecad.cadela.protocol.documents import (
    GetDocument,
)
from addon.freecad.cadela.protocol.fem import ReadFemResults
from addon.freecad.cadela.protocol.mechanical import CreateDatumPlane
from addon.freecad.cadela.protocol.objects import (
    CreateBox,
    InspectObject,
)
from addon.freecad.cadela.protocol.part import ExtrudeShape
from addon.freecad.cadela.protocol.part_design import PocketThroughAll
from addon.freecad.cadela.protocol.sketcher import (
    CreateCircleSketch,
    CreateRectangleSketch,
)


class ProtocolTests(unittest.TestCase):
    def test_cam_origin_requires_three_numeric_coordinates(self) -> None:
        message = (
            b'{"protocol":1,"command":"create_cam_job","params":'
            b'{"document_id":"Doc","object_id":"Box","origin_mm":[0,true,12],'
            b'"stock_side_mm":1,"stock_top_mm":1,"safe_above_stock_mm":3,'
            b'"clearance_above_stock_mm":5}}'
        )
        with self.assertRaisesRegex(CommandError, "Y must be a finite number"):
            decode_request(message)

    def test_fem_run_targets_decode_and_reject_invalid_uuids(self) -> None:
        prefix = (
            b'{"protocol":1,"command":"read_fem_results","params":'
            b'{"document_id":"Doc","run_id":'
        )
        run_id = "11111111-2222-4333-8444-555555555555"
        self.assertEqual(
            decode_request(prefix + f'"{run_id}"}}}}'.encode()),
            ReadFemResults("Doc", run_id),
        )
        with self.assertRaisesRegex(CommandError, "run UUID"):
            decode_request(prefix + b'"invalid"}}')

    def test_part_requests_decode_defaults_and_checked_vectors(self) -> None:
        self.assertEqual(
            decode_request(
                b'{"protocol":1,"command":"create_datum_plane","params":'
                b'{"document_id":"Doc","body_id":"Body","plane":"xy"}}'
            ),
            CreateDatumPlane("Doc", "Body", plane="xy"),
        )
        self.assertEqual(
            decode_request(
                b'{"protocol":1,"command":"extrude_shape","params":'
                b'{"document_id":"Doc","object_id":"Sketch","direction":'
                b'{"x":0,"y":0,"z":1},"length_mm":2}}'
            ),
            ExtrudeShape("Doc", "Sketch", (0.0, 0.0, 1.0), 2.0),
        )

    def test_part_bridge_still_rejects_malformed_direct_requests(self) -> None:
        prefix = (
            b'{"protocol":1,"command":"extrude_shape","params":'
            b'{"document_id":"Doc","object_id":"Sketch","direction":{"x":0,"y":0,"z":1},'
        )
        for parameters, message in (
            (b'"length_mm":0', "positive dimension"),
            (b'"length_mm":2,"solid":0', "Boolean"),
            (b'"length_mm":2,"extra":2', "Expected parameters"),
        ):
            with (
                self.subTest(parameters=parameters),
                self.assertRaisesRegex(CommandError, message),
            ):
                decode_request(prefix + parameters + b"}}")

    def test_stl_export_rejects_invalid_tessellation_parameters(self) -> None:
        for linear, angular in (
            (b"0", b"15"),
            (b"0.1", b"0"),
            (b"0.1", b"181"),
            (b"0.1", b"true"),
        ):
            with (
                self.subTest(linear=linear, angular=angular),
                self.assertRaisesRegex(CommandError, "deflection"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"export_stl","params":{"document_id":"Doc",'
                    b'"object_id":"Box","path":"test.stl","linear_deflection_mm":'
                    + linear
                    + b',"angular_deflection_deg":'
                    + angular
                    + b"}}"
                )

    def test_view_tools_reject_invalid_placement_and_subelements(self) -> None:
        invalid_requests = (
            (
                b'"command":"set_object_placement","params":{"document_id":"Doc","object_id":"Box"}',
                "Supply translation",
            ),
            (
                b'"command":"set_object_placement","params":{"document_id":"Doc","object_id":"Box","translation_mm":{"x":true,"y":0,"z":0}}',
                "x must be finite",
            ),
            (
                b'"command":"measure_subelement","params":{"document_id":"Doc","object_id":"Box","subelement":"Face0"}',
                "numbered FreeCAD face or edge",
            ),
            (
                b'"command":"set_selection","params":{"document_id":"Doc","targets":[]}',
                "1 to 16",
            ),
        )
        for request, message in invalid_requests:
            with (
                self.subTest(request=request),
                self.assertRaisesRegex(CommandError, message),
            ):
                decode_request(b'{"protocol":1,' + request + b"}")

    def test_document_control_requires_an_explicit_target_for_edits(self) -> None:
        self.assertEqual(
            decode_request(b'{"protocol":1,"command":"get_document","params":{}}'),
            GetDocument(None),
        )
        for command in (
            b"activate_document",
            b"close_document",
            b"undo_document",
            b"redo_document",
        ):
            with (
                self.subTest(command=command),
                self.assertRaisesRegex(CommandError, "document_id"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"' + command + b'","params":{}}'
                )

    def test_requires_an_integer_protocol_version(self) -> None:
        for value in (b"true", b"1.0", b'"1"'):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(CommandError, "protocol version"),
            ):
                decode_request(b'{"protocol":' + value + b',"command":"ping"}')

    def test_box_command_has_typed_dimensions(self) -> None:
        request = decode_request(
            b'{"protocol":1,"command":"create_box","params":'
            b'{"document_id":"Doc","length_mm":12,"width_mm":24.5,"height_mm":36}}'
        )
        self.assertEqual(request, CreateBox("Doc", 12.0, 24.5, 36.0))

    def test_bad_dimensions_are_rejected(self) -> None:
        for value in (b"0", b"-1", b"true", b"1e309", b'"10"'):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(CommandError, "length_mm"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"create_box","params":'
                    b'{"document_id":"Doc","length_mm":'
                    + value
                    + b',"width_mm":1,"height_mm":1}}'
                )

    def test_list_objects_rejects_bad_limits(self) -> None:
        for value in (b"0", b"101", b"true", b"1.0"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(CommandError, "limit"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"list_objects","params":{"document_id":"Doc","limit":'
                    + value
                    + b"}}"
                )

    def test_empty_property_filter_requests_identity_only(self) -> None:
        request = decode_request(
            b'{"protocol":1,"command":"inspect_object","params":'
            b'{"document_id":"Doc","object_id":"Box","property_names":[]}}'
        )
        self.assertEqual(request, InspectObject("Doc", "Box", ()))

    def test_view_capture_rejects_oversized_images(self) -> None:
        with self.assertRaisesRegex(CommandError, "width must be an integer"):
            decode_request(
                b'{"protocol":1,"command":"capture_view","params":{"document_id":"Doc","width":1025}}'
            )

    def test_rectangle_requires_positive_driving_dimensions(self) -> None:
        request = (
            b'{"protocol":1,"command":"create_rectangle_sketch","params":'
            b'{"document_id":"Doc","body_id":"Body","width_mm":30,"height_mm":20}}'
        )
        self.assertEqual(
            decode_request(request), CreateRectangleSketch("Doc", "Body", 30, 20)
        )
        with self.assertRaisesRegex(CommandError, "height_mm"):
            decode_request(request.replace(b'"height_mm":20', b'"height_mm":0'))

    def test_circle_accepts_signed_coordinates_and_positive_diameter(self) -> None:
        request = (
            b'{"protocol":1,"command":"create_circle_sketch","params":'
            b'{"document_id":"Doc","body_id":"Body","center_x_mm":-5,"center_y_mm":0,"diameter_mm":6}}'
        )
        self.assertEqual(
            decode_request(request), CreateCircleSketch("Doc", "Body", -5, 0, 6)
        )
        with self.assertRaisesRegex(CommandError, "diameter_mm"):
            decode_request(request.replace(b'"diameter_mm":6', b'"diameter_mm":0'))

    def test_pocket_direction_defaults_to_along_the_sketch_normal(self) -> None:
        request = (
            b'{"protocol":1,"command":"pocket_through_all","params":'
            b'{"document_id":"Doc","body_id":"Body","sketch_id":"Sketch"}}'
        )
        self.assertEqual(
            decode_request(request), PocketThroughAll("Doc", "Body", "Sketch", True)
        )
        with self.assertRaisesRegex(CommandError, "reversed must be a Boolean"):
            decode_request(
                request.replace(
                    b'"sketch_id":"Sketch"', b'"sketch_id":"Sketch","reversed":1'
                )
            )
