# SPDX-License-Identifier: LGPL-3.0-only
"""part.compound, part.explode, part.compound_filter, part.refine, part.reverse and part.copy (wave 3, T7)."""

import json

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase


class CompoundTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        for name, x in (("Box", 0), ("Box001", 20), ("Box002", 40)):
            self.doc.addObject("Part::Box", name).Placement.Base = App.Vector(x, 0, 0)  # 10 mm cubes on X
        self.doc.recompute()

    def made(self, tool, params):
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertTrue(self.shape(result["name"]).isValid())
        return result, self.shape(result["name"])

    def compound(self, names=("Box", "Box001", "Box002")):
        return self.call("part.compound", {"objects": list(names)})["name"]

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before))
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class CompoundTest(CompoundTestCase):
    def test_groups_objects_follows_them_and_hides_them(self):
        result, shape = self.made("part.compound", {"objects": ["Box", "Box001"]})
        self.assertEqual((shape.ShapeType, len(shape.Solids), result["shape"]["children"]), ("Compound", 2, 2))
        self.assertFalse(self.doc.getObject("Box").Visibility)
        self.call("object.set", {"object": "Box001", "property": "Height", "value": 30})
        self.assertAlmostEqual(self.shape(result["name"]).BoundBox.ZMax, 30, places=6)

    def test_errors(self):
        self.assertUnchanged("part.compound", {"objects": ["Box"]}, "invalid_params", "params.objects")
        self.assertUnchanged("part.compound", {"objects": ["Box", "Box"]}, "invalid_params", "params.objects[1]")
        self.assertUnchanged("part.compound", {"objects": ["Box", "Nope"]}, "bad_reference", "params.objects[1]")


class ExplodeTest(CompoundTestCase):
    def test_one_object_per_child_in_a_group(self):
        result = self.call("part.explode", {"object": self.compound()})
        self.assertEqual(len(result["pieces"]), 3)
        self.assertEqual(self.doc.getObject(result["group"]).TypeId, "App::DocumentObjectGroup")
        self.assertAlmostEqual(self.shape(result["pieces"][1]["name"]).BoundBox.XMin, 20, places=6)
        self.assertEqual(result["pieces"][2]["type"], "Solid")

    def test_a_shape_that_is_not_a_compound_is_an_error(self):
        self.assertUnchanged("part.explode", {"object": "Box"}, "invalid_params", "params.object", ("not a compound",))


class CompoundFilterTest(CompoundTestCase):
    def test_items_invert_collision_and_window(self):
        compound = self.compound()
        self.doc.getObject("Box002").Height = 5
        sphere = self.doc.addObject("Part::Sphere", "Sphere")
        sphere.Radius, sphere.Placement.Base = 2, App.Vector(25, 5, 5)
        self.doc.recompute()
        for params, xmin, solids in (
            ({"filter": "items", "items": [0, 2]}, 0, 2),
            ({"filter": "items", "items": [0], "invert": True}, 20, 2),
            ({"filter": "collision", "stencil": "Sphere"}, 20, 1),
            ({"filter": "volume", "window": [0, 60]}, 40, 1),
        ):
            with self.subTest(params=params):
                result, shape = self.made("part.compound_filter", dict({"object": compound}, **params))
                self.assertEqual((len(shape.Solids), result["shape"]["solids"]), (solids, solids))
                self.assertAlmostEqual(shape.BoundBox.XMin, xmin, places=6)

    def test_invalid_params_name_the_field(self):
        compound = self.compound()
        for params, path in (
            ({"filter": "items"}, "params.items"),
            ({"filter": "items", "items": [3]}, "params.items[0]"),
            ({"filter": "items", "items": [1, 1]}, "params.items[1]"),
            ({"filter": "items", "items": [0], "stencil": "Box"}, "params.stencil"),
            ({"filter": "collision"}, "params.stencil"),
            ({"filter": "volume", "items": [0]}, "params.items"),
            ({"filter": "area", "window": [50, 10]}, "params.window"),
            ({"filter": "length", "window": [0, 120]}, "params.window"),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("part.compound_filter", dict({"object": compound}, **params), "invalid_params", path)
        self.assertUnchanged("part.compound_filter", {"object": "Box", "filter": "items", "items": [0]},
                             "invalid_params", "params.object", ("not a compound",))  # fmt: skip

    def test_keeping_all_or_nothing_is_an_error(self):
        compound = self.compound()
        for params in ({"filter": "items", "items": [0, 1, 2]}, {"filter": "volume", "window": [0, 100]}):
            with self.subTest(params=params):
                self.assertUnchanged("part.compound_filter", dict({"object": compound}, **params), "execution_error",
                                     words=("every piece",))  # fmt: skip
        far = self.doc.addObject("Part::Sphere", "Far")
        far.Placement.Base = App.Vector(0, 100, 0)
        self.doc.recompute()
        self.assertUnchanged("part.compound_filter", {"object": compound, "filter": "collision", "stencil": "Far"},
                             "execution_error", words=("Nothing passes",))  # fmt: skip


class RefineReverseTest(CompoundTestCase):
    def fused(self):
        self.doc.getObject("Box001").Placement.Base = App.Vector(10, 0, 0)
        fusion = self.doc.addObject("Part::Fuse", "Fusion")
        fusion.Base, fusion.Tool, fusion.Refine = self.doc.getObject("Box"), self.doc.getObject("Box001"), False
        self.doc.recompute()
        return fusion.Name

    def test_refine_merges_coplanar_faces(self):
        result, shape = self.made("part.refine", {"object": self.fused()})
        self.assertEqual((len(shape.Faces), result["shape"]["faces"]), (6, 6))
        self.assertAlmostEqual(shape.Volume, 2000, places=6)
        self.assertFalse(self.doc.getObject("Fusion").Visibility)

    def test_refine_of_a_refined_shape_is_an_error(self):
        self.assertUnchanged("part.refine", {"object": "Box"}, "execution_error", words=("nothing to merge",))

    def test_reverse_flips_the_orientation(self):
        result, shape = self.made("part.reverse", {"object": "Box"})
        self.assertEqual((shape.Orientation, result["shape"]["orientation"]), ("Reversed", "Reversed"))
        self.assertAlmostEqual(shape.Volume, -1000, places=6)

    def test_object_inside_a_container_and_missing_object_are_errors(self):
        part = self.doc.addObject("App::Part", "Part")
        part.addObject(self.doc.getObject("Box"))
        self.doc.recompute()
        self.assertUnchanged("part.refine", {"object": "Box"}, "invalid_params", "params.object", ("part.copy",))
        self.assertUnchanged("part.reverse", {"object": "Nope"}, "bad_reference", "params.object")


class CopyTest(CompoundTestCase):
    def nested(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(0, 0, 100)
        part.addObject(self.doc.getObject("Box001"))
        self.doc.recompute()

    def test_simple_transformed_and_element_copies(self):
        self.nested()
        for params, kind, zmin, xmin in (
            ({"object": "Box"}, "Solid", 0, 0),
            ({"object": "Part"}, "Compound", 100, 20),
            ({"mode": "transformed"}, "Solid", 100, 20),
            ({"mode": "element", "sub": "Face6"}, "Face", 110, 20),
            ({"object": "Box", "mode": "element", "sub": "Face6"}, "Face", 10, 0),
        ):
            with self.subTest(params=params):
                result, shape = self.made("part.copy", dict({"object": "Box001"}, **params))
                self.assertEqual((shape.ShapeType, result["shape"]["type"]), (kind, kind))
                self.assertEqual(self.doc.getObject(result["name"]).TypeId, "Part::Feature")
                self.assertAlmostEqual(shape.BoundBox.ZMin, zmin, places=6)
                self.assertAlmostEqual(shape.BoundBox.XMin, xmin, places=6)
        self.call("object.set", {"object": "Box", "property": "Height", "value": 30})
        self.assertAlmostEqual(self.shape(result["name"]).BoundBox.ZMax, 10, places=6)  # a copy does not follow

    def test_a_simple_copy_inside_a_container_is_refused(self):
        self.nested()  # 26.3: probe, a simple copy of a box in a Part at z = 100 landed at z = 0
        for params in ({}, {"mode": "simple"}):
            with self.subTest(params=params):
                self.assertUnchanged("part.copy", dict({"object": "Box001"}, **params), "invalid_params",
                                     "params.object", ("'Box001' is inside 'Part'", "give 'Part' itself",
                                                       "use mode transformed"))  # fmt: skip

    def test_errors_name_the_field(self):
        self.assertUnchanged("part.copy", {"object": "Box", "mode": "element"}, "invalid_params", "params.sub")
        self.assertUnchanged("part.copy", {"object": "Box", "sub": "Face1"}, "invalid_params", "params.sub")
        self.assertUnchanged("part.copy", {"object": "Box", "mode": "element", "sub": "Face9"}, "bad_reference", "params.sub")
        group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.assertUnchanged("part.copy", {"object": group.Name}, "bad_reference", "params.object")


class VisibilityTest(CompoundTestCase):
    """As the Part GUI commands: Part_Compound (its view provider), Part_ExplodeCompound, Part_CompoundFilter and
    Part_RefineShape hide their inputs; Part_ReverseShape and the copy commands leave them shown."""

    def test_compound_explode_filter_and_refine_hide_their_inputs(self):
        compound = self.compound(("Box", "Box001"))
        self.assertEqual([self.doc.getObject(n).Visibility for n in ("Box", "Box001", "Box002")], [False, False, True])
        sphere = self.doc.addObject("Part::Sphere", "Sphere")
        sphere.Radius, sphere.Placement.Base = 2, App.Vector(25, 5, 5)
        self.doc.recompute()
        self.call("part.compound_filter", {"object": compound, "filter": "collision", "stencil": "Sphere"})
        self.assertEqual((self.doc.getObject(compound).Visibility, sphere.Visibility), (False, False))
        self.doc.getObject(compound).Visibility = True
        self.call("part.explode", {"object": compound})
        self.assertFalse(self.doc.getObject(compound).Visibility)
        fusion = self.doc.addObject("Part::Fuse", "Fusion")
        fusion.Base, fusion.Tool, fusion.Refine = self.doc.getObject("Box001"), self.doc.getObject("Box002"), False
        self.doc.getObject("Box002").Placement.Base = App.Vector(30, 0, 0)
        self.doc.recompute()
        self.call("part.refine", {"object": "Fusion"})
        self.assertFalse(fusion.Visibility)

    def test_reverse_and_copy_leave_the_source_shown(self):
        self.call("part.reverse", {"object": "Box"})
        for mode in ("simple", "transformed"):
            self.call("part.copy", {"object": "Box001", "mode": mode})
        self.call("part.copy", {"object": "Box002", "mode": "element", "sub": "Face6"})
        self.assertEqual([self.doc.getObject(n).Visibility for n in ("Box", "Box001", "Box002")], [True] * 3)

    def test_a_failed_call_leaves_the_inputs_shown(self):
        compound = self.compound(("Box", "Box001"))
        self.doc.getObject(compound).Visibility = True
        far = self.doc.addObject("Part::Sphere", "Far")
        far.Placement.Base = App.Vector(0, 100, 0)
        self.doc.recompute()
        self.assertUnchanged("part.compound_filter", {"object": compound, "filter": "collision", "stencil": "Far"},
                             "execution_error")  # fmt: skip
        self.assertEqual((self.doc.getObject(compound).Visibility, far.Visibility), (True, True))
        self.assertUnchanged("part.refine", {"object": "Box002"}, "execution_error")
        self.assertTrue(self.doc.getObject("Box002").Visibility)


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("part.compound", "part compound group shapes"),
            ("part.explode", "explode compound pieces"),
            ("part.compound_filter", "compound filter stencil"),
            ("part.refine", "part refine shape coplanar"),
            ("part.reverse", "reverse shape orientation"),
            ("part.copy", "simple copy transformed element"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
