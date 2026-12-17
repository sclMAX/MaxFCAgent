# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.linear_pattern, polar_pattern, mirrored and scaled: every 26.3 option (wave 1, T6P, S6)."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import PLATE_VOLUME, DocTestCase, circle_area

HOLE = circle_area(3) * 8  # one Ø6 hole through the 8 mm plate
BOSS = 10 * 10 * 5  # the 10x10x5 boss on top of the centred plate


class PatternTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, geometry, offset=None):
        params = {"body": self.body, "plane": "XY", "geometry": geometry}
        if offset is not None:
            params["offset"] = offset
        return self.call("sketch.create", params)["name"]

    def plate(self, corner=(0, 0)):
        """100x60x8 plate from ``corner``; returns the pad."""
        sketch = self.sketch([{"type": "rectangle", "corner": list(corner), "width": 100, "height": 60}])
        return self.call("partdesign.pad", {"sketch": sketch, "length": 8})["name"]

    def hole(self, centre):
        sketch = self.sketch([{"type": "circle", "center": list(centre), "radius": 3}], offset=8)
        return self.call("partdesign.pocket", {"sketch": sketch, "through_all": True})["name"]

    def boss(self, corner):
        """10x10x5 boss on top of the plate; returns (pad, sketch)."""
        sketch = self.sketch([{"type": "rectangle", "corner": list(corner), "width": 10, "height": 10}], offset=8)
        return self.call("partdesign.pad", {"sketch": sketch, "length": 5})["name"], sketch

    def volume(self):
        return self.shape(self.body).Volume

    def centres(self):
        """Sorted (x, y) centres of the Ø6 holes of the body."""
        edges = self.call("shape.topology", {"object": self.body})["edges"]
        return sorted(
            {
                (round(e["center"][0], 3) + 0.0, round(e["center"][1], 3) + 0.0)
                for e in edges
                if e["curve"] == "Circle" and abs(e["radius"] - 3) < 1e-6
            }
        )

    def inside(self, *point):
        return self.shape(self.body).isInside(App.Vector(*point), 1e-6, True)

    def state(self):
        tip = self.doc.getObject(self.body).Tip
        return self.snapshot(), tip.Name if tip else None

    def assertRejected(self, tool, params, code, path):
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code, err.message)
        self.assertIn(path, err.message)
        if code == "invalid_params":  # a schema error lists its paths under "errors"
            paths = [e["path"] for e in err.details["errors"]] if "errors" in err.details else [err.details["path"]]
            self.assertIn(path, paths)
        self.assertEqual(self.state(), before)
        return err


def polar_centre(angle):
    a = math.radians(angle)
    return (round(20 * math.cos(a), 3) + 0.0, round(20 * math.sin(a), 3) + 0.0)


GRID = [(x, y) for x in (10.0, 50.0, 90.0) for y in (10.0, 50.0)]


class LinearPatternTest(PatternTestCase):
    def setUp(self):
        super().setUp()
        self.plate()
        self.pocket = self.hole((10, 10))

    def linear(self, **params):
        return self.call("partdesign.linear_pattern", dict({"features": [self.pocket], "direction": "X"}, **params))

    def test_grid_of_holes_removes_six_holes(self):
        before = self.doc.UndoCount
        result = self.linear(occurrences=3, spacing=40, direction2="Y", occurrences2=2, spacing2=40)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertEqual(len(self.shape(self.body).Solids), 1)
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 6 * HOLE, places=3)
        self.assertEqual(self.centres(), GRID)

    def test_extent_and_spacing_give_the_same_positions(self):
        name = self.linear(occurrences=3, length=80, direction2="Y", occurrences2=2, length2=40)["name"]
        self.assertEqual(self.centres(), GRID)
        self.call("object.delete", {"object": name})
        self.linear(occurrences=3, spacing=40, direction2="Y", occurrences2=2, spacing2=40)
        self.assertEqual(self.centres(), GRID)

    def test_custom_spacings_place_occurrences_at_the_given_gaps(self):
        self.linear(occurrences=3, spacings=[20, 30], direction2="Y", occurrences2=3, spacings2=[15, 25])
        self.assertEqual(self.centres(), [(x, y) for x in (10.0, 30.0, 60.0) for y in (10.0, 25.0, 50.0)])
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 9 * HOLE, places=3)

    def test_reversed2_goes_the_other_way(self):
        self.call("object.delete", {"object": self.pocket})
        self.pocket = self.hole((10, 50))
        self.linear(occurrences=2, spacing=40, direction2="Y", occurrences2=2, spacing2=40, reversed2=True)
        self.assertEqual(self.centres(), [(10.0, 10.0), (10.0, 50.0), (50.0, 10.0), (50.0, 50.0)])

    def test_suppressed_indices_skip_those_occurrences(self):
        # index = i + j * occurrences: 1 is (50, 10), 4 is (50, 50)
        self.linear(occurrences=3, spacing=40, direction2="Y", occurrences2=2, spacing2=40, suppressed=[1, 4])
        self.assertEqual(self.centres(), [(10.0, 10.0), (10.0, 50.0), (90.0, 10.0), (90.0, 50.0)])
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 4 * HOLE, places=3)

    def test_suppressed_zero_leaves_out_the_original(self):
        self.linear(occurrences=3, spacing=40, suppressed=[0])
        self.assertEqual(self.centres(), [(50.0, 10.0), (90.0, 10.0)])
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 2 * HOLE, places=3)

    def test_pattern_that_leaves_no_material_is_an_error_and_rolls_back(self):
        half = self.sketch([{"type": "rectangle", "corner": [0, 0], "width": 50, "height": 60}], offset=8)
        pocket = self.call("partdesign.pocket", {"sketch": half, "through_all": True})["name"]
        params = {"features": [pocket], "direction": "X", "occurrences": 2, "spacing": 50}
        err = self.assertRejected("partdesign.linear_pattern", params, "execution_error", "partdesign.linear_pattern")
        self.assertIn("leaves no material", err.message)
        self.assertIn("reduce occurrences or spacing", err.message)

    def test_transform_shape_repeats_the_whole_body(self):
        name = self.linear(direction="Z", occurrences=2, spacing=8)["name"]
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - HOLE, places=3)  # the copied hole is above the plate
        self.call("object.delete", {"object": name})
        self.linear(direction="Z", occurrences=2, spacing=8, transform="shape")
        self.assertAlmostEqual(self.volume(), 2 * (PLATE_VOLUME - HOLE), places=3)
        self.assertAlmostEqual(self.shape(self.body).BoundBox.ZMax, 16, places=6)

    def test_rejections_leave_the_document_unchanged(self):
        tool = "partdesign.linear_pattern"
        base = {"features": [self.pocket], "direction": "X", "occurrences": 3, "spacing": 40}
        self.assertRejected(tool, dict(base, occurrences=1), "invalid_params", "params.occurrences")
        self.assertRejected(tool, dict(base, spacing=0), "invalid_params", "params.spacing")
        self.assertRejected(tool, dict(base, spacing=-5), "invalid_params", "params.spacing")
        err = self.assertRejected(tool, dict(base, length=80), "invalid_params", "params.length")
        self.assertIn("spacing", err.message)
        no_size = dict(base)
        del no_size["spacing"]
        self.assertRejected(tool, no_size, "invalid_params", "params.spacing")
        self.assertRejected(tool, dict(no_size, length=0), "invalid_params", "params.length")
        err = self.assertRejected(tool, dict(no_size, spacings=[20]), "invalid_params", "params.spacings")
        self.assertIn("2", err.message)
        self.assertRejected(tool, dict(no_size, spacings=[20, 0]), "invalid_params", "params.spacings[1]")
        err = self.assertRejected(tool, dict(base, suppressed=[3]), "invalid_params", "params.suppressed[0]")
        self.assertIn("0..2", err.message)
        self.assertRejected(tool, dict(base, suppressed=[1, -1]), "invalid_params", "params.suppressed[1]")
        grid = dict(base, direction2="Y", occurrences2=2, spacing2=40)
        self.assertRejected(tool, dict(grid, suppressed=[6]), "invalid_params", "params.suppressed[0]")
        err = self.assertRejected(
            tool, dict(base, direction2="Y", occurrences2=2, spacings2=[15, 25]), "invalid_params", "params.spacings2"
        )
        self.assertIn("occurrences2 - 1 = 1 values, got 2", err.message)
        self.assertRejected(tool, dict(base, occurrences2=2), "invalid_params", "params.occurrences2")
        self.assertRejected(tool, dict(base, spacing2=40), "invalid_params", "params.spacing2")
        self.assertRejected(tool, dict(base, direction2="Y", spacing2=40), "invalid_params", "params.occurrences2")
        self.assertRejected(tool, dict(base, direction2="Y", occurrences2=2), "invalid_params", "params.spacing2")
        self.assertRejected(tool, dict(grid, length2=40), "invalid_params", "params.length2")
        self.assertRejected(tool, dict(grid, spacing2=0), "invalid_params", "params.spacing2")
        self.assertRejected(tool, dict(grid, direction2="up"), "invalid_params", "params.direction2")
        self.assertRejected(tool, dict(base, transform="body"), "invalid_params", "params.transform")

    def test_preserved_spacing_call_behaves_as_before(self):
        result = self.linear(occurrences=3, spacing=40)
        feature = self.doc.getObject(result["name"])
        self.assertEqual((feature.Mode, feature.Offset.Value, feature.Occurrences), ("Spacing", 40, 3))
        self.assertEqual((feature.Occurrences2, feature.TransformMode, list(feature.SuppressedIndices)), (1, "Features", []))
        self.assertEqual(self.centres(), [(10.0, 10.0), (50.0, 10.0), (90.0, 10.0)])
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 3 * HOLE, places=3)


class PolarPatternTest(PatternTestCase):
    def setUp(self):
        super().setUp()
        self.plate(corner=(-50, -30))
        self.pocket = self.hole((20, 0))

    def polar(self, **params):
        return self.call("partdesign.polar_pattern", dict({"features": [self.pocket], "axis": "Z"}, **params))

    def test_step_mode_spaces_occurrences_by_the_given_angle(self):
        name = self.polar(occurrences=3, spacing=30)["name"]
        self.assertEqual(self.centres(), sorted(polar_centre(a) for a in (0, 30, 60)))
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 3 * HOLE, places=3)
        self.call("object.delete", {"object": name})
        self.polar(occurrences=3, spacings=[10, 40])
        self.assertEqual(self.centres(), sorted(polar_centre(a) for a in (0, 10, 50)))

    def test_suppressed_and_transform(self):
        name = self.polar(occurrences=4, suppressed=[2])["name"]
        self.assertEqual(self.centres(), sorted(polar_centre(a) for a in (0, 90, 270)))
        self.call("object.delete", {"object": name})
        name = self.polar(occurrences=4, suppressed=[0])["name"]
        self.assertEqual(self.centres(), sorted(polar_centre(a) for a in (90, 180, 270)))
        self.call("object.delete", {"object": name})
        self.polar(occurrences=2, angle=180, transform="shape")
        # the whole plate turned half a turn covers the original hole, and the original plate covers the copy's
        self.assertEqual(self.centres(), [])
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME, places=3)

    def test_rejections_leave_the_document_unchanged(self):
        tool = "partdesign.polar_pattern"
        base = {"features": [self.pocket], "axis": "Z", "occurrences": 4}
        self.assertRejected(tool, dict(base, occurrences=1), "invalid_params", "params.occurrences")
        self.assertRejected(tool, dict(base, angle=90, spacing=30), "invalid_params", "params.spacing")
        self.assertRejected(tool, dict(base, spacing=0), "invalid_params", "params.spacing")
        self.assertRejected(tool, dict(base, spacing=400), "invalid_params", "params.spacing")
        self.assertRejected(tool, dict(base, spacings=[10, 20]), "invalid_params", "params.spacings")
        self.assertRejected(tool, dict(base, spacings=[10, 20, -1]), "invalid_params", "params.spacings[2]")
        self.assertRejected(tool, dict(base, suppressed=[4]), "invalid_params", "params.suppressed[0]")
        # A step or custom spacings that add up past a full turn would wrap onto earlier copies.
        err = self.assertRejected(tool, dict(base, spacing=130), "invalid_params", "params.spacing")
        self.assertIn("390", err.message)
        err = self.assertRejected(tool, dict(base, occurrences=3, spacings=[200, 170]), "invalid_params", "params.spacings")
        self.assertIn("370", err.message)

    def test_pattern_that_leaves_no_material_is_an_error_and_rolls_back(self):
        half = self.sketch([{"type": "rectangle", "corner": [-50, -30], "width": 50, "height": 60}], offset=8)
        pocket = self.call("partdesign.pocket", {"sketch": half, "through_all": True})["name"]
        params = {"features": [pocket], "axis": "Z", "occurrences": 2}
        err = self.assertRejected("partdesign.polar_pattern", params, "execution_error", "partdesign.polar_pattern")
        self.assertIn("leaves no material", err.message)
        self.assertIn("reduce occurrences or spacing", err.message)

    def test_preserved_angle_call_behaves_as_before(self):
        feature = self.doc.getObject(self.polar(occurrences=4)["name"])
        self.assertEqual((feature.Mode, feature.Angle.Value, feature.Occurrences), ("Extent", 360, 4))
        self.assertEqual((feature.TransformMode, list(feature.SuppressedIndices)), ("Features", []))
        self.assertEqual(self.centres(), sorted(polar_centre(a) for a in (0, 90, 180, 270)))
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 4 * HOLE, places=3)


class MirroredTest(PatternTestCase):
    def setUp(self):
        super().setUp()
        self.pad = self.plate(corner=(-50, -30))

    def test_mirrored_across_an_origin_plane_or_a_sketch_axis(self):
        boss, sketch = self.boss((10, 0))
        for plane, copy in (
            ("YZ", (-15, 5, 10)),
            ({"object": sketch, "sub": "V_Axis"}, (-15, 5, 10)),
            ("XZ", (15, -5, 10)),
            ({"object": sketch, "sub": "H_Axis"}, (15, -5, 10)),
        ):
            with self.subTest(plane=plane):
                result = self.call("partdesign.mirrored", {"features": [boss], "plane": plane})
                self.assertEqual(result["verification"]["recompute"], "ok")
                self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
                self.assertAlmostEqual(self.volume(), PLATE_VOLUME + 2 * BOSS, places=3)
                self.assertTrue(self.inside(15, 5, 10))
                self.assertTrue(self.inside(*copy))
                self.call("object.delete", {"object": result["name"]})

    def test_mirrored_across_a_face(self):
        boss, _ = self.boss((40, 0))
        face = self.find_face(boss, (1, 0, 0))
        faces = [f for f in self.call("shape.topology", {"object": boss})["faces"] if f["name"] == face]
        self.assertAlmostEqual(faces[0]["center"][0], 50, places=6)
        self.call("partdesign.mirrored", {"features": [boss], "plane": {"object": boss, "sub": face}})
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME + 2 * BOSS, places=3)
        self.assertAlmostEqual(self.shape(self.body).BoundBox.XMax, 60, places=6)

    def test_suppressed_and_transform(self):
        boss, _ = self.boss((10, 0))
        name = self.call("partdesign.mirrored", {"features": [boss], "plane": "YZ", "suppressed": [1]})["name"]
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME + BOSS, places=3)
        self.call("object.delete", {"object": name})
        name = self.call("partdesign.mirrored", {"features": [boss], "plane": "YZ", "suppressed": [0]})["name"]
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME + BOSS, places=3)
        self.assertEqual((self.inside(15, 5, 10), self.inside(-15, 5, 10)), (False, True))  # only the mirror image
        self.call("object.delete", {"object": name})
        pocket = self.hole((-20, 15))
        self.call("partdesign.mirrored", {"features": [pocket], "plane": "XZ", "transform": "shape"})
        # the mirrored whole body fills the hole and both bosses stay
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME + 2 * BOSS, places=3)

    def test_rejections_leave_the_document_unchanged(self):
        boss, sketch = self.boss((10, 0))
        pocket = self.hole((-20, 10))
        tool = "partdesign.mirrored"
        err = self.assertRejected(tool, {"features": [boss], "plane": "AB"}, "invalid_params", "params.plane")
        self.assertEqual(err.details["options"], ["XY", "XZ", "YZ"])
        err = self.assertRejected(
            tool, {"features": [boss], "plane": {"object": sketch, "sub": "N_Axis"}}, "invalid_params", "params.plane.sub"
        )
        self.assertEqual(err.details["options"], ["V_Axis", "H_Axis"])
        self.assertRejected(tool, {"features": [boss], "plane": {"object": boss, "sub": "Edge1"}}, "bad_reference", "params.plane.sub")
        self.assertRejected(tool, {"features": [boss], "plane": "YZ", "suppressed": [2]}, "invalid_params", "params.suppressed[0]")
        bore = [f["name"] for f in self.call("shape.topology", {"object": pocket})["faces"] if f["surface"] == "Cylinder"][0]
        err = self.assertRejected(tool, {"features": [boss], "plane": {"object": pocket, "sub": bore}}, "execution_error", "partdesign.mirrored")
        self.assertIn("planar face", err.message)


class ScaledTest(PatternTestCase):
    def test_scaled_copies_grow_about_the_feature_centre(self):
        self.plate(corner=(-50, -30))
        boss, _ = self.boss((10, 0))
        result = self.call("partdesign.scaled", {"features": [boss], "factor": 2, "occurrences": 2})
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        # a 20x20x10 box about the boss centre (15, 5, 10.5) rises 7.5 mm above the plate
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME + 20 * 20 * 7.5, places=3)
        self.assertAlmostEqual(self.shape(self.body).BoundBox.ZMax, 15.5, places=6)

    def test_suppressed_and_rejections(self):
        self.plate(corner=(-50, -30))
        pocket = self.hole((20, 10))
        self.call("partdesign.scaled", {"features": [pocket], "factor": 2, "occurrences": 3, "suppressed": [2]})
        self.assertAlmostEqual(self.volume(), PLATE_VOLUME - 1.5**2 * HOLE, places=3)  # the 1.5x hole is the largest
        name = self.doc.getObject(self.body).Tip.Name
        self.call("object.delete", {"object": name})
        tool = "partdesign.scaled"
        base = {"features": [pocket], "factor": 2, "occurrences": 3}
        self.assertRejected(tool, dict(base, factor=0), "invalid_params", "params.factor")
        self.assertRejected(tool, dict(base, occurrences=1), "invalid_params", "params.occurrences")
        self.assertRejected(tool, dict(base, suppressed=[3]), "invalid_params", "params.suppressed[0]")

    def test_scaled_that_leaves_no_material_is_an_error_and_rolls_back(self):
        self.plate(corner=(-50, -30))
        pocket = self.hole((20, 10))
        params = {"features": [pocket], "factor": 30, "occurrences": 2}  # a 180 mm hole through the 100 mm plate
        err = self.assertRejected("partdesign.scaled", params, "execution_error", "partdesign.scaled")
        self.assertIn("leaves no material", err.message)
        self.assertIn("reduce factor or occurrences", err.message)
        self.assertNotIn("spacing", err.message)


class PatternCatalogTest(PatternTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("partdesign.linear_pattern", "linear pattern grid"),
            ("partdesign.polar_pattern", "polar pattern"),
            ("partdesign.mirrored", "mirror features plane"),
            ("partdesign.scaled", "scaled copies factor"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
