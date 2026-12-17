# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.helix and partdesign.hole (wave 1, T5, S4)."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase, circle_area

# Circle r=1 at 5 from the axis, 5 turns: by Pappus the helical sweep has the volume of 5 tori.
COIL_VOLUME = circle_area(1) * 2 * math.pi * 5 * 5
PLATE_VOLUME = 40 * 20 * 10


class HelixHoleTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, plane, geometry, offset=None):
        params = {"body": self.body, "plane": plane, "geometry": geometry}
        if offset is not None:
            params["offset"] = offset
        return self.call("sketch.create", params)["name"]

    def circle(self, plane, center, radius, offset=None):
        return self.sketch(plane, [{"type": "circle", "center": list(center), "radius": radius}], offset)

    def volume(self):
        return self.shape(self.body).Volume

    def assertSolid(self, name):
        shape = self.shape(name)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        return shape

    def assertUnchangedError(self, tool, params, code):
        tip = self.doc.getObject(self.body).Tip
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.doc.getObject(self.body).Tip, tip)
        return err


class HelixTest(HelixHoleTestCase):
    def coil(self, **params):
        params.setdefault("sketch", self.circle("XZ", (5, 0), 1))
        params.setdefault("axis", "V_Axis")
        return self.call("partdesign.helix", params)

    def test_helix_of_an_offset_circle_is_a_coil(self):
        result = self.coil(pitch=4, height=20)
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        box = self.assertSolid(result["name"]).BoundBox
        self.assertAlmostEqual(self.volume(), COIL_VOLUME, delta=COIL_VOLUME * 0.01)
        self.assertAlmostEqual(box.ZMax, 21, delta=1)
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertFalse(self.doc.getObject(self.doc.getObject(result["name"]).Profile[0].Name).Visibility)

    def test_turns_and_height_modes_agree_with_pitch_and_height(self):
        for mode, params in (
            ("pitch-height", {"pitch": 4, "height": 20}),
            ("pitch-turns", {"pitch": 4, "turns": 5}),
            ("height-turns", {"height": 20, "turns": 5}),
        ):
            with self.subTest(mode=mode):
                name = self.coil(mode=mode, axis="Z", **params)["name"]
                self.assertAlmostEqual(self.volume(), COIL_VOLUME, delta=COIL_VOLUME * 0.01)
                self.assertAlmostEqual(self.shape(name).BoundBox.ZMax, 21, delta=1)
                self.call("object.delete", {"object": name})

    def test_left_handed_mirrors_the_right_handed_coil(self):
        sketch = self.circle("XZ", (5, 0), 1)
        right = self.shape(self.coil(sketch=sketch, pitch=4, height=20)["name"]).copy()
        self.call("object.delete", {"object": self.doc.getObject(self.body).Tip.Name})
        left = self.shape(self.coil(sketch=sketch, pitch=4, height=20, left_handed=True)["name"]).copy()
        mirrored = left.mirror(App.Vector(0, 0, 0), App.Vector(0, 1, 0))
        self.assertAlmostEqual(right.common(mirrored).Volume, right.Volume, delta=right.Volume * 0.01)
        self.assertLess(right.common(left).Volume, right.Volume * 0.5)

    def test_reversed_angle_and_growth(self):
        name = self.coil(pitch=4, height=20, reversed=True)["name"]
        self.assertAlmostEqual(self.shape(name).BoundBox.ZMin, -21, delta=1)
        self.call("object.delete", {"object": name})
        name = self.coil(pitch=4, height=20, angle=10)["name"]
        self.assertGreater(self.volume(), COIL_VOLUME * 1.2)
        self.call("object.delete", {"object": name})
        self.coil(mode="height-turns-growth", height=20, turns=5, growth=1)
        self.assertGreater(self.volume(), COIL_VOLUME * 1.2)

    def test_subtractive_helix_cuts_a_thread_groove(self):
        self.call("partdesign.pad", {"sketch": self.circle("XY", (0, 0), 5), "length": 20})
        cylinder = self.volume()
        result = self.coil(sketch=self.circle("XZ", (5, 0), 0.5), pitch=2, height=20, subtractive=True)
        self.assertSolid(result["name"])
        removed = cylinder - self.volume()
        half_coil = circle_area(0.5) * 2 * math.pi * 5 * 10 / 2  # half of the profile is inside the cylinder
        self.assertAlmostEqual(removed, half_coil, delta=half_coil * 0.1)

    def test_pitch_smaller_than_the_profile_is_an_error_and_changes_nothing(self):
        sketch = self.circle("XZ", (5, 0), 1)
        for params in ({"pitch": 1.5, "height": 20}, {"mode": "height-turns", "height": 6, "turns": 4}):
            with self.subTest(params=params):
                params.update(sketch=sketch, axis="V_Axis")
                err = self.assertUnchangedError("partdesign.helix", params, "execution_error")
                self.assertIn("pitch 1.5 mm", err.message)
                self.assertIn("pitch of at least 2 mm", err.message)

    def test_profile_crossing_the_axis_is_an_error_and_changes_nothing(self):
        params = {"sketch": self.circle("XZ", (5, 0), 1), "axis": "H_Axis", "pitch": 4, "height": 20}
        err = self.assertUnchangedError("partdesign.helix", params, "execution_error")
        self.assertIn("one side of the axis", err.message)

    def test_parameters_must_match_the_mode(self):
        sketch = self.circle("XZ", (5, 0), 1)
        for params, path in (
            ({"pitch": 4}, "params.height"),
            ({"pitch": 4, "height": 20, "turns": 5}, "params.turns"),
            ({"mode": "height-turns", "height": 20, "turns": 5, "growth": 1}, "params.growth"),
            ({"mode": "height-turns-growth", "height": 20, "turns": 5, "angle": 5}, "params.angle"),
        ):
            with self.subTest(params=params):
                params.update(sketch=sketch, axis="V_Axis")
                err = self.assertUnchangedError("partdesign.helix", params, "invalid_params")
                self.assertEqual(err.details["path"], path)


class HoleTest(HelixHoleTestCase):
    def setUp(self):
        super().setUp()
        plate = self.sketch("XY", [{"type": "rectangle", "corner": [0, 0], "width": 40, "height": 20}])
        self.call("partdesign.pad", {"sketch": plate, "length": 10})

    def two_circles(self):
        return self.sketch(
            "XY",
            [
                {"type": "circle", "center": [10, 10], "radius": 2},
                {"type": "circle", "center": [30, 10], "radius": 2},
            ],
            offset=10,
        )

    def hole(self, **params):
        params.setdefault("sketch", self.two_circles())
        result = self.call("partdesign.hole", params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertSolid(result["name"])
        return result

    def removed(self):
        return PLATE_VOLUME - self.volume()

    def test_two_circles_give_two_holes_through_all(self):
        result = self.hole(diameter=4, depth_type="through_all")
        self.assertEqual(result["body"], self.body)
        self.assertAlmostEqual(self.removed(), 2 * circle_area(2) * 10, delta=1e-6)
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertFalse(self.doc.getObject(self.doc.getObject(result["name"]).Profile[0].Name).Visibility)

    def test_points_mark_holes_too(self):
        points = self.sketch("XY", [{"type": "point", "at": [20, 10]}], offset=10)
        self.hole(sketch=points, diameter=4, depth_type="through_all")
        self.assertAlmostEqual(self.removed(), circle_area(2) * 10, delta=1e-6)

    def test_depth_dimension_flat_and_angled(self):
        name = self.hole(diameter=4, depth=5, drill_point="flat")["name"]
        self.assertAlmostEqual(self.removed(), 2 * circle_area(2) * 5, delta=1e-6)
        self.call("object.delete", {"object": name})
        self.hole(diameter=4, depth=5, drill_point="angled", drill_point_angle=90)
        cone = circle_area(2) * 2 / 3  # 90 degree point: as deep as the radius
        self.assertAlmostEqual(self.removed(), 2 * (circle_area(2) * 5 + cone), delta=1e-6)

    def test_m6_threaded_hole_uses_the_tap_drill_diameter(self):
        result = self.hole(thread_type="iso_metric", thread_size="M6x1.0", threaded=True, depth_type="through_all")
        feature = self.doc.getObject(result["name"])
        self.assertEqual(feature.ThreadType, "ISOMetricProfile")
        self.assertAlmostEqual(feature.ThreadDiameter.Value, 6.0)
        self.assertAlmostEqual(feature.Diameter.Value, 5.0)  # FreeCAD 26.3's M6 hole when threaded
        self.assertAlmostEqual(self.removed(), 2 * circle_area(2.5) * 10, delta=1e-6)

    def test_m6_clearance_hole_follows_the_fit(self):
        for fit, diameter in (("Medium", 6.6), ("Coarse", 7.0)):
            with self.subTest(fit=fit):
                params = {"thread_type": "iso_metric", "thread_size": "M6x1.0", "thread_fit": fit}
                name = self.hole(depth_type="through_all", **params)["name"]
                self.assertAlmostEqual(self.doc.getObject(name).Diameter.Value, diameter)
                self.call("object.delete", {"object": name})

    def test_counterbore_and_countersink(self):
        name = self.hole(diameter=4, depth_type="through_all", cut_type="counterbore", cut_diameter=8, cut_depth=3)["name"]
        self.assertAlmostEqual(self.removed(), 2 * (circle_area(2) * 7 + circle_area(4) * 3), delta=1e-6)
        self.call("object.delete", {"object": name})
        self.hole(diameter=4, depth_type="through_all", cut_type="countersink", cut_diameter=8, countersink_angle=90)
        frustum = math.pi * 2 / 3 * (4**2 + 4 * 2 + 2**2)  # r 4 to 2 over a depth of 2
        self.assertAlmostEqual(self.removed(), 2 * (circle_area(2) * 8 + frustum), delta=1e-6)

    def test_sketch_without_circles_or_points_is_an_error_and_changes_nothing(self):
        line = self.sketch("XY", [{"type": "line", "start": [5, 5], "end": [15, 5]}], offset=10)
        err = self.assertUnchangedError("partdesign.hole", {"sketch": line, "diameter": 4, "depth": 5}, "bad_reference")
        self.assertEqual(err.details["path"], "params.sketch")
        self.assertIn("circles", err.message)

    def test_bad_enum_values_are_errors_and_change_nothing(self):
        sketch = self.two_circles()
        err = self.assertUnchangedError(
            "partdesign.hole", {"sketch": sketch, "thread_type": "iso_metric", "thread_size": "M6", "depth": 5}, "invalid_params"
        )
        self.assertEqual(err.details["path"], "params.thread_size")
        self.assertIn("M6x1.0", err.details["options"])
        err = self.assertUnchangedError(
            "partdesign.hole", {"sketch": sketch, "diameter": 4, "depth": 5, "cut_type": "ISO 4762"}, "invalid_params"
        )
        self.assertEqual(err.details["path"], "params.cut_type")
        self.assertEqual(err.details["options"], ["none", "counterbore", "countersink", "counterdrill"])

    def test_inconsistent_parameters_are_rejected(self):
        sketch = self.two_circles()
        for params, path in (
            ({"depth": 5}, "params.diameter"),
            ({"diameter": 4}, "params.depth"),
            ({"diameter": 4, "depth": 5, "depth_type": "through_all"}, "params.depth"),
            ({"diameter": 4, "depth": 5, "threaded": True}, "params.thread_type"),
            ({"diameter": 4, "depth": 5, "thread_type": "iso_metric", "thread_size": "M6x1.0"}, "params.diameter"),
            ({"diameter": 4, "depth": 5, "cut_type": "counterbore", "cut_diameter": 8}, "params.cut_depth"),
        ):
            with self.subTest(params=params):
                params["sketch"] = sketch
                err = self.assertUnchangedError("partdesign.hole", params, "invalid_params")
                self.assertEqual(err.details["path"], path)


class HelixHoleCatalogTest(HelixHoleTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (("partdesign.helix", "helix spring coil"), ("partdesign.hole", "hole thread counterbore")):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
