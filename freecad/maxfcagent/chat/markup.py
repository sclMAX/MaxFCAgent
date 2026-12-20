# SPDX-License-Identifier: LGPL-3.0-only
"""Markup on a capture (S4), without Qt: strokes, arrows, texts, crops, moves, deletes and restyles in image
pixels, in one undo history, the selection of the Select tool, and the fit of the shown region (the crop, or the
whole image) in a view.

The editor (markup_editor.py) feeds it mouse positions mapped to image pixels and paints its items.
"""

import math

from ..i18n import translate

RED, YELLOW, GREEN, BLUE = (255, 0, 0), (255, 204, 0), (0, 170, 60), (0, 110, 255)
COLORS = ((translate("MaxFCAgent", "Red"), RED), (translate("MaxFCAgent", "Yellow"), YELLOW),
          (translate("MaxFCAgent", "Green"), GREEN), (translate("MaxFCAgent", "Blue"), BLUE))
THIN, MEDIUM, THICK = 3, 6, 12  # image pixels: still visible once the agent's API scales a large capture down
PEN_WIDTH = MEDIUM
WIDTHS = ((translate("MaxFCAgent", "Thin"), THIN), (translate("MaxFCAgent", "Medium"), MEDIUM),
          (translate("MaxFCAgent", "Thick"), THICK))
TOOLS = ("select", "pen", "arrow", "text", "crop")
MIN_CROP = 8  # image pixels: a smaller rectangle is a slipped click, not a crop
HIT_SLOP = 4  # image pixels beyond half its width where a press still picks a stroke or an arrow


def text_size(width):
    """The font size, in image pixels, of a text written with pen ``width``: 24, 36 and 60 for the WIDTHS."""
    return 12 + 4 * width


class Stroke:
    """One press-drag-release: its points in image pixels, oldest first, and its pen."""

    def __init__(self, point, color, width):
        self.points = [point]
        self.color, self.width = color, width

    def hit(self, x, y):
        """True if ``x``, ``y`` is within half the width plus HIT_SLOP of a segment (or of a dot)."""
        reach = self.width / 2 + HIT_SLOP
        pairs = zip(self.points, self.points[1:]) if len(self.points) > 1 else [(self.points[0],) * 2]
        return any(_distance((x, y), a, b) <= reach for a, b in pairs)


class Arrow:
    """A straight arrow from ``start`` to ``end`` (the pointed end), in image pixels."""

    def __init__(self, point, color, width):
        self.start = self.end = point
        self.color, self.width = color, width

    def head(self):
        """``(left, tip, right)``: the arrowhead triangle at ``end``, as long and as wide as 4 * width + 8.
        None while the arrow has no length (right after the press, or dragged back to its start)."""
        (x0, y0), (x1, y1) = self.start, self.end
        length = math.hypot(x1 - x0, y1 - y0)
        if not length:
            return None
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        size = 4 * self.width + 8
        bx, by, half = x1 - ux * size, y1 - uy * size, size / 2
        return (bx - uy * half, by + ux * half), (x1, y1), (bx + uy * half, by - ux * half)

    def hit(self, x, y):
        """True if ``x``, ``y`` is within half the width plus HIT_SLOP of the line from ``start`` to ``end``."""
        return _distance((x, y), self.start, self.end) <= self.width / 2 + HIT_SLOP


class Text:
    """One line of text whose top-left corner is ``anchor``, ``size`` image pixels high."""

    def __init__(self, anchor, text, color, size):
        self.anchor, self.text, self.color, self.size = anchor, text, color, size

    def box(self):
        """``(x, y, width, height)``, approximately: ``size`` high and 0.6 * ``size`` wide per character
        (the model has no font metrics; a bold sans-serif character is about that wide)."""
        x, y = self.anchor
        return x, y, len(self.text) * self.size * 3 / 5, self.size

    def hit(self, x, y):
        bx, by, width, height = self.box()
        return bx <= x <= bx + width and by <= y <= by + height


class Crop:
    """From here on, only ``rect`` = ``(x, y, width, height)`` of the image is shown and attached."""

    def __init__(self, rect):
        self.rect = rect


class Move:
    """``item`` moved by ``dx``, ``dy`` image pixels with the Select tool: undoing it moves the item back."""

    def __init__(self, item):
        self.item, self.dx, self.dy = item, 0, 0


class Delete:
    """``item`` deleted from ``index`` of the items: undoing it puts the item back there, in its drawing order."""

    def __init__(self, item, index):
        self.item, self.index = item, index


class Restyle:
    """``item``'s color and width before a change of either: undoing it restores them."""

    def __init__(self, item):
        self.item, self.style = item, _style(item)


def _style(item):
    """``(color, width)`` of a stroke, an arrow or a text (whose width is the one its size comes from)."""
    return item.color, (item.size - 12) // 4 if isinstance(item, Text) else item.width


def _set_style(item, color, width):
    item.color = color
    if isinstance(item, Text):
        item.size = text_size(width)
    else:
        item.width = width


def _points(item):
    """The points that place a stroke, an arrow or a text; each stays on a pixel of the region."""
    if isinstance(item, Stroke):
        return item.points
    if isinstance(item, Arrow):
        return [item.start, item.end]
    return [item.anchor]


def _translate(item, dx, dy):
    if isinstance(item, Stroke):
        item.points = [(x + dx, y + dy) for x, y in item.points]
    elif isinstance(item, Arrow):
        (x0, y0), (x1, y1) = item.start, item.end
        item.start, item.end = (x0 + dx, y0 + dy), (x1 + dx, y1 + dy)
    else:
        x, y = item.anchor
        item.anchor = x + dx, y + dy


def _distance(point, a, b):
    """The distance from ``point`` to the segment from ``a`` to ``b`` (a point when they are equal)."""
    (px, py), (ax, ay), (bx, by) = point, a, b
    ex, ey = bx - ax, by - ay
    length2 = ex * ex + ey * ey
    t = 0 if not length2 else min(1, max(0, ((px - ax) * ex + (py - ay) * ey) / length2))
    return math.hypot(px - ax - t * ex, py - ay - t * ey)


class Markup:
    """The items drawn on a ``width`` x ``height`` image, in drawing order (one undo history).

    Every point lies on a pixel of the region shown when it was drawn. New items take the current
    ``color`` and ``pen_width``; ``tool`` says what a press-drag-release makes. With the Select tool, a press
    selects the topmost stroke, arrow or text under it (``selected``, whose color and width become the current
    ones) and a drag moves it; ``delete`` removes it and ``choose`` restyles it."""

    def __init__(self, width, height, color=RED, pen_width=PEN_WIDTH):
        self.width, self.height = width, height
        self.color, self.pen_width = color, pen_width
        self._tool = "pen"
        self.items = []  # in drawing order; a stroke, arrow or move being dragged is already the last one
        self.crop_drag = None  # (corner, corner) of the crop rectangle being dragged
        self.selected = None  # the stroke, arrow or text picked with the Select tool
        self._drag = None  # the tool of the press-drag-release in progress
        self._grab = None  # where the press that selected the item being moved was
        self._moving = None  # the Move of that drag, once the item has moved

    @property
    def tool(self):
        return self._tool

    @tool.setter
    def tool(self, tool):
        self._tool, self.selected = tool, None

    @property
    def selection_box(self):
        """``(x, y, width, height)`` around the selected item (its text box, or its points padded by half its
        width), or None."""
        item = self.selected
        if item is None:
            return None
        if isinstance(item, Text):
            return item.box()
        points = _points(item) + (list(item.head()) if isinstance(item, Arrow) and item.head() else [])
        xs, ys, pad = [x for x, _ in points], [y for _, y in points], item.width / 2
        return min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + item.width, max(ys) - min(ys) + item.width

    @property
    def drawing(self):
        return self._drag is not None

    @property
    def strokes(self):
        return [item for item in self.items if isinstance(item, Stroke)]

    @property
    def is_empty(self):
        """Nothing to undo or clear."""
        return not self.items

    @property
    def can_attach(self):
        """A stroke, an arrow or a text is shown, or a crop is: an unmarked capture is not a markup."""
        return (any(isinstance(item, (Stroke, Arrow, Text)) for item in self.items)
                or self.region != (0, 0, self.width, self.height))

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
        elif self.tool == "select":
            self.selected = self._hit(*self.clamp(x, y))
            if self.selected is not None:
                self.color, self.pen_width = _style(self.selected)
                self._grab, self._moving, self._drag = (x, y), None, "select"

    def move(self, x, y):
        if self._drag == "pen":
            self.extend_stroke(x, y)
        elif self._drag == "arrow":
            self.items[-1].end = self.clamp(x, y)
        elif self._drag == "crop":
            self.crop_drag = (self.crop_drag[0], self._clamp_edge(x, y))
        elif self._drag == "select":
            self._move_selected(x - self._grab[0], y - self._grab[1])

    def release(self):
        """End the drag: an arrow without length is dropped, a crop rectangle becomes the region."""
        drag, self._drag = self._drag, None
        if drag == "arrow" and self.items[-1].start == self.items[-1].end:
            self.items.pop()
        elif drag == "select" and self._moving and not (self._moving.dx or self._moving.dy):
            self.items.pop()  # dragged back to where it was: no step to undo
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

    def choose(self, color=None, pen_width=None):
        """Make ``color`` and/or ``pen_width`` current for the next marks, and give them to the selected item as
        one undo step (none if it already has them; a text's size follows the width)."""
        self.color, self.pen_width = color or self.color, pen_width or self.pen_width
        item = self.selected
        if item is not None and _style(item) != (self.color, self.pen_width):
            self.items.append(Restyle(item))
            _set_style(item, self.color, self.pen_width)

    def delete(self):
        """Remove the selected item as one undo step and end the selection (and its drag). False if none."""
        self.release()  # ends the drag of the selected item, dropping a move of 0, 0
        item, self.selected = self.selected, None
        if item is None:
            return False
        index = self.items.index(item)
        del self.items[index]
        self.items.append(Delete(item, index))
        return True

    def undo(self):
        """Remove the last item, or revert the last move, delete or restyle (and end any drag and the selection).
        False if there is none."""
        self._drag, self.crop_drag, self.selected = None, None, None
        if not self.items:
            return False
        item = self.items.pop()
        if isinstance(item, Move):
            _translate(item.item, -item.dx, -item.dy)
        elif isinstance(item, Delete):
            self.items.insert(item.index, item.item)
        elif isinstance(item, Restyle):
            _set_style(item.item, *item.style)
        return True

    def clear(self):
        self.items.clear()
        self._drag, self.crop_drag, self.selected = None, None, None

    def _hit(self, x, y):
        """The topmost stroke, arrow or text under ``x``, ``y``, or None."""
        for item in reversed(self.items):
            if isinstance(item, (Stroke, Arrow, Text)) and item.hit(x, y):
                return item
        return None

    def _move_selected(self, dx, dy):
        """Put the selected item ``dx``, ``dy`` from where the press found it, as far as its points stay on the
        region's pixels (an item partly outside the region, drawn before a crop, may move in but not further
        out). The first move of a drag appends a Move: one undo step."""
        move = self._moving
        if move is None:
            move = self._moving = Move(self.selected)
            self.items.append(move)
        rx, ry, rw, rh = self.region
        points = _points(self.selected)
        xs, ys = [x for x, _ in points], [y for _, y in points]
        step_x = _limit(dx - move.dx, rx - min(xs), rx + rw - 1 - max(xs))
        step_y = _limit(dy - move.dy, ry - min(ys), ry + rh - 1 - max(ys))
        _translate(self.selected, step_x, step_y)
        move.dx, move.dy = move.dx + step_x, move.dy + step_y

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


def _limit(step, low, high):
    """``step`` kept within ``low``..``high``, widened to include 0 so an item already outside never moves away."""
    return min(max(step, min(low, 0)), max(high, 0))


def fit(image_width, image_height, view_width, view_height):
    """``(scale, dx, dy)``: the image scaled to fit the view, keeping its aspect ratio, and centered in it."""
    scale = min(view_width / image_width, view_height / image_height)
    return scale, (view_width - image_width * scale) / 2, (view_height - image_height * scale) / 2


def to_image(view, x, y):
    """The image pixel under view position ``x``, ``y`` for a ``fit`` result ``view``."""
    scale, dx, dy = view
    return (x - dx) / scale, (y - dy) / scale
