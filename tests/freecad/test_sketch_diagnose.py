# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 1 T12: sketch.diagnose returns the solver and validation state of a sketch as data, read-only."""

import json

import FreeCAD as App
import Part
import Sketcher
from _support import DocTestCase, rectangle_sketch

from freecad.maxfcagent import schema

V = App.Vector


class SketchDiagnoseTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def create(self, geometry, constraints=()):
        params = {"body": self.body, "plane": "XY", "geometry": geometry, "constraints": list(constraints)}
        return self.doc.getObject(self.call("sketch.create", params)["name"])

    def lines(self, *segments):
        """A sketch of raw line segments built with the FreeCAD API, no constraints."""
        sketch = self.create([])
        for start, end in segments:
            sketch.addGeometry(Part.LineSegment(V(*start, 0), V(*end, 0)))
        return sketch

    def diagnose(self, sketch):
        """sketch.diagnose on a recomputed sketch; asserts the call changed nothing."""
        self.doc.recompute()
        before = self.snapshot(), sketch.Content, list(sketch.State)
        result = self.call("sketch.diagnose", {"sketch": sketch.Name})
        self.assertEqual((self.snapshot(), sketch.Content, list(sketch.State)), before)
        self.assertEqual(result["name"], sketch.Name)
        return result

    def test_fully_constrained_rectangle(self):
        params = rectangle_sketch(30, 20)
        params["geometry"].append({"type": "circle", "center": [15, 10], "radius": 3, "construction": True})
        params["constraints"] += [{"type": "lock", "geo1": 4, "pos1": "center"}, {"type": "radius", "geo1": 4, "value": 3}]
        result = self.diagnose(self.create(params["geometry"], params["constraints"]))
        self.assertEqual(result["dof"], 0)
        self.assertTrue(result["fully_constrained"])
        self.assertEqual(result["solver"], "ok")
        self.assertFalse(result["needs_recompute"])
        for key in ("conflicting", "redundant", "partially_redundant", "malformed", "under_constrained",
                    "open_vertices", "missing_coincidences", "degenerate"):
            self.assertEqual(result[key], [], key)
        self.assertEqual(result["geometry"], {"count": 5, "construction": [4], "external": 0})
        self.assertEqual(result["wires"], {"count": 1, "closed": 1})
        self.assertTrue(result["closed_profile"])

    def test_unconstrained_line(self):
        result = self.diagnose(self.create([{"type": "line", "start": [0, 0], "end": [10, 0]}]))
        self.assertEqual(result["dof"], 4)
        self.assertFalse(result["fully_constrained"])
        self.assertEqual(result["solver"], "ok")
        self.assertEqual(result["under_constrained"], [0])
        self.assertEqual(result["open_vertices"], [[0, 0], [10, 0]])
        self.assertEqual(result["wires"], {"count": 1, "closed": 0})
        self.assertFalse(result["closed_profile"])

    def test_conflicting_constraints_are_listed(self):
        sketch = self.lines(((0, 0), (10, 0)))
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10))
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 12))
        sketch.renameConstraint(1, "long")
        result = self.diagnose(sketch)
        self.assertEqual(result["solver"], "conflicting")
        self.assertFalse(result["fully_constrained"])
        self.assertEqual(
            result["conflicting"],
            [
                {"index": 0, "type": "distance", "geometry": [{"geo": 0, "pos": "edge"}]},
                {"index": 1, "name": "long", "type": "distance", "geometry": [{"geo": 0, "pos": "edge"}]},
            ],
        )
        self.assertEqual(result["redundant"], [])

    def test_redundant_constraints_are_listed(self):
        sketch = self.lines(((0, 0), (10, 0)))
        sketch.addConstraint([Sketcher.Constraint("Horizontal", 0), Sketcher.Constraint("Horizontal", 0)])
        result = self.diagnose(sketch)
        self.assertEqual(result["solver"], "redundant")
        self.assertEqual(result["redundant"], [{"index": 1, "type": "horizontal", "geometry": [{"geo": 0, "pos": "edge"}]}])
        self.assertEqual(result["conflicting"], [])
        self.assertEqual(result["dof"], 3)

    def test_open_profile_lists_open_vertices(self):
        sketch = self.lines(((0, 0), (10, 0)), ((10, 0), (10, 5)))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        result = self.diagnose(sketch)
        self.assertEqual(result["open_vertices"], [[0, 0], [10, 5]])
        self.assertEqual(result["missing_coincidences"], [])
        self.assertEqual(result["wires"], {"count": 1, "closed": 0})
        self.assertFalse(result["closed_profile"])

    def test_touching_ends_without_coincident_are_a_missing_coincidence(self):
        sketch = self.lines(((0, 0), (10, 0)), ((10, 0), (10, 5)), ((10, 5), (0, 0)))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        result = self.diagnose(sketch)
        self.assertEqual(
            result["missing_coincidences"], [{"geo1": 0, "pos1": "start", "geo2": 2, "pos2": "end", "at": [0, 0]}]
        )
        self.assertEqual(result["wires"], {"count": 1, "closed": 1})

    def test_degenerate_geometry_is_listed(self):
        sketch = self.lines(((0, 0), (10, 0)), ((3, 3), (3, 3 + 1e-9)))
        result = self.diagnose(sketch)
        self.assertEqual(result["degenerate"], [1])

    def test_describe_example_matches_the_schema(self):
        found = self.reg.find("sketch diagnose", 1)[0]
        self.assertEqual(found["id"], "sketch.diagnose")
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
