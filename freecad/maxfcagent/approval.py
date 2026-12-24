# SPDX-License-Identifier: LGPL-3.0-only
"""The dialog that asks the user before a tool uses a folder (S6, odd/tasks/release-0.1.md). ``path_policy`` decides
when to ask and how long an answer lasts; here is only the question. Qt is imported when the dialog is shown.
"""

import time
import unicodedata

from .i18n import translate

ONCE, CHAT = "once", "chat"  # the answers that allow; anything else does not
# Seconds from the start of the tool call until its dialog closes as "do not allow": less than the MCP server's
# CALL_TIMEOUT (120), so no tool runs after the agent was told that the call failed.
ASK_SECONDS = 100
CHECK_MS = 250  # between two looks at the time and the client while the dialog is open

_open = {"dialog": None}


def visible(text):
    """``text`` with the characters that do not show, or change how the rest shows (control and direction marks, line
    separators, bytes that are not UTF-8), as their code."""
    return "".join(
        char if unicodedata.category(char)[0] != "C" and unicodedata.category(char) not in ("Zl", "Zp")
        else ("\\x%02x" if ord(char) < 256 else "\\u%04x" if ord(char) < 65536 else "\\U%08x") % ord(char)
        for char in text)


def ask(path, folder, write, started):
    """``ONCE``, ``CHAT`` or None: whether the user lets the tools read (``write`` false) or write ``path``, in the
    folder ``folder`` (real paths). None also when the call, which began at ``started`` (``time.monotonic``), has no
    time left or its client is gone, before or after the answer."""

    def too_late():
        return time.monotonic() - started >= ASK_SECONDS or _client_gone()

    if too_late():
        return None
    answer = _show(path, folder, write, too_late)
    return None if too_late() else answer


def close():
    """Close the dialog, if one is open, as "do not allow"."""
    if _open["dialog"] is not None:
        _open["dialog"].reject()


def _client_gone():
    from . import gui_bridge  # needs Qt

    return gui_bridge.client_gone()


def _show(path, folder, write, too_late):
    """The answer of the modal dialog, None unless the user clicks one of the two that allow. It closes by itself once
    ``too_late()``."""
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
    label(translate("MaxFCAgent", "You can also allow this whole folder, with its subfolders, until this chat ends:"))
    path_box(folder)
    answers = []

    def allow(answer):
        answers.append(answer)
        dialog.accept()

    buttons = QtWidgets.QDialogButtonBox()
    roles = QtWidgets.QDialogButtonBox.ButtonRole
    button(translate("MaxFCAgent", "Allow once"), roles.AcceptRole, lambda: allow(ONCE))
    button(translate("MaxFCAgent", "Allow this folder for this chat"), roles.AcceptRole, lambda: allow(CHAT))
    deny = button(translate("MaxFCAgent", "Do not allow"), roles.RejectRole, dialog.reject)
    deny.setDefault(True)
    layout.addWidget(buttons)
    deny.setFocus()  # once it is in the dialog, or the first path box gets the focus
    timer = QtCore.QTimer(dialog)
    timer.timeout.connect(lambda: too_late() and dialog.reject())
    timer.start(CHECK_MS)
    _open["dialog"] = dialog
    try:
        accepted = dialog.exec()
    finally:
        _open["dialog"] = None
        timer.stop()
        dialog.deleteLater()
    return answers[0] if accepted and answers else None
