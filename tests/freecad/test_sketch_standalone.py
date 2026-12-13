# SPDX-License-Identifier: LGPL-3.0-only
"""S5: sketch.create with "standalone": true, a sketch at document level on an origin plane."""

import FreeCAD as App
from _support import DocTestCase, rectangle_sketch

# Sketch axes (x, y, normal) of the body origin planes on FreeCAD 26.3.
PLANE_AXES = {
    "XY": ([1, 0, 0], [0, 1, 0], [0, 0, 1]),
    "XZ": ([1, 0, 0], [0, 0, 1], [0, -1, 0]),
    "YZ": ([0, 1, 0], [0, 0, 1], [1, 0, 0]),
}
CIRCLE = [{"type": "circle", "center": [0, 0], "radius": 5}]


class StandaloneSketchTest(DocTestCase):
    def standalone(self, plane, **extra):
        params = {"standalone": True, "plane": plane, "geometry": CIRCLE}
        params.update(extra)
        return self.call("sketch.create", params)

    def assertAxes(self, axes, plane, origin=(0, 0, 0)):
        x, y, normal = PLANE_AXES[plane]
        self.assertVectorAlmostEqual(axes["x"], x)
        self.assertVectorAlmostEqual(axes["y"], y)
        self.assertVectorAlmostEqual(axes["normal"], normal)
        self.assertVectorAlmostEqual(axes["origin"], origin)

    def test_placement_and_normal_on_each_plane(self):
        for plane in PLANE_AXES:
            with self.subTest(plane=plane):
                result = self.standalone(plane)
                self.assertAxes(result["axes"], plane)
                self.assertIsNone(result["body"])
                placement = self.doc.getObject(result["name"]).getGlobalPlacement()
                self.assertVectorAlmostEqual(list(placement.Rotation.multVec(App.Vector(0, 0, 1))), PLANE_AXES[plane][2])

    def test_same_axes_as_a_body_sketch_on_the_same_plane(self):
        body = self.call("partdesign.body", {})["name"]
        for plane in PLANE_AXES:
            with self.subTest(plane=plane):
                in_body = self.call("sketch.create", {"body": body, "plane": plane, "offset": 3, "geometry": CIRCLE})
                alone = self.standalone(plane, offset=3)
                for key in ("origin", "x", "y", "normal"):
                    self.assertVectorAlmostEqual(alone["axes"][key], in_body["axes"][key])

    def test_offset_moves_along_the_normal(self):
        for plane in PLANE_AXES:
            with self.subTest(plane=plane):
                result = self.standalone(plane, offset=7.5)
                origin = [7.5 * n for n in PLANE_AXES[plane][2]]
                self.assertAxes(result["axes"], plane, origin)
                edge = self.doc.getObject(result["name"]).Shape.Edges[0]
                self.assertVectorAlmostEqual(list(edge.Curve.Center), origin)

    def test_rectangle_fully_constrained(self):
        params = {"standalone": True, "plane": "XZ"}
        params.update(rectangle_sketch(600, 400))
        result = self.call("sketch.create", params)
        verification = result["verification"]
        self.assertEqual(verification["recompute"], "ok")
        self.assertEqual(verification["invalid_objects"], [])
        info = verification["sketches"][0]
        self.assertEqual(info["name"], result["name"])
        self.assertEqual(info["dof"], 0)
        self.assertEqual(info["conflicting"] + info["redundant"], [])
        self.assertEqual(result["geometry_map"], ["geometry[0].%s" % s for s in ("bottom", "right", "top", "left")])
        bbox = self.doc.getObject(result["name"]).Shape.BoundBox
        self.assertVectorAlmostEqual([bbox.XMin, bbox.YMin, bbox.ZMin], [0, 0, 0])
        self.assertVectorAlmostEqual([bbox.XMax, bbox.YMax, bbox.ZMax], [600, 0, 400])

    def test_edges_are_usable_references(self):
        params = {"standalone": True, "plane": "XZ", "offset": 10}
        params.update(rectangle_sketch(600, 400))
        name = self.call("sketch.create", params)["name"]
        corners = [(0, -10, 0), (600, -10, 0), (600, -10, 400), (0, -10, 400)]
        expected = sorted(tuple(sorted((corners[i], corners[(i + 1) % 4]))) for i in range(4))
        found = []
        for index in range(1, 5):
            info = self.call("describe", {"object": name, "sub": "Edge%d" % index})
            self.assertIsNone(info["body"])
            self.assertEqual(info["element"]["curve"], "Line")
            ends = [tuple(round(c, 6) + 0.0 for c in info["element"][key]) for key in ("start", "end")]
            found.append(tuple(sorted(ends)))
        self.assertEqual(sorted(found), expected)

    def test_not_inside_any_body(self):
        body = self.call("partdesign.body", {})["name"]
        name = self.standalone("XY")["name"]
        sketch = self.doc.getObject(name)
        self.assertIsNone(sketch.getParentGeoFeatureGroup())
        self.assertNotIn(sketch, self.doc.getObject(body).Group)
        self.assertEqual(sketch.MapMode, "Deactivated")
        self.assertIsNone(self.call("describe", {"object": name})["body"])
        roots = [n["name"] for n in self.call("document.inspect", {})["objects"]]
        self.assertIn(name, roots)

    def test_one_undo_step_removes_the_sketch(self):
        before = self.snapshot()
        name = self.standalone("YZ")["name"]
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(name))
        self.assertEqual(self.snapshot(), before)

    def invalid(self, params, path, *words):
        before = self.snapshot()
        err = self.call_error("sketch.create", dict(params, standalone=True, geometry=CIRCLE))
        self.assertEqual(err.code, "invalid_params")
        self.assertEqual(err.details["path"], path)
        for word in (path,) + words:
            self.assertIn(word, err.message)
        self.assertEqual(self.snapshot(), before)

    def test_standalone_with_body_is_rejected(self):
        body = self.call("partdesign.body", {})["name"]
        self.invalid({"body": body, "plane": "XY"}, "params.body", "standalone")

    def test_standalone_with_face_is_rejected(self):
        body = self.call("partdesign.body", {})["name"]
        params = {"plane": "XY"}
        params.update(rectangle_sketch(100, 60))
        sketch = self.call("sketch.create", dict(params, body=body))["name"]
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 8})["name"]
        face = {"object": pad, "sub": self.find_face(pad, [0, 0, 1])}
        self.invalid({"face": face}, "params.face", "standalone")
        self.invalid({"face": face, "plane": "XY"}, "params.face", "standalone")

    def test_standalone_without_plane_is_rejected(self):
        self.invalid({}, "params.plane", "standalone", "XY, XZ or YZ")

    def test_standalone_false_is_a_body_sketch(self):
        body = self.call("partdesign.body", {})["name"]
        result = self.call("sketch.create", {"standalone": False, "plane": "XZ", "geometry": CIRCLE})
        self.assertEqual(result["body"], body)
        self.assertIn(self.doc.getObject(result["name"]), self.doc.getObject(body).Group)
