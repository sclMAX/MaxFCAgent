# SPDX-License-Identifier: LGPL-3.0-only
"""The chat composer (S1, S2, S5): the icon command bar with the selection chip, and the message card with
attachment thumbnails and file chips, the input and one round Send/Stop button, above a hint line.

Controller-agnostic: the dock passes callbacks in and calls the setters. The decisions (keys, paste, drop,
the attachment view-model, icons, the stylesheet) are the Qt-free functions below, tested on the host.
Every color comes from theme.tokens(theme.palette_roles(self.palette())), rebuilt on QEvent.PaletteChange
and QEvent.StyleChange (S6).
"""

import os

from PySide import QtCore, QtGui, QtSvg, QtWidgets

from ..i18n import translate
from . import theme
from .markup_editor import _png

ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
ICONS = ("screenshot", "markup", "attach", "note", "send", "stop", "remove", "selection", "drop")
ATTACHABLE_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg")
# (attribute, accessible text, tooltip description, icon, callback): the icon command bar, left to right
COMMANDS = (
    ("screenshot_button", translate("MaxFCAgent", "Screenshot"),
     translate("MaxFCAgent", "attach the 3D view as you see it to the next message"), "screenshot", "on_screenshot"),
    ("markup_button", translate("MaxFCAgent", "Mark up…"),
     translate("MaxFCAgent", "draw on a capture of the 3D view and attach it to the next message"), "markup",
     "on_markup"),
    ("attach_button", translate("MaxFCAgent", "Attach file…"),
     translate("MaxFCAgent", "attach a PDF, PNG or JPEG file to the next message. You can also paste (Ctrl+V) or "
                             "drop files."), "attach", "on_attach"),
    ("note_button", translate("MaxFCAgent", "Add note"),
     translate("MaxFCAgent", "add a note to the selected object or face, saved in the document. The agent reads "
                             "notes with annotation.list."), "note", "on_add_note"),
)
ATTACH_COMMANDS = ("screenshot_button", "markup_button", "attach_button")  # disabled by set_can_attach(False)
HINT = translate("MaxFCAgent", "Enter sends · Shift+Enter new line · Esc stops")
PLACEHOLDER = translate("MaxFCAgent", "Ask the agent… (Ctrl+V pastes images)")
DROP_TEXT = translate("MaxFCAgent", "Drop PDF or images to attach")
DROP_DETAIL = translate("MaxFCAgent", "PDF, PNG or JPEG · sent with the next message")
SELECTION_TOOLTIP = translate("MaxFCAgent", "Sent with the message. Change it by selecting in the 3D view.")
THUMB_WIDTH, THUMB_HEIGHT = 72, 56
REMOVE_SIZE = 20
INPUT_MIN_HEIGHT, INPUT_MAX_HEIGHT = 44, 120


# Qt-free decisions


def key_action(key, shift, busy):
    """What a key press in the input does: "send", "newline", "stop" or None (the editor handles it).

    ``key`` is "enter" (Return or Enter), "escape" or anything else."""
    if key == "enter":
        return "newline" if shift else "send"
    if key == "escape" and busy:
        return "stop"
    return None


def send_button(busy, can_send):
    """The round button's state: Stop while a turn runs (always enabled), else Send when sending is possible."""
    if busy:
        return {"icon": "stop", "tooltip": translate("MaxFCAgent", "Stop (Esc)"), "busy": True, "enabled": True}
    return {"icon": "send", "tooltip": translate("MaxFCAgent", "Send (Enter)"), "busy": False,
            "enabled": bool(can_send)}


def attachable_paths(paths):
    """The PDF, PNG and JPEG paths of ``paths``, in order, whatever the extension's case."""
    return [path for path in paths if os.path.splitext(path)[1].lower() in ATTACHABLE_EXTENSIONS]


def local_paths(mime):
    """Local file paths among a QMimeData's URLs."""
    if not mime.hasUrls():
        return []
    return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]


def accept_drop(mime):
    """The attachable local files a drag carries; [] when the drop is not for the composer."""
    return attachable_paths(local_paths(mime))


def paste_action(paths, has_image, can_attach):
    """What a paste does: ("files", attachable paths), ("image", None) or ("text", None).

    Copied image files win over image data (a file manager may offer both); text-only pastes stay text."""
    if can_attach:
        files = attachable_paths(paths)
        if files:
            return "files", files
        if has_image:
            return "image", None
    return "text", None


class PasteNames:
    """pasted-1.png, pasted-2.png, ... for the images pasted into one composer."""

    def __init__(self):
        self.count = 0

    def next(self):
        self.count += 1
        return "pasted-%d.png" % self.count


def size_label(size):
    """"512 B", "240 KB", "1.5 MB"; "" when the size is not known."""
    if size is None:
        return ""
    if size < 1024:
        return "%d B" % size
    if size < 1024 * 1024:
        return "%d KB" % round(size / 1024)
    return "%.1f MB" % (size / (1024 * 1024))


def attachment_view(attachment):
    """How one pending attachment {name, mimeType, png[, size]} shows: an image thumbnail or a file chip."""
    name = attachment.get("name") or ""
    remove = translate("MaxFCAgent", "Remove %s") % name
    if attachment.get("png"):
        return {"kind": "thumbnail", "name": name,
                "tooltip": translate("MaxFCAgent", "%s — click to open in Mark up") % name,
                "remove_tooltip": remove}
    if attachment.get("mimeType") == "application/pdf":
        badge = "PDF"
    else:
        badge = os.path.splitext(name)[1][1:].upper() or "FILE"
    return {"kind": "chip", "name": name, "badge": badge, "size": size_label(attachment.get("size")),
            "tooltip": name, "remove_tooltip": remove}


def selection_label(text):
    return translate("MaxFCAgent", "Selection: %s") % text if text else ""


def recolor_svg(svg, color):
    """Qt's SVG renderer ignores currentColor: write the theme color in its place."""
    return svg.replace("currentColor", color)


def icon_svg(name, color):
    """The SVG text of icons/<name>.svg drawn in ``color``."""
    with open(os.path.join(ICON_DIR, name + ".svg"), encoding="utf-8") as icon:
        return recolor_svg(icon.read(), color)


def icon_pixmap(name, color, size, ratio):
    """icons/<name>.svg drawn in ``color``, ``size`` pixels wide on a screen of that pixel ``ratio``."""
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(icon_svg(name, color).encode("utf-8")))
    pixmap = QtGui.QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    try:
        renderer.render(painter)
    finally:  # an active painter left behind floods Qt with endPaint warnings
        painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def stylesheet(t):
    """The composer's QSS from theme tokens ``t``, set on its inner body and styling widgets by object name."""
    return """
QToolButton#command {{ background: {button}; border: 1px solid {border}; border-radius: 16px; }}
QToolButton#command:hover {{ border-color: {accent}; }}
QToolButton#command:disabled {{ background: {window}; }}
QFrame#selectionChip {{ background: {agent_bubble}; border: 1px solid {border}; border-radius: 11px; }}
QLabel#selectionText {{ color: {text}; background: transparent; }}
QFrame#card {{ background: {base}; border: 1px solid {border}; border-radius: 14px; }}
QFrame#card[focused="true"] {{ border-color: {accent}; }}
QWidget#attachments {{ background: transparent; }}
QPlainTextEdit#input {{ background: transparent; border: 0; color: {text};
    selection-background-color: {accent}; selection-color: {accent_text}; }}
QToolButton#send {{ background: {accent}; border: 0; border-radius: 18px; }}
QToolButton#send[busy="true"] {{ background: {error}; }}
QToolButton#send:disabled {{ background: {border}; }}
QToolButton#thumb {{ background: {code_bg}; border: 1px solid {border}; border-radius: 8px; padding: 0; }}
QToolButton#thumb:hover {{ border-color: {accent}; }}
QToolButton#remove {{ background: {button}; border: 1px solid {border}; border-radius: 10px; padding: 0; }}
QToolButton#remove:hover {{ background: {error}; border-color: {error}; }}
QLabel#attachmentName, QLabel#chipSize {{ color: {muted}; background: transparent; }}
QFrame#chip {{ background: {agent_bubble}; border: 1px solid {border}; border-radius: 8px; }}
QLabel#chipName {{ color: {text}; background: transparent; }}
QLabel#badge {{ background: {error}; color: {base}; border-radius: 2px; padding: 0 3px; font-weight: bold; }}
QLabel#hint {{ color: {muted}; }}
QFrame#dropOverlay {{ background: {window}; border: 2px dashed {accent}; border-radius: 16px; }}
QLabel#dropTitle {{ color: {window_text}; font-weight: bold; background: transparent; }}
QLabel#dropDetail {{ color: {muted}; background: transparent; }}
QLabel#dropIcon {{ background: transparent; }}
""".format(**t)


# Qt widgets


def _repolish(widget):
    """Re-apply the stylesheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _smaller_font(widget, points):
    font = widget.font()
    if font.pointSizeF() > 0:
        font.setPointSizeF(max(font.pointSizeF() - points, 6.0))
        widget.setFont(font)


class FileDropFilter(QtCore.QObject):
    """Takes drops of PDF, PNG and JPEG files on every widget it is installed on, and lets other drags through.

    ``on_files(paths)`` receives the dropped files; ``on_active(bool)`` says whether such a drag is over the
    widget (to show a drop overlay); no drop is taken while ``enabled()`` is False."""

    def __init__(self, on_files, on_active, enabled=lambda: True, parent=None):
        super().__init__(parent)
        self._on_files, self._on_active, self._enabled = on_files, on_active, enabled

    def install(self, widget):
        widget.setAcceptDrops(True)
        widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        types = QtCore.QEvent.Type
        if kind in (types.DragEnter, types.DragMove):
            if self._enabled() and accept_drop(event.mimeData()):
                event.acceptProposedAction()
                if kind == types.DragEnter:
                    self._on_active(True)
                return True
        elif kind == types.DragLeave:
            self._on_active(False)
        elif kind == types.Drop:
            paths = accept_drop(event.mimeData()) if self._enabled() else []
            if paths:
                event.acceptProposedAction()
                self._on_active(False)
                self._on_files(paths)
                return True
        return False


class FlowLayout(QtWidgets.QLayout):
    """Left to right, wrapping to a new row: attachments in the narrow dock."""

    def __init__(self, parent=None, spacing=8):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QtCore.QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect, apply):
        x, y, row = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, row = rect.x(), y + row + self._spacing, 0
            if apply:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x += hint.width() + self._spacing
            row = max(row, hint.height())
        return y + row - rect.y()


class PromptEdit(QtWidgets.QPlainTextEdit):
    """The message input: Enter sends, Shift+Enter breaks the line, Esc stops; pastes images and files."""

    def __init__(self, composer):
        super().__init__()
        self._composer = composer
        self.setObjectName("input")
        self.setPlaceholderText(PLACEHOLDER)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self._fit_height()

    def _fit_height(self, *_):
        lines = max(2.0, self.document().size().height())  # QPlainTextDocumentLayout counts lines
        margins = self.contentsMargins()
        height = (lines * self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()
                  + margins.top() + margins.bottom())
        self.setFixedHeight(int(min(max(height, INPUT_MIN_HEIGHT), INPUT_MAX_HEIGHT)))

    def keyPressEvent(self, event):
        key = event.key()
        keys = QtCore.Qt.Key
        name = "enter" if key in (keys.Key_Return, keys.Key_Enter) else "escape" if key == keys.Key_Escape else None
        shift = bool(event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        action = key_action(name, shift, self._composer.busy)
        if action == "send":
            self._composer.send()
        elif action == "newline":
            self.textCursor().insertText("\n")
        elif action == "stop":
            self._composer.stop()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def canInsertFromMimeData(self, source):
        return source.hasImage() or bool(accept_drop(source)) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        action, paths = paste_action(local_paths(source), source.hasImage(), self._composer.can_attach)
        if action == "files":
            self._composer.files(paths)
        elif action == "image":
            self._composer.paste_image(source.imageData())
        else:
            super().insertFromMimeData(source)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._composer.set_focused(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._composer.set_focused(False)


class Composer(QtWidgets.QWidget):
    """Command bar, selection chip, message card (attachments, input, Send/Stop) and hint line.

    Callbacks in: on_send(text) -> bool (the input is cleared only on True), on_stop(), on_screenshot(),
    on_markup(), on_attach(), on_add_note(), on_paste_image(name, png_bytes), on_files(paths),
    on_open_attachment(index), on_remove_attachment(index).
    Setters out: set_busy, set_can_send, set_can_attach, set_attachments, set_selection, set_drop_active."""

    def __init__(self, on_send, on_stop, on_screenshot, on_markup, on_attach, on_add_note, on_paste_image,
                 on_files, on_open_attachment, on_remove_attachment, parent=None):
        super().__init__(parent)
        self._on_send, self._on_stop = on_send, on_stop
        self._on_paste_image, self._on_files = on_paste_image, on_files
        self._on_open_attachment, self._on_remove_attachment = on_open_attachment, on_remove_attachment
        commands = {"on_screenshot": on_screenshot, "on_markup": on_markup, "on_attach": on_attach,
                    "on_add_note": on_add_note}
        self.busy, self.can_send, self.can_attach = False, True, True
        self._paste_names = PasteNames()
        self._remove_buttons = []
        self._tokens = None

        # The stylesheet goes on this body, not on the composer: a widget with its own stylesheet gets its
        # pre-stylesheet palette back on every re-polish, which would hide palette changes from _apply_theme.
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        outer.addWidget(self._body)
        layout = QtWidgets.QVBoxLayout(self._body)
        layout.setContentsMargins(10, 6, 10, 8)
        layout.setSpacing(6)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(6)
        self._commands = []
        for attribute, label, description, icon, callback in COMMANDS:
            button = QtWidgets.QToolButton()
            button.setObjectName("command")
            button.setText(label)
            button.setAccessibleName(label)
            button.setToolTip("%s: %s" % (label, description))
            button.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setFixedSize(32, 32)
            button.setIconSize(QtCore.QSize(18, 18))
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda *_, run=commands[callback]: run())
            setattr(self, attribute, button)
            self._commands.append((button, icon))
            bar.addWidget(button)
        bar.addStretch(1)
        self.selection_chip = QtWidgets.QFrame()
        self.selection_chip.setObjectName("selectionChip")
        chip_layout = QtWidgets.QHBoxLayout(self.selection_chip)
        chip_layout.setContentsMargins(8, 2, 10, 2)
        chip_layout.setSpacing(5)
        self._selection_icon = QtWidgets.QLabel()
        self.selection_text = QtWidgets.QLabel()
        self.selection_text.setObjectName("selectionText")
        self.selection_text.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        chip_layout.addWidget(self._selection_icon)
        chip_layout.addWidget(self.selection_text)
        self.selection_chip.hide()
        bar.addWidget(self.selection_chip)
        layout.addLayout(bar)

        self.card = QtWidgets.QFrame()
        self.card.setObjectName("card")
        card_layout = QtWidgets.QVBoxLayout(self.card)
        card_layout.setContentsMargins(8, 8, 8, 6)
        card_layout.setSpacing(6)
        self.attachments = QtWidgets.QWidget()
        self.attachments.setObjectName("attachments")
        self._attachment_layout = FlowLayout(self.attachments)
        self.attachments.hide()
        card_layout.addWidget(self.attachments)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.input = PromptEdit(self)
        row.addWidget(self.input, 1)
        self.send_button = QtWidgets.QToolButton()
        self.send_button.setObjectName("send")
        self.send_button.setFixedSize(36, 36)
        self.send_button.setIconSize(QtCore.QSize(18, 18))
        self.send_button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self._send_or_stop)
        row.addWidget(self.send_button, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        card_layout.addLayout(row)
        layout.addWidget(self.card)

        self.hint = QtWidgets.QLabel(HINT)
        self.hint.setObjectName("hint")
        self.hint.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        _smaller_font(self.hint, 1)
        layout.addWidget(self.hint)

        self.drop_overlay = QtWidgets.QFrame(self._body)
        self.drop_overlay.setObjectName("dropOverlay")
        self.drop_overlay.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        overlay_layout = QtWidgets.QVBoxLayout(self.drop_overlay)
        overlay_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._drop_icon = QtWidgets.QLabel()
        self._drop_icon.setObjectName("dropIcon")
        drop_title = QtWidgets.QLabel(DROP_TEXT)
        drop_title.setObjectName("dropTitle")
        drop_detail = QtWidgets.QLabel(DROP_DETAIL)
        drop_detail.setObjectName("dropDetail")
        for widget in (self._drop_icon, drop_title, drop_detail):
            widget.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            overlay_layout.addWidget(widget)
        self.drop_overlay.hide()

        self.drop_filter = FileDropFilter(self.files, self.set_drop_active, lambda: self.can_attach, self)
        for widget in (self, self.input, self.input.viewport()):
            self.drop_filter.install(widget)

        self._apply_theme()
        self._update_send_button()

    # Setters

    def set_busy(self, busy):
        self.busy = bool(busy)
        self._update_send_button()

    def set_can_send(self, can_send):
        self.can_send = bool(can_send)
        self._update_send_button()

    def set_can_attach(self, can_attach):
        self.can_attach = bool(can_attach)
        for attribute in ATTACH_COMMANDS:
            getattr(self, attribute).setEnabled(self.can_attach)

    def set_attachments(self, attachments):
        """Show the pending attachments: [{name, mimeType, png: bytes or None, size (optional)}]."""
        while self._attachment_layout.count():
            widget = self._attachment_layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self._remove_buttons = []
        for index, attachment in enumerate(attachments):
            view = attachment_view(attachment)
            if view["kind"] == "thumbnail":
                widget = self._thumbnail(index, view, attachment["png"])
            else:
                widget = self._chip(index, view)
            self._attachment_layout.addWidget(widget)
        self.attachments.setVisible(bool(attachments))
        self._paint_icons()

    def set_selection(self, text):
        label = selection_label(text)
        metrics = self.selection_text.fontMetrics()
        self.selection_text.setText(metrics.elidedText(label, QtCore.Qt.TextElideMode.ElideRight, 200))
        self.selection_chip.setToolTip("%s\n%s" % (label, SELECTION_TOOLTIP) if label else "")
        self.selection_chip.setVisible(bool(label))

    def set_drop_active(self, active):
        self.drop_overlay.setVisible(bool(active))
        if active:
            self.drop_overlay.setGeometry(self.rect().adjusted(6, 6, -6, -6))
            self.drop_overlay.raise_()

    # Actions (also used by PromptEdit)

    def send(self):
        if self.busy or not self.can_send:
            return
        if self._on_send(self.input.toPlainText()):
            self.input.clear()

    def stop(self):
        self._on_stop()

    def files(self, paths):
        if self.can_attach and paths:
            self._on_files(list(paths))

    def paste_image(self, image):
        """Attach pasted image data (a QImage or QPixmap) as PNG bytes named pasted-N.png."""
        if isinstance(image, QtGui.QPixmap):
            image = image.toImage()
        if not isinstance(image, QtGui.QImage) or image.isNull():
            return
        self._on_paste_image(self._paste_names.next(), _png(image))

    def set_focused(self, focused):
        self.card.setProperty("focused", bool(focused))
        _repolish(self.card)

    # Internals

    def _send_or_stop(self):
        if self.busy:
            self.stop()
        else:
            self.send()

    def _update_send_button(self):
        state = send_button(self.busy, self.can_send)
        button = self.send_button
        button.setEnabled(state["enabled"])
        button.setToolTip(state["tooltip"])
        button.setAccessibleName(state["tooltip"])
        button.setProperty("busy", state["busy"])
        _repolish(button)
        self._paint_icons()

    def _thumbnail(self, index, view, png):
        item = QtWidgets.QWidget()
        item.setFixedSize(THUMB_WIDTH + REMOVE_SIZE // 2, REMOVE_SIZE // 2 + THUMB_HEIGHT + 16)
        thumb = QtWidgets.QToolButton(item)
        thumb.setObjectName("thumb")
        thumb.setGeometry(0, REMOVE_SIZE // 2, THUMB_WIDTH, THUMB_HEIGHT)
        thumb.setToolTip(view["tooltip"])
        thumb.setAccessibleName(view["tooltip"])
        thumb.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        pixmap = QtGui.QPixmap()
        if pixmap.loadFromData(png):
            ratio = self.devicePixelRatioF()
            width, height = round((THUMB_WIDTH - 2) * ratio), round((THUMB_HEIGHT - 2) * ratio)
            pixmap = pixmap.scaled(width, height, QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   QtCore.Qt.TransformationMode.SmoothTransformation)
            pixmap = pixmap.copy((pixmap.width() - width) // 2, (pixmap.height() - height) // 2, width, height)
            pixmap.setDevicePixelRatio(ratio)
            thumb.setIcon(QtGui.QIcon(pixmap))
            thumb.setIconSize(QtCore.QSize(THUMB_WIDTH - 2, THUMB_HEIGHT - 2))
        thumb.clicked.connect(lambda *_, i=index: self._on_open_attachment(i))
        remove = self._remove_button(index, view, item)
        remove.move(THUMB_WIDTH + REMOVE_SIZE // 2 - REMOVE_SIZE, 0)
        remove.raise_()
        name = QtWidgets.QLabel(item)
        name.setObjectName("attachmentName")
        _smaller_font(name, 1.5)
        name.setText(name.fontMetrics().elidedText(view["name"], QtCore.Qt.TextElideMode.ElideMiddle, THUMB_WIDTH))
        name.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        name.setGeometry(0, REMOVE_SIZE // 2 + THUMB_HEIGHT + 1, THUMB_WIDTH, 15)
        return item

    def _chip(self, index, view):
        item = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(item)
        outer.setContentsMargins(0, REMOVE_SIZE // 2, 0, 0)  # level with the thumbnails
        chip = QtWidgets.QFrame()
        chip.setObjectName("chip")
        chip.setFixedHeight(THUMB_HEIGHT)
        chip.setToolTip(view["tooltip"])
        row = QtWidgets.QHBoxLayout(chip)
        row.setContentsMargins(9, 0, 5, 0)
        row.setSpacing(6)
        badge = QtWidgets.QLabel(view["badge"])
        badge.setObjectName("badge")
        _smaller_font(badge, 2.5)
        row.addWidget(badge, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        text = QtWidgets.QVBoxLayout()
        text.setSpacing(0)
        text.addStretch(1)
        name = QtWidgets.QLabel()
        name.setObjectName("chipName")
        name.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        name.setText(name.fontMetrics().elidedText(view["name"], QtCore.Qt.TextElideMode.ElideMiddle, 160))
        text.addWidget(name)
        if view["size"]:
            size = QtWidgets.QLabel(view["size"])
            size.setObjectName("chipSize")
            _smaller_font(size, 1)
            text.addWidget(size)
        text.addStretch(1)
        row.addLayout(text)
        row.addWidget(self._remove_button(index, view))
        outer.addWidget(chip)
        return item

    def _remove_button(self, index, view, parent=None):
        remove = QtWidgets.QToolButton(parent)
        remove.setObjectName("remove")
        remove.setFixedSize(REMOVE_SIZE, REMOVE_SIZE)
        remove.setIconSize(QtCore.QSize(10, 10))
        remove.setToolTip(view["remove_tooltip"])
        remove.setAccessibleName(view["remove_tooltip"])
        remove.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        remove.clicked.connect(lambda *_, i=index: self._on_remove_attachment(i))
        self._remove_buttons.append(remove)
        return remove

    def _icon_pixmap(self, name, color, size):
        return icon_pixmap(name, color, size, self.devicePixelRatioF())

    def _icon(self, name, color, size):
        return QtGui.QIcon(self._icon_pixmap(name, color, size))

    def _paint_icons(self):
        """Draw every icon in the current theme colors."""
        t = self._tokens
        if t is None:
            return
        for button, icon in self._commands:
            button.setIcon(self._icon(icon, t["button_text"], 18))
        if self.busy:  # the stop square takes the card's color over the error tint
            self.send_button.setIcon(self._icon("stop", t["base"], 18))
        else:
            self.send_button.setIcon(self._icon("send", t["accent_text"], 18))
        for remove in self._remove_buttons:
            remove.setIcon(self._icon("remove", t["text"], 10))
        self._selection_icon.setPixmap(self._icon_pixmap("selection", t["accent"], 14))
        self._drop_icon.setPixmap(self._icon_pixmap("drop", t["accent"], 40))

    def _apply_theme(self):
        tokens = theme.tokens(theme.palette_roles(self.palette()))
        qss = stylesheet(tokens)
        if qss == self._body.styleSheet():
            return
        self._tokens = tokens
        self._body.setStyleSheet(qss)
        self._paint_icons()

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.drop_overlay.isVisible():
            self.drop_overlay.setGeometry(self.rect().adjusted(6, 6, -6, -6))
