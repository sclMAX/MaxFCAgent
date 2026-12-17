# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.path_pattern, point_pattern, circular_pattern and multi_transform (wave 1, T6P, S6)."""

import json
import math

from freecad.maxfcagent import schema

from _support import DocTestCase

BOX = 4 * 4 * 2  # the box() pad: 4 x 4 in the sketch, 2 high


class PatternTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def sketch(self, geometry, offset=None):
        params = {"body": self.body, "plane": "XY", "geometry": geometry}
        if offset is not None:
            params["offset"] = offset
        return self.call("sketch.create", params)["name"]

    def box(self, corner=(0, 0), size=4, height=2, offset=None):
        rect = {"type": "rectangle", "corner": list(corner), "width": size, "height": size}
        return self.call("partdesign.pad", {"sketch": self.sketch([rect], offset), "length": height})["name"]

    def centers(self, name):
        """The (x, y) centre of each solid of ``name``, sorted."""
        return sorted((round(s.CenterOfMass.x, 2), round(s.CenterOfMass.y, 2)) for s in self.shape(name).Solids)

    def assertPattern(self, result, centers, volume):
        self.assertEqual(result["body"], self.body)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertEqual(self.centers(result["name"]), sorted(centers))
        self.assertAlmostEqual(self.shape(self.body).Volume, volume, places=3)

    def assertUnchangedError(self, tool, params, code, path):
        before = self.snapshot(), self.doc.getObject(self.body).Tip
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code)
        self.assertEqual((self.snapshot(), self.doc.getObject(self.body).Tip), before)
        self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        return err

    def delete(self, result):
        self.call("object.delete", {"object": result["name"]})


class PathPatternTest(PatternTestCase):
    LINE = {"type": "line", "start": [0, 0], "end": [40, 0]}
    # Quarter arc from (0, 0), heading +x, to (20, 20), heading +y.
    ARC = {"type": "arc", "center": [0, 20], "radius": 20, "start_angle": 270, "end_angle": 360}

    def test_count_copies_spread_along_a_line(self):
        pad = self.box()
        path = self.sketch([self.LINE])
        result = self.call("partdesign.path_pattern", {"features": [pad], "path": path, "count": 3})
        self.assertPattern(result, [(2, 2), (22, 2), (42, 2)], 3 * BOX)

    def test_spacing_modes_offsets_and_relative_to_first(self):
        pad = self.box()
        path = self.sketch([self.LINE])
        for params, xs in (
            ({"spacing_mode": "spacing", "spacing": 15}, (2, 17, 32)),
            ({"spacing_mode": "count_and_spacing", "count": 2, "spacing": 15}, (2, 17)),
            ({"count": 3, "start_offset": 5, "end_offset": 5}, (7, 22, 37)),
            ({"count": 3, "start_offset": 5, "end_offset": 5, "relative_to_first": True}, (2, 17, 32)),
            # Reversed, the first copy is the one at the path's end.
            ({"count": 3, "reverse_path": True, "relative_to_first": True}, (-38, -18, 2)),
        ):
            with self.subTest(params=params):
                params.update({"features": [pad], "path": path})
                result = self.call("partdesign.path_pattern", params)
                self.assertPattern(result, [(x, 2) for x in xs], len(xs) * BOX)
                self.delete(result)

    def test_along_an_arc_with_and_without_align(self):
        pad = self.box()
        path = self.sketch([self.ARC])
        result = self.call("partdesign.path_pattern", {"features": [pad], "path": path, "count": 3})
        self.assertPattern(result, [(2, 2), (16.14, 7.86), (22, 22)], 3 * BOX)  # moved, not turned
        self.delete(result)
        result = self.call("partdesign.path_pattern", {"features": [pad], "path": path, "count": 3, "align": True})
        # At the end the path heads +y: the box is turned a quarter about the end point (20, 20).
        self.assertPattern(result, [(2, 2), (14.14, 8.69), (18, 22)], 3 * BOX)
        self.delete(result)
        params = {"features": [pad], "path": path, "count": 3, "align": True, "tangent_axis": "Y"}
        result = self.call("partdesign.path_pattern", params)
        self.assertPattern(result, [(-2, 2), (11.31, 5.86), (18, 18)], 3 * BOX)

    def test_path_as_edges_suppressed_and_whole_shape(self):
        self.box()
        top = self.box(size=2, offset=2)
        path = self.sketch([self.LINE])
        edges = {"object": path, "edges": ["Edge1"]}
        result = self.call("partdesign.path_pattern", {"features": [top], "path": edges, "count": 3, "suppressed": [1]})
        self.assertAlmostEqual(self.shape(result["name"]).Volume, BOX + 2 * 8, places=3)
        self.delete(result)
        result = self.call("partdesign.path_pattern", {"features": [top], "path": edges, "count": 3, "transform": "shape"})
        self.assertAlmostEqual(self.shape(self.body).Volume, 3 * (BOX + 8), places=3)

    def test_errors_change_nothing(self):
        pad = self.box()
        path = self.sketch([self.LINE])
        base = {"features": [pad], "path": path}
        for params, code, where in (
            (dict(base, count=1), "invalid_params", "params.count"),
            (dict(base, path=pad, count=3), "bad_reference", "params.path"),
            (dict(base, path={"object": pad, "edges": ["Face1"]}, count=2), "bad_reference", "params.path.edges[0]"),
            (dict(base), "invalid_params", "params.count"),
            (dict(base, count=3, spacing=10), "invalid_params", "params.spacing"),
            (dict(base, spacing_mode="spacing", spacing=10, count=3), "invalid_params", "params.count"),
            (dict(base, count=3, tangent_axis="Y"), "invalid_params", "params.tangent_axis"),
            (dict(base, features=[path], count=3), "bad_reference", "params.features[0]"),
        ):
            with self.subTest(params=params):
                self.assertUnchangedError("partdesign.path_pattern", params, code, where)

    def test_suppressed_past_the_last_occurrence_is_an_error_and_changes_nothing(self):
        pad = self.box()
        path = self.sketch([self.LINE])
        base = {"features": [pad], "path": path}
        # 15 mm steps along the 40 mm line make 3 occurrences, known only once made.
        spaced = dict(base, spacing_mode="spacing", spacing=15)
        err = self.assertUnchangedError("partdesign.path_pattern", dict(spaced, suppressed=[0, 3]), "invalid_params",
                                        "params.suppressed[1]")  # fmt: skip
        self.assertIn("no occurrence 3", err.message)
        err = self.assertUnchangedError("partdesign.path_pattern", dict(base, count=3, suppressed=[3]), "invalid_params",
                                        "params.suppressed[0]")  # fmt: skip
        self.assertIn("0..2", err.message)
        result = self.call("partdesign.path_pattern", dict(spaced, suppressed=[2]))
        self.assertPattern(result, [(2, 2), (17, 2)], 2 * BOX)
        self.assertEqual(list(self.doc.getObject(result["name"]).SuppressedIndices), [2])

    def test_path_without_edges_is_an_error_and_changes_nothing(self):
        pad = self.box()
        points = self.sketch([{"type": "point", "at": [5, 5]}])
        params = {"features": [pad], "path": points, "count": 3}
        before = self.snapshot(), self.doc.getObject(self.body).Tip
        err = self.call_error("partdesign.path_pattern", params)
        self.assertEqual(err.code, "execution_error")
        self.assertIn("edges", err.message)
        self.assertEqual((self.snapshot(), self.doc.getObject(self.body).Tip), before)


class PointPatternTest(PatternTestCase):
    POINTS = [{"type": "point", "at": [10, 0]}, {"type": "point", "at": [20, 0]}, {"type": "point", "at": [30, 10]}]

    def test_copies_on_three_points(self):
        pad = self.box()
        points = self.sketch(self.POINTS)
        result = self.call("partdesign.point_pattern", {"features": [pad], "sketch": points})
        self.assertPattern(result, [(2, 2), (12, 2), (22, 12)], 3 * BOX)
        self.assertFalse(self.doc.getObject(points).Visibility)

    def test_origin_point_relative_to_first_and_suppressed(self):
        pad = self.box()
        points = self.sketch(self.POINTS)
        for params, centers in (
            ({"origin_point_index": 1}, [(-8, 2), (2, 2), (12, 12)]),
            ({"relative_to_first": True}, [(12, 2), (22, 2), (32, 12)]),
            ({"suppressed": [0]}, [(12, 2), (22, 12)]),
        ):
            with self.subTest(params=params):
                params.update({"features": [pad], "sketch": points})
                result = self.call("partdesign.point_pattern", params)
                self.assertPattern(result, centers, len(centers) * BOX)
                self.delete(result)

    def test_errors_change_nothing(self):
        pad = self.box()
        points = self.sketch(self.POINTS)
        empty = self.sketch([{"type": "point", "at": [5, 5], "construction": True}])
        base = {"features": [pad], "sketch": points}
        for params, code, where in (
            (dict(base, sketch=empty), "bad_reference", "params.sketch"),
            (dict(base, sketch=pad), "bad_reference", "params.sketch"),
            (dict(base, origin_point_index=3), "invalid_params", "params.origin_point_index"),
            (dict(base, origin_point_index=1, relative_to_first=True), "invalid_params", "params.origin_point_index"),
            (dict(base, suppressed=[-1]), "invalid_params", "params.suppressed[0]"),
            (dict(base, suppressed=[1, 3]), "invalid_params", "params.suppressed[1]"),  # 3 vertices: 0..2
        ):
            with self.subTest(params=params):
                self.assertUnchangedError("partdesign.point_pattern", params, code, where)


class CircularPatternTest(PatternTestCase):
    def ring_counts(self, name):
        """Copies per distance from the Z axis."""
        counts = {}
        for solid in self.shape(name).Solids:
            radius = round(math.hypot(solid.CenterOfMass.x, solid.CenterOfMass.y), 1)
            counts[radius] = counts.get(radius, 0) + 1
        return counts

    def test_rings_around_the_original(self):
        pad = self.box(corner=(-1, -1), size=2)
        params = {"features": [pad], "axis": "Z", "number_circles": 2, "radial_distance": 10, "tangential_distance": 10}
        result = self.call("partdesign.circular_pattern", params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        # Each ring holds floor(circumference / tangential_distance) copies: 2*pi*10/10 -> 6, 2*pi*20/10 -> 12.
        self.assertEqual(self.ring_counts(result["name"]), {0.0: 1, 10.0: 6, 20.0: 12})
        self.assertAlmostEqual(self.shape(self.body).Volume, 19 * 8, places=3)

    def test_symmetry_binormal_axis_and_suppressed(self):
        pad = self.box(corner=(-1, -1), size=2)
        base = {"features": [pad], "axis": "Z", "radial_distance": 10, "tangential_distance": 10}
        result = self.call("partdesign.circular_pattern", dict(base, number_circles=3, symmetry=4))
        self.assertEqual(self.ring_counts(result["name"]), {0.0: 1, 10.0: 4, 20.0: 12, 30.0: 16})
        self.delete(result)
        result = self.call("partdesign.circular_pattern", dict(base, number_circles=1, tangential_distance=20, binormal_axis="Y"))
        self.assertIn((0.0, 10.0), self.centers(result["name"]))  # the ring starts along the binormal
        self.delete(result)
        result = self.call("partdesign.circular_pattern", dict(base, number_circles=1, suppressed=[1]))
        self.assertEqual(self.ring_counts(result["name"]), {0.0: 1, 10.0: 5})

    def test_errors_change_nothing(self):
        pad = self.box(corner=(-1, -1), size=2)
        base = {"features": [pad], "axis": "Z", "number_circles": 2, "radial_distance": 10, "tangential_distance": 10}
        for params, code, where in (
            (dict(base, axis="W"), "invalid_params", "params.axis"),
            (dict(base, number_circles=0), "invalid_params", "params.number_circles"),
            (dict(base, radial_distance=0), "invalid_params", "params.radial_distance"),
            (dict(base, symmetry=0), "invalid_params", "params.symmetry"),
            # 1 original and 6 copies on the ring: 0..6
            (dict(base, number_circles=1, suppressed=[7]), "invalid_params", "params.suppressed[0]"),
        ):
            with self.subTest(params=params):
                self.assertUnchangedError("partdesign.circular_pattern", params, code, where)


class MultiTransformTest(PatternTestCase):
    LINEAR = {"type": "linear", "direction": "X", "occurrences": 3, "spacing": 10}
    POLAR = {"type": "polar", "axis": "Z", "occurrences": 4}

    def test_linear_then_polar_gives_n_times_m(self):
        pad = self.box(corner=(19, -1), size=2)
        result = self.call("partdesign.multi_transform", {"features": [pad], "transformations": [self.LINEAR, self.POLAR]})
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertEqual(len(self.shape(result["name"]).Solids), 12)
        self.assertAlmostEqual(self.shape(self.body).Volume, 12 * 8, places=3)
        self.assertIn((0.0, 40.0), self.centers(result["name"]))
        steps = [self.doc.getObject(n) for n in result["transformations"]]
        self.assertEqual([s.TypeId for s in steps], ["PartDesign::LinearPattern", "PartDesign::PolarPattern"])
        self.assertEqual(self.doc.getObject(result["name"]).Transformations, steps)
        for step in steps:
            self.assertEqual(step.getParentGeoFeatureGroup().Name, self.body)
            self.assertEqual(step.Originals, [])
            self.assertFalse(step.Visibility)

    def test_mirrored_scaled_and_suppressed(self):
        pad = self.box(corner=(19, 1), size=2)
        mirrored = {"type": "mirrored", "plane": "XZ"}
        result = self.call("partdesign.multi_transform", {"features": [pad], "transformations": [self.LINEAR, mirrored]})
        self.assertEqual(len(self.shape(result["name"]).Solids), 6)
        self.assertIn((20.0, -2.0), self.centers(result["name"]))
        self.delete(result)
        # Each step repeats all copies of the steps before it; the doubled box (4 x 4 x 4) holds the original.
        scaled = {"type": "scaled", "factor": 2, "occurrences": 2}
        result = self.call("partdesign.multi_transform", {"features": [pad], "transformations": [scaled, self.LINEAR]})
        self.assertAlmostEqual(self.shape(self.body).Volume, 3 * 64, places=3)
        self.delete(result)
        params = {"features": [pad], "transformations": [self.LINEAR, self.POLAR], "suppressed": [0]}
        result = self.call("partdesign.multi_transform", params)
        self.assertEqual(len(self.shape(result["name"]).Solids), 11)

    def test_linear_and_polar_steps_take_every_option(self):
        pad = self.box(corner=(19, -1), size=2)
        grid = {"type": "linear", "direction": "X", "occurrences": 2, "length": 10, "direction2": "Y",
                "occurrences2": 2, "spacings2": [10], "reversed2": True}  # fmt: skip
        half_turn = {"type": "polar", "axis": "Z", "occurrences": 2, "spacing": 180}
        result = self.call("partdesign.multi_transform", {"features": [pad], "transformations": [grid, half_turn]})
        row = [(20, 0), (30, 0), (20, -10), (30, -10)]
        self.assertPattern(result, row + [(-x, -y) for x, y in row], 8 * 8)
        self.delete(result)
        steps = [{"type": "linear", "direction": "X", "occurrences": 3, "spacings": [10, 15]},
                 {"type": "polar", "axis": "Z", "occurrences": 2, "spacings": [90]}]  # fmt: skip
        result = self.call("partdesign.multi_transform", {"features": [pad], "transformations": steps})
        row = [(20, 0), (30, 0), (45, 0)]
        self.assertPattern(result, row + [(0, x) for x, _ in row], 6 * 8)

    def test_suppressed_past_the_last_occurrence_is_an_error_and_changes_nothing(self):
        pad = self.box(corner=(19, -1), size=2)
        params = {"features": [pad], "transformations": [self.LINEAR, self.POLAR], "suppressed": [12]}
        err = self.assertUnchangedError("partdesign.multi_transform", params, "invalid_params", "params.suppressed[0]")
        self.assertIn("no occurrence 12", err.message)

    def test_errors_change_nothing(self):
        pad = self.box(corner=(19, -1), size=2)
        base = {"features": [pad]}
        step = "params.transformations[0]."
        for params, code, where in (
            # The standalone linear_pattern and polar_pattern rules, at the step's path.
            (dict(base, transformations=[dict(self.LINEAR, spacings=[5, 5])]), "invalid_params", step + "spacings"),
            (dict(base, transformations=[dict(self.LINEAR, occurrences2=2)]), "invalid_params", step + "occurrences2"),
            (dict(base, transformations=[dict(self.LINEAR, direction2="Y", spacing2=5)]), "invalid_params",
             step + "occurrences2"),
            (dict(base, transformations=[dict(self.LINEAR, direction2="Y", occurrences2=2, spacings2=[5, 5])]),
             "invalid_params", step + "spacings2"),
            (dict(base, transformations=[dict(self.POLAR, angle=90, spacing=30)]), "invalid_params", step + "spacing"),
            (dict(base, transformations=[dict(self.POLAR, spacing=130)]), "invalid_params", step + "spacing"),
            (dict(base, transformations=[dict(self.POLAR, spacings=[90, 90])]), "invalid_params", step + "spacings"),
            (dict(base, transformations=[dict(self.POLAR, length=10)]), "invalid_params", step + "length"),
        ):
            with self.subTest(params=params):
                self.assertUnchangedError("partdesign.multi_transform", params, code, where)
        for params, code, where in (
            (dict(base, transformations=[]), "invalid_params", "params.transformations"),
            (dict(base, transformations=[dict(self.LINEAR, angle=90)]), "invalid_params", "params.transformations[0].angle"),
            (dict(base, transformations=[{"type": "linear", "direction": "X", "occurrences": 3}]), "invalid_params",
             "params.transformations[0].spacing"),
            (dict(base, transformations=[self.POLAR, {"type": "mirrored", "plane": "AB"}]), "invalid_params",
             "params.transformations[1].plane"),
            (dict(base, transformations=[self.POLAR, dict(self.LINEAR, direction="W")]), "invalid_params",
             "params.transformations[1].direction"),
        ):
            with self.subTest(params=params):
                self.assertUnchangedError("partdesign.multi_transform", params, code, where)

    def test_scaled_occurrences_not_dividing_the_count_is_an_error_and_changes_nothing(self):
        pad = self.box(corner=(19, -1), size=2)
        params = {"features": [pad], "transformations": [self.LINEAR, {"type": "scaled", "factor": 2, "occurrences": 2}]}
        before = self.snapshot(), self.doc.getObject(self.body).Tip
        err = self.call_error("partdesign.multi_transform", params)
        self.assertEqual(err.code, "execution_error")
        self.assertIn("divide", err.message)
        self.assertEqual((self.snapshot(), self.doc.getObject(self.body).Tip), before)


class PatternCatalogTest(PatternTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("partdesign.path_pattern", "pattern along path"),
            ("partdesign.point_pattern", "pattern on sketch points"),
            ("partdesign.circular_pattern", "concentric rings pattern"),
            ("partdesign.multi_transform", "multi transform chained"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
