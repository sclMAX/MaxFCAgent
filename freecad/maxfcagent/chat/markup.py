# SPDX-License-Identifier: LGPL-3.0-only
"""Markup on a capture (S4), without Qt: strokes, arrows, texts and crops in image pixels, in one undo history,
and the fit of the shown region (the crop, or the whole image) in a view.

The editor (markup_editor.py) feeds it mouse positions mapped to image pixels and paints its items.
"""

import math

RED, YELLOW, GREEN, BLUE = (255, 0, 0), (255, 204, 0), (0, 170, 60), (0, 110, 255)
COLORS = (("Red", RED), ("Yellow", YELLOW), ("Green", GREEN), ("Blue", BLUE))
THIN, MEDIUM, THICK = 3, 6, 12  # image pixels: still visible once the agent's API scales a large capture down
PEN_WIDTH = MEDIUM
WIDTHS = (("Thin", THIN), ("Medium", MEDIUM), ("Thick", THICK))
TOOLS = ("pen", "arrow", "text", "crop")
MIN_CROP = 8  # image pixels: a smaller rectangle is a slipped click, not a crop


def text_size(width):
    """The font size, in image pixels, of a text written with pen ``width``: 24, 36 and 60 for the WIDTHS."""
    return 12 + 4 * width


class Stroke:
    """One press-drag-release: its points in image pixels, oldest first, and its pen."""

    def __init__(self, point, color, width):
        self.points = [point]
        self.color, self.width = color, width


class Arrow:
    """A straight arrow from ``start`` to ``end`` (the pointed end), in image pixels."""

    def __init__(self, point, color, width):
        self.start = self.end = point
        self.color, self.width = color, width

    def head(self):
        """``(left, tip, right)``: the arrowhead triangle at ``end``, as long and as wide as 4 * width + 8."""
        (x0, y0), (x1, y1) = self.start, self.end
        length = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        size = 4 * self.width + 8
        bx, by, half = x1 - ux * size, y1 - uy * size, size / 2
        return (bx - uy * half, by + ux * half), (x1, y1), (bx + uy * half, by - ux * half)


class Text:
    """One line of text whose top-left corner is ``anchor``, ``size`` image pixels high."""

    def __init__(self, anchor, text, color, size):
        self.anchor, self.text, self.color, self.size = anchor, text, color, size


class Crop:
    """From here on, only ``rect`` = ``(x, y, width, height)`` of the image is shown and attached."""

    def __init__(self, rect):
        self.rect = rect


class Markup:
    """The items drawn on a ``width`` x ``height`` image, in drawing order (one undo history).

    Every point lies on a pixel of the region shown when it was drawn. New items take the current
    ``color`` and ``pen_width``; ``tool`` says what a press-drag-release makes."""

    def __init__(self, width, height, color=RED, pen_width=PEN_WIDTH):
        self.width, self.height = width, height
        self.color, self.pen_width = color, pen_width
        self.tool = "pen"
        self.items = []  # in drawing order; a stroke or arrow being drawn is already the last one
        self.crop_drag = None  # (corner, corner) of the crop rectangle being dragged
        self._drag = None  # the tool of the press-drag-release in progress

    @property
    def drawing(self):
        return self._drag is not None

    @property
    def strokes(self):
        return [item for item in self.items if isinstance(item, Stroke)]

    @property
    def is_empty(self):
        """Nothing to undo, nothing to attach: a crop alone is attachable."""
        return not self.items

    @property
    def region(self):
        """``(x, y, width, height)`` shown and attached: the last crop, or the whole image."""
        for item in reversed(self.items):
            if isinstance(item, Crop):
                return item.rect
        return 0, 0, self.width, self.height

    def begin_stroke(self, x, y):
        self.items.append(Stroke(self.clamp(x, y), self.color, self.pen_width))
        self._drag = "pen"

    def extend_stroke(self, x, y):
        if self._drag == "pen":
            self.items[-1].points.append(self.clamp(x, y))

    def end_stroke(self):
        if self._drag == "pen":
            self._drag = None

    def press(self, x, y):
        """Start a drag with the current tool. The text tool has none: the editor asks for the text."""
        if self.tool == "pen":
            self.begin_stroke(x, y)
        elif self.tool == "arrow":
            self.items.append(Arrow(self.clamp(x, y), self.color, self.pen_width))
            self._drag = "arrow"
        elif self.tool == "crop":
            corner = self._clamp_edge(x, y)
            self.crop_drag, self._drag = (corner, corner), "crop"

    def move(self, x, y):
        if self._drag == "pen":
            self.extend_stroke(x, y)
        elif self._drag == "arrow":
            self.items[-1].end = self.clamp(x, y)
        elif self._drag == "crop":
            self.crop_drag = (self.crop_drag[0], self._clamp_edge(x, y))

    def release(self):
        """End the drag: an arrow without length is dropped, a crop rectangle becomes the region."""
        drag, self._drag = self._drag, None
        if drag == "arrow" and self.items[-1].start == self.items[-1].end:
            self.items.pop()
        elif drag == "crop":
            (x0, y0), (x1, y1) = self.crop_drag
            self.crop_drag = None
            left, right = sorted((round(x0), round(x1)))
            top, bottom = sorted((round(y0), round(y1)))
            if right - left >= MIN_CROP and bottom - top >= MIN_CROP:
                self.items.append(Crop((left, top, right - left, bottom - top)))

    def add_text(self, x, y, text):
        """Write ``text`` with its top-left corner at ``x``, ``y``. False, and nothing added, if it is blank."""
        if not text.strip():
            return False
        self.items.append(Text(self.clamp(x, y), text, self.color, text_size(self.pen_width)))
        return True

    def undo(self):
        """Remove the last item (and end any drag). False if there is none."""
        self._drag, self.crop_drag = None, None
        if not self.items:
            return False
        self.items.pop()
        return True

    def clear(self):
        self.items.clear()
        self._drag, self.crop_drag = None, None

    def fit(self, view_width, view_height):
        """``fit`` of the region in the view."""
        _, _, width, height = self.region
        return fit(width, height, view_width, view_height)

    def to_image(self, view, x, y):
        """The image pixel under view position ``x``, ``y`` for a ``Markup.fit`` result ``view``."""
        rx, ry, _, _ = self.region
        ix, iy = to_image(view, x, y)
        return ix + rx, iy + ry

    def clamp(self, x, y):
        """``x``, ``y`` moved onto the nearest pixel of the region."""
        rx, ry, rw, rh = self.region
        return min(max(x, rx), rx + rw - 1), min(max(y, ry), ry + rh - 1)

    def _clamp_edge(self, x, y):
        rx, ry, rw, rh = self.region
        return min(max(x, rx), rx + rw), min(max(y, ry), ry + rh)


def fit(image_width, image_height, view_width, view_height):
    """``(scale, dx, dy)``: the image scaled to fit the view, keeping its aspect ratio, and centered in it."""
    scale = min(view_width / image_width, view_height / image_height)
    return scale, (view_width - image_width * scale) / 2, (view_height - image_height * scale) / 2


def to_image(view, x, y):
    """The image pixel under view position ``x``, ``y`` for a ``fit`` result ``view``."""
    scale, dx, dy = view
    return (x - dx) / scale, (y - dy) / scale
