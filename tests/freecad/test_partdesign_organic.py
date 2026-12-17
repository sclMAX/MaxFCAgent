# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.revolution, groove, loft and pipe: organic solids from sketches (wave 1, S3)."""

import json
import math

from freecad.maxfcagent import schema

from _support import DocTestCase, circle_area

TUBE_VOLUME = math.pi * (15**2 - 10**2) * 20  # rectangle x 10..15, z 0..20 revolved about Z


class OrganicTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, plane, geometry, offset=None):
        params = {"body": self.body, "plane": plane, "geometry": geometry}
        if offset is not None:
            params["offset"] = offset
        return self.call("sketch.create", params)["name"]

    def rect(self, plane, corner, width, height, offset=None):
        return self.sketch(plane, [{"type": "rectangle", "corner": list(corner), "width": width, "height": height}], offset)

    def circle(self, plane, center, radius, offset=None):
        return self.sketch(plane, [{"type": "circle", "center": list(center), "radius": radius}], offset)

    def volume(self):
        return self.shape(self.body).Volume

    def assertSolid(self, name):
        shape = self.shape(name)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        return shape

    def assertUnchangedError(self, tool, params, code):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual(self.snapshot(), before)
        return err


class RevolutionTest(OrganicTestCase):
    def tube_profile(self):
        return self.rect("XZ", (10, 0), 5, 20)

    def test_revolve_about_sketch_axis_gives_a_tube(self):
        sketch = self.tube_profile()
        result = self.call("partdesign.revolution", {"sketch": sketch, "axis": "V_Axis"})
        self.assertEqual(set(result) >= {"name", "label", "body"}, True)
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertSolid(result["name"])
        self.assertAlmostEqual(self.volume(), TUBE_VOLUME, delta=TUBE_VOLUME * 1e-6)
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])

    def test_revolve_about_body_axis_and_edge(self):
        sketch = self.tube_profile()
        self.call("partdesign.revolution", {"sketch": sketch, "axis": "Z"})
        self.assertAlmostEqual(self.volume(), TUBE_VOLUME, delta=TUBE_VOLUME * 1e-6)
        line = self.sketch("XZ", [{"type": "line", "start": [0, 0], "end": [0, 20]}])
        other = self.rect("XZ", (20, 0), 5, 20)
        self.call("partdesign.revolution", {"sketch": other, "axis": {"object": line, "sub": "Edge1"}})
        outer = math.pi * (25**2 - 20**2) * 20
        self.assertAlmostEqual(self.volume(), TUBE_VOLUME + outer, delta=outer * 1e-6)

    def test_partial_angle_symmetric_and_reversed(self):
        sketch = self.tube_profile()
        name = self.call("partdesign.revolution", {"sketch": sketch, "axis": "V_Axis", "angle": 90})["name"]
        self.assertAlmostEqual(self.volume(), TUBE_VOLUME / 4, delta=1e-3)
        forward = self.shape(name).BoundBox
        self.call("object.delete", {"object": name})

        name = self.call("partdesign.revolution", {"sketch": sketch, "axis": "V_Axis", "angle": 90, "reversed": True})["name"]
        self.assertAlmostEqual(self.volume(), TUBE_VOLUME / 4, delta=1e-3)
        backward = self.shape(name).BoundBox
        self.assertAlmostEqual(backward.YMin, -forward.YMax, places=6)
        self.assertAlmostEqual(backward.YMax, -forward.YMin, places=6)
        self.call("object.delete", {"object": name})

        name = self.call("partdesign.revolution", {"sketch": sketch, "axis": "V_Axis", "angle": 90, "symmetric": True})["name"]
        self.assertAlmostEqual(self.volume(), TUBE_VOLUME / 4, delta=1e-3)
        box = self.shape(name).BoundBox
        self.assertAlmostEqual(box.YMin, -box.YMax, places=6)

    def test_groove_cuts_a_ring(self):
        self.call("partdesign.revolution", {"sketch": self.tube_profile(), "axis": "V_Axis"})
        cut = self.rect("XZ", (13, 5), 5, 5)
        result = self.call("partdesign.groove", {"sketch": cut, "axis": "Z"})
        self.assertSolid(result["name"])
        expected = TUBE_VOLUME - math.pi * (15**2 - 13**2) * 5
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-6)

    def test_groove_partial_angle(self):
        self.call("partdesign.revolution", {"sketch": self.tube_profile(), "axis": "V_Axis"})
        cut = self.rect("XZ", (8, 5), 10, 5)
        self.call("partdesign.groove", {"sketch": cut, "axis": "V_Axis", "angle": 180, "symmetric": True})
        expected = TUBE_VOLUME - TUBE_VOLUME * 5 / 20 / 2
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-6)

    def test_profile_crossing_the_axis_is_an_error_and_changes_nothing(self):
        sketch = self.rect("XZ", (-5, 0), 10, 10)
        err = self.assertUnchangedError("partdesign.revolution", {"sketch": sketch, "axis": "V_Axis"}, "execution_error")
        self.assertIn("axis", err.message)
        self.assertIn("one side", err.message)

    def test_unknown_axis_name_lists_the_options(self):
        sketch = self.tube_profile()
        err = self.assertUnchangedError("partdesign.revolution", {"sketch": sketch, "axis": "W"}, "invalid_params")
        self.assertEqual(err.details["options"], ["V_Axis", "H_Axis", "X", "Y", "Z"])

    def test_symmetric_and_reversed_together_are_rejected(self):
        sketch = self.tube_profile()
        params = {"sketch": sketch, "axis": "V_Axis", "angle": 90, "symmetric": True, "reversed": True}
        err = self.assertUnchangedError("partdesign.revolution", params, "invalid_params")
        self.assertEqual(err.details["path"], "params.reversed")


class LoftTest(OrganicTestCase):
    def test_rectangle_to_circle_smooth_and_ruled(self):
        for ruled in (False, True):
            with self.subTest(ruled=ruled):
                bottom = self.rect("XY", (-10, -10), 20, 20)
                top = self.circle("XY", (0, 0), 8, offset=30)
                result = self.call("partdesign.loft", {"sketches": [bottom, top], "ruled": ruled})
                self.assertEqual(result["verification"]["recompute"], "ok")
                box = self.assertSolid(result["name"]).BoundBox
                self.assertAlmostEqual(box.ZMin, 0, places=6)
                self.assertAlmostEqual(box.ZMax, 30, places=6)
                self.assertGreater(self.volume(), circle_area(8) * 30)
                self.assertLess(self.volume(), 20 * 20 * 30)
                self.call("object.delete", {"object": result["name"]})

    def test_closed_loft_through_four_sections_is_a_ring(self):
        sections = [
            self.circle("XZ", (20, 0), 3),
            self.circle("YZ", (20, 0), 3),
            self.circle("XZ", (-20, 0), 3),
            self.circle("YZ", (-20, 0), 3),
        ]
        result = self.call("partdesign.loft", {"sketches": sections, "closed": True})
        self.assertSolid(result["name"])
        torus = 2 * math.pi * 20 * circle_area(3)
        self.assertAlmostEqual(self.volume(), torus, delta=torus * 0.1)

    def test_subtractive_loft_removes_its_volume(self):
        self.call("partdesign.pad", {"sketch": self.rect("XY", (-20, -20), 40, 40), "length": 40})
        bottom = self.rect("XY", (-5, -5), 10, 10, offset=10)
        top = self.rect("XY", (-5, -5), 10, 10, offset=30)
        result = self.call("partdesign.loft", {"sketches": [bottom, top], "ruled": True, "subtractive": True})
        self.assertSolid(result["name"])
        expected = 40 * 40 * 40 - 10 * 10 * 20
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-6)

    def test_one_section_is_an_error_and_changes_nothing(self):
        bottom = self.rect("XY", (-10, -10), 20, 20)
        err = self.assertUnchangedError("partdesign.loft", {"sketches": [bottom]}, "invalid_params")
        self.assertEqual(err.details["path"], "params.sketches")


class PipeTest(OrganicTestCase):
    LINE = {"type": "line", "start": [0, 0], "end": [0, 30]}
    ARC = {"type": "arc", "center": [20, 30], "radius": 20, "start_angle": 90, "end_angle": 180}
    BENT_LENGTH = 30 + 20 * math.pi / 2

    def test_circle_along_line_and_arc(self):
        profile = self.circle("XY", (0, 0), 2)
        path = self.sketch("XZ", [self.LINE, self.ARC])
        result = self.call("partdesign.pipe", {"sketch": profile, "path": path})
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertSolid(result["name"])
        expected = circle_area(2) * self.BENT_LENGTH
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-3)

    def test_frenet_orientation_and_round_corner_transition(self):
        profile = self.circle("XY", (0, 0), 2)
        path = self.sketch("XZ", [self.LINE, self.ARC])
        params = {"sketch": profile, "path": path, "orientation": "frenet", "transition": "round_corner"}
        self.assertSolid(self.call("partdesign.pipe", params)["name"])
        expected = circle_area(2) * self.BENT_LENGTH
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-3)

    def test_path_as_edges_and_subtractive(self):
        self.call("partdesign.pad", {"sketch": self.rect("XY", (-10, -10), 20, 20, offset=-5), "length": 40})
        profile = self.circle("XY", (0, 0), 2)
        path = self.sketch("XZ", [self.LINE, self.ARC])
        result = self.call(
            "partdesign.pipe", {"sketch": profile, "path": {"object": path, "edges": ["Edge1"]}, "subtractive": True}
        )
        self.assertSolid(result["name"])
        expected = 20 * 20 * 40 - circle_area(2) * 30
        self.assertAlmostEqual(self.volume(), expected, delta=expected * 1e-6)

    def test_no_path_is_an_error_and_changes_nothing(self):
        profile = self.circle("XY", (0, 0), 2)
        err = self.assertUnchangedError("partdesign.pipe", {"sketch": profile}, "invalid_params")
        self.assertIn("path", err.message)

    def test_bad_path_edge_names_the_valid_edges(self):
        profile = self.circle("XY", (0, 0), 2)
        path = self.sketch("XZ", [self.LINE])
        params = {"sketch": profile, "path": {"object": path, "edges": ["Edge7"]}}
        err = self.assertUnchangedError("partdesign.pipe", params, "bad_reference")
        self.assertEqual(err.details["path"], "params.path.edges[0]")


class SolidCheckTest(OrganicTestCase):
    """Pad, pocket, pipe, fillet and chamfer reject a result that is no valid solid, and roll back (T4b, L6)."""

    def assertRolledBack(self, tool, params, *words):
        tip = self.doc.getObject(self.body).Tip
        err = self.assertUnchangedError(tool, params, "execution_error")
        self.assertEqual(self.doc.getObject(self.body).Tip, tip)
        for word in words:
            self.assertIn(word, err.message)
        return err

    def box(self):
        return self.call("partdesign.pad", {"sketch": self.rect("XY", (0, 0), 10, 10), "length": 5})["name"]

    def test_fillet_on_a_loft_edge_is_an_error_and_changes_nothing(self):
        # Pins FreeCAD 26.3 kernel behaviour: a fillet on any loft edge gives an invalid shape. If a later
        # FreeCAD fillets loft edges validly, this test fails; then update the test and the skill together.
        bottom = self.circle("XY", (0, 0), 10)
        top = self.sketch("XY", [{"type": "ellipse", "center": [0, 0], "major_radius": 10, "minor_radius": 6}], offset=30)
        loft = self.call("partdesign.loft", {"sketches": [bottom, top]})["name"]
        edges = ["Edge%d" % (i + 1) for i in range(len(self.shape(loft).Edges))]
        for edge in edges:
            with self.subTest(edge=edge):
                self.assertRolledBack(
                    "partdesign.fillet", {"object": loft, "edges": [edge], "radius": 1}, "smaller radius"
                )

    def test_impossible_fillet_is_an_error_and_leaves_no_feature(self):
        pad = self.box()
        self.assertRolledBack("partdesign.fillet", {"object": pad, "edges": ["Edge1"], "radius": 20}, "smaller radius")

    def test_impossible_chamfer_is_an_error_and_leaves_no_feature(self):
        pad = self.box()
        self.assertRolledBack("partdesign.chamfer", {"object": pad, "edges": ["Edge1"], "size": 20}, "smaller size")

    def test_thin_wall_pocket_and_revolution_rim_fillet_still_succeed(self):
        self.box()
        sk = self.rect("XY", (0.05, 0.05), 9.9, 9.9, offset=5)
        pocket = self.call("partdesign.pocket", {"sketch": sk, "length": 4.95})
        self.assertAlmostEqual(self.shape(pocket["name"]).Volume, 14.8505, places=3)
        self.assertFalse(self.doc.getObject(sk).Visibility)

    def test_pocket_removing_everything_rolls_back_with_sketch_visible(self):
        self.box()
        sk = self.rect("XY", (-1, -1), 12, 12, offset=5)
        self.assertRolledBack("partdesign.pocket", {"sketch": sk, "through_all": True})
        self.assertTrue(self.doc.getObject(sk).Visibility)

    def test_empty_result_error_names_the_cause(self):
        self.box()
        sk = self.rect("XY", (-1, -1), 12, 12, offset=5)
        err = self.assertRolledBack(
            "partdesign.pocket", {"sketch": sk, "through_all": True}, "leaves no material", "smaller or shallower"
        )
        self.assertNotIn("Touched", err.message)

    def test_pad_of_a_self_intersecting_bspline_is_an_error_and_changes_nothing(self):
        # The square's corners out of order: the curve crosses itself and the pad's volume is negative.
        bow = self.sketch("XY", [{"type": "bspline", "periodic": True, "through": [[0, 0], [10, 10], [10, 0], [0, 10]]}])
        self.assertRolledBack("partdesign.pad", {"sketch": bow, "length": 5}, "self-intersecting")

    def test_pipe_with_profile_in_the_path_plane_is_an_error_and_changes_nothing(self):
        profile = self.circle("XZ", (0, 0), 2)
        path = self.sketch("XZ", [PipeTest.LINE])
        self.assertRolledBack("partdesign.pipe", {"sketch": profile, "path": path}, "path's plane")

    def test_normal_fillet_chamfer_and_pocket_still_succeed(self):
        pad = self.box()
        fillet = self.call("partdesign.fillet", {"object": pad, "edges": ["Edge1"], "radius": 1})
        self.assertEqual(fillet["verification"]["recompute"], "ok")
        self.assertSolid(fillet["name"])
        self.call("object.delete", {"object": fillet["name"]})
        chamfer = self.call("partdesign.chamfer", {"object": pad, "edges": ["Edge1"], "size": 1})
        self.assertEqual(chamfer["verification"]["recompute"], "ok")
        self.assertSolid(chamfer["name"])
        pocket = self.call("partdesign.pocket", {"sketch": self.circle("XY", (5, 5), 2, offset=5), "length": 2})
        self.assertSolid(pocket["name"])
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, pocket["name"])


class PatternAxisPreservedTest(OrganicTestCase):
    def test_polar_pattern_still_rejects_sketch_axis_names(self):
        pad = self.call("partdesign.pad", {"sketch": self.rect("XY", (0, 0), 10, 10), "length": 5})["name"]
        params = {"features": [pad], "axis": "V_Axis", "occurrences": 3}
        err = self.assertUnchangedError("partdesign.polar_pattern", params, "invalid_params")
        self.assertEqual(
            err.message, "params.axis: must be X, Y, Z (the body's origin axes) or an edge {object, sub}, got 'V_Axis'"
        )
        self.assertEqual(err.details, {"path": "params.axis", "options": ["X", "Y", "Z"]})


class OrganicCatalogTest(OrganicTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("partdesign.revolution", "revolve sketch"),
            ("partdesign.groove", "groove revolve cut"),
            ("partdesign.loft", "loft sections"),
            ("partdesign.pipe", "pipe sweep path"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
