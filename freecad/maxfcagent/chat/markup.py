# SPDX-License-Identifier: LGPL-3.0-only
"""Freehand markup on a capture (S4), without Qt: strokes in image pixels, and the fit of the image in a view.

The editor (markup_editor.py) feeds it mouse positions mapped to image pixels and paints its strokes.
"""

RED = (255, 0, 0)
PEN_WIDTH = 6  # image pixels: still visible once the agent's API scales a large capture down


class Stroke:
    """One press-drag-release: its points in image pixels, oldest first, and its pen."""

    def __init__(self, point, color, width):
        self.points = [point]
        self.color, self.width = color, width


class Markup:
    """The strokes drawn on a ``width`` x ``height`` image; every point lies on one of its pixels."""

    def __init__(self, width, height, color=RED, pen_width=PEN_WIDTH):
        self.width, self.height = width, height
        self.color, self.pen_width = color, pen_width
        self.strokes = []  # in drawing order; a stroke being drawn is already the last one
        self.drawing = False

    @property
    def is_empty(self):
        return not self.strokes

    def begin_stroke(self, x, y):
        self.strokes.append(Stroke(self._clamp(x, y), self.color, self.pen_width))
        self.drawing = True

    def extend_stroke(self, x, y):
        if self.drawing:
            self.strokes[-1].points.append(self._clamp(x, y))

    def end_stroke(self):
        self.drawing = False

    def undo(self):
        """Remove the last stroke. False if there is none."""
        self.drawing = False
        if not self.strokes:
            return False
        self.strokes.pop()
        return True

    def clear(self):
        self.strokes.clear()
        self.drawing = False

    def _clamp(self, x, y):
        return min(max(x, 0), self.width - 1), min(max(y, 0), self.height - 1)


def fit(image_width, image_height, view_width, view_height):
    """``(scale, dx, dy)``: the image scaled to fit the view, keeping its aspect ratio, and centered in it."""
    scale = min(view_width / image_width, view_height / image_height)
    return scale, (view_width - image_width * scale) / 2, (view_height - image_height * scale) / 2


def to_image(view, x, y):
    """The image pixel under view position ``x``, ``y`` for a ``fit`` result ``view``."""
    scale, dx, dy = view
    return (x - dx) / scale, (y - dy) / scale
