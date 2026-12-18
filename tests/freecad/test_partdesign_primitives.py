# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.primitive: the 8 additive and 8 subtractive PartDesign primitives (wave 1, T5, S4)."""

import json
import math

from freecad.maxfcagent import schema

from _support import DocTestCase


def _prismatoid(h, a1, am, a2):
    return h / 6 * (a1 + 4 * am + a2)


WEDGE = {
    "xmin": 0, "xmax": 10, "ymin": 0, "ymax": 5, "zmin": 0, "zmax": 10,
    "x2min": 2, "x2max": 8, "z2min": 2, "z2max": 8,
}  # fmt: skip

# shape, fields, analytic volume
VOLUMES = [
    ("box", {"length": 10, "width": 20, "height": 30}, 6000),
    ("cylinder", {"radius": 5, "height": 10}, math.pi * 25 * 10),
    ("sphere", {"radius": 5}, 4 / 3 * math.pi * 125),
    ("cone", {"radius1": 5, "radius2": 2, "height": 10}, math.pi * 10 / 3 * (25 + 10 + 4)),
    ("ellipsoid", {"radius1": 2, "radius2": 3, "radius3": 4}, 4 / 3 * math.pi * 2 * 3 * 4),
    ("torus", {"radius1": 10, "radius2": 2}, 2 * math.pi**2 * 10 * 4),
    ("prism", {"polygon": 6, "circumradius": 5, "height": 10}, 6 / 2 * 25 * math.sin(2 * math.pi / 6) * 10),
    ("wedge", WEDGE, _prismatoid(5, 100, 8 * 8, 36)),
]


class PrimitiveTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def primitive(self, shape, **fields):
        params = {"shape": shape}
        params.update(fields)
        return self.call("partdesign.primitive", params)

    def volume(self):
        return self.shape(self.body).Volume

    def box(self):
        """A 10 mm additive cube at the body origin."""
        return self.primitive("box", length=10, width=10, height=10)["name"]

    def state(self):
        tip = self.doc.getObject(self.body).Tip
        return self.snapshot(), tip.Name if tip else None

    def assertUnchangedError(self, params, code, path=None):
        before = self.state()
        err = self.call_error("partdesign.primitive", params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.state(), before)
        if path is not None:
            self.assertEqual(err.details["path"], path)
        return err

    def assertBox(self, name, lo, hi, places=6):
        box = self.shape(name).BoundBox
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin], lo, places)
        self.assertVectorAlmostEqual([box.XMax, box.YMax, box.ZMax], hi, places)


class VolumeTest(PrimitiveTestCase):
    def test_each_additive_shape_has_its_analytic_volume(self):
        for shape, fields, expected in VOLUMES:
            with self.subTest(shape=shape):
                result = self.primitive(shape, **fields)
                self.assertEqual(result["body"], self.body)
                self.assertEqual(result["verification"]["recompute"], "ok")
                self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
                self.assertEqual(self.doc.getObject(result["name"]).TypeId, "PartDesign::Additive" + shape.title())
                self.assertEqual(len(self.shape(result["name"]).Solids), 1)
                # Ellipsoids are B-spline approximations in OCC (0.04% off); the other shapes are exact.
                self.assertAlmostEqual(self.volume(), expected, delta=expected * (1e-3 if shape == "ellipsoid" else 1e-6))
                self.call("object.delete", {"object": result["name"]})

    def test_partial_angles(self):
        cases = [
            ("cylinder", {"radius": 5, "height": 10, "angle": 180}, math.pi * 25 * 10 / 2),
            ("cone", {"radius1": 5, "radius2": 0, "height": 10, "angle": 90}, math.pi * 10 / 3 * 25 / 4),
            ("sphere", {"radius": 5, "angle1": 0}, 2 / 3 * math.pi * 125),
            ("sphere", {"radius": 5, "angle3": 90}, 1 / 3 * math.pi * 125),
            ("torus", {"radius1": 10, "radius2": 2, "angle3": 180}, math.pi**2 * 10 * 4),
        ]
        for shape, fields, expected in cases:
            with self.subTest(shape=shape, fields=fields):
                name = self.primitive(shape, **fields)["name"]
                self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-6)
                self.call("object.delete", {"object": name})

    def test_skewed_cylinder_keeps_its_volume_and_leans_toward_x(self):
        name = self.primitive("cylinder", radius=1, height=10, first_angle=10)["name"]
        self.assertAlmostEqual(self.volume(), math.pi * 10, delta=1e-6)
        self.assertGreater(self.shape(name).BoundBox.XMax, 1 + 10 * math.tan(math.radians(10)) - 1e-3)

    def test_ellipsoid_radius3_defaults_to_radius2(self):
        self.primitive("ellipsoid", radius1=2, radius2=3)
        expected = 4 / 3 * math.pi * 2 * 3 * 3
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-3)


class PlacementTest(PrimitiveTestCase):
    def test_default_xy_plane_with_position(self):
        result = self.primitive("box", length=10, width=20, height=30, position=[1, 2, 3])
        self.assertBox(result["name"], [1, 2, 3], [11, 22, 33])
        self.assertEqual(result["placement"]["position"], [1, 2, 3])

    def test_xz_plane_uses_the_sketch_axes(self):
        # Same axes as sketch.create on XZ: local x is X, local y is Z, the normal is -Y.
        name = self.primitive("box", length=10, width=20, height=30, plane="XZ", position=[1, 2, 3])["name"]
        self.assertBox(name, [1, -33, 2], [11, -3, 22])

    def test_rotation_about_an_axis(self):
        name = self.primitive("box", length=10, width=20, height=30, rotation={"axis": [0, 0, 1], "angle": 90})["name"]
        self.assertBox(name, [-20, 0, 0], [0, 10, 30])

    def test_on_a_face_with_offset(self):
        base = self.box()
        top = self.find_face(base, [0, 0, 1])
        result = self.primitive("box", length=2, width=2, height=2, face={"object": base, "sub": top}, position=[3, 4, 0])
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["placement"]["position"], [3, 4, 10])
        self.assertAlmostEqual(self.volume(), 1008, delta=1e-6)
        self.assertBox(result["name"], [0, 0, 0], [10, 10, 12])

    def test_body_is_required_with_several_bodies(self):
        self.call("partdesign.body", {})
        err = self.assertUnchangedError({"shape": "sphere", "radius": 1}, "invalid_params", "params.body")
        self.assertEqual(len(err.details["options"]), 2)


class SubtractiveTest(PrimitiveTestCase):
    def test_subtractive_box_removes_the_overlap(self):
        self.box()
        result = self.primitive("box", length=4, width=4, height=20, position=[3, 3, -5], subtractive=True)
        self.assertEqual(self.doc.getObject(result["name"]).TypeId, "PartDesign::SubtractiveBox")
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertAlmostEqual(self.volume(), 1000 - 4 * 4 * 10, delta=1e-6)

    def test_subtractive_cylinder_drills_a_hole(self):
        self.box()
        self.primitive("cylinder", radius=2, height=10, position=[5, 5, 0], subtractive=True)
        self.assertAlmostEqual(self.volume(), 1000 - math.pi * 4 * 10, delta=1e-6)

    def test_subtractive_into_an_empty_body_is_an_error_and_changes_nothing(self):
        err = self.assertUnchangedError({"shape": "box", "length": 1, "width": 1, "height": 1, "subtractive": True}, "execution_error")
        self.assertIn("additive feature first", err.message)

    def test_subtractive_covering_the_solid_leaves_no_material(self):
        self.box()
        params = {"shape": "box", "length": 20, "width": 20, "height": 20, "position": [-5, -5, -5], "subtractive": True}
        err = self.assertUnchangedError(params, "execution_error")
        self.assertIn("leaves no material", err.message)


class ValidationTest(PrimitiveTestCase):
    def test_missing_field_of_the_shape(self):
        err = self.assertUnchangedError({"shape": "cylinder", "radius": 5}, "invalid_params", "params.height")
        self.assertIn("cylinder", err.message)
        self.assertIn("radius, height", err.message)

    def test_field_of_another_shape(self):
        params = {"shape": "box", "length": 1, "width": 1, "height": 1, "radius": 5}
        err = self.assertUnchangedError(params, "invalid_params", "params.radius")
        self.assertIn("not a field of a box", err.message)

    def test_out_of_range_values_name_their_field(self):
        cases = [
            ({"shape": "sphere", "radius": -1}, "params.radius"),
            ({"shape": "box", "length": 0, "width": 1, "height": 1}, "params.length"),
            ({"shape": "cone", "radius1": 0, "radius2": 0, "height": 1}, "params.radius2"),
            ({"shape": "cone", "radius1": -1, "radius2": 1, "height": 1}, "params.radius1"),
            ({"shape": "cylinder", "radius": 1, "height": 1, "angle": 0}, "params.angle"),
            ({"shape": "cylinder", "radius": 1, "height": 1, "angle": 400}, "params.angle"),
            ({"shape": "cylinder", "radius": 1, "height": 1, "first_angle": 90}, "params.first_angle"),
            ({"shape": "sphere", "radius": 1, "angle3": 0}, "params.angle3"),
            ({"shape": "sphere", "radius": 1, "angle1": -100}, "params.angle1"),
            ({"shape": "sphere", "radius": 1, "angle1": 50, "angle2": 10}, "params.angle2"),
            ({"shape": "torus", "radius1": 10, "radius2": 2, "angle2": 200}, "params.angle2"),
            ({"shape": "prism", "polygon": 2, "circumradius": 1, "height": 1}, "params.polygon"),
            (dict(WEDGE, shape="wedge", xmin=10), "params.xmax"),
            (dict(WEDGE, shape="wedge", x2min=9), "params.x2max"),
            ({"shape": "sphere", "radius": 1, "position": [1, 2]}, "params.position"),
            ({"shape": "sphere", "radius": 1, "rotation": {"axis": [0, 0, 0], "angle": 10}}, "params.rotation.axis"),
        ]
        for params, path in cases:
            with self.subTest(params=params):
                self.assertUnchangedError(params, "invalid_params", path)

    def test_errors_after_a_feature_leave_the_tip(self):
        self.box()
        self.assertUnchangedError({"shape": "sphere", "radius": -1}, "invalid_params", "params.radius")

    def test_torus_tube_wider_than_its_ring_is_an_error_and_changes_nothing(self):
        err = self.assertUnchangedError({"shape": "torus", "radius1": 2, "radius2": 10}, "execution_error")
        self.assertIn("radius2", err.message)


class CatalogTest(PrimitiveTestCase):
    def test_found_with_doc_schema_and_example(self):
        found = self.reg.find("partdesign primitive cylinder sphere", 1)[0]
        self.assertEqual(found["id"], "partdesign.primitive")
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
        self.primitive(**example)
        self.assertGreater(self.volume(), 0)
