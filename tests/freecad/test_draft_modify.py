# SPDX-License-Identifier: LGPL-3.0-only
"""draft.* modifications (wave 7 T3, S4, S6 stretch): each operation's effect, copy vs in place, the created,
changed and removed objects it reports, subelement moves, refusals and undo."""

import json

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("draft.move", "draft.rotate", "draft.scale", "draft.mirror", "draft.offset", "draft.join", "draft.split",
         "draft.clone", "draft.copy", "draft.extrude", "draft.heal", "draft.move_subelements")  # fmt: skip


class DraftModifyTestCase(DocTestCase):
    def state(self):
        self.doc.recompute()
        return {o.Name: self.bbox(o.Name) for o in self.doc.Objects if hasattr(o, "Shape")}

    def bbox(self, name):
        box = self.doc.getObject(name).Shape.BoundBox
        return [round(v, 6) for v in (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)]

    def modify(self, tool, params):
        """Call a modification; check its reports and that one undo restores every object and its geometry."""
        before = self.state()
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        for report in result["created"] + result["changed"]:
            obj = self.doc.getObject(report["name"])
            self.assertEqual((report["type"], report["shape"]["valid"]), (obj.TypeId, True))
        self.doc.undo()
        self.assertEqual(self.state(), before)
        self.doc.redo()
        self.doc.recompute()
        return result

    def names(self, reports):
        return [r["name"] for r in reports]

    def refused(self, tool, params, code, path):
        before = self.snapshot(), self.state()
        err = self.call_error(tool, params)
        details = err.details or {}
        found = details.get("path") or next((e["path"] for e in details.get("errors", [])), None)
        self.assertEqual((err.code, found, (self.snapshot(), self.state())), (code, path, before), err.message)

    def line(self, start, end):
        return self.call("draft.line", {"start": start, "end": end})["name"]

    def wire(self, points, closed=False):
        return self.call("draft.wire", {"points": points, "closed": closed})["name"]


class PlacementTest(DraftModifyTestCase):
    def test_move_in_place_or_as_a_copy(self):
        line = self.line([0, 0, 0], [10, 0, 0])
        result = self.modify("draft.move", {"objects": [line], "vector": [0, 5, 0]})
        self.assertEqual((result["created"], self.names(result["changed"]), result["removed"]), ([], [line], []))
        self.assertEqual(self.bbox(line), [0, 5, 0, 10, 5, 0])
        result = self.modify("draft.move", {"objects": [line], "vector": [0, 0, 2], "copy": True})
        self.assertEqual((len(result["created"]), result["changed"]), (1, []))
        self.assertEqual(result["created"][0]["shape"]["bbox"]["min"], [0, 5, 2])
        self.assertEqual(self.bbox(line), [0, 5, 0, 10, 5, 0])

    def test_rotate_about_a_centre_and_axis(self):
        line = self.line([10, 0, 0], [20, 0, 0])
        self.modify("draft.rotate", {"objects": [line], "angle": 90, "center": [10, 0, 0]})
        self.assertEqual(self.bbox(line), [10, 0, 0, 10, 10, 0])
        result = self.modify("draft.rotate", {"objects": [line], "angle": 90, "center": [10, 0, 0],
                                              "axis": [1, 0, 0], "copy": True})  # fmt: skip
        self.assertEqual(self.bbox(result["created"][0]["name"]), [10, 0, 0, 10, 0, 10])
        self.assertEqual(self.bbox(line), [10, 0, 0, 10, 10, 0])

    def test_scale_in_place_as_a_copy_or_a_clone(self):
        rect = self.call("draft.rectangle", {"length": 10, "height": 5, "corner": [10, 0, 0]})["name"]
        result = self.modify("draft.scale", {"objects": [rect], "factors": [2, 3, 1], "center": [10, 0, 0],
                                             "copy": True})  # fmt: skip
        self.assertEqual(self.bbox(result["created"][0]["name"]), [10, 0, 0, 30, 15, 0])
        result = self.modify("draft.scale", {"objects": [rect], "factors": [2, 2, 2], "clone": True})
        self.assertEqual(result["created"][0]["draft_type"], "Clone")
        self.assertEqual(self.bbox(result["created"][0]["name"]), [20, 0, 0, 40, 10, 0])
        self.modify("draft.scale", {"objects": [rect], "factors": [0.5, 0.5, 1], "center": [10, 0, 0]})
        self.assertEqual(self.bbox(rect), [10, 0, 0, 15, 2.5, 0])

    def test_mirror_by_two_points_or_across_a_face(self):
        rect = self.call("draft.rectangle", {"length": 10, "height": 5})["name"]
        result = self.modify("draft.mirror", {"objects": [rect], "points": [[20, 0, 0], [20, 1, 0]]})
        self.assertEqual((result["created"][0]["type"], result["changed"]), ("Part::Mirroring", []))
        self.assertEqual(self.bbox(result["created"][0]["name"]), [30, 0, 0, 40, 5, 0])
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube; Face6 is the top, z = 10
        result = self.modify("draft.mirror", {"objects": [rect], "across": {"object": "Box", "sub": "Face6"}})
        self.assertEqual(self.bbox(result["created"][0]["name"]), [0, 0, 20, 10, 5, 20])


class ShapeTest(DraftModifyTestCase):
    def test_offset_as_a_copy_in_place_and_bound(self):
        rect = self.call("draft.rectangle", {"length": 10, "height": 5})["name"]
        result = self.modify("draft.offset", {"object": rect, "distance": -1, "copy": True})
        self.assertEqual(result["created"][0]["draft_type"], "Rectangle")
        self.assertEqual(self.bbox(result["created"][0]["name"]), [-1, -1, 0, 11, 6, 0])
        self.modify("draft.offset", {"object": rect, "distance": 1})  # positive: to the left, inside CCW
        self.assertEqual(self.bbox(rect), [1, 1, 0, 9, 4, 0])
        circle = self.call("draft.circle", {"radius": 5})["name"]
        self.modify("draft.offset", {"object": circle, "distance": 2})
        self.assertAlmostEqual(self.shape(circle).Edges[0].Curve.Radius, 7)
        line = self.line([0, 0, 0], [10, 0, 0])
        result = self.modify("draft.offset", {"object": line, "distance": 2, "bind": True})
        self.assertEqual((result["created"][0]["type"], result["removed"]), ("Part::Feature", [line]))
        self.assertAlmostEqual(self.shape(result["created"][0]["name"]).Area, 20)

    def test_join_reports_the_removed_wires(self):
        first, second = self.line([0, 0, 0], [10, 0, 0]), self.line([10, 0, 0], [10, 10, 0])
        result = self.modify("draft.join", {"objects": [first, second]})
        self.assertEqual((self.names(result["changed"]), result["removed"], result["created"]), ([first], [second], []))
        self.assertEqual(len(self.shape(first).Edges), 2)

    def test_split_an_open_wire_at_a_point_and_a_closed_one_at_an_edge(self):
        wire = self.wire([[0, 0, 0], [10, 0, 0], [10, 10, 0]])
        result = self.modify("draft.split", {"object": wire, "edge": 1, "point": [4, 0, 0]})
        self.assertEqual((self.names(result["changed"]), len(result["created"])), ([wire], 1))
        self.assertEqual(self.bbox(wire), [0, 0, 0, 4, 0, 0])
        self.assertEqual(self.bbox(result["created"][0]["name"]), [4, 0, 0, 10, 10, 0])
        square = self.wire([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], closed=True)
        result = self.modify("draft.split", {"object": square, "edge": 2})
        self.assertEqual(self.bbox(result["created"][0]["name"]), [10, 0, 0, 10, 10, 0])
        self.assertEqual((len(self.shape(square).Edges), self.shape(square).isClosed()), (3, False))

    def test_clone_and_copy(self):
        circle = self.call("draft.circle", {"radius": 5})["name"]
        result = self.modify("draft.clone", {"objects": [circle], "vector": [20, 0, 0]})
        self.assertEqual(self.bbox(result["created"][0]["name"]), [15, -5, 0, 25, 5, 0])
        result = self.modify("draft.copy", {"objects": [circle]})
        self.assertEqual((result["created"][0]["draft_type"], self.bbox(result["created"][0]["name"])),
                         ("Circle", self.bbox(circle)))  # fmt: skip
        self.call("draft.move", {"objects": [circle], "vector": [0, 0, 1]})
        self.assertEqual(self.bbox(result["created"][0]["name"])[2], 0)  # the copy is not linked

    def test_extrude_and_heal(self):
        rect = self.call("draft.rectangle", {"length": 10, "height": 5})["name"]
        result = self.modify("draft.extrude", {"object": rect, "vector": [0, 0, 3], "solid": True})
        self.assertEqual(result["created"][0]["type"], "Part::Extrusion")
        self.assertAlmostEqual(self.shape(result["created"][0]["name"]).Volume, 150)
        wire = self.wire([[0, 0, 0], [10, 0, 0], [10, 10, 0]])
        result = self.modify("draft.heal", {"objects": [wire]})
        self.assertEqual((result["removed"], result["created"][0]["draft_type"]), ([wire], "Wire"))
        self.assertEqual(self.bbox(result["created"][0]["name"]), [0, 0, 0, 10, 10, 0])


class SubelementTest(DraftModifyTestCase):
    def test_moving_a_vertex_or_an_edge_moves_only_its_points(self):
        wire = self.wire([[0, 0, 0], [10, 0, 0], [10, 10, 0]])
        result = self.modify("draft.move_subelements", {"elements": [{"object": wire, "sub": "Vertex3"}],
                                                        "vector": [0, 5, 0]})  # fmt: skip
        self.assertEqual((self.names(result["changed"]), result["created"]), ([wire], []))
        points = [v.Point for v in self.shape(wire).Vertexes]
        for point, expected in zip(points, [(0, 0, 0), (10, 0, 0), (10, 15, 0)]):
            self.assertVectorAlmostEqual(point, expected)
        self.modify("draft.move_subelements", {"elements": [{"object": wire, "sub": "Edge1"}], "vector": [0, 0, 1]})
        points = [v.Point for v in self.shape(wire).Vertexes]
        for point, expected in zip(points, [(0, 0, 1), (10, 0, 1), (10, 15, 0)]):
            self.assertVectorAlmostEqual(point, expected)


class RefusalTest(DraftModifyTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        line = self.line([0, 0, 0], [10, 0, 0])
        rect = self.call("draft.rectangle", {"length": 10, "height": 5})["name"]
        spline = self.call("draft.bspline", {"points": [[0, 0, 0], [5, 5, 0], [10, 0, 0]]})["name"]
        for tool, params, path in (
            ("draft.move", {"objects": [], "vector": [1, 0, 0]}, "params.objects"),
            ("draft.move", {"objects": [line], "vector": [1, 0]}, "params.vector"),
            ("draft.rotate", {"objects": [line], "angle": 30, "axis": [0, 0, 0]}, "params.axis"),
            ("draft.scale", {"objects": [line], "factors": [1, 0, 1]}, "params.factors"),
            ("draft.mirror", {"objects": [line], "points": [[1, 0, 0], [1, 0, 0]]}, "params.points"),
            ("draft.mirror", {"objects": [line]}, "params.points"),
            ("draft.offset", {"object": line, "distance": 0}, "params.distance"),
            ("draft.offset", {"object": spline, "distance": 1}, "params.object"),
            ("draft.join", {"objects": [line]}, "params.objects"),
            ("draft.join", {"objects": [line, rect]}, "params.objects[1]"),
            ("draft.split", {"object": line, "edge": 2, "point": [5, 0, 0]}, "params.edge"),
            ("draft.split", {"object": line, "edge": 1}, "params.point"),
            ("draft.split", {"object": rect, "edge": 1, "point": [5, 0, 0]}, "params.object"),
            ("draft.extrude", {"object": rect, "vector": [0, 0, 0]}, "params.vector"),
            ("draft.move_subelements", {"elements": [{"object": rect, "sub": "Vertex1"}], "vector": [1, 0, 0]},
             "params.elements[0].object"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, "invalid_params", path)
        self.refused("draft.move", {"objects": ["Nope"], "vector": [1, 0, 0]}, "bad_reference", "params.objects[0]")
        self.refused("draft.move_subelements", {"elements": [{"object": line, "sub": "Vertex9"}], "vector": [1, 0, 0]},
                     "bad_reference", "params.elements[0].sub")  # fmt: skip
        far = self.line([50, 50, 0], [60, 50, 0])
        self.refused("draft.join", {"objects": [line, far]}, "execution_error", None)
        self.refused("draft.split", {"object": line, "edge": 1, "point": [0, 0, 0]}, "execution_error", None)
        self.doc.addObject("Part::Box", "Box")
        self.refused("draft.offset", {"object": "Box", "distance": 1, "copy": True}, "execution_error", None)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
