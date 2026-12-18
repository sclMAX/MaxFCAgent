# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.boolean, move_tip, move_feature, duplicate, gear and sprocket: whole-body operations (wave 1, T7b)."""

import importlib
import json
import math
import sys

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools import build_registry, partdesign_body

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

    def assertUnchangedError(self, tool, params, code, path=None):
        """The call fails with ``code`` (at ``path``, if given) and leaves objects, undo, tips and groups as they were."""
        before, tips = self.snapshot(), self.tips()
        groups = {b: self.group(b) for b in tips}
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        if path is not None:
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

    def test_common_of_disjoint_bodies_leaves_no_solid_and_changes_nothing(self):
        self.box(self.body)
        other = self.call("partdesign.body", {})["name"]
        self.box(other, x0=20)
        params = {"body": self.body, "bodies": [other], "operation": "common"}
        err = self.assertUnchangedError("partdesign.boolean", params, "execution_error")
        self.assertIn("partdesign.boolean: gives no valid solid", err.message)

    def test_only_bodies_can_be_tools(self):
        self.box(self.body)
        other = self.call("partdesign.body", {})["name"]
        _, pad = self.box(other, x0=5)
        err = self.assertUnchangedError(
            "partdesign.boolean", {"body": self.body, "bodies": [pad]}, "invalid_params", "params.bodies[0]"
        )
        self.assertIn("not a body", err.message)

    def test_a_body_that_already_belongs_somewhere_is_refused(self):
        self.box(self.body)
        tool = self.call("partdesign.body", {})["name"]
        self.box(tool, x0=5)
        first = self.call("partdesign.boolean", {"body": self.body, "bodies": [tool]})["name"]
        second = self.call("partdesign.body", {})["name"]
        self.box(second, x0=3)
        params = {"body": second, "bodies": [tool]}
        err = self.assertUnchangedError("partdesign.boolean", params, "invalid_params", "params.bodies[0]")
        self.assertIn(first, err.message)
        # The receiving body is at the document root, so there is no App::Part to offer.
        self.assertIn("give a body at the document root, or a partdesign.clone of it", err.message)
        self.assertNotIn("App::Part", err.message)
        self.assertEqual([o.Name for o in self.doc.getObject(tool).InList], [first])
        for container in ("App::Part", "App::DocumentObjectGroup"):
            with self.subTest(container=container):
                held = self.call("partdesign.body", {})["name"]
                self.box(held, x0=5)
                holder = self.doc.addObject(container, "Holder")
                holder.addObject(self.doc.getObject(held))
                self.doc.recompute()
                params = {"body": second, "bodies": [held]}
                err = self.assertUnchangedError("partdesign.boolean", params, "invalid_params", "params.bodies[0]")
                self.assertIn(holder.Name, err.message)
                self.assertIn(self.doc.getObject(held), holder.Group)

    def in_part(self, *bodies):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base.x = 100
        for body in bodies:
            part.addObject(self.doc.getObject(body))
        self.doc.recompute()
        return part

    def test_a_body_in_the_same_part_is_taken_and_stays_in_the_part(self):
        self.box(self.body)
        tool = self.call("partdesign.body", {})["name"]
        self.box(tool, x0=5)
        part = self.in_part(self.body, tool)
        result = self.call("partdesign.boolean", {"body": self.body, "bodies": [tool]})
        self.assertEqual(self.tip(self.body), result["name"])
        self.assertSolid(self.body)
        self.assertAlmostEqual(self.volume(self.body), 1500, places=3)
        self.assertIn(self.doc.getObject(tool), part.Group)

    def test_a_body_in_another_part_is_refused(self):
        self.box(self.body)
        tool = self.call("partdesign.body", {})["name"]
        self.box(tool, x0=5)
        self.in_part(self.body)
        other = self.in_part(tool)
        params = {"body": self.body, "bodies": [tool]}
        err = self.assertUnchangedError("partdesign.boolean", params, "invalid_params", "params.bodies[0]")
        self.assertIn(other.Name, err.message)
        self.assertIn("give a body at the document root or in %s's App::Part, or a partdesign.clone of it"
                      % self.body, err.message)

    def test_a_body_in_the_same_part_already_in_a_boolean_is_refused(self):
        self.box(self.body)
        tool = self.call("partdesign.body", {})["name"]
        self.box(tool, x0=5)
        second = self.call("partdesign.body", {})["name"]
        self.box(second, x0=3)
        part = self.in_part(self.body, tool, second)
        first = self.call("partdesign.boolean", {"body": self.body, "bodies": [tool]})["name"]
        params = {"body": second, "bodies": [tool]}
        err = self.assertUnchangedError("partdesign.boolean", params, "invalid_params", "params.bodies[0]")
        self.assertIn("already belongs to %s" % first, err.message)
        self.assertIn(self.doc.getObject(tool), part.Group)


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

    def test_tip_onto_a_failing_feature_changes_nothing(self):
        _, pad = self.box(self.body)
        post = self.rect(self.body, (4, 4), 2, 2)
        post_pad = self.call("partdesign.pad", {"sketch": post, "length": 12})["name"]
        self.call("partdesign.move_tip", {"feature": pad})
        self.doc.getObject(post_pad).Length = 0  # an invalid feature after the tip, as a later edit can leave it
        self.doc.recompute()
        err = self.assertUnchangedError("partdesign.move_tip", {"feature": post_pad}, "execution_error")
        self.assertIn("partdesign.move_tip: gives no valid solid", err.message)
        self.assertTrue(self.doc.getObject(pad).Visibility)
        self.assertFalse(self.doc.getObject(post_pad).Visibility)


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

    def test_errors_name_the_callers_index_in_features(self):
        _, pad = self.box(self.body)
        sketch, _ = self.hole(self.body, (3, 3), 4)
        post = self.rect(self.body, (4, 4), 2, 2)
        post_pad = self.call("partdesign.pad", {"sketch": post, "length": 12})["name"]
        # Body order is sketch, post_pad; the caller lists post_pad first.
        params = {"features": [post_pad, sketch], "after": pad}
        err = self.assertUnchangedError("partdesign.move_feature", params, "invalid_params", "params.features[0]")
        self.assertIn(post, err.message)

    def test_features_move_to_the_start_after_origin(self):
        sketch, pad = self.box(self.body)
        post = self.rect(self.body, (4, 4), 2, 2)
        post_pad = self.call("partdesign.pad", {"sketch": post, "length": 12})["name"]
        result = self.call("partdesign.move_feature", {"features": [post, post_pad], "after": "Origin"})
        self.assertEqual(self.group(self.body), [post, post_pad, sketch, pad])
        self.assertEqual(result["tip"], pad)
        self.assertSolid(self.body)
        self.assertAlmostEqual(self.volume(self.body), 1008, places=3)

    def test_move_to_another_body_after_a_feature(self):
        sketch, pad = self.box(self.body)
        hole_sketch, pocket = self.hole(self.body, (3, 3), 4)
        other = self.call("partdesign.body", {})["name"]
        other_sketch, other_pad = self.box(other, x0=5)
        result = self.call("partdesign.move_feature", {"features": [other_pad], "body": self.body, "after": pad})
        self.assertEqual(result["moved"], [other_sketch, other_pad])
        self.assertEqual(self.group(self.body), [sketch, pad, other_sketch, other_pad, hole_sketch, pocket])
        self.assertEqual(result["tip"], pocket)
        self.assertEqual(self.group(other), [])
        self.assertSolid(self.body)
        self.assertAlmostEqual(self.volume(self.body), 1500 - 160, places=3)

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

    def test_offset_refuses_a_copy_it_cannot_move(self):
        self.box(self.body)
        sketch, pocket = self.hole(self.body, (1, 1), 2)
        other_sketch, other_pocket = self.hole(self.body, (6, 6), 2)
        params = {"features": [sketch, pocket, other_pocket], "offset": [0, 2, 0]}
        err = self.assertUnchangedError("partdesign.duplicate", params, "invalid_params", "params.offset")
        self.assertIn(other_pocket, err.message)
        self.assertIn("include %s in features" % other_sketch, err.message)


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

    def test_a_failing_profile_names_the_tool_and_changes_nothing(self):
        for tool, params in (
            ("partdesign.gear", {"teeth": 20, "module": 0, "height": 5}),
            ("partdesign.sprocket", {"teeth": 12, "pitch": 0, "roller_diameter": 5, "thickness": 3}),
        ):
            with self.subTest(tool=tool):
                err = self.assertUnchangedError(tool, params, "execution_error")
                self.assertTrue(err.message.startswith(tool + ": the tooth profile fails"), err.message)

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

    def test_chain_size_with_an_explicit_override(self):
        result = self.call("partdesign.sprocket", {"teeth": 20, "chain": "ANSI 40", "thickness": 5})
        self.assertEqual(result["chain"], "ANSI 40")
        self.assertAlmostEqual(result["pitch"], 0.5 * INCH, places=6)
        self.assertAlmostEqual(result["roller_diameter"], 0.312 * INCH, places=6)
        self.assertEqual(result["thickness"], 5)
        shape = self.assertSolid(self.body)
        self.assertAlmostEqual(shape.BoundBox.ZLength, 5, places=6)

    def test_chain_table_matches_freecads(self):
        import SprocketFeature

        table = SprocketFeature.Sprocket.SprocketReferenceRollerTable
        self.assertEqual(partdesign_body.CHAINS, {row[3]: tuple(row[:3]) for row in table.values()})
        self.assertEqual(list(partdesign_body.CHAINS), [row[3] for row in table.values()])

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


class FeatureImportTest(BodyToolsTestCase):
    MODULES = ("InvoluteGearFeature", "SprocketFeature")

    def test_without_the_gear_modules_only_gear_and_sprocket_fail(self):
        saved = {name: sys.modules.get(name) for name in self.MODULES}
        self.addCleanup(self._restore, saved)
        for name in self.MODULES:
            sys.modules[name] = None  # import raises ImportError
        importlib.reload(partdesign_body)
        self.reg = build_registry()
        for tool in ("partdesign.boolean", "partdesign.move_tip", "partdesign.gear", "partdesign.sprocket", "partdesign.pad"):
            self.assertIn(tool, self.reg.ids())
        _, pad = self.box(self.body)
        self.assertEqual(self.call("partdesign.move_tip", {"feature": pad})["tip"], pad)
        for tool, params, module in (
            ("partdesign.gear", {"teeth": 20, "module": 2, "height": 5}, "InvoluteGearFeature"),
            ("partdesign.sprocket", {"teeth": 20, "chain": "ANSI 40"}, "SprocketFeature"),
        ):
            with self.subTest(tool=tool):
                err = self.assertUnchangedError(tool, params, "execution_error")
                self.assertIn(tool, err.message)
                self.assertIn(module, err.message)

    def _restore(self, saved):
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        importlib.reload(partdesign_body)
