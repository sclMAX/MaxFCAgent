# SPDX-License-Identifier: LGPL-3.0-only
"""tools/check_part.py: the deterministic S9 reference-part checker (S2).

Parts are built through the registry, the same tools the agent uses, saved to a temp .FCStd, closed, and
checked from the file. The checker is loaded under its own module name so its script guard does not run.
"""

import contextlib
import importlib.util
import io
import json
import math
import os
import shutil
import tempfile

import FreeCAD as App

from _support import DocTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHECKER = os.path.join(ROOT, "tools", "check_part.py")


def load_checker():
    spec = importlib.util.spec_from_file_location("maxfcagent_check_part", CHECKER)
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


class CheckPartTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.checker = load_checker()
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-check-")

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def save_and_close(self):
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

    def edges_of_tip(self, body, keep):
        topo = self.call("shape.topology", {"object": body})
        return [e["name"] for e in topo["edges"] if e["curve"] == "Line" and keep(e["start"], e["end"])]

    def build_p1(self, holes=((10, 10), (90, 10), (10, 50), (90, 50))):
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
        return self.save_and_close()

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
        self.assertEqual(names, ["file", "valid", "solids", "volume", "bbox", "radius_3", "radius_5"])
        radius_3 = [c for c in verdict["checks"] if c["name"] == "radius_3"][0]
        self.assertEqual(radius_3["actual"], 4)

    def test_p1_missing_a_hole_fails_hole_count(self):
        verdict = self.check("P1", self.build_p1(holes=((10, 10), (90, 10), (10, 50))))
        self.assertFalse(verdict["pass"])
        # One hole is 226 mm3, 0.48 % of P1: inside the 0.5 % volume tolerance, so only the count catches it.
        self.assertEqual(self.failing(verdict), ["radius_3"])
        radius_3 = [c for c in verdict["checks"] if c["name"] == "radius_3"][0]
        self.assertEqual(radius_3["actual"], 3)

    def test_good_p2_passes(self):
        body = self.call("partdesign.body", {})["name"]
        profile = polygon([(0, 0), (40, 0), (40, 5), (5, 5), (5, 50), (0, 50)])
        sketch = self.call("sketch.create", {"body": body, "plane": "XZ", "geometry": profile})["name"]
        self.call("partdesign.pad", {"sketch": sketch, "length": 80})

        def bend(a, b):
            return abs(a[0] - 5) < 1e-6 and abs(a[2] - 5) < 1e-6 and abs(b[0] - 5) < 1e-6 and abs(b[2] - 5) < 1e-6

        edges = self.edges_of_tip(body, bend)
        self.assertEqual(len(edges), 1)
        self.call("partdesign.fillet", {"object": body, "edges": edges, "radius": 3})
        # XZ sketches have normal -Y, so the pad runs from y=0 to y=-80; holes go at y=-40.
        top = self.call(
            "sketch.create", {"body": body, "plane": "XY", "offset": 5, "geometry": [circle((22.5, -40), 4)]}
        )["name"]
        self.call("partdesign.pocket", {"sketch": top, "through_all": True})
        side = self.call(
            "sketch.create", {"body": body, "plane": "YZ", "offset": 5, "geometry": [circle((-40, 27.5), 4)]}
        )["name"]
        self.call("partdesign.pocket", {"sketch": side, "through_all": True})
        verdict = self.check("P2", self.save_and_close())
        self.assertEqual(self.failing(verdict), [])
        self.assertTrue(verdict["pass"])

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
