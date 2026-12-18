# SPDX-License-Identifier: LGPL-3.0-only
"""part.fillet, chamfer, offset, offset2d and thickness on Part shapes (wave 3, T6)."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase

CUBE = 1000  # the default Part::Box, 10 mm
ROUND = 1 - math.pi / 4  # cross-section area removed by a fillet of radius 1


class PartDressUpTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.box = self.doc.addObject("Part::Box", "Box").Name  # Edge1 and Edge3 are parallel, x = 0
        plane = self.doc.addObject("Part::Plane", "Plane")
        plane.Length = plane.Width = 10
        self.plane = plane.Name
        self.doc.recompute()

    def feature(self, result):
        self.assertEqual(result["verification"]["recompute"], "ok")
        obj = self.doc.getObject(result["name"])
        self.assertTrue(obj.Shape.isValid())
        self.assertAlmostEqual(result["volume"], obj.Shape.Volume, places=3)
        return obj

    def assertUnchangedError(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code, err.message)
        self.assertEqual(self.snapshot(), before)
        if path is not None:
            self.assertEqual(err.details["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class FilletChamferTest(PartDressUpTestCase):
    def test_fillet_edges_with_the_default_and_their_own_radius(self):
        params = {"object": self.box, "edges": ["Edge1", {"edge": "Edge3", "radius": 2}], "radius": 1}
        obj = self.feature(self.call("part.fillet", params))
        self.assertEqual(obj.TypeId, "Part::Fillet")
        self.assertEqual(obj.Edges, [(1, 1.0, 1.0), (3, 2.0, 2.0)])
        self.assertAlmostEqual(obj.Shape.Volume, CUBE - 10 * ROUND * (1 + 4), places=6)

    def test_fillet_end_radius_makes_a_variable_fillet(self):
        params = {"object": self.box, "edges": [{"edge": "Edge1", "radius": 1, "end_radius": 3}]}
        obj = self.feature(self.call("part.fillet", params))
        self.assertEqual(obj.Edges, [(1, 1.0, 3.0)])

    def test_chamfer_symmetric_and_with_two_distances(self):
        obj = self.feature(self.call("part.chamfer", {"object": self.box, "edges": ["Edge1", "Edge3"], "size": 1}))
        self.assertEqual(obj.TypeId, "Part::Chamfer")
        self.assertAlmostEqual(obj.Shape.Volume, CUBE - 2 * 10 * 0.5, places=6)
        params = {"object": self.box, "edges": [{"edge": "Edge1", "size": 1, "size2": 2}]}
        obj = self.feature(self.call("part.chamfer", params))
        self.assertEqual(obj.Edges, [(1, 1.0, 2.0)])
        self.assertAlmostEqual(obj.Shape.Volume, CUBE - 10 * 1 * 2 / 2, places=6)

    def test_bad_edge_lists_are_invalid_and_name_the_field(self):
        box = self.box
        for params, code, path in (
            ({"object": box, "edges": []}, "invalid_params", "params.edges"),
            ({"object": box, "edges": ["Edge1"]}, "invalid_params", "params.edges[0].radius"),
            ({"object": box, "edges": ["Edge1"], "radius": 0}, "invalid_params", "params.radius"),
            ({"object": box, "edges": [{"edge": "Edge1", "radius": -1}]}, "invalid_params", "params.edges[0].radius"),
            ({"object": box, "edges": ["Edge1", {"edge": "Edge1", "radius": 2}], "radius": 1}, "invalid_params",
             "params.edges[1]"),
            ({"object": box, "edges": ["Face1"], "radius": 1}, "bad_reference", "params.edges[0]"),
            ({"object": box, "edges": ["Edge13"], "radius": 1}, "bad_reference", "params.edges[0]"),
        ):
            with self.subTest(params=params):
                self.assertUnchangedError("part.fillet", params, code, path)

    def test_too_large_sizes_are_execution_errors_and_roll_back(self):
        self.assertUnchangedError("part.fillet", {"object": self.box, "edges": ["Edge1"], "radius": 12},
                                  "execution_error", words=("part.fillet", "smaller"))
        self.assertUnchangedError("part.chamfer", {"object": self.box, "edges": ["Edge1"], "size": 10},
                                  "execution_error", words=("part.chamfer",))

    def test_fillet_that_26_3_reports_valid_but_breaks_the_solid_is_an_error(self):
        params = {"object": self.box, "edges": ["Edge%d" % i for i in range(1, 13)], "radius": 6}
        self.assertUnchangedError("part.fillet", params, "execution_error", words=("invalid shape",))

    def test_object_without_shape_is_a_bad_reference(self):
        group = self.doc.addObject("App::DocumentObjectGroup", "Group").Name
        self.assertUnchangedError("part.fillet", {"object": group, "edges": ["Edge1"], "radius": 1},
                                  "bad_reference", "params.object")


class OffsetTest(PartDressUpTestCase):
    def test_offset_grows_or_shrinks_a_solid(self):
        obj = self.feature(self.call("part.offset", {"object": self.box, "value": 1}))
        self.assertEqual((obj.TypeId, obj.Join), ("Part::Offset", "Arc"))
        self.assertAlmostEqual(obj.Shape.Volume, CUBE + 600 + 12 * 10 * math.pi / 4 + 4 / 3 * math.pi, places=6)
        obj = self.feature(self.call("part.offset", {"object": self.box, "value": 1, "join": "intersection"}))
        self.assertAlmostEqual(obj.Shape.Volume, 12**3, places=6)
        obj = self.feature(self.call("part.offset", {"object": self.box, "value": -1}))
        self.assertAlmostEqual(obj.Shape.Volume, 8**3, places=6)

    def test_offset_of_a_face_with_fill_makes_a_solid(self):
        result = self.call("part.offset", {"object": self.plane, "value": 1, "fill": True})
        self.assertAlmostEqual(self.feature(result).Shape.Volume, 100, places=6)

    def test_zero_value_is_invalid_and_failures_roll_back(self):
        self.assertUnchangedError("part.offset", {"object": self.box, "value": 0}, "invalid_params", "params.value")
        self.assertUnchangedError("part.offset", {"object": self.box, "value": -5}, "execution_error",
                                  words=("part.offset",))
        self.assertUnchangedError("part.offset", {"object": self.box, "value": 1, "fill": True}, "execution_error")


class Offset2DTest(PartDressUpTestCase):
    def sketch(self):
        geometry = [{"type": "rectangle", "corner": [0, 0], "width": 10, "height": 10}]
        return self.call("sketch.create", {"standalone": True, "plane": "XY", "geometry": geometry})["name"]

    def test_offset2d_of_a_face(self):
        obj = self.feature(self.call("part.offset2d", {"object": self.plane, "value": 1, "join": "intersection"}))
        self.assertEqual((obj.TypeId, obj.Mode), ("Part::Offset2D", "Pipe"))
        self.assertAlmostEqual(obj.Shape.Area, 144, places=6)
        obj = self.feature(self.call("part.offset2d", {"object": self.plane, "value": -1}))
        self.assertAlmostEqual(obj.Shape.Area, 64, places=6)

    def test_offset2d_of_a_closed_sketch_and_fill_makes_a_ring(self):
        sketch = self.sketch()
        obj = self.feature(self.call("part.offset2d", {"object": sketch, "value": 1, "join": "intersection"}))
        self.assertAlmostEqual(obj.Shape.Length, 48, places=6)
        params = {"object": sketch, "value": 1, "join": "intersection", "fill": True}
        self.assertAlmostEqual(self.feature(self.call("part.offset2d", params)).Shape.Area, 44, places=6)

    def test_skin_on_a_closed_wire_is_invalid(self):
        params = {"object": self.sketch(), "value": 1, "mode": "skin"}
        self.assertUnchangedError("part.offset2d", params, "invalid_params", "params.mode", ("pipe",))

    def test_zero_value_a_solid_and_too_deep_an_offset_are_errors(self):
        self.assertUnchangedError("part.offset2d", {"object": self.plane, "value": 0}, "invalid_params", "params.value")
        self.assertUnchangedError("part.offset2d", {"object": self.box, "value": 1}, "execution_error")
        self.assertUnchangedError("part.offset2d", {"object": self.plane, "value": -6}, "execution_error",
                                  words=("part.offset2d",))


class ThicknessTest(PartDressUpTestCase):
    def test_inward_and_outward_walls(self):
        obj = self.feature(self.call("part.thickness", {"object": self.box, "faces": ["Face6"], "value": -1}))
        self.assertEqual(obj.TypeId, "Part::Thickness")
        self.assertAlmostEqual(obj.Shape.Volume, CUBE - 8 * 8 * 9, places=6)
        params = {"object": self.box, "faces": ["Face6"], "value": 1, "join": "intersection"}
        obj = self.feature(self.call("part.thickness", params))
        self.assertAlmostEqual(obj.Shape.Volume, 12 * 12 * 11 - CUBE, places=6)

    def test_bad_faces_and_value_name_the_field(self):
        box = self.box
        for params, code, path in (
            ({"object": box, "faces": ["Face6"], "value": 0}, "invalid_params", "params.value"),
            ({"object": box, "faces": []}, "invalid_params", "params.faces"),
            ({"object": box, "faces": ["Face6", "Face6"], "value": -1}, "invalid_params", "params.faces[1]"),
            ({"object": box, "faces": ["Edge1"], "value": -1}, "bad_reference", "params.faces[0]"),
        ):
            with self.subTest(params=params):
                params.setdefault("value", -1)
                self.assertUnchangedError("part.thickness", params, code, path)

    def test_walls_that_26_3_silently_ignore_are_errors(self):
        for faces, value in ((["Face6"], -6), (["Face%d" % i for i in range(1, 7)], -1), (["Face6"], -5)):
            with self.subTest(faces=faces, value=value):
                params = {"object": self.box, "faces": faces, "value": value}
                self.assertUnchangedError("part.thickness", params, "execution_error", words=("part.thickness",))


class VisibilityTest(PartDressUpTestCase):
    """As the Part GUI commands (FreeCAD src/Mod/Part/Gui): DlgFilletEdges and Part_Thickness hide the source,
    Part_Offset and Part_Offset2D leave it shown."""

    def assertShown(self, tool, params, shown):
        source = self.doc.getObject(params["object"])
        self.assertTrue(source.Visibility)
        self.call(tool, params)
        self.assertEqual(source.Visibility, shown, tool)

    def test_fillet_chamfer_and_thickness_hide_the_source(self):
        for tool, params in (
            ("part.fillet", {"object": self.box, "edges": ["Edge1"], "radius": 1}),
            ("part.chamfer", {"object": self.box, "edges": ["Edge1"], "size": 1}),
            ("part.thickness", {"object": self.box, "faces": ["Face6"], "value": -1}),
        ):
            with self.subTest(tool=tool):
                self.doc.getObject(self.box).Visibility = True
                self.assertShown(tool, params, False)

    def test_offset_and_offset2d_leave_the_source_shown(self):
        self.assertShown("part.offset", {"object": self.box, "value": 1}, True)
        self.assertShown("part.offset2d", {"object": self.plane, "value": 1}, True)

    def test_a_failed_call_leaves_the_source_shown(self):
        for tool, params in (
            ("part.fillet", {"object": self.box, "edges": ["Edge1"], "radius": 12}),
            ("part.chamfer", {"object": self.box, "edges": ["Edge1"], "size": 10}),
            ("part.thickness", {"object": self.box, "faces": ["Face6"], "value": -6}),
        ):
            with self.subTest(tool=tool):
                self.assertUnchangedError(tool, params, "execution_error")
                self.assertTrue(self.doc.getObject(self.box).Visibility)


class ContainerTest(PartDressUpTestCase):
    """26.3: the shape of an object inside a Body or App::Part is local to it, so a root fillet, offset or thickness
    of it would lose the container placement (probe: a box in a Part at x = 100 was filleted at x = 0..10)."""

    def test_an_object_inside_a_part_is_refused_and_the_part_itself_works(self):
        part, sketch = self.doc.addObject("App::Part", "Part"), self.doc.addObject("App::Part", "Part001")
        part.addObject(self.doc.getObject(self.box))
        sketch.addObject(self.doc.getObject(self.plane))
        part.Placement.Base = sketch.Placement.Base = App.Vector(100, 0, 0)
        self.doc.recompute()
        for tool, params in (
            ("part.fillet", {"object": self.box, "edges": ["Edge1"], "radius": 1}),
            ("part.chamfer", {"object": self.box, "edges": ["Edge1"], "size": 1}),
            ("part.offset", {"object": self.box, "value": 1}),
            ("part.offset2d", {"object": self.plane, "value": 1}),
            ("part.thickness", {"object": self.box, "faces": ["Face6"], "value": -1}),
        ):
            with self.subTest(tool=tool):
                self.assertUnchangedError(tool, params, "invalid_params", "params.object",
                                          ("is inside 'Part", "itself", "part.copy with mode transformed"))
        obj = self.feature(self.call("part.fillet", {"object": "Part", "edges": ["Edge1"], "radius": 1}))
        self.assertAlmostEqual(obj.Shape.BoundBox.XMin, 100, places=6)
        obj = self.feature(self.call("part.offset2d", {"object": "Part001", "value": 1}))
        self.assertAlmostEqual(obj.Shape.BoundBox.XMin, 99, places=6)


class PartDressUpCatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("part.fillet", "part fillet round edges"),
            ("part.chamfer", "part chamfer bevel edges"),
            ("part.offset", "part offset 3d solid"),
            ("part.offset2d", "part offset2d wire face"),
            ("part.thickness", "part thickness hollow shell"),
        ):
            with self.subTest(tool=tool):
                found = [t for t in self.reg.find(query, 5) if t["id"] == tool]
                self.assertTrue(found, tool)
                example = json.loads(found[0]["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found[0]["input"], example), [])
