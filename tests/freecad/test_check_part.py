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
import types
import unittest
from unittest import mock

import FreeCAD as App

import _frame_support as frame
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


FRAME_CHECKS = ["file", "maxproframe", "describe", "pieces", "tube", "miters", "lengths", "bom", "cut_list"]
# The P4 prompt's 40x40x3 square hollow tube, as MaxProFrame's catalog names it (describe's family and size).
TUBE = "Square Hollow 40x3.0"
FRAME_LENGTHS = [440.0, 440.0, 640.0, 640.0]
# The column titles create_bom writes (MaxProFrame freecad/maxproframe/create_bom.py, make_bom and make_cut_list).
BOM_TITLES = ["Parent", "ID", "Family", "SizeName", "Length", "CutAngle1", "CutAngle2", "Ends", "Drill/Cutout",
              "Quantity", "Material", "ApproxWeight", "Price/U", "Name"]
CUT_LIST_TITLES = ["Material", "Stock", "CutPart ID", "Length", "CutAngle1", "CutAngle2", "Ends", "Quantity"]
MITER = [{"type": "miter", "angle": 45.0}]


def add_sheet(doc, name, rows):
    """A Spreadsheet::Sheet ``name`` holding ``rows`` (rows[0] is row 1, rows[r][0] column A; "" leaves a cell empty)."""
    sheet = doc.addObject("Spreadsheet::Sheet", name)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            if text != "":
                sheet.set("%s%d" % (chr(ord("A") + c), r + 1), text)
    return sheet


def add_bom(doc, pieces, name="BOM"):
    """A BOM laid out as create_bom writes it: one row per (length, quantity) of ``pieces``, then a legend row."""
    rows = [["Profiles"], BOM_TITLES]
    for index, (length, quantity) in enumerate(pieces):
        rows.append(["Frame", "", "Square Hollow", "40x3.0", length, "'45,0", "'45,0", "'/\\", "", quantity, "",
                     "", "", "Piece%d" % index])
    rows += [[], ["Legend"], ["'+", "Compound cut"]]
    return add_sheet(doc, name, rows)


def add_cut_list(doc, pieces, name="CutList"):
    """A cut list laid out as create_bom writes it: a bar title on the first piece row, then stock statistics."""
    rows = [CUT_LIST_TITLES]
    for index, (length, quantity) in enumerate(pieces):
        rows.append(["Steel / used = 2160,0, left = 3840,0" if index == 0 else "", "0", "", length, "'45,0", "'45,0",
                     "'/\\", quantity])
    rows += [[], ["Stock statistics", "Length Used", "Stock Used", "Stock Count"], ["Steel", "2160", "6000", "1"]]
    return add_sheet(doc, name, rows)


def piece(name, length=640.0, ends=None, unresolved=(), family="Square Hollow", size="40x3.0"):
    """A describe dict of a frame piece of the P4 tube: a miter of 45° at both ends unless ``ends`` says otherwise."""
    return {"name": name, "label": name, "family": family, "size": size, "length": length, "derived": [],
            "ends": ends if ends is not None else {"A": MITER, "B": MITER},
            "unresolved_treatments": list(unresolved)}


class FrameWithoutMaxProFrameTest(CheckerCase):
    """P4 needs MaxProFrame's describe hook: without it the verdict fails and says so (CI has no MaxProFrame)."""

    def test_the_checker_and_the_fixtures_name_the_same_adapter(self):
        self.assertEqual(self.checker.FRAME_ADAPTER, frame.ADAPTER)

    def test_p4_without_maxproframe_fails_and_says_so(self):
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        path = self.save_and_close()
        with mock.patch.dict(sys.modules, {self.checker.FRAME_ADAPTER: None}):
            verdict = self.check("P4", path)
        self.assertFalse(verdict["pass"])
        self.assertEqual([c["name"] for c in verdict["checks"]], ["file", "maxproframe"])
        self.assertEqual(self.failing(verdict), ["maxproframe"])
        actual = self.by_name(verdict, "maxproframe")["actual"]
        self.assertTrue(actual.startswith("MaxProFrame cannot be imported: ModuleNotFoundError: "), actual)


class FrameHelpersTest(CheckerCase):
    """The P4 helpers on describe dicts and real sheets: no MaxProFrame needed, so they run in CI."""

    def miters(self, ends=None, unresolved=()):
        return self.checker._miter_problems(piece("P", ends=ends, unresolved=unresolved), 45.0)

    def test_miter_problems_of_a_good_piece_is_empty(self):
        self.assertEqual(self.miters(), [])

    def test_miter_problems_name_a_butt_end(self):
        self.assertEqual(self.miters({"A": [], "B": MITER}), ["P: end A has no treatment; expected one miter of 45.0°"])

    def test_miter_problems_name_a_wrong_angle(self):
        self.assertEqual(self.miters({"A": MITER, "B": [{"type": "miter", "angle": 30.0}]}),
                         ["P: end B has miter 30°; expected one miter of 45.0°"])

    def test_miter_problems_name_a_missing_angle(self):
        for treatment in ({"type": "miter", "angle": None}, {"type": "miter"}):
            with self.subTest(treatment=treatment):
                self.assertEqual(self.miters({"A": [treatment], "B": MITER}),
                                 ["P: end A has miter without angle; expected one miter of 45.0°"])

    def test_miter_problems_name_an_unresolved_treatment(self):
        unresolved = [{"type": "notch", "reason": "the tool is gone"}]
        self.assertEqual(self.miters(unresolved=unresolved), ["P: unresolved notch: the tool is gone"])

    def test_miter_problems_name_missing_ends_and_unresolved_lists(self):
        junk = {"name": "P", "length": 640.0, "derived": []}
        self.assertEqual(self.checker._miter_problems(junk, 45.0), [
            "P: describe gave no list of treatments for end A",
            "P: describe gave no list of treatments for end B",
            "P: describe gave no list of unresolved_treatments",
        ])

    def tube(self, **tube):
        return self.checker._tube_problems(piece("P", **tube), self.checker.EXPECTED["P4"]["frame"]["tube"])

    def test_tube_problems_of_the_p4_tube_is_empty(self):
        self.assertEqual(self.tube(), [])

    def test_tube_problems_name_another_family_or_size(self):
        for tube, found in (({"family": "Rectangular Hollow", "size": "40x20x2"}, "Rectangular Hollow 40x20x2"),
                            ({"size": "40x2.0"}, "Square Hollow 40x2.0"),
                            ({"family": "Square", "size": "40"}, "Square 40")):
            with self.subTest(tube=tube):
                self.assertEqual(self.tube(**tube), ["P: %s" % found])

    def test_number_reads_a_decimal_comma_and_a_leading_quote(self):
        for text, number in (("640,5", 640.5), ("'45,0", 45.0), ("440", 440.0), ("abc", None), ("", None),
                             ("nan", None), ("inf", None)):
            with self.subTest(text=text):
                self.assertEqual(self.checker._number(text), number)

    def test_sheet_lengths_count_each_row_quantity_times(self):
        bom = add_bom(self.doc, [("640", "2"), ("440,0", "1"), ("440", "1")])
        cut_list = add_cut_list(self.doc, [("640", "2"), ("440", "2")])
        self.doc.recompute()
        self.assertEqual(self.checker._sheet_lengths(bom, self.checker.BOM_LAYOUT), (FRAME_LENGTHS, []))
        self.assertEqual(self.checker._sheet_lengths(cut_list, self.checker.CUT_LIST_LAYOUT), (FRAME_LENGTHS, []))

    def test_sheet_lengths_report_a_bad_quantity(self):
        # The bad row is the second piece row: row 4 of the BOM (two title rows), row 3 of the cut list (one).
        for add, layout, row in ((add_bom, self.checker.BOM_LAYOUT, 4),
                                 (add_cut_list, self.checker.CUT_LIST_LAYOUT, 3)):
            for quantity in ("", "0", "-1", "two", "1.5"):
                with self.subTest(sheet=add.__name__, quantity=quantity):
                    sheet = add(self.doc, [("640", "3"), ("440", quantity)], name="Sheet")
                    self.doc.recompute()
                    self.assertEqual(self.checker._sheet_lengths(sheet, layout), (
                        [640.0, 640.0, 640.0],
                        ["%s row %d: Quantity %r is not a whole number of at least 1" % (sheet.Label, row, quantity)],
                    ))
                    self.doc.removeObject(sheet.Name)

    def test_cut_list_lengths_ignore_rows_left_of_the_angles(self):
        # Stock statistics fill A:D (a count under Length), the legend A:B, separators nothing: not piece rows.
        rows = [CUT_LIST_TITLES, ["Steel / used = 640,0, left = 5360,0", "0", "", "640", "'45,0", "'45,0", "", "1"],
                [], ["Stock statistics", "Length Used", "Stock Used", "Stock Count"], ["Steel", "640", "6000", "1"],
                [], ["Legend"], ["'+", "Compound cut"]]
        sheet = add_sheet(self.doc, "CutList", rows)
        self.doc.recompute()
        self.assertEqual(self.checker._sheet_lengths(sheet, self.checker.CUT_LIST_LAYOUT), ([640.0], []))

    def test_sheet_lengths_report_a_bad_length(self):
        cut_list = add_cut_list(self.doc, [("640", "2"), ("x440", "2")])
        self.doc.recompute()
        self.assertEqual(self.checker._sheet_lengths(cut_list, self.checker.CUT_LIST_LAYOUT), (
            [640.0, 640.0], ["CutList row 3: Length 'x440' is not a number"]))

    def test_sheet_lengths_ignore_an_unrelated_sheet(self):
        titles = ["Part", "Stock", "Width", "Size", "Weight", "Angle", "Note", "Count", "Owner", "Price", "Grade",
                  "Finish", "Supplier", "Code"]
        rows = [titles[:8], titles, ["a", "b", "c", "640", "640", "f", "g", "1", "i", "1", "k", "l", "m", "n"]]
        sheet = add_sheet(self.doc, "Notes", rows)
        self.doc.recompute()
        for layout in (self.checker.BOM_LAYOUT, self.checker.CUT_LIST_LAYOUT):
            with self.subTest(layout=layout):
                self.assertIsNone(self.checker._sheet_lengths(sheet, layout))


class FrameWithFakeDescribeTest(CheckerCase):
    """P4 end to end on a saved file, with a fake MaxProFrame adapter: four pieces, their sheets, odd objects."""

    def frame(self, bom=True, cut_list=True, lengths=(640.0, 440.0, 640.0, 440.0), sheet_lengths=None, odd=None):
        """The saved file and the fake describe: Piece0..3 of ``lengths``, "Odd" described by ``odd`` if given."""
        described = {"Piece%d" % i: piece("Piece%d" % i, length) for i, length in enumerate(lengths)}
        for name in described:
            self.doc.addObject("Part::Box", name)
        rows = [("%g" % length, "1") for length in (sheet_lengths or lengths)]
        if bom:
            add_bom(self.doc, rows)
        if cut_list:
            add_cut_list(self.doc, rows)
        if odd is not None:
            self.doc.addObject("Part::Box", "Odd")
        self.doc.recompute()
        path = self.save_and_close()

        def describe(obj, sub=None, *, doc=None):
            if obj.Name == "Odd":
                return odd(obj)
            return described.get(obj.Name, {"name": obj.Name, "label": obj.Label})

        return path, types.SimpleNamespace(describe=describe)

    def check_with(self, path, adapter):
        with mock.patch.dict(sys.modules, {self.checker.FRAME_ADAPTER: adapter}):
            return self.check("P4", path)

    def test_a_good_frame_passes(self):
        verdict = self.check_with(*self.frame())
        self.assertEqual(self.failing(verdict), [])
        self.assertEqual([c["name"] for c in verdict["checks"]], FRAME_CHECKS)
        self.assertEqual(self.by_name(verdict, "bom")["actual"], {"BOM": FRAME_LENGTHS})
        self.assertEqual(self.by_name(verdict, "cut_list")["actual"], {"CutList": FRAME_LENGTHS})

    def test_without_a_bom_sheet_the_bom_check_fails_and_says_so(self):
        verdict = self.check_with(*self.frame(bom=False))
        self.assertEqual(self.failing(verdict), ["bom"])
        self.assertEqual(self.by_name(verdict, "bom")["actual"], "no bom sheet")

    def test_without_a_cut_list_sheet_the_cut_list_check_fails_and_says_so(self):
        verdict = self.check_with(*self.frame(cut_list=False))
        self.assertEqual(self.failing(verdict), ["cut_list"])
        self.assertEqual(self.by_name(verdict, "cut_list")["actual"], "no cut-list sheet")

    def test_sheets_whose_lengths_differ_from_the_pieces_fail(self):
        verdict = self.check_with(*self.frame(sheet_lengths=(640.0, 440.0, 650.0, 440.0)))
        self.assertEqual(self.failing(verdict), ["bom", "cut_list"])
        bom = self.by_name(verdict, "bom")
        self.assertEqual((bom["expected"], bom["actual"]), (FRAME_LENGTHS, {"BOM": [440.0, 440.0, 640.0, 650.0]}))

    def test_a_frame_of_another_tube_fails_the_tube_check_naming_both(self):
        verdict = self.check_with(*self.frame(lengths=(640.0, 440.0, 640.0), sheet_lengths=FRAME_LENGTHS,
                                              odd=lambda obj: piece("Odd", 440.0, size="40x2.0")))
        self.assertFalse(verdict["pass"])
        self.assertEqual(self.failing(verdict), ["tube"])
        tube = self.by_name(verdict, "tube")
        self.assertEqual((tube["expected"], tube["actual"]), (TUBE, ["Odd: Square Hollow 40x2.0"]))

    def test_a_describe_that_raises_is_a_failing_check(self):
        def odd(obj):
            raise RuntimeError("boom")

        verdict = self.check_with(*self.frame(odd=odd))
        self.assertEqual(self.failing(verdict), ["describe"])
        self.assertEqual(self.by_name(verdict, "describe")["actual"], ["Odd: describe raised RuntimeError: boom"])
        self.assertEqual(self.by_name(verdict, "pieces")["actual"], 4)

    def test_a_describe_that_returns_a_non_dict_is_a_failing_check(self):
        verdict = self.check_with(*self.frame(odd=lambda obj: 42))
        self.assertEqual(self.failing(verdict), ["describe"])
        self.assertEqual(self.by_name(verdict, "describe")["actual"], ["Odd: describe returned int, not a dict"])

    def test_a_describe_with_a_length_but_no_derived_is_a_failing_check(self):
        verdict = self.check_with(*self.frame(odd=lambda obj: {"name": "Odd", "length": 640.0}))
        self.assertEqual(self.failing(verdict), ["describe"])
        self.assertEqual(self.by_name(verdict, "describe")["actual"],
                         ["Odd: describe gave a length but no list of derived"])

    def test_a_piece_whose_length_is_not_a_number_fails_and_says_so(self):
        verdict = self.check_with(*self.frame(lengths=(640.0, 440.0, 640.0), sheet_lengths=FRAME_LENGTHS,
                                              odd=lambda obj: piece("Odd", "long")))
        self.assertEqual(self.failing(verdict), ["bom", "cut_list", "describe", "lengths"])
        self.assertEqual(self.by_name(verdict, "describe")["actual"],
                         ["Odd: describe gave the length 'long', not a number"])
        self.assertEqual(self.by_name(verdict, "lengths")["actual"], [440.0, 640.0, 640.0, None])

    def test_a_piece_without_ends_fails_the_miter_check(self):
        verdict = self.check_with(*self.frame(lengths=(640.0, 440.0, 640.0), sheet_lengths=FRAME_LENGTHS,
                                              odd=lambda obj: {"name": "Odd", "family": "Square Hollow",
                                                               "size": "40x3.0", "length": 440.0, "derived": []}))
        self.assertEqual(self.failing(verdict), ["miters"])
        self.assertEqual(self.by_name(verdict, "miters")["actual"], [
            "Odd: describe gave no list of treatments for end A",
            "Odd: describe gave no list of treatments for end B",
            "Odd: describe gave no list of unresolved_treatments",
        ])

    def test_an_unexpected_error_is_a_failing_check_naming_the_object(self):
        class Ends(dict):
            def get(self, *args):
                raise RuntimeError("broken ends")

        def odd(obj):
            return dict(piece("Odd", 440.0), ends=Ends())

        verdict = self.check_with(*self.frame(lengths=(640.0, 440.0, 640.0), sheet_lengths=FRAME_LENGTHS, odd=odd))
        self.assertFalse(verdict["pass"])
        self.assertIn("frame", self.failing(verdict))
        self.assertEqual(self.by_name(verdict, "frame")["actual"], "Odd: RuntimeError: broken ends")


@unittest.skipIf(frame.MISSING, frame.MISSING)
class FrameCheckTest(CheckerCase):
    """P4: the worked example's frame, built through the registry as the agent builds it."""

    def build_frame(self, height=400, square=(), size="40x3.0"):
        """The frame on a 600 x ``height`` path of Square Hollow ``size``; the profiles in ``square`` keep square ends;
        BOM and cut list."""
        self.call("batch", frame.path_block(height=height))
        corners = [corner for corner in frame.CORNERS if corner[0] not in square]
        pieces = [name if name in square else name + "_Mt" for name, _before, _after in frame.CORNERS]
        bom = {"command": "maxproframe.make_bom", "params": {"objects": pieces, "cut_list": True}}
        profile = dict(frame.PROFILE_STEP, params=dict(frame.PROFILE_STEP["params"], size=size))
        self.call("batch", {"steps": [profile] + [frame.miter_step(*c) for c in corners] + [bom]})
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

    def test_frame_of_a_thinner_tube_fails_the_tube_check(self):
        verdict = self.check("P4", self.build_frame(size="40x2.0"))
        self.assertEqual(self.failing(verdict), ["tube"])
        tube = self.by_name(verdict, "tube")
        self.assertEqual(tube["expected"], TUBE)
        self.assertEqual(tube["actual"], ["%s_Mt: Square Hollow 40x2.0" % name for name, _b, _a in frame.CORNERS])
