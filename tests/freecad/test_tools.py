# SPDX-License-Identifier: LGPL-3.0-only
"""S7 core tools, driven through the public registry API."""

import math
import os
import shutil
import tempfile

from _support import PLATE_VOLUME, DocTestCase, circle_area


class DocumentToolsTest(DocTestCase):
    def test_create_enables_undo_and_activates(self):
        self.assertEqual(self.doc.UndoMode, 1)
        import FreeCAD as App

        self.assertEqual(App.ActiveDocument.Name, self.doc_name)

    def test_inspect_tree(self):
        body, sketch, pad = self.make_plate()
        info = self.call("document.inspect", {"document": self.doc_name})
        self.assertEqual(info["document"], self.doc_name)
        self.assertEqual([n["name"] for n in info["objects"]], [body])
        root = info["objects"][0]
        self.assertEqual(root["type"], "PartDesign::Body")
        self.assertEqual([c["name"] for c in root["children"]], [sketch, pad])
        pad_node = root["children"][1]
        self.assertTrue(pad_node["valid"])
        self.assertEqual(pad_node["label"], pad)
        self.assertVectorAlmostEqual(pad_node["bbox"]["min"], [0, 0, 0])
        self.assertVectorAlmostEqual(pad_node["bbox"]["max"], [100, 60, 8])
        self.assertIn("position", pad_node["placement"])
        self.assertAlmostEqual(pad_node["volume"], PLATE_VOLUME, places=3)
        self.assertEqual(root["children"][0]["sketch"]["dof"], 0)

    def test_save(self):
        self.make_plate()
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, "plate.FCStd")
        result = self.call("document.save", {"path": path})
        self.assertEqual(result["file"], path)
        self.assertTrue(os.path.isfile(path))

    def save_folder(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, folder)
        return folder

    def test_save_rejects_a_non_fcstd_target(self):
        self.make_plate()
        path = os.path.join(self.save_folder(), "plate.step")
        before = self.snapshot()
        err = self.call_error("document.save", {"path": path})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.path", err.message)
        self.assertIn(".FCStd", err.message)
        self.assertEqual(err.details["path"], "params.path")
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.doc.FileName, "")
        self.assertEqual(self.snapshot(), before)

    def test_save_refuses_to_overwrite_unless_asked(self):
        self.make_plate()
        path = os.path.join(self.save_folder(), "plate.FCStd")
        with open(path, "wb") as handle:
            handle.write(b"someone else's file")
        before = self.snapshot()
        err = self.call_error("document.save", {"path": path})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.path", err.message)
        self.assertIn("overwrite", err.message)
        self.assertEqual(err.details["path"], "params.path")
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"someone else's file")
        self.assertEqual(self.doc.FileName, "")
        self.assertEqual(self.snapshot(), before)

        result = self.call("document.save", {"path": path, "overwrite": True})
        self.assertEqual(result["file"], path)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(2), b"PK")  # an FCStd file is a zip archive

    def test_undo_with_nothing_to_undo(self):
        err = self.call_error("document.undo", {})
        self.assertEqual(err.code, "execution_error")

    def test_unknown_document_lists_open_documents(self):
        err = self.call_error("document.inspect", {"document": "MaxFCAgentTst"})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn(self.doc_name, err.details["options"])
        self.assertIn(self.doc_name, err.message)

    def close_every_document(self):
        import FreeCAD as App

        for name in list(App.listDocuments()):
            App.closeDocument(name)
        self.assertIsNone(App.ActiveDocument)

    def test_inspect_without_an_open_document_says_how_to_create_one(self):
        self.close_every_document()
        info = self.call("document.inspect", {})
        self.assertEqual(info, {
            "document": None,
            "objects": [],
            "message": "no document is open; create one with document.create",
        })

    def test_inspect_with_documents_open_but_none_active_lists_them(self):
        import FreeCAD as App

        # Headless, closing the active document leaves the others open with none active.
        App.newDocument("MaxFCAgentSecond")
        App.closeDocument("MaxFCAgentSecond")
        self.assertIsNone(App.ActiveDocument)
        self.assertIn(self.doc_name, App.listDocuments())
        err = self.call_error("document.inspect", {})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("no document is active", err.message)
        self.assertIn(self.doc_name, err.details["options"])

    def test_mutating_tool_with_documents_open_but_none_active_lists_them(self):
        # refs.find_document is shared: every tool defaulting to the active document reports the same.
        import FreeCAD as App

        App.newDocument("MaxFCAgentSecond")
        App.closeDocument("MaxFCAgentSecond")
        err = self.call_error("partdesign.body", {})
        self.assertEqual(err.code, "bad_reference")
        self.assertEqual(err.message, "no document is active; name one of: %s" % ", ".join(sorted(App.listDocuments())))
        self.assertEqual(err.details, {"path": "params.document", "options": sorted(App.listDocuments())})

    def test_inspect_naming_a_document_with_none_open_is_still_an_error(self):
        self.close_every_document()
        err = self.call_error("document.inspect", {"document": "Absent"})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("'Absent' not found", err.message)


class SketchToolTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch_dof(self, geometry, constraints=()):
        result = self.call(
            "sketch.create", {"body": self.body, "plane": "XY", "geometry": geometry, "constraints": list(constraints)}
        )
        sketches = result["verification"]["sketches"]
        self.assertEqual(result["verification"]["invalid_objects"], [], result)
        return sketches[0]["dof"]

    def test_geometry_types(self):
        line = {"type": "line", "start": [0, 0], "end": [10, 0]}
        self.assertEqual(self.sketch_dof([line]), 4)
        self.assertEqual(self.sketch_dof([{"type": "circle", "center": [0, 0], "radius": 3}]), 3)
        arc = {"type": "arc", "center": [0, 0], "radius": 3, "start_angle": 0, "end_angle": 90}
        self.assertEqual(self.sketch_dof([arc]), 5)
        self.assertEqual(self.sketch_dof([{"type": "rectangle", "corner": [1, 1], "width": 4, "height": 2}]), 4)

    def test_each_constraint_type_removes_its_dof(self):
        line0 = {"type": "line", "start": [0, 0], "end": [10, 1]}
        line1 = {"type": "line", "start": [10, 2], "end": [20, 8]}
        circle = {"type": "circle", "center": [5, 10], "radius": 3}
        circle2 = {"type": "circle", "center": [20, 20], "radius": 2}
        cases = [
            ("coincident", [line0, line1], {"geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"}, 6),
            ("coincident", [line0], {"geo1": 0, "pos1": "start", "geo2": -1, "pos2": "start"}, 2),
            ("horizontal", [line0], {"geo1": 0}, 3),
            ("vertical", [line0], {"geo1": 0}, 3),
            ("horizontal", [line0, line1], {"geo1": 0, "pos1": "start", "geo2": 1, "pos2": "end"}, 7),
            ("distance", [line0], {"geo1": 0, "value": 12}, 3),
            ("distance", [line0, line1], {"geo1": 0, "pos1": "start", "geo2": 1, "pos2": "end", "value": 30}, 7),
            ("distance", [line0, line1], {"geo1": 1, "pos1": "start", "geo2": 0, "value": 2}, 7),
            ("distance_x", [line0], {"geo1": 0, "value": 12}, 3),
            ("distance_x", [line0], {"geo1": 0, "pos1": "start", "value": 1}, 3),
            ("distance_y", [line0, line1], {"geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start", "value": 1}, 7),
            ("radius", [circle], {"geo1": 0, "value": 4}, 2),
            ("diameter", [circle], {"geo1": 0, "value": 8}, 2),
            ("equal", [line0, line1], {"geo1": 0, "geo2": 1}, 7),
            ("equal", [circle, circle2], {"geo1": 0, "geo2": 1}, 5),
            ("parallel", [line0, line1], {"geo1": 0, "geo2": 1}, 7),
            ("perpendicular", [line0, line1], {"geo1": 0, "geo2": 1}, 7),
            ("tangent", [line0, circle], {"geo1": 0, "geo2": 1}, 6),
            ("symmetric", [line0, line1], {"geo1": 0, "pos1": "start", "geo2": 0, "pos2": "end", "geo3": 1}, 6),
            ("symmetric", [line0], {"geo1": 0, "pos1": "start", "geo2": 0, "pos2": "end", "geo3": -1, "pos3": "start"}, 2),
            ("lock", [line0], {"geo1": 0, "pos1": "start"}, 2),
            ("fix", [line0], {"geo1": 0}, 0),
        ]
        for kind, geometry, refs, dof in cases:
            constraint = dict(refs, type=kind)
            with self.subTest(constraint=constraint):
                self.assertEqual(self.sketch_dof(geometry, [constraint]), dof)

    def test_point_on_object(self):
        circle = {"type": "circle", "center": [20, 5], "radius": 3}
        line0 = {"type": "line", "start": [0, 0], "end": [10, 1]}
        line1 = {"type": "line", "start": [3, 4], "end": [8, 9]}
        cases = [
            # a circle centre on the X axis and on the Y axis, with or without pos2 "edge"
            ([circle], {"geo1": 0, "pos1": "center", "geo2": -1, "pos2": "edge"}, 2),
            ([circle], {"geo1": 0, "pos1": "center", "geo2": -2, "pos2": "edge"}, 2),
            ([circle], {"geo1": 0, "pos1": "center", "geo2": -1}, 2),
            # a point on a line, and a point on a circle
            ([line0, line1], {"geo1": 1, "pos1": "start", "geo2": 0, "pos2": "edge"}, 7),
            ([line0, circle], {"geo1": 0, "pos1": "end", "geo2": 1}, 6),
        ]
        for geometry, refs, dof in cases:
            constraint = dict(refs, type="point_on_object")
            with self.subTest(constraint=constraint):
                self.assertEqual(self.sketch_dof(geometry, [constraint]), dof)

    def test_point_on_object_puts_a_hole_centre_on_the_x_axis(self):
        result = self.call(
            "sketch.create",
            {
                "body": self.body,
                "plane": "XY",
                "geometry": [{"type": "circle", "center": [20, 5], "radius": 3}],
                "constraints": [
                    {"type": "point_on_object", "geo1": 0, "pos1": "center", "geo2": -1, "pos2": "edge"},
                    {"type": "distance_x", "geo1": -1, "pos1": "start", "geo2": 0, "pos2": "center", "value": 22.5},
                    {"type": "diameter", "geo1": 0, "value": 6},
                ],
            },
        )
        info = result["verification"]["sketches"][0]
        self.assertEqual(info["dof"], 0)
        self.assertEqual(info["conflicting"] + info["redundant"], [])
        circle = self.doc.getObject(result["name"]).Geometry[0]
        self.assertVectorAlmostEqual([circle.Center.x, circle.Center.y, circle.Radius], [22.5, 0, 3])

    def position_error(self, constraint, geometry=None):
        before = self.snapshot()
        err = self.call_error(
            "sketch.create",
            {
                "body": self.body,
                "plane": "XY",
                "geometry": geometry or [{"type": "circle", "center": [22.5, 0], "radius": 3}],
                "constraints": [constraint],
            },
        )
        self.assertEqual(err.code, "invalid_params")
        self.assertNotIn("required", err.message)
        self.assertEqual(self.snapshot(), before)
        return err

    def test_edge_position_on_coincident_names_the_valid_positions(self):
        # The Phase 0 P3 call: a circle centre made coincident with the X axis "edge".
        err = self.position_error({"type": "coincident", "geo1": 0, "pos1": "center", "geo2": -1, "pos2": "edge"})
        self.assertIn("params.constraints[0].pos2", err.message)
        self.assertIn('"edge"', err.message)
        self.assertIn("start, end, center", err.message)
        self.assertIn("point_on_object", err.message)
        self.assertEqual(err.details["path"], "params.constraints[0].pos2")

    def test_edge_position_for_the_point_of_point_on_object(self):
        err = self.position_error({"type": "point_on_object", "geo1": 0, "pos1": "edge", "geo2": -1})
        self.assertIn("params.constraints[0].pos1", err.message)
        self.assertIn("start, end, center", err.message)
        self.assertEqual(err.details["path"], "params.constraints[0].pos1")

    def test_point_position_for_the_curve_of_point_on_object(self):
        err = self.position_error({"type": "point_on_object", "geo1": 0, "pos1": "center", "geo2": -1, "pos2": "start"})
        self.assertIn("params.constraints[0].pos2", err.message)
        self.assertIn('"start"', err.message)
        self.assertIn('"edge"', err.message)
        self.assertEqual(err.details["path"], "params.constraints[0].pos2")

    def test_degenerate_arcs_are_rejected(self):
        cases = [(30, 30), (0, 360), (90, 450), (10, -350), (0, 720)]
        for start, end in cases:
            with self.subTest(start=start, end=end):
                before = self.snapshot()
                arc = {"type": "arc", "center": [0, 0], "radius": 3, "start_angle": start, "end_angle": end}
                err = self.call_error("sketch.create", {"body": self.body, "plane": "XY", "geometry": [arc]})
                self.assertEqual(err.code, "invalid_params")
                self.assertIn("params.geometry[0]", err.message)
                self.assertIn("circle", err.message)
                self.assertEqual(self.snapshot(), before)

    def test_arc_across_zero_degrees_is_valid(self):
        arc = {"type": "arc", "center": [0, 0], "radius": 3, "start_angle": 350, "end_angle": 10}
        result = self.call("sketch.create", {"body": self.body, "plane": "XY", "geometry": [arc]})
        self.assertAlmostEqual(self.doc.getObject(result["name"]).Shape.Edges[0].Length, 3 * math.radians(20), places=6)

    def test_face_of_another_body_is_rejected(self):
        _, _, pad = self.make_plate()
        top = self.find_face(pad, [0, 0, 1])
        before = self.snapshot()
        err = self.call_error(
            "sketch.create",
            {"body": self.body, "face": {"object": pad, "sub": top}, "geometry": [{"type": "circle", "center": [10, 10], "radius": 3}]},
        )
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("params.face.object", err.message)
        self.assertIn(self.body, err.message)
        self.assertEqual(err.details["path"], "params.face.object")
        self.assertEqual(self.snapshot(), before)

    def test_constraint_reference_out_of_range(self):
        before = self.snapshot()
        err = self.call_error(
            "sketch.create",
            {
                "body": self.body,
                "plane": "XY",
                "geometry": [{"type": "line", "start": [0, 0], "end": [1, 0]}],
                "constraints": [{"type": "horizontal", "geo1": 3}],
            },
        )
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.constraints[0].geo1", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_constraint_missing_value(self):
        err = self.call_error(
            "sketch.create",
            {
                "body": self.body,
                "plane": "XY",
                "geometry": [{"type": "line", "start": [0, 0], "end": [1, 0]}],
                "constraints": [{"type": "distance", "geo1": 0}],
            },
        )
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.constraints[0].value", err.message)

    def test_angle_constraints_in_degrees(self):
        # S8: sketch.create takes angle, as sketch.edit does: one line from +X, and between two lines.
        result = self.call(
            "sketch.create",
            {
                "body": self.body,
                "plane": "XY",
                "geometry": [{"type": "line", "start": [0, 0], "end": [10, 3]}, {"type": "line", "start": [0, 0], "end": [2, 10]}],
                "constraints": [
                    {"type": "coincident", "geo1": 0, "pos1": "start", "geo2": 1, "pos2": "start"},
                    {"type": "angle", "geo1": 0, "value": 20},
                    {"type": "angle", "geo1": 0, "geo2": 1, "value": 60},
                ],
            },
        )
        self.assertEqual(result["constraint_map"], ["constraints[0]", "constraints[1]", "constraints[2]"])
        info = result["verification"]["sketches"][0]
        self.assertEqual(info["conflicting"] + info["redundant"], [])
        obj = self.doc.getObject(result["name"])
        self.assertEqual([c.Type for c in obj.Constraints], ["Coincident", "Angle", "Angle"])
        self.assertAlmostEqual(math.degrees(obj.Constraints[2].Value), 60, places=6)
        first, second = obj.Geometry
        a = first.EndPoint - first.StartPoint
        b = second.EndPoint - second.StartPoint
        self.assertAlmostEqual(math.degrees(math.atan2(a.y, a.x)), 20, places=6)
        self.assertAlmostEqual(math.degrees(a.getAngle(b)), 60, places=6)

    def test_angle_on_an_arc_sets_its_span(self):
        # S8: angle with geo1 alone on an arc constrains the arc's span, as in sketch.edit.
        arc = {"type": "arc", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90}
        result = self.call(
            "sketch.create",
            {"body": self.body, "plane": "XY", "geometry": [arc], "constraints": [{"type": "angle", "geo1": 0, "value": 60}]},
        )
        self.assertEqual(result["constraint_map"], ["constraints[0]"])
        obj = self.doc.getObject(result["name"])
        self.assertEqual([c.Type for c in obj.Constraints], ["Angle"])
        span = obj.Geometry[0].LastParameter - obj.Geometry[0].FirstParameter
        self.assertAlmostEqual(math.degrees(span), 60, places=6)

    def test_angle_and_snell_invalid_items_are_rejected_and_rolled_back(self):
        # S8: through sketch.create, an angle or snell item that matches no form, or names a geometry out of
        # range, is an error at its request path and leaves the document unchanged.
        two_lines = [{"type": "line", "start": [0, 0], "end": [10, 3]}, {"type": "line", "start": [0, 0], "end": [2, 10]}]
        snell_without_boundary = self.snell_rays(1.5)
        del snell_without_boundary["constraints"][1]["geo3"]
        snell_out_of_range = self.snell_rays(1.5)
        snell_out_of_range["constraints"][1]["geo3"] = 7
        angle = {"body": self.body, "plane": "XY", "geometry": two_lines}
        cases = {
            "angle with a position": (
                dict(angle, constraints=[{"type": "angle", "geo1": 0, "pos1": "start", "value": 20}]),
                "params.constraints[0].pos1",
                '"start" is not a valid position for angle here; this geometry is used as a whole curve: give "edge" '
                "or leave pos1 out (forms: geo1+value | geo1+geo2+value)",
            ),
            "angle geometry out of range": (
                dict(angle, constraints=[{"type": "angle", "geo1": 0, "geo2": 5, "value": 60}]),
                "params.constraints[0].geo2",
                "geometry index 5 out of range (0..1; -1 is the X axis, -2 the Y axis)",
            ),
            "snell without a boundary": (
                snell_without_boundary,
                "params.constraints[1].geo3",
                "is required for snell (forms: geo1+pos1+geo2+pos2+geo3+value)",
            ),
            "snell boundary out of range": (
                snell_out_of_range,
                "params.constraints[1].geo3",
                "geometry index 7 out of range (0..2; -1 is the X axis, -2 the Y axis)",
            ),
        }
        for case, (params, path, message) in cases.items():
            with self.subTest(case=case):
                before = self.snapshot()
                err = self.call_error("sketch.create", params)
                self.assertEqual(err.code, "invalid_params")
                self.assertEqual(err.message, "%s: %s" % (path, message))
                self.assertEqual(err.details["path"], path)
                self.assertEqual(self.snapshot(), before)

    def snell_rays(self, value):
        return {
            "body": self.body,
            "plane": "XY",
            "geometry": [
                {"type": "line", "start": [0, 10], "end": [5, 0]},
                {"type": "line", "start": [5, 0], "end": [8, -10]},
                {"type": "line", "start": [-5, 0], "end": [15, 0]},
            ],
            "constraints": [
                {"type": "horizontal", "geo1": 2},
                {"type": "snell", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start", "geo3": 2, "value": value},
            ],
        }

    def test_snell_constraint_refracts_the_ray(self):
        # S8: snell adds the GUI's coincident and point on boundary; all three name the request item.
        result = self.call("sketch.create", self.snell_rays(1.5))
        self.assertEqual(result["constraint_map"], ["constraints[0]"] + ["constraints[1]"] * 3)
        obj = self.doc.getObject(result["name"])
        self.assertEqual([c.Type for c in obj.Constraints], ["Horizontal", "Coincident", "PointOnObject", "SnellsLaw"])
        incoming, outgoing, boundary = obj.Geometry
        self.assertLess((incoming.EndPoint - outgoing.StartPoint).Length, 1e-6)
        self.assertAlmostEqual(incoming.EndPoint.y, boundary.StartPoint.y, places=6)
        sin_in = abs((incoming.EndPoint - incoming.StartPoint).normalize().x)
        sin_out = abs((outgoing.EndPoint - outgoing.StartPoint).normalize().x)
        self.assertAlmostEqual(sin_in / sin_out, 1.5, places=6)

    def test_snell_ratio_must_be_positive(self):
        for value in (0, -1.5):
            with self.subTest(value=value):
                before = self.snapshot()
                err = self.call_error("sketch.create", self.snell_rays(value))
                self.assertEqual(err.code, "invalid_params")
                self.assertEqual(err.message, "params.constraints[1].value: the ratio n2/n1 must be > 0")
                self.assertEqual(err.details["path"], "params.constraints[1].value")
                self.assertEqual(self.snapshot(), before)

    def test_plane_or_face_required(self):
        err = self.call_error("sketch.create", {"body": self.body, "geometry": []})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("plane", err.message)

    def test_sketch_on_xz_plane(self):
        result = self.call(
            "sketch.create",
            {"body": self.body, "plane": "XZ", "geometry": [{"type": "circle", "center": [0, 0], "radius": 5}]},
        )
        self.assertVectorAlmostEqual(result["axes"]["normal"], [0, -1, 0])
        self.assertVectorAlmostEqual(result["axes"]["y"], [0, 0, 1])
        pad = self.call("partdesign.pad", {"sketch": result["name"], "length": 10})["name"]
        shape = self.shape(pad)
        self.assertAlmostEqual(shape.Volume, circle_area(5) * 10, places=4)
        self.assertAlmostEqual(shape.BoundBox.YMin, -10, places=6)
        self.assertAlmostEqual(shape.BoundBox.YMax, 0, places=6)

    def test_sketch_on_face_with_offset(self):
        _, _, pad = self.make_plate()
        top = self.find_face(pad, [0, 0, 1])
        result = self.call(
            "sketch.create",
            {"face": {"object": pad, "sub": top}, "offset": 2, "geometry": [{"type": "circle", "center": [10, 10], "radius": 3}]},
        )
        self.assertVectorAlmostEqual(result["axes"]["origin"][2:], [10])
        self.assertVectorAlmostEqual(result["axes"]["normal"], [0, 0, 1])
        self.assertEqual(result["verification"]["invalid_objects"], [])

    def test_bad_face_reference_lists_valid_range(self):
        _, _, pad = self.make_plate()
        before = self.snapshot()
        err = self.call_error("sketch.create", {"face": {"object": pad, "sub": "Face9"}, "geometry": []})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("Face1..Face6", err.message)
        self.assertEqual(self.snapshot(), before)


class FeatureToolsTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body, self.sketch, self.pad = self.make_plate()

    def circle_on_top(self, radius, center=(10, 10)):
        top = self.find_face(self.pad, [0, 0, 1])
        return self.call(
            "sketch.create",
            {"face": {"object": self.pad, "sub": top}, "geometry": [{"type": "circle", "center": list(center), "radius": radius}]},
        )["name"]

    def body_volume(self):
        return self.shape(self.body).Volume

    def test_pocket_through_all(self):
        sketch = self.circle_on_top(3)
        result = self.call("partdesign.pocket", {"sketch": sketch, "through_all": True})
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME - circle_area(3) * 8, places=3)

    def test_pocket_length(self):
        sketch = self.circle_on_top(3)
        self.call("partdesign.pocket", {"sketch": sketch, "length": 3})
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME - circle_area(3) * 3, places=3)

    def test_pocket_needs_length_or_through_all(self):
        sketch = self.circle_on_top(3)
        before = self.snapshot()
        err = self.call_error("partdesign.pocket", {"sketch": sketch})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.length", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_length_with_through_all_is_rejected(self):
        sketch = self.circle_on_top(3)
        before = self.snapshot()
        for tool in ("partdesign.pocket", "partdesign.pad"):
            err = self.call_error(tool, {"sketch": sketch, "through_all": True, "length": 5})
            self.assertEqual(err.code, "invalid_params")
            self.assertIn("params.length", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_reversed_with_midplane_is_rejected(self):
        sketch = self.circle_on_top(3)
        before = self.snapshot()
        err = self.call_error("partdesign.pocket", {"sketch": sketch, "length": 3, "midplane": True, "reversed": True})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.reversed", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_pad_reversed_and_midplane(self):
        body = self.call("partdesign.body", {})["name"]
        circle = [{"type": "circle", "center": [0, 0], "radius": 2}]
        s1 = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": circle})["name"]
        p1 = self.call("partdesign.pad", {"sketch": s1, "length": 10, "reversed": True})["name"]
        box = self.shape(p1).BoundBox
        self.assertAlmostEqual(box.ZMin, -10, places=6)
        self.assertAlmostEqual(box.ZMax, 0, places=6)
        self.call("object.delete", {"object": p1})
        p2 = self.call("partdesign.pad", {"sketch": s1, "length": 10, "midplane": True})["name"]
        box = self.shape(p2).BoundBox
        self.assertAlmostEqual(box.ZMin, -5, places=6)
        self.assertAlmostEqual(box.ZMax, 5, places=6)

    def test_pad_through_all(self):
        below = self.call(
            "sketch.create",
            {"body": self.body, "plane": "XY", "offset": -10, "geometry": [{"type": "circle", "center": [50, 30], "radius": 2}]},
        )["name"]
        self.call("partdesign.pad", {"sketch": below, "through_all": True})
        box = self.shape(self.body).BoundBox
        self.assertAlmostEqual(box.ZMin, -10, places=6)
        self.assertAlmostEqual(box.ZMax, 8, places=6)
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME + circle_area(2) * 10, places=3)

    def vertical_edges(self):
        topo = self.call("shape.topology", {"object": self.pad})
        return [
            e["name"]
            for e in topo["edges"]
            if e["curve"] == "Line" and abs(abs(e["start"][2] - e["end"][2]) - 8) < 1e-6
        ]

    def test_fillet(self):
        edges = self.vertical_edges()
        self.assertEqual(len(edges), 4)
        result = self.call("partdesign.fillet", {"object": self.pad, "edges": edges, "radius": 5})
        self.assertEqual(result["verification"]["recompute"], "ok")
        removed = 4 * (25 - circle_area(5) / 4) * 8
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME - removed, places=3)

    def test_chamfer_on_body_tip(self):
        topo = self.call("shape.topology", {"object": self.body})
        front_top = [
            e["name"]
            for e in topo["edges"]
            if e["length"] > 99 and abs(e["start"][1]) < 1e-6 and abs(e["start"][2] - 8) < 1e-6
        ]
        self.assertEqual(len(front_top), 1)
        self.call("partdesign.chamfer", {"object": self.body, "edges": front_top, "size": 1})
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME - 0.5 * 100, places=3)

    def test_bad_edge_reference_lists_valid_range(self):
        before = self.snapshot()
        err = self.call_error("partdesign.fillet", {"object": self.pad, "edges": ["Edge99"], "radius": 1})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("Edge1..Edge12", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_bad_object_reference_lists_closest(self):
        before = self.snapshot()
        err = self.call_error("partdesign.pad", {"sketch": "Skech", "length": 1})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn(self.sketch, err.details["closest"])
        self.assertIn(self.sketch, err.message)
        self.assertEqual(self.snapshot(), before)

    def test_topology(self):
        topo = self.call("shape.topology", {"object": self.pad})
        self.assertEqual(len(topo["faces"]), 6)
        self.assertEqual(len(topo["edges"]), 12)
        top = [f for f in topo["faces"] if f["name"] == self.find_face(self.pad, [0, 0, 1])][0]
        self.assertEqual(top["surface"], "Plane")
        self.assertAlmostEqual(top["area"], 6000, places=6)
        self.assertVectorAlmostEqual(top["center"], [50, 30, 8])
        edge = topo["edges"][0]
        for key in ("name", "curve", "length", "start", "end"):
            self.assertIn(key, edge)

        sketch = self.circle_on_top(3)
        pocket = self.call("partdesign.pocket", {"sketch": sketch, "through_all": True})["name"]
        topo = self.call("shape.topology", {"object": pocket})
        circles = [e for e in topo["edges"] if e["curve"] == "Circle"]
        self.assertTrue(circles)
        self.assertAlmostEqual(circles[0]["radius"], 3, places=6)
        cylinders = [f for f in topo["faces"] if f["surface"] == "Cylinder"]
        self.assertAlmostEqual(cylinders[0]["radius"], 3, places=6)
        self.assertVectorAlmostEqual([abs(c) for c in cylinders[0]["axis"]], [0, 0, 1])

    def test_object_set(self):
        self.call("object.set", {"object": self.pad, "property": "Length", "value": 10})
        self.assertAlmostEqual(self.body_volume(), 100 * 60 * 10, places=3)
        self.call("object.set", {"object": self.pad, "property": "Reversed", "value": True})
        self.assertAlmostEqual(self.shape(self.body).BoundBox.ZMax, 0, places=6)
        self.call("object.set", {"object": self.pad, "property": "Label", "value": "Base plate"})
        self.assertEqual(self.doc.getObject(self.pad).Label, "Base plate")
        # Label references resolve too.
        self.call("object.set", {"object": "Base plate", "property": "Length", "value": 8})
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME, places=3)

    def test_object_set_returns_the_value_that_took_effect(self):
        cases = [
            ("Length", 10, 10.0),
            ("Length", "12 mm", 12.0),
            ("Type", 1, "UpToLast"),
            ("Reversed", 1, True),
        ]
        for prop, value, effective in cases:
            with self.subTest(prop=prop, value=value):
                result = self.call("object.set", {"object": self.pad, "property": prop, "value": value})
                self.assertEqual(result["value"], effective)
                self.assertIs(type(result["value"]), type(effective))
        # Labels are unique: asking for a taken label gives another one.
        result = self.call("object.set", {"object": self.pad, "property": "Label", "value": self.sketch})
        self.assertEqual(result["value"], self.doc.getObject(self.pad).Label)
        self.assertNotEqual(result["value"], self.sketch)

    def test_delete_mid_body_feature_relinks_the_next_and_tip_moves(self):
        first = self.call("partdesign.pocket", {"sketch": self.circle_on_top(3, (10, 10)), "through_all": True})["name"]
        second = self.call("partdesign.pocket", {"sketch": self.circle_on_top(3, (90, 50)), "through_all": True})["name"]
        self.assertEqual(self.doc.getObject(second).BaseFeature.Name, first)

        self.call("object.delete", {"object": first})
        self.assertEqual(self.doc.getObject(second).BaseFeature.Name, self.pad)
        self.assertEqual(self.tip(), second)
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME - circle_area(3) * 8, places=3)

        self.call("object.delete", {"object": second})
        self.assertEqual(self.tip(), self.pad)
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME, places=3)

    def tip(self):
        info = self.call("document.inspect", {})
        return [n for n in info["objects"] if n["name"] == self.body][0]["tip"]

    def test_delete_body_is_one_undo_step(self):
        names = sorted(o.Name for o in self.doc.Objects)
        before = self.doc.UndoCount
        self.call("object.delete", {"object": self.body})
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertEqual([o.Name for o in self.doc.Objects], [])
        self.call("document.undo", {})
        self.assertEqual(self.doc.UndoCount, before)
        self.assertEqual(sorted(o.Name for o in self.doc.Objects), names)
        self.assertEqual(self.tip(), self.pad)
        self.assertAlmostEqual(self.body_volume(), PLATE_VOLUME, places=3)

    def test_object_set_unknown_property(self):
        before = self.snapshot()
        err = self.call_error("object.set", {"object": self.pad, "property": "Lenght", "value": 3})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("Length", err.details["closest"])
        self.assertEqual(self.snapshot(), before)

    def test_object_delete(self):
        result = self.call("object.delete", {"object": self.pad})
        self.assertIn(self.pad, result["deleted"])
        self.assertIsNone(self.doc.getObject(self.pad))
        self.call("object.delete", {"object": self.body})
        self.assertIsNone(self.doc.getObject(self.body))
        self.assertIsNone(self.doc.getObject(self.sketch))


def hole_centres(test, obj, radius):
    """Sorted (x, y) centres of the circular edges of ``radius`` in ``obj``, via shape.topology."""
    topo = test.call("shape.topology", {"object": obj})
    centres = {
        (round(e["center"][0], 4) + 0.0, round(e["center"][1], 4) + 0.0)
        for e in topo["edges"]
        if e["curve"] == "Circle" and abs(e["radius"] - radius) < 1e-6
    }
    return sorted(centres)


FLANGE_VOLUME = math.pi * (30**2 - 8**2) * 8  # P3-like flange: Ø60 x 8 with a Ø16 bore
HOLE_VOLUME = circle_area(3) * 8  # one Ø6 hole through the flange or the plate


class PatternToolsTest(DocTestCase):
    def flange(self, holes=((22.5, 0),), body=None):
        """Ø60 x 8 flange with a Ø16 bore and Ø6 holes; returns (body, pad, pocket)."""
        body = body or self.call("partdesign.body", {})["name"]
        rings = [{"type": "circle", "center": [0, 0], "radius": 30}, {"type": "circle", "center": [0, 0], "radius": 8}]
        sketch = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": rings})["name"]
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 8})["name"]
        circles = [{"type": "circle", "center": list(c), "radius": 3} for c in holes]
        hole = self.call("sketch.create", {"body": body, "plane": "XY", "offset": 8, "geometry": circles})["name"]
        pocket = self.call("partdesign.pocket", {"sketch": hole, "through_all": True})["name"]
        self.assertAlmostEqual(self.shape(body).Volume, FLANGE_VOLUME - len(holes) * HOLE_VOLUME, places=3)
        return body, pad, pocket

    def test_polar_pattern_matches_four_separate_holes(self):
        body, _, pocket = self.flange()
        before = self.doc.UndoCount
        result = self.call("partdesign.polar_pattern", {"features": [pocket], "axis": "Z", "occurrences": 4})
        self.assertEqual(result["body"], body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertEqual(self.doc.getObject(body).Tip.Name, result["name"])
        patterned = self.shape(body)
        self.assertEqual(len(patterned.Solids), 1)
        self.assertAlmostEqual(patterned.Volume, FLANGE_VOLUME - 4 * HOLE_VOLUME, places=3)
        self.assertEqual(hole_centres(self, body, 3), [(-22.5, 0.0), (0.0, -22.5), (0.0, 22.5), (22.5, 0.0)])

        four_holes = ((22.5, 0), (0, 22.5), (-22.5, 0), (0, -22.5))
        other, _, _ = self.flange(holes=four_holes, body=self.call("partdesign.body", {})["name"])
        self.assertAlmostEqual(patterned.Volume, self.shape(other).Volume, places=3)

    def test_polar_pattern_is_one_undo_step(self):
        body, _, pocket = self.flange()
        name = self.call("partdesign.polar_pattern", {"features": [pocket], "axis": "Z", "occurrences": 4})["name"]
        self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(name))
        self.assertEqual(self.doc.getObject(body).Tip.Name, pocket)
        self.assertAlmostEqual(self.shape(body).Volume, FLANGE_VOLUME - HOLE_VOLUME, places=3)

    def test_polar_pattern_partial_angle_and_reversed(self):
        body, _, pocket = self.flange()
        params = {"features": [pocket], "axis": "Z", "occurrences": 3, "angle": 90}
        name = self.call("partdesign.polar_pattern", params)["name"]
        self.assertAlmostEqual(self.shape(body).Volume, FLANGE_VOLUME - 3 * HOLE_VOLUME, places=3)
        d = round(22.5 / math.sqrt(2), 4)
        self.assertEqual(hole_centres(self, body, 3), [(0.0, 22.5), (d, d), (22.5, 0.0)])
        self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(name))
        self.call("partdesign.polar_pattern", dict(params, reversed=True))
        self.assertEqual(hole_centres(self, body, 3), [(0.0, -22.5), (d, -d), (22.5, 0.0)])

    def test_polar_pattern_around_a_circular_edge(self):
        body, pad, pocket = self.flange()
        bore = [
            e["name"]
            for e in self.call("shape.topology", {"object": pad})["edges"]
            if e["curve"] == "Circle" and abs(e["radius"] - 8) < 1e-6
        ][0]
        self.call("partdesign.polar_pattern", {"features": [pocket], "axis": {"object": pad, "sub": bore}, "occurrences": 4})
        self.assertAlmostEqual(self.shape(body).Volume, FLANGE_VOLUME - 4 * HOLE_VOLUME, places=3)
        self.assertEqual(hole_centres(self, body, 3), [(-22.5, 0.0), (0.0, -22.5), (0.0, 22.5), (22.5, 0.0)])

    def plate_with_hole(self, centre):
        body, _, pad = self.make_plate()
        hole = self.call(
            "sketch.create",
            {"body": body, "plane": "XY", "offset": 8, "geometry": [{"type": "circle", "center": list(centre), "radius": 3}]},
        )["name"]
        pocket = self.call("partdesign.pocket", {"sketch": hole, "through_all": True})["name"]
        return body, pad, pocket

    def test_linear_pattern_spacing(self):
        body, _, pocket = self.plate_with_hole((10, 10))
        before = self.doc.UndoCount
        result = self.call("partdesign.linear_pattern", {"features": [pocket], "direction": "X", "occurrences": 3, "spacing": 40})
        self.assertEqual(result["body"], body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertEqual(self.doc.getObject(body).Tip.Name, result["name"])
        self.assertEqual(len(self.shape(body).Solids), 1)
        self.assertAlmostEqual(self.shape(body).Volume, PLATE_VOLUME - 3 * HOLE_VOLUME, places=3)
        self.assertEqual(hole_centres(self, body, 3), [(10.0, 10.0), (50.0, 10.0), (90.0, 10.0)])

    def test_linear_pattern_reversed_and_along_an_edge(self):
        body, pad, pocket = self.plate_with_hole((90, 10))
        name = self.call(
            "partdesign.linear_pattern", {"features": [pocket], "direction": "X", "occurrences": 3, "spacing": 40, "reversed": True}
        )["name"]
        self.assertEqual(hole_centres(self, body, 3), [(10.0, 10.0), (50.0, 10.0), (90.0, 10.0)])
        self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(name))
        along_y = [
            e["name"]
            for e in self.call("shape.topology", {"object": pad})["edges"]
            if e["curve"] == "Line" and abs(e["start"][0] - e["end"][0]) < 1e-6 and abs(e["start"][2] - e["end"][2]) < 1e-6
        ][0]
        self.call(
            "partdesign.linear_pattern",
            {"features": [pocket], "direction": {"object": pad, "sub": along_y}, "occurrences": 3, "spacing": 20},
        )
        self.assertAlmostEqual(self.shape(body).Volume, PLATE_VOLUME - 3 * HOLE_VOLUME, places=3)
        self.assertEqual(hole_centres(self, body, 3), [(90.0, 10.0), (90.0, 30.0), (90.0, 50.0)])

    def assertPatternRejected(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertIn(path, err.message)
        self.assertEqual(self.snapshot(), before)
        return err

    def test_pattern_rejections_leave_the_document_unchanged(self):
        body, pad, pocket = self.flange()
        polar = {"features": [pocket], "axis": "Z", "occurrences": 4}
        linear = {"features": [pocket], "direction": "X", "occurrences": 3, "spacing": 10}
        sketch = self.doc.getObject(pocket).Profile[0].Name
        err = self.assertPatternRejected(
            "partdesign.polar_pattern", dict(polar, features=[sketch]), "bad_reference", "params.features[0]"
        )
        self.assertIn(pocket, err.details["options"])
        self.assertIn(pad, err.message)
        err = self.assertPatternRejected("partdesign.polar_pattern", dict(polar, features=["Pockt"]), "bad_reference", "Pockt")
        self.assertEqual(err.details["path"], "params.features[0]")
        self.assertIn(pocket, err.details["closest"])
        self.assertPatternRejected("partdesign.polar_pattern", dict(polar, features=[]), "invalid_params", "params.features")
        err = self.assertPatternRejected("partdesign.polar_pattern", dict(polar, axis="W"), "invalid_params", "params.axis")
        self.assertIn("X, Y, Z", err.message)
        self.assertPatternRejected(
            "partdesign.polar_pattern", dict(polar, axis={"object": pad, "sub": "Edge99"}), "bad_reference", "params.axis.sub"
        )
        self.assertPatternRejected("partdesign.polar_pattern", dict(polar, occurrences=1), "invalid_params", "params.occurrences")
        self.assertPatternRejected("partdesign.polar_pattern", dict(polar, angle=0), "invalid_params", "params.angle")
        self.assertPatternRejected("partdesign.polar_pattern", dict(polar, angle=400), "invalid_params", "params.angle")
        self.assertPatternRejected("partdesign.linear_pattern", dict(linear, spacing=0), "invalid_params", "params.spacing")
        self.assertPatternRejected("partdesign.linear_pattern", dict(linear, direction="up"), "invalid_params", "params.direction")
        other = self.call("partdesign.body", {})["name"]
        _, _, other_pocket = self.flange(body=other)
        self.assertPatternRejected(
            "partdesign.linear_pattern", dict(linear, features=[pocket, other_pocket]), "bad_reference", "params.features[1]"
        )


class GuiToolsHeadlessTest(DocTestCase):
    def test_selection_is_empty_headless(self):
        self.assertEqual(self.call("selection.get", {}), {"gui": False, "selection": []})

    def test_screenshot_requires_gui(self):
        err = self.call_error("view.screenshot", {"view": "iso"})
        self.assertEqual(err.code, "gui_required")
        self.assertIn("GUI", err.message)

    def test_screenshot_rejects_unknown_view(self):
        err = self.call_error("view.screenshot", {"view": "sideways"})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.view", err.message)
