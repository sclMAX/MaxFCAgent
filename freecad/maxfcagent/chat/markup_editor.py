# SPDX-License-Identifier: LGPL-3.0-only
"""The markup editor (S4): a window showing a capture, where the user draws freehand strokes over it.

A thin PySide view over markup.Markup. Attach paints the strokes on a copy of the capture at its full
resolution and hands the PNG to ``on_attach``; Cancel or closing the window attaches nothing.
"""

from PySide import QtCore, QtGui, QtWidgets

from .markup import Markup, fit, to_image


def _paint_strokes(painter, strokes):
    """Paint ``strokes`` in image pixels."""
    for stroke in strokes:
        pen = QtGui.QPen(QtGui.QColor(*stroke.color), stroke.width, QtCore.Qt.PenStyle.SolidLine,
                         QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        points = [QtCore.QPointF(x, y) for x, y in stroke.points]
        if len(points) == 1:  # a click: a dot
            painter.drawPoint(points[0])
        else:
            painter.drawPolyline(points)


def _png(image):
    data = QtCore.QByteArray()
    buffer = QtCore.QBuffer(data)
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


class MarkupCanvas(QtWidgets.QWidget):
    """Shows the image scaled to fit, with the strokes; left-button drags draw strokes in image pixels."""

    def __init__(self, image, model, changed):
        super().__init__()
        self._image, self._model, self._changed = image, model, changed
        self.setMinimumSize(320, 240)

    def _view(self):
        return fit(self._image.width(), self._image.height(), self.width(), self.height())

    def _point(self, event):
        position = event.position()
        return to_image(self._view(), position.x(), position.y())

    def paintEvent(self, event):
        scale, dx, dy = self._view()
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.translate(dx, dy)
        painter.scale(scale, scale)
        painter.drawImage(QtCore.QPointF(0, 0), self._image)
        _paint_strokes(painter, self._model.strokes)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._model.begin_stroke(*self._point(event))
            self.update()

    def mouseMoveEvent(self, event):
        if self._model.drawing:
            self._model.extend_stroke(*self._point(event))
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._model.drawing:
            self._model.end_stroke()
            self._changed()


class MarkupEditor(QtWidgets.QDialog):
    """Draw on ``png`` (a capture); Attach calls ``on_attach(marked_png_bytes)`` and closes the window."""

    def __init__(self, png, on_attach, parent=None):
        super().__init__(parent)
        # Closed, it is deleted: else each one would keep its capture alive as a hidden child of the dock.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Mark up the 3D view")
        self._on_attach = on_attach
        self._image = QtGui.QImage.fromData(png, "PNG").convertToFormat(QtGui.QImage.Format.Format_ARGB32)
        self.model = Markup(self._image.width(), self._image.height())
        layout = QtWidgets.QVBoxLayout(self)
        self.canvas = MarkupCanvas(self._image, self.model, self._changed)
        layout.addWidget(self.canvas, 1)
        row = QtWidgets.QHBoxLayout()
        self.undo_button = QtWidgets.QPushButton("Undo stroke")
        self.clear_button = QtWidgets.QPushButton("Clear")
        self.attach_button = QtWidgets.QPushButton("Attach")
        self.attach_button.setToolTip("Attach the marked view to the next message")
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        for button in (self.undo_button, self.clear_button, self.attach_button, self.cancel_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.undo_button.clicked.connect(self._undo)
        self.clear_button.clicked.connect(self._clear)
        self.attach_button.clicked.connect(self._attach)
        self.cancel_button.clicked.connect(self.reject)
        self.resize(960, 680)
        self._changed()

    def _changed(self):
        drawn = not self.model.is_empty
        for button in (self.undo_button, self.clear_button, self.attach_button):
            button.setEnabled(drawn)
        self.canvas.update()

    def _undo(self):
        self.model.undo()
        self._changed()

    def _clear(self):
        self.model.clear()
        self._changed()

    def _attach(self):
        """An unmarked capture is not a markup (Screenshot attaches one): nothing happens until a stroke exists."""
        if self.model.is_empty:
            return
        image = self._image.copy()
        painter = QtGui.QPainter(image)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        _paint_strokes(painter, self.model.strokes)
        painter.end()
        self._on_attach(_png(image))
        self.accept()
