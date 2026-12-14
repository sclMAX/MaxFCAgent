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
