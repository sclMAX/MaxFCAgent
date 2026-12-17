# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 1 S3: curves in sketch.create (B-splines, ellipses, points, construction geometry)."""

import math

import FreeCAD as App
import Part
from _support import PLATE_VOLUME, DocTestCase, rectangle_sketch

HEXAGON = [[10 * math.cos(k * math.pi / 3), 6 * math.sin(k * math.pi / 3)] for k in range(6)]
ARCH = [[0, 0], [5, 10], [15, 10], [20, 0]]


class SketchCurvesTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, geometry, constraints=()):
        return self.call(
            "sketch.create", {"body": self.body, "plane": "XY", "geometry": geometry, "constraints": list(constraints)}
        )

    def solver(self, result, dof=None):
        verification = result["verification"]
        self.assertEqual(verification["recompute"], "ok")
        self.assertEqual(verification["invalid_objects"], [])
        info = verification["sketches"][0]
        self.assertEqual(info["conflicting"] + info["redundant"] + info["partially_redundant"] + info["malformed"], [])
        if dof is not None:
            self.assertEqual(info["dof"], dof)
        return info

    def pad(self, sketch, length=5):
        result = self.call("partdesign.pad", {"sketch": sketch, "length": length})
        self.assertEqual(result["verification"]["invalid_objects"], [])
        solid = self.shape(result["name"])
        self.assertTrue(solid.isValid())
        self.assertEqual(len(solid.Solids), 1)
        return solid

    def test_periodic_interpolated_bspline_passes_through_points_and_pads(self):
        result = self.sketch([{"type": "bspline", "through": HEXAGON, "periodic": True}])
        self.solver(result)
        self.assertEqual(result["geometry_map"], ["geometry[0]"])
        sketch = self.doc.getObject(result["name"])
        self.assertEqual(sketch.GeometryCount, 1)
        curve = sketch.Geometry[0]
        self.assertIsInstance(curve, Part.BSplineCurve)
        self.assertTrue(curve.isPeriodic())
        wires = sketch.Shape.Wires
        self.assertEqual(len(wires), 1)
        self.assertTrue(wires[0].isClosed())
        for x, y in HEXAGON:
            self.assertLess(wires[0].distToShape(Part.Vertex(App.Vector(x, y, 0)))[0], 1e-6)
        solid = self.pad(result["name"])
        self.assertAlmostEqual(solid.BoundBox.ZLength, 5, places=6)
        caps = [f.Area for f in solid.Faces if isinstance(f.Surface, Part.Plane)]
        self.assertEqual(len(caps), 2)
        for area in caps:
            self.assertAlmostEqual(area, Part.Face(wires[0]).Area, places=6)

    def test_bspline_from_poles_keeps_poles_degree_and_weights(self):
        result = self.sketch([{"type": "bspline", "poles": ARCH, "degree": 3, "weights": [1, 2, 2, 1]}])
        curve = self.doc.getObject(result["name"]).Geometry[0]
        self.assertEqual(curve.Degree, 3)
        self.assertFalse(curve.isPeriodic())
        self.assertEqual([[p.x, p.y] for p in curve.getPoles()], ARCH)
        self.assertEqual(curve.getWeights(), [1, 2, 2, 1])
        periodic = self.sketch([{"type": "bspline", "poles": HEXAGON, "periodic": True}])
        curve = self.doc.getObject(periodic["name"]).Geometry[0]
        self.assertEqual(curve.Degree, 3)
        self.assertTrue(curve.isPeriodic())
        self.assertTrue(self.doc.getObject(periodic["name"]).Shape.Wires[0].isClosed())

    def test_open_bspline_joined_to_a_line_closes_a_profile_that_pads(self):
        result = self.sketch(
            [{"type": "bspline", "poles": ARCH}, {"type": "line", "start": [20, 0], "end": [0, 0]}],
            [
                {"type": "fix", "geo1": 0},
                {"type": "coincident", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"},
                {"type": "coincident", "geo1": 1, "pos1": "end", "geo2": 0, "pos2": "start"},
            ],
        )
        self.solver(result, dof=0)
        self.assertEqual(result["geometry_map"], ["geometry[0]", "geometry[1]"])
        wire = self.doc.getObject(result["name"]).Shape.Wires[0]
        self.assertTrue(wire.isClosed())
        self.pad(result["name"])

    def test_line_tangent_to_bspline_end(self):
        result = self.sketch(
            [{"type": "bspline", "poles": [[0, 0], [0, 10], [10, 10], [10, 1]]}, {"type": "line", "start": [10, 0], "end": [12, -10]}],
            [{"type": "tangent", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start"}],
        )
        self.solver(result)
        curve, line = self.doc.getObject(result["name"]).Geometry
        self.assertLess((curve.EndPoint - line.StartPoint).Length, 1e-6)
        along = curve.tangent(curve.LastParameter)[0].normalize()
        direction = (line.EndPoint - line.StartPoint).normalize()
        self.assertAlmostEqual(abs(along.dot(direction)), 1, places=6)

    def test_ellipse_area_and_bounds_match_radii_and_angle(self):
        result = self.sketch(
            [{"type": "ellipse", "center": [1, 2], "major_radius": 10, "minor_radius": 4, "angle": 30}],
            [{"type": "lock", "geo1": 0, "pos1": "center"}],
        )
        self.solver(result, dof=3)
        shape = self.doc.getObject(result["name"]).Shape
        self.assertAlmostEqual(Part.Face(shape.Wires[0]).Area, math.pi * 40, places=6)
        box = shape.BoundBox
        half_x, half_y = math.sqrt(100 * 0.75 + 16 * 0.25), math.sqrt(100 * 0.25 + 16 * 0.75)
        expected = [1 - half_x, 2 - half_y, 1 + half_x, 2 + half_y]
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.XMax, box.YMax], expected, places=4)
        self.pad(result["name"])

    def test_ellipse_arc_ends(self):
        arc = {
            "type": "ellipse_arc", "center": [0, 0], "major_radius": 10, "minor_radius": 4,
            "start_angle": 0, "end_angle": 90,
        }
        result = self.sketch([arc], [{"type": "lock", "geo1": 0, "pos1": "end"}])
        self.solver(result)
        curve = self.doc.getObject(result["name"]).Geometry[0]
        self.assertVectorAlmostEqual(list(curve.StartPoint), [10, 0, 0])
        self.assertVectorAlmostEqual(list(curve.EndPoint), [0, 4, 0])

    def test_ellipse_arc_angles_are_polar_from_the_major_axis(self):
        for angle in (0, 30):
            with self.subTest(angle=angle):
                arc = {
                    "type": "ellipse_arc", "center": [1, 2], "major_radius": 10, "minor_radius": 4,
                    "angle": angle, "start_angle": 0, "end_angle": 45,
                }
                result = self.sketch([arc])
                self.solver(result)
                curve = self.doc.getObject(result["name"]).Geometry[0]
                for point, polar in ((curve.StartPoint, 0), (curve.EndPoint, 45)):
                    x, y = point.x - 1, point.y - 2
                    self.assertAlmostEqual(math.degrees(math.atan2(y, x)) - angle, polar, delta=45e-9)

    def test_mixed_geometry_maps_and_construction_indices(self):
        r = self.sketch(
            [
                {"type": "point", "at": [1, 1], "construction": True},
                {"type": "rectangle", "corner": [0, 0], "width": 30, "height": 20},
                {"type": "bspline", "through": [[5, 5], [10, 12], [15, 5]], "construction": True},
                {"type": "ellipse", "center": [20, 10], "major_radius": 4, "minor_radius": 2},
            ],
            [
                {"type": "coincident", "geo1": 0, "pos1": "start", "geo2": 5, "pos2": "start"},
                {"type": "lock", "geo1": 6, "pos1": "center"},
            ],
        )
        self.solver(r)
        sk = self.doc.getObject(r["name"])
        self.assertEqual([sk.getConstruction(i) for i in range(7)], [True, False, False, False, False, True, False])
        self.assertEqual(r["geometry_map"][5:], ["geometry[2]", "geometry[3]"])
        self.assertEqual(r["constraint_map"][8:], ["constraints[0]", "constraints[1]", "constraints[1]"])
        self.assertAlmostEqual(self.pad(r["name"]).Volume, 5 * (600 - math.pi * 8), places=3)

    def test_construction_geometry_is_not_part_of_the_profile(self):
        params = rectangle_sketch(100, 60)
        params["geometry"].append({"type": "circle", "center": [50, 30], "radius": 10, "construction": True})
        result = self.sketch(params["geometry"], params["constraints"])
        self.solver(result)
        sketch = self.doc.getObject(result["name"])
        self.assertEqual(result["geometry_map"][4], "geometry[1]")
        self.assertTrue(sketch.getConstruction(4))
        self.assertFalse(sketch.getConstruction(0))
        self.assertEqual(len(sketch.Shape.Edges), 4)
        self.assertAlmostEqual(self.pad(result["name"], 8).Volume, PLATE_VOLUME, places=3)

    def test_point_takes_a_coincident_constraint(self):
        result = self.sketch(
            [{"type": "line", "start": [0, 0], "end": [10, 0]}, {"type": "point", "at": [3, 4]}],
            [{"type": "fix", "geo1": 0}, {"type": "coincident", "geo1": 1, "pos1": "start", "geo2": 0, "pos2": "end"}],
        )
        self.solver(result, dof=0)
        self.assertEqual(result["geometry_map"], ["geometry[0]", "geometry[1]"])
        point = self.doc.getObject(result["name"]).Geometry[1]
        self.assertIsInstance(point, Part.Point)
        self.assertVectorAlmostEqual([point.X, point.Y], [10, 0])
        locked = self.sketch([{"type": "point", "at": [3, 4]}], [{"type": "lock", "geo1": 0, "pos1": "start"}])
        self.solver(locked, dof=0)

    def test_invalid_curves_are_rejected_with_the_item_path(self):
        line = {"type": "line", "start": [0, 0], "end": [10, 0]}
        cases = [
            ({"type": "bspline", "poles": ARCH, "through": ARCH}, "params.geometry[1]", "exactly one of poles or through"),
            ({"type": "bspline"}, "params.geometry[1]", "exactly one of poles or through"),
            ({"type": "bspline", "poles": ARCH[:3], "degree": 3}, "params.geometry[1].poles", "at least 4"),
            ({"type": "bspline", "poles": ARCH, "weights": [1, 1]}, "params.geometry[1].weights", "one weight per pole"),
            ({"type": "bspline", "poles": ARCH, "weights": [1, 0, 1, 1]}, "params.geometry[1].weights", "> 0"),
            ({"type": "bspline", "through": ARCH[:1]}, "params.geometry[1].through", "at least 2"),
            ({"type": "bspline", "through": ARCH, "degree": 3}, "params.geometry[1].degree", "only with poles"),
            ({"type": "bspline", "through": [[0, 0], [0, 0], [5, 5]]}, "params.geometry[1].through", "differ"),
            ({"type": "bspline", "poles": [[0, 0], [1]]}, "params.geometry[1].poles[1]", "[x, y]"),
            (
                {"type": "ellipse", "center": [0, 0], "major_radius": -1, "minor_radius": 1},
                "params.geometry[1].major_radius",
                ">=",
            ),
            (
                {"type": "ellipse", "center": [0, 0], "major_radius": 2, "minor_radius": 3},
                "params.geometry[1].minor_radius",
                "less than major_radius",
            ),
            ({"type": "point", "at": [0, 0], "radius": 2}, "params.geometry[1].radius", "not used by point"),
        ]
        for item, path, words in cases:
            with self.subTest(item=item):
                before = self.snapshot()
                err = self.call_error("sketch.create", {"body": self.body, "plane": "XY", "geometry": [line, item]})
                self.assertEqual(err.code, "invalid_params")
                # A schema error (e.g. a negative radius) lists its paths under errors.
                self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
                self.assertIn(path, err.message)
                self.assertIn(words, err.message)
                self.assertEqual(self.snapshot(), before)

    def test_describe_lists_the_curve_types(self):
        tool = [t for t in self.reg.find("sketch.create", limit=50) if t["id"] == "sketch.create"][0]
        item = tool["input"]["properties"]["geometry"]["items"]
        for kind in ("bspline", "ellipse", "ellipse_arc", "point"):
            self.assertIn(kind, item["properties"]["type"]["enum"])
            self.assertIn(kind, tool["doc"])
        for field in ("poles", "through", "degree", "weights", "periodic", "major_radius", "minor_radius", "angle",
                      "at", "construction"):
            self.assertIn(field, item["properties"])
