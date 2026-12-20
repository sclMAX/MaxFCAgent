# SPDX-License-Identifier: LGPL-3.0-only
"""surface.filling, surface.geom_fill and surface.sections (wave 8 T1, S3, S4): each surface on box edges and
B-spline or Bézier curves, the boundary order, refusals with the document unchanged, undo."""

import json

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("surface.filling", "surface.geom_fill", "surface.sections")
TOP = [{"object": "Box", "sub": "Edge%d" % i} for i in (2, 6, 10, 12)]  # the top face's edges, not in a chain
LOOP = [[(0, 0, 0), (5, 0, 2), (10, 0, 0)], [(10, 0, 0), (10, 5, 2), (10, 10, 0)],
        [(10, 10, 0), (5, 10, 2), (0, 10, 0)], [(0, 10, 0), (0, 5, 2), (0, 0, 0)]]  # fmt: skip


class SurfaceTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube; Edge2, 10, 6, 12 bound the top, Face6
        self.doc.recompute()

    def create(self, tool, params):
        """Call a create tool; check its report and that one undo removes the feature."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        obj = self.doc.getObject(result["name"])
        self.assertEqual((result["label"], result["type"]), (obj.Label, obj.TypeId))
        self.assertEqual((result["shape"]["type"], result["shape"]["faces"], result["shape"]["valid"]),
                         ("Face", 1, True))  # fmt: skip
        self.assertTrue(obj.Shape.isValid() and obj.Shape.Area > 0)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result, self.doc.getObject(result["name"])

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found, self.snapshot()), (code, path, before), err.message)
        return err

    def curve(self, name, points, bezier=False):
        if bezier:
            curve = Part.BezierCurve()
            curve.setPoles([App.Vector(*p) for p in points])
        else:
            curve = Part.BSplineCurve()
            curve.interpolate([App.Vector(*p) for p in points])
        self.doc.addObject("Part::Feature", name).Shape = curve.toShape()
        self.doc.recompute()
        return name

    def point(self, name, x, y, z):
        vertex = self.doc.addObject("Part::Vertex", name)
        vertex.X, vertex.Y, vertex.Z = x, y, z
        self.doc.recompute()
        return name

    def loop(self, bezier=False):
        return [self.curve("%s%d" % ("Bez" if bezier else "Spline", i), p, bezier) for i, p in enumerate(LOOP)]

    def assertReaches(self, obj, point):
        self.assertAlmostEqual(obj.Shape.distToShape(Part.Vertex(App.Vector(*point)))[0], 0, places=3)


class FillingTest(SurfaceTestCase):
    def test_box_top_edges_out_of_order_are_chained_and_reported(self):
        result, obj = self.create("surface.filling", {"boundary": TOP})
        self.assertEqual(result["boundary_order"], [0, 2, 1, 3])
        self.assertEqual([sub for _, subs in obj.BoundaryEdges for sub in subs], ["Edge2", "Edge10", "Edge6", "Edge12"])
        self.assertAlmostEqual(obj.Shape.Area, 100, places=3)
        self.assertEqual((result["shape"]["bbox"]["min"][2], result["shape"]["bbox"]["max"][2]), (10, 10))

    def test_free_point_raises_a_dome_through_it(self):
        self.point("Pt", 5, 5, 14)
        _, obj = self.create("surface.filling", {"boundary": TOP, "points": ["Pt"]})
        self.assertReaches(obj, (5, 5, 14))
        self.assertGreater(obj.Shape.Area, 120)

    def test_g1_support_faces_and_the_settings(self):
        self.point("Pt", 5, 5, 14)
        boundary = [dict(ref, continuity="G1", support="Face6") for ref in TOP]
        settings = {"degree": 4, "points_on_curve": 20, "iterations": 3, "anisotropy": True, "tolerance_2d": 1e-4,
                    "tolerance_3d": 1e-3, "tolerance_angular": 0.02, "tolerance_curvature": 0.2,
                    "maximum_degree": 9, "maximum_segments": 10}  # fmt: skip
        _, obj = self.create("surface.filling", dict(settings, boundary=boundary, points=["Pt"]))
        self.assertEqual((list(obj.BoundaryOrder), list(obj.BoundaryFaces)), ([1] * 4, ["Face6"] * 4))
        self.assertEqual((obj.Degree, obj.PointsOnCurve, obj.Iterations, obj.Anisotropy, obj.MaximumDegree,
                          obj.MaximumSegments), (4, 20, 3, True, 9, 10))  # fmt: skip
        self.assertEqual((obj.Tolerance2d, obj.Tolerance3d, obj.TolAngular, obj.TolCurvature), (1e-4, 1e-3, 0.02, 0.2))
        self.assertReaches(obj, (5, 5, 14))

    def test_unbound_edge_initial_face_and_a_whole_wire(self):
        line = self.doc.addObject("Part::Line", "Line")
        line.X1, line.Y1, line.Z1, line.X2, line.Y2, line.Z2 = 2, 2, 12, 8, 8, 12
        self.doc.addObject("Part::Feature", "Square").Shape = Part.makePolygon(
            [App.Vector(*p) for p in ((0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10), (0, 0, 10))])
        self.doc.recompute()
        _, obj = self.create("surface.filling", {"boundary": TOP, "unbound": ["Line"],
                                                 "initial": {"object": "Box", "sub": "Face6"}})  # fmt: skip
        self.assertEqual((obj.UnboundEdges[0][1], obj.InitialFace[1]), (("Edge1",), ["Face6"]))
        self.assertGreater(obj.Shape.Area, 110)
        result, flat = self.create("surface.filling", {"boundary": ["Square"]})
        self.assertEqual(result["boundary_order"], [0, 1, 2, 3])
        self.assertAlmostEqual(flat.Shape.Area, 100, places=3)

    def test_boundaries_that_do_not_close_one_loop_are_refused(self):
        circle = self.doc.addObject("Part::Circle", "Circle")
        self.doc.recompute()
        self.refused("surface.filling", {"boundary": TOP[:3]}, "invalid_params", "params.boundary")
        self.refused("surface.filling", {"boundary": ["Box"]}, "invalid_params", "params.boundary")
        err = self.refused("surface.filling", {"boundary": [circle.Name]}, "invalid_params", "params.boundary")
        self.assertIn("2 edges", err.message)

    def test_bad_continuity_and_support_faces_are_refused(self):
        self.point("Pt", 5, 5, 14)
        g1 = dict(TOP[0], continuity="G1")
        self.refused("surface.filling", {"boundary": [g1] + TOP[1:]}, "invalid_params", "params.boundary[0].support")
        self.refused("surface.filling", {"boundary": [dict(g1, support="Face5")] + TOP[1:]}, "invalid_params",
                     "params.boundary[0].support")  # fmt: skip
        self.refused("surface.filling", {"boundary": [dict(g1, support="Face9")] + TOP[1:]}, "bad_reference",
                     "params.boundary[0].support")  # fmt: skip
        self.refused("surface.filling", {"boundary": TOP, "points": [{"object": "Pt", "sub": "Edge1"}]},
                     "bad_reference", "params.points[0].sub")  # fmt: skip
        self.refused("surface.filling", {"boundary": TOP, "tolerance_3d": 0}, "invalid_params", "params.tolerance_3d")
        self.refused("surface.filling", {"boundary": TOP, "degree": 0}, "invalid_params", "params.degree")

    def test_g1_to_the_box_sides_cannot_be_built_and_rolls_back(self):
        """Tangent to two perpendicular sides at each corner: FreeCAD gives a face of area 0 (L2, confirmed)."""
        self.point("Pt", 5, 5, 14)
        sides = {"Edge2": "Face1", "Edge6": "Face2", "Edge10": "Face3", "Edge12": "Face4"}
        boundary = [dict(ref, continuity="G1", support=sides[ref["sub"]]) for ref in TOP]
        self.refused("surface.filling", {"boundary": boundary, "points": ["Pt"]}, "execution_error", None)


class GeomFillTest(SurfaceTestCase):
    def test_four_three_and_two_edges(self):
        edges = self.loop()
        result, obj = self.create("surface.geom_fill", {"edges": edges})
        self.assertEqual((obj.FillType, list(obj.ReversedList)), ("Stretched", [False] * 4))
        self.assertEqual((result["shape"]["bbox"]["min"][:2], result["shape"]["bbox"]["max"][:2]), ([0, 0], [10, 10]))
        self.assertGreater(obj.Shape.Area, 100)
        _, curved = self.create("surface.geom_fill", {"edges": edges[:3], "fill_type": "curved"})
        self.assertEqual(curved.FillType, "Curved")
        _, two = self.create("surface.geom_fill", {"edges": [edges[0], edges[2]], "reversed": [False, True]})
        self.assertEqual(list(two.ReversedList), [False, True])
        self.assertReaches(two, (5, 0, 2))

    def test_coons_on_bezier_edges(self):
        _, obj = self.create("surface.geom_fill", {"edges": self.loop(bezier=True), "fill_type": "coons"})
        self.assertEqual(obj.FillType, "Coons")
        self.assertGreater(obj.Shape.Area, 100)

    def test_refusals_leave_the_document_unchanged(self):
        edges = self.loop()
        far = self.curve("Far", [(50, 50, 0), (55, 50, 0), (60, 50, 3)])
        for params, path in (
            ({"edges": edges[:1]}, "params.edges"),
            ({"edges": edges + [far]}, "params.edges"),
            ({"edges": edges[:2] + [far]}, "params.edges"),
            ({"edges": edges, "reversed": [True]}, "params.reversed"),
            ({"edges": edges[:3], "fill_type": "coons"}, "params.fill_type"),  # B-splines (L2, confirmed)
            ({"edges": [edges[0], edges[2]], "fill_type": "curved"}, "params.fill_type"),
            ({"edges": [{"object": "Box", "sub": "Face1"}, edges[1]]}, "params.edges[0].sub"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("surface.geom_fill", params, "bad_reference" if path.endswith("sub") else
                             "invalid_params", path)  # fmt: skip


class SectionsTest(SurfaceTestCase):
    def test_surface_through_three_curves(self):
        names = [self.curve("S%d" % y, [(0, y, z), (5, y, z + 2), (10, y, z)]) for y, z in ((0, 0), (5, 1), (10, 0))]
        result, obj = self.create("surface.sections", {"sections": names})
        self.assertEqual([o.Name for o, _ in obj.NSections], names)
        self.assertEqual((result["shape"]["bbox"]["min"][:2], result["shape"]["bbox"]["max"][:2]), ([0, 0], [10, 10]))
        self.assertReaches(obj, (5, 5, 3))
        self.refused("surface.sections", {"sections": names[:1]}, "invalid_params", "params.sections")
        self.refused("surface.sections", {"sections": [names[0], "Nope"]}, "bad_reference", "params.sections[1]")


class CatalogTest(DocTestCase):
    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
