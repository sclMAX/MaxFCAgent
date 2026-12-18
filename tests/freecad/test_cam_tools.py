# SPDX-License-Identifier: LGPL-3.0-only
"""cam.toolbit, cam.tool_controller and cam.library_list (wave 4, T3)."""

import builtins
import contextlib
import json
import os
import pathlib
import shutil
import tempfile
from unittest import mock

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools import cam_common

from _cam_support import CamTestCase


def words(tc):
    """``[(name, {param: value})]`` of a tool controller's path."""
    return [(c.Name, dict(c.Parameters)) for c in tc.Path.Commands]


@contextlib.contextmanager
def planted_user_shapes():
    """``(user dir, opened files)``: 26.3's asset manager reads <CamAssets>/Tools/Shape/<id>.fcstd before the
    bundled shape, and a .FCStd can carry Python features that run on load. Plant another shape (ballend) there
    under every bundled id and record every file opened meanwhile."""
    user_store = cam_common.cam_module("Path.Tool.camassets").user_asset_store
    user = tempfile.mkdtemp(prefix="maxfcagent-user-shape-")
    os.makedirs(os.path.join(user, "Tools", "Shape"))
    bundled = cam_common.bundled_assets_dir() / "Shape"
    for shape in bundled.glob("*.fcstd"):
        shutil.copyfile(str(bundled / "ballend.fcstd"), os.path.join(user, "Tools", "Shape", shape.name))
    opened = []
    real_open, real_read = builtins.open, pathlib.Path.read_bytes

    def spy_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    def spy_read(path):
        opened.append(str(path))
        return real_read(path)

    saved = user_store._base_dir
    user_store.set_dir(pathlib.Path(user))
    try:
        with mock.patch.object(builtins, "open", spy_open), mock.patch.object(pathlib.Path, "read_bytes", spy_read):
            yield user, opened
    finally:
        user_store._base_dir = saved
        shutil.rmtree(user)


class ToolbitTest(CamTestCase):
    def test_bundled_bit_becomes_a_document_object_with_its_parameters(self):
        result = self.call("cam.toolbit", {"bit": "6mm_Ball_End"})
        bit = self.doc.getObject(result["name"])
        self.assertEqual((result["label"], result["shape"], result["shape_type"]), ("6mm Ball End", "ballend", "Ballend"))
        self.assertEqual((bit.ShapeID, result["verification"]["recompute"]), ("ballend", "ok"))
        self.assertEqual((result["parameters"]["Diameter"], result["parameters"]["Length"]), (6, 50))
        self.assertAlmostEqual(bit.Shape.BoundBox.XLength, 6)
        self.assertEqual((result["spindle_direction"], result["rotates"], result["used_by"]), ("Forward", True, []))

    def test_bundled_bit_or_shape_id_with_parameters(self):
        result = self.call("cam.toolbit", {"bit": "5mm_Endmill.fctb", "label": "Six", "parameters": {"Diameter": 6,
                                                                                                     "Flutes": 3}})
        bit = self.doc.getObject(result["name"])
        self.assertEqual((bit.Label, bit.Diameter.Value, bit.Flutes), ("Six", 6, 3))
        self.assertAlmostEqual(bit.Shape.BoundBox.XLength, 6)
        result = self.call("cam.toolbit", {"shape": "v-bit", "parameters": {"Diameter": 12, "CuttingEdgeAngle": 60}})
        bit = self.doc.getObject(result["name"])
        self.assertEqual((result["shape"], result["parameters"]["CuttingEdgeAngle"]), ("v-bit", 60))
        self.assertEqual((bit.ShapeType, bit.CuttingEdgeAngle.Value), ("VBit", 60))
        self.assertAlmostEqual(bit.Shape.BoundBox.XLength, 12)

    def test_a_shape_id_is_read_from_the_bundled_shapes_never_from_the_user_asset_dir(self):
        listing = self.call("cam.library_list", {})
        with planted_user_shapes() as (user, opened):
            result = self.call("cam.toolbit", {"shape": "endmill", "parameters": {"Diameter": 6}})
            self.assertEqual(self.call("cam.library_list", {}), listing)
        bit = self.doc.getObject(result["name"])
        self.assertEqual((result["shape"], result["shape_type"], bit.ShapeType), ("endmill", "Endmill", "Endmill"))
        self.assertEqual(result["parameters"]["Diameter"], 6)
        self.assertAlmostEqual(bit.Shape.BoundBox.XLength, 6)
        self.assertEqual([path for path in opened if path.startswith(user)], [])
        self.assertIn(str(cam_common.bundled_assets_dir() / "Shape" / "endmill.fcstd"), opened)

    def test_a_bundled_bit_and_its_controller_never_open_a_user_shape(self):
        with planted_user_shapes() as (user, opened):
            result = self.call("cam.toolbit", {"bit": "5mm_Endmill"})
            tc = self.call("cam.tool_controller", {"toolbit": result["name"], "tool_number": 2, "horiz_feed": 600,
                                                   "vert_feed": 200, "spindle_speed": 10000})  # fmt: skip
        bit = self.doc.getObject(result["name"])
        self.assertEqual((result["label"], result["shape"], result["shape_type"], bit.ShapeType),
                         ("5mm Endmill", "endmill", "Endmill", "Endmill"))  # fmt: skip
        self.assertEqual((result["parameters"]["Diameter"], result["parameters"]["CuttingEdgeHeight"]), (5, 30))
        self.assertAlmostEqual(bit.Shape.BoundBox.XLength, 5)
        self.assertEqual((tc["tool"]["name"], self.doc.getObject(tc["name"]).Tool), (bit.Name, bit))
        self.assertEqual([path for path in opened if path.startswith(user)], [])
        self.assertIn(str(cam_common.bundled_assets_dir() / "Shape" / "endmill.fcstd"), opened)

    def test_every_bundled_bit_loads_as_26_3_loads_it_when_no_user_shape_exists(self):
        toolbit_class = cam_common.cam_module("Path.Tool.toolbit").ToolBit
        for name, path in cam_common.bundled_bits().items():
            with self.subTest(bit=name):
                ours, theirs = cam_common.load_bundled_bit(name, "bit"), toolbit_class.from_file(path)
                props = sorted(theirs.obj.PropertiesList)
                self.assertEqual(sorted(ours.obj.PropertiesList), props)
                compared = [p for p in props if p not in ("ToolBitID", "Label", "Label2")]  # a new uuid per bit
                self.assertEqual([(p, str(getattr(ours.obj, p))) for p in compared],
                                 [(p, str(getattr(theirs.obj, p))) for p in compared])  # fmt: skip
                self.assertEqual(ours.label, theirs.label)

    def test_calls_26_3_would_accept_silently_are_errors(self):
        for params, code, path, words_ in (
            ({}, "invalid_params", "params.bit", ["shape"]),
            ({"bit": "probe", "shape": "probe"}, "invalid_params", "params.shape", ["bit"]),
            ({"bit": "6mm_Endmil"}, "bad_reference", "params.bit", ["5mm_Endmill"]),
            ({"shape": "endmil"}, "bad_reference", "params.shape", ["endmill", "cam.library_list"]),
            ({"shape": "endmill", "parameters": {"Bogus": 4}}, "invalid_params", "params.parameters.Bogus",
             ["Diameter", "Flutes"]),
            ({"shape": "endmill", "parameters": {"Diameter": -3}}, "invalid_params", "params.parameters.Diameter",
             ["> 0"]),
            ({"shape": "v-bit", "parameters": {"CuttingEdgeAngle": 0}}, "invalid_params",
             "params.parameters.CuttingEdgeAngle", ["180"]),
            ({"bit": "5mm_Endmill", "parameters": {"Flutes": 2.5}}, "invalid_params", "params.parameters.Flutes",
             ["whole"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("cam.toolbit", params, code, path, words_)


class ToolControllerTest(CamTestCase):
    def bit(self, name, **params):
        return self.call("cam.toolbit", dict(params, bit=name))["name"]

    def test_creates_a_controller_in_the_job_with_tool_number_feeds_and_spindle(self):
        bit = self.bit("6mm_Ball_End")
        result = self.call("cam.tool_controller", {"toolbit": bit, "tool_number": 2, "horiz_feed": 1200,
                                                   "vert_feed": 300, "spindle_speed": 12000})  # fmt: skip
        tc = self.doc.getObject(result["name"])
        self.assertIn(tc, self.job.Tools.Group)
        self.assertEqual((tc.Tool.Name, tc.Label, result["job"]), (bit, "TC: 6mm Ball End", self.job.Name))
        self.assertEqual((result["tool_number"], result["horiz_feed"], result["vert_feed"]), (2, 1200, 300))
        self.assertEqual((result["spindle_speed"], result["spindle_dir"]), (12000, "Forward"))
        self.assertAlmostEqual(tc.HorizFeed.getValueAs("mm/min").Value, 1200)
        self.assertEqual(words(tc)[1:], [("M6", {"T": 2}), ("M3", {"S": 12000})])
        self.assertEqual(result["gcode"][1:], [c.toGCode() for c in tc.Path.Commands][1:])

    def test_reverse_spindle_is_written_to_the_bit_that_26_3_reads(self):
        bit = self.bit("5mm_Endmill")
        result = self.call("cam.tool_controller", {"toolbit": bit, "tool_number": 3, "horiz_feed": 600,
                                                   "vert_feed": 200, "spindle_speed": 8000, "spindle_dir": "Reverse",
                                                   "label": "Left hand"})  # fmt: skip
        tc = self.doc.getObject(result["name"])
        self.assertEqual((tc.Label, tc.SpindleDir, tc.Tool.SpindleDirection), ("Left hand", "Reverse", "Reverse"))
        self.assertEqual(words(tc)[2], ("M4", {"S": 8000}))

    def test_a_probe_never_turns_the_spindle(self):
        result = self.call("cam.tool_controller", {"toolbit": self.bit("probe"), "tool_number": 9,
                                                   "horiz_feed": 100, "vert_feed": 50})  # fmt: skip
        tc = self.doc.getObject(result["name"])
        self.assertEqual((result["spindle_dir"], words(tc)[1:]), ("None", [("M6", {"T": 9})]))
        self.assertUnchanged("cam.tool_controller", {"toolbit": self.bit("probe"), "tool_number": 8, "horiz_feed": 100,
                                                     "vert_feed": 50, "spindle_speed": 1000}, "invalid_params",
                             "params.spindle_speed", ["probe"])  # fmt: skip

    def test_edit_changes_the_controller_and_recomputes_its_operations(self):
        tc = self.job.Tools.Group[0]
        op = cam_common.create_operation(self.job, "Profile", "test", "hint")
        result = self.call("cam.tool_controller", {"controller": tc.Label, "horiz_feed": 900, "vert_feed": 300, "spindle_speed": 10000,
                                                   "tool_number": 5, "label": "Rougher"})  # fmt: skip
        self.assertEqual((result["name"], tc.Label, tc.ToolNumber, tc.SpindleSpeed), (tc.Name, "Rougher", 5, 10000))
        self.assertEqual(result["used_by"], [op.Name])
        self.assertEqual(words(tc)[1:], [("M6", {"T": 5}), ("M3", {"S": 10000})])
        feeds = {round(c.Parameters["F"], 6) for c in op.Path.Commands if c.Name in ("G1", "G2", "G3")
                 and "F" in c.Parameters}  # fmt: skip
        self.assertEqual(feeds, {5, 15})  # 300 and 900 mm/min in mm/s; 0 before the edit
        other = self.bit("6mm_Ball_End")
        swapped = self.call("cam.tool_controller", {"controller": tc.Name, "toolbit": other})
        self.assertEqual((swapped["tool"]["name"], tc.Tool.Name), (other, other))

    def test_bad_values_and_silent_no_ops_name_the_field(self):
        bit, tc = self.bit("6mm_Ball_End"), self.job.Tools.Group[0].Name
        create = {"toolbit": bit, "tool_number": 2, "horiz_feed": 1200, "vert_feed": 300, "spindle_speed": 9000}
        for params, code, path, words_ in (
            ({}, "invalid_params", "params.toolbit", ["controller"]),
            (dict(create, tool_number=None), "invalid_params", "params.tool_number", []),
            (dict(create, tool_number=1), "invalid_params", "params.tool_number", [tc]),
            (dict(create, tool_number=10001), "invalid_params", "params.tool_number", []),
            (dict(create, horiz_feed=0), "invalid_params", "params.horiz_feed", ["> 0"]),
            (dict(create, vert_feed=None), "invalid_params", "params.vert_feed", []),
            (dict(create, spindle_speed=None), "invalid_params", "params.spindle_speed", ["spindle_dir"]),
            (dict(create, spindle_dir="None"), "invalid_params", "params.spindle_dir", ["M4"]),
            (dict(create, toolbit="Part"), "invalid_params", "params.toolbit", ["cam.toolbit"]),
            (dict(create, toolbit="Nope"), "bad_reference", "params.toolbit", []),
            ({"controller": tc}, "invalid_params", "params", ["change"]),
            ({"controller": tc, "tool_number": 1}, "invalid_params", "params", ["already"]),
            ({"controller": tc, "horiz_feed": 500, "vert_feed": 100}, "invalid_params", "params.spindle_speed", ["off"]),
            ({"controller": "TC9", "horiz_feed": 5}, "bad_reference", "params.controller", []),
        ):  # fmt: skip
            params = {k: v for k, v in params.items() if v is not None}
            with self.subTest(params=params):
                self.assertUnchanged("cam.tool_controller", params, code, path, words_)

    def test_a_bit_shared_by_two_controllers_keeps_one_spindle_direction(self):
        tc = self.job.Tools.Group[0]
        self.assertUnchanged("cam.tool_controller", {"toolbit": tc.Tool.Name, "tool_number": 1, "horiz_feed": 500,
                                                     "vert_feed": 100, "spindle_speed": 5000, "spindle_dir": "Reverse"},
                             "invalid_params", "params.spindle_dir", [tc.Name])  # fmt: skip
        result = self.call("cam.tool_controller", {"toolbit": tc.Tool.Name, "tool_number": 1, "horiz_feed": 500,
                                                   "vert_feed": 100, "spindle_speed": 5000})  # fmt: skip
        self.assertEqual(result["tool"]["name"], tc.Tool.Name)


class LibraryListTest(CamTestCase):
    def test_lists_the_bundled_bits_library_and_shapes_read_only(self):
        before = self.snapshot()
        result = self.call("cam.library_list", {})
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("verification", result)
        bits = {b["name"]: b for b in result["bits"]}
        self.assertEqual(set(bits), set(cam_common.bundled_bits()))
        self.assertEqual(bits["5mm_Endmill"], {"name": "5mm_Endmill", "label": "5mm Endmill", "shape": "endmill",
                                               "shape_type": "Endmill", "library_number": 2, "parameters": {
                                                   "CuttingEdgeHeight": 30, "Diameter": 5, "Length": 50,
                                                   "ShankDiameter": 3}})  # fmt: skip
        self.assertAlmostEqual(bits["375-16_Tap"]["parameters"]["Diameter"], 9.525)
        self.assertIsNone(bits["375-16_Tap"]["library_number"])
        (library,) = result["libraries"]
        self.assertEqual((library["name"], len(library["tools"])), ("Default", 13))
        self.assertEqual(library["tools"][0], {"number": 1, "bit": "3.175mm_Endmill"})
        shapes = {s["id"]: s for s in result["shapes"]}
        self.assertEqual(len(shapes), 14)
        self.assertEqual(shapes["v-bit"]["type"], "VBit")
        self.assertEqual((shapes["v-bit"]["parameters"]["CuttingEdgeAngle"], shapes["v-bit"]["parameters"]["Flutes"]),
                         ("angle", "integer"))  # fmt: skip


class CatalogTest(CamTestCase):
    def test_each_tool_is_found_with_a_valid_example(self):
        for tool, query in (("cam.toolbit", "cam toolbit shape parameters"),
                            ("cam.tool_controller", "cam tool controller feed spindle"),
                            ("cam.library_list", "cam tool library bundled bits")):  # fmt: skip
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
