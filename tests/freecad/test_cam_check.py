# SPDX-License-Identifier: LGPL-3.0-only
"""cam.sanity, cam.inspect and cam.simulate (wave 4, T9, odd/tasks/wave4-cam.md)."""

import math
import os
import shutil
import tempfile
import webbrowser
from unittest import mock

from freecad.maxfcagent.tools import cam_common

from _cam_support import CamTestCase
from _support import outside_folder

# The 5 mm endmill clears the 15x20 top pocket (rounded corners) from the stock top (11) to its floor (6).
POCKET_REMOVED = (15 * 20 - 4 * (2.5**2 - math.pi * 2.5**2 / 4)) * 5
# An outside profile of the 10 mm hole sweeps the ring r 5..10 from the stock top down to z 0.
RING_REMOVED = math.pi * (10**2 - 5**2) * 11
# A G81 with the 5 mm endmill into the hole, z 11 down to 0.
DRILL_REMOVED = math.pi * 2.5**2 * 11


class CamCheckCase(CamTestCase):
    def op(self, op_type, base=None, label=None, cutting=True, **props):
        def configure(op):
            if base is not None:
                op.Base = [(self.job.Model.Group[0], [base])]
            for name, value in props.items():
                setattr(op, name, value)

        return cam_common.create_operation(self.job, op_type, "test", "", label=label, configure=configure,
                                           cutting=cutting)  # fmt: skip

    def pocket(self):
        return self.op("PocketShape", self.face((0, 0, 1), 6), "Pocket")

    def ring(self):
        return self.op("Profile", self.hole_wall(), "Ring")


class SanityTest(CamCheckCase):
    def test_squawks_are_returned_without_changing_the_document(self):
        self.pocket()
        before = self.snapshot()
        result = self.call("cam.sanity", {})
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result["job"], self.job.Name)
        notes = {s["note"]: s["type"] for s in result["squawks"]}
        self.assertEqual(notes["Tool Controller 'TC: 5mm Endmill' has no feedrate"], "WARNING")
        self.assertEqual(result["critical"], len([s for s in result["squawks"] if s["type"] in ("WARNING", "CAUTION")]))
        self.assertGreater(result["critical"], 0)
        self.assertNotIn("report", result)

    def test_html_report_is_written_through_the_path_check_and_never_opened(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-cam-sanity-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "setup.html")
        opened = []
        with mock.patch.object(webbrowser, "open", lambda *a, **k: opened.append(a)), \
                mock.patch.object(webbrowser, "open_new", lambda *a, **k: opened.append(a)), \
                mock.patch.object(webbrowser, "open_new_tab", lambda *a, **k: opened.append(a)):  # fmt: skip
            result = self.call("cam.sanity", {"path": path})
            self.assertUnchanged("cam.sanity", {"path": path}, "invalid_params", "params.path", ["overwrite"])
            again = self.call("cam.sanity", {"path": path, "overwrite": True})
        self.assertEqual(opened, [])
        self.assertEqual(os.listdir(folder), ["setup.html"])  # no images or other files next to it
        with open(path, encoding="utf-8") as handle:
            html = handle.read()
        self.assertIn("<html", html.lower())
        self.assertIn("has no feedrate", html)
        self.assertEqual(result["report"], {"path": path, "bytes": os.path.getsize(path)})
        self.assertEqual(again["report"]["path"], path)

    def test_bad_report_paths_and_jobs_name_the_field(self):
        for params, code, path, words in (
            ({"path": "report.html"}, "invalid_params", "params.path", ["absolute"]),
            ({"path": os.path.join(tempfile.gettempdir(), "report.txt")}, "invalid_params", "params.path", [".html"]),
            ({"path": os.path.join(tempfile.gettempdir(), "nonexistent-maxfc", "report.html")}, "invalid_params",
             "params.path", ["does not exist"]),
            ({"path": os.path.join(outside_folder(self), "report.html")}, "invalid_params", "params.path",
             ["is outside the folders MaxFCAgent may use"]),
            ({"job": "Jb"}, "bad_reference", "params.job", [self.job.Name]),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("cam.sanity", params, code, path, words)


class InspectTest(CamCheckCase):
    def test_one_operation_gives_its_gcode_read_only(self):
        pocket = self.pocket()
        before = self.snapshot()
        result = self.call("cam.inspect", {"operation": "Pocket"})
        self.assertEqual(self.snapshot(), before)
        lines = pocket.Path.toGCode().splitlines()
        self.assertEqual(result["text"].splitlines(), lines)
        self.assertEqual((result["operation"], result["lines"], result["offset"], result["truncated"]),
                         (pocket.Name, len(lines), 0, False))  # fmt: skip
        self.assertEqual(result["commands"], len(pocket.Path.Commands))
        self.assertGreater(result["moves"], 0)

    def test_whole_job_adds_tool_changes_and_skips_inactive_operations(self):
        pocket, ring = self.pocket(), self.ring()
        ring.Active = False
        result = self.call("cam.inspect", {})
        tc = self.job.Tools.Group[0].Path.toGCode().splitlines()
        self.assertEqual(result["text"].splitlines(), tc + pocket.Path.toGCode().splitlines())
        self.assertEqual((result["operations"], result["skipped"]), ([pocket.Name], [ring.Name]))

    def test_output_is_bounded_by_offset_and_limit(self):
        pocket = self.pocket()
        lines = pocket.Path.toGCode().splitlines()
        result = self.call("cam.inspect", {"operation": pocket.Name, "offset": 2, "limit": 5})
        self.assertEqual(result["text"].splitlines(), lines[2:7])
        self.assertEqual((result["lines"], result["truncated"], result["next_offset"]), (len(lines), True, 7))
        self.assertUnchanged("cam.inspect", {"operation": pocket.Name, "offset": len(lines)}, "invalid_params",
                             "params.offset", [str(len(lines))])  # fmt: skip
        self.assertUnchanged("cam.inspect", {"operation": pocket.Name, "limit": 5000}, "invalid_params", "params.limit")

    def test_unknown_operation_and_empty_job_say_what_to_do(self):
        self.assertUnchanged("cam.inspect", {}, "invalid_params", "params.job", ["no active operations"])
        pocket = self.pocket()
        err = self.assertUnchanged("cam.inspect", {"operation": "Pockt"}, "bad_reference", "params.operation")
        self.assertIn(pocket.Name, err.details["options"])


class SimulateTest(CamCheckCase):
    def test_removed_volume_matches_the_material_each_operation_cuts(self):
        pocket, ring = self.pocket(), self.ring()
        drill = self.op("Drilling", self.hole_wall(), "Drill")
        before = self.snapshot()
        result = self.call("cam.simulate", {})
        self.assertEqual(self.snapshot(), before)
        ops = {o["name"]: o for o in result["operations"]}
        self.assertEqual(list(ops), [pocket.Name, ring.Name, drill.Name])
        for name, expected in ((pocket.Name, POCKET_REMOVED), (ring.Name, RING_REMOVED), (drill.Name, DRILL_REMOVED)):
            with self.subTest(op=name):
                self.assertAlmostEqual(ops[name]["removed_volume"], expected, delta=0.06 * expected)
        self.assertAlmostEqual(result["removed_volume"], sum(o["removed_volume"] for o in result["operations"]), 3)
        self.assertAlmostEqual(result["remaining_volume"], result["stock_volume"] - result["removed_volume"], 3)
        self.assertAlmostEqual(result["resolution"], 0.052, 6)  # 0.1 % of the 52 mm stock side
        # The pocket and the drill cut exactly to the model; the ring (outside the hole) cuts into it down to z 0.
        self.assertEqual([g["name"] for g in result["gouges"]], [ring.Name])
        self.assertAlmostEqual(result["gouges"][0]["max_depth"], 10, delta=0.1)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("Ring (%s) gouges the model" % ring.Name, result["warnings"][0])

    def test_named_operations_coarser_resolution_and_an_operation_that_cuts_air(self):
        ring = self.ring()
        air = self.op("Custom", label="Air", cutting=False, Gcode=["G0 X0 Y0 Z30", "G1 X40 Y40 Z30"])
        result = self.call("cam.simulate", {"operations": ["Air", "Ring"], "resolution": 0.5})
        self.assertEqual([o["name"] for o in result["operations"]], [air.Name, ring.Name])
        self.assertEqual(result["operations"][0]["removed_volume"], 0)
        self.assertAlmostEqual(result["operations"][1]["removed_volume"], RING_REMOVED, delta=0.15 * RING_REMOVED)
        self.assertEqual(len(result["warnings"]), 2)
        self.assertIn("Air", result["warnings"][0])
        self.assertIn("Ring (%s) gouges the model" % ring.Name, result["warnings"][1])

    def test_an_operation_that_cuts_into_the_model_reports_a_gouge(self):
        pocket = self.pocket()
        # A 5 mm endmill plunge at (25, 5), into the block top (z 10) down to z 7.
        plunge = self.op("Custom", label="Plunge", Gcode=["G0 X25 Y5 Z15", "G1 X25 Y5 Z7", "G0 X25 Y5 Z15"])
        before = self.snapshot()
        result = self.call("cam.simulate", {"resolution": 0.3})
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(result["gouges"]), 1)
        gouge = result["gouges"][0]
        self.assertEqual((gouge["name"], gouge["label"]), (plunge.Name, "Plunge"))
        # The 0.3 mm cells of the 5 mm plunge, give or take a cell around its rim.
        self.assertGreater(gouge["samples"], math.pi * (2.5 - 0.3) ** 2 / 0.3**2)
        self.assertLess(gouge["samples"], math.pi * (2.5 + 0.3) ** 2 / 0.3**2)
        self.assertAlmostEqual(gouge["max_depth"], 3, delta=0.3)
        x, y, z = gouge["location"]
        self.assertLessEqual(math.hypot(x - 25, y - 5), 2.5)
        self.assertAlmostEqual(z, 7, delta=0.3)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("Plunge (%s) gouges the model" % plunge.Name, result["warnings"][0])
        self.assertEqual([o["name"] for o in result["operations"]], [pocket.Name, plunge.Name])

    def test_operations_that_cut_exactly_to_the_model_report_no_gouge(self):
        # 0.3 mm cells do not line up with the pocket walls (x 28, 43; y 15, 35): cells straddle each wall.
        self.pocket()
        self.op("Drilling", self.hole_wall(), "Drill")
        result = self.call("cam.simulate", {"resolution": 0.3})
        self.assertEqual((result["gouges"], result["warnings"]), ([], []))
        self.assertTrue(all(o["removed_volume"] > 0 for o in result["operations"]))

    def test_bad_calls_name_the_field(self):
        self.assertUnchanged("cam.simulate", {}, "invalid_params", "params.job", ["no active operations"])
        ring = self.ring()
        for params, code, path, words in (
            ({"operations": ["Rng"]}, "bad_reference", "params.operations[0]", [ring.Name]),
            ({"resolution": 0.001}, "invalid_params", "params.resolution", ["0.026"]),
            ({"resolution": 10}, "invalid_params", "params.resolution", ["5.2"]),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("cam.simulate", params, code, path, words)


class CatalogTest(CamCheckCase):
    def test_each_tool_has_an_example_and_is_found_by_search(self):
        for query, tool in (("cam sanity check squawks", "cam.sanity"), ("cam inspect operation gcode", "cam.inspect"),
                            ("cam simulate removed stock volume", "cam.simulate")):  # fmt: skip
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                self.assertIn("Example:", found["doc"])
