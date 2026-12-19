# SPDX-License-Identifier: LGPL-3.0-only
"""part.link_array (wave 3, T10): the 26.3 Part link arrays."""

import json

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from _support import DocTestCase


class LinkArrayTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.box = self.doc.addObject("Part::Box", "Box")  # 2 mm cube at x = 20
        self.box.Length = self.box.Width = self.box.Height = 2
        self.box.Placement.Base = App.Vector(20, 0, 0)
        self.feature("Path", Part.makePolygon([App.Vector(30, 0, 0), App.Vector(40, 0, 0), App.Vector(40, 10, 0)]))
        self.feature("Square", Part.makePolygon([App.Vector(x, y, 0) for x, y in ((0, 0), (8, 0), (8, 8), (0, 8),
                                                                                   (0, 0))]))  # fmt: skip
        self.feature("Points", Part.makeCompound([Part.Vertex(App.Vector(*p)) for p in ((2, 3, 4), (12, 3, 4))]))
        self.feature("Axis", Part.makeLine(App.Vector(10, 0, 0), App.Vector(10, 0, 5)))
        self.doc.recompute()

    def feature(self, name, shape):
        self.doc.addObject("Part::Feature", name).Shape = shape

    def made(self, params, copies):
        result = self.call("part.link_array", dict({"source": "Box"}, **params))
        obj = self.doc.getObject(result["name"])
        self.assertEqual((result["copies"], obj.ElementCount, len(obj.Shape.Solids)), (copies, copies, copies))
        self.assertEqual((result["verification"]["recompute"], result["type"]), ("ok", obj.TypeId))
        self.assertFalse(self.box.Visibility)
        return sorted([round(c, 6) for c in s.BoundBox.Center] for s in obj.Shape.Solids)

    def assertUnchanged(self, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error("part.link_array", dict({"source": "Box"}, **params))
        self.assertEqual((err.code, self.snapshot()), (code, before))
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)


class LinkArrayKindsTest(LinkArrayTestCase):
    def test_linear_length_spacing_reversed_edge_and_second_direction(self):
        centers = self.made({"kind": "linear", "count": 3, "length": 10}, 3)
        self.assertEqual(centers, [[21, 1, 1], [26, 1, 1], [31, 1, 1]])  # the first copy sits on the source
        centers = self.made({"kind": "linear", "count": 2, "spacing": 4, "direction": "Z", "reversed": True}, 2)
        self.assertEqual(centers, [[21, 1, -3], [21, 1, 1]])
        edge = {"object": "Axis", "sub": "Edge1"}
        centers = self.made({"kind": "linear", "count": 2, "spacing": 5, "direction": edge}, 2)
        self.assertEqual(centers, [[21, 1, 1], [21, 1, 6]])
        self.made({"kind": "linear", "count": 2, "length": 10, "count2": 3, "spacing2": 5, "direction2": "Y"}, 6)

    def test_polar_angle_spacing_and_edge_axis(self):
        centers = self.made({"kind": "polar", "count": 4}, 4)  # 360 degrees about the source's own z axis
        self.assertEqual(centers, [[19, -1, 1], [19, 1, 1], [21, -1, 1], [21, 1, 1]])
        self.assertEqual(self.made({"kind": "polar", "count": 2, "spacing": -90}, 2), [[21, -1, 1], [21, 1, 1]])
        centers = self.made({"kind": "polar", "count": 2, "angle": 180, "axis": {"object": "Axis", "sub": "Edge1"}}, 2)
        self.assertEqual(centers, [[-1, -1, 1], [21, 1, 1]])

    def test_circular_rings_symmetry_and_binormal(self):
        self.made({"kind": "circular", "radial_distance": 10, "tangential_distance": 10, "rings": 2}, 19)
        params = {"kind": "circular", "radial_distance": 10, "tangential_distance": 10, "rings": 2, "symmetry": 4}
        self.made(params, 17)
        self.made(dict(params, axis="X", binormal="Y", flip_binormal=True), 17)

    def test_path_modes_start_align_offsets_and_cyclic(self):
        self.assertEqual(self.made({"kind": "path", "path": "Path", "count": 3, "start": "on_points"}, 3),
                         [[31, 1, 1], [41, 1, 1], [41, 11, 1]])  # fmt: skip
        self.assertEqual(self.made({"kind": "path", "path": "Path", "path_edges": ["Edge1"], "spacing": 4}, 3),
                         [[21, 1, 1], [25, 1, 1], [29, 1, 1]])  # fmt: skip
        params = {"kind": "path", "path": "Path", "count": 2, "spacing": 5, "start_offset": 2, "origin_index": 1}
        self.assertEqual(self.made(params, 2), [[16, 1, 1], [21, 1, 1]])
        params = {"kind": "path", "path": "Path", "count": 3, "reversed": True, "align": True, "tangent_axis": "Y",
                  "start": "on_points"}  # fmt: skip
        self.made(params, 3)
        self.made({"kind": "path", "path": "Square", "count": 4, "cyclic_offset": 4, "start": "on_points"}, 4)

    def test_point_start_and_origin_index(self):
        self.assertEqual(self.made({"kind": "point", "points": "Points"}, 2), [[21, 1, 1], [31, 1, 1]])
        centers = self.made({"kind": "point", "points": "Points", "origin_index": 1}, 2)
        self.assertEqual(centers, [[11, 1, 1], [21, 1, 1]])
        centers = self.made({"kind": "point", "points": "Points", "start": "on_points"}, 2)
        self.assertEqual(centers, [[3, 4, 5], [13, 4, 5]])


class LinkArrayErrorsTest(LinkArrayTestCase):
    def test_bad_fields_name_the_field(self):
        for params, path in (
            ({"kind": "linear", "count": 1, "length": 10}, "params.count"),
            ({"kind": "linear", "count": 3, "spacing": 0}, "params.spacing"),
            ({"kind": "linear", "count": 3}, "params.length"),
            ({"kind": "linear", "count": 3, "length": 5, "spacing": 2}, "params.spacing"),
            ({"kind": "linear", "count": 3, "length": 5, "direction2": "Y"}, "params.direction2"),
            ({"kind": "linear", "count": 3, "length": 5, "angle": 90}, "params.angle"),
            ({"kind": "polar", "count": 3, "angle": 720}, "params.angle"),
            ({"kind": "polar", "count": 3, "angle": 0}, "params.angle"),
            ({"kind": "polar", "count": 5, "spacing": 90}, "params.spacing"),
            ({"kind": "circular", "radial_distance": 0, "tangential_distance": 5, "rings": 1},
             "params.radial_distance"),
            ({"kind": "path", "path": "Path"}, "params.count"),
            ({"kind": "path", "path": "Path", "count": 3, "tangent_axis": "Y"}, "params.tangent_axis"),
            ({"kind": "path", "path": "Path", "count": 3, "cyclic_offset": 2}, "params.cyclic_offset"),
            ({"kind": "point", "points": "Points", "start": "on_points", "origin_index": 1}, "params.origin_index"),
        ):
            with self.subTest(params=params):
                self.assertUnchanged(params, "invalid_params", path)

    def test_bad_references(self):
        self.doc.addObject("App::FeaturePython", "NoShape")
        for params, path in (
            ({"source": "NoShape", "kind": "polar", "count": 3}, "params.source"),
            ({"kind": "polar", "count": 3, "axis": {"object": "Box", "sub": "Face1"}}, "params.axis.sub"),
            ({"kind": "path", "path": "Path", "path_edges": ["Edge9"], "count": 3}, "params.path_edges[0]"),
        ):
            with self.subTest(params=params):
                self.assertUnchanged(params, "bad_reference", path)

    def test_a_rotated_source_on_a_path_or_points_is_refused(self):
        self.box.Placement.Rotation = App.Rotation(App.Vector(0, 0, 1), 90)
        self.doc.recompute()
        self.assertUnchanged({"kind": "point", "points": "Points"}, "invalid_params", "params.source", ("rotation",))

    def test_results_26_3_would_accept_silently_are_errors(self):
        for params, words in (
            ({"kind": "path", "path": "Path", "spacing": 50}, ("1 copy",)),  # 26.3: one copy, Valid
            ({"kind": "path", "path": "Path", "count": 3, "spacing": 30}, ("1 copy", "3")),
            ({"kind": "path", "path": "Square", "spacing": 8, "start": "on_points"}, ("coincide",)),  # closed path
            ({"kind": "linear", "count": 2, "length": 5, "count2": 2, "length2": 5, "direction2": "X"}, ("coincide",)),
            ({"kind": "point", "points": "Points", "origin_index": 2}, ("origin_index",)),  # 26.3 clamps it
            ({"kind": "circular", "radial_distance": 5, "tangential_distance": 5, "rings": 1, "axis": "X"},
             ("Binormal",)),  # fmt: skip
        ):
            with self.subTest(params=params):
                self.assertUnchanged(params, "execution_error", words=("part.link_array",) + words)


class LinkArrayContainerTest(LinkArrayTestCase):
    """26.3: the shape of an object inside a Body or App::Part is local to it, so a root array of it would lose the
    container placement (probe: a box in a Part at x = 100 was repeated from x = 0)."""

    def test_a_source_inside_a_part_is_refused_and_the_part_itself_works(self):
        part = self.doc.addObject("App::Part", "Part")
        part.addObject(self.box)
        part.Placement.Base = App.Vector(0, 0, 50)
        self.doc.recompute()
        self.assertUnchanged({"kind": "linear", "count": 2, "spacing": 5}, "invalid_params", "params.source",
                             ("'Box' is inside 'Part'", "give 'Part' itself", "part.copy with mode transformed"))
        result = self.call("part.link_array", {"source": "Part", "kind": "linear", "count": 2, "spacing": 5})
        box = self.shape(result["name"]).BoundBox
        self.assertEqual((result["copies"], round(box.XMin, 6), round(box.ZMin, 6)), (2, 20, 50))

    def contained(self):
        """Moves Path, Points and Axis into a Part placed at (5, 7, 50) and turned 90 degrees about X."""
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = App.Placement(App.Vector(5, 7, 50), App.Rotation(App.Vector(1, 0, 0), 90))
        for name in ("Path", "Points", "Axis"):
            part.addObject(self.doc.getObject(name))
        self.doc.recompute()
        return part

    def test_references_whose_container_placement_26_3_drops_are_refused(self):
        self.contained()
        edge = {"object": "Axis", "sub": "Edge1"}
        for params, path in (
            ({"kind": "point", "points": "Points", "start": "on_points"}, "params.points"),
            ({"kind": "linear", "count": 2, "spacing": 5, "direction": edge}, "params.direction.object"),
            ({"kind": "linear", "count": 2, "spacing": 5, "count2": 2, "spacing2": 5, "direction2": edge},
             "params.direction2.object"),
            ({"kind": "polar", "count": 2, "angle": 180, "axis": edge}, "params.axis.object"),
            ({"kind": "circular", "radial_distance": 10, "tangential_distance": 10, "rings": 1, "axis": edge},
             "params.axis.object"),
            ({"kind": "circular", "radial_distance": 10, "tangential_distance": 10, "rings": 1, "axis": "X",
              "binormal": edge}, "params.binormal.object"),
        ):  # fmt: skip
            with self.subTest(params=params):
                words = ("'%s' is inside 'Part'" % ("Points" if path == "params.points" else "Axis"),
                         "give 'Part' itself")  # fmt: skip
                self.assertUnchanged(params, "invalid_params", path, words)

    def test_a_path_and_tangent_axis_inside_a_part_keep_its_placement(self):
        part = self.contained()
        self.feature("RootPath", self.doc.getObject("Path").Shape.transformed(part.Placement.toMatrix()))
        self.feature("RootAxis", self.doc.getObject("Axis").Shape.transformed(part.Placement.toMatrix()))
        self.doc.recompute()
        params = {"kind": "path", "count": 3, "align": True, "start": "on_points"}
        inner = self.made(dict(params, path="Path", tangent_axis={"object": "Axis", "sub": "Edge1"}), 3)
        root = self.made(dict(params, path="RootPath", tangent_axis={"object": "RootAxis", "sub": "Edge1"}), 3)
        self.assertEqual(inner, root)
        self.assertEqual(inner[0][2] > 40, True)  # on the path, which the Part lifted to z = 50


class LinkArrayCatalogTest(DocTestCase):
    def test_found_with_doc_schema_and_example(self):
        found = self.reg.find("link array copies", 1)[0]
        self.assertEqual(found["id"], "part.link_array")
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
        for query, tool in (
            ("polar pattern", "partdesign.polar_pattern"),
            ("pattern along path", "partdesign.path_pattern"),
            ("pattern on sketch points", "partdesign.point_pattern"),
        ):
            self.assertEqual(self.reg.find(query, 1)[0]["id"], tool)
