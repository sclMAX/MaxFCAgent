# SPDX-License-Identifier: LGPL-3.0-only
"""The chat transcript as bubbles (S2, S5): user and agent messages, tool groups, info and error lines,
permission cards and the working indicator.

The widget knows nothing of the controller: the dock feeds it ``set_entries``, ``set_permissions``,
``set_busy_since`` and ``set_agent_label`` and passes the ``on_undo`` and ``on_permission`` callbacks.
Its decisions (grouping, summaries, elapsed time, what changed) are the Qt-free functions below.
Colors come only from chat/theme.py and follow the palette (S6).
"""

import base64
import binascii
import collections
import math
import time

from PySide import QtCore, QtGui, QtWidgets

from ..i18n import translate
from . import theme

DONE, RUNNING, FAILED = "done", "running", "failed"
BOTTOM_SLACK = 4  # pixels from the end that still count as "at the bottom"
THUMB_WIDTH, THUMB_HEIGHT = 64, 40
USER_WIDTH, OTHER_WIDTH = 0.85, 0.94  # bubble maximum widths, as a share of the view
TICK_MS = 1000

Diff = collections.namedtuple("Diff", "update replace append remove")


# Qt-free decisions


def _text(value):
    return value if isinstance(value, str) else ""


def _attachments(value):
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple((_text(a.get("name")), _text(a.get("mimeType")), a.get("data") if isinstance(a.get("data"), str)
                  else None) for a in value if isinstance(a, dict))


def _step(entry):
    command = entry.get("command")
    label = command if isinstance(command, str) and command else (
        _text(entry.get("title")) or translate("MaxFCAgent", "tool call"))
    return label, _text(entry.get("status")) or "pending"


def render_items(entries):
    """One render item per bubble or line: snapshots of the transcript entries, with consecutive tool
    entries folded into one ``tools`` group keyed by its first tool call id (else its position)."""
    items = []
    for index, entry in enumerate(entries):
        kind = entry.get("kind")
        if kind == "tool":
            if items and items[-1]["kind"] == "tools":  # the previous entry was a tool too
                items[-1]["steps"] += (_step(entry),)
                continue
            call_id = entry.get("id")
            items.append({"kind": "tools", "key": str(call_id) if call_id is not None else "group-%d" % index,
                          "steps": (_step(entry),)})
            continue
        text = _text(entry.get("text"))
        if kind == "user":
            items.append({"kind": "user", "text": text, "attachments": _attachments(entry.get("attachments")),
                          "selection": _text(entry.get("selection"))})
        elif kind in ("agent", "error"):
            items.append({"kind": kind, "text": text})
        else:
            items.append({"kind": "info", "text": text})
    return items


def step_symbol(status):
    """(symbol, state) of one tool step."""
    if status == "completed":
        return "✓", DONE
    if status == "failed":
        return "✗", FAILED
    return "◌", RUNNING


def group_summary(steps):
    """(text, [(part, state), ...]) of a tool group: running while any step runs, else how many steps passed and
    failed, each part in its own state's color ("38 ✓" green, "6 ✗" red)."""
    states = [step_symbol(status)[1] for _, status in steps]
    count = len(steps)
    text = (translate("MaxFCAgent", "⚙ %d step") if count == 1 else translate("MaxFCAgent", "⚙ %d steps")) % count
    if RUNNING in states:
        return text, [(translate("MaxFCAgent", "◌ running"), RUNNING)]
    if FAILED in states:
        done = states.count(DONE)
        failed = ("%d ✗" % states.count(FAILED), FAILED)
        return text, [("%d ✓" % done, DONE), failed] if done else [failed]
    return text, [("✓", DONE)]


def format_elapsed(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "%d s" % seconds
    return "%d min %02d s" % divmod(seconds, 60)


def working_text(seconds):
    return translate("MaxFCAgent", "working… %s · Esc stops") % format_elapsed(seconds)


def diff_items(old, new):
    """Which rows to update in place, replace (another kind), append and remove, by index."""
    common = min(len(old), len(new))
    update = [i for i in range(common) if old[i] != new[i] and old[i]["kind"] == new[i]["kind"]]
    replace = [i for i in range(common) if old[i]["kind"] != new[i]["kind"]]
    return Diff(update, replace, list(range(common, len(new))), list(range(common, len(old))))


def undo_index(items, can_undo, busy):
    """The index of the agent bubble that carries "↶ undo", or None."""
    if not can_undo or busy:
        return None
    return next((i for i in range(len(items) - 1, -1, -1) if items[i]["kind"] == "agent"), None)


def permission_role(kind):
    """How an ACP permission option's button looks: primary, deny or plain."""
    if kind == "allow_once":
        return "primary"
    if isinstance(kind, str) and kind.startswith("reject"):
        return "deny"
    return "plain"


def is_at_bottom(value, maximum):
    return value >= maximum - BOTTOM_SLACK


def _rgba(hex_color, alpha):
    return "rgba(%d, %d, %d, %d)" % (int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16),
                                     round(alpha * 255))


def stylesheet(t, point_size):
    """The transcript's QSS from theme tokens ``t``; ``point_size`` is the widget's font size."""
    small = "%.1fpt" % (point_size * 0.9)
    return """
QFrame#transcriptContent {{ background: {base}; }}
QFrame#userBubble {{ background: {user_bubble}; border-radius: 12px; border-bottom-right-radius: 4px; }}
QLabel#userWho {{ color: {text}; font-weight: bold; font-size: {small}; }}
QLabel#userText, QLabel#agentText {{ color: {text}; background: transparent; }}
QLabel#agentWho {{ color: {muted}; font-size: {small}; }}
QFrame#agentBubble, QFrame#workingBubble {{ background: {agent_bubble}; border: 1px solid {border};
    border-radius: 12px; border-top-left-radius: 4px; }}
QLabel#chip {{ color: {text}; background: {code_bg}; border-radius: 8px; padding: 1px 7px; font-size: {small}; }}
QLabel#thumb {{ border: 1px solid {border}; border-radius: 4px; background: {code_bg}; }}
QFrame#groupHeader {{ background: {agent_bubble}; border: 1px solid {border}; border-radius: 10px; }}
QFrame#groupHeader:hover, QFrame#groupHeader:focus {{ border-color: {accent}; }}
QLabel#groupText, QLabel#chevron {{ color: {text}; font-size: {small}; }}
QFrame#steps {{ background: {agent_bubble}; border: 1px solid {border}; border-radius: 8px; }}
QLabel#stepCmd {{ color: {text}; }}
QLabel[state="done"] {{ color: {success}; }}
QLabel[state="running"] {{ color: {warning}; }}
QLabel[state="failed"] {{ color: {error}; }}
QLabel#info {{ color: {muted}; font-size: {small}; }}
QLabel#error {{ color: {error}; background: {error_bg}; border: 1px solid {error_line}; border-radius: 10px;
    padding: 5px 10px; }}
QFrame#permCard {{ background: {warning_bg}; border: 1px solid {warning}; border-radius: 12px; }}
QLabel#permTitle {{ color: {text}; }}
QLabel#working {{ color: {warning}; }}
QPushButton[role="primary"] {{ background: {accent}; color: {accent_text}; border: 1px solid {accent};
    border-radius: 10px; padding: 3px 12px; }}
QPushButton[role="plain"] {{ background: {button}; color: {button_text}; border: 1px solid {border};
    border-radius: 10px; padding: 3px 12px; }}
QPushButton[role="deny"] {{ background: transparent; color: {error}; border: 1px solid {error};
    border-radius: 10px; padding: 3px 12px; }}
QPushButton#undoLink {{ background: {agent_bubble}; color: {text}; border: 1px solid {border};
    border-radius: 8px; padding: 1px 10px; font-size: {small}; }}
QPushButton[role]:hover, QPushButton#undoLink:hover {{ border-color: {accent}; }}
""".format(small=small, error_bg=_rgba(t["error"], 0.10), error_line=_rgba(t["error"], 0.5),
           warning_bg=_rgba(t["warning"], 0.10), **t)


# Widgets


def _label(text="", name=None, fmt=None):
    """A QLabel; plain text unless ``fmt`` says otherwise, so entry text is never read as markup."""
    label = QtWidgets.QLabel()
    label.setTextFormat(fmt or QtCore.Qt.TextFormat.PlainText)
    label.setText(text)
    if name:
        label.setObjectName(name)
    return label


def _set_state(label, state):
    """Set the ``state`` property that picks the label's color, re-polishing it when it changed."""
    if label.property("state") != state:
        label.setProperty("state", state)
        label.style().unpolish(label)
        label.style().polish(label)


def _fit(label, max_width, extra):
    """Let a word-wrapped label take its text's natural width plus ``extra``, up to ``max_width``: Qt's
    size hint for a wrapped label is much narrower, which squeezes short messages into tall columns."""
    if label.textFormat() == QtCore.Qt.TextFormat.MarkdownText:
        document = QtGui.QTextDocument()
        document.setDefaultFont(label.font())
        document.setMarkdown(label.text())
        natural = document.idealWidth()
    else:
        metrics = label.fontMetrics()
        natural = max((metrics.horizontalAdvance(line) for line in label.text().splitlines()), default=0)
    label.setMinimumWidth(max(0, min(math.ceil(natural) + extra, max_width)))


def _selectable(label):
    label.setWordWrap(True)
    label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def _box(layout_class, widget, margins=(0, 0, 0, 0), spacing=4):
    layout = layout_class(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


class _UserRow(QtWidgets.QFrame):
    def __init__(self):
        super().__init__()
        row = _box(QtWidgets.QHBoxLayout, self)
        row.addStretch(1)
        self.bubble = QtWidgets.QFrame()
        self.bubble.setObjectName("userBubble")
        row.addWidget(self.bubble)
        column = _box(QtWidgets.QVBoxLayout, self.bubble, (11, 7, 11, 7), 2)
        column.addWidget(_label(translate("MaxFCAgent", "You"), "userWho"))
        self.text = _selectable(_label(name="userText"))
        column.addWidget(self.text)
        self.meta = QtWidgets.QFrame()
        self.meta_layout = _box(QtWidgets.QHBoxLayout, self.meta, (0, 4, 0, 0), 5)
        column.addWidget(self.meta)

    def set_max_width(self, width):
        self.bubble.setMaximumWidth(int(width * USER_WIDTH))
        _fit(self.text, self.bubble.maximumWidth() - 22, 2)

    def update_item(self, item):
        self.text.setText(item["text"])
        self.text.setVisible(bool(item["text"]))
        _fit(self.text, self.bubble.maximumWidth() - 22, 2)
        while self.meta_layout.count():
            widget = self.meta_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        for name, mime, data in item["attachments"]:
            self.meta_layout.addWidget(_thumbnail(name, mime, data))
        if item["selection"]:
            chip = _label("⌖ " + item["selection"], "chip")
            chip.setToolTip(translate("MaxFCAgent", "The FreeCAD selection sent with this message"))
            self.meta_layout.addWidget(chip)
        self.meta_layout.addStretch(1)
        self.meta.setVisible(bool(item["attachments"] or item["selection"]))


def _thumbnail(name, mime, data):
    """A thumbnail of an image attachment, else a named chip (PDFs, or image data that does not decode)."""
    if data is not None and mime.startswith("image/"):
        pixmap = QtGui.QPixmap()
        try:
            loaded = pixmap.loadFromData(base64.b64decode(data, validate=True))
        except (binascii.Error, ValueError):
            loaded = False
        if loaded:
            thumb = _label(name="thumb")
            thumb.setPixmap(pixmap.scaled(THUMB_WIDTH, THUMB_HEIGHT, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                          QtCore.Qt.TransformationMode.SmoothTransformation))
            thumb.setToolTip(name)
            return thumb
    chip = _label(("PDF " if mime == "application/pdf" else "") + name, "chip")
    chip.setToolTip(name)
    return chip


class _AgentRow(QtWidgets.QFrame):
    def __init__(self, on_undo):
        super().__init__()
        column = _box(QtWidgets.QVBoxLayout, self, spacing=2)
        self.who = _label(name="agentWho")
        self.who.setContentsMargins(4, 0, 0, 0)
        column.addWidget(self.who)
        row = _box(QtWidgets.QHBoxLayout, None)
        self.bubble = QtWidgets.QFrame()
        self.bubble.setObjectName("agentBubble")
        _box(QtWidgets.QVBoxLayout, self.bubble, (12, 8, 12, 8))
        self.text = _label(name="agentText", fmt=QtCore.Qt.TextFormat.MarkdownText)
        self.text.setWordWrap(True)
        self.text.setOpenExternalLinks(True)
        self.text.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextBrowserInteraction)
        self.bubble.layout().addWidget(self.text)
        row.addWidget(self.bubble)
        row.addStretch(1)
        column.addLayout(row)
        self.undo = QtWidgets.QPushButton(translate("MaxFCAgent", "↶ undo"))
        self.undo.setObjectName("undoLink")
        self.undo.setToolTip(translate("MaxFCAgent", "Undo every step the last agent turn left, together"))
        self.undo.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.undo.clicked.connect(lambda *_: on_undo())
        undo_row = _box(QtWidgets.QHBoxLayout, None)
        undo_row.setContentsMargins(6, 3, 0, 0)
        undo_row.addWidget(self.undo)
        undo_row.addStretch(1)
        column.addLayout(undo_row)
        self.undo.hide()

    def set_max_width(self, width):
        self.bubble.setMaximumWidth(int(width * OTHER_WIDTH))
        _fit(self.text, self.bubble.maximumWidth() - 26, 4)

    def set_label(self, text):
        self.who.setText(text)
        self.who.setVisible(bool(text))

    def update_item(self, item):
        self.text.setText(item["text"])
        _fit(self.text, self.bubble.maximumWidth() - 26, 4)


class _GroupHeader(QtWidgets.QFrame):
    """The "⚙ N steps ✓" row; a click, Space or Enter toggles the steps."""

    def __init__(self, on_toggle):
        super().__init__()
        self.setObjectName("groupHeader")
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover)
        self._on_toggle = on_toggle
        row = _box(QtWidgets.QHBoxLayout, self, (8, 3, 10, 3), 6)
        self.chevron = _label("▸", "chevron")
        self.text = _label(name="groupText")
        self.parts = [_label(), _label()]  # the group_summary parts, e.g. "38 ✓" (green) and "6 ✗" (red)
        for widget in [self.chevron, self.text] + self.parts:
            row.addWidget(widget)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._on_toggle()
            event.accept()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Space, QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            self._on_toggle()
            event.accept()
        else:
            super().keyPressEvent(event)


class _ToolsRow(QtWidgets.QFrame):
    def __init__(self, on_toggle):
        super().__init__()
        self.key = None
        column = _box(QtWidgets.QVBoxLayout, self, spacing=5)
        row = _box(QtWidgets.QHBoxLayout, None)
        self.header = _GroupHeader(lambda: on_toggle(self.key))
        row.addWidget(self.header)
        row.addStretch(1)
        column.addLayout(row)
        self.steps = QtWidgets.QFrame()
        self.steps.setObjectName("steps")
        self.steps_layout = _box(QtWidgets.QGridLayout, self.steps, (10, 6, 10, 6), 4)
        self.steps_layout.setColumnStretch(1, 1)
        column.addWidget(self.steps)
        self._step_labels = []  # (symbol, command) per step, reused by index
        self.set_expanded(False)

    def set_max_width(self, width):
        self.steps.setMaximumWidth(int(width * OTHER_WIDTH))

    def set_expanded(self, expanded):
        self.steps.setVisible(expanded)
        self.header.chevron.setText("▾" if expanded else "▸")
        self.header.setAccessibleName(translate("MaxFCAgent", "Tool steps, expanded") if expanded
                                      else translate("MaxFCAgent", "Tool steps, collapsed"))

    def update_item(self, item):
        self.key = item["key"]
        text, parts = group_summary(item["steps"])
        self.header.text.setText(text)
        for index, label in enumerate(self.header.parts):
            part, state = parts[index] if index < len(parts) else ("", None)
            label.setText(part)
            label.setVisible(bool(part))
            _set_state(label, state)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        while len(self._step_labels) < len(item["steps"]):
            row = len(self._step_labels)
            sign, command = _label(), _selectable(_label(name="stepCmd"))
            command.setFont(mono)
            self.steps_layout.addWidget(sign, row, 0, QtCore.Qt.AlignmentFlag.AlignTop)
            self.steps_layout.addWidget(command, row, 1)
            self._step_labels.append((sign, command))
        while len(self._step_labels) > len(item["steps"]):
            for widget in self._step_labels.pop():
                self.steps_layout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        for (sign, command), (label, status) in zip(self._step_labels, item["steps"]):
            symbol, state = step_symbol(status)
            sign.setText(symbol)
            _set_state(sign, state)
            command.setText(label)
            command.setToolTip(status)


class _LineRow(QtWidgets.QFrame):
    """An info line (centered, muted) or an error line (error-tinted, rounded)."""

    def __init__(self, kind):
        super().__init__()
        row = _box(QtWidgets.QHBoxLayout, self)
        self.kind = kind
        self.text = _selectable(_label(name=kind))
        if kind == "info":
            self.text.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
            row.addWidget(self.text)
        else:
            row.addWidget(self.text)
            row.addStretch(1)

    def set_max_width(self, width):
        if self.kind == "error":
            self.text.setMaximumWidth(int(width * OTHER_WIDTH))
            _fit(self.text, self.text.maximumWidth(), 24)

    def update_item(self, item):
        self.text.setText(("⚠ " if self.kind == "error" else "") + item["text"])
        if self.kind == "error":
            _fit(self.text, self.text.maximumWidth(), 24)


class Transcript(QtWidgets.QScrollArea):
    """The conversation, one bubble widget per render item, updated incrementally.

    ``on_undo()`` runs when "↶ undo" is clicked; ``on_permission(request_id, option_id)`` when a permission
    option is chosen.
    """

    def __init__(self, on_undo, on_permission, parent=None):
        super().__init__(parent)
        self.setObjectName("transcript")
        self._on_undo, self._on_permission = on_undo, on_permission
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QtWidgets.QFrame()
        content.setObjectName("transcriptContent")
        self._layout = _box(QtWidgets.QVBoxLayout, content, (10, 10, 10, 14), 8)
        self._rows = []
        self._items = []
        self._expanded = set()  # keys of the tool groups the user expanded
        self._can_undo = False
        self._busy_since = None
        self._agent_label = translate("MaxFCAgent", "Agent")
        self._permissions = ()
        self._permission_box = QtWidgets.QFrame()
        self._permission_layout = _box(QtWidgets.QVBoxLayout, self._permission_box, spacing=8)
        self._layout.addWidget(self._permission_box)
        self._working_row = QtWidgets.QFrame()
        working_layout = _box(QtWidgets.QHBoxLayout, self._working_row)
        working_bubble = QtWidgets.QFrame()
        working_bubble.setObjectName("workingBubble")
        self._working = _label(name="working")
        _box(QtWidgets.QHBoxLayout, working_bubble, (12, 6, 12, 6)).addWidget(self._working)
        working_layout.addWidget(working_bubble)
        working_layout.addStretch(1)
        self._working_row.hide()
        self._layout.addWidget(self._working_row)
        self._layout.addStretch(1)
        self.setWidget(content)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._stick = True
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._scrolled)
        bar.rangeChanged.connect(self._range_changed)
        self._apply_style()

    # Setters

    def set_entries(self, entries, can_undo):
        """Show ``entries`` (the controller's transcript), touching only the rows that changed."""
        items = render_items(entries)
        diff = diff_items(self._items, items)
        for index in reversed(diff.remove):
            self._take_row(index)
        for index in diff.replace:
            self._take_row(index)
            self._insert_row(index, items[index])
        for index in diff.update:
            self._update_row(self._rows[index], items[index])
        for index in diff.append:
            self._insert_row(index, items[index])
        self._items = items
        self._can_undo = can_undo
        self._show_undo()

    def set_permissions(self, permissions):
        """Show one card per pending request: ``{request_id: {"title", "options": [{optionId, name, kind}]}}``."""
        snapshot = tuple((request_id, _text(entry.get("title")), tuple(
            (o.get("optionId"), _text(o.get("name")) or str(o.get("optionId")), o.get("kind"))
            for o in entry.get("options") or () if isinstance(o, dict) and isinstance(o.get("optionId"), str)))
            for request_id, entry in permissions.items())
        if snapshot == self._permissions:
            return
        self._permissions = snapshot
        while self._permission_layout.count():
            widget = self._permission_layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for request_id, title, options in snapshot:
            self._permission_layout.addWidget(self._permission_card(request_id, title, options))

    def set_busy_since(self, since):
        """``time.monotonic()`` when the running turn started, or None when idle."""
        self._busy_since = since
        self._working_row.setVisible(since is not None)
        if since is None:
            self._timer.stop()
        else:
            self._tick()
            if not self._timer.isActive():
                self._timer.start()
        self._show_undo()

    def set_agent_label(self, text):
        """The header above agent bubbles, such as "Claude · Opus 5.5"."""
        self._agent_label = text
        for row in self._rows:
            if isinstance(row, _AgentRow):
                row.set_label(text)
        for index in range(self._permission_layout.count()):
            card = self._permission_layout.itemAt(index).widget()
            card.who.setText(self._permission_header())

    # Qt events

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_style()
        super().changeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.viewport().width()
        for row in self._rows:
            row.set_max_width(width)

    # Internals

    def _apply_style(self):
        """Rebuild the stylesheet from this widget's palette. It goes on the content widget: a stylesheet on
        the scroll area itself would reset the palette it is built from."""
        qss = stylesheet(theme.tokens(theme.palette_roles(self.palette())),
                         QtGui.QFontInfo(self.font()).pointSizeF())
        content = self.widget()
        if qss != content.styleSheet():
            content.setStyleSheet(qss)

    def _make_row(self, kind):
        if kind == "user":
            return _UserRow()
        if kind == "agent":
            row = _AgentRow(self._on_undo)
            row.set_label(self._agent_label)
            return row
        if kind == "tools":
            return _ToolsRow(self._toggle)
        return _LineRow(kind)

    def _insert_row(self, index, item):
        row = self._make_row(item["kind"])
        row.set_max_width(self.viewport().width())
        self._update_row(row, item)
        self._rows.insert(index, row)
        self._layout.insertWidget(index, row)

    def _update_row(self, row, item):
        row.update_item(item)
        if isinstance(row, _ToolsRow):
            row.set_expanded(item["key"] in self._expanded)

    def _take_row(self, index):
        row = self._rows.pop(index)
        self._layout.removeWidget(row)
        row.hide()
        row.deleteLater()

    def _toggle(self, key):
        self._expanded.symmetric_difference_update({key})
        for row in self._rows:
            if isinstance(row, _ToolsRow) and row.key == key:
                row.set_expanded(key in self._expanded)

    def _show_undo(self):
        target = undo_index(self._items, self._can_undo, self._busy_since is not None)
        for index, row in enumerate(self._rows):
            if isinstance(row, _AgentRow):
                row.undo.setVisible(index == target)

    def _permission_header(self):
        return translate("MaxFCAgent", "%s asks permission") % (
            self._agent_label or translate("MaxFCAgent", "The agent"))

    def _permission_card(self, request_id, title, options):
        card = QtWidgets.QFrame()
        card.setObjectName("permCard")
        column = _box(QtWidgets.QVBoxLayout, card, (12, 8, 12, 8), 6)
        card.who = _label(self._permission_header(), "agentWho")
        column.addWidget(card.who)
        column.addWidget(_selectable(_label(title, "permTitle")))  # what the user approves is what they read
        buttons = _box(QtWidgets.QHBoxLayout, None, spacing=6)
        for option_id, name, kind in options:
            button = QtWidgets.QPushButton(name.replace("&", "&&"))  # a lone "&" would be a mnemonic
            button.setProperty("role", permission_role(kind))
            button.clicked.connect(lambda *_, r=request_id, o=option_id: self._on_permission(r, o))
            buttons.addWidget(button)
        buttons.addStretch(1)
        column.addLayout(buttons)
        return card

    def _tick(self):
        if self._busy_since is not None:
            self._working.setText("◌ " + working_text(time.monotonic() - self._busy_since))

    def _scrolled(self, value):
        self._stick = is_at_bottom(value, self.verticalScrollBar().maximum())

    def _range_changed(self, minimum, maximum):
        if self._stick:
            self.verticalScrollBar().setValue(maximum)
