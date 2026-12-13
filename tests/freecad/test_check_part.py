# SPDX-License-Identifier: LGPL-3.0-only
"""tools/check_part.py: the deterministic S9 reference-part checker (S2).

Parts are built through the registry, the same tools the agent uses, saved to a temp .FCStd, closed, and
checked from the file. The CLI tests load the file the way FreeCADCmd runs a script (module name
"check_part", the script path and its arguments in sys.argv), with os._exit patched to raise instead.
"""

import contextlib
import importlib.util
import io
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import FreeCAD as App

import test_maxproframe_pilot as pilot
from _support import DocTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHECKER = os.path.join(ROOT, "tools", "check_part.py")


USAGE = "usage: freecadcmd tools/check_part.py <P1|P2|P3|P4> <file.FCStd>\n"
P1_HOLES = ((10, 10), (90, 10), (10, 50), (90, 50))
# Ø8 holes centred on each leg's full outside length (phase 0 L13): 20 of 40 on the horizontal leg,
# 25 of 50 on the vertical one, both at mid-length (40 of 80). The pad runs along -Y, so y=-40.
P2_TOP_HOLES = ((20, -40),)  # sketch XY at z=5, through the horizontal leg
P2_SIDE_HOLES = ((-40, 25),)  # sketch YZ at x=5 (sketch x is world Y), through the vertical leg
# A 120° turn about (1,1,1) maps X->Y->Z->X: still axis-aligned, but every axis changes.
TURNED = App.Placement(App.Vector(37, -12, 5), App.Rotation(App.Vector(1, 1, 1), 120))
TILTED = App.Placement(App.Vector(-3, 8, 21), App.Rotation(App.Vector(1, 2, 3), 30))


class _Exit(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _raise_exit(code):
    raise _Exit(code)


def load_checker(name="maxfcagent_check_part"):
    spec = importlib.util.spec_from_file_location(name, CHECKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def circle(center, radius):
    return {"type": "circle", "center": list(center), "radius": radius}


def polygon(points):
    return [
        {"type": "line", "start": list(points[i]), "end": list(points[(i + 1) % len(points)])}
        for i in range(len(points))
    ]


class CheckerCase(DocTestCase):
    """Build through the registry, save to a temp .FCStd, close, and check the file."""

    def setUp(self):
        super().setUp()
        self.checker = load_checker()
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-check-")

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def save_and_close(self, placement=None, body=None):
        if placement is not None:
            self.doc.getObject(body).Placement = placement
            self.doc.recompute()
        path = os.path.join(self.tmp, "part.FCStd")
        self.call("document.save", {"path": path})
        App.closeDocument(self.doc_name)
        return path

    def check(self, part, path):
        verdict = self.checker.check(part, path)
        json.dumps(verdict)
        return verdict

    def failing(self, verdict):
        return sorted(c["name"] for c in verdict["checks"] if not c["pass"])

    def by_name(self, verdict, name):
        return [c for c in verdict["checks"] if c["name"] == name][0]


class CheckPartTest(CheckerCase):
    def edges_of_tip(self, body, keep):
        topo = self.call("shape.topology", {"object": body})
        return [e["name"] for e in topo["edges"] if e["curve"] == "Line" and keep(e["start"], e["end"])]

    def build_p1(self, holes=P1_HOLES, placement=None):
        body = self.call("partdesign.body", {})["name"]
        geometry = [{"type": "rectangle", "corner": [0, 0], "width": 100, "height": 60}]
        geometry += [circle(c, 3) for c in holes]
        sketch = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": geometry})["name"]
        self.call("partdesign.pad", {"sketch": sketch, "length": 8})

        def corner(a, b):
            return a[0] == b[0] and a[1] == b[1] and a[0] in (0, 100) and a[1] in (0, 60)

        edges = self.edges_of_tip(body, corner)
        self.assertEqual(len(edges), 4)
        self.call("partdesign.fillet", {"object": body, "edges": edges, "radius": 5})
        return self.save_and_close(placement, body)

    def build_p3(self, pcd=45):
        body = self.call("partdesign.body", {})["name"]
        r = pcd / 2
        holes = [circle((r * math.cos(a), r * math.sin(a)), 3) for a in (0, math.pi / 2, math.pi, 1.5 * math.pi)]
        flange = self.call(
            "sketch.create", {"body": body, "plane": "XY", "geometry": [circle((0, 0), 30), circle((0, 0), 8)] + holes}
        )["name"]
        self.call("partdesign.pad", {"sketch": flange, "length": 8})
        hub = self.call(
            "sketch.create",
            {"body": body, "plane": "XY", "offset": 8, "geometry": [circle((0, 0), 15), circle((0, 0), 8)]},
        )["name"]
        self.call("partdesign.pad", {"sketch": hub, "length": 25})
        return self.save_and_close()

    def test_good_p1_passes(self):
        verdict = self.check("P1", self.build_p1())
        self.assertEqual(self.failing(verdict), [])
        self.assertTrue(verdict["pass"])
        self.assertEqual(verdict["part"], "P1")
        names = [c["name"] for c in verdict["checks"]]
        self.assertEqual(names, ["file", "valid", "solids", "volume", "bbox", "radius_3", "radius_5", "hole_positions"])
        radius_3 = [c for c in verdict["checks"] if c["name"] == "radius_3"][0]
        self.assertEqual((radius_3["expected"], radius_3["actual"]), (4, 4))

    def test_p1_missing_a_hole_fails_hole_count(self):
        verdict = self.check("P1", self.build_p1(holes=((10, 10), (90, 10), (10, 50))))
        self.assertFalse(verdict["pass"])
        # One hole is 226 mm3, 0.48 % of P1: inside the 0.5 % volume tolerance, so the volume misses it.
        self.assertEqual(self.failing(verdict), ["hole_positions", "radius_3"])
        radius_3 = [c for c in verdict["checks"] if c["name"] == "radius_3"][0]
        self.assertEqual(radius_3["actual"], 3)

    def test_p1_with_a_fifth_hole_fails_the_exact_count(self):
        verdict = self.check("P1", self.build_p1(holes=P1_HOLES + ((50, 30),)))
        self.assertEqual(self.failing(verdict), ["hole_positions", "radius_3"])
        radius_3 = [c for c in verdict["checks"] if c["name"] == "radius_3"][0]
        self.assertEqual((radius_3["expected"], radius_3["actual"]), (4, 5))

    def test_p1_with_holes_in_the_wrong_place_fails_hole_positions(self):
        verdict = self.check("P1", self.build_p1(holes=((15, 10), (85, 10), (15, 50), (85, 50))))
        self.assertEqual(self.failing(verdict), ["hole_positions"])
        positions = [c for c in verdict["checks"] if c["name"] == "hole_positions"][0]
        self.assertEqual(len(positions["actual"]), 4)

    def test_p1_with_one_hole_off_by_more_than_the_tolerance_fails(self):
        verdict = self.check("P1", self.build_p1(holes=((10.2, 10), (90, 10), (10, 50), (90, 50))))
        self.assertEqual(self.failing(verdict), ["hole_positions"])

    def test_p1_turned_and_moved_passes(self):
        verdict = self.check("P1", self.build_p1(placement=TURNED))
        self.assertEqual(self.failing(verdict), [])

    def test_p1_tilted_keeps_counts_and_positions(self):
        verdict = self.check("P1", self.build_p1(placement=TILTED))
        # Only the bbox check uses world axes (sorted world extents); counts and positions use the part frame.
        self.assertEqual(self.failing(verdict), ["bbox"])

    def build_p2(self, top_holes=P2_TOP_HOLES, side_holes=P2_SIDE_HOLES, placement=None):
        body = self.call("partdesign.body", {})["name"]
        profile = polygon([(0, 0), (40, 0), (40, 5), (5, 5), (5, 50), (0, 50)])
        sketch = self.call("sketch.create", {"body": body, "plane": "XZ", "geometry": profile})["name"]
        self.call("partdesign.pad", {"sketch": sketch, "length": 80})

        def bend(a, b):
            return abs(a[0] - 5) < 1e-6 and abs(a[2] - 5) < 1e-6 and abs(b[0] - 5) < 1e-6 and abs(b[2] - 5) < 1e-6

        edges = self.edges_of_tip(body, bend)
        self.assertEqual(len(edges), 1)
        self.call("partdesign.fillet", {"object": body, "edges": edges, "radius": 3})
        for plane, holes in (("XY", top_holes), ("YZ", side_holes)):
            if holes:
                geometry = [circle(c, 4) for c in holes]
                hole = self.call(
                    "sketch.create", {"body": body, "plane": plane, "offset": 5, "geometry": geometry}
                )["name"]
                self.call("partdesign.pocket", {"sketch": hole, "through_all": True})
        return self.save_and_close(placement, body)

    def test_good_p2_passes(self):
        verdict = self.check("P2", self.build_p2())
        self.assertEqual(self.failing(verdict), [])
        self.assertTrue(verdict["pass"])
        names = [c["name"] for c in verdict["checks"]]
        self.assertEqual(names, ["file", "valid", "solids", "volume", "bbox", "radius_4", "radius_3", "hole_positions"])

    def test_p2_with_both_holes_on_one_leg_fails_hole_positions(self):
        verdict = self.check("P2", self.build_p2(top_holes=((20, -20), (20, -60)), side_holes=()))
        self.assertEqual(self.failing(verdict), ["hole_positions"])

    def test_p2_holes_on_the_inner_flat_face_centres_fail_hole_positions(self):
        # The other reading of "centred on the leg" (22.5 / 27.5), not the one the user accepted (L13).
        verdict = self.check("P2", self.build_p2(top_holes=((22.5, -40),), side_holes=((-40, 27.5),)))
        self.assertEqual(self.failing(verdict), ["hole_positions"])

    def test_p2_turned_and_moved_passes(self):
        verdict = self.check("P2", self.build_p2(placement=TURNED))
        self.assertEqual(self.failing(verdict), [])

    def test_p2_tilted_keeps_counts_and_positions(self):
        verdict = self.check("P2", self.build_p2(placement=TILTED))
        # Only the bbox check uses world axes (sorted world extents); counts and positions use the part frame.
        self.assertEqual(self.failing(verdict), ["bbox"])

    def test_good_p3_passes(self):
        verdict = self.check("P3", self.build_p3())
        self.assertEqual(self.failing(verdict), [])
        self.assertTrue(verdict["pass"])
        names = [c["name"] for c in verdict["checks"]]
        self.assertIn("bolt_circle", names)

    def test_p3_on_wrong_bolt_circle_fails_only_bolt_circle(self):
        verdict = self.check("P3", self.build_p3(pcd=40))
        self.assertEqual(self.failing(verdict), ["bolt_circle"])
        bolt = [c for c in verdict["checks"] if c["name"] == "bolt_circle"][0]
        self.assertEqual(bolt["actual"], [20.0, 20.0, 20.0, 20.0])

    def test_without_body_uses_visible_solids_only(self):
        doc = self.doc
        plate = doc.addObject("Part::Box", "Plate")
        plate.Length, plate.Width, plate.Height = 100, 60, 8
        hidden = doc.addObject("Part::Box", "Hidden")
        hidden.Placement.Base = App.Vector(500, 0, 0)
        hidden.Visibility = False
        doc.recompute()
        verdict = self.check("P1", self.save_and_close())
        by_name = {c["name"]: c for c in verdict["checks"]}
        self.assertTrue(by_name["bbox"]["pass"])
        self.assertTrue(by_name["solids"]["pass"])
        self.assertFalse(by_name["volume"]["pass"])
        self.assertFalse(verdict["pass"])

    def test_missing_file_fails_file_check(self):
        verdict = self.check("P1", os.path.join(self.tmp, "absent.FCStd"))
        self.assertFalse(verdict["pass"])
        self.assertEqual(self.failing(verdict), ["file"])

    def test_unknown_part_is_rejected(self):
        with self.assertRaises(ValueError) as cm:
            self.checker.check("P9", os.path.join(self.tmp, "absent.FCStd"))
        self.assertIn("P1, P2, P3", str(cm.exception))

    def test_run_prints_json_verdict_and_returns_exit_code(self):
        path = self.build_p1(holes=())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.checker.run("P1", path)
        self.assertEqual(code, 1)
        verdict = json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertEqual(verdict["part"], "P1")
        self.assertFalse(verdict["pass"])
        self.assertIn("radius_3", self.failing(verdict))

    # The CLI as FreeCADCmd runs it: ``freecadcmd tools/check_part.py <part> <file>``.

    def load_as(self, argv):
        """Load the checker under FreeCADCmd's module name for it; return (os._exit code or None, stdout)."""
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), mock.patch("os._exit", side_effect=_raise_exit), \
                contextlib.redirect_stdout(out):
            try:
                load_checker("check_part")
            except _Exit as exc:
                return exc.code, out.getvalue()
        return None, out.getvalue()

    def run_script(self, *args):
        """FreeCADCmd's argv for this suite, with the checker script in place of run_tests.py."""
        index = [os.path.basename(a) for a in sys.argv].index("run_tests.py")
        return self.load_as(sys.argv[:index] + [CHECKER] + list(args))

    def test_import_as_check_part_does_not_exit(self):
        self.assertEqual(self.load_as(list(sys.argv)), (None, ""))

    def test_bad_arguments_print_usage_and_exit_2(self):
        for args in ((), ("P1",), ("P9", "part.FCStd"), ("P1", "part.FCStd", "extra")):
            with self.subTest(args=args):
                self.assertEqual(self.run_script(*args), (2, USAGE))

    def test_missing_file_prints_failing_verdict_and_exits_1(self):
        path = os.path.join(self.tmp, "absent.FCStd")
        code, out = self.run_script("P1", path)
        self.assertEqual(code, 1)
        verdict = json.loads(out)
        self.assertEqual((verdict["part"], verdict["pass"]), ("P1", False))
        self.assertEqual([c["name"] for c in verdict["checks"]], ["file"])

    def test_good_part_prints_passing_verdict_and_exits_0(self):
        code, out = self.run_script("P1", self.build_p1())
        self.assertEqual(code, 0)
        verdict = json.loads(out)
        self.assertEqual((verdict["part"], verdict["pass"]), ("P1", True))


FRAME_CHECKS = ["file", "maxproframe", "pieces", "miters", "lengths", "bom", "cut_list"]


class FrameWithoutMaxProFrameTest(CheckerCase):
    """P4 needs MaxProFrame's describe hook: without it the verdict fails and says so (CI has no MaxProFrame)."""

    def test_p4_without_maxproframe_fails_and_says_so(self):
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        path = self.save_and_close()
        with mock.patch.dict(sys.modules, {pilot.ADAPTER: None}):
            verdict = self.check("P4", path)
        self.assertFalse(verdict["pass"])
        self.assertEqual([c["name"] for c in verdict["checks"]], ["file", "maxproframe"])
        self.assertEqual(self.failing(verdict), ["maxproframe"])
        actual = self.by_name(verdict, "maxproframe")["actual"]
        self.assertTrue(actual.startswith("MaxProFrame cannot be imported: ModuleNotFoundError: "), actual)


@unittest.skipIf(pilot.MISSING, pilot.MISSING)
class FrameCheckTest(CheckerCase):
    """P4: the worked example's frame, built through the registry as the agent builds it."""

    def build_frame(self, height=400, square=()):
        """The frame on a 600 x ``height`` path; the profiles in ``square`` keep square ends; BOM and cut list."""
        self.call("batch", pilot.path_block(height=height))
        corners = [corner for corner in pilot.CORNERS if corner[0] not in square]
        pieces = [name if name in square else name + "_Mt" for name, _before, _after in pilot.CORNERS]
        bom = {"command": "maxproframe.make_bom", "params": {"objects": pieces, "cut_list": True}}
        self.call("batch", {"steps": [pilot.PROFILE_STEP] + [pilot.miter_step(*c) for c in corners] + [bom]})
        return self.save_and_close()

    def test_good_frame_passes(self):
        verdict = self.check("P4", self.build_frame())
        self.assertEqual(self.failing(verdict), [])
        self.assertTrue(verdict["pass"])
        self.assertEqual(verdict["part"], "P4")
        self.assertEqual([c["name"] for c in verdict["checks"]], FRAME_CHECKS)
        self.assertEqual(self.by_name(verdict, "pieces")["actual"], 4)
        self.assertEqual(self.by_name(verdict, "miters")["actual"], [])
        self.assertEqual(self.by_name(verdict, "lengths")["actual"], [440.0, 440.0, 640.0, 640.0])

    def test_frame_with_a_butt_corner_fails_the_miter_check(self):
        verdict = self.check("P4", self.build_frame(square=("Profile_002",)))
        self.assertFalse(verdict["pass"])
        # The square piece also keeps its path length, so the lengths fail too; the sheets still match the pieces.
        self.assertEqual(self.failing(verdict), ["lengths", "miters"])
        self.assertEqual(self.by_name(verdict, "miters")["actual"], [
            "Profile_002: end A has no treatment; expected one miter of 45.0°",
            "Profile_002: end B has no treatment; expected one miter of 45.0°",
        ])

    def test_frame_of_the_wrong_size_fails_the_lengths_check(self):
        verdict = self.check("P4", self.build_frame(height=410))
        self.assertEqual(self.failing(verdict), ["lengths"])
        lengths = self.by_name(verdict, "lengths")
        self.assertEqual(lengths["expected"], [440.0, 440.0, 640.0, 640.0])
        self.assertEqual(lengths["actual"], [450.0, 450.0, 640.0, 640.0])
