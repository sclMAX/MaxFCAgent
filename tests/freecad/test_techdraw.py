# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.* tools, driven through the public registry API."""

from _support import DocTestCase


class TechDrawPageTest(DocTestCase):
    def test_default_page_is_iso_a4_landscape(self):
        result = self.call("techdraw.page", {})
        page = self.doc.getObject(result["name"])
        self.assertTrue(page.isDerivedFrom("TechDraw::DrawPage"))
        self.assertEqual(result["template"], "ISO/A4_Landscape_ISO5457_minimal.svg")
        self.assertEqual((result["width"], result["height"]), (297, 210))
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertIn("title", result["fields"])

    def test_size_standard_and_orientation_pick_the_template(self):
        a3 = self.call("techdraw.page", {"size": "A3"})
        self.assertEqual(a3["template"], "ISO/A3_Landscape_ISO5457_minimal.svg")
        self.assertEqual((a3["width"], a3["height"]), (420, 297))
        a4 = self.call("techdraw.page", {"orientation": "portrait"})
        self.assertEqual(a4["template"], "ISO/A4_Portrait_ISO5457_minimal.svg")
        self.assertEqual((a4["width"], a4["height"]), (210, 297))
        ansi = self.call("techdraw.page", {"standard": "asme", "size": "ANSIB"})
        self.assertEqual(ansi["template"], "ASME/ANSIB_Landscape.svg")

    def test_fields_fill_the_title_block(self):
        result = self.call("techdraw.page", {"fields": {"title": "Plate", "creator": "Max"}})
        template = self.doc.getObject(result["name"]).Template
        self.assertEqual(template.EditableTexts["title"], "Plate")
        self.assertEqual(result["fields"]["creator"], "Max")

    def test_unknown_size_lists_the_sizes_and_changes_nothing(self):
        before = self.snapshot()
        portrait = self.call_error("techdraw.page", {"size": "A3", "orientation": "portrait"})
        self.assertEqual(portrait.details["options"], ["A4"])  # FreeCAD ships ISO portrait in A4 only
        err = self.call_error("techdraw.page", {"size": "A7"})
        self.assertEqual(err.code, "invalid_params")
        self.assertEqual(err.details["path"], "params.size")
        self.assertIn("A3", err.details["options"])
        self.assertNotIn("ANSIB", err.details["options"])
        self.assertEqual(self.snapshot(), before)

    def test_unknown_field_lists_the_fields_and_changes_nothing(self):
        before = self.snapshot()
        err = self.call_error("techdraw.page", {"fields": {"titel": "Plate"}})
        self.assertEqual(err.code, "invalid_params")
        self.assertEqual(err.details["path"], "params.fields.titel")
        self.assertIn("title", err.details["options"])
        self.assertEqual(self.snapshot(), before)


class TechDrawViewTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.make_plate()[0]
        self.page = self.call("techdraw.page", {})["name"]

    def test_front_view_with_scale_and_position(self):
        result = self.call(
            "techdraw.view", {"page": self.page, "objects": [self.body], "direction": "front", "scale": 2, "x": 100, "y": 80}
        )
        view = self.doc.getObject(result["name"])
        self.assertIn(view, self.doc.getObject(self.page).Views)
        self.assertEqual([o.Name for o in view.Source], [self.body])
        self.assertVectorAlmostEqual(list(view.Direction), [0, -1, 0])
        self.assertEqual((view.Scale, view.X.Value, view.Y.Value), (2, 100, 80))
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(result["verification"]["invalid_objects"], [])

    def test_default_view_is_front_at_the_page_centre(self):
        result = self.call("techdraw.view", {"page": self.page, "objects": [self.body]})
        view = self.doc.getObject(result["name"])
        self.assertVectorAlmostEqual(list(view.Direction), [0, -1, 0])
        self.assertEqual((result["x"], result["y"]), (148.5, 105))

    def test_direction_as_a_vector(self):
        result = self.call("techdraw.view", {"page": self.page, "objects": [self.body], "direction": [0, 0, 1]})
        self.assertVectorAlmostEqual(list(self.doc.getObject(result["name"]).Direction), [0, 0, 1])

    def test_side_views_keep_z_up(self):
        # XDirection is the view's horizontal axis; it must not stay (1, 0, 0) along a left or right Direction.
        for direction, x_axis in (("right", [0, 1, 0]), ("left", [0, -1, 0]), ("front", [1, 0, 0]), ("top", [1, 0, 0])):
            with self.subTest(direction=direction):
                result = self.call("techdraw.view", {"page": self.page, "objects": [self.body], "direction": direction})
                self.assertVectorAlmostEqual(list(self.doc.getObject(result["name"]).XDirection), x_axis)

    def test_projection_group_from_the_right_keeps_z_up(self):
        group = self.call("techdraw.projection_group", {"page": self.page, "objects": [self.body], "direction": "right"})
        self.assertVectorAlmostEqual(list(self.doc.getObject(group["name"]).Anchor.XDirection), [0, 1, 0])

    def test_unknown_direction_lists_the_directions(self):
        err = self.call_error("techdraw.view", {"page": self.page, "objects": [self.body], "direction": "up"})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.direction"))
        self.assertIn("top", err.details["options"])

    def test_zero_direction_is_refused(self):
        before = self.snapshot()
        err = self.call_error("techdraw.view", {"page": self.page, "objects": [self.body], "direction": [0, 0, 0]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.direction"))
        self.assertEqual(self.snapshot(), before)

    def test_page_must_be_a_page(self):
        err = self.call_error("techdraw.view", {"page": self.body, "objects": [self.body]})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.page"))
        self.assertEqual(err.details["options"], [self.page])

    def test_objects_must_have_a_shape(self):
        before = self.snapshot()
        err = self.call_error("techdraw.view", {"page": self.page, "objects": [self.page]})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.objects[0]"))
        self.assertEqual(self.snapshot(), before)


class TechDrawProjectionGroupTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.make_plate()[0]
        self.page = self.call("techdraw.page", {})["name"]

    def test_default_group_is_front_top_right(self):
        result = self.call(
            "techdraw.projection_group", {"page": self.page, "objects": [self.body], "projection_type": "third_angle"}
        )
        group = self.doc.getObject(result["name"])
        self.assertEqual(group.ProjectionType, "Third angle")
        self.assertEqual([v["projection"] for v in result["views"]], ["Front", "Top", "Right"])
        self.assertEqual([self.doc.getObject(v["name"]).Type for v in result["views"]], ["Front", "Top", "Right"])
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(result["verification"]["invalid_objects"], [])

    def test_chosen_projections_and_first_angle(self):
        result = self.call(
            "techdraw.projection_group",
            {"page": self.page, "objects": [self.body], "projections": ["Front", "Left"], "projection_type": "first_angle"},
        )
        self.assertEqual(self.doc.getObject(result["name"]).ProjectionType, "First angle")
        self.assertEqual([v["projection"] for v in result["views"]], ["Front", "Left"])

    def test_front_is_required(self):
        before = self.snapshot()
        err = self.call_error("techdraw.projection_group", {"page": self.page, "objects": [self.body], "projections": ["Top"]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.projections"))
        self.assertEqual(self.snapshot(), before)
