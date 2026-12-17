# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 1 T10 and T10b: the Sketcher operations of sketch.edit (trim, extend, split, fillet, offset, symmetric, copy,
rotate, scale, ...) and sketch.merge."""

import math
from unittest import mock

import FreeCAD as App
import Sketcher
from _support import DocTestCase, rectangle_sketch

from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS
from freecad.maxfcagent.tools import sketch_edit


def line(start, end):
    return {"type": "line", "start": list(start), "end": list(end)}


class SketchOperationsTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, geometry, constraints=(), **support):
        params = dict(support or {"plane": "XY"}, body=self.body, geometry=list(geometry), constraints=list(constraints))
        return self.call("sketch.create", params)["name"]

    def edit(self, sketch, *operations):
        return self.call("sketch.edit", {"sketch": sketch, "operations": list(operations)})

    def area(self, sketch):
        """Area of the sketch's profile, through a 1 mm pad."""
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 1})["name"]
        shape = self.shape(pad)
        self.assertTrue(shape.isValid())
        return shape.Volume

    def geometry(self, sketch):
        return self.doc.getObject(sketch).Geometry

    def ends(self, sketch, index):
        geo = self.geometry(sketch)[index]
        return [round(v, 6) + 0.0 for v in (geo.StartPoint.x, geo.StartPoint.y, geo.EndPoint.x, geo.EndPoint.y)]

    def state(self, sketch):
        obj = self.doc.getObject(sketch)
        constraints = [(c.Type, c.First, c.Second, c.Value) for c in obj.Constraints]
        return self.snapshot(), [type(g).__name__ for g in obj.Geometry], constraints, len(obj.ExternalGeo)

    def test_trim_a_line_and_a_circle_to_a_half_disc(self):
        sketch = self.sketch([line([-10, 0], [10, 0]), {"type": "circle", "center": [0, 0], "radius": 5}])
        result = self.edit(
            sketch,
            {"op": "trim", "geometry": 0, "at": [8, 0]},
            {"op": "trim", "geometry": 0, "at": [-8, 0]},
            {"op": "trim", "geometry": 1, "at": [0, 5]},
        )
        self.assertEqual(result["operations"][0], {"op": "trim", "geometry": [], "removed_geometry": [], "renumbered": []})
        self.assertEqual(self.ends(sketch, 0), [-5, 0, 5, 0])
        self.assertEqual(type(self.geometry(sketch)[1]).__name__, "ArcOfCircle")
        self.assertAlmostEqual(self.area(sketch), math.pi * 25 / 2, places=6)

    def test_extend_a_line_to_a_point_or_by_a_length(self):
        arc = {"type": "arc", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90}
        sketch = self.sketch([line([0, 0], [5, 0]), line([10, -5], [10, 5]), arc])
        self.edit(
            sketch,
            {"op": "extend", "geometry": 0, "to": [10, 3]},
            {"op": "extend", "geometry": 1, "end": "end", "length": 2},
            {"op": "extend", "geometry": 2, "to": [-1, 0]},
        )
        self.assertEqual(self.ends(sketch, 0), [0, 0, 10, 0])
        self.assertEqual(self.ends(sketch, 1), [10, -5, 10, 7])
        self.assertEqual(self.ends(sketch, 2), [5, 0, -5, 0])

    def test_extend_an_arc_by_length_and_to_a_point_from_either_end(self):
        arc = {"type": "arc", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90}
        sketch = self.sketch([arc, arc, arc])
        self.edit(
            sketch,
            {"op": "extend", "geometry": 0, "length": 5 * math.pi / 2},
            {"op": "extend", "geometry": 1, "end": "start", "length": 5 * math.pi / 2},
            {"op": "extend", "geometry": 2, "end": "start", "to": [0, -2]},
        )
        self.assertEqual(self.ends(sketch, 0), [5, 0, -5, 0])
        self.assertEqual(self.ends(sketch, 1), [0, -5, 0, 5])
        self.assertEqual(self.ends(sketch, 2), [0, -5, 0, 5])

    def test_extend_an_arc_to_a_point_inside_its_span_is_rejected(self):
        arc = {"type": "arc", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90}
        sketch = self.sketch([arc])
        before = self.state(sketch)
        for op in ({"op": "extend", "geometry": 0, "to": [3, 3]}, {"op": "extend", "geometry": 0, "end": "start", "to": [1, 4]}):
            with self.subTest(op=op):
                error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [op]})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertTrue(error.message.startswith("params.operations[0].to: the point is inside the arc"), error.message)
                self.assertEqual(self.state(sketch), before)

    def test_split_a_line_into_two(self):
        sketch = self.sketch([line([0, 0], [10, 0])])
        result = self.edit(sketch, {"op": "split", "geometry": 0, "at": [4, 0]})
        self.assertEqual(result["operations"][0]["geometry"], [1])
        self.assertEqual([self.ends(sketch, 0), self.ends(sketch, 1)], [[0, 0, 4, 0], [4, 0, 10, 0]])

    def test_fillet_and_chamfer_two_rectangle_corners(self):
        sketch = self.sketch([{"type": "rectangle", "corner": [0, 0], "width": 20, "height": 10}])
        result = self.edit(
            sketch,
            {"op": "fillet", "vertex": {"geometry": 0, "pos": "end"}, "radius": 3},
            {"op": "chamfer", "geo1": 1, "at1": [20, 8], "geo2": 2, "at2": [18, 10], "radius": 2},
        )
        self.assertEqual(result["operations"][0]["geometry"], [4])
        self.assertEqual(result["operations"][1]["geometry"], [5, 6])
        self.assertTrue(self.doc.getObject(sketch).getConstruction(5))
        self.assertEqual(result["solver"]["conflicting"], [])
        self.assertAlmostEqual(self.area(sketch), 200 - (1 - math.pi / 4) * 9 - 2, places=6)

    def test_offset_a_rectangle_with_arc_and_intersection_joins(self):
        for join, outer in (("arc", 24 * 14 - (4 - math.pi) * 4), ("intersection", 24 * 14)):
            with self.subTest(join=join):
                sketch = self.sketch([{"type": "rectangle", "corner": [0, 0], "width": 20, "height": 10}])
                result = self.edit(sketch, {"op": "offset", "geometry": [0, 1, 2, 3], "distance": 2, "join": join})
                added = result["operations"][0]["geometry"]
                self.assertEqual(len(added), 8 if join == "arc" else 4)
                joints = [c.Type for c in self.doc.getObject(sketch).Constraints[8:]]
                self.assertEqual(joints, ["Tangent"] * 8 if join == "arc" else ["Coincident"] * 4)
                self.assertAlmostEqual(self.area(sketch), outer - 200, places=6)

    def test_offset_circles_and_an_arc(self):
        # (geometry, kinds, radii, total length); an open arc is offset to a closed loop: arcs r7 and r3 and two
        # half-circle caps r2, which OCC may split into more arcs, each joined to the next by a tangent.
        cases = (
            ([{"type": "circle", "center": [0, 0], "radius": 5}], {"Circle"}, {7}, 14 * math.pi),
            (
                [{"type": "circle", "center": [0, 0], "radius": 5}, {"type": "circle", "center": [0, 0], "radius": 3}],
                {"Circle"},
                {5, 7},
                24 * math.pi,
            ),
            (
                [{"type": "arc", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90}],
                {"ArcOfCircle"},
                {2, 3, 7},
                9 * math.pi,
            ),
        )
        for geometry, kinds, radii, length in cases:
            with self.subTest(geometry=geometry):
                sketch = self.sketch(geometry)
                result = self.edit(sketch, {"op": "offset", "geometry": list(range(len(geometry))), "distance": 2})
                added = [self.geometry(sketch)[i] for i in result["operations"][0]["geometry"]]
                self.assertEqual({type(g).__name__ for g in added}, kinds)
                self.assertEqual({round(g.Radius, 6) for g in added}, radii)
                self.assertAlmostEqual(sum(g.length() for g in added), length, places=6)
                joints = [c.Type for c in self.doc.getObject(sketch).Constraints]
                self.assertEqual(joints, [] if kinds == {"Circle"} else ["Tangent"] * len(added))

    def test_offset_of_a_point_is_rejected(self):
        sketch = self.sketch([{"type": "circle", "center": [0, 0], "radius": 5}, {"type": "point", "at": [0, 0]}])
        before = self.state(sketch)
        error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [{"op": "offset", "geometry": [0, 1], "distance": 1}]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertTrue(
            error.message.startswith("params.operations[0].geometry: geometry 1 is a Point; offset works on curves"),
            error.message,
        )
        self.assertEqual(error.details["path"], "params.operations[0].geometry")
        self.assertEqual(self.state(sketch), before)

    def test_symmetric_about_a_point_of_a_point_circle_and_arc(self):
        arc = {"type": "arc", "center": [0, 0], "radius": 5, "start_angle": 0, "end_angle": 90}
        sketch = self.sketch([line([1, 1], [5, 2]), {"type": "point", "at": [10, 0]}, {"type": "circle", "center": [0, 10], "radius": 1}, arc])
        result = self.edit(
            sketch,
            {"op": "symmetric", "geometry": [0], "about": {"geometry": 1, "pos": "start"}},
            {"op": "symmetric", "geometry": [0], "about": {"geometry": 2, "pos": "center"}},
            {"op": "symmetric", "geometry": [0], "about": {"geometry": 3, "pos": "end"}},
        )
        self.assertEqual([op["geometry"] for op in result["operations"]], [[4], [5], [6]])
        self.assertEqual(self.ends(sketch, 4), [19, -1, 15, -2])
        self.assertEqual(self.ends(sketch, 5), [-1, 19, -5, 18])
        self.assertEqual(self.ends(sketch, 6), [-1, 9, -5, 8])

    def test_symmetric_about_a_point_the_geometry_lacks_is_rejected(self):
        sketch = self.sketch([line([1, 1], [5, 2]), {"type": "point", "at": [10, 0]}, {"type": "circle", "center": [0, 10], "radius": 1}])
        before = self.state(sketch)
        cases = [
            ({"geometry": 1, "pos": "end"}, "geometry 1 is a Point; its points are: start"),
            ({"geometry": 0, "pos": "center"}, "geometry 0 is a LineSegment; its points are: start, end"),
            ({"geometry": 2, "pos": "start"}, "geometry 2 is a Circle; its points are: center"),
        ]
        for about, message in cases:
            with self.subTest(about=about):
                op = {"op": "symmetric", "geometry": [0] if about["geometry"] else [1], "about": about}
                error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [op]})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertEqual(error.message, "params.operations[0].about.pos: " + message)
                self.assertEqual(self.state(sketch), before)

    def test_symmetric_about_the_v_axis_and_origin_without_the_original(self):
        sketch = self.sketch([line([1, 1], [5, 2]), line([0, 5], [3, 5])])
        result = self.edit(
            sketch,
            {"op": "symmetric", "geometry": [0], "about": "V_Axis"},
            {"op": "symmetric", "geometry": [1], "about": "origin", "keep_original": False},
        )
        self.assertEqual(result["operations"][0]["geometry"], [2])
        self.assertEqual(
            result["operations"][1],
            {"op": "symmetric", "geometry": [2], "removed_geometry": [1], "renumbered": [[2, 1]]},
        )
        self.assertEqual(self.ends(sketch, 1), [-1, 1, -5, 2])
        self.assertEqual(self.ends(sketch, 2), [0, -5, -3, -5])

    def test_copy_move_and_array_counts(self):
        circle = {"type": "circle", "center": [0, 0], "radius": 1}
        sketch = self.sketch([circle], [{"type": "radius", "geo1": 0, "value": 1}])
        result = self.edit(
            sketch,
            {"op": "move", "geometry": [0], "vector": [0, -4]},
            {"op": "copy", "geometry": [0], "vector": [5, 0], "clone": True},
            {"op": "array", "geometry": [1], "vector": [0, 5], "cols": 3, "rows": 2},
        )
        moved, copied, array = result["operations"]
        self.assertEqual(copied["geometry"][0], 1)
        self.assertEqual(moved["geometry"], [])
        circles = [g for g in self.geometry(sketch) if type(g).__name__ == "Circle"]
        self.assertEqual(len(circles), 2 + 5)
        self.assertEqual(len([i for i in array["geometry"] if type(self.geometry(sketch)[i]).__name__ == "Circle"]), 5)
        self.assertVectorAlmostEqual(list(self.geometry(sketch)[0].Location)[:2], [0, -4])
        centres = sorted((round(c.Location.x, 6) + 0.0, round(c.Location.y, 6) + 0.0) for c in circles[1:])
        self.assertEqual(centres, sorted([(5.0, -4.0), (5.0, 1.0), (5.0, 6.0), (10.0, -4.0), (10.0, 1.0), (10.0, 6.0)]))

    def test_external_edge_of_a_pad_constrains_a_point(self):
        base = self.sketch(rectangle_sketch(20, 10)["geometry"], rectangle_sketch(20, 10)["constraints"])
        pad = self.call("partdesign.pad", {"sketch": base, "length": 5})["name"]
        top = self.sketch([{"type": "point", "at": [3, 3]}], face={"object": pad, "sub": self.find_face(pad, [0, 0, 1])})
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(self.shape(pad).Edges)
            if abs(e.CenterOfMass.z - 5) < 1e-6 and abs(e.CenterOfMass.y) < 1e-6
        )
        result = self.edit(
            top,
            {"op": "external", "object": pad, "sub": edge},
            {"op": "add_constraints", "constraints": [{"type": "point_on_object", "geo1": 0, "pos1": "start", "geo2": -3}]},
            {"op": "external", "object": pad, "sub": self.find_face(pad, [0, -1, 0]), "intersection": True},
        )
        self.assertEqual(result["operations"][0], {"op": "external", "external": [-3]})
        self.assertEqual(result["operations"][2], {"op": "external", "external": [-4]})
        self.assertAlmostEqual(self.geometry(top)[0].Y, 0, places=6)

    def external_fixture(self):
        """A sketch on XY with a point, and the top arc (-3), circle (-4) and line (-5) of a slot pad with a hole."""
        slot = self.sketch(
            [{"type": "slot", "start": [0, 0], "end": [10, 0], "radius": 3}, {"type": "circle", "center": [3, 0], "radius": 1}]
        )
        pad = self.call("partdesign.pad", {"sketch": slot, "length": 5})["name"]
        top = [("Edge%d" % (i + 1), e) for i, e in enumerate(self.shape(pad).Edges) if abs(e.CenterOfMass.z - 5) < 1e-6]
        arc = next(n for n, e in top if type(e.Curve).__name__ == "Circle" and not e.isClosed() and e.Curve.Center.x < 1)
        circle = next(n for n, e in top if type(e.Curve).__name__ == "Circle" and e.isClosed())
        straight = next(n for n, e in top if type(e.Curve).__name__ == "Line")
        sketch = self.sketch([{"type": "point", "at": [20, 20]}])
        self.edit(sketch, *({"op": "external", "object": pad, "sub": sub} for sub in (arc, circle, straight)))
        return sketch

    def test_constraints_on_external_arc_circle_and_between_two_externals(self):
        sketch = self.external_fixture()
        result = self.edit(
            sketch,
            {
                "op": "add_constraints",
                "constraints": [
                    {"type": "coincident", "geo1": 0, "pos1": "start", "geo2": -3, "pos2": "center"},
                    {"type": "radius", "geo1": -4, "value": 9},
                    {"type": "distance_x", "geo1": -3, "pos1": "center", "geo2": -4, "pos2": "center", "value": 9},
                ],
            },
            {"op": "set_driving", "constraint": 1, "driving": False},
            {"op": "set_driving", "constraint": 2, "driving": False},
        )
        self.assertEqual(result["solver"]["redundant"], [])
        obj = self.doc.getObject(sketch)
        self.assertVectorAlmostEqual([obj.Geometry[0].X, obj.Geometry[0].Y], [0, 0])
        constraints = obj.Constraints
        self.assertEqual([(c.Type, c.First, c.Second) for c in constraints], [("Coincident", 0, -3), ("Radius", -4, -2000), ("DistanceX", -3, -4)])
        self.assertAlmostEqual(constraints[1].Value, 1, places=6)
        self.assertAlmostEqual(constraints[2].Value, 3, places=6)

    def test_constraints_on_external_geometry_it_lacks_are_rejected(self):
        sketch = self.external_fixture()
        before = self.state(sketch)
        path = "params.operations[0].constraints[0]"
        cases = [
            ({"type": "radius", "geo1": -5, "value": 2}, path + ".geo1: external geometry -5 is a LineSegment; radius needs a circle or arc"),
            ({"type": "diameter", "geo1": -5, "value": 2}, path + ".geo1: external geometry -5 is a LineSegment; diameter needs a circle or arc"),
            (
                {"type": "coincident", "geo1": 0, "pos1": "start", "geo2": -5, "pos2": "center"},
                path + ".pos2: external geometry -5 is a LineSegment; its points are: start, end",
            ),
            (
                {"type": "coincident", "geo1": -4, "pos1": "start", "geo2": 0, "pos2": "start"},
                path + ".pos1: external geometry -4 is a Circle; its points are: center",
            ),
        ]
        for item, message in cases:
            with self.subTest(item=item):
                error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [{"op": "add_constraints", "constraints": [item]}]})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertEqual(error.message, message)
                self.assertEqual(self.state(sketch), before)

    def test_array_larger_than_the_geometry_limit_is_rejected(self):
        sketch = self.sketch([{"type": "circle", "center": [0, 0], "radius": 1}, line([2, 0], [3, 0])])
        before = self.state(sketch)
        op = {"op": "array", "geometry": [0, 1], "vector": [5, 0], "cols": 23, "rows": 22}
        error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [op]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(
            error.message,
            "params.operations[0]: the array would hold 1012 geometries (23 cols x 22 rows x 2), more than 1000; "
            "make a smaller array, or pad the sketch and use partdesign.linear_pattern",
        )
        self.assertEqual(self.state(sketch), before)

    def test_a_type_error_inside_freecad_is_an_internal_execution_error(self):
        sketch = self.sketch([line([-10, 0], [10, 0]), {"type": "circle", "center": [0, 0], "radius": 5}])
        before = self.state(sketch)
        # SketchObject's methods are read-only, so give trim an argument of the wrong type: FreeCAD raises TypeError.
        with mock.patch.object(sketch_edit, "_xy", lambda value, path: "not a vector"):
            error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [{"op": "trim", "geometry": 0, "at": [8, 0]}]})
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertEqual(error.details["exception"], "TypeError")
        self.assertEqual(error.details["path"], "params.operations[0]")
        self.assertEqual(self.state(sketch), before)

    def test_carbon_copy_reproduces_the_geometry(self):
        params = rectangle_sketch(20, 10)
        base = self.sketch(params["geometry"], params["constraints"])
        copy = self.sketch([])
        result = self.edit(copy, {"op": "carbon_copy", "sketch": base})
        self.assertEqual(result["operations"][0]["geometry"], [0, 1, 2, 3])
        self.assertEqual((result["geometry_count"], result["constraint_count"]), (4, 12))
        self.assertAlmostEqual(self.area(copy), 200, places=6)

    def test_join_two_lines_into_one_curve(self):
        sketch = self.sketch(
            [line([0, 0], [5, 0]), line([5, 0], [5, 5])],
            [{"type": "coincident", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"}],
        )
        result = self.edit(sketch, {"op": "join", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"})
        self.assertEqual(result["operations"][0]["removed_geometry"], [1])
        obj = self.doc.getObject(sketch)
        curves = [g for i, g in enumerate(obj.Geometry) if not obj.getConstruction(i)]
        self.assertEqual([type(g).__name__ for g in curves], ["BSplineCurve"])
        self.assertVectorAlmostEqual(list(curves[0].EndPoint)[:2], [5, 5])

    def test_errors_name_the_field_and_leave_the_sketch_unchanged(self):
        sketch = self.sketch(
            [{"type": "rectangle", "corner": [0, 0], "width": 20, "height": 10}, {"type": "circle", "center": [30, 0], "radius": 1}]
        )
        before = self.state(sketch)
        good = {"op": "split", "geometry": 0, "at": [5, 0]}
        cases = [
            ({"op": "trim", "geometry": 9, "at": [0, 0]}, "params.operations[1].geometry: geometry index 9 out of range (0..5)"),
            # FreeCAD 26.3 crashes on a split with an index out of range.
            ({"op": "split", "geometry": 6, "at": [0, 0]}, "params.operations[1].geometry: geometry index 6 out of range (0..5)"),
            ({"op": "extend", "geometry": 4, "length": 2}, "params.operations[1].geometry: geometry 4 is a Circle"),
            ({"op": "extend", "geometry": 1, "length": 2, "to": [1, 1]}, "params.operations[1]: give exactly one of length or to"),
            ({"op": "fillet", "radius": 2}, "params.operations[1]: give vertex, or geo1, at1, geo2 and at2"),
            ({"op": "fillet", "vertex": {"geometry": 4, "pos": "center"}, "radius": 2}, "params.operations[1].vertex.pos: must be"),
            (
                {"op": "fillet", "geo1": 1, "at1": [20, 5], "geo2": 3, "at2": [0, 5], "radius": 2},
                "params.operations[1]: FreeCAD cannot fillet",
            ),
            ({"op": "trim", "geometry": 1, "at": [100, 100]}, "params.operations[1]: FreeCAD cannot trim"),
            ({"op": "offset", "geometry": [1], "distance": 2}, "params.operations[1].geometry: offset needs"),
            ({"op": "symmetric", "geometry": [1], "about": 1}, "params.operations[1].about: geometry 1 is one of the geometry"),
            ({"op": "symmetric", "geometry": [1], "about": 4}, "params.operations[1].about: geometry 4 is a Circle"),
            ({"op": "array", "geometry": [4], "vector": [3, 0], "cols": 1, "rows": 1}, "params.operations[1]: cols x rows must be"),
            ({"op": "external", "object": "Nope", "sub": "Edge1"}, "object 'Nope' not found"),
            ({"op": "carbon_copy", "sketch": sketch}, "params.operations[1].sketch: FreeCAD does not allow"),
            (
                {"op": "add_constraints", "constraints": [{"type": "point_on_object", "geo1": 4, "pos1": "center", "geo2": -3}]},
                "params.operations[1].constraints[0].geo2: external geometry index -3 out of range",
            ),
            ({"op": "join", "geo1": 1, "pos1": "end", "geo2": 1, "pos2": "start"}, "params.operations[1].geo2: join needs two"),
        ]
        for op, prefix in cases:
            with self.subTest(op=op):
                error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [good, op]})
                self.assertIn(error.code, (INVALID_PARAMS, BAD_REFERENCE))
                self.assertTrue(error.message.startswith(prefix), error.message)
                self.assertEqual(self.state(sketch), before)

    def test_solver_error_names_the_tool_that_made_a_constraint(self):
        sketch = self.sketch([{"type": "circle", "center": [0, 0], "radius": 1}], [{"type": "radius", "geo1": 0, "value": 1}])
        error = self.call_error(
            "sketch.edit",
            {
                "sketch": sketch,
                "operations": [
                    {"op": "copy", "geometry": [0], "vector": [5, 0], "clone": True},
                    {"op": "add_constraints", "constraints": [{"type": "radius", "geo1": 1, "value": 2}]},
                ],
            },
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(
            error.details["conflicting"],
            [
                {"index": 0, "source": "sketch constraint 0"},
                {"index": 1, "source": "params.operations[0] (copy)"},
                {"index": 6, "source": "params.operations[1].constraints[0]"},
            ],
        )

    # Wave 1 T10b: rotate and scale (ported from the GUI handlers) and sketch.merge.

    def bbox(self, sketch):
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 1})["name"]
        box = self.shape(pad).BoundBox
        return [round(v, 6) + 0.0 for v in (box.XMin, box.YMin, box.XMax, box.YMax)]

    def keyhole(self):
        """A circle r2 at (10, 0) and a 5 mm line from its centre: DoF 3, every constraint survives a rotation."""
        return self.sketch(
            [{"type": "circle", "center": [10, 0], "radius": 2}, line([10, 0], [15, 0])],
            [
                {"type": "radius", "geo1": 0, "value": 2},
                {"type": "coincident", "geo1": 1, "pos1": "start", "geo2": 0, "pos2": "center"},
                {"type": "distance", "geo1": 1, "value": 5},
            ],
        )

    def test_rotate_a_rectangle_90_degrees_about_its_corner(self):
        sketch = self.sketch([{"type": "rectangle", "corner": [5, 5], "width": 20, "height": 10}])
        result = self.edit(sketch, {"op": "rotate", "geometry": [0, 1, 2, 3], "center": {"geometry": 0, "pos": "start"}, "angle": 90})
        # copies 0 moves: the rotated copy replaces the original, which is deleted as the GUI does.
        self.assertEqual(result["geometry_count"], 4)
        self.assertEqual(result["operations"][0]["removed_geometry"], [0, 1, 2, 3])
        # Horizontal and vertical are dropped, as the GUI does; the four coincident corners are kept.
        self.assertEqual([c.Type for c in self.doc.getObject(sketch).Constraints], ["Coincident"] * 4)
        self.assertEqual(self.bbox(sketch), [-5, 5, 5, 25])

    def test_rotate_with_three_copies_keeps_each_copys_constraints(self):
        sketch = self.keyhole()
        result = self.edit(sketch, {"op": "rotate", "geometry": [0, 1], "center": [0, 0], "angle": 270, "copies": 3})
        self.assertEqual(result["geometry_count"], 8)
        self.assertEqual(result["operations"][0]["geometry"], [2, 3, 4, 5, 6, 7])
        self.assertEqual(result["constraint_count"], 12)
        self.assertEqual(result["solver"]["dof"], 4 * 3)
        types = sorted(c.Type for c in self.doc.getObject(sketch).Constraints)
        self.assertEqual(types, ["Coincident"] * 4 + ["Distance"] * 4 + ["Radius"] * 4)
        centres = [(round(g.Center.x, 6) + 0.0, round(g.Center.y, 6) + 0.0) for g in self.geometry(sketch)[2::2]]
        self.assertEqual(centres, [(0, 10), (-10, 0), (0, -10)])
        self.assertEqual(self.ends(sketch, 7), [0, -10, 0, -15])

    def test_rotate_a_bspline_takes_its_shown_poles_along(self):
        sketch = self.sketch([{"type": "bspline", "poles": [[0, 0], [5, 5], [10, 0], [15, 5]]}])
        self.call("sketch.bspline", {"sketch": sketch, "geometry": 0, "operations": [{"op": "show_poles"}]})
        before = self.doc.getObject(sketch)
        count, internal = before.GeometryCount, [c.Type for c in before.Constraints].count("InternalAlignment")
        result = self.edit(sketch, {"op": "rotate", "geometry": [0], "center": [0, 0], "angle": 180, "copies": 1})
        obj = self.doc.getObject(sketch)
        self.assertEqual(result["geometry_count"], 2 * count)
        self.assertEqual([c.Type for c in obj.Constraints].count("InternalAlignment"), 2 * internal)
        self.assertVectorAlmostEqual(list(obj.Geometry[count].EndPoint)[:2], [-15, -5])
        self.assertEqual(result["solver"]["malformed"], [])

    def test_scale_a_constrained_rectangle_by_two(self):
        params = rectangle_sketch(20, 10)
        sketch = self.sketch(params["geometry"], params["constraints"])
        result = self.edit(sketch, {"op": "scale", "geometry": [0, 1, 2, 3], "center": [0, 0], "factor": 2})
        # The scaled curves replace the originals and keep their geometry ids, as the GUI does.
        self.assertEqual(result["operations"][0], {"op": "scale", "geometry": [], "removed_geometry": [], "renumbered": []})
        self.assertEqual(result["solver"]["dof"], 0)
        distances = sorted(round(c.Value, 6) for c in self.doc.getObject(sketch).Constraints if c.Type == "Distance")
        self.assertEqual(distances, [20, 40])
        self.assertAlmostEqual(self.area(sketch), 800, places=6)

    def test_scale_about_a_point_drops_constraints_to_the_axes(self):
        sketch = self.sketch(
            [{"type": "circle", "center": [10, 0], "radius": 2}],
            [{"type": "radius", "geo1": 0, "value": 2}, {"type": "point_on_object", "geo1": 0, "pos1": "center", "geo2": -1}],
        )
        result = self.edit(sketch, {"op": "scale", "geometry": [0], "center": [4, 0], "factor": 0.5})
        constraints = self.doc.getObject(sketch).Constraints
        self.assertEqual([(c.Type, round(c.Value, 6)) for c in constraints], [("Radius", 1)])
        self.assertVectorAlmostEqual(list(self.geometry(sketch)[0].Center)[:2], [7, 0])
        self.assertEqual(result["solver"]["dof"], 2)

    def test_scale_drops_an_angle_to_unselected_geometry(self):
        # R3-001: the angle must not move onto the line that is renumbered into the old index.
        sketch = self.sketch(
            [{"type": "line", "start": [0, 0], "end": [10, 0]}, {"type": "line", "start": [0, 5], "end": [10, 8]},
             {"type": "line", "start": [0, 20], "end": [10, 20]}],
        )
        self.edit(sketch, {"op": "add_constraints", "constraints": [{"type": "angle", "geo1": 0, "geo2": 1, "value": 30}]})
        obj = self.doc.getObject(sketch)
        third = list(self.geometry(sketch)[2].StartPoint)
        self.edit(sketch, {"op": "scale", "geometry": [0], "center": [0, 0], "factor": 2})
        self.assertEqual([c.Type for c in obj.Constraints], [])
        self.assertVectorAlmostEqual(list(self.geometry(sketch)[1].StartPoint), third)

    def test_merge_two_sketches_into_a_new_one(self):
        params = rectangle_sketch(20, 10)
        first = self.sketch(params["geometry"], params["constraints"])
        second = self.sketch(
            [{"type": "circle", "center": [10, 5], "radius": 2}], [{"type": "radius", "geo1": 0, "value": 2}], plane="XY", offset=4
        )
        before = {name: (self.doc.getObject(name).GeometryCount, len(self.doc.getObject(name).Constraints)) for name in (first, second)}
        result = self.call("sketch.merge", {"sketches": [first, second]})
        merged = self.doc.getObject(result["name"])
        self.assertNotIn(result["name"], (first, second))
        self.assertEqual(result["body"], self.body)
        self.assertEqual((result["geometry_count"], result["constraint_count"]), (5, 13))
        self.assertEqual(result["geometry_map"][3:], ["params.sketches[0] geometry 3", "params.sketches[1] geometry 0"])
        self.assertEqual(result["constraint_map"][-1], "params.sketches[1] constraint 0")
        self.assertEqual(result["skipped_constraints"], [])
        self.assertEqual((result["solver"]["dof"], result["solver"]["conflicting"]), (2, []))
        self.assertEqual(merged.Constraints[12].First, 4)
        self.assertTrue(merged.Placement.isSame(self.doc.getObject(first).Placement, 1e-9))
        self.assertEqual({n: (self.doc.getObject(n).GeometryCount, len(self.doc.getObject(n).Constraints)) for n in before}, before)
        self.assertAlmostEqual(self.area(result["name"]), 200 - math.pi * 4, places=6)

    def test_merge_imports_external_geometry_of_the_same_body(self):
        base = self.sketch(rectangle_sketch(20, 10)["geometry"], rectangle_sketch(20, 10)["constraints"])
        pad = self.call("partdesign.pad", {"sketch": base, "length": 5})["name"]
        top = {"face": {"object": pad, "sub": self.find_face(pad, [0, 0, 1])}}
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(self.shape(pad).Edges)
            if abs(e.CenterOfMass.z - 5) < 1e-6 and abs(e.CenterOfMass.y) < 1e-6
        )
        first = self.sketch([{"type": "point", "at": [3, 3]}], **top)
        self.edit(
            first,
            {"op": "external", "object": pad, "sub": edge},
            {"op": "add_constraints", "constraints": [{"type": "point_on_object", "geo1": 0, "pos1": "start", "geo2": -3}]},
        )
        second = self.sketch([{"type": "point", "at": [5, 5]}], **top)
        result = self.call("sketch.merge", {"sketches": [first, second]})
        merged = self.doc.getObject(result["name"])
        self.assertEqual(len(merged.ExternalGeo), 3)
        self.assertEqual([(c.Type, c.First, c.Second) for c in merged.Constraints], [("PointOnObject", 0, -3)])
        self.assertEqual(result["skipped_constraints"], [])

    def test_errors_are_invalid_params_at_their_path_and_change_nothing(self):
        sketch = self.keyhole()
        before = self.state(sketch)
        cases = [
            ({"op": "scale", "geometry": [0], "center": [0, 0], "factor": 0}, "params.operations[0].factor: must be a positive number"),
            ({"op": "scale", "geometry": [0], "center": [0, 0], "factor": -2}, "params.operations[0].factor: must be a positive number"),
            ({"op": "rotate", "geometry": [0, 1], "center": [0, 0], "angle": 90, "copies": 501}, "params.operations[0].copies: 501 copies"),
            ({"op": "rotate", "geometry": [0], "center": [0, 0], "angle": 360}, "params.operations[0].angle: must not be a multiple of 360"),
            ({"op": "rotate", "geometry": [0], "center": [0, 0], "angle": 0}, "params.operations[0].angle: must not be a multiple of 360"),
            ({"op": "rotate", "geometry": [0], "center": {"geometry": 1, "pos": "center"}, "angle": 9}, "params.operations[0].center.pos: geometry 1"),
            ({"op": "scale", "geometry": [0], "center": [0, 0, 0], "factor": 2}, "params.operations[0].center: expected [x, y]"),
            ({"op": "scale", "geometry": [7], "center": [0, 0], "factor": 2}, "params.operations[0].geometry[0]: geometry index 7 out of range"),
            # R1-001: copies is bounded on its own, and an empty selection is rejected.
            ({"op": "rotate", "geometry": [0], "center": [0, 0], "angle": 9, "copies": 1001}, "params.operations[0].copies: at most 1000 copies"),
            ({"op": "rotate", "geometry": [], "center": [0, 0], "angle": 9}, "params.operations[0].geometry: give at least one geometry index"),
            ({"op": "scale", "geometry": [], "center": [0, 0], "factor": 2}, "params.operations[0].geometry: give at least one geometry index"),
            ({"op": "copy", "geometry": [], "vector": [1, 0]}, "params.operations[0].geometry: give at least one geometry index"),
            ({"op": "move", "geometry": [], "vector": [1, 0]}, "params.operations[0].geometry: give at least one geometry index"),
            (
                {"op": "array", "geometry": [], "vector": [1, 0], "cols": 2, "rows": 1},
                "params.operations[0].geometry: give at least one geometry index",
            ),
        ]
        for op, prefix in cases:
            with self.subTest(op=op):
                error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [op]})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertTrue(error.message.startswith(prefix), error.message)
                self.assertEqual(error.details["path"], prefix.split(":")[0])
                self.assertEqual(self.state(sketch), before)

    def test_rotate_drops_a_distance_to_unselected_geometry_or_an_axis(self):
        # R3-002: only the line's own length goes with the copy.
        sketch = self.sketch(
            [line([0, 2], [5, 2]), line([0, 12], [5, 12])],
            [
                {"type": "distance", "geo1": 0, "value": 5},
                {"type": "distance", "geo1": 0, "pos1": "start", "geo2": 1, "pos2": "start", "value": 10},
                {"type": "distance", "geo1": 0, "pos1": "start", "geo2": -1, "value": 2},
            ],
        )
        result = self.edit(sketch, {"op": "rotate", "geometry": [0], "center": [0, 0], "angle": 90, "copies": 1})
        self.assertEqual(result["constraint_count"], 4)
        copied = [(c.Type, c.Second) for c in self.doc.getObject(sketch).Constraints if c.First == 2]
        self.assertEqual(copied, [("Distance", -2000)])

    def test_scale_keeps_a_reference_and_an_inactive_dimension(self):
        # R3-005: their flags survive and their values are times the factor.
        params = rectangle_sketch(20, 10)
        sketch = self.sketch(params["geometry"], params["constraints"])
        obj = self.doc.getObject(sketch)
        width, height = [k for k, c in enumerate(obj.Constraints) if c.Type == "Distance"]
        self.edit(sketch, {"op": "set_driving", "constraint": width, "driving": False})
        obj.setActive(height, False)
        self.doc.recompute()
        self.edit(sketch, {"op": "scale", "geometry": [0, 1, 2, 3], "center": [0, 0], "factor": 2})
        dimensions = [(c.Driving, c.IsActive, round(c.Value, 6)) for c in obj.Constraints if c.Type == "Distance"]
        self.assertEqual(dimensions, [(False, True, 40), (True, False, 20)])

    def test_scale_a_subset_renumbers_and_drops_ties_to_unselected_geometry(self):
        # R3-006: the scaled line moves to the end; the angle and distance to the other lines are dropped.
        sketch = self.sketch(
            [line([0, 0], [10, 0]), line([0, 5], [10, 8]), line([0, 20], [10, 20])],
            [
                {"type": "distance", "geo1": 0, "value": 10},
                {"type": "distance", "geo1": 0, "pos1": "start", "geo2": 2, "pos2": "start", "value": 20},
            ],
        )
        self.edit(sketch, {"op": "add_constraints", "constraints": [{"type": "angle", "geo1": 0, "geo2": 1, "value": 30}]})
        third, scaled = list(self.geometry(sketch)[2].StartPoint), [2 * v + 0.0 for v in self.ends(sketch, 0)]
        result = self.edit(sketch, {"op": "scale", "geometry": [0], "center": [0, 0], "factor": 2})
        self.assertEqual(
            result["operations"][0],
            {"op": "scale", "geometry": [], "removed_geometry": [], "renumbered": [[1, 0], [2, 1], [0, 2]]},
        )
        constraints = [(c.Type, c.First, c.Second, round(c.Value, 6)) for c in self.doc.getObject(sketch).Constraints]
        self.assertEqual(constraints, [("Distance", 2, -2000, 20)])
        self.assertVectorAlmostEqual(self.ends(sketch, 2), scaled, places=5)
        self.assertVectorAlmostEqual(list(self.geometry(sketch)[1].StartPoint), third)

    def externals(self, sketch):
        obj = self.doc.getObject(sketch)
        curves = [g.getExtensionOfType("Sketcher::ExternalGeometryExtension") for g in obj.ExternalGeo[2:]]
        return [(e.Ref, e.testFlag("Defining")) for e in curves], list(obj.ExternalTypes)

    def test_merge_keeps_defining_and_intersection_external_geometry(self):
        # R3-003.
        base = self.sketch(rectangle_sketch(20, 10)["geometry"], rectangle_sketch(20, 10)["constraints"])
        pad = self.call("partdesign.pad", {"sketch": base, "length": 5})["name"]
        top = {"face": {"object": pad, "sub": self.find_face(pad, [0, 0, 1])}}
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(self.shape(pad).Edges)
            if abs(e.CenterOfMass.z - 5) < 1e-6 and abs(e.CenterOfMass.y) < 1e-6
        )
        first = self.sketch([{"type": "point", "at": [3, 3]}], **top)
        self.edit(
            first,
            {"op": "external", "object": pad, "sub": edge, "defining": True},
            {"op": "external", "object": pad, "sub": self.find_face(pad, [0, -1, 0]), "intersection": True},
        )
        second = self.sketch([{"type": "point", "at": [5, 5]}], **top)
        result = self.call("sketch.merge", {"sketches": [first, second]})
        refs, types = self.externals(result["name"])
        self.assertEqual((refs, types), self.externals(first))
        self.assertEqual((refs[0][1], types), (True, [0, 1]))

    def test_merge_on_xz_imports_external_geometry_on_that_plane(self):
        # R4-002: the external edge is projected onto the merged sketch's own plane before the solver runs. The
        # vertical edge at (20, 0) is the line x = 20 on XZ, but only a point on XY.
        base = self.sketch(rectangle_sketch(20, 10)["geometry"], rectangle_sketch(20, 10)["constraints"])
        pad = self.call("partdesign.pad", {"sketch": base, "length": 5})["name"]
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(self.shape(pad).Edges)
            if abs(e.CenterOfMass.x - 20) < 1e-6 and abs(e.CenterOfMass.y) < 1e-6
        )
        first = self.sketch([{"type": "point", "at": [19, 3]}], plane="XZ")
        self.edit(
            first,
            {"op": "external", "object": pad, "sub": edge},
            {
                "op": "add_constraints",
                "constraints": [
                    {"type": "point_on_object", "geo1": 0, "pos1": "start", "geo2": -3},
                    {"type": "distance_y", "geo1": 0, "pos1": "start", "value": 3},
                ],
            },
        )
        second = self.sketch([{"type": "point", "at": [8, 1]}], plane="XZ")
        result = self.call("sketch.merge", {"sketches": [first, second]})
        merged, source = self.doc.getObject(result["name"]), self.doc.getObject(first)
        self.assertEqual(result["solver"]["conflicting"], [])
        self.assertVectorAlmostEqual([merged.Geometry[0].X, merged.Geometry[0].Y], [20, 3])
        self.assertVectorAlmostEqual(
            list(merged.ExternalGeo[2].StartPoint) + list(merged.ExternalGeo[2].EndPoint),
            list(source.ExternalGeo[2].StartPoint) + list(source.ExternalGeo[2].EndPoint),
        )

    def test_merge_across_two_bodies_compares_global_placements(self):
        # R3-004: the bodies' placements count; the merged sketch at the document root takes the global placement.
        other = self.call("partdesign.body", {})["name"]
        first = self.sketch([{"type": "circle", "center": [0, 0], "radius": 1}])
        params = {"body": other, "plane": "XY", "geometry": [{"type": "circle", "center": [10, 0], "radius": 1}]}
        second = self.call("sketch.create", params)["name"]
        self.doc.getObject(self.body).Placement = App.Placement(App.Vector(1, 2, 0), App.Rotation())
        self.doc.getObject(other).Placement = App.Placement(App.Vector(6, 2, 4), App.Rotation())
        self.doc.recompute()
        before = self.snapshot()
        error = self.call_error("sketch.merge", {"sketches": [first, second]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertTrue(error.message.startswith("params.sketches[1]: %s is not on the plane of %s" % (second, first)), error.message)
        self.assertEqual(self.snapshot(), before)
        self.doc.getObject(other).Placement = App.Placement(App.Vector(1, 2, 4), App.Rotation())
        self.doc.recompute()
        result = self.call("sketch.merge", {"sketches": [first, second]})
        self.assertIsNone(result["body"])
        merged = self.doc.getObject(result["name"])
        self.assertTrue(merged.Placement.isSame(App.Placement(App.Vector(1, 2, 0), App.Rotation()), 1e-9))

    def test_merge_rejected_by_the_solver_changes_nothing(self):
        # R3-006: the new sketch is rolled back with the transaction.
        first = self.sketch([{"type": "circle", "center": [0, 0], "radius": 1}], [{"type": "radius", "geo1": 0, "value": 1}])
        self.doc.getObject(first).addConstraint(Sketcher.Constraint("Radius", 0, 3))
        second = self.sketch([{"type": "circle", "center": [5, 0], "radius": 1}])
        before = self.snapshot()
        error = self.call_error("sketch.merge", {"sketches": [first, second]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertTrue(error.message.startswith("params.sketches: the merged sketch has "), error.message)
        self.assertEqual(self.snapshot(), before)

    def test_merge_errors_change_nothing(self):
        first = self.sketch([{"type": "circle", "center": [0, 0], "radius": 1}])
        side = self.sketch([{"type": "circle", "center": [0, 0], "radius": 1}], plane="XZ")
        before = self.snapshot()
        cases = [
            ([first, side], "params.sketches[1]: %s is not on the plane of %s" % (side, first)),
            ([first], "params.sketches: give at least 2 sketches"),
            ([first, first], "params.sketches[1]: %s is given twice" % first),
        ]
        for sketches, prefix in cases:
            with self.subTest(sketches=sketches):
                error = self.call_error("sketch.merge", {"sketches": sketches})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertTrue(error.message.startswith(prefix), error.message)
                self.assertEqual(self.snapshot(), before)
