"""S4 freehand markup model (freecad/maxfcagent/chat/markup.py): strokes and view mapping, without Qt."""

import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import markup  # noqa: E402


def points(model):
    return [stroke.points for stroke in model.strokes]


class MarkupModelTest(unittest.TestCase):
    def setUp(self):
        self.model = markup.Markup(200, 100)

    def draw(self, *path):
        self.model.begin_stroke(*path[0])
        for point in path[1:]:
            self.model.extend_stroke(*point)
        self.model.end_stroke()

    def test_a_new_markup_is_empty(self):
        self.assertTrue(self.model.is_empty)
        self.assertEqual(self.model.strokes, [])
        self.assertEqual((self.model.width, self.model.height), (200, 100))

    def test_begin_extend_end_makes_one_red_stroke_of_the_pen_width(self):
        self.draw((10, 20), (11.5, 22), (30, 40))
        [stroke] = self.model.strokes
        self.assertEqual(stroke.points, [(10, 20), (11.5, 22), (30, 40)])
        self.assertEqual((stroke.color, stroke.width), ((255, 0, 0), markup.PEN_WIDTH))
        self.assertEqual(markup.RED, (255, 0, 0))
        self.assertFalse(self.model.is_empty)
        self.assertFalse(self.model.drawing)

    def test_the_stroke_shows_while_it_is_drawn(self):
        self.model.begin_stroke(5, 5)
        self.assertTrue(self.model.drawing)
        self.model.extend_stroke(6, 7)
        self.assertEqual(points(self.model), [[(5, 5), (6, 7)]])
        self.assertFalse(self.model.is_empty)

    def test_a_click_is_a_one_point_stroke(self):
        self.draw((50, 50))
        self.assertEqual(points(self.model), [[(50, 50)]])

    def test_points_are_clamped_to_the_image(self):
        self.draw((-5, 300), (250, -1), (199.5, 99.5), (199, 99))
        self.assertEqual(points(self.model), [[(0, 99), (199, 0), (199, 99), (199, 99)]])

    def test_extend_or_end_without_a_stroke_does_nothing(self):
        self.model.extend_stroke(1, 1)
        self.model.end_stroke()
        self.assertTrue(self.model.is_empty)
        self.draw((1, 1), (2, 2))
        self.model.extend_stroke(9, 9)  # after the release
        self.assertEqual(points(self.model), [[(1, 1), (2, 2)]])

    def test_each_press_starts_a_new_stroke(self):
        self.draw((1, 1), (2, 2))
        self.draw((3, 3))
        self.assertEqual(points(self.model), [[(1, 1), (2, 2)], [(3, 3)]])

    def test_undo_removes_the_last_stroke_only(self):
        self.draw((1, 1), (2, 2))
        self.draw((3, 3), (4, 4))
        self.assertTrue(self.model.undo())
        self.assertEqual(points(self.model), [[(1, 1), (2, 2)]])
        self.assertTrue(self.model.undo())
        self.assertTrue(self.model.is_empty)
        self.assertFalse(self.model.undo(), "nothing left to undo")
        self.assertTrue(self.model.is_empty)

    def test_undo_while_drawing_drops_that_stroke_and_ends_it(self):
        self.draw((1, 1))
        self.model.begin_stroke(5, 5)
        self.assertTrue(self.model.undo())
        self.assertFalse(self.model.drawing)
        self.model.extend_stroke(6, 6)
        self.assertEqual(points(self.model), [[(1, 1)]])

    def test_clear_removes_every_stroke(self):
        self.draw((1, 1), (2, 2))
        self.draw((3, 3))
        self.model.clear()
        self.assertTrue(self.model.is_empty)
        self.assertFalse(self.model.drawing)
        self.assertFalse(self.model.undo())


class PenTest(unittest.TestCase):
    """Colors, widths and tools: what each new mark takes from the markup when it starts."""

    def setUp(self):
        self.model = markup.Markup(200, 100)

    def drag(self, *path):
        self.model.press(*path[0])
        for point in path[1:]:
            self.model.move(*point)
        self.model.release()

    def test_four_colors_three_widths_and_red_medium_pen_by_default(self):
        self.assertEqual([name for name, _ in markup.COLORS], ["Red", "Yellow", "Green", "Blue"])
        self.assertEqual(markup.COLORS[0][1], markup.RED)
        self.assertEqual(len({rgb for _, rgb in markup.COLORS}), 4)
        self.assertEqual(markup.WIDTHS, (("Thin", 3), ("Medium", 6), ("Thick", 12)))
        self.assertEqual((self.model.color, self.model.pen_width, self.model.tool), (markup.RED, 6, "pen"))
        self.assertEqual(markup.TOOLS, ("select", "pen", "arrow", "text", "crop"))

    def test_a_new_color_or_width_applies_to_the_next_mark_only(self):
        self.drag((1, 1), (2, 2))
        self.model.color, self.model.pen_width = markup.BLUE, markup.THICK
        self.drag((3, 3))
        self.assertEqual([(s.color, s.width) for s in self.model.strokes],
                         [(markup.RED, 6), (markup.BLUE, 12)])

    def test_the_pen_tool_drags_a_freehand_stroke(self):
        self.drag((10, 20), (11.5, 22), (30, 40))
        self.assertEqual(points(self.model), [[(10, 20), (11.5, 22), (30, 40)]])
        self.assertFalse(self.model.drawing)

    def test_the_arrow_tool_drags_one_straight_arrow_shown_while_dragging(self):
        self.model.tool, self.model.color, self.model.pen_width = "arrow", markup.GREEN, markup.THIN
        self.model.press(10, 20)
        self.model.move(50, 50)
        [arrow] = self.model.items
        self.assertEqual((arrow.start, arrow.end), ((10, 20), (50, 50)), "the preview follows the pointer")
        self.assertTrue(self.model.drawing)
        self.model.move(90, 20)
        self.model.release()
        self.assertEqual(self.model.items, [arrow])
        self.assertEqual((arrow.start, arrow.end, arrow.color, arrow.width), ((10, 20), (90, 20), markup.GREEN, 3))
        self.assertFalse(self.model.drawing)
        self.assertFalse(self.model.is_empty)

    def test_an_arrow_click_without_a_drag_makes_no_arrow(self):
        self.model.tool = "arrow"
        self.drag((10, 20))
        self.drag((10, 20), (40, 40), (10, 20))
        self.assertTrue(self.model.is_empty)

    def test_an_arrow_without_length_has_no_head(self):
        self.model.tool = "arrow"
        self.model.press(10, 20)
        self.assertIsNone(self.model.items[-1].head(), "right after the press")
        self.model.move(40, 40)
        self.assertIsNotNone(self.model.items[-1].head())
        self.model.move(10, 20)
        self.assertIsNone(self.model.items[-1].head(), "dragged back to its start")

    def test_arrows_are_clamped_to_the_image(self):
        self.model.tool = "arrow"
        self.drag((-5, 300), (250, -1))
        [arrow] = self.model.items
        self.assertEqual((arrow.start, arrow.end), ((0, 99), (199, 0)))

    def test_the_arrowhead_is_at_the_release_end_and_sized_from_the_width(self):
        self.model.tool = "arrow"
        for width, size in ((markup.THIN, 20), (markup.MEDIUM, 32), (markup.THICK, 56)):
            self.model.pen_width = width
            self.drag((10, 50), (150, 50))
            self.assertEqual(self.model.items[-1].head(), ((150 - size, 50 + size / 2), (150, 50),
                                                           (150 - size, 50 - size / 2)))
        self.drag((100, 10), (100, 90))  # pointing down
        self.assertEqual(self.model.items[-1].head(), ((72, 34), (100, 90), (128, 34)))

    def test_the_text_tool_has_no_drag_and_add_text_writes_at_the_point(self):
        self.model.tool = "text"
        self.drag((10, 10), (50, 50))
        self.assertTrue(self.model.is_empty)
        self.model.color, self.model.pen_width = markup.YELLOW, markup.THICK
        self.assertTrue(self.model.add_text(250, 40, "agujero"))
        [text] = self.model.items
        self.assertEqual((text.anchor, text.text, text.color, text.size), ((199, 40), "agujero", markup.YELLOW, 60))
        self.assertEqual([markup.text_size(w) for _, w in markup.WIDTHS], [24, 36, 60])

    def test_blank_text_adds_nothing(self):
        self.assertFalse(self.model.add_text(10, 10, ""))
        self.assertFalse(self.model.add_text(10, 10, "   "))
        self.assertTrue(self.model.is_empty)


class CropTest(unittest.TestCase):
    def setUp(self):
        self.model = markup.Markup(200, 100)
        self.model.tool = "crop"

    def drag(self, *path):
        self.model.press(*path[0])
        for point in path[1:]:
            self.model.move(*point)
        self.model.release()

    def test_the_whole_image_is_the_region_until_a_crop(self):
        self.assertEqual(self.model.region, (0, 0, 200, 100))

    def test_a_dragged_rectangle_becomes_the_region_in_whole_pixels(self):
        self.model.press(120.4, 80.6)
        self.model.move(20, 10)
        self.assertEqual(self.model.crop_drag, ((120.4, 80.6), (20, 10)), "the rectangle shows while dragging")
        self.assertEqual(self.model.region, (0, 0, 200, 100), "not cropped before the release")
        self.model.move(19.6, 10.2)
        self.model.release()
        self.assertEqual(self.model.region, (20, 10, 100, 71))
        self.assertIsNone(self.model.crop_drag)
        self.assertFalse(self.model.drawing)

    def test_a_crop_is_clamped_to_the_image(self):
        self.drag((-50, -50), (100, 300))
        self.assertEqual(self.model.region, (0, 0, 100, 100))

    def test_a_crop_smaller_than_min_crop_is_ignored(self):
        self.assertEqual(markup.MIN_CROP, 8)
        self.drag((10, 10))
        self.drag((10, 10), (17, 100))
        self.drag((10, 10), (100, 17))
        self.assertTrue(self.model.is_empty)
        self.assertEqual(self.model.region, (0, 0, 200, 100))
        self.drag((10, 10), (18, 18))
        self.assertEqual(self.model.region, (10, 10, 8, 8))

    def test_after_a_crop_marks_and_a_new_crop_stay_inside_it(self):
        self.drag((50, 20), (150, 80))
        self.model.tool = "pen"
        self.drag((0, 0), (199, 99))
        self.assertEqual(points(self.model), [[(50, 20), (149, 79)]])
        self.assertTrue(self.model.add_text(0, 99, "x"))
        self.assertEqual(self.model.items[-1].anchor, (50, 79))
        self.model.tool = "crop"
        self.drag((0, 0), (100, 50))
        self.assertEqual(self.model.region, (50, 20, 50, 30))

    def test_a_crop_alone_can_be_attached_and_clear_removes_it(self):
        self.drag((50, 20), (150, 80))
        self.assertFalse(self.model.is_empty, "a cropped capture is attachable without marks")
        self.model.clear()
        self.assertTrue(self.model.is_empty)
        self.assertEqual(self.model.region, (0, 0, 200, 100))

    def test_one_undo_history_for_strokes_arrows_texts_and_crops(self):
        self.model.tool = "pen"
        self.drag((1, 1), (2, 2))
        self.model.add_text(5, 5, "a")
        self.model.tool = "crop"
        self.drag((0, 0), (100, 50))
        self.model.tool = "arrow"
        self.drag((10, 10), (20, 20))
        self.assertEqual([type(item).__name__ for item in self.model.items], ["Stroke", "Text", "Crop", "Arrow"])
        self.assertTrue(self.model.undo())
        self.assertEqual(self.model.region, (0, 0, 100, 50))
        self.assertTrue(self.model.undo())
        self.assertEqual(self.model.region, (0, 0, 200, 100), "undo removes the crop")
        self.assertTrue(self.model.undo())
        self.assertEqual(points(self.model), [[(1, 1), (2, 2)]])
        self.assertTrue(self.model.undo())
        self.assertFalse(self.model.undo())

    def test_undo_during_a_crop_drag_drops_the_drag(self):
        self.model.press(10, 10)
        self.model.move(90, 90)
        self.assertFalse(self.model.undo())
        self.model.release()
        self.assertIsNone(self.model.crop_drag)
        self.assertTrue(self.model.is_empty)

    def test_view_positions_map_through_the_crop(self):
        self.drag((100, 50), (200, 100))  # a 100x50 region at (100, 50)
        view = self.model.fit(400, 400)
        self.assertEqual(view, (4.0, 0.0, 100.0))
        self.assertEqual(self.model.to_image(view, 0, 100), (100.0, 50.0))
        self.assertEqual(self.model.to_image(view, 400, 300), (200.0, 100.0))


class SelectTest(unittest.TestCase):
    """The Select tool: a press picks the topmost stroke, arrow or text under it, a drag moves it."""

    def setUp(self):
        self.model = markup.Markup(200, 100)

    def drag(self, *path):
        self.model.press(*path[0])
        for point in path[1:]:
            self.model.move(*point)
        self.model.release()

    def draw(self, tool, *path):
        self.model.tool = tool
        self.drag(*path)
        self.model.tool = "select"
        return self.model.items[-1]

    def test_a_press_selects_a_stroke_within_half_its_width_plus_the_slop(self):
        self.assertEqual(markup.HIT_SLOP, 4)
        stroke = self.draw("pen", (20, 50), (100, 50))  # medium: 3 + 4 = 7 px around its segments
        self.drag((60, 57))
        self.assertIs(self.model.selected, stroke)
        self.drag((60, 58))
        self.assertIsNone(self.model.selected)
        self.drag((107, 50))  # beyond the end, on the segment's line
        self.assertIs(self.model.selected, stroke)
        self.drag((108, 50))
        self.assertIsNone(self.model.selected)

    def test_a_press_on_a_dot_selects_it(self):
        dot = self.draw("pen", (50, 50))
        self.drag((54, 54))
        self.assertIs(self.model.selected, dot)

    def test_a_press_selects_an_arrow_near_its_shaft(self):
        arrow = self.draw("arrow", (20, 20), (20, 80))
        self.drag((27, 40))
        self.assertIs(self.model.selected, arrow)
        self.drag((28, 40))
        self.assertIsNone(self.model.selected)

    def test_a_press_selects_a_text_inside_its_approximate_box(self):
        self.model.add_text(10, 10, "abcd")  # medium: 36 px high, 0.6 * 36 px per character: 86.4 px wide
        [text] = self.model.items
        self.assertEqual(text.box(), (10, 10, 86.4, 36))
        self.model.tool = "select"
        self.drag((96, 46))
        self.assertIs(self.model.selected, text)
        self.drag((97, 30))
        self.assertIsNone(self.model.selected)

    def test_the_topmost_item_under_the_press_is_selected(self):
        self.draw("pen", (20, 50), (100, 50))
        arrow = self.draw("arrow", (60, 20), (60, 80))
        self.drag((60, 50))
        self.assertIs(self.model.selected, arrow)

    def test_a_press_on_empty_space_deselects(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.drag((60, 50))
        self.assertIs(self.model.selected, stroke)
        self.drag((60, 90))
        self.assertIsNone(self.model.selected)

    def test_crops_are_not_selectable(self):
        self.draw("crop", (10, 10), (150, 90))
        self.drag((10, 10))
        self.assertIsNone(self.model.selected)
        self.assertEqual(len(self.model.items), 1)

    def test_dragging_moves_the_selected_item_keeping_its_color_and_width(self):
        self.model.color, self.model.pen_width = markup.BLUE, markup.THICK
        stroke = self.draw("pen", (20, 50), (100, 50))
        arrow = self.draw("arrow", (20, 20), (60, 20))
        self.model.add_text(120, 60, "x")
        text = self.model.items[-1]
        self.model.color, self.model.pen_width = markup.RED, markup.THIN
        self.drag((60, 50), (65, 52), (70, 60))
        self.drag((40, 20), (50, 30))
        self.drag((125, 70), (120, 75))
        self.assertEqual(stroke.points, [(30, 60), (110, 60)])
        self.assertEqual((arrow.start, arrow.end), ((30, 30), (70, 30)))
        self.assertEqual(text.anchor, (115, 65))
        self.assertEqual([(item.color, getattr(item, "width", None)) for item in (stroke, arrow)],
                         [(markup.BLUE, 12)] * 2)
        self.assertEqual(text.color, markup.BLUE)
        self.assertIs(self.model.selected, text, "the selection stays after the release")
        self.assertFalse(self.model.drawing)

    def test_a_move_is_clamped_to_keep_the_item_in_the_region(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.drag((60, 50), (300, -80))
        self.assertEqual(stroke.points, [(119, 0), (199, 0)])
        self.draw("crop", (50, 0), (150, 100))  # cuts the stroke: it may move back in, not further out
        self.drag((120, 0), (140, 10))
        self.assertEqual(stroke.points, [(119, 10), (199, 10)])
        self.drag((120, 10), (100, 30))
        self.assertEqual(stroke.points, [(99, 30), (179, 30)])

    def test_undo_puts_a_moved_item_back_in_one_step(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.drag((60, 50), (65, 55), (70, 60))
        self.assertTrue(self.model.undo())
        self.assertEqual(self.model.items, [stroke])
        self.assertEqual(stroke.points, [(20, 50), (100, 50)])
        self.assertTrue(self.model.undo())
        self.assertTrue(self.model.is_empty)

    def test_a_click_without_a_move_adds_no_undo_step(self):
        self.draw("pen", (20, 50), (100, 50))
        self.drag((60, 50))
        self.drag((60, 50), (80, 70), (60, 50))
        self.assertEqual(len(self.model.items), 1)

    def test_the_selection_ends_on_clear_undo_and_a_tool_switch(self):
        self.draw("pen", (20, 50), (100, 50))
        self.draw("pen", (20, 80), (100, 80))
        for end in (self.model.undo, lambda: setattr(self.model, "tool", "pen"), self.model.clear):
            self.model.tool = "select"
            self.drag((60, 50))
            self.assertIsNotNone(self.model.selected)
            end()
            self.assertIsNone(self.model.selected)

    def test_delete_removes_the_selected_item_in_one_step_and_undo_puts_it_back_in_its_place(self):
        first = self.draw("pen", (20, 50), (100, 50))
        arrow = self.draw("arrow", (20, 20), (20, 80))
        last = self.draw("pen", (120, 50), (180, 50))
        self.drag((20, 40))
        self.assertIs(self.model.selected, arrow)
        self.assertTrue(self.model.delete())
        self.assertEqual(self.model.strokes, [first, last])
        self.assertNotIn(arrow, self.model.items)
        self.assertIsNone(self.model.selected, "nothing is selected after a delete")
        self.drag((20, 40))
        self.assertIsNone(self.model.selected, "a deleted item cannot be picked")
        self.assertTrue(self.model.undo())
        self.assertEqual(self.model.items, [first, arrow, last], "back between the two strokes")
        self.assertTrue(self.model.undo())
        self.assertEqual(self.model.items, [first, arrow])

    def test_only_a_visible_mark_or_a_crop_can_be_attached(self):
        self.assertFalse(self.model.can_attach)
        for tool, path in (("pen", [(20, 50), (100, 50)]), ("arrow", [(20, 20), (20, 80)])):
            self.draw(tool, *path)
            self.assertTrue(self.model.can_attach)
            self.drag(path[0])
            self.model.delete()
            self.assertFalse(self.model.can_attach, "everything deleted: nothing to attach")
            self.assertFalse(self.model.is_empty, "the delete can still be undone or cleared")
        self.model.add_text(10, 10, "a")
        self.assertTrue(self.model.can_attach)
        self.model.clear()
        self.draw("crop", (10, 10), (100, 90))
        self.assertTrue(self.model.can_attach, "a crop alone")

    def test_delete_during_a_drag_leaves_no_empty_move(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.model.press(60, 50)
        self.model.move(70, 60)
        self.model.move(60, 50)  # back where it was: a move of 0, 0
        self.assertTrue(self.model.delete())
        self.assertFalse(self.model.drawing)
        self.assertTrue(self.model.undo())
        self.assertEqual(self.model.items, [stroke])
        self.assertTrue(self.model.undo())
        self.assertTrue(self.model.is_empty)

    def test_delete_without_a_selection_does_nothing(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.assertFalse(self.model.delete())
        self.assertEqual(self.model.items, [stroke])
        self.assertTrue(self.model.undo())
        self.assertTrue(self.model.is_empty)

    def test_a_color_or_width_chosen_with_a_selection_restyles_it_in_one_undo_step_each(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.model.choose(color=markup.GREEN)  # no selection: the next mark only
        self.assertEqual((stroke.color, len(self.model.items), self.model.color), (markup.RED, 1, markup.GREEN))
        self.drag((60, 50))
        self.model.choose(color=markup.BLUE)
        self.model.choose(pen_width=markup.THICK)
        self.assertEqual((stroke.color, stroke.width), (markup.BLUE, 12))
        self.assertEqual((self.model.color, self.model.pen_width), (markup.BLUE, 12), "current for the next marks")
        self.assertIs(self.model.selected, stroke, "the selection survives a restyle")
        self.assertTrue(self.model.undo())
        self.assertEqual((stroke.color, stroke.width), (markup.BLUE, 6))
        self.assertTrue(self.model.undo())
        self.assertEqual((stroke.color, stroke.width), (markup.RED, 6))
        self.assertEqual(self.model.items, [stroke])

    def test_choosing_the_value_the_selected_item_has_adds_no_step(self):
        stroke = self.draw("pen", (20, 50), (100, 50))
        self.drag((60, 50))
        self.model.choose(color=markup.RED)
        self.model.choose(pen_width=markup.MEDIUM)
        self.assertEqual(self.model.items, [stroke])

    def test_a_width_chosen_for_a_selected_text_sets_its_size(self):
        self.model.add_text(10, 10, "ab")
        [text] = self.model.items
        self.model.tool = "select"
        self.drag((15, 15))
        for width, size in ((markup.THIN, 24), (markup.THICK, 60)):
            self.model.choose(pen_width=width)
            self.assertEqual(text.size, size)
        self.assertTrue(self.model.undo())
        self.assertEqual(text.size, 24)

    def test_selecting_an_item_makes_its_color_and_width_current(self):
        self.model.color, self.model.pen_width = markup.YELLOW, markup.THIN
        self.draw("arrow", (20, 20), (20, 80))
        self.model.color, self.model.pen_width = markup.BLUE, markup.THICK
        self.model.add_text(100, 10, "ab")
        self.model.color, self.model.pen_width = markup.RED, markup.MEDIUM
        self.drag((20, 40))
        self.assertEqual((self.model.color, self.model.pen_width), (markup.YELLOW, 3))
        self.drag((105, 15))
        self.assertEqual((self.model.color, self.model.pen_width), (markup.BLUE, 12), "a text's width from its size")

    def test_the_selection_box_surrounds_the_selected_item(self):
        self.assertIsNone(self.model.selection_box)
        self.draw("pen", (20, 50), (100, 40))
        self.drag((60, 45))
        self.assertEqual(self.model.selection_box, (17, 37, 86, 16), "its points, padded by half its width")
        self.model.add_text(10, 10, "ab")
        self.drag((15, 15))
        self.assertEqual(self.model.selection_box, (10, 10, 43.2, 36))


class FitTest(unittest.TestCase):
    def test_a_wide_view_letterboxes_left_and_right(self):
        view = markup.fit(200, 100, 400, 100)
        self.assertEqual(view, (1.0, 100.0, 0.0))
        self.assertEqual(markup.to_image(view, 100, 0), (0.0, 0.0))
        self.assertEqual(markup.to_image(view, 300, 100), (200.0, 100.0))

    def test_a_tall_view_letterboxes_top_and_bottom_and_scales_down(self):
        view = markup.fit(1000, 500, 200, 300)
        self.assertEqual(view, (0.2, 0.0, 100.0))
        self.assertEqual(markup.to_image(view, 100, 150), (500.0, 250.0))
        self.assertEqual(markup.to_image(view, 0, 100), (0.0, 0.0))

    def test_a_small_image_is_scaled_up(self):
        view = markup.fit(100, 50, 400, 200)
        self.assertEqual(view, (4.0, 0.0, 0.0))
        self.assertEqual(markup.to_image(view, 40, 20), (10.0, 5.0))


if __name__ == "__main__":
    unittest.main()
