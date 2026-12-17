# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.boolean, move_tip, move_feature, duplicate, gear and sprocket: whole-body operations (wave 1, T7b)."""

import json
import math

from freecad.maxfcagent import schema

from _support import DocTestCase

INCH = 25.4


class BodyToolsTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def rect(self, body, corner, width, height):
        geometry = [{"type": "rectangle", "corner": list(corner), "width": width, "height": height}]
        return self.call("sketch.create", {"body": body, "plane": "XY", "geometry": geometry})["name"]

    def box(self, body, x0=0, size=10):
        """A size³ cube from x0; returns (sketch, pad)."""
        sketch = self.rect(body, (x0, 0), size, size)
        return sketch, self.call("partdesign.pad", {"sketch": sketch, "length": size})["name"]

    def hole(self, body, corner, size):
        """A square pocket through the 10 mm cube; returns (sketch, pocket)."""
        sketch = self.rect(body, corner, size, size)
        return sketch, self.call("partdesign.pocket", {"sketch": sketch, "through_all": True, "midplane": True})["name"]

    def volume(self, name):
        return self.shape(name).Volume

    def group(self, body):
        return [o.Name for o in self.doc.getObject(body).Group]

    def tip(self, body):
        tip = self.doc.getObject(body).Tip
        return tip.Name if tip else None

    def tips(self):
        return {o.Name: self.tip(o.Name) for o in self.doc.Objects if o.isDerivedFrom("PartDesign::Body")}

    def assertSolid(self, name):
        shape = self.shape(name)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        return shape

    def assertUnchangedError(self, tool, params, code, path):
        before, tips = self.snapshot(), self.tips()
        groups = {b: self.group(b) for b in tips}
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual(err.details["path"], path)
        self.assertIn(path, err.message)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.tips(), tips)
        self.assertEqual({b: self.group(b) for b in tips}, groups)
        return err


class BooleanTest(BodyToolsTestCase):
    def test_fuse_cut_common_of_two_half_overlapping_cubes(self):
        for operation, volume in (("fuse", 1500), ("cut", 500), ("common", 500)):
            with self.subTest(operation=operation):
                body = self.call("partdesign.body", {})["name"]
                other = self.call("partdesign.body", {})["name"]
                self.box(body)
                self.box(other, x0=5)
                result = self.call("partdesign.boolean", {"body": body, "bodies": [other], "operation": operation})
                self.assertEqual(result["body"], body)
                self.assertEqual(result["operation"], operation)
                self.assertEqual(result["verification"]["recompute"], "ok")
                self.assertEqual(self.tip(body), result["name"])
                self.assertSolid(body)
                self.assertAlmostEqual(self.volume(body), volume, places=3)
                self.assertAlmostEqual(self.volume(other), 1000, places=3)

    def test_cutting_a_body_by_itself_changes_nothing(self):
        self.box(self.body)
        err = self.assertUnchangedError(
            "partdesign.boolean", {"body": self.body, "bodies": [self.body], "operation": "cut"}, "invalid_params",
            "params.bodies[0]",
        )
        self.assertIn("itself", err.message)
        empty = self.call("partdesign.body", {})["name"]
        params = {"body": self.body, "bodies": [empty]}
        self.assertUnchangedError("partdesign.boolean", params, "bad_reference", "params.bodies[0]")


class MoveTipTest(BodyToolsTestCase):
    def test_tip_back_one_feature_gives_the_earlier_shape(self):
        _, pad = self.box(self.body)
        _, pocket = self.hole(self.body, (3, 3), 4)
        self.assertAlmostEqual(self.volume(self.body), 840, places=3)
        result = self.call("partdesign.move_tip", {"feature": pad})
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["tip"], pad)
        self.assertEqual(result["previous_tip"], pocket)
        self.assertEqual(self.tip(self.body), pad)
        self.assertAlmostEqual(self.volume(self.body), 1000, places=3)
        self.assertIn(pocket, self.group(self.body))

    def test_a_sketch_cannot_be_the_tip(self):
        sketch, _ = self.box(self.body)
        self.assertUnchangedError("partdesign.move_tip", {"feature": sketch}, "invalid_params", "params.feature")


class MoveFeatureTest(BodyToolsTestCase):
    def test_first_feature_moves_with_its_sketch_to_another_body(self):
        self.box(self.body)
        other = self.call("partdesign.body", {})["name"]
        sketch, pad = self.box(other, x0=5)
        result = self.call("partdesign.move_feature", {"features": [pad], "body": self.body})
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["moved"], [sketch, pad])
        self.assertEqual(result["tip"], pad)
        self.assertEqual(self.group(other), [])
        self.assertIsNone(self.tip(other))
        self.assertEqual(self.group(self.body)[-2:], [sketch, pad])
        self.assertSolid(self.body)
        self.assertAlmostEqual(self.volume(self.body), 1500, places=3)
        origin = self.doc.getObject(self.body).Origin
        self.assertIn(self.doc.getObject(sketch).AttachmentSupport[0][0], origin.OriginFeatures)

    def test_reorder_a_pad_before_a_pocket_lets_the_pocket_cut_it(self):
        _, pad = self.box(self.body)
        _, pocket = self.hole(self.body, (3, 3), 4)
        post = self.rect(self.body, (4, 4), 2, 2)
        post_pad = self.call("partdesign.pad", {"sketch": post, "length": 10})["name"]
        self.assertAlmostEqual(self.volume(self.body), 880, places=3)
        result = self.call("partdesign.move_feature", {"features": [post, post_pad], "after": pad})
        self.assertEqual(result["moved"], [post, post_pad])
        self.assertEqual(self.group(self.body)[2:4], [post, post_pad])
        self.assertEqual(result["tip"], pocket)
        self.assertAlmostEqual(self.volume(self.body), 840, places=3)

    def test_a_feature_cannot_move_before_its_sketch(self):
        _, pad = self.box(self.body)
        post = self.rect(self.body, (4, 4), 2, 2)
        post_pad = self.call("partdesign.pad", {"sketch": post, "length": 12})["name"]
        err = self.assertUnchangedError(
            "partdesign.move_feature", {"features": [post_pad], "after": pad}, "invalid_params", "params.features[0]"
        )
        self.assertIn(post, err.message)

    def test_a_sketch_cannot_move_before_the_pad_it_is_on(self):
        _, pad = self.box(self.body)
        top = self.find_face(pad, [0, 0, 1])
        geometry = [{"type": "circle", "center": [5, 5], "radius": 2}]
        sketch = self.call("sketch.create", {"face": {"object": pad, "sub": top}, "geometry": geometry})["name"]
        err = self.assertUnchangedError(
            "partdesign.move_feature", {"features": [sketch], "after": "Origin"}, "invalid_params", "params.features[0]"
        )
        self.assertIn(pad, err.message)

    def test_a_feature_cannot_leave_behind_what_uses_it(self):
        _, pad = self.box(self.body)
        top = self.find_face(pad, [0, 0, 1])
        geometry = [{"type": "circle", "center": [5, 5], "radius": 2}]
        sketch = self.call("sketch.create", {"face": {"object": pad, "sub": top}, "geometry": geometry})["name"]
        other = self.call("partdesign.body", {})["name"]
        err = self.assertUnchangedError(
            "partdesign.move_feature", {"features": [pad], "body": other}, "invalid_params", "params.features[0]"
        )
        self.assertEqual(err.details["options"], [sketch])
        self.assertUnchangedError("partdesign.move_feature", {"features": [pad]}, "invalid_params", "params")

    def test_reorder_keeps_a_tip_that_was_set_back(self):
        _, pad = self.box(self.body)
        _, pocket = self.hole(self.body, (3, 3), 4)
        post = self.rect(self.body, (4, 4), 2, 2)
        self.call("partdesign.pad", {"sketch": post, "length": 10})
        self.call("partdesign.move_tip", {"feature": pocket})
        result = self.call("partdesign.move_feature", {"features": [pocket], "after": post})
        self.assertEqual(result["tip"], pocket)
        self.assertAlmostEqual(self.volume(self.body), 880 - 40, places=3)


class DuplicateTest(BodyToolsTestCase):
    def test_duplicated_pocket_moved_aside_doubles_the_cut(self):
        self.box(self.body)
        sketch, pocket = self.hole(self.body, (1, 1), 2)
        self.assertAlmostEqual(self.volume(self.body), 960, places=3)
        result = self.call("partdesign.duplicate", {"features": [sketch, pocket], "offset": [5, 5, 0]})
        copies = result["copies"]
        self.assertEqual(sorted(copies), sorted([sketch, pocket]))
        self.assertEqual(result["tip"], copies[pocket])
        self.assertEqual(self.group(self.body)[-2:], [copies[sketch], copies[pocket]])
        self.assertEqual(self.doc.getObject(copies[pocket]).Profile[0].Name, copies[sketch])
        self.assertSolid(self.body)
        self.assertAlmostEqual(self.volume(self.body), 920, places=3)

    def test_offset_needs_a_copy_it_can_move(self):
        self.box(self.body)
        _, pocket = self.hole(self.body, (1, 1), 2)
        params = {"features": [pocket], "offset": [5, 5, 0]}
        self.assertUnchangedError("partdesign.duplicate", params, "invalid_params", "params.offset")


class GearTest(BodyToolsTestCase):
    def test_external_gear_has_its_teeth_and_outer_diameter(self):
        result = self.call("partdesign.gear", {"teeth": 20, "module": 2, "height": 5})
        self.assertEqual(result["body"], self.body)
        self.assertEqual(self.tip(self.body), result["name"])
        self.assertAlmostEqual(result["outer_diameter"], 2 * (20 + 2), delta=0.01)
        wire = self.shape(result["gear"])
        radius = result["outer_diameter"] / 2
        tips = [v for v in wire.Vertexes if abs(math.hypot(v.X, v.Y) - radius) < 1e-3]
        self.assertEqual(len(tips), 20)
        shape = self.assertSolid(self.body)
        self.assertAlmostEqual(shape.BoundBox.ZMin, 0, places=6)
        self.assertAlmostEqual(shape.BoundBox.ZMax, 5, places=6)
        self.assertAlmostEqual(shape.BoundBox.XLength, 44, delta=0.01)

    def test_internal_gear_is_cut_into_a_rim(self):
        result = self.call(
            "partdesign.gear", {"teeth": 30, "module": 1.5, "height": 5, "internal": True, "rim_diameter": 60}
        )
        self.assertEqual(self.tip(self.body), result["name"])
        self.assertIn(result["rim"], self.group(self.body))
        shape = self.assertSolid(self.body)
        self.assertAlmostEqual(shape.BoundBox.XLength, 60, places=3)
        self.assertAlmostEqual(shape.BoundBox.ZLength, 5, places=6)
        inner_tip = 1.5 * (30 - 2) / 2
        self.assertLess(shape.Volume, math.pi * (30**2 - inner_tip**2) * 5)
        self.assertGreater(shape.Volume, math.pi * (30**2 - (result["outer_diameter"] / 2) ** 2) * 5)

    def test_fewer_than_3_teeth_changes_nothing(self):
        self.assertUnchangedError("partdesign.gear", {"teeth": 2, "module": 2, "height": 5}, "invalid_params", "params.teeth")

    def test_internal_gear_rim_must_enclose_the_teeth(self):
        params = {"teeth": 30, "module": 1.5, "height": 5, "internal": True, "rim_diameter": 40}
        self.assertUnchangedError("partdesign.gear", params, "invalid_params", "params.rim_diameter")
        del params["internal"]
        self.assertUnchangedError("partdesign.gear", params, "invalid_params", "params.rim_diameter")


class SprocketTest(BodyToolsTestCase):
    def test_chain_size_sets_pitch_roller_and_thickness(self):
        result = self.call("partdesign.sprocket", {"teeth": 20, "chain": "ANSI 40"})
        self.assertEqual(self.tip(self.body), result["name"])
        self.assertAlmostEqual(result["pitch"], 0.5 * INCH, places=6)
        self.assertAlmostEqual(result["roller_diameter"], 0.312 * INCH, places=6)
        self.assertAlmostEqual(result["thickness"], 0.284 * INCH, places=6)
        shape = self.assertSolid(self.body)
        self.assertAlmostEqual(shape.BoundBox.ZLength, 0.284 * INCH, places=6)
        pitch_diameter = 0.5 * INCH / math.sin(math.pi / 20)
        self.assertGreater(result["outer_diameter"], pitch_diameter)

    def test_explicit_pitch_roller_and_thickness(self):
        params = {"teeth": 12, "pitch": 8, "roller_diameter": 5, "thickness": 3}
        self.call("partdesign.sprocket", params)
        shape = self.assertSolid(self.body)
        self.assertAlmostEqual(shape.BoundBox.ZLength, 3, places=6)

    def test_unknown_chain_size_lists_the_sizes(self):
        err = self.assertUnchangedError(
            "partdesign.sprocket", {"teeth": 20, "chain": "ANSI 41x"}, "invalid_params", "params.chain"
        )
        self.assertIn("ANSI 41", err.details["options"])
        params = {"teeth": 20, "roller_diameter": 5, "thickness": 3}
        self.assertUnchangedError("partdesign.sprocket", params, "invalid_params", "params.pitch")


class BodyCatalogTest(BodyToolsTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("partdesign.boolean", "boolean fuse cut common bodies"),
            ("partdesign.move_tip", "move tip"),
            ("partdesign.move_feature", "move feature reorder"),
            ("partdesign.duplicate", "duplicate features"),
            ("partdesign.gear", "involute gear"),
            ("partdesign.sprocket", "sprocket chain"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
