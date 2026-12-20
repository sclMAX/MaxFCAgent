# SPDX-License-Identifier: LGPL-3.0-only
"""The markup editor (S4): a window showing a capture, where the user draws, writes and crops on it.

A thin PySide view over markup.Markup. A toolbar of icon buttons with tooltips picks the tool (Select, Pen,
Arrow, Text, Crop), one of four colors and one of three widths (also the selected mark's), and deletes the
selected mark (or the Delete key), undoes or clears. Attach paints the items
on a copy of the shown region (the crop, or the whole capture) at its full resolution and hands the PNG to
``on_attach``; Cancel or closing the window attaches nothing.
Colors come from theme.tokens(theme.palette_roles(...)), applied with the icons when the window shows.
"""

from PySide import QtCore, QtGui, QtWidgets

from ..i18n import translate
from . import theme
from .markup import COLORS, MEDIUM, THICK, THIN, WIDTHS, Arrow, Markup, Stroke, Text, text_size

# (tool, name, tooltip) of the tool buttons, left to right; each shows icons/<tool>.svg
TOOLS = (
    ("select", translate("MaxFCAgent", "Select"),
     translate("MaxFCAgent", "Select: click a line, an arrow or a text, then drag it to move it")),
    ("pen", translate("MaxFCAgent", "Pen"), translate("MaxFCAgent", "Pen: drag to draw freehand")),
    ("arrow", translate("MaxFCAgent", "Arrow"), translate("MaxFCAgent", "Arrow: drag from the tail to the point")),
    ("text", translate("MaxFCAgent", "Text"),
     translate("MaxFCAgent", "Text: click where it goes, type, Enter writes it, Esc cancels")),
    ("crop", translate("MaxFCAgent", "Crop"),
     translate("MaxFCAgent", "Crop: drag a rectangle; only that part is shown and attached")),
)
# Whole phrases, not "%s line and text": a translation may need the width's name inflected or elsewhere
WIDTH_TOOLTIPS = {THIN: translate("MaxFCAgent", "Thin line and text"),
                  MEDIUM: translate("MaxFCAgent", "Medium line and text"),
                  THICK: translate("MaxFCAgent", "Thick line and text")}
ICON_SIZE = 20
WIDTH_ICON_PIXELS = {3: 2, 6: 4, 12: 7}  # screen pixels of the line on the thin / medium / thick buttons


def stylesheet(t):
    """The editor's QSS from theme tokens ``t``, set on its body and styling widgets by object name."""
    return """
QWidget#markupBody {{ background: {window}; }}
QPushButton {{ background: {button}; color: {button_text}; border: 1px solid {border}; border-radius: 6px;
    padding: 4px 10px; min-height: 22px; }}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:disabled {{ background: {window}; color: {muted}; }}
QPushButton#tool {{ padding: 4px; min-width: 22px; }}
QPushButton#tool:checked {{ background: {user_bubble}; border: 2px solid {accent}; }}
QPushButton#attach {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: bold; }}
QPushButton#attach:disabled {{ background: {window}; color: {muted}; border-color: {border}; }}
""".format(**t)


def _pen(color, width):
    return QtGui.QPen(QtGui.QColor(*color), width, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap,
                      QtCore.Qt.PenJoinStyle.RoundJoin)


def _font(pixels):
    font = QtGui.QFont()
    font.setPixelSize(pixels)
    font.setBold(True)
    return font


def _paint_items(painter, items):
    """Paint the strokes, arrows and texts of ``items`` in image pixels, oldest first."""
    for item in items:
        if isinstance(item, Stroke):
            painter.setPen(_pen(item.color, item.width))
            points = [QtCore.QPointF(x, y) for x, y in item.points]
            if len(points) == 1:  # a click: a dot
                painter.drawPoint(points[0])
            else:
                painter.drawPolyline(points)
        elif isinstance(item, Arrow) and item.head():  # an arrow without length shows nothing yet
            left, tip, right = item.head()
            painter.setPen(_pen(item.color, item.width))  # the shaft stops where the head starts
            painter.drawLine(QtCore.QPointF(*item.start),
                             QtCore.QPointF((left[0] + right[0]) / 2, (left[1] + right[1]) / 2))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor(*item.color))
            painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*point) for point in (left, tip, right)]))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        elif isinstance(item, Text):
            font = _font(item.size)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(*item.color))
            x, y = item.anchor
            painter.drawText(QtCore.QPointF(x, y + QtGui.QFontMetricsF(font).ascent()), item.text)


def _outline(painter, rect):
    """A black and white dashed rectangle, one screen pixel wide at any scale: visible on any capture."""
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    for color, style in (((0, 0, 0), QtCore.Qt.PenStyle.SolidLine), ((255, 255, 255), QtCore.Qt.PenStyle.DashLine)):
        painter.setPen(QtGui.QPen(QtGui.QColor(*color), 0, style))  # 0: one screen pixel at any scale
        painter.drawRect(rect)


def _png(image):
    data = QtCore.QByteArray()
    buffer = QtCore.QBuffer(data)
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


def _cropped(model):
    return model.region != (0, 0, model.width, model.height)


class MarkupCanvas(QtWidgets.QWidget):
    """Shows the region (the crop, or the whole image) scaled to fit, with the items; left-button drags use the
    current tool in image pixels, and with the Text tool a click opens a text field there."""

    def __init__(self, image, model, changed):
        super().__init__()
        self._image, self._model, self._changed = image, model, changed
        self._field, self._anchor = None, None  # the QLineEdit of the text being typed, and its image point
        self.setMinimumSize(320, 240)

    @property
    def editing_text(self):
        return self._field is not None

    def _view(self):
        return self._model.fit(self.width(), self.height())

    def _point(self, event):
        position = event.position()
        return self._model.to_image(self._view(), position.x(), position.y())

    def paintEvent(self, event):
        scale, dx, dy = self._view()
        painter = QtGui.QPainter(self)
        try:  # an error while painting must not leave the painter active on the widget
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.translate(dx, dy)
            painter.scale(scale, scale)
            if _cropped(self._model):
                rx, ry, rw, rh = self._model.region
                painter.translate(-rx, -ry)
                painter.setClipRect(QtCore.QRectF(rx, ry, rw, rh))
            painter.drawImage(QtCore.QPointF(0, 0), self._image)
            _paint_items(painter, self._model.items)
            if self._model.selection_box:  # shown here only, never attached
                _outline(painter, QtCore.QRectF(*self._model.selection_box))
            if self._model.crop_drag:
                (x0, y0), (x1, y1) = self._model.crop_drag
                _outline(painter, QtCore.QRectF(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)))
        finally:
            painter.end()

    def mousePressEvent(self, event):
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        self.finish_text(True)
        x, y = self._point(event)
        if self._model.tool == "text":
            self._open_text(*self._model.clamp(x, y))
        else:
            self._model.press(x, y)
            self._changed()  # a selection, or its end, changes the toolbar

    def mouseMoveEvent(self, event):
        if self._model.drawing:
            self._model.move(*self._point(event))
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._model.drawing:
            self._model.release()
            self._changed()

    def _open_text(self, x, y):
        """A borderless field at image point ``x``, ``y``, in the text's color and on-screen size."""
        scale, dx, dy = self._view()
        rx, ry, _, _ = self._model.region
        field = QtWidgets.QLineEdit(self)
        field.setObjectName("markupText")
        field.setFrame(False)
        field.setFont(_font(max(1, round(text_size(self._model.pen_width) * scale))))
        color = theme.hex_color(self._model.color)
        field.setStyleSheet("QLineEdit#markupText { background: transparent; color: %s; border: 1px dashed %s;"
                            " padding: 0; }" % (color, color))
        field.move(round(dx + (x - rx) * scale), round(dy + (y - ry) * scale))
        field.textChanged.connect(lambda *_: self._fit_field(field))
        field.editingFinished.connect(lambda: self._field_done(field))  # Enter, or the focus going elsewhere
        self._field, self._anchor = field, (x, y)
        self._fit_field(field)
        field.show()
        field.setFocus()

    def _fit_field(self, field):
        metrics = field.fontMetrics()
        field.resize(metrics.horizontalAdvance(field.text() + "MM"), metrics.height() + 4)

    def _field_done(self, field):
        if field is self._field:  # not a field already finished, losing its focus as it hides
            self.finish_text(True)

    def finish_text(self, keep):
        """Close the text field, writing its text if ``keep`` (a blank text writes nothing)."""
        field, self._field = self._field, None
        if field is None:
            return
        if keep:
            self._model.add_text(*self._anchor, field.text())
        field.hide()
        field.deleteLater()
        self._changed()


class MarkupEditor(QtWidgets.QDialog):
    """Mark up ``png`` (a capture); Attach calls ``on_attach(marked_png_bytes)`` and closes the window."""

    def __init__(self, png, on_attach, parent=None):
        super().__init__(parent)
        # Closed, it is deleted: else each one would keep its capture alive as a hidden child of the dock.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(translate("MaxFCAgent", "Mark up the 3D view"))
        self._on_attach = on_attach
        self._image = QtGui.QImage.fromData(png, "PNG").convertToFormat(QtGui.QImage.Format.Format_ARGB32)
        self.model = Markup(self._image.width(), self._image.height())

        # The stylesheet goes on this body, not on the dialog (see composer.Composer).
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        self._body.setObjectName("markupBody")
        outer.addWidget(self._body)
        layout = QtWidgets.QVBoxLayout(self._body)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)
        self.tool_buttons = self._toggles(bar, TOOLS, "tool")
        bar.addSpacing(14)
        self.color_buttons = self._toggles(bar, [(rgb, name, name) for name, rgb in COLORS], "color")
        bar.addSpacing(14)
        self.width_buttons = self._toggles(bar, [(width, name, WIDTH_TOOLTIPS[width])
                                                 for name, width in WIDTHS], "pen_width")
        bar.addStretch(1)
        self.delete_button = self._icon_button(translate("MaxFCAgent", "Delete selection"),
                                               translate("MaxFCAgent", "Delete the selected mark (Delete key)"))
        self.undo_button = self._icon_button(
            translate("MaxFCAgent", "Undo"),
            translate("MaxFCAgent", "Undo the last stroke, arrow, text, crop, move, delete or change"))
        self.clear_button = self._icon_button(translate("MaxFCAgent", "Clear"), translate("MaxFCAgent", "Clear all"))
        bar.addWidget(self.delete_button)
        bar.addWidget(self.undo_button)
        bar.addWidget(self.clear_button)
        layout.addLayout(bar)

        self.canvas = MarkupCanvas(self._image, self.model, self._changed)
        layout.addWidget(self.canvas, 1)

        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = self._button(translate("MaxFCAgent", "Cancel"),
                                          translate("MaxFCAgent", "Close without attaching"))
        self.attach_button = self._button(translate("MaxFCAgent", "Attach"),
                                          translate("MaxFCAgent", "Attach the marked view to the next message"))
        self.attach_button.setObjectName("attach")
        row.addWidget(self.cancel_button)
        row.addWidget(self.attach_button)
        layout.addLayout(row)

        self.delete_button.clicked.connect(self._delete)
        self.undo_button.clicked.connect(self._undo)
        self.clear_button.clicked.connect(self._clear)
        self.attach_button.clicked.connect(self._attach)
        self.cancel_button.clicked.connect(self.reject)
        self.resize(960, 720)
        self._changed()

    def _button(self, text, tooltip):
        button = QtWidgets.QPushButton(text)
        button.setToolTip(tooltip)
        button.setAutoDefault(False)  # Enter confirms a text; it never presses a button
        return button

    def _icon_button(self, name, tooltip):
        """A toolbar button that shows an icon (set by _paint_icons), named ``name`` for screen readers."""
        button = self._button("", tooltip)
        button.setObjectName("tool")
        button.setAccessibleName(name)
        return button

    def _toggles(self, bar, choices, attribute):
        """One checkable icon button per ``(value, name, tooltip)``; a click sets ``model.<attribute>`` (tool), or
        chooses it (color, pen_width: also for the selected mark)."""
        buttons = {}
        for value, name, tooltip in choices:
            button = self._icon_button(name, tooltip)
            button.setCheckable(True)
            button.clicked.connect(lambda *_, v=value: self._choose(attribute, v))
            bar.addWidget(button)
            buttons[value] = button
        return buttons

    def _choose(self, attribute, value):
        if attribute == "tool":
            self.model.tool = value
        else:
            self.model.choose(**{attribute: value})
        self._changed()

    def _changed(self):
        model = self.model
        for button in (self.undo_button, self.clear_button):
            button.setEnabled(not model.is_empty)
        self.attach_button.setEnabled(model.can_attach)
        self.delete_button.setEnabled(model.selected is not None)
        for buttons, current in ((self.tool_buttons, model.tool), (self.color_buttons, model.color),
                                 (self.width_buttons, model.pen_width)):
            for value, button in buttons.items():
                button.setChecked(value == current)
        shape = QtCore.Qt.CursorShape
        self.canvas.setCursor({"text": shape.IBeamCursor, "select": shape.ArrowCursor}.get(model.tool,
                                                                                            shape.CrossCursor))
        self.canvas.update()

    def _delete(self):
        self.model.delete()
        self._changed()

    def _undo(self):
        self.model.undo()
        self._changed()

    def _clear(self):
        self.model.clear()
        self._changed()

    def keyPressEvent(self, event):
        """Esc while typing a text cancels that text; Delete or Backspace deletes the selected mark, unless a text is
        being typed; Enter never reaches the dialog's default button."""
        keys = QtCore.Qt.Key
        if event.key() == keys.Key_Escape and self.canvas.editing_text:
            self.canvas.finish_text(False)
        elif (event.key() in (keys.Key_Delete, keys.Key_Backspace) and not self.canvas.editing_text
              and self.model.selected is not None):
            self._delete()
        elif event.key() not in (keys.Key_Return, keys.Key_Enter):
            super().keyPressEvent(event)

    def showEvent(self, event):
        self._apply_theme()
        super().showEvent(event)

    def _apply_theme(self):
        tokens = theme.tokens(theme.palette_roles(self.palette()))
        self._body.setStyleSheet(stylesheet(tokens))
        self._paint_icons(tokens)

    def _paint_icons(self, t):
        """Tool, Delete, Undo and Clear icons from icons/<name>.svg, color dots and width lines, in the theme's
        colors."""
        from PySide import QtSvg

        from .composer import icon_svg

        def pixmap(paint):
            ratio = self.devicePixelRatioF()
            image = QtGui.QPixmap(round(ICON_SIZE * ratio), round(ICON_SIZE * ratio))
            image.fill(QtCore.Qt.GlobalColor.transparent)
            painter = QtGui.QPainter(image)
            try:
                painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                painter.scale(ratio, ratio)
                paint(painter)
            finally:
                painter.end()
            image.setDevicePixelRatio(ratio)
            return QtGui.QIcon(image)

        def svg(name):
            renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(icon_svg(name, t["button_text"]).encode("utf-8")))
            return lambda painter: renderer.render(painter, QtCore.QRectF(0, 0, ICON_SIZE, ICON_SIZE))

        def dot(rgb):
            def paint(painter):
                painter.setPen(QtGui.QPen(QtGui.QColor(t["border"]), 1))
                painter.setBrush(QtGui.QColor(*rgb))
                painter.drawEllipse(QtCore.QRectF(3, 3, ICON_SIZE - 6, ICON_SIZE - 6))
            return paint

        def line(pixels):
            def paint(painter):
                painter.setPen(QtGui.QPen(QtGui.QColor(t["button_text"]), pixels, QtCore.Qt.PenStyle.SolidLine,
                                          QtCore.Qt.PenCapStyle.RoundCap))
                painter.drawLine(QtCore.QPointF(4, ICON_SIZE / 2), QtCore.QPointF(ICON_SIZE - 4, ICON_SIZE / 2))
            return paint

        for buttons, paint in ((self.tool_buttons, svg), ({"delete": self.delete_button, "undo": self.undo_button,
                                                           "clear": self.clear_button}, svg),
                               (self.color_buttons, dot),
                               (self.width_buttons, lambda width: line(WIDTH_ICON_PIXELS[width]))):
            for value, button in buttons.items():
                button.setIcon(pixmap(paint(value)))
                button.setIconSize(QtCore.QSize(ICON_SIZE, ICON_SIZE))

    def _attach(self):
        """An unmarked, uncropped capture is not a markup (Screenshot attaches one): nothing happens then."""
        self.canvas.finish_text(True)
        if not self.model.can_attach:
            return
        rx, ry, rw, rh = self.model.region
        cropped = _cropped(self.model)
        image = self._image.copy(rx, ry, rw, rh) if cropped else self._image.copy()
        painter = QtGui.QPainter(image)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if cropped:
                painter.translate(-rx, -ry)
            _paint_items(painter, self.model.items)
        finally:
            painter.end()
        self._on_attach(_png(image))
        self.accept()
