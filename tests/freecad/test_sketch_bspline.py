# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 1 T11: sketch.bspline runs the Sketcher B-spline tools on a sketch's B-spline, in one transaction."""

import json
import math

import FreeCAD as App
import Part
from _support import DocTestCase

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import INVALID_PARAMS

POLES = [[0, 0], [5, 10], [15, 12], [25, 8], [30, 0]]  # degree 3: knots 0, 0.5, 1 with multiplicities 4, 1, 4
SAME = 1e-6  # mm: a shape-preserving operation keeps every sampled point within this


def samples(curve, count=41):
    first, last = curve.FirstParameter, curve.LastParameter
    return [curve.value(first + (last - first) * k / (count - 1)) for k in range(count)]


def distance(curve, point):
    return curve.toShape().distToShape(Part.Vertex(point))[0]


def deviation(old, new):
    """The largest distance of sampled points of either curve from the other."""
    return max(max(distance(new, p) for p in samples(old)), max(distance(old, p) for p in samples(new)))


def profile_area(shape):
    """Area of a sketch profile from its discretized wires: the outer wire minus the holes."""
    areas = []
    for wire in shape.Wires:
        points = wire.discretize(Deflection=1e-5)
        areas.append(abs(sum(p.x * q.y - q.x * p.y for p, q in zip(points, points[1:] + points[:1]))) / 2)
    areas.sort(reverse=True)
    return areas[0] - sum(areas[1:])


class SketchBSplineTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, geometry, constraints=()):
        params = {"body": self.body, "plane": "XY", "geometry": geometry, "constraints": list(constraints)}
        return self.call("sketch.create", params)["name"]

    def spline(self, poles=POLES, **fields):
        """A sketch with a B-spline (geometry 0) and a line from its end back to its start (geometry 1)."""
        item = {"type": "bspline", "poles": poles}
        item.update(fields)
        return self.sketch([item, {"type": "line", "start": poles[-1], "end": poles[0]}])

    def run_ops(self, sketch, *operations, geometry=0):
        params = {"sketch": sketch, "operations": list(operations)}
        if geometry is not None:
            params["geometry"] = geometry
        return self.call("sketch.bspline", params)

    def curve(self, sketch, index=0):
        return self.doc.getObject(sketch).Geometry[index]

    def state(self, sketch):
        obj = self.doc.getObject(sketch)
        constraints = [c.Content for c in obj.Constraints]
        geometry = [(type(g).__name__, g.Content if hasattr(g, "Content") else None) for g in obj.Geometry]
        return self.snapshot(), geometry, constraints

    def test_degree_3_to_4_keeps_the_curve_and_adds_a_pole(self):
        sketch = self.spline(POLES[:4])
        old = self.curve(sketch).copy()
        result = self.run_ops(sketch, {"op": "degree", "to": 4})
        self.assertEqual(result["geometry"], 0)
        self.assertEqual(result["bspline"]["degree"], 4)
        self.assertEqual(result["bspline"]["pole_count"], 5)
        self.assertEqual(result["bspline"]["knots"], [0, 1])
        self.assertEqual(result["bspline"]["multiplicities"], [5, 5])
        self.assertEqual(result["bspline"]["weights"], [1] * 5)
        self.assertLess(result["operations"][0]["deviation"], SAME)
        self.assertLess(deviation(old, self.curve(sketch)), SAME)
        self.assertEqual(result["solver"]["status"], "ok")
        # increase_degree on a two-segment curve adds a pole per segment.
        sketch = self.spline()
        old = self.curve(sketch).copy()
        result = self.run_ops(sketch, {"op": "increase_degree"})
        self.assertEqual((result["bspline"]["degree"], result["bspline"]["pole_count"]), (4, 7))
        self.assertEqual(result["bspline"]["multiplicities"], [5, 2, 5])
        self.assertLess(deviation(old, self.curve(sketch)), SAME)

    def test_decrease_degree_approximates_and_reports_the_deviation(self):
        sketch = self.spline()
        old = self.curve(sketch).copy()
        result = self.run_ops(sketch, {"op": "decrease_degree"})
        # FreeCAD deletes the B-spline and adds the approximation at the end, so the line moves to index 0.
        self.assertEqual(result["geometry"], 1)
        self.assertEqual(result["operations"][0]["moved"], [[0, 1], [1, 0]])
        self.assertEqual(result["bspline"]["degree"], 2)
        self.assertEqual(result["geometry_count"], 2)  # the poles FreeCAD shows are hidden again
        new = self.curve(sketch, 1)
        self.assertIsInstance(new, Part.BSplineCurve)
        reported = result["operations"][0]["deviation"]
        self.assertGreater(reported, 0)
        self.assertAlmostEqual(reported, deviation(old, new), places=6)
        self.assertLess(reported, 1)

    def test_insert_knot_keeps_the_curve_and_adds_a_pole(self):
        sketch = self.spline()
        old = self.curve(sketch).copy()
        result = self.run_ops(sketch, {"op": "insert_knot", "parameter": 0.25})
        self.assertEqual(result["bspline"]["pole_count"], 6)
        self.assertEqual(result["bspline"]["knots"], [0, 0.25, 0.5, 1])
        self.assertEqual(result["bspline"]["multiplicities"], [4, 1, 1, 4])
        self.assertLess(result["operations"][0]["deviation"], SAME)
        self.assertLess(deviation(old, self.curve(sketch)), SAME)
        # At a point: the knot goes at the closest point of the curve, here with multiplicity 2.
        at = old.value(0.75)
        result = self.run_ops(sketch, {"op": "insert_knot", "at": [at.x, at.y], "multiplicity": 2})
        self.assertEqual(result["bspline"]["knots"], [0, 0.25, 0.5, 0.75, 1])
        self.assertEqual(result["bspline"]["multiplicities"], [4, 1, 1, 2, 4])
        self.assertEqual(result["bspline"]["pole_count"], 8)
        self.assertLess(deviation(old, self.curve(sketch)), SAME)

    def test_knot_multiplicity_up_down_and_removal(self):
        sketch = self.spline()
        old = self.curve(sketch).copy()
        result = self.run_ops(sketch, {"op": "knot_multiplicity", "knot": 1, "multiplicity": 3})
        self.assertEqual(result["bspline"]["multiplicities"], [4, 3, 4])
        self.assertEqual(result["bspline"]["pole_count"], 7)
        self.assertLess(deviation(old, self.curve(sketch)), SAME)
        result = self.run_ops(sketch, {"op": "knot_multiplicity", "knot": 1, "delta": -2})
        self.assertEqual(result["bspline"]["multiplicities"], [4, 1, 4])
        self.assertLess(deviation(old, self.curve(sketch)), SAME)
        # Multiplicity 0 removes the knot, approximating the curve as the GUI does.
        result = self.run_ops(sketch, {"op": "knot_multiplicity", "knot": 1, "multiplicity": 0})
        self.assertEqual(result["bspline"]["knots"], [0, 1])
        self.assertEqual(result["bspline"]["pole_count"], 4)
        self.assertGreater(result["operations"][0]["deviation"], SAME)

    def test_weight_pulls_the_curve_toward_the_pole(self):
        sketch = self.spline()
        before = self.state(sketch)
        old = self.curve(sketch).copy()
        pole = App.Vector(15, 12, 0)
        result = self.run_ops(sketch, {"op": "weight", "pole": 2, "weight": 4})
        self.assertEqual(result["bspline"]["weights"], [1, 1, 4, 1, 1])
        self.assertLess(distance(self.curve(sketch), pole), distance(old, pole) - 0.5)
        _, geometry, constraints = self.state(sketch)
        self.assertEqual(constraints, before[2])
        self.assertEqual(len(geometry), len(before[1]))
        # With the poles shown, the weight is a Weight constraint on the pole circle; the other poles keep theirs.
        # As in the GUI, the solver may move the free poles a little.
        shown = self.spline()
        result = self.run_ops(shown, {"op": "show_poles"}, {"op": "weight", "pole": 2, "weight": 4})
        self.assertEqual(result["bspline"]["weights"], [1, 1, 4, 1, 1])
        self.assertEqual(result["solver"]["status"], "ok")
        self.assertIn(("Weight", 4.0), [(c.Type, c.Value) for c in self.doc.getObject(shown).Constraints])
        moved = App.Vector(*result["bspline"]["poles"][2], 0)
        self.assertLess(distance(self.curve(shown), moved), distance(old, pole) - 0.5)
        # The first pole carries the Weight constraint the others are Equal to; they keep their weight.
        result = self.run_ops(shown, {"op": "weight", "pole": 0, "weight": 2})
        self.assertEqual(result["bspline"]["weights"], [2, 1, 4, 1, 1])
        self.assertEqual(result["solver"]["status"], "ok")

    def test_convert_arc_line_and_ellipse_to_nurbs_still_pads(self):
        sketch = self.sketch(
            [
                {"type": "slot", "start": [0, 0], "end": [30, 0], "radius": 10},
                {"type": "ellipse", "center": [15, 0], "major_radius": 6, "minor_radius": 3},
            ]
        )
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 5})["name"]
        area = profile_area(self.shape(sketch))
        self.assertAlmostEqual(area, 600 + math.pi * 100 - math.pi * 18, places=3)
        old = [g.copy() for g in self.doc.getObject(sketch).Geometry]
        result = self.run_ops(sketch, {"op": "convert", "geometry": [0, 2, 4]}, geometry=None)
        self.assertNotIn("geometry", result)
        self.assertEqual(result["operations"][0]["geometry"], [0, 2, 4])
        self.assertLess(result["operations"][0]["deviation"], SAME)
        geometry = self.doc.getObject(sketch).Geometry
        for index in (0, 2, 4):
            self.assertIsInstance(geometry[index], Part.BSplineCurve)
            self.assertLess(deviation(old[index], geometry[index]), SAME)
        self.assertAlmostEqual(profile_area(self.shape(sketch)), area, places=6)
        self.assertTrue(self.shape(pad).isValid())
        self.assertEqual(len(self.shape(pad).Solids), 1)

    def test_show_and_hide_poles_add_and_remove_the_pole_and_knot_geometry(self):
        sketch = self.spline()
        result = self.run_ops(sketch, {"op": "show_poles"})
        # 5 pole circles and 3 knot points.
        self.assertEqual(result["geometry_count"], 2 + 5 + 3)
        self.assertEqual(result["operations"][0]["added"], list(range(2, 10)))
        self.assertEqual(result["solver"]["status"], "ok")
        result = self.run_ops(sketch, {"op": "hide_poles"})
        self.assertEqual(result["geometry_count"], 2)
        self.assertEqual(result["operations"][0]["removed"], list(range(2, 10)))
        self.assertEqual(result["constraint_count"], 0)

    def test_errors_are_invalid_params_at_their_path_and_change_nothing(self):
        sketch = self.spline()
        before = self.state(sketch)
        good = {"op": "increase_degree"}
        cases = [
            ({"geometry": 1, "operations": [good]}, "params.geometry: geometry 1 is a LineSegment, not a B-spline"),
            ({"geometry": 7, "operations": [good]}, "params.geometry: geometry index 7 out of range (0..1)"),
            ({"geometry": 0, "operations": [good, {"op": "degree", "to": 0}]}, "params.operations[1].to: must be >= 1"),
            ({"geometry": 0, "operations": [good, {"op": "degree", "to": 4}]}, "params.operations[1].to: the B-spline is already degree 4"),
            (
                {"geometry": 0, "operations": [good, {"op": "knot_multiplicity", "knot": 3, "delta": 1}]},
                "params.operations[1].knot: knot index 3 out of range (0..2)",
            ),
            (
                {"geometry": 0, "operations": [good, {"op": "knot_multiplicity", "knot": 0, "delta": -1}]},
                "params.operations[1].knot: the end knots of an open B-spline cannot change",
            ),
            (
                {"geometry": 0, "operations": [good, {"op": "insert_knot", "parameter": 2}]},
                "params.operations[1].parameter: 2 is outside the B-spline's parameter range 0..1",
            ),
            ({"geometry": 0, "operations": [good, {"op": "weight", "pole": 9, "weight": 2}]}, "params.operations[1].pole: pole index 9 out of range (0..6)"),
            ({"geometry": 0, "operations": [good, {"op": "weight", "pole": 1}]}, "params.operations[1].weight: is required for weight"),
            ({"geometry": 0, "operations": [good, {"op": "show_poles", "pole": 1}]}, "params.operations[1].pole: is not used by show_poles"),
            ({"operations": [good]}, "params.geometry: is required for increase_degree"),
            ({"operations": [{"op": "convert", "geometry": [0]}]}, "params.operations[0].geometry[0]: geometry 0 is already a B-spline"),
        ]
        for params, prefix in cases:
            with self.subTest(params=params):
                params = dict(params, sketch=sketch)
                error = self.call_error("sketch.bspline", params)
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertTrue(error.message.startswith(prefix), error.message)
                path = prefix.split(":", 1)[0]
                paths = [e["path"] for e in error.details["errors"]] if "errors" in error.details else [error.details["path"]]
                self.assertIn(path, paths)
                self.assertEqual(self.state(sketch), before)

    def test_found_with_doc_schema_and_example(self):
        found = self.reg.find("sketch bspline knot weight degree", 1)[0]
        self.assertEqual(found["id"], "sketch.bspline")
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
