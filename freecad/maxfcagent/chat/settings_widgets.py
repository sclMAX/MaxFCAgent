# SPDX-License-Identifier: LGPL-3.0-only
"""What the settings and the chat's top bar paint themselves: the switch (a check box drawn as a sliding one), the rows
of the folder list, each with its read-only switch, the selectors, the texts cut in the middle and the avatars.

The colors are theme.tokens of the application's palette, read when painting: a theme switch repaints every widget.
"""

import os

from PySide import QtCore, QtGui, QtWidgets

from ..i18n import translate
from . import theme

TRACK_WIDTH, TRACK_HEIGHT = 36, 20  # pixels of a switch
GAP = 10  # between a switch and its text
ROW_HEIGHT, MARGIN = 48, 12  # of a folder

_cache = [None, None]  # what the tokens were read from, and them: reading them builds widgets


def tokens():
    """theme.tokens of the application now."""
    app = QtWidgets.QApplication.instance()
    source = (app.palette().cacheKey(), app.styleSheet())
    if _cache[0] != source:
        _cache[:] = source, theme.tokens(theme.palette_roles(app.palette()))
    return _cache[1]


def pixmap(name, color, size, ratio):
    """icons/<name>.svg in ``color``, ``size`` pixels wide on a screen of that pixel ``ratio``."""
    from .composer import icon_pixmap  # not at import: the preference page loads with FreeCAD, the chat when it opens

    return icon_pixmap(name, color, size, ratio)


def show_below(popup, button):
    """Show the window ``popup`` under ``button``, their right sides aligned, inside the screen."""
    popup.adjustSize()
    area, corner = button.screen().availableGeometry(), button.mapToGlobal(button.rect().bottomRight())
    x = max(area.left(), min(corner.x(), area.right()) - popup.width())
    y = corner.y() + 4
    if y + popup.height() > area.bottom():
        y = button.mapToGlobal(button.rect().topLeft()).y() - popup.height() - 4
    popup.move(x, y)
    popup.show()


def paint_switch(painter, rect, checked, focused, t):
    """A switch filling ``rect`` (a QRectF)."""
    painter.save()
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    radius = rect.height() / 2
    if focused:
        painter.setPen(QtGui.QPen(QtGui.QColor(t["window_text"]), 1.5))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), radius + 3, radius + 3)
    painter.setPen(QtGui.QPen(QtGui.QColor(t["accent"] if checked else t["muted"]), 1.2))
    painter.setBrush(QtGui.QColor(t["accent"] if checked else t["base"]))
    painter.drawRoundedRect(rect, radius, radius)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(QtGui.QColor(t["accent_text"] if checked else t["muted"]))
    center = QtCore.QPointF(rect.right() - radius if checked else rect.left() + radius, rect.center().y())
    painter.drawEllipse(center, radius - 4, radius - 4)
    painter.restore()


def _track(rect, margin):
    """Where the switch goes in ``rect``: at its right."""
    return QtCore.QRectF(rect.right() - margin - TRACK_WIDTH, rect.center().y() - TRACK_HEIGHT / 2 + 0.5,
                         TRACK_WIDTH, TRACK_HEIGHT)


def avatar(letter, color, size, ratio):
    """A pixmap with ``letter`` on a rounded square of the RGB ``color``, as the avatars of the settings."""
    image = QtGui.QPixmap(round(size * ratio), round(size * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(*color, 60))
        rect = QtCore.QRectF(0, 0, size, size)
        painter.drawRoundedRect(rect, size * 0.28, size * 0.28)
        font = QtGui.QFont(QtWidgets.QApplication.font())
        font.setBold(True)
        font.setPixelSize(round(size * 0.62))
        painter.setFont(font)
        painter.setPen(QtGui.QColor(*color))
        painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, letter)
    finally:
        painter.end()
    return image


class Combo(QtWidgets.QComboBox):
    """A selector with an arrow in the theme's color, its text cut when it does not fit, and a list as wide as its
    longest entry."""

    def showPopup(self):  # noqa: N802
        view = self.view()
        view.setMinimumWidth(view.sizeHintForColumn(0) + 28)  # its margins and scroll bar
        super().showPopup()

    def paintEvent(self, event):  # noqa: N802
        painter = QtWidgets.QStylePainter(self)
        try:
            option = QtWidgets.QStyleOptionComboBox()
            self.initStyleOption(option)
            painter.drawComplexControl(QtWidgets.QStyle.ComplexControl.CC_ComboBox, option)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            t, left, middle = tokens(), 8, self.height() / 2
            icon, size = self.itemIcon(self.currentIndex()), self.iconSize()
            if not icon.isNull():
                icon.paint(painter, left, round(middle - size.height() / 2), size.width(), size.height())
                left += size.width() + 7
            painter.setPen(QtGui.QColor(t["text"]))
            painter.drawText(QtCore.QRect(left, 0, self.width() - left - 22, self.height()),
                             QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                             self._fitted(self.width() - left - 22))
            pen = QtGui.QPen(QtGui.QColor(t["muted"]), 1.6)
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            x, y = self.width() - 13, middle + 2
            painter.drawPolyline([QtCore.QPointF(x - 4, y - 4), QtCore.QPointF(x, y), QtCore.QPointF(x + 4, y - 4)])
        finally:
            painter.end()

    def _fitted(self, room):
        """The current text in ``room`` pixels: a model's name goes first without its maker ("deepseek/")."""
        text, metrics = self.currentText() or self.placeholderText(), self.fontMetrics()
        if metrics.horizontalAdvance(text) > room:
            text = text.rsplit("/", 1)[-1]
        return metrics.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, room)


class Elided(QtWidgets.QLabel):
    """A one-line text, as ``shorten`` gives it, cut in the middle when it does not fit."""

    shorten = staticmethod(lambda text: text)

    def paintEvent(self, event):  # noqa: N802
        painter = QtGui.QPainter(self)
        try:
            painter.setPen(QtGui.QColor(tokens()["muted"]))
            text = self.fontMetrics().elidedText(self.shorten(self.text()), QtCore.Qt.TextElideMode.ElideMiddle,
                                                 self.width())
            painter.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                             text)
        finally:
            painter.end()


class Switch(QtWidgets.QCheckBox):
    """A check box shown as its text and, at the right, a switch."""

    def sizeHint(self):  # noqa: N802
        metrics = self.fontMetrics()
        return QtCore.QSize(metrics.horizontalAdvance(self.text()) + GAP + TRACK_WIDTH + 8,
                            max(metrics.height(), TRACK_HEIGHT) + 8)

    def minimumSizeHint(self):  # noqa: N802
        return self.sizeHint()

    def hitButton(self, pos):  # noqa: N802 - the whole widget, not where the style has its box
        return self.rect().contains(pos)

    def paintEvent(self, event):  # noqa: N802
        t = tokens()
        painter = QtGui.QPainter(self)
        try:
            painter.setPen(QtGui.QColor(t["window_text"]))
            painter.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                             self.text())
            paint_switch(painter, _track(self.rect(), 4), self.isChecked(), self.hasFocus(), t)
        finally:
            painter.end()


class FolderDelegate(QtWidgets.QStyledItemDelegate):
    """The rows of ``folders``, a QListWidget of paths: a click on a row's switch, or Space, changes its check mark,
    which is what makes the folder read-only."""

    def __init__(self, folders):
        super().__init__(folders)
        self._folders = folders
        self._label = translate("MaxFCAgent", "Read only")

    def sizeHint(self, option, index):  # noqa: N802
        return QtCore.QSize(0, max(ROW_HEIGHT, 2 * option.fontMetrics.height() + 14))

    def paint(self, painter, option, index):
        t, states, align = tokens(), QtWidgets.QStyle.StateFlag, QtCore.Qt.AlignmentFlag
        rect, path = option.rect, index.data()
        checked = self._folders.item(index.row()).checkState() == QtCore.Qt.CheckState.Checked
        painter.save()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        if option.state & (states.State_Selected | states.State_MouseOver):
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor(t["user_bubble"] if option.state & states.State_Selected else t["code_bg"]))
            painter.drawRoundedRect(QtCore.QRectF(rect).adjusted(2, 2, -2, -2), 7, 7)
        icon = pixmap("folder", t["text"], 20, self._folders.devicePixelRatioF())
        painter.drawPixmap(QtCore.QPoint(rect.left() + MARGIN, rect.center().y() - 9), icon)
        track = _track(rect, MARGIN)
        painter.setFont(option.font)
        width = option.fontMetrics.horizontalAdvance(self._label)
        label = QtCore.QRect(int(track.left()) - GAP - width, rect.top(), width, rect.height())
        painter.setPen(QtGui.QColor(t["text"] if checked else t["muted"]))
        painter.drawText(label, align.AlignVCenter | align.AlignLeft, self._label)
        paint_switch(painter, track, checked, bool(option.state & states.State_HasFocus), t)
        left = rect.left() + MARGIN + 20 + GAP
        room = label.left() - GAP - left
        line = option.fontMetrics.height()
        top = rect.center().y() - line
        elide = QtCore.Qt.TextElideMode
        for text, color, bold, mode in ((os.path.basename(path) or path, t["text"], True, elide.ElideRight),
                                        (path, t["muted"], False, elide.ElideMiddle)):
            font = QtGui.QFont(option.font)
            font.setBold(bold)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(color))
            painter.drawText(QtCore.QRect(left, top, room, line), align.AlignVCenter | align.AlignLeft,
                             QtGui.QFontMetrics(font).elidedText(text, mode, room))
            top += line
        painter.restore()

    def editorEvent(self, event, model, option, index):  # noqa: N802
        """The switch is not where the style has the check mark: a click is judged here, Space by Qt."""
        if event.type() == QtCore.QEvent.Type.KeyPress:
            return super().editorEvent(event, model, option, index)
        if (event.type() != QtCore.QEvent.Type.MouseButtonRelease
                or event.button() != QtCore.Qt.MouseButton.LeftButton
                or not _track(option.rect, MARGIN).adjusted(-4, -8, 4, 8).contains(event.position())):
            return False
        item, marks = self._folders.item(index.row()), QtCore.Qt.CheckState
        item.setCheckState(marks.Unchecked if item.checkState() == marks.Checked else marks.Checked)
        return True
