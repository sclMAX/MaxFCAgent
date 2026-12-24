# SPDX-License-Identifier: LGPL-3.0-only
"""cam.drilling, cam.tapping, cam.thread_milling, cam.engrave, cam.vcarve, cam.deburr, cam.probe (wave 4, T5)."""

import json

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import EXECUTION_ERROR, ToolError
from freecad.maxfcagent.tools import cam_common, cam_ops_holes

from _cam_support import CamTestCase


class HoleOpsTestCase(CamTestCase):
    def add_tc(self, bit, spindle=None):
        """A tool controller with the bundled bit ``bit`` added to the Job (test setup, outside the tools)."""
        tool = cam_common.load_bundled_bit(bit, "bit")
        with cam_common.active(self.doc):
            obj = tool.attach_to_doc(doc=self.doc)
            tc = cam_common.cam_module("Path.Tool.Controller").Create("TC: " + bit, tool=obj,
                                                                      toolNumber=len(self.job.Tools.Group) + 1)  # fmt: skip
        if spindle is not None:
            tc.SpindleSpeed = spindle
        self.job.Proxy.addToolController(tc)
        self.doc.recompute()
        return tc.Name

    def hole(self):
        return [{"object": "Part", "sub": self.hole_wall()}]

    def top_hole_edge(self):
        for index, edge in enumerate(self.shape(self.model).Edges, 1):
            if edge.Curve.__class__.__name__ == "Circle" and abs(edge.Vertexes[0].Point.z - 10) < 1e-6:
                return "Edge%d" % index
        self.fail("no circular edge at z 10")

    def gcode(self, result):
        op = self.doc.getObject(result["name"])
        self.assertIn(op, self.job.Operations.Group)
        self.assertEqual(result["path"], cam_common.path_info(op))
        return [c.toGCode() for c in op.Path.Commands]

    def cycles(self, result, name):
        return [line for line in self.gcode(result) if line.split(" ", 1)[0] == name]


class DrillingTest(HoleOpsTestCase):
    def test_hole_wall_gives_canned_cycles_at_the_hole_down_to_its_bottom(self):
        drill = self.add_tc("5mm_Drill")
        result = self.call("cam.drilling", {"holes": self.hole(), "tool_controller": drill, "label": "Holes"})
        op = self.doc.getObject(result["name"])
        self.assertEqual((op.Label, result["tool_controller"], result["type"]), ("Holes", drill, "Drilling"))
        self.assertEqual(op.Base[0][0], self.job.Model.Group[0])
        self.assertEqual(result["verification"]["recompute"], "ok")
        (g81,) = self.cycles(result, "G81")
        self.assertTrue(all(word in g81 for word in ("X15.000000", "Y25.000000", "Z0.000000")), g81)
        for params, code, word in (({"peck_depth": 2}, "G83", "Q2.000000"), ({"peck_depth": 1, "chip_break": True},
                                   "G73", "Q1.000000"), ({"dwell_time": 0.5}, "G82", "P0.500000"),
                                   ({"extra_offset": "Tool Tip"}, "G81", "Z-")):  # fmt: skip
            with self.subTest(params=params):
                result = self.call("cam.drilling", dict(params, holes=self.hole(), tool_controller=drill))
                (line,) = self.cycles(result, code)
                self.assertIn(word, line)

    def test_wrong_bits_and_geometry_that_26_3_drills_silently_are_refused(self):
        tap, probe = self.add_tc("M8x1.25_Tap"), self.add_tc("probe")
        top = {"object": "Part", "sub": self.face((0, 0, 1), 10)}
        edge = {"object": "Part", "sub": self.top_hole_edge()}
        for params, code, path, words in (
            ({"holes": self.hole(), "tool_controller": tap}, "invalid_params", "params.tool_controller",
             ["tap", "cam.tapping", "drill"]),
            ({"holes": self.hole(), "tool_controller": probe}, "invalid_params", "params.tool_controller", ["probe"]),
            ({"holes": [top]}, "invalid_params", "params.holes[0].sub", ["cylindrical"]),
            ({"holes": [edge]}, "invalid_params", "params.holes[0].sub", ["cylindrical"]),
            ({"holes": [{"object": "Part", "sub": "Face99"}]}, "bad_reference", "params.holes[0].sub", []),
            ({"holes": []}, "invalid_params", "params.holes", []),
            ({"holes": self.hole(), "chip_break": True}, "invalid_params", "params.chip_break", ["peck_depth"]),
            ({"holes": self.hole(), "peck_depth": 0}, "invalid_params", "params.peck_depth", ["> 0"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("cam.drilling", params, code, path, words)

    def test_a_failure_after_the_operation_exists_rolls_it_back(self):
        def failing(params):
            cam_ops_holes.drilling(params)
            raise ToolError(EXECUTION_ERROR, "late failure")

        self.reg.register("test.cam_drill_then_fail", "test only", {"type": "object"}, failing, mutating=True)
        self.assertUnchanged("test.cam_drill_then_fail", {"holes": self.hole()}, EXECUTION_ERROR)


class TappingTest(HoleOpsTestCase):
    def test_tap_with_spindle_speed_gives_g84_at_the_tap_pitch(self):
        tap = self.add_tc("M8x1.25_Tap", spindle=500)
        (g84,) = self.cycles(self.call("cam.tapping", {"holes": self.hole(), "tool_controller": tap}), "G84")
        self.assertTrue(all(word in g84 for word in ("F1.250000", "S500.000000", "Z0.000000")), g84)
        result = self.call("cam.tapping", {"holes": self.hole(), "tool_controller": tap, "return_level": "G99",
                                           "dwell_time": 1})  # fmt: skip
        self.assertIn("P1.000000", self.cycles(result, "G84")[0])
        self.assertTrue(any(line.startswith("G99") for line in self.gcode(result)))

    def test_a_bit_without_pitch_or_a_stopped_spindle_is_refused(self):
        drill, tap = self.add_tc("5mm_Drill", spindle=500), self.add_tc("M8x1.25_Tap")
        for tc, words in ((drill, ["drill", "tap"]), (tap, ["spindle", "cam.tool_controller"])):
            with self.subTest(tc=tc):
                self.assertUnchanged("cam.tapping", {"holes": self.hole(), "tool_controller": tc}, "invalid_params",
                                     "params.tool_controller", words)  # fmt: skip


class ThreadMillingTest(HoleOpsTestCase):
    def test_internal_thread_helixes_in_the_hole(self):
        cutter = self.add_tc("5mm-thread-cutter")
        thread = {"holes": self.hole(), "tool_controller": cutter, "major_diameter": 12, "minor_diameter": 10.2,
                  "pitch": 1.5}  # fmt: skip
        climb = self.call("cam.thread_milling", thread)
        self.assertGreater(len(self.cycles(climb, "G3")), 4)
        self.assertEqual(self.cycles(climb, "G2"), [])
        conventional = self.call("cam.thread_milling", dict(thread, passes=2, orientation="LeftHand",
                                                            direction="Conventional"))  # fmt: skip
        self.assertGreater(len(self.cycles(conventional, "G2")), len(self.cycles(climb, "G3")))
        self.assertEqual(self.doc.getObject(conventional["name"]).ThreadType, "CustomInternal")

    def test_wrong_bit_and_impossible_threads_are_refused(self):
        cutter = self.add_tc("5mm-thread-cutter")
        base = {"holes": self.hole(), "tool_controller": cutter, "major_diameter": 12, "minor_diameter": 10.2,
                "pitch": 1.5}  # fmt: skip
        for params, path, words in (
            (dict(base, tool_controller=self.job.Tools.Group[0].Name), "params.tool_controller", ["thread-mill"]),
            (dict(base, minor_diameter=12), "params.minor_diameter", ["major_diameter"]),
            (dict(base, minor_diameter=4, major_diameter=6), "params.minor_diameter", ["5 mm"]),
            (dict(base, pitch=0), "params.pitch", ["> 0"]),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("cam.thread_milling", params, "invalid_params", path, words)


class EngraveTest(HoleOpsTestCase):
    def test_engraves_edges_and_face_outlines_at_the_depth_below_them(self):
        vbit = self.add_tc("60degree_Vbit")
        edge = self.call("cam.engrave", {"edges": [{"object": "Part", "sub": self.top_hole_edge()}], "depth": 0.5,
                                         "tool_controller": vbit})  # fmt: skip
        (arc,) = self.cycles(edge, "G2")
        self.assertIn("Z9.500000", arc)
        face = self.call("cam.engrave", {"edges": [{"object": "Part", "sub": self.face((0, 0, 1), 10)}],
                                         "depth": 1, "tool_controller": vbit})  # fmt: skip
        self.assertGreater(face["path"]["moves"], edge["path"]["moves"])

    def test_wrong_bit_and_no_depth_are_refused(self):
        edges = [{"object": "Part", "sub": self.top_hole_edge()}]
        probe = self.add_tc("probe")
        self.assertUnchanged("cam.engrave", {"edges": edges, "depth": 1, "tool_controller": probe}, "invalid_params",
                             "params.tool_controller", ["v-bit"])  # fmt: skip
        self.assertUnchanged("cam.engrave", {"edges": edges, "depth": 0}, "invalid_params", "params.depth", ["> 0"])
        self.assertUnchanged("cam.engrave", {"edges": edges}, "invalid_params", "params.depth")

    def test_a_depth_through_the_part_under_the_edges_is_refused(self):
        # The hole's top edge and the top face are at Z 10 on the 10 mm block: the part's bottom under them is Z 0.
        vbit = self.add_tc("60degree_Vbit")
        for sub in (self.top_hole_edge(), self.face((0, 0, 1), 10)):
            edges = [{"object": "Part", "sub": sub}]
            with self.subTest(sub=sub):
                self.assertUnchanged("cam.engrave", {"edges": edges, "depth": 10.5, "tool_controller": vbit},
                                     "invalid_params", "params.depth", ["10.5", "Z -0.5", "Z 0", sub, "through",
                                                                         "depth <= 10"])  # fmt: skip
        result = self.call("cam.engrave", {"edges": [{"object": "Part", "sub": self.top_hole_edge()}], "depth": 10,
                                           "tool_controller": vbit})  # fmt: skip
        heights = [float(w[1:]) for line in self.gcode(result) if line.startswith(("G1", "G2", "G3"))
                   for w in line.split() if w.startswith("Z")]  # fmt: skip
        self.assertAlmostEqual(min(heights), 0)


class VcarveTest(HoleOpsTestCase):
    def test_carves_a_face_down_to_final_depth(self):
        vbit = self.add_tc("60degree_Vbit")
        pocket = [{"object": "Part", "sub": self.face((0, 0, 1), 6)}]
        result = self.call("cam.vcarve", {"faces": pocket, "tool_controller": vbit, "final_depth": 4})
        heights = [float(w[1:]) for line in self.gcode(result) if line.startswith("G1") for w in line.split()
                   if w.startswith("Z")]  # fmt: skip
        self.assertAlmostEqual(min(heights), 4)
        finished = self.call("cam.vcarve", {"faces": pocket, "tool_controller": vbit, "final_depth": 4,
                                            # Audited: "finishing_pass" is a CAM setting, not a password
                                            # (added nosec B105)
                                            "finishing_pass": True})  # nosec B105  # fmt: skip
        self.assertGreater(finished["path"]["moves"], result["path"]["moves"])

    def test_final_depth_is_required_and_never_below_the_part_under_the_faces(self):
        # 26.3 defaults FinalDepth to the stock bottom (Z -1): on the pocket floor (Z 6) it carves to Z -1,
        # through the 10 mm part. The part's bottom under that floor is Z 0.
        vbit = self.add_tc("60degree_Vbit")
        pocket = {"faces": [{"object": "Part", "sub": self.face((0, 0, 1), 6)}], "tool_controller": vbit}
        self.assertUnchanged("cam.vcarve", pocket, "invalid_params", "params.final_depth", ["required", "stock"])
        self.assertUnchanged("cam.vcarve", dict(pocket, final_depth=-0.5), "invalid_params", "params.final_depth",
                             ["-0.5", "Z 0", "through"])  # fmt: skip
        result = self.call("cam.vcarve", dict(pocket, final_depth=0))
        heights = [float(w[1:]) for line in self.gcode(result) if line.startswith("G1") for w in line.split()
                   if w.startswith("Z")]  # fmt: skip
        self.assertAlmostEqual(min(heights), 0)

    def test_wrong_bit_and_a_face_it_can_not_carve_are_refused(self):
        vbit = self.add_tc("60degree_Vbit")
        chamfer = self.add_tc("45degree_chamfer")
        self.assertUnchanged("cam.vcarve", {"faces": [{"object": "Part", "sub": self.face((0, 0, 1), 6)}],
                                            "tool_controller": chamfer, "final_depth": 4}, "invalid_params", "params.tool_controller",
                             ["chamfer", "v-bit"])  # fmt: skip
        self.assertUnchanged("cam.vcarve", {"faces": [{"object": "Part", "sub": self.face((-1, 0, 0), 5)}],
                                            "tool_controller": vbit, "final_depth": 4}, EXECUTION_ERROR, None,
                             ["no cutting moves"])  # fmt: skip


class DeburrTest(HoleOpsTestCase):
    def test_chamfers_the_edges_of_a_face(self):
        chamfer = self.add_tc("45degree_chamfer")
        top = [{"object": "Part", "sub": self.face((0, 0, 1), 10)}]
        narrow = self.call("cam.deburr", {"edges": top, "tool_controller": chamfer, "width": 1})
        wide = self.call("cam.deburr", {"edges": top, "tool_controller": chamfer, "width": 2, "extra_depth": 0})
        self.assertGreater(narrow["path"]["moves"], 4)
        op = self.doc.getObject(wide["name"])
        self.assertEqual((op.Width.Value, op.ExtraDepth.Value), (2, 0))
        ccw = self.call("cam.deburr", {"edges": top, "tool_controller": chamfer, "direction": "CCW"})
        self.assertNotEqual(self.gcode(ccw)[1:], self.gcode(narrow)[1:])

    def test_wrong_bit_and_zero_width_are_refused(self):
        top = [{"object": "Part", "sub": self.face((0, 0, 1), 10)}]
        self.assertUnchanged("cam.deburr", {"edges": top, "tool_controller": self.add_tc("probe")}, "invalid_params",
                             "params.tool_controller", ["chamfer"])  # fmt: skip
        self.assertUnchanged("cam.deburr", {"edges": top, "width": 0}, "invalid_params", "params.width", ["> 0"])

    def test_a_chamfer_deeper_than_the_part_under_the_edges_is_refused(self):
        # 26.3 cuts each edge (Z 10 here, part bottom Z 0) width / tan(half the bit angle) + extra_depth deep:
        # 2.414 * width + extra_depth for the 45 degree chamfer, extra_depth alone for an endmill.
        chamfer, endmill = self.add_tc("45degree_chamfer"), self.job.Tools.Group[0].Name
        top = self.face((0, 0, 1), 10)
        edges = [{"object": "Part", "sub": top}]
        for params, path, words in (
            ({"tool_controller": chamfer, "width": 5}, "params.width", ["12.57", "Z 0", top, "through"]),
            ({"tool_controller": chamfer, "width": 4, "extra_depth": 0.5}, "params.extra_depth", ["10.15", "Z 0"]),
            ({"tool_controller": endmill, "extra_depth": 10.5}, "params.extra_depth", ["10.5", "Z 0", "through"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("cam.deburr", dict(params, edges=edges), "invalid_params", path, words)
        result = self.call("cam.deburr", {"edges": edges, "tool_controller": endmill, "extra_depth": 10})
        heights = [float(w[1:]) for line in self.gcode(result) if line.startswith(("G1", "G2", "G3"))
                   for w in line.split() if w.startswith("Z")]  # fmt: skip
        self.assertAlmostEqual(min(heights), 0)


class ProbeTest(HoleOpsTestCase):
    def test_probes_a_grid_over_the_stock(self):
        result = self.call("cam.probe", {"tool_controller": self.add_tc("probe"), "point_count_x": 4,
                                         "point_count_y": 2})  # fmt: skip
        self.assertEqual(len(self.cycles(result, "G38.2")), 8)
        shifted = self.call("cam.probe", {"tool_controller": result["tool_controller"], "point_count_x": 4,
                                          "point_count_y": 2, "x_offset": 2})  # fmt: skip
        first = [line for line in self.gcode(shifted) if line.startswith("G0 X")][0]
        self.assertTrue(first.startswith("G0 X1.000000"), first)  # stock corner -1 plus the offset

    def test_a_cutting_bit_is_refused(self):
        drill = self.add_tc("5mm_Drill")
        self.assertUnchanged("cam.probe", {"tool_controller": drill, "point_count_x": 2, "point_count_y": 2},
                             "invalid_params", "params.tool_controller", ["probe"])  # fmt: skip
        self.assertUnchanged("cam.probe", {"point_count_x": 0, "point_count_y": 2}, "invalid_params",
                             "params.point_count_x")  # fmt: skip


class CatalogTest(HoleOpsTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (("cam.drilling", "cam drilling peck"), ("cam.tapping", "cam tapping tap"),
                            ("cam.thread_milling", "cam thread milling"), ("cam.engrave", "cam engrave"),
                            ("cam.vcarve", "cam vcarve v-bit"), ("cam.deburr", "cam deburr chamfer"),
                            ("cam.probe", "cam probe grid")):  # fmt: skip
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
