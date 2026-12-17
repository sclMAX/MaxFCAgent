# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.datum, shape_binder and clone: reference geometry and shapes from other bodies (wave 1, T7)."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase


class ReferenceTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def box(self, body, x0=0, size=10, height=10):
        geometry = [{"type": "rectangle", "corner": [x0, 0], "width": size, "height": size}]
        sketch = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": geometry})["name"]
        return self.call("partdesign.pad", {"sketch": sketch, "length": height})["name"]

    def vertex_at(self, obj, point):
        for i, v in enumerate(self.shape(obj).Vertexes):
            if (v.Point - App.Vector(*point)).Length < 1e-6:
                return "Vertex%d" % (i + 1)
        self.fail("no vertex at %s on %s" % (point, obj))

    def assertUnchangedError(self, tool, params, code):
        body = self.doc.getObject(self.body)
        before, tip = self.snapshot(), body.Tip
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(body.Tip, tip)
        return err


class DatumTest(ReferenceTestCase):
    def test_offset_rotated_plane_carries_a_sketch_and_pad(self):
        result = self.call(
            "partdesign.datum",
            {"kind": "plane", "references": ["XY"], "position": [0, 0, 10], "rotation": {"axis": [1, 0, 0], "angle": 90}},
        )
        self.assertEqual(result["mode"], "flat_face")
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertVectorAlmostEqual(result["placement"]["position"], [0, 0, 10])
        geometry = [{"type": "rectangle", "corner": [0, 0], "width": 10, "height": 10}]
        sketch = self.call("sketch.create", {"face": {"object": result["name"], "sub": "Face1"}, "geometry": geometry})
        self.assertVectorAlmostEqual(sketch["axes"]["normal"], [0, -1, 0])
        pad = self.call("partdesign.pad", {"sketch": sketch["name"], "length": 5})["name"]
        box = self.shape(pad).BoundBox
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax], [0, -5, 10, 10, 0, 20])

    def test_line_through_two_vertices_and_two_planes(self):
        pad = self.box(self.body)
        a, b = self.vertex_at(pad, (0, 0, 0)), self.vertex_at(pad, (10, 10, 10))
        result = self.call(
            "partdesign.datum", {"kind": "line", "references": [{"object": pad, "sub": a}, {"object": pad, "sub": b}]}
        )
        self.assertEqual(result["mode"], "two_point")
        direction = self.shape(result["name"]).Edges[0].Curve.Direction
        self.assertAlmostEqual(abs(direction.dot(App.Vector(1, 1, 1).normalize())), 1, places=6)
        crossing = self.call("partdesign.datum", {"kind": "line", "references": ["XY", "XZ"]})
        self.assertEqual(crossing["mode"], "intersection")
        direction = self.shape(crossing["name"]).Edges[0].Curve.Direction
        self.assertAlmostEqual(abs(direction.x), 1, places=6)

    def test_point_on_a_vertex_and_offset_from_the_origin(self):
        pad = self.box(self.body)
        corner = self.vertex_at(pad, (10, 10, 10))
        result = self.call("partdesign.datum", {"kind": "point", "references": [{"object": pad, "sub": corner}], "mode": "vertex"})
        self.assertVectorAlmostEqual(list(self.shape(result["name"]).Vertexes[0].Point), [10, 10, 10])
        moved = self.call("partdesign.datum", {"kind": "point", "references": ["XY"], "position": [3, 4, 5]})
        self.assertEqual(moved["mode"], "object_origin")
        self.assertVectorAlmostEqual(list(self.shape(moved["name"]).Vertexes[0].Point), [3, 4, 5])

    def test_coordinate_system_on_a_face(self):
        pad = self.box(self.body)
        top = self.find_face(pad, [0, 0, 1])
        result = self.call("partdesign.datum", {"kind": "coordinate_system", "references": [{"object": pad, "sub": top}]})
        self.assertEqual(result["mode"], "flat_face")
        self.assertAlmostEqual(result["placement"]["position"][2], 10, places=6)

    def test_mode_that_does_not_fit_the_references_lists_the_options(self):
        pad = self.box(self.body)
        params = {"kind": "plane", "references": [{"object": pad, "sub": "Edge1"}], "mode": "flat_face"}
        err = self.assertUnchangedError("partdesign.datum", params, "invalid_params")
        self.assertEqual(err.details["path"], "params.mode")
        self.assertEqual(err.details["options"], ["normal_to_edge"])

    def test_references_that_make_no_datum_of_the_kind_are_an_error(self):
        pad = self.box(self.body)
        top = self.find_face(pad, [0, 0, 1])
        params = {"kind": "line", "references": [{"object": pad, "sub": top}]}
        err = self.assertUnchangedError("partdesign.datum", params, "invalid_params")
        self.assertEqual(err.details["path"], "params.references")

    def test_bad_reference_names_the_valid_elements(self):
        pad = self.box(self.body)
        params = {"kind": "point", "references": [{"object": pad, "sub": "Vertex99"}]}
        err = self.assertUnchangedError("partdesign.datum", params, "bad_reference")
        self.assertEqual(err.details["path"], "params.references[0].sub")
        err = self.assertUnchangedError("partdesign.datum", {"kind": "point", "references": ["W"]}, "invalid_params")
        self.assertEqual(err.details["path"], "params.references[0]")


class BinderTest(ReferenceTestCase):
    def two_boxes(self):
        pad_a = self.box(self.body)
        other = self.call("partdesign.body", {})["name"]
        self.box(other, x0=5)
        return pad_a, other

    def test_face_of_body_a_carries_a_pocket_in_body_b(self):
        pad_a, other = self.two_boxes()
        top = self.find_face(pad_a, [0, 0, 1])
        result = self.call("partdesign.shape_binder", {"body": other, "sources": [{"object": pad_a, "subs": [top]}]})
        self.assertEqual(result["body"], other)
        self.assertEqual(result["faces"], 1)
        circle = [{"type": "circle", "center": [7.5, 5], "radius": 2}]
        sketch = self.call("sketch.create", {"face": {"object": result["name"], "sub": "Face1"}, "geometry": circle})
        self.assertEqual(sketch["body"], other)
        self.call("partdesign.pocket", {"sketch": sketch["name"], "length": 4})
        self.assertAlmostEqual(self.shape(other).Volume, 1000 - math.pi * 4 * 4, places=3)

    def test_sub_shape_binder_of_a_whole_body(self):
        _, other = self.two_boxes()
        result = self.call("partdesign.shape_binder", {"body": other, "sources": [{"object": self.body}], "sub_shape": True})
        self.assertEqual(self.doc.getObject(result["name"]).TypeId, "PartDesign::SubShapeBinder")
        self.assertAlmostEqual(self.shape(result["name"]).Volume, 1000, places=3)
        self.assertEqual(result["solids"], 1)

    def test_plain_binder_takes_one_source(self):
        pad_a, other = self.two_boxes()
        params = {"body": other, "sources": [{"object": pad_a}, {"object": self.body}]}
        err = self.assertUnchangedError("partdesign.shape_binder", params, "invalid_params")
        self.assertEqual(err.details["path"], "params.sources")
        self.assertIn("sub_shape", err.message)


class CloneTest(ReferenceTestCase):
    def test_clone_has_the_source_volume_in_a_new_body(self):
        self.box(self.body)
        result = self.call("partdesign.clone", {"source": self.body})
        self.assertNotEqual(result["body"], self.body)
        self.assertTrue(self.doc.getObject(result["body"]).isDerivedFrom("PartDesign::Body"))
        self.assertAlmostEqual(self.shape(result["body"]).Volume, 1000, places=3)
        self.assertAlmostEqual(self.shape(self.body).Volume, 1000, places=3)

    def test_clone_of_an_empty_body_changes_nothing(self):
        err = self.assertUnchangedError("partdesign.clone", {"source": self.body}, "bad_reference")
        self.assertEqual(err.details["path"], "params.source")


class ReferenceCatalogTest(ReferenceTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("partdesign.datum", "datum plane line point"),
            ("partdesign.shape_binder", "shape binder"),
            ("partdesign.clone", "clone body"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
