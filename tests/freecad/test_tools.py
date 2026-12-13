# SPDX-License-Identifier: LGPL-3.0-only
"""S7 core tools, driven through the public registry API."""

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

    def test_undo_with_nothing_to_undo(self):
        err = self.call_error("document.undo", {})
        self.assertEqual(err.code, "execution_error")

    def test_unknown_document_lists_open_documents(self):
        err = self.call_error("document.inspect", {"document": "MaxFCAgentTst"})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn(self.doc_name, err.details["options"])
        self.assertIn(self.doc_name, err.message)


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
