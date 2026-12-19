# SPDX-License-Identifier: LGPL-3.0-only
"""cam.surface, cam.waterline, cam.planar_surface, cam.rotary_surface and the supplemental CAM tools (wave 4, T6)."""

import os
import shutil
import tempfile

import FreeCAD as App
import Part

from freecad.maxfcagent.tools import cam_common

from _cam_support import CamTestCase


def gcode(obj):
    return [c.toGCode() for c in obj.Path.Commands]


class Surface3dTest(CamTestCase):
    def test_surface_waterline_and_planar_surface_cut_the_whole_model(self):
        for tool in ("cam.surface", "cam.waterline", "cam.planar_surface"):
            with self.subTest(tool=tool):
                result = self.call(tool, {"label": tool})
                op = self.doc.getObject(result["name"])
                self.assertEqual((result["job"], result["label"], op.Base), (self.job.Name, tool, []))
                self.assertIn(op, self.job.Operations.Group)
                self.assertGreater(result["path"]["moves"], 0)
                self.assertEqual(result["path"]["commands"], len(op.Path.Commands))
                self.assertEqual(result["verification"]["recompute"], "ok")

    def test_options_and_faces_are_set_on_the_job_clone(self):
        top = self.face((0, 0, 1), 10)
        result = self.call("cam.surface", {"faces": [{"object": "Part", "sub": top}], "cut_pattern": "ZigZag",
                                           "step_over": 40, "sample_interval": 0.5, "boundary": "Stock"})  # fmt: skip
        op = self.doc.getObject(result["name"])
        self.assertEqual(op.Base, [(self.job.Model.Group[0], (top,))])
        self.assertEqual((op.CutPattern, op.StepOver, op.SampleInterval.Value, op.BoundBox), ("ZigZag", 40, 0.5, "Stock"))
        planar = self.doc.getObject(self.call("cam.planar_surface", {"strategy": "ZLevelHybrid"})["name"])
        self.assertEqual(planar.Strategy, "ZLevelHybrid")
        self.assertEqual(self.doc.getObject(self.call("cam.waterline", {"algorithm": "OCL Adaptive"})["name"]).Algorithm,
                         "OCL Adaptive")  # fmt: skip

    def test_a_waterline_with_no_walls_and_ignored_or_bad_options_roll_back(self):
        top = self.face((0, 0, 1), 10)
        self.assertUnchanged("cam.waterline", {"faces": [{"object": "Part", "sub": top}]}, "execution_error", None,
                             ["no cutting moves", "faces"])  # fmt: skip
        for tool, params, code, path, words in (
            ("cam.planar_surface", {"strategy": "Waterline", "cut_pattern": "Line"}, "invalid_params",
             "params.cut_pattern", ["SurfaceScan"]),
            ("cam.surface", {"step_over": 0}, "invalid_params", "params.step_over", []),
            ("cam.surface", {"sample_interval": 0}, "invalid_params", "params.sample_interval", ["> 0"]),
            ("cam.surface", {"faces": [{"object": "Part", "sub": "Edge1"}]}, "bad_reference", "params.faces[0].sub", []),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged(tool, params, code, path, words)

    def test_rotary_surface_is_refused_without_a_rotary_machine(self):
        self.assertUnchanged("cam.rotary_surface", {}, "invalid_params", "params.job", ["Machine", "rotary", "cam.surface"])


class SupplementalTest(CamTestCase):
    def profile(self):
        return cam_common.create_operation(self.job, "Profile", "test", "hint")

    def test_comment_stop_fixture_and_custom_write_their_gcode(self):
        cases = (
            ("cam.comment", {"text": "clamp the part"}, ["(clamp the part)"]),
            ("cam.stop", {}, ["M1"]),
            ("cam.stop", {"mandatory": True}, ["M0"]),
            ("cam.fixture", {"fixture": "G55"}, ["(Begin Custom)", "G55", "(End Custom)"]),
            ("cam.custom", {"gcode": ["M8", "G0 X0 Y0 Z15", "G1 Z5 F100"]},
             ["(Begin Custom)", "M8", "G0 X0.000000 Y0.000000 Z15.000000", "G1 F100.000000 Z5.000000", "(End Custom)"]),
        )  # fmt: skip
        for tool, params, expected in cases:
            with self.subTest(tool=tool, params=params):
                result = self.call(tool, params)
                obj = self.doc.getObject(result["name"])
                self.assertIn(obj, self.job.Operations.Group)
                self.assertEqual(gcode(obj)[-len(expected):], expected)
                self.assertEqual(result["path"]["commands"], len(obj.Path.Commands))

    def test_bad_comment_fixture_and_gcode_lines_name_the_field(self):
        for tool, params, path, words in (
            ("cam.comment", {"text": "a) M3"}, "params.text", ["parenthes"]),
            ("cam.comment", {"text": " "}, "params.text", ["empty"]),
            ("cam.fixture", {"fixture": "G60"}, "params.fixture", ["G54"]),
            ("cam.custom", {"gcode": ["M8", "FOO BAR"]}, "params.gcode[1]", ["G-code"]),
            ("cam.custom", {"gcode": []}, "params.gcode", []),
        ):
            with self.subTest(params=params):
                self.assertUnchanged(tool, params, "invalid_params", path, words)

    def test_copy_and_simple_copy_repeat_the_path(self):
        profile = self.profile()
        copy = self.doc.getObject(self.call("cam.copy", {"operation": profile.Label})["name"])
        self.assertEqual((copy.Base, gcode(copy)), (profile, gcode(profile)))
        simple = self.call("cam.simple_copy", {"operations": [profile.Name, copy.Name]})
        custom = self.doc.getObject(simple["name"])
        self.assertEqual(len(custom.Path.Commands), 2 * len(profile.Path.Commands) + 3)
        self.assertEqual(custom.ToolController, profile.ToolController)

    def test_copies_of_ops_without_cutting_moves_or_with_other_tools_are_refused(self):
        profile = self.profile()
        comment = self.call("cam.comment", {"text": "x"})["name"]
        tc = cam_common.cam_module("Path.Tool.Controller").Create("TC2", tool=self.job.Tools.Group[0].Tool, toolNumber=2)
        self.job.Proxy.addToolController(tc)
        other = cam_common.create_operation(self.job, "Profile", "test", "hint", controller=tc.Name)
        for tool, params, path, words in (
            ("cam.copy", {"operation": comment}, "params.operation", ["no cutting moves"]),
            ("cam.simple_copy", {"operations": [profile.Name, comment]}, "params.operations[1]", ["no cutting moves"]),
            ("cam.simple_copy", {"operations": [profile.Name, other.Name]}, "params.operations[1]", ["tool controller"]),
            ("cam.op_array", {"operations": [comment], "copies": 2, "offset": [60, 0, 0]}, "params.operations[0]", []),
            ("cam.op_array", {"operations": [profile.Name, other.Name], "copies": 2, "offset": [60, 0, 0]},
             "params.operations[1]", ["tool controller"]),
        ):  # fmt: skip
            with self.subTest(tool=tool):
                self.assertUnchanged(tool, params, "invalid_params", path, words)

    def test_op_array_linear_and_polar(self):
        profile = self.profile()
        count = len(profile.Path.Commands)
        linear = self.call("cam.op_array", {"operations": [profile.Name], "copies": 2, "offset": [60, 0, 0]})
        array = self.doc.getObject(linear["name"])
        self.assertEqual((array.Type, array.Copies, linear["path"]["commands"]), ("Linear1D", 2, 2 * count))
        self.assertEqual(array.ToolController, profile.ToolController)
        polar = self.call("cam.op_array", {"operations": [profile.Name], "type": "Polar", "copies": 3, "angle": 360,
                                           "centre": [100, 0, 0]})  # fmt: skip
        self.assertEqual(polar["path"]["commands"], 3 * count)
        grid = self.doc.getObject(self.call("cam.op_array", {"operations": [profile.Name], "type": "Linear2D",
                                  "copies_x": 1, "copies_y": 1, "offset": [60, 60, 0]})["name"])  # fmt: skip
        self.assertEqual((grid.CopiesX, grid.CopiesY), (1, 1))
        for params, path, words in (
            ({"copies": 2, "offset": [0, 0, 0]}, "params.offset", ["same place"]),
            ({"copies": 0, "offset": [60, 0, 0]}, "params.copies", [">= 1"]),
            ({"copies": 2, "offset": [60, 0, 0], "copies_x": 2}, "params.copies_x", ["Linear1D"]),
            ({"type": "Polar", "copies": 2, "angle": 0}, "params.angle", []),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("cam.op_array", dict(params, operations=[profile.Name]), "invalid_params", path, words)

    def points(self, name, *coords):
        obj = self.doc.addObject("Part::Feature", name)
        obj.Shape = Part.Compound([Part.Vertex(App.Vector(*c)) for c in coords])
        self.doc.recompute()
        return obj.Name

    def test_op_array_points_repeats_once_per_vertex(self):
        profile = self.profile()
        count = len(profile.Path.Commands)
        linear = self.doc.getObject(self.call("cam.op_array", {"operations": [profile.Name], "copies": 2,
                                                               "offset": [60, 0, 0]})["name"])  # fmt: skip
        pts = self.points("Pts", (60, 0, 0), (120, 0, 0), (0, 70, 0))
        result = self.call("cam.op_array", {"operations": [profile.Name], "type": "Points", "points": {"object": pts}})
        array = self.doc.getObject(result["name"])
        self.assertEqual((result["type"], array.Type, result["path"]["commands"]), ("Points", "Points", 3 * count))
        self.assertEqual(array.PointsSource, [(self.doc.getObject(pts), ("Vertex1", "Vertex2", "Vertex3"))])
        manual = self.doc.getObject(self.call("cam.op_array", {"operations": [profile.Name], "type": "Points",
                                    "points": {"object": pts, "vertices": ["Vertex1", "Vertex2"]},
                                    "sorting": "Manual"})["name"])  # fmt: skip
        self.assertEqual((manual.PointsSorting, gcode(manual)), ("Manual", gcode(linear)))
        origin = self.points("Origin", (10, 5, 0))
        shifted = self.points("Shifted", (70, 5, 0), (130, 5, 0))
        moved = self.doc.getObject(self.call("cam.op_array", {"operations": [profile.Name], "type": "Points",
                                   "points": {"object": shifted}, "origin": {"object": origin, "vertex": "Vertex1"},
                                   "sorting": "Manual"})["name"])  # fmt: skip
        self.assertEqual(moved.PointsOrigin, (self.doc.getObject(origin), ["Vertex1"]))
        self.assertEqual(gcode(moved), gcode(linear))

    def test_op_array_points_without_a_usable_source_is_refused(self):
        profile = self.profile()
        pts = self.points("Pts", (60, 0, 0))
        part = self.doc.addObject("App::Part", "Container")
        inside = self.doc.getObject(self.points("Inside", (60, 0, 0)))
        part.addObject(inside)
        self.doc.recompute()
        for params, code, path, words in (
            ({"type": "Points"}, "invalid_params", "params.points", ["Points"]),
            ({"type": "Points", "points": {"object": pts, "vertices": ["Edge1"]}}, "bad_reference",
             "params.points.vertices[0]", []),
            ({"type": "Points", "points": {"object": inside.Name}}, "invalid_params", "params.points.object",
             ["Container"]),
            ({"type": "Points", "points": {"object": pts}, "copies": 2}, "invalid_params", "params.copies", ["Points"]),
            ({"copies": 2, "offset": [60, 0, 0], "sorting": "Manual"}, "invalid_params", "params.sorting",
             ["Linear1D"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("cam.op_array", dict(params, operations=[profile.Name]), code, path, words)

    def test_op_active_toggles_and_refuses_no_change(self):
        profile = self.profile()
        moves = cam_common.path_info(profile)["moves"]
        result = self.call("cam.op_active", {"operation": profile.Name, "active": False})
        self.assertEqual((profile.Active, gcode(profile), result["active"]), (False, ["(inactive operation)"], False))
        self.assertUnchanged("cam.op_active", {"operation": profile.Name, "active": False}, "invalid_params",
                             "params.active", ["already"])  # fmt: skip
        self.assertEqual(self.call("cam.op_active", {"operation": profile.Name, "active": True})["path"]["moves"], moves)
        comment = self.call("cam.comment", {"text": "x"})["name"]
        self.assertUnchanged("cam.op_active", {"operation": comment, "active": False}, "invalid_params", "params.operation")

    def test_start_point_changes_the_path_or_is_refused(self):
        profile = self.profile()
        before = gcode(profile)
        result = self.call("cam.start_point", {"operation": profile.Name, "point": [-10, -10, 20]})
        self.assertEqual((profile.UseStartPoint, list(profile.StartPoint)), (True, [-10, -10, 20]))
        self.assertNotEqual(gcode(profile), before)
        self.assertEqual(result["start_point"], [-10, -10, 20])
        self.call("cam.start_point", {"operation": profile.Name})
        self.assertEqual((profile.UseStartPoint, gcode(profile)), (False, before))
        self.assertUnchanged("cam.start_point", {"operation": profile.Name}, "invalid_params", "params.point", ["no start"])
        planar = self.call("cam.planar_surface", {})["name"]
        self.assertUnchanged("cam.start_point", {"operation": planar, "point": [0, 0, 20]}, "execution_error", None,
                             ["ignores"])  # fmt: skip
        comment = self.call("cam.comment", {"text": "x"})["name"]
        self.assertUnchanged("cam.start_point", {"operation": comment, "point": [0, 0, 20]}, "invalid_params",
                             "params.operation")  # fmt: skip


class CustomFileTest(CamTestCase):
    LINES = ["M8", "G0 X0 Y0 Z15", "G1 Z5 F100"]

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix="maxfcagent-custom-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w") as fd:
            fd.write(text)
        return path

    def test_custom_from_a_file_makes_the_inline_path(self):
        path = self.write("insert.ngc", "\n".join(self.LINES) + "\n")
        inline = self.doc.getObject(self.call("cam.custom", {"gcode": self.LINES})["name"])
        result = self.call("cam.custom", {"gcode_file": path})
        op = self.doc.getObject(result["name"])
        self.assertEqual((op.Source, op.GcodeFile), ("File", path))
        self.assertEqual(gcode(op)[1:], gcode(inline)[1:])  # [0] is the op's own (name) comment
        self.assertEqual(result["path"]["commands"], len(self.LINES) + 3)

    def test_bad_gcode_sources_are_refused(self):
        good = self.write("insert.nc", "M8\n")
        for params, path, words in (
            ({"gcode": ["M8"], "gcode_file": good}, "params.gcode_file", ["one of"]),
            ({}, "params.gcode", ["gcode_file"]),
            ({"gcode_file": "insert.nc"}, "params.gcode_file", ["absolute"]),
            ({"gcode_file": self.write("insert.py", "M8\n")}, "params.gcode_file", [".ngc"]),
            ({"gcode_file": os.path.join(self.dir, "missing.ngc")}, "params.gcode_file", ["does not exist"]),
            ({"gcode_file": self.write("bad.ngc", "M8\nFOO BAR\n")}, "params.gcode_file", ["line 2", "FOO BAR"]),
            ({"gcode_file": self.write("empty.ngc", "")}, "params.gcode_file", []),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("cam.custom", params, "invalid_params", path, words)
