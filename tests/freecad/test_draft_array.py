# SPDX-License-Identifier: LGPL-3.0-only
"""draft.* arrays (wave 7 T5, S7): each array's copies and extent, the link variant, editing an array's counts and
intervals, refusals that leave the document unchanged, and undo."""

import json

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("draft.ortho_array", "draft.polar_array", "draft.circular_array", "draft.path_array",
         "draft.twisted_path_array", "draft.point_array", "draft.edit_array")  # fmt: skip
WIRE = [[0, 0, 0], [50, 0, 0], [50, 50, 0]]


class DraftArrayTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube at the origin
        self.doc.recompute()

    def state(self):
        self.doc.recompute()
        return {o.Name: self.bbox(o.Name) for o in self.doc.Objects if hasattr(o, "Shape")}

    def bbox(self, name):
        box = self.doc.getObject(name).Shape.BoundBox
        return [round(v, 3) for v in (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)]

    def array(self, tool, params, count):
        """Make or edit an array; check its report, its copies and that one undo restores the document."""
        before = self.snapshot()[0], self.state()
        result = self.call(tool, dict({"object": "Box"}, **params) if tool != "draft.edit_array" else params)
        obj = self.doc.getObject(result["name"])
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.assertEqual((result["type"], result["shape"]["valid"], result["count"], result["solids"]),
                         (obj.TypeId, True, count, count))  # fmt: skip
        reported = result["shape"]["bbox"]["min"] + result["shape"]["bbox"]["max"]
        self.assertEqual([round(v, 3) for v in reported], self.bbox(obj.Name))
        self.doc.undo()
        self.assertEqual((self.snapshot()[0], self.state()), before)
        self.doc.redo()
        self.doc.recompute()
        return result

    def refused(self, tool, params, code, path):
        before = self.snapshot(), self.state()
        err = self.call_error(tool, params)
        details = err.details or {}
        found = details.get("path") or next((e["path"] for e in details.get("errors", [])), None)
        self.assertEqual((err.code, found, (self.snapshot(), self.state())), (code, path, before), err.message)

    def wire(self, points=WIRE):
        return self.call("draft.wire", {"points": points})["name"]


class ArrayTest(DraftArrayTestCase):
    def test_ortho_array_in_3d_and_2d(self):
        result = self.array("draft.ortho_array", {"interval_x": [20, 0, 0], "interval_y": [0, 20, 0],
                                                  "interval_z": [0, 0, 20], "number_x": 3, "number_y": 2,
                                                  "number_z": 2}, 12)  # fmt: skip
        self.assertEqual((result["draft_type"], self.bbox(result["name"])), ("Array", [0, 0, 0, 50, 30, 30]))
        result = self.array("draft.ortho_array", {"interval_x": [20, 0, 0], "interval_y": [0, 20, 0],
                                                  "number_x": 3, "number_y": 2}, 6)  # fmt: skip
        self.assertEqual(self.bbox(result["name"]), [0, 0, 0, 50, 30, 10])

    def test_polar_array_about_a_centre_and_axis(self):
        result = self.array("draft.polar_array", {"number": 4}, 4)
        self.assertEqual(self.bbox(result["name"]), [-10, -10, 0, 10, 10, 10])
        result = self.array("draft.polar_array", {"number": 3, "angle": 180, "center": [20, 0, 0],
                                                  "axis": [0, 0, 1]}, 3)  # fmt: skip
        self.assertEqual(self.bbox(result["name"]), [0, -20, 0, 40, 10, 10])

    def test_circular_array_rings(self):
        result = self.array("draft.circular_array", {"radial_distance": 30, "tangential_distance": 20,
                                                     "number": 2}, 10)  # fmt: skip
        self.assertEqual(self.bbox(result["name"])[:3], [-30, -30.981, 0])

    def test_path_array_on_a_wire_or_some_of_its_edges(self):
        wire = self.wire()
        result = self.array("draft.path_array", {"path": wire, "count": 5}, 5)
        self.assertEqual((result["draft_type"], self.bbox(result["name"])), ("PathArray", [0, 0, 0, 60, 60, 10]))
        result = self.array("draft.path_array", {"path": wire, "edges": ["Edge1"], "count": 3,
                                                 "extra": [0, 0, 5]}, 3)  # fmt: skip
        self.assertEqual(self.bbox(result["name"]), [0, 0, 5, 60, 10, 15])
        result = self.array("draft.path_array", {"path": wire, "count": 2, "align": True, "start_offset": 10}, 2)
        self.assertEqual(result["shape"]["valid"], True)

    def test_twisted_path_array(self):
        result = self.array("draft.twisted_path_array", {"path": self.wire(), "count": 6, "rot_factor": 0.5}, 6)
        self.assertEqual((result["draft_type"], self.bbox(result["name"])),
                         ("PathTwistedArray", [0, -13.968, -13.968, 60, 10, 10]))  # fmt: skip

    def test_point_array_on_the_vertices_of_an_object(self):
        result = self.array("draft.point_array", {"points": self.wire(), "extra": [0, 0, 5]}, 3)
        self.assertEqual((result["draft_type"], self.bbox(result["name"])), ("PointArray", [0, 0, 5, 60, 60, 15]))

    def test_link_variant(self):
        wire = self.wire()
        for tool, params in (("draft.ortho_array", {"number_x": 2}), ("draft.polar_array", {"number": 2}),
                             ("draft.circular_array", {"radial_distance": 30, "tangential_distance": 20, "number": 1}),
                             ("draft.path_array", {"path": wire, "count": 2}),
                             ("draft.twisted_path_array", {"path": wire, "count": 2}),
                             ("draft.point_array", {"points": wire})):  # fmt: skip
            for use_link in (True, False):
                with self.subTest(tool=tool, use_link=use_link):
                    result = self.call(tool, dict(params, object="Box", use_link=use_link))
                    obj = self.doc.getObject(result["name"])
                    self.assertEqual((result["link"], obj.hasExtension("App::LinkBaseExtension")), (use_link, use_link))
            with self.subTest(tool=tool, use_link="default"):
                self.assertTrue(self.call(tool, dict(params, object="Box"))["link"])

    def test_edit_array_counts_and_intervals(self):
        ortho = self.call("draft.ortho_array", {"object": "Box", "number_x": 2})["name"]
        self.array("draft.edit_array", {"array": ortho, "number_x": 3, "interval_x": [15, 0, 0]}, 3)
        self.assertEqual(self.bbox(ortho), [0, 0, 0, 40, 10, 10])
        polar = self.call("draft.polar_array", {"object": "Box", "number": 4})["name"]
        self.array("draft.edit_array", {"array": polar, "number": 2, "angle": 180}, 2)
        path = self.call("draft.path_array", {"object": "Box", "path": self.wire(), "count": 2})["name"]
        self.array("draft.edit_array", {"array": path, "count": 4}, 4)


class RefusalTest(DraftArrayTestCase):
    def test_bad_parameters_and_paths_leave_the_document_unchanged(self):
        wire = self.wire()
        point = self.call("draft.point", {"point": [5, 5, 0]})["name"]
        polar = self.call("draft.polar_array", {"object": "Box", "number": 4})["name"]
        point_array = self.call("draft.point_array", {"object": "Box", "points": wire})["name"]
        for tool, params, path in (
            ("draft.ortho_array", {"object": "Box", "number_x": 1}, "params.number_x"),
            ("draft.ortho_array", {"object": "Box", "number_x": 0, "number_y": 2}, "params.number_x"),
            ("draft.ortho_array", {"object": "Box", "number_x": 2, "interval_x": [0, 0, 0]}, "params.interval_x"),
            ("draft.ortho_array", {"object": "Box", "interval_z": [0, 0, 5]}, "params.interval_z"),
            ("draft.polar_array", {"object": "Box", "number": 1}, "params.number"),
            ("draft.polar_array", {"object": "Box", "number": 3, "angle": 0}, "params.angle"),
            ("draft.polar_array", {"object": "Box", "number": 3, "axis": [0, 0, 0]}, "params.axis"),
            ("draft.circular_array", {"object": "Box", "radial_distance": 0, "tangential_distance": 5, "number": 1},
             "params.radial_distance"),
            ("draft.circular_array", {"object": "Box", "radial_distance": 5, "tangential_distance": 5, "number": 0},
             "params.number"),
            ("draft.path_array", {"object": "Box", "path": point}, "params.path"),
            ("draft.path_array", {"object": "Box", "path": "Box"}, "params.path"),
            ("draft.path_array", {"object": "Box", "path": wire, "count": 1}, "params.count"),
            ("draft.path_array", {"object": "Box", "path": wire, "tangent_vector": [0, 1, 0]},
             "params.tangent_vector"),
            ("draft.twisted_path_array", {"object": "Box", "path": point}, "params.path"),
            ("draft.edit_array", {"array": "Box", "count": 3}, "params.array"),
            ("draft.edit_array", {"array": point_array, "count": 3}, "params.array"),
            ("draft.edit_array", {"array": polar, "number_x": 3}, "params.number_x"),
            ("draft.edit_array", {"array": polar, "number": 1}, "params.number"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, "invalid_params", path)
        self.refused("draft.ortho_array", {"object": "Nope"}, "bad_reference", "params.object")
        self.refused("draft.point_array", {"object": "Box", "points": "Nope"}, "bad_reference", "params.points")
        self.refused("draft.path_array", {"object": "Box", "path": wire, "edges": ["Edge9"]}, "bad_reference",
                     "params.edges[0]")  # fmt: skip
        self.refused("draft.path_array", {"object": "Box", "path": wire, "edges": ["Edge1", "Vertex1"]},
                     "bad_reference", "params.edges[1]")  # fmt: skip

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
