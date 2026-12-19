# SPDX-License-Identifier: LGPL-3.0-only
"""draft.* 2D objects (wave 7 T1, S2, S8): each object, placement or reference face, refusals, undo."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("draft.line", "draft.wire", "draft.arc", "draft.arc_3_points", "draft.circle", "draft.ellipse",
         "draft.rectangle", "draft.polygon", "draft.bspline", "draft.bezier", "draft.point",
         "draft.fillet")  # fmt: skip


class DraftCreateTestCase(DocTestCase):
    def create(self, tool, params):
        """Call a create tool; check its report and that one undo removes the object."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        obj = self.doc.getObject(result["name"])
        self.assertEqual((result["label"], result["type"]), (obj.Label, obj.TypeId))
        self.assertEqual((result["shape"]["null"], result["shape"]["valid"]), (False, True))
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

    def box(self):
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube; Face6 is the top, z = 10
        self.doc.recompute()


class ObjectsTest(DraftCreateTestCase):
    def test_line(self):
        result, obj = self.create("draft.line", {"start": [1, 2, 0], "end": [11, 2, 0]})
        self.assertEqual(result["draft_type"], "Wire")
        ends = [v.Point for v in obj.Shape.Vertexes]
        self.assertVectorAlmostEqual(ends[0], (1, 2, 0))
        self.assertVectorAlmostEqual(ends[1], (11, 2, 0))

    def test_wire_closed_with_a_face(self):
        _, obj = self.create("draft.wire", {"points": [[0, 0, 0], [10, 0, 0], [10, 5, 0]], "closed": True,
                                            "fill": True})  # fmt: skip
        self.assertEqual((len(obj.Shape.Edges), len(obj.Shape.Faces)), (3, 1))
        self.assertAlmostEqual(obj.Shape.Area, 25)
        _, open_wire = self.create("draft.wire", {"points": [[0, 0, 0], [10, 0, 0], [10, 5, 0]]})
        self.assertEqual((len(open_wire.Shape.Edges), open_wire.Shape.isClosed()), (2, False))

    def test_arc_by_centre_and_angles(self):
        result, obj = self.create("draft.arc", {"center": [5, 0, 0], "radius": 4, "start_angle": 0,
                                                "end_angle": 90})  # fmt: skip
        self.assertEqual(result["draft_type"], "Circle")
        self.assertAlmostEqual(obj.Shape.Edges[0].Curve.Radius, 4)
        self.assertAlmostEqual(obj.Shape.Length, 2 * math.pi)
        self.assertVectorAlmostEqual(obj.Shape.Edges[0].Curve.Center, (5, 0, 0))

    def test_arc_through_three_points(self):
        _, obj = self.create("draft.arc_3_points", {"points": [[0, 0, 0], [5, 5, 0], [10, 0, 0]]})
        self.assertAlmostEqual(obj.Shape.Edges[0].Curve.Radius, 5)
        ends = sorted(tuple(round(c, 6) for c in v.Point) for v in obj.Shape.Vertexes)
        self.assertEqual(ends, [(0, 0, 0), (10, 0, 0)])

    def test_circle_ellipse_rectangle_and_polygon(self):
        _, circle = self.create("draft.circle", {"radius": 5, "center": [1, 1, 0]})
        self.assertAlmostEqual(circle.Shape.Edges[0].Curve.Radius, 5)
        _, ellipse = self.create("draft.ellipse", {"major_radius": 10, "minor_radius": 4})
        box = ellipse.Shape.BoundBox
        self.assertEqual((round(box.XLength, 6), round(box.YLength, 6)), (20, 8))
        _, rect = self.create("draft.rectangle", {"length": 20, "height": 10, "corner": [5, 0, 0]})
        box = rect.Shape.BoundBox
        self.assertEqual([round(v, 6) for v in (box.XMin, box.XMax, box.YMin, box.YMax)], [5, 25, 0, 10])
        _, inscribed = self.create("draft.polygon", {"sides": 6, "radius": 5})
        self.assertEqual(len(inscribed.Shape.Edges), 6)
        self.assertAlmostEqual(inscribed.Shape.BoundBox.XLength, 10)  # corners on the circle
        _, around = self.create("draft.polygon", {"sides": 6, "radius": 5, "inscribed": False})
        self.assertAlmostEqual(around.Shape.BoundBox.YLength, 10)  # sides tangent to the circle

    def test_bspline_and_bezier(self):
        result, spline = self.create("draft.bspline", {"points": [[0, 0, 0], [5, 5, 0], [10, 0, 0]]})
        self.assertEqual(result["draft_type"], "BSpline")
        self.assertEqual(type(spline.Shape.Edges[0].Curve).__name__, "BSplineCurve")
        points = [[0, 0, 0], [2, 5, 0], [5, 5, 0], [7, 0, 0], [9, -3, 0], [12, 0, 0], [14, 2, 0]]
        result, cubic = self.create("draft.bezier", {"points": points, "degree": 3})
        self.assertEqual((result["draft_type"], cubic.Degree, len(cubic.Shape.Edges)), ("BezCurve", 3, 2))
        _, single = self.create("draft.bezier", {"points": points[:4]})
        self.assertEqual((single.Degree, len(single.Shape.Edges)), (3, 1))

    def test_point(self):
        result, obj = self.create("draft.point", {"point": [1, 2, 3]})
        self.assertEqual(result["draft_type"], "Point")
        self.assertVectorAlmostEqual(obj.Shape.Vertexes[0].Point, (1, 2, 3))

    def test_fillet_and_chamfer_between_two_lines(self):
        first = self.call("draft.line", {"start": [0, 0, 0], "end": [10, 0, 0]})["name"]
        second = self.call("draft.line", {"start": [10, 0, 0], "end": [10, 10, 0]})["name"]
        result, fillet = self.create("draft.fillet", {"edges": [first, {"object": second, "sub": "Edge1"}],
                                                      "radius": 2})  # fmt: skip
        self.assertEqual((result["draft_type"], len(fillet.Shape.Edges)), ("Fillet", 3))
        self.assertAlmostEqual(fillet.Shape.Edges[1].Curve.Radius, 2)
        _, chamfer = self.create("draft.fillet", {"edges": [first, second], "radius": 2, "chamfer": True})
        self.assertEqual(type(chamfer.Shape.Edges[1].Curve).__name__, "Line")
        self.assertIsNotNone(self.doc.getObject(first))  # the sources stay

    def test_created_in_the_named_document_not_the_active_one(self):
        other = self.call("document.create", {"name": "Other"})["document"]
        self.addCleanup(App.closeDocument, other)
        result = self.call("draft.circle", {"radius": 3, "document": self.doc_name})
        self.assertIsNotNone(self.doc.getObject(result["name"]))
        self.assertEqual(App.getDocument(other).Objects, [])
        self.assertEqual(App.ActiveDocument.Name, other)


class PlaneTest(DraftCreateTestCase):
    def test_placement_moves_and_turns_the_object(self):
        placement = {"position": [10, 0, 0], "axis": [1, 0, 0], "angle": 90}
        result, circle = self.create("draft.circle", {"radius": 5, "center": [0, 0, 2], "placement": placement})
        edge = circle.Shape.Edges[0]
        self.assertVectorAlmostEqual(edge.Curve.Center, (10, -2, 0))
        self.assertVectorAlmostEqual([abs(c) for c in edge.Curve.Axis], (0, 1, 0))
        self.assertEqual(result["placement"]["angle"], 90)
        _, point = self.create("draft.point", {"point": [1, 0, 0], "placement": placement})
        self.assertVectorAlmostEqual(point.Shape.Vertexes[0].Point, (11, 0, 0))

    def test_reference_face_places_the_coordinates_on_it(self):
        self.box()
        top = {"object": "Box", "sub": "Face6"}
        _, rect = self.create("draft.rectangle", {"length": 2, "height": 1, "plane": top})
        box = rect.Shape.BoundBox
        self.assertEqual([round(v, 6) for v in (box.XMin, box.YMin, box.ZMin, box.ZMax)], [5, 5, 10, 10])
        _, line = self.create("draft.line", {"start": [0, 0, 0], "end": [1, 0, 0], "plane": top})
        self.assertVectorAlmostEqual(line.Shape.Vertexes[0].Point, (5, 5, 10))

    def test_reference_face_of_a_feature_inside_a_moved_body(self):
        body, _, pad = self.make_plate()  # 100 x 60 x 8
        self.doc.getObject(body).Placement.Base = App.Vector(0, 0, 5)
        self.doc.recompute()
        top = self.find_face(pad, (0, 0, 1))
        _, circle = self.create("draft.circle", {"radius": 2, "plane": {"object": pad, "sub": top}})
        self.assertAlmostEqual(circle.Shape.Edges[0].Curve.Center.z, 13)

    def test_placement_and_face_together_or_a_bad_face_are_refused(self):
        self.box()
        self.doc.addObject("Part::Cylinder", "Cylinder")
        self.doc.recompute()
        face = {"object": "Box", "sub": "Face6"}
        self.refused("draft.circle", {"radius": 1, "plane": face, "placement": {"position": [0, 0, 0]}},
                     "invalid_params", "params.plane")  # fmt: skip
        self.refused("draft.circle", {"radius": 1, "plane": {"object": "Cylinder", "sub": "Face1"}},
                     "invalid_params", "params.plane.sub")  # fmt: skip
        self.refused("draft.circle", {"radius": 1, "plane": {"object": "Box", "sub": "Face9"}}, "bad_reference",
                     "params.plane.sub")  # fmt: skip
        self.refused("draft.circle", {"radius": 1, "plane": {"object": "Nope", "sub": "Face1"}}, "bad_reference",
                     "params.plane.object")  # fmt: skip
        self.refused("draft.circle", {"radius": 1, "placement": {"axis": [0, 0, 0], "angle": 5}}, "invalid_params",
                     "params.placement.axis")  # fmt: skip


class RefusalTest(DraftCreateTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        line = self.call("draft.line", {"start": [0, 0, 0], "end": [10, 0, 0]})["name"]
        far = self.call("draft.line", {"start": [50, 50, 0], "end": [60, 50, 0]})["name"]
        for tool, params, path in (
            ("draft.line", {"start": [0, 0, 0], "end": [0, 0, 0]}, "params.end"),
            ("draft.line", {"start": [0, 0], "end": [1, 0, 0]}, "params.start"),
            ("draft.wire", {"points": [[0, 0, 0]]}, "params.points"),
            ("draft.wire", {"points": [[0, 0, 0], [1, 0, 0]], "closed": True}, "params.points"),
            ("draft.circle", {"radius": 0}, "params.radius"),
            ("draft.arc", {"radius": 2, "start_angle": 30, "end_angle": 30}, "params.end_angle"),
            ("draft.ellipse", {"major_radius": 4, "minor_radius": 10}, "params.minor_radius"),
            ("draft.rectangle", {"length": 0, "height": 10}, "params.length"),
            ("draft.polygon", {"sides": 2, "radius": 5}, "params.sides"),
            ("draft.bezier", {"points": [[0, 0, 0], [1, 1, 0], [2, 0, 0]], "degree": 0}, "params.degree"),
            ("draft.fillet", {"edges": [line], "radius": 2}, "params.edges"),
            ("draft.fillet", {"edges": [line, line], "radius": 0}, "params.radius"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, "invalid_params", path)
        self.refused("draft.arc_3_points", {"points": [[0, 0, 0], [5, 0, 0], [10, 0, 0]]}, "execution_error", None)
        self.refused("draft.fillet", {"edges": [line, far], "radius": 2}, "execution_error", None)
        self.refused("draft.fillet", {"edges": [line, {"object": far, "sub": "Face1"}], "radius": 2},
                     "bad_reference", "params.edges[1].sub")  # fmt: skip

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
