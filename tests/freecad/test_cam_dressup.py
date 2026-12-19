# SPDX-License-Identifier: LGPL-3.0-only
"""The 12 CAM dressups, cam.dressup_* (wave 4, T7)."""

import json
import os
import shutil
import tempfile

import FreeCAD as App
import Part

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools import cam_common

from _cam_support import CamTestCase

DRESSUPS = ("dogbone", "tag", "boundary", "boundary_shape", "array", "mirror", "lead_in_out", "ramp_entry",
            "plunge_milling", "axis_map", "drag_knife", "z_correct")  # fmt: skip


class DressupTest(CamTestCase):
    def setUp(self):
        super().setUp()
        tc = self.job.Tools.Group[0]
        tc.HorizFeed, tc.VertFeed = "600 mm/min", "200 mm/min"  # RampEntry refuses a zero feed
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-cam-dressup-")
        self.addCleanup(shutil.rmtree, self.folder, True)

    def op(self, face=None, side=None):
        """A Profile of the model outline, or of the pocket floor ``face``."""

        def configure(op):
            if face:
                op.Base = [(self.job.Model.Group[0], [face])]
            if side:
                op.Side = side

        return cam_common.create_operation(self.job, "Profile", "test", "hint", configure=configure)

    def pocket_profile(self):
        return self.op(self.face((0, 0, 1), 6), "Inside")

    def probe_file(self, points, name="probe.txt"):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join("%s %s %s\n" % p for p in points))
        return path

    def grid(self):
        return self.probe_file([(x, y, 0.2 * i + 0.1 * j) for i, x in enumerate((-10, 25, 60))
                                for j, y in enumerate((-10, 25, 60))])  # fmt: skip

    def dressed(self, kind, params, base=None):
        base = base or self.op()
        group = self.job.Operations.Group
        index, before = group.index(base), base.Path.toGCode()
        result = self.call("cam.dressup_" + kind, dict(params, base=base.Label))
        obj = self.doc.getObject(result["name"])
        group = self.job.Operations.Group
        self.assertEqual((obj.Base, group.index(obj), base in group), (base, index, False))  # posts it once
        self.assertEqual((result["base"], result["job"], result["verification"]["recompute"]),
                         (base.Name, self.job.Name, "ok"))  # fmt: skip
        self.assertEqual(result["path"], cam_common.path_info(obj))
        self.assertGreater(result["path"]["moves"], 0)
        self.assertNotEqual(obj.Path.toGCode(), before)
        return result, obj

    def test_every_dressup_takes_its_base_slot_and_changes_the_path(self):
        self.doc.addObject("Part::Box", "Keep").Placement.Base = App.Vector(-10, -10, -5)
        self.doc.Keep.Length, self.doc.Keep.Width, self.doc.Keep.Height = 30, 70, 20
        self.doc.recompute()
        cases = (
            ("dogbone", {}, self.pocket_profile, {"side": "Left", "style": "Dogbone"}),
            ("tag", {"width": 4, "height": 3}, None, {"width": 4, "height": 3}),
            ("array", {"copies": 2, "offset": [60, 0, 0]}, None, {"type": "Linear1D", "copies": 2}),
            ("boundary_shape", {"boundary": "Keep"}, None, {"boundary": "Keep", "side": "Inside"}),
            ("mirror", {"mirror_axis": "Y", "offset": [25, 0, 0]}, None, {"mirror_axis": "Y", "offset": [25, 0, 0]}),
            ("lead_in_out", {"radius_in": 5, "style_in": "Line"}, None, {"radius_in": 5, "style_out": "Arc"}),
            ("ramp_entry", {"angle": 30}, None, {"angle": 30, "method": "RampMethod3"}),
            ("plunge_milling", {"step_over": 2}, None, {"step_over": 2}),
            ("axis_map", {"axis_map": "Y->A", "radius": 20}, None, {"axis_map": "Y->A", "radius": 20}),
            ("drag_knife", {}, None, {"filter_angle": 20, "offset": 2, "pivot_height": 4}),
            ("z_correct", {"probe_file": self.grid()}, None, {"segment_length": 1}),
        )  # fmt: skip
        made = {}
        for kind, params, base, settings in cases:
            with self.subTest(kind=kind):
                result, obj = self.dressed(kind, params, base and base())
                self.assertEqual({k: result["settings"][k] for k in settings}, settings)
                self.assertFalse(obj.Base.Visibility, "the 26.3 GUI hides the dressed base")
                made[kind] = obj
        lead = made["lead_in_out"]  # the given radius replaces 26.3's expression; the other one keeps it
        self.assertEqual((lead.RadiusIn.Value, [e[0] for e in lead.ExpressionEngine]), (5, ["RadiusOut"]))

    def test_dressups_stack_and_boundary_keeps_the_path_inside_the_stock(self):
        array, _ = self.dressed("array", {"copies": 1, "offset": [30, 0, 0]}, self.pocket_profile())
        self.assertEqual(array["path"]["moves"], 2 * cam_common.path_info(self.doc.getObject(array["base"]))["moves"])
        result, obj = self.dressed("boundary", {}, self.doc.getObject(array["name"]))
        self.assertEqual((obj.Base.Visibility, obj.Stock.Visibility), (False, False))  # as CAM_DressupPathBoundary
        box = obj.Stock.Shape.BoundBox
        for command in obj.Path.Commands:
            self.assertLessEqual(command.Parameters.get("X", 0), box.XMax)

    def test_errors_roll_back_and_say_how_to_fix_the_call(self):
        outline = self.op()
        flat = self.doc.addObject("Part::Feature", "Flat")
        flat.Shape = Part.makePlane(10, 10)
        relative, dat = "probe.txt", self.probe_file([(0, 0, 0)] * 3, "probe.dat")
        for kind, params, code, path, words in (
            ("tag", {"base": "Nope"}, "bad_reference", "params.base", [outline.Name]),
            ("dogbone", {}, "execution_error", None, ["changed nothing", "side"]),
            ("array", {}, "execution_error", None, ["changed nothing", "copies"]),
            ("boundary", {}, "execution_error", None, ["no cutting moves"]),
            ("boundary_shape", {"boundary": "Flat"}, "invalid_params", "params.boundary", ["solid"]),
            ("z_correct", {"probe_file": relative}, "invalid_params", "params.probe_file", ["absolute"]),
            ("z_correct", {"probe_file": dat}, "invalid_params", "params.probe_file", [".txt"]),
            ("z_correct", {"probe_file": self.folder + "/no.txt"}, "invalid_params", "params.probe_file", ["exist"]),
            ("z_correct", {"probe_file": self.probe_file([(0, 0, 1), (5, 5, 1)])}, "execution_error", None,
             ["changed nothing", "3 points"]),
            ("lead_in_out", {"radius_in": -1}, "invalid_params", "params.radius_in", [">= 0"]),
        ):  # fmt: skip
            with self.subTest(kind=kind, params=params):
                params = dict({"base": outline.Name}, **params)
                self.assertUnchanged("cam.dressup_" + kind, params, code, path, words)
        tc = self.job.Tools.Group[0]
        tc.HorizFeed = 0
        self.assertUnchanged("cam.dressup_ramp_entry", {"base": outline.Name}, "execution_error", None,
                             ["HorizFeed", "cam.tool_controller"])  # fmt: skip

    def test_a_probe_file_symlink_must_resolve_to_a_probe_file(self):
        if not hasattr(os, "symlink") or os.name != "posix":
            self.skipTest("needs POSIX symlinks")
        link = os.path.join(self.folder, "probe.txt")
        os.symlink(self.probe_file([(0, 0, 0)] * 3, "notes.md"), link)
        self.assertUnchanged("cam.dressup_z_correct", {"base": self.op().Name, "probe_file": link}, "invalid_params",
                             "params.probe_file", ["resolves", "notes.md"])  # fmt: skip

    def test_each_tool_is_found_with_a_valid_example(self):
        ids = sorted(t["id"] for t in self.reg.find("", 1000) if t["id"].startswith("cam.dressup_"))
        self.assertEqual(ids, sorted("cam.dressup_" + k for k in DRESSUPS))
        for tool in ids:
            with self.subTest(tool=tool):
                found = [t for t in self.reg.find(tool.replace("_", " "), 50) if t["id"] == tool][0]
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
        self.assertEqual(self.reg.find("dogbone dressup", 1)[0]["id"], "cam.dressup_dogbone")
