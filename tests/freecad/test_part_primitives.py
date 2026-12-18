# SPDX-License-Identifier: LGPL-3.0-only
"""part.primitive: Part workbench solids, curves and 2D primitives (wave 3, T2, S2-S3)."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase

WEDGE = {
    "xmin": 0, "xmax": 10, "ymin": 0, "ymax": 5, "zmin": 0, "zmax": 10,
    "x2min": 2, "x2max": 8, "z2min": 2, "z2max": 8,
}  # fmt: skip

# shape, fields, FreeCAD type, measure, expected value
SHAPES = [
    ("box", {"length": 10, "width": 20, "height": 30}, "Part::Box", "volume", 6000),
    ("cylinder", {"radius": 5, "height": 10}, "Part::Cylinder", "volume", math.pi * 250),
    ("sphere", {"radius": 5}, "Part::Sphere", "volume", 4 / 3 * math.pi * 125),
    ("cone", {"radius1": 5, "radius2": 2, "height": 10}, "Part::Cone", "volume", math.pi * 10 / 3 * 39),
    ("torus", {"radius1": 10, "radius2": 2}, "Part::Torus", "volume", 2 * math.pi**2 * 40),
    ("ellipsoid", {"radius1": 2, "radius2": 3, "radius3": 4}, "Part::Ellipsoid", "volume", 4 / 3 * math.pi * 24),
    ("prism", {"polygon": 4, "circumradius": 5, "height": 10}, "Part::Prism", "volume", 50 * 10),
    ("wedge", WEDGE, "Part::Wedge", "volume", 5 / 6 * (100 + 4 * 64 + 36)),
    ("tube", {"outer_radius": 5, "inner_radius": 3, "height": 10}, "Part::FeaturePython", "volume", math.pi * 160),
    ("plane", {"length": 10, "width": 20}, "Part::Plane", "area", 200),
    ("circle", {"radius": 5}, "Part::Circle", "length", 10 * math.pi),
    ("circle", {"radius": 5, "angle1": 0, "angle2": 90}, "Part::Circle", "length", 2.5 * math.pi),
    ("ellipse", {"major_radius": 5, "minor_radius": 5}, "Part::Ellipse", "length", 10 * math.pi),
    ("regular_polygon", {"polygon": 6, "circumradius": 5}, "Part::RegularPolygon", "length", 30),
    ("point", {"x": 1, "y": 2, "z": 3}, "Part::Vertex", "length", 0),
    ("line", {"start": [0, 0, 0], "end": [3, 4, 0]}, "Part::Line", "length", 5),
    ("polyline", {"points": [[0, 0, 0], [10, 0, 0], [10, 10, 0]], "closed": True}, "Part::Polygon", "length",
     20 + 10 * math.sqrt(2)),
    ("helix", {"pitch": 2, "height": 10, "radius": 5}, "Part::Helix", "length", 5 * math.hypot(10 * math.pi, 2)),
]


class PartPrimitiveTestCase(DocTestCase):
    def primitive(self, shape, **fields):
        return self.call("part.primitive", dict(fields, shape=shape))

    def assertUnchangedError(self, params, code, path=None):
        before = self.snapshot()
        err = self.call_error("part.primitive", params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.snapshot(), before)
        if path is not None:
            self.assertEqual(err.details["path"], path)
        return err

    def assertBox(self, name, lo, hi):
        box = self.shape(name).BoundBox
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin], lo)
        self.assertVectorAlmostEqual([box.XMax, box.YMax, box.ZMax], hi)


class ShapeTest(PartPrimitiveTestCase):
    def test_each_shape_has_its_type_and_measure(self):
        for shape, fields, type_id, measure, expected in SHAPES:
            with self.subTest(shape=shape, fields=fields):
                undo = self.doc.UndoCount
                result = self.primitive(shape, **fields)
                obj = self.doc.getObject(result["name"])
                self.assertEqual(obj.TypeId, type_id)
                self.assertEqual(result["type"], type_id)
                self.assertEqual(result["verification"]["recompute"], "ok")
                self.assertEqual(self.doc.UndoCount, undo + 1)
                tolerance = 1e-3 if shape in ("ellipsoid", "helix") else 1e-6
                self.assertAlmostEqual(result[measure], expected, delta=max(expected, 1) * tolerance)
                if measure == "volume":
                    self.assertEqual(len(obj.Shape.Solids), 1)

    def test_point_sits_at_its_coordinates(self):
        name = self.primitive("point", x=1, y=2, z=3)["name"]
        self.assertVectorAlmostEqual(list(self.shape(name).Vertexes[0].Point), [1, 2, 3])

    def test_spiral_and_left_handed_helix(self):
        spiral = self.primitive("spiral", growth=1, rotations=2, radius=1)
        self.assertGreater(spiral["length"], 0)
        self.assertAlmostEqual(self.shape(spiral["name"]).BoundBox.ZLength, 0, places=6)
        helix = self.primitive("helix", pitch=2, height=10, radius=5, left_handed=True)
        self.assertEqual(self.doc.getObject(helix["name"]).LocalCoord, "Left-handed")


class PlacementTest(PartPrimitiveTestCase):
    def test_position_and_rotation(self):
        result = self.primitive("box", length=10, width=20, height=30, position=[1, 2, 3],
                                rotation={"axis": [0, 0, 1], "angle": 90})  # fmt: skip
        self.assertBox(result["name"], [-19, 2, 3], [1, 12, 33])
        self.assertEqual(result["placement"]["position"], [1, 2, 3])

    def test_attached_to_a_face_with_offset(self):
        base = self.primitive("box", length=10, width=10, height=10)["name"]
        top = self.find_face(base, [0, 0, 1])
        result = self.primitive("cylinder", radius=1, height=5, position=[5, 5, 0],
                                attachment={"references": [{"object": base, "sub": top}]})  # fmt: skip
        self.assertEqual(result["attachment"]["mode"], "flat_face")
        self.assertBox(result["name"], [4, 4, 10], [6, 6, 15])
        self.doc.getObject(base).Height = 20
        self.doc.recompute()
        self.assertAlmostEqual(self.shape(result["name"]).BoundBox.ZMin, 20, places=6)

    def test_attached_to_a_moved_body_lands_on_its_face(self):
        body, _sketch, pad = self.make_plate()
        self.doc.getObject(body).Placement.Base = App.Vector(0, 0, 50)
        self.doc.recompute()
        top = self.find_face(pad, [0, 0, 1])
        result = self.primitive("cylinder", radius=1, height=5,
                                attachment={"references": [{"object": body, "sub": top}]})  # fmt: skip
        self.assertEqual(result["attachment"]["references"], [{"object": body, "sub": top}])
        box = self.shape(result["name"]).BoundBox
        self.assertAlmostEqual(box.ZMin, 58, places=6)
        self.assertAlmostEqual(box.ZMax, 63, places=6)

    def test_reference_inside_a_container_is_refused(self):
        # 26.3 ignores the Body or App::Part placement between the reference and a root primitive.
        body, _sketch, pad = self.make_plate()
        params = {"shape": "sphere", "radius": 1,
                  "attachment": {"references": [{"object": pad, "sub": self.find_face(pad, [0, 0, 1])}]}}  # fmt: skip
        err = self.assertUnchangedError(params, "invalid_params", "params.attachment.references[0].object")
        self.assertIn("give the body %s itself" % body, err.message)
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(100, 0, 0)
        base = self.primitive("box", length=10, width=10, height=10)["name"]
        part.addObject(self.doc.getObject(base))
        self.doc.recompute()
        params["attachment"] = {"references": [{"object": base, "sub": "Face6"}]}
        err = self.assertUnchangedError(params, "invalid_params", "params.attachment.references[0].object")
        self.assertIn("reference an object of the document root", err.message)

    def test_mode_that_does_not_fit_lists_the_options(self):
        base = self.primitive("box", length=10, width=10, height=10)["name"]
        params = {"shape": "sphere", "radius": 1,
                  "attachment": {"references": [{"object": base, "sub": "Vertex1"}], "mode": "flat_face"}}  # fmt: skip
        err = self.assertUnchangedError(params, "invalid_params", "params.attachment.mode")
        self.assertIn("translate", err.details["options"])

    def test_polyline_cannot_be_attached(self):
        base = self.primitive("box", length=10, width=10, height=10)["name"]
        params = {"shape": "polyline", "points": [[0, 0, 0], [1, 0, 0]],
                  "attachment": {"references": [{"object": base, "sub": "Face1"}]}}  # fmt: skip
        self.assertUnchangedError(params, "invalid_params", "params.attachment")

    def test_missing_reference_names_its_path(self):
        params = {"shape": "sphere", "radius": 1, "attachment": {"references": [{"object": "Nope"}]}}
        self.assertUnchangedError(params, "bad_reference", "params.attachment.references[0].object")


class ValidationTest(PartPrimitiveTestCase):
    def test_bad_fields_name_their_path_and_change_nothing(self):
        cases = [
            ({"shape": "box", "length": 1, "width": 1, "height": 1, "radius": 2}, "params.radius"),
            ({"shape": "tube", "outer_radius": 5, "height": 1}, "params.inner_radius"),
            ({"shape": "box", "length": 0, "width": 1, "height": 1}, "params.length"),
            ({"shape": "sphere", "radius": 1, "angle3": 0}, "params.angle3"),
            ({"shape": "torus", "radius1": 2, "radius2": 10}, "params.radius2"),
            ({"shape": "tube", "outer_radius": 5, "inner_radius": 5, "height": 1}, "params.inner_radius"),
            ({"shape": "tube", "outer_radius": 5, "inner_radius": 0, "height": 1}, "params.inner_radius"),
            ({"shape": "plane", "length": 0, "width": 1}, "params.length"),
            ({"shape": "circle", "radius": 0}, "params.radius"),
            ({"shape": "circle", "radius": 1, "angle1": 90, "angle2": 90}, "params.angle2"),
            ({"shape": "circle", "radius": 1, "angle2": 400}, "params.angle2"),
            ({"shape": "ellipse", "major_radius": 2, "minor_radius": 5}, "params.minor_radius"),
            ({"shape": "regular_polygon", "polygon": 2, "circumradius": 1}, "params.polygon"),
            ({"shape": "line", "start": [1, 1, 1], "end": [1, 1, 1]}, "params.end"),
            ({"shape": "line", "start": [1, 1], "end": [1, 1, 1]}, "params.start"),
            ({"shape": "polyline", "points": [[0, 0, 0]]}, "params.points"),
            ({"shape": "polyline", "points": [[0, 0, 0], [1, 0, 0], [1, 0, 0]]}, "params.points[2]"),
            ({"shape": "polyline", "points": [[0, 0, 0], [1, 0, 0]], "closed": True}, "params.points"),
            ({"shape": "helix", "pitch": 2, "height": 10, "radius": 0}, "params.radius"),
            ({"shape": "helix", "pitch": 2, "height": 10, "radius": 1, "angle": -100}, "params.angle"),
            ({"shape": "spiral", "growth": 0, "rotations": 2, "radius": 1}, "params.growth"),
            ({"shape": "spiral", "growth": 1, "rotations": 0, "radius": 1}, "params.rotations"),
            ({"shape": "box", "length": 1, "width": 1, "height": 1, "position": [1, 2]}, "params.position"),
        ]
        for params, path in cases:
            with self.subTest(params=params):
                self.assertUnchangedError(params, "invalid_params", path)


class CatalogTest(PartPrimitiveTestCase):
    def test_found_with_doc_schema_and_example(self):
        found = self.reg.find("part primitive helix tube", 1)[0]
        self.assertEqual(found["id"], "part.primitive")
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
        self.assertGreater(self.call("part.primitive", example)["volume"], 0)
