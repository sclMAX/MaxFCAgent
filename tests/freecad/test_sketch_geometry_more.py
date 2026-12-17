# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 1 T8: the remaining Sketcher creation commands in sketch.create, as the 26.3 GUI tools make them.

Each type pads into one valid solid with its analytic area, and the solver is left with the degrees of
freedom the GUI tool leaves (its shape parameters).
"""

import math

import FreeCAD as App
import Part
from _support import DocTestCase

R3 = math.sqrt(3)


class SketchGeometryMoreTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, geometry, constraints=()):
        """Each sketch in its own body, so each pad is measured alone."""
        body = self.call("partdesign.body", {})["name"]
        return self.call(
            "sketch.create", {"body": body, "plane": "XY", "geometry": geometry, "constraints": list(constraints)}
        )

    def solver(self, result, dof):
        verification = result["verification"]
        self.assertEqual(verification["recompute"], "ok")
        self.assertEqual(verification["invalid_objects"], [])
        info = verification["sketches"][0]
        self.assertEqual(info["conflicting"] + info["redundant"] + info["partially_redundant"] + info["malformed"], [])
        self.assertEqual(info["dof"], dof)

    def area(self, result, length=2):
        """Pad the sketch; the area of its profile."""
        pad = self.call("partdesign.pad", {"sketch": result["name"], "length": length})
        self.assertEqual(pad["verification"]["invalid_objects"], [])
        solid = self.shape(pad["name"])
        self.assertTrue(solid.isValid())
        self.assertEqual(len(solid.Solids), 1)
        return solid.Volume / length

    def geometry(self, result):
        return self.doc.getObject(result["name"]).Geometry

    def constraint_types(self, result):
        return [c.Type for c in self.doc.getObject(result["name"]).Constraints]

    def construction(self, result):
        sketch = self.doc.getObject(result["name"])
        return [sketch.getConstruction(i) for i in range(sketch.GeometryCount)]

    # Arcs and circles through 3 points (Sketcher_Create3PointArc, Sketcher_Create3PointCircle): the curve only.

    def test_arc_3points_through_a_known_circle_closed_by_a_chord(self):
        result = self.sketch(
            [
                {"type": "arc_3points", "points": [[7, 3], [2, 8], [-3, 3]]},
                {"type": "line", "start": [-3, 3], "end": [7, 3]},
            ],
            [
                {"type": "coincident", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"},
                {"type": "coincident", "geo1": 1, "pos1": "end", "geo2": 0, "pos2": "start"},
            ],
        )
        self.solver(result, dof=5)
        self.assertEqual(result["geometry_map"], ["geometry[0]", "geometry[1]"])
        self.assertEqual(result["constraint_map"], ["constraints[0]", "constraints[1]"])
        arc = self.geometry(result)[0]
        self.assertIsInstance(arc, Part.ArcOfCircle)
        self.assertVectorAlmostEqual(list(arc.Center), [2, 3, 0])
        self.assertAlmostEqual(arc.Radius, 5)
        self.assertVectorAlmostEqual(list(arc.StartPoint), [7, 3, 0])
        self.assertVectorAlmostEqual(list(arc.EndPoint), [-3, 3, 0])
        self.assertAlmostEqual(self.area(result), math.pi * 25 / 2, places=6)

    def test_arc_3points_is_stored_counter_clockwise(self):
        # Clockwise start -> through -> end: Sketcher keeps arcs counter-clockwise, so start is the given end.
        result = self.sketch([{"type": "arc_3points", "points": [[-3, 3], [2, 8], [7, 3]]}])
        arc = self.geometry(result)[0]
        self.assertVectorAlmostEqual(list(arc.StartPoint), [7, 3, 0])
        self.assertVectorAlmostEqual(list(arc.EndPoint), [-3, 3, 0])
        self.assertLess(Part.Vertex(App.Vector(2, 8, 0)).distToShape(arc.toShape())[0], 1e-9)
        # The through point is on the long side: the arc spans 270 degrees.
        major = self.sketch([{"type": "arc_3points", "points": [[7, 3], [2, -2], [2, 8]]}])
        arc = self.geometry(major)[0]
        self.assertAlmostEqual(arc.LastParameter - arc.FirstParameter, 1.5 * math.pi)
        self.assertLess(Part.Vertex(App.Vector(2, -2, 0)).distToShape(arc.toShape())[0], 1e-9)

    def test_circle_3points_through_points_of_a_known_circle(self):
        # Clockwise points still give a circle with the sketch normal.
        result = self.sketch([{"type": "circle_3points", "points": [[5, 2], [1, -2], [-3, 2]]}])
        self.solver(result, dof=3)
        self.assertEqual(result["geometry_map"], ["geometry[0]"])
        self.assertEqual(result["constraint_map"], [])
        circle = self.geometry(result)[0]
        self.assertIsInstance(circle, Part.Circle)
        self.assertVectorAlmostEqual(list(circle.Center), [1, 2, 0])
        self.assertAlmostEqual(circle.Radius, 4)
        self.assertVectorAlmostEqual(list(circle.Axis), [0, 0, 1])
        self.assertAlmostEqual(self.area(result), math.pi * 16, places=6)

    # Conic arcs (Sketcher_CreateHyperbolic_Arc, Sketcher_CreateParabolic_Arc).

    def test_hyperbola_arc_polar_angles_and_segment_area(self):
        a, b = 10.0, 4.0
        result = self.sketch(
            [
                {"type": "hyperbola_arc", "center": [1, 2], "major_radius": a, "minor_radius": b, "angle": 30,
                 "start_angle": -10, "end_angle": 15},
                {"type": "line", "start": [0, 0], "end": [1, 1]},
            ],
        )
        arc = self.geometry(result)[0]
        self.assertIsInstance(arc, Part.ArcOfHyperbola)
        self.assertVectorAlmostEqual(list(arc.Center), [1, 2, 0])
        for point, polar in ((arc.StartPoint, -10), (arc.EndPoint, 15)):
            x, y = point.x - 1, point.y - 2
            self.assertAlmostEqual(math.degrees(math.atan2(y, x)) - 30, polar, places=7)
            along = (x * math.cos(math.pi / 6) + y * math.sin(math.pi / 6)) / a
            across = (-x * math.sin(math.pi / 6) + y * math.cos(math.pi / 6)) / b
            self.assertAlmostEqual(along * along - across * across, 1, places=9)
        # Closed by its chord: the region is (sinh du - du) * a * b / 2.
        chord = self.sketch(
            [
                {"type": "hyperbola_arc", "center": [0, 0], "major_radius": a, "minor_radius": b,
                 "start_angle": -15, "end_angle": 15},
            ],
        )
        arc = self.geometry(chord)[0]
        span = arc.LastParameter - arc.FirstParameter
        self.assertAlmostEqual(span, 2 * math.atanh(a * math.tan(math.radians(15)) / b))
        closing = self.sketch(
            [
                {"type": "hyperbola_arc", "center": [0, 0], "major_radius": a, "minor_radius": b,
                 "start_angle": -15, "end_angle": 15},
                {"type": "line", "start": list(arc.EndPoint)[:2], "end": list(arc.StartPoint)[:2]},
            ],
            [
                {"type": "coincident", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"},
                {"type": "coincident", "geo1": 1, "pos1": "end", "geo2": 0, "pos2": "start"},
            ],
        )
        self.assertAlmostEqual(self.area(closing), a * b * (math.sinh(span) - span) / 2, places=6)

    def test_parabola_arc_polar_angles_from_the_focus_and_segment_area(self):
        # focus 5 from the vertex along +X; a point at polar angle t from the focus is u = 2f cot(t/2).
        f = 5.0
        result = self.sketch(
            [{"type": "parabola_arc", "focus": [5, 0], "vertex": [0, 0], "start_angle": 90, "end_angle": 270}]
        )
        self.solver(result, dof=6)
        arc = self.geometry(result)[0]
        self.assertIsInstance(arc, Part.ArcOfParabola)
        self.assertAlmostEqual(arc.Focal, f)
        # Sketcher stores the arc in parameter order, clockwise about the focus: start is the end_angle point.
        self.assertVectorAlmostEqual(list(arc.StartPoint), [5, -10, 0])
        self.assertVectorAlmostEqual(list(arc.EndPoint), [5, 10, 0])
        closing = self.sketch(
            [
                {"type": "parabola_arc", "focus": [5, 0], "vertex": [0, 0], "start_angle": 90, "end_angle": 270},
                {"type": "line", "start": [5, 10], "end": [5, -10]},
            ],
            [
                {"type": "coincident", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"},
                {"type": "coincident", "geo1": 1, "pos1": "end", "geo2": 0, "pos2": "start"},
            ],
        )
        # Archimedes: a chord across the parabola cuts off du^3 / (24 f).
        self.assertAlmostEqual(self.area(closing), 20 ** 3 / (24 * f), places=6)
        rotated = self.sketch(
            [{"type": "parabola_arc", "focus": [1, 4], "vertex": [1, 1], "start_angle": 120, "end_angle": 200}]
        )
        arc = self.geometry(rotated)[0]
        for point, polar in ((arc.EndPoint, 120), (arc.StartPoint, 200)):
            seen = math.degrees(math.atan2(point.y - 4, point.x - 1)) - 90
            self.assertAlmostEqual(seen % 360, polar, places=7)

    # Polyline (Sketcher_CreatePolyline): lines joined end to start by coincident constraints.

    def test_closed_polyline_triangle(self):
        result = self.sketch([{"type": "polyline", "points": [[0, 0], [30, 0], [0, 20]], "closed": True}])
        self.solver(result, dof=6)
        self.assertEqual(
            result["geometry_map"],
            ["geometry[0].segments[0]", "geometry[0].segments[1]", "geometry[0].segments[2]"],
        )
        self.assertEqual(result["constraint_map"], ["geometry[0]"] * 3)
        self.assertEqual(self.constraint_types(result), ["Coincident"] * 3)
        lines = self.geometry(result)
        self.assertVectorAlmostEqual(list(lines[2].StartPoint) + list(lines[2].EndPoint), [0, 20, 0, 0, 0, 0])
        self.assertAlmostEqual(self.area(result), 300, places=6)

    def test_open_polyline_is_a_path_that_does_not_pad(self):
        result = self.sketch([{"type": "polyline", "points": [[0, 0], [10, 0], [10, 10]]}])
        self.solver(result, dof=6)
        self.assertEqual(len(self.geometry(result)), 2)
        self.assertEqual(self.constraint_types(result), ["Coincident"])
        before = self.snapshot()
        err = self.call_error("partdesign.pad", {"sketch": result["name"], "length": 2})
        self.assertEqual(err.code, "execution_error")
        self.assertIn("Wire is not closed", err.message)
        self.assertEqual(self.snapshot(), before)

    # Rectangles (Sketcher_CreateRectangle, _Center, Rectangle3Points, Oblong, Frame).

    def test_rectangle_from_a_corner_is_unchanged(self):
        result = self.sketch([{"type": "rectangle", "corner": [1, 2], "width": 30, "height": 20}])
        self.solver(result, dof=4)
        self.assertEqual(
            result["geometry_map"],
            ["geometry[0].bottom", "geometry[0].right", "geometry[0].top", "geometry[0].left"],
        )
        self.assertEqual(self.constraint_types(result), ["Coincident"] * 4 + ["Horizontal"] * 2 + ["Vertical"] * 2)
        self.assertEqual([c.First for c in self.doc.getObject(result["name"]).Constraints], [0, 1, 2, 3, 0, 2, 1, 3])
        self.assertEqual(self.construction(result), [False] * 4)
        self.assertVectorAlmostEqual(list(self.geometry(result)[0].StartPoint), [1, 2, 0])

    def test_centered_rectangle_has_a_construction_center_point(self):
        result = self.sketch([{"type": "rectangle", "center": [5, 5], "width": 20, "height": 10}])
        self.solver(result, dof=4)
        self.assertEqual(result["geometry_map"][4], "geometry[0].center")
        self.assertEqual(self.construction(result), [False] * 4 + [True])
        self.assertEqual(self.constraint_types(result)[-1], "Symmetric")
        self.assertEqual(len(result["constraint_map"]), 9)
        point = self.geometry(result)[4]
        self.assertVectorAlmostEqual([point.X, point.Y], [5, 5])
        self.assertVectorAlmostEqual(list(self.geometry(result)[0].StartPoint), [-5, 0, 0])
        self.assertAlmostEqual(self.area(result), 200, places=6)

    def test_rounded_rectangle_is_an_oblong(self):
        result = self.sketch([{"type": "rectangle", "corner": [0, 0], "width": 40, "height": 20, "rounded": 5}])
        self.solver(result, dof=5)
        names = [n.split(".", 1)[1] for n in result["geometry_map"]]
        self.assertEqual(
            names,
            ["bottom", "right", "top", "left", "bottom_left_arc", "bottom_right_arc", "top_right_arc",
             "top_left_arc", "bottom_left_point", "top_right_point"],
        )
        self.assertEqual(self.construction(result), [False] * 8 + [True] * 2)
        types = self.constraint_types(result)
        self.assertEqual(types[:8], ["Tangent"] * 8)
        self.assertEqual(types.count("Equal"), 3)
        self.assertEqual(types.count("PointOnObject"), 4)
        self.assertEqual(len(result["constraint_map"]), len(types))
        arcs = self.geometry(result)[4:8]
        self.assertVectorAlmostEqual(list(arcs[0].Center), [5, 5, 0])
        self.assertAlmostEqual(self.area(result), 800 - (4 - math.pi) * 25, places=6)

    def test_frame_around_a_rectangle(self):
        for frame, area in ((3, 46 * 26 - 800), (-3, 800 - 34 * 14)):
            with self.subTest(frame=frame):
                result = self.sketch(
                    [{"type": "rectangle", "corner": [0, 0], "width": 40, "height": 20, "frame": frame}]
                )
                self.solver(result, dof=5)
                names = [n.split(".", 1)[1] for n in result["geometry_map"]]
                self.assertEqual(names[4:8], ["frame_bottom", "frame_right", "frame_top", "frame_left"])
                self.assertEqual(names[8], "bottom_left_link")
                self.assertEqual(self.construction(result), [False] * 8 + [True] * 4)
                self.assertAlmostEqual(self.area(result), area, places=6)

    def test_frame_around_a_rounded_rectangle(self):
        # Inner radius r + frame > 0 (rounded inside), = 0 (inner corners on the arc centres), < 0 (sharp).
        outer = 800 - (4 - math.pi) * 25
        for frame, inner, dof, count in (
            (-2, 36 * 16 - (4 - math.pi) * 9, 6, 18),
            (-5, 30 * 10, 5, 14),
            (-6, 28 * 8, 6, 18),
        ):
            with self.subTest(frame=frame):
                result = self.sketch(
                    [{"type": "rectangle", "corner": [0, 0], "width": 40, "height": 20, "rounded": 5, "frame": frame}]
                )
                self.solver(result, dof=dof)
                self.assertEqual(len(self.geometry(result)), count)
                self.assertAlmostEqual(self.area(result), outer - inner, places=6)

    def test_rectangle_3points_rotated(self):
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        points = [[0, 0], [30 * c, 30 * s], [30 * c - 10 * s, 30 * s + 10 * c]]
        result = self.sketch([{"type": "rectangle_3points", "points": points}])
        self.solver(result, dof=5)
        self.assertEqual(self.constraint_types(result), ["Coincident"] * 4 + ["Parallel"] * 2 + ["Perpendicular"])
        self.assertVectorAlmostEqual(list(self.geometry(result)[3].StartPoint), [-10 * s, 10 * c, 0])
        self.assertAlmostEqual(self.area(result), 300, places=6)
        # The third corner on the right of the first side keeps the corners counter-clockwise.
        right = self.sketch([{"type": "rectangle_3points", "points": [[0, 0], [30, 0], [30, -10]]}])
        self.assertVectorAlmostEqual(list(self.geometry(right)[0].EndPoint), [0, -10, 0])
        self.assertAlmostEqual(self.area(right), 300, places=6)

    def test_rectangle_3points_parallelogram_and_horizontal(self):
        parallelogram = self.sketch([{"type": "rectangle_3points", "points": [[0, 0], [30, 0], [40, 10]]}])
        self.solver(parallelogram, dof=6)
        self.assertEqual(self.constraint_types(parallelogram), ["Coincident"] * 4 + ["Parallel"] * 2)
        self.assertAlmostEqual(self.area(parallelogram), 300, places=6)
        upright = self.sketch([{"type": "rectangle_3points", "points": [[0, 0], [30, 0], [30, 10]]}])
        self.solver(upright, dof=4)
        self.assertEqual(self.constraint_types(upright), ["Coincident"] * 4 + ["Horizontal"] * 2 + ["Vertical"] * 2)

    def test_rounded_rectangle_3points(self):
        result = self.sketch(
            [{"type": "rectangle_3points", "points": [[0, 0], [0, 40], [-20, 40]], "rounded": 5}]
        )
        self.solver(result, dof=6)
        self.assertEqual(self.construction(result), [False] * 8 + [True] * 3)
        self.assertAlmostEqual(self.area(result), 800 - (4 - math.pi) * 25, places=6)

    # Regular polygon (Sketcher_CreateRegularPolygon and the triangle..octagon tools).

    def test_regular_hexagon_from_center_and_circumradius(self):
        result = self.sketch(
            [{"type": "regular_polygon", "center": [1, 2], "radius": 10, "sides": 6, "angle": 15}]
        )
        self.solver(result, dof=4)
        self.assertEqual(
            result["geometry_map"],
            ["geometry[0].sides[%d]" % k for k in range(6)] + ["geometry[0].circumcircle"],
        )
        self.assertEqual(self.construction(result), [False] * 6 + [True])
        self.assertEqual(
            self.constraint_types(result), ["Coincident"] * 6 + ["Equal"] * 5 + ["PointOnObject"] * 6
        )
        first = self.geometry(result)[0].StartPoint
        self.assertVectorAlmostEqual(
            [first.x, first.y], [1 + 10 * math.cos(math.radians(15)), 2 + 10 * math.sin(math.radians(15))]
        )
        self.assertAlmostEqual(self.area(result), 3 * R3 / 2 * 100, places=6)

    def test_regular_polygon_from_a_corner(self):
        result = self.sketch([{"type": "regular_polygon", "center": [0, 0], "corner": [0, 10], "sides": 4}])
        self.solver(result, dof=4)
        self.assertVectorAlmostEqual(list(self.geometry(result)[0].StartPoint), [0, 10, 0])
        self.assertAlmostEqual(self.area(result), 200, places=6)

    # Slots (Sketcher_CreateSlot, Sketcher_CreateArcSlot, Sketcher_CreateRectangleSlot).

    def test_slot_between_two_centers(self):
        result = self.sketch([{"type": "slot", "start": [0, 0], "end": [30, 40], "radius": 5}])
        self.solver(result, dof=5)
        names = [n.split(".", 1)[1] for n in result["geometry_map"]]
        self.assertEqual(names, ["start_arc", "end_arc", "left", "right"])
        self.assertEqual(self.constraint_types(result), ["Tangent"] * 4 + ["Equal"])
        self.assertEqual(result["constraint_map"], ["geometry[0]"] * 5)
        self.assertAlmostEqual(self.area(result), math.pi * 25 + 2 * 5 * 50, places=6)

    def test_arc_slot_round_and_flat_ends(self):
        result = self.sketch(
            [{"type": "arc_slot", "center": [0, 0], "radius": 20, "start_angle": 0, "end_angle": 90, "width": 6}]
        )
        self.solver(result, dof=6)
        names = [n.split(".", 1)[1] for n in result["geometry_map"]]
        self.assertEqual(names, ["outer", "start_cap", "end_cap", "inner"])
        self.assertEqual(self.constraint_types(result), ["Coincident"] + ["Tangent"] * 4)
        sector = (23 ** 2 - 17 ** 2) / 2 * math.pi / 2
        self.assertAlmostEqual(self.area(result), sector + math.pi * 9, places=6)
        flat = self.sketch(
            [{"type": "arc_slot", "center": [0, 0], "radius": 20, "start_angle": 0, "end_angle": 90, "width": 6,
              "flat": True}]
        )
        self.solver(flat, dof=6)
        names = [n.split(".", 1)[1] for n in flat["geometry_map"]]
        self.assertEqual(names, ["outer", "start_side", "end_side", "inner"])
        self.assertEqual(self.constraint_types(flat), ["Perpendicular"] * 2 + ["Coincident"] * 5)
        self.assertAlmostEqual(self.area(flat), sector, places=6)

    # Shared rules.

    def test_construction_applies_to_every_new_type_and_indices_follow(self):
        result = self.sketch(
            [
                {"type": "slot", "start": [0, 0], "end": [10, 0], "radius": 2, "construction": True},
                {"type": "regular_polygon", "center": [0, 20], "radius": 5, "sides": 3, "construction": True},
                {"type": "polyline", "points": [[0, 0], [5, 5]], "construction": True},
                {"type": "circle_3points", "points": [[1, 0], [0, 1], [-1, 0]]},
            ],
            [{"type": "fix", "geo1": 9}],
        )
        self.assertEqual(self.construction(result), [True] * 9 + [False])
        self.assertEqual(result["geometry_map"][4:9], [
            "geometry[1].sides[0]", "geometry[1].sides[1]", "geometry[1].sides[2]", "geometry[1].circumcircle",
            "geometry[2].segments[0]",
        ])
        self.assertEqual(result["constraint_map"], ["geometry[0]"] * 5 + ["geometry[1]"] * 8 + ["constraints[0]"])
        self.assertEqual(self.doc.getObject(result["name"]).Constraints[-1].First, 9)

    def test_invalid_shapes_are_rejected_with_the_item_path(self):
        line = {"type": "line", "start": [0, 0], "end": [10, 0]}
        rect = {"type": "rectangle", "width": 40, "height": 20}
        cases = [
            ({"type": "arc_3points", "points": [[0, 0], [1, 1], [2, 2]]}, "params.geometry[1].points", "one line"),
            ({"type": "circle_3points", "points": [[0, 0], [5, 0], [10, 0]]}, "params.geometry[1].points", "one line"),
            ({"type": "circle_3points", "points": [[0, 0], [5, 0]]}, "params.geometry[1].points", "exactly 3"),
            ({"type": "regular_polygon", "center": [0, 0], "radius": 5, "sides": 2}, "params.geometry[1].sides", ">="),
            (
                {"type": "regular_polygon", "center": [0, 0], "radius": 5, "corner": [1, 1], "sides": 5},
                "params.geometry[1]",
                "exactly one of corner or radius",
            ),
            (
                {"type": "regular_polygon", "center": [0, 0], "corner": [1, 1], "angle": 5, "sides": 5},
                "params.geometry[1].angle",
                "only with radius",
            ),
            (dict(rect, corner=[0, 0], rounded=10), "params.geometry[1].rounded", "less than 10"),
            (dict(rect, corner=[0, 0], frame=-10), "params.geometry[1].frame", "no opening"),
            (dict(rect, corner=[0, 0], frame=0), "params.geometry[1].frame", "not be 0"),
            (dict(rect, corner=[0, 0], center=[1, 1]), "params.geometry[1]", "exactly one of corner or center"),
            (rect, "params.geometry[1].corner", "is required for rectangle"),
            ({"type": "rectangle_3points", "points": [[0, 0], [5, 5], [10, 10]]}, "params.geometry[1].points", "one line"),
            ({"type": "polyline", "points": [[0, 0]]}, "params.geometry[1].points", "at least 2"),
            ({"type": "polyline", "points": [[0, 0], [5, 5]], "closed": True}, "params.geometry[1].points", "at least 3"),
            ({"type": "polyline", "points": [[0, 0], [5, 5], [5, 5]]}, "params.geometry[1].points[2]", "same as"),
            ({"type": "slot", "start": [1, 1], "end": [1, 1], "radius": 2}, "params.geometry[1]", "same point"),
            (
                {"type": "arc_slot", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90, "width": 10},
                "params.geometry[1].width",
                "less than 10",
            ),
            (
                {"type": "hyperbola_arc", "center": [0, 0], "major_radius": 10, "minor_radius": 4,
                 "start_angle": -30, "end_angle": 10},
                "params.geometry[1].start_angle",
                "asymptotes",
            ),
            (
                {"type": "hyperbola_arc", "center": [0, 0], "major_radius": 10, "minor_radius": 4,
                 "start_angle": 10, "end_angle": -10},
                "params.geometry[1].end_angle",
                "greater than start_angle",
            ),
            (
                {"type": "parabola_arc", "focus": [5, 0], "vertex": [0, 0], "start_angle": 0, "end_angle": 90},
                "params.geometry[1].start_angle",
                "axis",
            ),
            (
                {"type": "parabola_arc", "focus": [0, 0], "vertex": [0, 0], "start_angle": 90, "end_angle": 180},
                "params.geometry[1]",
                "same point",
            ),
        ]
        for item, path, words in cases:
            with self.subTest(item=item):
                before = self.snapshot()
                err = self.call_error("sketch.create", {"body": self.body, "plane": "XY", "geometry": [line, item]})
                self.assertEqual(err.code, "invalid_params")
                self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
                self.assertIn(path, err.message)
                self.assertIn(words, err.message)
                self.assertEqual(self.snapshot(), before)

    def test_describe_lists_the_new_types(self):
        tool = [t for t in self.reg.find("sketch.create", limit=50) if t["id"] == "sketch.create"][0]
        item = tool["input"]["properties"]["geometry"]["items"]
        for kind in ("arc_3points", "circle_3points", "hyperbola_arc", "parabola_arc", "polyline",
                     "rectangle_3points", "regular_polygon", "slot", "arc_slot"):
            self.assertIn(kind, item["properties"]["type"]["enum"])
            self.assertIn(kind, tool["doc"])
        for field in ("points", "closed", "rounded", "frame", "sides", "flat", "focus", "vertex"):
            self.assertIn(field, item["properties"])
