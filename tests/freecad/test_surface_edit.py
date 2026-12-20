# SPDX-License-Identifier: LGPL-3.0-only
"""surface.extend, surface.blend_curve and surface.cut (wave 8 T2, S5): a face grown by fractions of its size, a
blend edge joining two edge points, a freeform face cut into a shell, refusals with the document unchanged, undo."""

import json

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("surface.extend", "surface.blend_curve", "surface.cut")
TOP = {"object": "Box", "sub": "Face6"}  # the 10 mm cube's top face, U along x, V along y
FLAT = {"u_neg": 0, "u_pos": 0, "v_neg": 0, "v_pos": 0}


class SurfaceEditTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()

    def create(self, tool, params, shape_type):
        """Call a create tool; check its report and that one undo removes the feature."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        obj = self.doc.getObject(result["name"])
        self.assertEqual((result["label"], result["type"]), (obj.Label, obj.TypeId))
        self.assertEqual((result["shape"]["type"], result["shape"]["valid"]), (shape_type, True))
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

    def curve(self, name, points):
        curve = Part.BSplineCurve()
        curve.interpolate([App.Vector(*p) for p in points])
        self.doc.addObject("Part::Feature", name).Shape = curve.toShape()
        self.doc.recompute()
        return name

    def bbox(self, result):
        return result["shape"]["bbox"]["min"] + result["shape"]["bbox"]["max"]


class ExtendTest(SurfaceEditTestCase):
    def test_default_adds_a_twentieth_on_every_side(self):
        result, obj = self.create("surface.extend", {"face": TOP}, "Face")
        self.assertEqual(obj.Face[1], ["Face6"])
        self.assertAlmostEqual(obj.Shape.Area, 121, places=3)
        self.assertEqual(self.bbox(result), [-0.5, -0.5, 10, 10.5, 10.5, 10])

    def test_each_side_symmetry_samples_and_tolerance(self):
        result, obj = self.create("surface.extend", dict(FLAT, face=TOP, u_pos=0.5, v_neg=-0.2), "Face")
        self.assertEqual((obj.ExtendUSymetric, obj.ExtendVSymetric), (False, False))
        self.assertEqual(self.bbox(result), [0, 2, 10, 15, 10, 10])
        params = {"face": TOP, "symmetric_u": True, "u_pos": 0.1, "symmetric_v": True, "v_neg": 0.3,
                  "samples_u": 8, "samples_v": 9, "tolerance": 0.05}  # fmt: skip
        result, obj = self.create("surface.extend", params, "Face")
        self.assertEqual((obj.ExtendUNeg, obj.ExtendUPos, obj.ExtendVNeg, obj.ExtendVPos), (0.1, 0.1, 0.3, 0.3))
        self.assertEqual((obj.SampleU, obj.SampleV, obj.Tolerance), (8, 9, 0.05))
        self.assertEqual(self.bbox(result), [-1, -3, 10, 11, 13, 10])

    def test_refusals_leave_the_document_unchanged(self):
        for params, code, path in (
            ({"face": "Box"}, "invalid_params", "params.face"),
            ({"face": {"object": "Box", "sub": "Edge1"}}, "bad_reference", "params.face.sub"),
            ({"face": TOP, "u_pos": 11}, "invalid_params", "params.u_pos"),
            ({"face": TOP, "v_neg": -0.6}, "invalid_params", "params.v_neg"),
            ({"face": TOP, "symmetric_u": True, "u_neg": 0.1, "u_pos": 0.2}, "invalid_params", "params.u_pos"),
            ({"face": TOP, "samples_v": 1}, "invalid_params", "params.samples_v"),
            ({"face": TOP, "tolerance": 0}, "invalid_params", "params.tolerance"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("surface.extend", params, code, path)


class BlendCurveTest(SurfaceEditTestCase):
    def setUp(self):
        super().setUp()
        self.curve("A", [(0, 0, 0), (5, 2, 0), (10, 0, 0)])
        self.curve("B", [(20, 10, 5), (25, 12, 5), (30, 10, 5)])

    def test_blend_joins_the_two_edge_points(self):
        _, obj = self.create("surface.blend_curve", {"start": "A", "end": "B"}, "Edge")
        self.assertEqual((obj.StartEdge[1], obj.EndEdge[1], obj.StartContinuity, obj.EndContinuity),
                         (["Edge1"], ["Edge1"], 2, 2))  # fmt: skip
        ends = [v.Point for v in obj.Shape.Vertexes]
        self.assertLess((ends[0] - App.Vector(0, 0, 0)).Length, 1e-6)
        self.assertLess((ends[1] - App.Vector(20, 10, 5)).Length, 1e-6)

    def test_parameters_continuity_and_size(self):
        params = {"start": {"object": "A", "sub": "Edge1"}, "end": "B", "start_parameter": 1, "end_parameter": 0.5,
                  "start_continuity": 1, "end_continuity": 0, "start_size": 3, "end_size": -2}  # fmt: skip
        _, obj = self.create("surface.blend_curve", params, "Edge")
        self.assertEqual((obj.StartParameter, obj.EndParameter, obj.StartSize, obj.EndSize), (1, 0.5, 3, -2))
        self.assertEqual(obj.Shape.Edges[0].Curve.Degree, 1 + 0 + 1)  # start + end continuity + 1
        for name, point in (("A", (10, 0, 0)), ("B", (25, 12, 5))):
            self.assertAlmostEqual(obj.Shape.distToShape(self.shape(name))[0], 0, places=6)
            self.assertAlmostEqual(obj.Shape.distToShape(Part.Vertex(App.Vector(*point)))[0], 0, places=6)

    def test_refusals_leave_the_document_unchanged(self):
        for params, code, path in (
            ({"start": "A", "end": "A"}, "invalid_params", "params.end"),
            ({"start": "Box", "end": "B"}, "invalid_params", "params.start"),
            ({"start": "A", "end": {"object": "Box", "sub": "Face1"}}, "bad_reference", "params.end.sub"),
            ({"start": "A", "end": "B", "start_parameter": 1.5}, "invalid_params", "params.start_parameter"),
            ({"start": "A", "end": "B", "end_continuity": 22}, "invalid_params", "params.end_continuity"),
            ({"start": "A", "end": "B", "start_size": 101}, "invalid_params", "params.start_size"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("surface.blend_curve", params, code, path)


class CutTest(SurfaceEditTestCase):
    def setUp(self):
        super().setUp()
        sheet = Part.BSplineSurface()
        sheet.interpolate([[App.Vector(x, y, 10 + ((x - 5) ** 2 + (y - 5) ** 2) * 0.02) for y in range(0, 11, 2)]
                           for x in range(0, 11, 2)])  # fmt: skip
        self.doc.addObject("Part::Feature", "Sheet").Shape = sheet.toShape()
        cylinder = self.doc.addObject("Part::Cylinder", "Cyl")
        cylinder.Radius, cylinder.Height, cylinder.Placement.Base = 2, 30, App.Vector(5, 5, -10)
        self.doc.recompute()

    def test_freeform_face_cut_by_a_cylinder_gives_a_shell_with_a_hole(self):
        result, obj = self.create("surface.cut", {"shape": "Sheet", "tool": "Cyl"}, "Shell")
        self.assertEqual([o.Name for o, _ in obj.ShapeList], ["Sheet", "Cyl"])
        self.assertEqual(result["shape"]["faces"], 1)
        self.assertLess(obj.Shape.Area, self.shape("Sheet").Area - 12)  # the hole is about pi * 2² mm²
        axis = Part.makeLine(App.Vector(5, 5, 0), App.Vector(5, 5, 20))
        self.assertAlmostEqual(obj.Shape.distToShape(axis)[0], 2, places=2)

    def test_refusals_leave_the_document_unchanged(self):
        self.refused("surface.cut", {"shape": "Sheet", "tool": "Sheet"}, "invalid_params", "params.tool")
        self.refused("surface.cut", {"shape": "Sheet", "tool": "Nope"}, "bad_reference", "params.tool")


class CatalogTest(DocTestCase):
    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
