# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.draft, thickness and defeaturing: face dress-ups of the body tip (wave 1, T6)."""

import json
import math

from freecad.maxfcagent import schema

from _support import DocTestCase

BOX = 20 * 20 * 10  # pad of a 20x20 square on XY, 10 high
TAN5 = math.tan(math.radians(5))


def frustum(bottom, top, height):
    """Volume of a square frustum with the given side lengths."""
    return height / 3 * (bottom * bottom + top * top + bottom * top)


class DressUpTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]
        sketch = self.call(
            "sketch.create",
            {"body": self.body, "plane": "XY", "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 20, "height": 20}]},
        )["name"]
        self.pad = self.call("partdesign.pad", {"sketch": sketch, "length": 10})["name"]

    def faces(self, obj, test):
        return ["Face%d" % (i + 1) for i, f in enumerate(self.shape(obj).Faces) if test(f)]

    def sides(self, obj):
        return self.faces(obj, lambda f: abs(f.normalAt(0, 0).z) < 1e-6)

    def top(self, obj):
        return self.faces(obj, lambda f: f.normalAt(0, 0).z > 1 - 1e-6)

    def top_area(self, obj):
        return self.shape(obj).Faces[int(self.top(obj)[0][4:]) - 1].Area

    def volume(self):
        return self.shape(self.body).Volume

    def tip(self):
        return self.doc.getObject(self.body).Tip.Name

    def assertSolid(self, result):
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        shape = self.shape(result["name"])
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(self.tip(), result["name"])

    def assertUnchangedError(self, tool, params, code, path=None, words=()):
        before, tip = self.snapshot(), self.tip()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.tip(), tip)
        if path is not None:
            self.assertEqual(err.details["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class DraftTest(DressUpTestCase):
    def test_draft_the_four_sides_about_xy_narrows_the_top(self):
        result = self.call("partdesign.draft", {"object": self.pad, "faces": self.sides(self.pad), "angle": 5, "neutral_plane": "XY"})
        self.assertSolid(result)
        top = 20 - 2 * 10 * TAN5
        self.assertAlmostEqual(self.volume(), frustum(20, top, 10), delta=1e-6 * BOX)
        self.assertAlmostEqual(self.top_area(result["name"]), top * top, places=6)

    def test_reversed_widens_the_top_and_pull_direction_is_kept(self):
        params = {"object": self.body, "faces": self.sides(self.pad), "angle": 5, "neutral_plane": "XY", "reversed": True}
        result = self.call("partdesign.draft", params)
        self.assertSolid(result)
        top = 20 + 2 * 10 * TAN5
        self.assertAlmostEqual(self.volume(), frustum(20, top, 10), delta=1e-6 * BOX)
        self.assertAlmostEqual(self.top_area(result["name"]), top * top, places=6)
        self.assertEqual(self.doc.getObject(result["name"]).Reversed, True)
        self.call("object.delete", {"object": result["name"]})

        params = {"object": self.pad, "faces": self.sides(self.pad), "angle": 5, "neutral_plane": "XY", "pull_direction": "Z"}
        result = self.call("partdesign.draft", params)
        self.assertEqual(self.doc.getObject(result["name"]).PullDirection[0].Role, "Z_Axis")
        self.assertAlmostEqual(self.volume(), frustum(20, 20 - 2 * 10 * TAN5, 10), delta=1e-6 * BOX)

    def test_neutral_plane_as_a_planar_face(self):
        bottom = self.faces(self.pad, lambda f: f.normalAt(0, 0).z < -1 + 1e-6)[0]
        params = {"object": self.pad, "faces": self.sides(self.pad), "angle": 5, "neutral_plane": {"object": self.pad, "sub": bottom}}
        self.assertSolid(self.call("partdesign.draft", params))
        self.assertAlmostEqual(self.volume(), frustum(20, 20 - 2 * 10 * TAN5, 10), delta=1e-6 * BOX)

    def test_an_edge_instead_of_a_face_is_a_bad_reference(self):
        params = {"object": self.pad, "faces": ["Face1", "Edge1"], "angle": 5, "neutral_plane": "XY"}
        self.assertUnchangedError("partdesign.draft", params, "bad_reference", "params.faces[1]")

    def test_angle_of_90_or_more_is_invalid(self):
        for angle in (90, 120, 0):
            with self.subTest(angle=angle):
                params = {"object": self.pad, "faces": self.sides(self.pad), "angle": angle, "neutral_plane": "XY"}
                self.assertUnchangedError("partdesign.draft", params, "invalid_params", "params.angle")

    def test_too_steep_angle_is_an_execution_error_and_rolls_back(self):
        params = {"object": self.pad, "faces": self.sides(self.pad), "angle": 45, "neutral_plane": "XY"}
        self.assertUnchangedError("partdesign.draft", params, "execution_error", words=("partdesign.draft", "too steep"))

    def test_not_the_tip_is_a_bad_reference(self):
        fillet = self.call("partdesign.fillet", {"object": self.pad, "edges": ["Edge1"], "radius": 1})["name"]
        self.assertEqual(self.tip(), fillet)
        params = {"object": self.pad, "faces": ["Face1"], "angle": 5, "neutral_plane": "XY"}
        self.assertUnchangedError("partdesign.draft", params, "bad_reference", "params.object")


class ThicknessTest(DressUpTestCase):
    def test_open_top_shell_with_wall_1(self):
        result = self.call("partdesign.thickness", {"object": self.pad, "faces": self.top(self.pad), "value": 1})
        self.assertSolid(result)
        self.assertAlmostEqual(self.volume(), BOX - 18 * 18 * 9, delta=1e-6 * BOX)
        box = self.shape(result["name"]).BoundBox
        self.assertEqual((box.XMin, box.XMax, box.ZMin, box.ZMax), (0, 20, 0, 10))

    def test_reversed_grows_outward_and_join_intersection_keeps_sharp_corners(self):
        result = self.call("partdesign.thickness", {"object": self.pad, "faces": self.top(self.pad), "value": 1, "reversed": True})
        self.assertSolid(result)
        self.assertGreater(self.volume(), BOX - 18 * 18 * 9)
        box = self.shape(result["name"]).BoundBox
        self.assertAlmostEqual(box.XMin, -1, places=6)
        self.assertAlmostEqual(box.XMax, 21, places=6)
        self.call("object.delete", {"object": result["name"]})

        params = {"object": self.pad, "faces": self.top(self.pad), "value": 1, "reversed": True, "join": "intersection"}
        self.assertSolid(self.call("partdesign.thickness", params))
        self.assertAlmostEqual(self.volume(), 22 * 22 * 11 - BOX, delta=1e-6 * BOX)

    def test_recto_verso_mode_centres_the_wall(self):
        params = {"object": self.pad, "faces": self.top(self.pad), "value": 1, "mode": "recto_verso", "intersection": True}
        result = self.call("partdesign.thickness", params)
        self.assertSolid(result)
        feature = self.doc.getObject(result["name"])
        self.assertEqual((feature.Mode, feature.Intersection), ("RectoVerso", True))
        box = self.shape(result["name"]).BoundBox
        self.assertAlmostEqual(box.XMin, -0.5, places=6)
        self.assertAlmostEqual(box.XMax, 20.5, places=6)

    def test_wall_thicker_than_half_the_part_is_an_execution_error_and_rolls_back(self):
        params = {"object": self.pad, "faces": self.top(self.pad), "value": 11}
        self.assertUnchangedError("partdesign.thickness", params, "execution_error", words=("partdesign.thickness", "reduce value"))

    def test_unknown_mode_lists_the_options(self):
        params = {"object": self.pad, "faces": self.top(self.pad), "value": 1, "mode": "shell"}
        err = self.assertUnchangedError("partdesign.thickness", params, "invalid_params")
        self.assertEqual(err.details["errors"][0]["path"], "params.mode")
        self.assertIn("recto_verso", err.message)

    def test_an_edge_instead_of_a_face_is_a_bad_reference(self):
        params = {"object": self.pad, "faces": ["Edge3"], "value": 1}
        self.assertUnchangedError("partdesign.thickness", params, "bad_reference", "params.faces[0]")


class DefeaturingTest(DressUpTestCase):
    def fillet(self):
        name = self.call("partdesign.fillet", {"object": self.pad, "edges": ["Edge1"], "radius": 2})["name"]
        self.assertLess(self.volume(), BOX)
        return name

    def test_removing_a_fillet_face_heals_the_box(self):
        fillet = self.fillet()
        round_face = self.faces(fillet, lambda f: f.Surface.__class__.__name__ == "Cylinder")
        result = self.call("partdesign.defeaturing", {"object": fillet, "faces": round_face})
        self.assertSolid(result)
        self.assertAlmostEqual(self.volume(), BOX, delta=1e-6 * BOX)
        self.assertEqual(len(self.shape(result["name"]).Faces), 6)

    def test_a_face_that_cannot_be_removed_is_an_execution_error_and_rolls_back(self):
        fillet = self.fillet()
        params = {"object": fillet, "faces": self.top(fillet)}
        self.assertUnchangedError("partdesign.defeaturing", params, "execution_error", words=("cannot be removed",))

    def test_no_faces_is_invalid(self):
        self.assertUnchangedError("partdesign.defeaturing", {"object": self.pad, "faces": []}, "invalid_params", "params.faces")


class DressUpCatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("partdesign.draft", "draft angle faces"),
            ("partdesign.thickness", "partdesign thickness shell hollow"),
            ("partdesign.defeaturing", "defeaturing remove faces"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
