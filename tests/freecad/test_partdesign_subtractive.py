# SPDX-License-Identifier: LGPL-3.0-only
"""A subtractive feature that removes no material is an error and rolls back (wave 1, T15, S8)."""

from _support import DocTestCase

BOX_VOLUME = 10 * 10 * 10

# Valid fields of every primitive shape; each is placed far from the 10 mm box, so it misses it.
PRIMITIVES = [
    ("box", {"length": 4, "width": 4, "height": 4}),
    ("cylinder", {"radius": 2, "height": 4}),
    ("sphere", {"radius": 2}),
    ("cone", {"radius1": 2, "radius2": 1, "height": 4}),
    ("ellipsoid", {"radius1": 2, "radius2": 3}),
    ("torus", {"radius1": 4, "radius2": 1}),
    ("prism", {"polygon": 6, "circumradius": 2, "height": 4}),
    ("wedge", {"xmin": 0, "xmax": 4, "ymin": 0, "ymax": 2, "zmin": 0, "zmax": 4,
               "x2min": 1, "x2max": 3, "z2min": 1, "z2max": 3}),
]  # fmt: skip


class SubtractiveMissTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]
        self.pad = self.call("partdesign.pad", {"sketch": self.rect("XY", (0, 0), 10, 10), "length": 10})["name"]

    def sketch(self, plane, geometry, offset=None):
        params = {"body": self.body, "plane": plane, "geometry": geometry}
        if offset is not None:
            params["offset"] = offset
        return self.call("sketch.create", params)["name"]

    def rect(self, plane, corner, width, height, offset=None):
        return self.sketch(plane, [{"type": "rectangle", "corner": list(corner), "width": width, "height": height}], offset)

    def circle(self, plane, center, radius, offset=None):
        return self.sketch(plane, [{"type": "circle", "center": list(center), "radius": radius}], offset)

    def state(self):
        tip = self.doc.getObject(self.body).Tip
        return self.snapshot(), tip.Name, round(self.shape(self.body).Volume, 6)

    def assertMissRejected(self, tool, params, *words):
        """The call removes nothing: execution_error naming the miss, and names, UndoCount, Tip and volume unchanged."""
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, "execution_error")
        self.assertEqual(self.state(), before)
        self.assertEqual(before[1], self.pad)
        self.assertAlmostEqual(before[2], BOX_VOLUME, places=6)
        self.assertIn("%s: removes no material: the cut misses the solid" % tool, err.message)
        for word in words:
            self.assertIn(word, err.message)
        return err

    def test_pocket_beside_the_solid(self):
        sketch = self.circle("XY", (30, 30), 2, offset=10)
        self.assertMissRejected("partdesign.pocket", {"sketch": sketch, "length": 5}, "sketch placement", "reversed")
        self.assertTrue(self.doc.getObject(sketch).Visibility)

    def test_pocket_reversed_away_from_the_solid(self):
        sketch = self.circle("XY", (5, 5), 2, offset=10)
        self.assertMissRejected("partdesign.pocket", {"sketch": sketch, "length": 5, "reversed": True}, "reversed")

    def test_groove_around_the_solid(self):
        sketch = self.rect("XZ", (30, 0), 5, 5)
        self.assertMissRejected("partdesign.groove", {"sketch": sketch, "axis": "Z"}, "axis")

    def test_subtractive_loft_above_the_solid(self):
        bottom = self.rect("XY", (2, 2), 4, 4, offset=20)
        top = self.rect("XY", (2, 2), 4, 4, offset=30)
        params = {"sketches": [bottom, top], "ruled": True, "subtractive": True}
        self.assertMissRejected("partdesign.loft", params, "offset")

    def test_subtractive_pipe_beside_the_solid(self):
        profile = self.circle("XY", (30, 0), 2)
        path = self.sketch("XZ", [{"type": "line", "start": [30, 0], "end": [30, 10]}])
        self.assertMissRejected("partdesign.pipe", {"sketch": profile, "path": path, "subtractive": True}, "path")

    def test_subtractive_helix_around_the_solid(self):
        params = {"sketch": self.circle("XZ", (30, 0), 1), "axis": "V_Axis", "pitch": 4, "height": 10, "subtractive": True}
        self.assertMissRejected("partdesign.helix", params, "axis")

    def test_hole_beside_the_solid(self):
        sketch = self.circle("XY", (30, 30), 2, offset=10)
        self.assertMissRejected("partdesign.hole", {"sketch": sketch, "diameter": 4, "depth": 5}, "reversed", "depth")

    def test_each_subtractive_primitive_beside_the_solid(self):
        for shape, fields in PRIMITIVES:
            with self.subTest(shape=shape):
                params = dict(fields, shape=shape, subtractive=True, position=[50, 50, 0])
                self.assertMissRejected("partdesign.primitive", params, "position")

    def test_additive_primitive_beside_the_solid_is_still_accepted(self):
        # Additive features are not checked for removal; a separate solid keeps its earlier behaviour.
        result = self.call("partdesign.primitive", {"shape": "box", "length": 2, "width": 2, "height": 2, "position": [5, 5, 10]})
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertAlmostEqual(self.shape(self.body).Volume, BOX_VOLUME + 8, places=6)

    def test_partial_cut_still_succeeds(self):
        sketch = self.circle("XY", (10, 10), 2, offset=10)
        result = self.call("partdesign.pocket", {"sketch": sketch, "length": 5})
        self.assertEqual(self.doc.getObject(self.body).Tip.Name, result["name"])
        self.assertAlmostEqual(self.shape(self.body).Volume, BOX_VOLUME - 3.141592653589793 * 4 / 4 * 5, places=4)
