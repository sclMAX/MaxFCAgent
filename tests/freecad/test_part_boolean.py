# SPDX-License-Identifier: LGPL-3.0-only
"""part.boolean, part.split and part.join (wave 3, T3, S3)."""

import json

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase


class BooleanTestCase(DocTestCase):
    """Box and Box001 (shifted 5 in x) overlap by 500 mm³; Box002 is far away; Box003 lies inside Box; Box004 is
    shifted (3, 3) and overlaps both. All are cubes of 10 mm except Box003 (3 mm)."""

    def setUp(self):
        super().setUp()
        for x, y, z, size in ((0, 0, 0, 10), (5, 0, 0, 10), (50, 0, 0, 10), (2, 2, 2, 3), (3, 3, 0, 10)):
            box = self.doc.addObject("Part::Box", "Box")
            box.Length = box.Width = box.Height = size
            box.Placement.Base = App.Vector(x, y, z)
        self.doc.recompute()

    def checked(self, tool, params, volume, solids=1):
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        shape = self.shape(result["name"])
        self.assertTrue(shape.isValid())
        self.assertAlmostEqual(shape.Volume, volume, places=6)
        self.assertEqual(len(shape.Solids), solids)
        self.assertEqual(result["shape"]["solids"], solids)
        self.assertEqual(result["inputs"], params["objects"])
        for name in params["objects"]:
            self.assertFalse(self.doc.getObject(name).Visibility)
        return result

    def assertUnchangedError(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.snapshot(), before)
        if path is not None:
            self.assertEqual(err.details["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class BooleanTest(BooleanTestCase):
    def test_cut_fuse_common_of_two(self):
        for operation, volume, kind in (("cut", 500, "Part::Cut"), ("fuse", 1500, "Part::Fuse"), ("common", 500, "Part::Common")):
            result = self.checked("part.boolean", {"operation": operation, "objects": ["Box", "Box001"]}, volume)
            self.assertEqual(result["type"], kind)

    def test_fuse_and_common_of_three_use_the_multi_features(self):
        objects = ["Box", "Box001", "Box004"]  # Box004 adds the strip y 10..13, x 3..13 to the 15 x 10 union
        fused = self.checked("part.boolean", {"operation": "fuse", "objects": objects}, (150 + 30) * 10)
        self.assertEqual(fused["type"], "Part::MultiFuse")
        common = self.checked("part.boolean", {"operation": "common", "objects": objects}, 5 * 7 * 10)
        self.assertEqual(common["type"], "Part::MultiCommon")

    def test_refine_is_set_on_the_feature(self):
        result = self.call("part.boolean", {"operation": "fuse", "objects": ["Box", "Box001"], "refine": False})
        self.assertFalse(self.doc.getObject(result["name"]).Refine)
        self.assertGreater(len(self.shape(result["name"]).Faces), 6)

    def test_section_gives_the_intersection_edges(self):
        result = self.call("part.boolean", {"operation": "section", "objects": ["Box", "Box001"]})
        self.assertEqual(result["type"], "Part::Section")
        self.assertGreater(result["shape"]["edges"], 0)

    def test_no_op_and_empty_results_are_errors(self):
        cases = [
            ("cut", ["Box", "Box002"], "unchanged"),
            ("fuse", ["Box", "Box002"], "touch"),
            ("fuse", ["Box", "Box003"], "unchanged"),
            ("common", ["Box", "Box002"], "empty"),
            ("section", ["Box", "Box002"], "empty"),
        ]
        for operation, objects, word in cases:
            with self.subTest(operation=operation, objects=objects):
                self.assertUnchangedError("part.boolean", {"operation": operation, "objects": objects}, "execution_error", words=[word])

    def test_invalid_objects_name_the_field(self):
        self.assertUnchangedError("part.boolean", {"operation": "cut", "objects": ["Box", "Box001", "Box004"]},
                                  "invalid_params", "params.objects", ["exactly 2"])
        for tool, operation in (("part.boolean", "common"), ("part.split", "slice"), ("part.join", "connect")):
            self.assertUnchangedError(tool, {"operation": operation, "objects": ["Box"]},
                                      "invalid_params", "params.objects", ["at least 2"])
        self.assertUnchangedError("part.boolean", {"operation": "fuse", "objects": ["Box", "Box"]},
                                  "invalid_params", "params.objects[1]", ["twice"])
        self.assertUnchangedError("part.boolean", {"operation": "fuse", "objects": ["Box", "Nope"]}, "bad_reference", "params.objects[1]")
        self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.assertUnchangedError("part.boolean", {"operation": "fuse", "objects": ["Box", "Group"]},
                                  "invalid_params", "params.objects[1]", ["shape"])


class SplitTest(BooleanTestCase):
    def test_fragments_xor_and_slice(self):
        self.checked("part.split", {"operation": "fragments", "objects": ["Box", "Box001"]}, 1500, solids=3)
        self.checked("part.split", {"operation": "xor", "objects": ["Box", "Box001"]}, 1000, solids=2)
        result = self.checked("part.split", {"operation": "slice", "objects": ["Box", "Box001"]}, 1000, solids=2)
        self.assertEqual(self.doc.getObject(result["name"]).Mode, "Split")

    def test_slice_apart_makes_one_object_per_piece(self):
        result = self.checked("part.split", {"operation": "slice_apart", "objects": ["Box", "Box001"]}, 1000, solids=2)
        self.assertEqual(len(result["pieces"]), 2)
        for name in result["pieces"]:
            self.assertAlmostEqual(self.shape(name).Volume, 500, places=6)
        self.assertIn(result["pieces"][0], [o.Name for o in self.doc.getObject(result["group"]).Group])

    def test_no_op_and_bad_mode_are_errors(self):
        for operation in ("fragments", "xor", "slice", "slice_apart"):
            with self.subTest(operation=operation):
                self.assertUnchangedError("part.split", {"operation": operation, "objects": ["Box", "Box002"]}, "execution_error")
        self.assertUnchangedError("part.split", {"operation": "xor", "objects": ["Box", "Box001"], "mode": "split"},
                                  "invalid_params", "params.mode")


class JoinTest(BooleanTestCase):
    def test_connect_embed_cutout(self):
        self.checked("part.join", {"operation": "connect", "objects": ["Box", "Box001"]}, 1500)
        self.checked("part.join", {"operation": "embed", "objects": ["Box", "Box001"]}, 1500)
        self.checked("part.join", {"operation": "cutout", "objects": ["Box", "Box001"]}, 500)

    def test_no_op_and_wrong_count_are_errors(self):
        for operation in ("connect", "embed", "cutout"):
            with self.subTest(operation=operation):
                self.assertUnchangedError("part.join", {"operation": operation, "objects": ["Box", "Box002"]}, "execution_error")
        self.assertUnchangedError("part.join", {"operation": "embed", "objects": ["Box", "Box001", "Box004"]},
                                  "invalid_params", "params.objects", ["exactly 2"])


class ContainerTest(BooleanTestCase):
    """26.3: the shape of a feature inside a Body or App::Part is local to it, so a root boolean of it would lose
    the container placement (probe: a box in a Body at z = 50 was cut at z = 0..10)."""

    def test_a_feature_inside_a_body_is_refused_and_the_body_itself_works(self):
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.addObject(self.doc.addObject("PartDesign::AdditiveBox", "Inner"))  # 10 mm cube
        body.Placement.Base = App.Vector(0, 0, 50)
        self.doc.getObject("Box001").Placement.Base = App.Vector(5, 0, 50)
        self.doc.recompute()
        for tool, operation in (("part.boolean", "cut"), ("part.split", "slice"), ("part.join", "cutout")):
            with self.subTest(tool=tool):
                self.assertUnchangedError(tool, {"operation": operation, "objects": ["Box001", "Inner"]},
                                          "invalid_params", "params.objects[1]",
                                          ["'Inner' is inside 'Body'", "give 'Body' itself", "part.copy with mode transformed"])
        result = self.checked("part.boolean", {"operation": "cut", "objects": ["Body", "Box001"]}, 500)
        self.assertAlmostEqual(self.shape(result["name"]).BoundBox.ZMin, 50, places=6)


class CatalogTest(BooleanTestCase):
    def test_each_tool_has_doc_schema_and_a_working_example(self):
        for tool in ("part.boolean", "part.split", "part.join"):
            with self.subTest(tool=tool):
                found = [t for t in self.reg.find(tool, 50) if t["id"] == tool][0]
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
                self.assertEqual(self.call(tool, example)["verification"]["recompute"], "ok")
