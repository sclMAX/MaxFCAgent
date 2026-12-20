# SPDX-License-Identifier: LGPL-3.0-only
"""draft.* conversions, trim and extend (wave 7 T4, S5, S6): each rule, refusals, undo."""

import json
import math

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("draft.upgrade", "draft.downgrade", "draft.draftify", "draft.wire_to_bspline", "draft.to_sketch",
         "draft.shape2dview", "draft.trim_extend")  # fmt: skip


class DraftConvertTestCase(DocTestCase):
    def converted(self, tool, params):
        """Call a tool; check that one undo restores the document, then redo."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        found = (err.details or {}).get("path")
        self.assertEqual((err.code, found, self.snapshot()), (code, path, before), err.message)

    def line(self, start, end, **extra):
        return self.call("draft.line", dict({"start": start, "end": end}, **extra))["name"]

    def box(self):
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube
        self.doc.recompute()
        return "Box"

    def ends(self, name):
        shape = self.shape(name)
        return [tuple(round(c, 6) for c in v.Point) for v in shape.Wires[0].OrderedVertexes] if shape.Wires else \
            [tuple(round(c, 6) for c in v.Point) for v in shape.Vertexes]  # fmt: skip


class ConvertTest(DraftConvertTestCase):
    def test_upgrade_joins_two_touching_lines_into_a_wire(self):
        first, second = self.line([0, 0, 0], [10, 0, 0]), self.line([10, 0, 0], [10, 10, 0])
        result = self.converted("draft.upgrade", {"objects": [first, second], "delete": True})
        [made] = result["created"]
        self.assertEqual((made["type"], made["shape"]["valid"]), ("Part::Feature", True))
        wire = self.shape(made["name"])
        self.assertEqual((len(wire.Wires), len(wire.Edges)), (1, 2))
        self.assertEqual(sorted(r["name"] for r in result["removed"]), sorted([first, second]))
        self.assertEqual({(r["type"], r["draft_type"]) for r in result["removed"]}, {("Part::FeaturePython", "Wire")})
        self.assertEqual(result["changed"], [])

    def test_upgrade_closes_a_draft_wire_in_place(self):
        wire = self.call("draft.wire", {"points": [[0, 0, 0], [10, 0, 0], [10, 10, 0]]})["name"]
        result = self.converted("draft.upgrade", {"objects": [wire]})
        self.assertEqual(([c["name"] for c in result["changed"]], result["created"]), ([wire], []))
        self.assertTrue(self.doc.getObject(wire).Closed)
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual((self.doc.getObject(wire).Closed, self.ends(wire)), (False, [(0, 0, 0), (10, 0, 0),
                                                                                    (10, 10, 0)]))  # fmt: skip

    def test_downgrade_a_rectangle_into_a_wire_then_edges(self):
        rect = self.call("draft.rectangle", {"length": 20, "height": 10})["name"]
        result = self.converted("draft.downgrade", {"objects": [rect], "delete": True})
        [wire] = result["created"]
        self.assertEqual([r["name"] for r in result["removed"]], [rect])
        self.assertEqual((len(self.shape(wire["name"]).Faces), len(self.shape(wire["name"]).Edges)), (0, 4))
        result = self.converted("draft.downgrade", {"objects": [wire["name"]], "delete": True})
        self.assertEqual([len(self.shape(c["name"]).Edges) for c in result["created"]], [1, 1, 1, 1])

    def test_draftify_a_part_object_into_draft_wires(self):
        box = self.box()
        result = self.converted("draft.draftify", {"objects": [box]})
        self.assertEqual([c["draft_type"] for c in result["created"]], ["Wire"] * 6)
        self.assertEqual(result["removed"], [])
        result = self.converted("draft.draftify", {"objects": [box], "delete": True})
        self.assertEqual(([r["name"] for r in result["removed"]], len(result["created"])), ([box], 6))

    def test_wire_to_bspline_and_back(self):
        wire = self.call("draft.wire", {"points": [[0, 0, 0], [10, 5, 0], [20, 0, 0]],
                                        "placement": {"position": [0, 0, 3]}})["name"]  # fmt: skip
        spline = self.converted("draft.wire_to_bspline", {"object": wire})
        self.assertEqual((spline["draft_type"], spline["placement"]["position"]), ("BSpline", [0, 0, 3]))
        self.assertEqual(type(self.shape(spline["name"]).Edges[0].Curve).__name__, "BSplineCurve")
        self.assertEqual(self.ends(spline["name"]), [(0, 0, 3), (20, 0, 3)])
        back = self.converted("draft.wire_to_bspline", {"object": spline["name"]})
        self.assertEqual((back["draft_type"], len(self.shape(back["name"]).Edges)), ("Wire", 2))
        self.assertEqual(self.ends(back["name"]), [(0, 0, 3), (10, 5, 3), (20, 0, 3)])
        self.assertIsNotNone(self.doc.getObject(wire))  # the source stays, as Draft_WireToBSpline

    def test_draft_to_sketch_keeps_the_geometry(self):
        lines = [self.line([0, 0, 0], [10, 0, 0]), self.line([10, 0, 0], [10, 10, 0])]
        result = self.converted("draft.to_sketch", {"objects": lines, "autoconstraints": True})
        sketch = self.doc.getObject(result["name"])
        self.assertEqual((result["type"], sketch.GeometryCount), ("Sketcher::SketchObject", 2))
        self.assertGreater(len(sketch.Constraints), 0)
        self.assertEqual(result["removed"], [])

    def test_shape2dview_projects_a_solid_or_its_faces(self):
        box = self.box()
        result = self.converted("draft.shape2dview", {"object": box, "projection": [0, 0, 1]})
        self.assertEqual((result["draft_type"], result["shape"]["valid"]), ("Shape2DView", True))
        self.assertAlmostEqual(self.shape(result["name"]).BoundBox.ZLength, 0)
        faces = self.converted("draft.shape2dview", {"object": box, "faces": ["Face6"]})
        self.assertEqual(len(self.shape(faces["name"]).Edges), 4)


class TrimExtendTest(DraftConvertTestCase):
    def trim(self, params):
        """Trim or extend; undo puts the object's ends and placement back, redo the new ones."""
        obj = self.doc.getObject(params["object"])
        before = (self.ends(obj.Name), obj.Placement)
        result = self.converted("draft.trim_extend", params)
        self.assertEqual(result["shape"]["valid"], True)
        after = (self.ends(obj.Name), obj.Placement)
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual((self.ends(obj.Name), obj.Placement), before)
        self.doc.redo()
        self.doc.recompute()
        self.assertEqual((self.ends(obj.Name), obj.Placement), after)
        return result

    def test_line_extended_or_trimmed_by_a_length(self):
        line = self.line([0, 0, 0], [10, 0, 0])
        result = self.trim({"object": line, "end": "end", "length": 5})
        self.assertEqual((result["end"], self.ends(line)), ([15, 0, 0], [(0, 0, 0), (15, 0, 0)]))
        self.trim({"object": line, "end": "start", "length": 5})
        self.assertEqual(self.ends(line), [(-5, 0, 0), (15, 0, 0)])
        self.trim({"object": line, "end": "end", "length": -4})
        self.assertEqual(self.ends(line), [(-5, 0, 0), (11, 0, 0)])

    def test_line_extended_or_trimmed_to_a_target(self):
        line = self.line([0, 0, 0], [10, 0, 0])
        beyond = self.line([20, -5, 0], [20, 5, 0])
        self.trim({"object": line, "end": "end", "to": beyond})
        self.assertEqual(self.ends(line), [(0, 0, 0), (20, 0, 0)])
        across = self.line([4, -5, 0], [4, 5, 0])
        self.trim({"object": line, "end": "end", "to": {"object": across, "sub": "Edge1"}})
        self.assertEqual(self.ends(line), [(0, 0, 0), (4, 0, 0)])

    def test_line_with_a_placement_lands_on_the_global_target(self):
        line = self.line([0, 0, 0], [10, 0, 0], placement={"position": [100, 0, 0], "axis": [0, 0, 1],
                                                          "angle": 90})  # fmt: skip
        target = self.line([90, 30, 0], [110, 30, 0])
        result = self.trim({"object": line, "end": "end", "to": target})
        self.assertEqual((result["end"], self.ends(line)), ([100, 30, 0], [(100, 0, 0), (100, 30, 0)]))

    def test_wire_end_trimmed_across_a_corner_and_extended(self):
        wire = self.call("draft.wire", {"points": [[0, 0, 0], [10, 0, 0], [10, 10, 0]]})["name"]
        self.trim({"object": wire, "end": "end", "length": 5})
        self.assertEqual(self.ends(wire), [(0, 0, 0), (10, 0, 0), (10, 15, 0)])
        self.trim({"object": wire, "end": "end", "length": -17})
        self.assertEqual(self.ends(wire), [(0, 0, 0), (8, 0, 0)])
        self.trim({"object": wire, "end": "start", "length": 3})
        self.assertEqual(self.ends(wire), [(-3, 0, 0), (8, 0, 0)])

    def test_arc_extended_or_trimmed_by_an_angle_or_to_a_target(self):
        arc = self.call("draft.arc", {"radius": 5, "start_angle": 0, "end_angle": 90})["name"]
        obj = self.doc.getObject(arc)
        self.trim({"object": arc, "end": "end", "angle": 30})
        self.assertEqual((obj.FirstAngle.Value, obj.LastAngle.Value), (0, 120))
        self.trim({"object": arc, "end": "start", "angle": -30})
        self.assertAlmostEqual(obj.Shape.Length, 5 * math.radians(90))
        self.assertAlmostEqual(obj.FirstAngle.Value, 30)
        self.trim({"object": arc, "end": "start", "angle": 60})  # past 0 degrees
        self.assertAlmostEqual(obj.FirstAngle.Value, 330)
        self.assertAlmostEqual(obj.Shape.Length, 5 * math.radians(150))
        target = self.line([-3, -10, 0], [-3, 10, 0])
        result = self.trim({"object": arc, "end": "end", "to": target})
        self.assertVectorAlmostEqual(result["end"], (-3, 4, 0))
        self.assertAlmostEqual(obj.LastAngle.Value, math.degrees(math.atan2(4, -3)))

    def test_unsupported_objects_and_bad_targets_are_refused(self):
        line = self.line([0, 0, 0], [10, 0, 0])
        parallel = self.line([0, 5, 0], [10, 5, 0])
        behind = self.line([-5, -5, 0], [-5, 5, 0])
        arc = self.call("draft.arc", {"radius": 5, "start_angle": 0, "end_angle": 90})["name"]
        far = self.line([20, -5, 0], [20, 5, 0])
        closed = self.call("draft.wire", {"points": [[0, 0, 0], [10, 0, 0], [10, 10, 0]], "closed": True})["name"]
        circle = self.call("draft.circle", {"radius": 3})["name"]
        spline = self.call("draft.bspline", {"points": [[0, 0, 0], [5, 5, 0], [10, 0, 0]]})["name"]
        for params, path in (
            ({"object": self.box(), "end": "end", "length": 1}, "params.object"),
            ({"object": closed, "end": "end", "length": 1}, "params.object"),
            ({"object": circle, "end": "end", "angle": 10}, "params.object"),
            ({"object": spline, "end": "end", "length": 1}, "params.object"),
            ({"object": line, "end": "end"}, "params"),
            ({"object": line, "end": "end", "length": 1, "to": far}, "params"),
            ({"object": line, "end": "end", "length": -10}, "params.length"),
            ({"object": line, "end": "end", "length": 0}, "params.length"),
            ({"object": line, "end": "end", "angle": 10}, "params.angle"),
            ({"object": line, "end": "end", "to": parallel}, "params.to"),
            ({"object": line, "end": "end", "to": behind}, "params.to"),
            ({"object": arc, "end": "end", "length": 1}, "params.length"),
            ({"object": arc, "end": "end", "angle": 270}, "params.angle"),
            ({"object": arc, "end": "start", "angle": -90}, "params.angle"),
            ({"object": arc, "end": "end", "to": far}, "params.to"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("draft.trim_extend", params, "invalid_params", path)


class RefusalTest(DraftConvertTestCase):
    def test_conversions_that_do_nothing_or_fail_are_refused(self):
        line = self.line([0, 0, 0], [10, 0, 0])
        tilted = self.line([0, 0, 0], [0, 0, 10])
        box = self.box()
        self.refused("draft.upgrade", {"objects": [line]}, "execution_error", None)
        point = self.call("draft.point", {"point": [1, 2, 0]})["name"]
        self.refused("draft.downgrade", {"objects": [point]}, "execution_error", None)
        self.refused("draft.wire_to_bspline", {"object": box}, "invalid_params", "params.object")
        self.refused("draft.to_sketch", {"objects": [box]}, "execution_error", None)
        self.refused("draft.to_sketch", {"objects": [line, tilted, self.line([0, 0, 0], [0, 10, 5])]},
                     "execution_error", None)  # fmt: skip
        self.refused("draft.shape2dview", {"object": box, "projection": [0, 0, 0]}, "invalid_params",
                     "params.projection")  # fmt: skip
        self.refused("draft.shape2dview", {"object": box, "faces": ["Face9"]}, "bad_reference", "params.faces[0]")
        self.refused("draft.upgrade", {"objects": ["Nope"]}, "bad_reference", "params.objects[0]")

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
