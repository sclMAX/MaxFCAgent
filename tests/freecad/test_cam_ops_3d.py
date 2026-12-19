# SPDX-License-Identifier: LGPL-3.0-only
"""cam.surface, cam.waterline, cam.planar_surface, cam.rotary_surface and the supplemental CAM tools (wave 4, T6)."""

import codecs
import json
import locale
import math
import os
import shutil
import tempfile
import types
from unittest import mock

import FreeCAD as App
import Part

from freecad.maxfcagent.tools import cam_common, cam_ops_3d

from _cam_support import CamTestCase


def gcode(obj):
    return [c.toGCode() for c in obj.Path.Commands]


def refused(case, tool, params, code, path, words=()):
    """``tool`` refuses ``params`` with ``code`` at ``path``, leaves the document as it was and no transaction open."""
    err = case.assertUnchanged(tool, params, code, path, words)
    case.assertFalse(case.doc.HasPendingTransaction)
    return err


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

    def test_op_array_points_checks_coincident_vertices_in_linear_time(self):
        # R3-004: a pairwise scan made thousands of vertices take seconds before anything was refused or built
        # (about 20 s here), and so did reading each vertex with getElement. Count both instead of timing them.
        profile = self.profile()
        grid = [(10 + i % 160, 10 + i // 160, 0) for i in range(16000)]
        name = self.points("Many", *(grid + [grid[1]]))
        counts, real = {"==": 0, "getElement": 0}, cam_ops_3d._vertex_source

        class Point:  # a vertex point whose == (26.3's Vector ==) is counted
            def __init__(self, vector):
                self.vector = vector

            def __iter__(self):
                return iter(self.vector)

            def __sub__(self, other):
                return self.vector - other

            def __eq__(self, other):
                counts["=="] += 1
                return self.vector == other.vector

            __hash__ = None

        class Shape:
            def __init__(self, shape):
                self.shape = shape

            @property
            def Vertexes(self):
                return [types.SimpleNamespace(Point=Point(v.Point)) for v in self.shape.Vertexes]

            def getElement(self, sub):
                counts["getElement"] += 1
                return self.shape.getElement(sub)

        def source(doc, ref, path):
            obj = real(doc, ref, path)
            return types.SimpleNamespace(Name=obj.Name, Shape=Shape(obj.Shape))

        with mock.patch.object(cam_ops_3d, "_vertex_source", source):
            refused(self, "cam.op_array", {"operations": [profile.Name], "type": "Points", "points": {"object": name}},
                    "invalid_params", "params.points.object", ["Vertex16001", "at the same point as Vertex2"])
        self.assertEqual(counts, {"==": 1, "getElement": 0})  # only the duplicate meets a point in its cells

    def test_op_array_points_refuses_equal_points_on_both_sides_of_a_cell_boundary(self):
        # R3-004: the linear check groups points in cells of 1e-12; 26.3's Vector == must still win across them.
        profile = self.profile()
        x = 1e-3  # exactly a multiple of the cell size; one ulp below it is in the cell before
        at, below = App.Vector(x, 10, 0), App.Vector(math.nextafter(x, 0), 10, 0)
        self.assertTrue(at == below)
        self.assertEqual((cam_ops_3d._cell(at)[0], cam_ops_3d._cell(below)[0]), (10**9, 10**9 - 1))
        name = self.points("Edge", (20, 20, 0), tuple(at), tuple(below))
        self.assertEqual([v.Point.x for v in self.doc.getObject(name).Shape.Vertexes][1:], [x, below.x])
        refused(self, "cam.op_array", {"operations": [profile.Name], "type": "Points", "points": {"object": name}},
                "invalid_params", "params.points.object", ["Vertex3 of %s is at the same point as Vertex2" % name,
                                                           "both repeats would cut the same place"])  # fmt: skip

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
        reversed_linear = self.call("cam.op_array", {"operations": [profile.Name], "copies": 2, "offset": [60, 0, 0],
                                                      "reverse": True})["name"]  # fmt: skip
        reversed_points = self.call("cam.op_array", {"operations": [profile.Name], "type": "Points", "reverse": True,
                                    "points": {"object": pts, "vertices": ["Vertex1", "Vertex2"]},
                                    "sorting": "Manual"})["name"]  # fmt: skip
        self.assertEqual(gcode(self.doc.getObject(reversed_points)), gcode(self.doc.getObject(reversed_linear)))
        self.assertNotEqual(gcode(self.doc.getObject(reversed_points)), gcode(linear))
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
        empty = self.doc.addObject("Part::Feature", "Empty").Name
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
            ({"type": "Points", "points": {"object": pts}, "swap_direction": True}, "invalid_params",
             "params.swap_direction", ["Points"]),
            ({"type": "Points", "points": {"object": pts}, "origin": {"object": inside.Name, "vertex": "Vertex1"}},
             "invalid_params", "params.origin.object", ["Container"]),
            ({"type": "Points", "points": {"object": pts}, "origin": {"object": pts, "vertex": "Edge1"}},
             "bad_reference", "params.origin.vertex", []),
            ({"type": "Points", "points": {"object": pts}, "origin": {"object": pts}}, "invalid_params",
             "params.origin.vertex", []),
            ({"type": "Points", "points": {"object": empty}}, "invalid_params", "params.points.object",
             ["no vertices"]),
            ({"type": "Points", "points": {"object": pts, "vertices": []}}, "invalid_params", "params.points.vertices",
             []),
        ):  # fmt: skip
            with self.subTest(params=params):
                refused(self, "cam.op_array", dict(params, operations=[profile.Name]), code, path, words)

    def test_op_array_points_on_the_origin_or_on_one_spot_are_refused(self):
        # 26.3 drops every repeat at the origin (Array.py getPointsArray), and two repeats on one spot cut it twice
        profile = self.profile()
        at_zero = self.points("AtZero", (0, 0, 0), (60, 0, 0))
        pts = self.points("Pts", (60, 0, 0), (120, 0, 0))
        twice = self.points("Twice", (60, 0, 0), (120, 0, 0), (60, 0, 0))
        for params, path, words in (
            ({"points": {"object": at_zero}}, "params.points.object", ["Vertex1", "origin"]),
            ({"points": {"object": at_zero, "vertices": ["Vertex2", "Vertex1"]}}, "params.points.vertices[1]",
             ["Vertex1", "origin"]),
            ({"points": {"object": pts}, "origin": {"object": pts, "vertex": "Vertex1"}}, "params.points.object",
             ["Vertex1", "origin"]),
            ({"points": {"object": pts, "vertices": ["Vertex2", "Vertex2"]}}, "params.points.vertices[1]",
             ["Vertex2", "same point"]),
            ({"points": {"object": twice}}, "params.points.object", ["Vertex3", "Vertex1", "same point"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                refused(self, "cam.op_array", dict(params, type="Points", operations=[profile.Name]), "invalid_params",
                        path, words)  # fmt: skip

    def test_op_array_points_reads_a_container_source_in_global_coordinates(self):
        profile = self.profile()
        linear = self.doc.getObject(self.call("cam.op_array", {"operations": [profile.Name], "copies": 1,
                                                               "offset": [160, 0, 0]})["name"])  # fmt: skip
        part = self.doc.addObject("App::Part", "Container")
        part.Placement.Base = App.Vector(100, 0, 0)
        part.addObject(self.doc.getObject(self.points("Inside", (60, 0, 0))))
        self.doc.recompute()
        array = self.doc.getObject(self.call("cam.op_array", {"operations": [profile.Name], "type": "Points",
                                   "points": {"object": part.Name}, "sorting": "Manual"})["name"])  # fmt: skip
        self.assertEqual(gcode(array), gcode(linear))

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
            ({"gcode_file": self.write("bad.ngc", "M8\nFOO BAR\n")}, "params.gcode_file", ["line 2"]),
            ({"gcode_file": self.write("empty.ngc", "")}, "params.gcode_file", []),
        ):
            with self.subTest(params=params):
                refused(self, "cam.custom", params, "invalid_params", path, words)

    def test_a_file_line_that_fails_is_named_by_number_only(self):
        err = refused(self, "cam.custom", {"gcode_file": self.write("secret.ngc", "M8\nFOO SECRET\n")},
                      "invalid_params", "params.gcode_file", ["line 2"])  # fmt: skip
        self.assertNotIn("SECRET", err.message)
        self.assertIn("FOO BAR", refused(self, "cam.custom", {"gcode": ["M8", "FOO BAR"]}, "invalid_params",
                                         "params.gcode[1]").message)  # inline lines are the caller's own text

    def test_a_file_line_that_fails_gives_a_fixed_reason_without_its_content(self):
        # 26.3 refuses each of these first lines; the reason must not depend on the parser's message
        for index, first in enumerate(["sk-live-SecretToken123", "password=Secret42", "G1 XSecret", "{{Secret}}",
                                       "!Secret", "#1=Secret", "M8 Secret"]):  # fmt: skip
            with self.subTest(first=first):
                err = refused(self, "cam.custom", {"gcode_file": self.write("f%d.ngc" % index, first + "\nM8\n")},
                              "invalid_params", "params.gcode_file", ["line 1"])  # fmt: skip
                self.assertEqual(err.message, "params.gcode_file: line 1 does not parse as G-code; 26.3 would drop "
                                              "it silently")  # fmt: skip
                self.assertNotIn("secret", json.dumps(err.to_dict()).lower())

    def test_a_blank_line_in_a_file_is_refused(self):
        # 26.3 Custom.py processLines does not skip it: Path.Command("") makes an empty command
        refused(self, "cam.custom", {"gcode_file": self.write("blank.ngc", "M8\n\nG0 Z15\n")}, "invalid_params",
                "params.gcode_file", ["line 2", "blank"])  # fmt: skip

    def test_a_file_over_the_size_cap_is_refused_before_it_is_read(self):
        path = os.path.join(self.dir, "big.ngc")
        with open(path, "wb") as fd:
            fd.truncate(16 * 1024 * 1024 + 1)
        refused(self, "cam.custom", {"gcode_file": path}, "invalid_params", "params.gcode_file", ["16 MiB"])

    def test_files_that_are_not_regular_readable_gcode_text_are_refused(self):
        def link(name, target):
            path = os.path.join(self.dir, name)
            os.symlink(target, path)
            return path

        def fifo():
            path = os.path.join(self.dir, "fifo.ngc")
            os.mkfifo(path)
            return path

        def folder():
            path = os.path.join(self.dir, "x.ngc")
            os.mkdir(path)
            return path

        def latin():
            path = os.path.join(self.dir, "latin.ngc")
            with open(path, "wb") as fd:
                fd.write(b"M8\n(caf\xe9)\n")
            return path

        def locked():
            path = self.write("locked.ngc", "M8\n")
            os.chmod(path, 0)
            return path

        symlinks = hasattr(os, "symlink") and os.name == "posix"
        # open() decodes with the preferred encoding, as 26.3 does: \xe9 alone is only an error in UTF-8
        utf8 = codecs.lookup(locale.getpreferredencoding(False)).name == "utf-8"
        for name, available, make, words in (
            ("zero", symlinks and os.path.exists("/dev/zero"), lambda: link("zero.ngc", "/dev/zero"), ["zero.ngc"]),
            ("folder", True, folder, ["not a file"]),
            ("fifo", hasattr(os, "mkfifo"), fifo, ["not a file"]),
            ("dangling", symlinks, lambda: link("dangling.ngc", os.path.join(self.dir, "gone.ngc")),
             ["does not exist"]),
            ("latin", utf8, latin, []),
            ("notes", symlinks, lambda: link("notes.ngc", self.write("notes.md", "M8\n")), ["notes.md", ".ngc"]),
            ("locked", hasattr(os, "geteuid") and os.geteuid() != 0, locked, ["can not read"]),  # root reads mode 000
        ):  # fmt: skip
            with self.subTest(case=name):
                if not available:
                    self.skipTest("%s needs a POSIX file system, a UTF-8 locale or a non-root user" % name)
                refused(self, "cam.custom", {"gcode_file": make()}, "invalid_params", "params.gcode_file", words)
