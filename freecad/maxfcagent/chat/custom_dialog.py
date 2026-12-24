# SPDX-License-Identifier: LGPL-3.0-only
"""The dialog that adds or edits an agent with a command of the user's (``custom_agents``), opened from the Agents tab of
the chat's settings. It looks as the one of the API providers."""

from PySide import QtCore, QtWidgets

from ..i18n import translate
from . import api_dialog, custom_agents, install_dialog, theme
from .providers import ChatError


class CustomDialog(QtWidgets.QDialog):
    """Add an agent, or edit ``entry``; ``on_saved(entry, new)`` once it is kept. ``in_use``: the chat runs it now."""

    def __init__(self, entry, on_saved, parent=None, in_use=False):
        super().__init__(parent)
        self.setMinimumWidth(api_dialog.WIDTH)
        self._new, self._on_saved = entry is None, on_saved
        self._entry = entry or {"id": custom_agents.new_id(), "name": "", "command": ""}
        self.setWindowTitle(translate("MaxFCAgent", "Add agent") if self._new else
                            translate("MaxFCAgent", "Edit %s") % entry["name"])
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        self._body.setObjectName("installBody")
        self._body.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self._body)
        layout = QtWidgets.QVBoxLayout(self._body)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        grid = QtWidgets.QGridLayout()
        grid.setColumnStretch(1, 1)
        self.name, self.command = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        self.name.setMaxLength(custom_agents.NAME_LENGTH)
        self.command.setPlaceholderText("my-agent --acp")
        for line, (text, field, value) in enumerate((
                (translate("MaxFCAgent", "&Name:"), self.name, self._entry["name"]),
                (translate("MaxFCAgent", "&Command:"), self.command, self._entry["command"]))):
            label = QtWidgets.QLabel(text)
            label.setBuddy(field)
            field.setText(value)
            grid.addWidget(label, line, 0)
            grid.addWidget(field, line, 1)
        layout.addLayout(grid)
        layout.addWidget(self._label("note", translate(
            "MaxFCAgent", "A program that speaks ACP over its standard input and output, with its arguments. It must "
                          "be on PATH, or be written with its full path.")))
        layout.addWidget(self._label("note", translate(
            "MaxFCAgent", "MaxFCAgent cannot limit the agent's own tools: only the sandbox, when it is on, limits "
                          "where it can write. Add only programs you trust.")))
        if in_use:
            layout.addWidget(self._label("note", translate(
                "MaxFCAgent", "The chat is using this agent: the changes apply from the next New chat.")))
        self.error = self._label("error", "")
        self.error.hide()
        layout.addWidget(self.error)
        layout.addStretch(1)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Cancel"))
        self.cancel_button.clicked.connect(lambda *_: self.reject())
        self.save_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Add") if self._new else
                                                 translate("MaxFCAgent", "Save"))
        self.save_button.setObjectName("install")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(lambda *_: self._save())
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)
        self._apply_theme()
        self.name.setFocus()

    @staticmethod
    def _label(name, text):
        label = QtWidgets.QLabel(text)
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        return label

    def _save(self):
        entry = dict(self._entry, name=self.name.text(), command=self.command.text())
        try:
            custom_agents.save(entry)
        except ChatError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self._on_saved(entry, self._new)
        self.accept()

    # Qt events

    def event(self, event):
        handled = super().event(event)
        install_dialog.fit_height(self, event)
        return handled

    def _apply_theme(self):
        qss = api_dialog.stylesheet(theme.tokens(theme.palette_roles(self.palette())))
        if qss != self._body.styleSheet():
            self._body.setStyleSheet(qss)

    def changeEvent(self, event):  # noqa: N802
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)
