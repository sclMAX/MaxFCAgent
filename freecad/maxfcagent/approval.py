# SPDX-License-Identifier: LGPL-3.0-only
"""The dialog that asks the user before a tool uses a folder (S6, odd/tasks/release-0.1.md). ``path_policy`` decides
when to ask and how long an answer lasts; here is only the question. Qt is imported when the dialog is shown.
"""

import time
import unicodedata

from .i18n import translate

ONCE, CHAT = "once", "chat"  # the answers that allow; anything else does not
LATE, ENDED = "late", "ended"  # why there is no answer: no time left, or nobody left to answer to
# Seconds from the start of the tool call until its dialog closes without an answer: less than the 60 after which MCP
# clients usually give a call up, and than the MCP server's own CALL_TIMEOUT (120), so that no tool runs after that.
ASK_SECONDS = 50
CHECK_MS = 250  # between two looks at the time and the client while the dialog is open

# Characters that look blank although their category (Unicode's) does not say so: joiners, Hangul fillers, the empty
# Braille pattern and the variation selectors.
_BLANK = {"\u034f", "\u115f", "\u1160", "\u2800", "\u3164", "\uffa0", *map(chr, range(0xFE00, 0xFE10))}

_open = {"dialog": None}


def visible(text):
    """``text`` with the characters that do not show, or change how the rest shows (control and direction marks, line
    separators, bytes that are not UTF-8) or look blank without being a plain space, as their code."""
    return "".join(
        char if char == " " or unicodedata.category(char)[0] not in "CZ" and char not in _BLANK
        else ("\\x%02x" if ord(char) < 256 else "\\u%04x" if ord(char) < 65536 else "\\U%08x") % ord(char)
        for char in text)


def ask(path, folder, write, started):
    """``ONCE``, ``CHAT`` or None (a no): whether the user lets the tools read (``write`` false) or write ``path``, in
    the folder ``folder`` (real paths). ``LATE`` when the call, which began at ``started`` (``time.monotonic``), has no
    time left, and ``ENDED`` when its client is gone, before the question or by the time it is allowed."""

    def over():
        if time.monotonic() - started >= ASK_SECONDS:
            return LATE
        return ENDED if _client_gone() else None

    reason = over()
    if reason is not None:
        return reason
    answer = _show(path, folder, write, over)
    return (over() or answer) if answer in (ONCE, CHAT) else answer


def close():
    """Close the dialog, if one is open, as "do not allow"."""
    if _open["dialog"] is not None:
        _open["dialog"].reject()


def _client_gone():
    from . import gui_bridge  # needs Qt

    return gui_bridge.client_gone()


def _show(path, folder, write, over):
    """The answer of the modal dialog: None unless the user clicks one of the two that allow. It closes by itself once
    ``over()`` gives a reason, which is then the answer."""
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets

    def label(text):
        widget = QtWidgets.QLabel(text)
        widget.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        widget.setWordWrap(True)
        layout.addWidget(widget)

    def path_box(text):  # wraps and scrolls, so the whole path can be read whatever its length
        box = QtWidgets.QPlainTextEdit(visible(text))
        box.setReadOnly(True)
        box.setWordWrapMode(QtGui.QTextOption.WrapMode.WrapAnywhere)
        box.setFixedHeight(4 * box.fontMetrics().lineSpacing())
        layout.addWidget(box)

    def button(text, role, clicked):
        made = buttons.addButton(text, role)
        made.setAutoDefault(False)
        made.clicked.connect(clicked)
        return made

    dialog = QtWidgets.QDialog(Gui.getMainWindow())
    dialog.setWindowTitle("MaxFCAgent")
    dialog.setMinimumWidth(520)
    layout = QtWidgets.QVBoxLayout(dialog)
    label(translate("MaxFCAgent", "An agent wants to WRITE here:") if write else
          translate("MaxFCAgent", "An agent wants to READ this:"))
    path_box(path)
    label(translate("MaxFCAgent", "You can also allow this whole folder, with its subfolders, until this chat ends "
                                  "or the agent bridge stops:"))
    path_box(folder)
    answers = []

    def allow(answer):
        answers.append(answer)
        dialog.accept()

    def look():
        reason = over()
        if reason is not None:
            answers.append(reason)
            dialog.reject()

    buttons = QtWidgets.QDialogButtonBox()
    roles = QtWidgets.QDialogButtonBox.ButtonRole
    button(translate("MaxFCAgent", "Allow once"), roles.AcceptRole, lambda: allow(ONCE))
    button(translate("MaxFCAgent", "Allow this folder for this chat"), roles.AcceptRole, lambda: allow(CHAT))
    deny = button(translate("MaxFCAgent", "Do not allow"), roles.RejectRole, dialog.reject)
    deny.setDefault(True)
    layout.addWidget(buttons)
    deny.setFocus()  # once it is in the dialog, or the first path box gets the focus
    timer = QtCore.QTimer(dialog)
    timer.timeout.connect(look)
    timer.start(CHECK_MS)
    _open["dialog"] = dialog
    try:
        dialog.exec()
    finally:
        _open["dialog"] = None
        timer.stop()
        dialog.deleteLater()
    return answers[0] if answers else None
