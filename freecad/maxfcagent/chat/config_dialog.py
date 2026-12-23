# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's settings dialog (S1-S4 of odd/tasks/agent-config.md), opened by the top bar's "Add…" and ⚙.

The Agents tab lists each curated agent with its state, an Install… button for a missing one, and Update… and
Uninstall for one MaxFCAgent installed. The Folders tab is the page of Edit > Preferences > MaxFCAgent
(``preferences.AllowedFoldersPage``): the same list and sandbox switch, saved by OK. The rows are decided by the
Qt-free ``agent_rows``, tested on the host. The dialog sets no colors: it keeps FreeCAD's theme.
"""

import shutil

from PySide import QtWidgets

from .. import preferences
from ..i18n import translate
from . import agents, providers

# Qt-free decisions


def agent_rows(offered, installed, which=shutil.which):
    """One ``{"id", "name", "state", "installable", "installed"}`` per ``agents.CURATED`` entry, in that order.
    ``offered`` is ``providers.available()`` (what the chat would run) and ``installed`` is ``agents.installed()``: an
    agent there is "installed" also when the chat runs another one or cannot run it."""
    argvs = {p["id"]: p["argv"] for p in offered}
    return [{"id": entry["provider"], "name": entry["name"],
             "state": _state(argvs.get(entry["provider"]), installed.get(entry["id"]), which),
             "installable": entry["provider"] not in argvs and entry["id"] not in installed,
             "installed": entry["id"] in installed} for entry in agents.CURATED]


def _state(argv, manifest, which):
    """Where the agent that ``argv`` starts comes from; None is an agent the chat does not offer."""
    launch = None if manifest is None else agents.launch_argv(manifest, which)
    if launch is not None and argv in (None, launch):
        return translate("MaxFCAgent", "Installed by MaxFCAgent, version %s") % manifest["version"]
    if argv is None:
        if manifest is not None:
            return translate("MaxFCAgent", "Installed by MaxFCAgent, version %s; needs npx (Node.js) on PATH") \
                % manifest["version"]
        return translate("MaxFCAgent", "Not installed")
    if argv[1:] == ["-y", providers.DEFAULT_PACKAGE]:
        return translate("MaxFCAgent", "Runs through npx: %s") % providers.DEFAULT_PACKAGE
    return translate("MaxFCAgent", "On PATH: %s") % argv[0]


# Qt widget


class ConfigDialog(QtWidgets.QDialog):
    """The settings, showing ``rows`` (``agent_rows``); ``on_install(provider_id)`` runs for an Install… click,
    ``on_update`` and ``on_uninstall`` for the other two buttons."""

    def __init__(self, rows, on_install, on_update, on_uninstall, parent=None):
        super().__init__(parent)
        self._on_install, self._on_update, self._on_uninstall = on_install, on_update, on_uninstall
        self._rows = None  # the rows shown
        self._agents = None  # the widget holding them, replaced by set_agents
        self.setWindowTitle(translate("MaxFCAgent", "MaxFCAgent settings"))
        layout = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        layout.addWidget(self.tabs)
        agents_tab = QtWidgets.QWidget()
        self._agents_layout = QtWidgets.QVBoxLayout(agents_tab)
        self._agents_layout.addStretch(1)  # below the rows
        self.tabs.addTab(agents_tab, translate("MaxFCAgent", "Agents"))
        self.folders_page = preferences.AllowedFoldersPage()
        self.folders_page.loadSettings()
        self.tabs.addTab(self.folders_page.form, translate("MaxFCAgent", "Folders"))
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Cancel"))
        self.cancel_button.clicked.connect(lambda *_: self.reject())
        self.ok_button = QtWidgets.QPushButton(translate("MaxFCAgent", "OK"))
        self.ok_button.clicked.connect(lambda *_: self._save())
        self.ok_button.setDefault(True)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)
        self.set_agents(rows)

    def set_agents(self, rows):
        """Show ``rows`` in the Agents tab instead of the ones there. The same rows keep their widgets: new ones would
        lose the keyboard focus and could drop a click."""
        if rows == self._rows:
            return
        self._rows = rows
        if self._agents is not None:
            self._agents.hide()
            self._agents.deleteLater()
        self._agents = QtWidgets.QWidget()
        self.install_buttons, self.update_buttons, self.uninstall_buttons = {}, {}, {}  # provider id -> its button
        grid = QtWidgets.QGridLayout(self._agents)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        for line, row in enumerate(rows):
            grid.addWidget(QtWidgets.QLabel(row["name"]), line, 0)
            state = QtWidgets.QLabel(row["state"])
            state.setWordWrap(True)
            grid.addWidget(state, line, 1)
            if row["installable"]:
                self.install_buttons[row["id"]] = self._button(
                    grid, line, 2, translate("MaxFCAgent", "Install…"), self._on_install, row["id"])
            if row["installed"]:
                self.update_buttons[row["id"]] = self._button(
                    grid, line, 2, translate("MaxFCAgent", "Update…"), self._on_update, row["id"])
                self.uninstall_buttons[row["id"]] = self._button(
                    grid, line, 3, translate("MaxFCAgent", "Uninstall"), self._on_uninstall, row["id"])
        self._agents_layout.insertWidget(0, self._agents)

    @staticmethod
    def _button(grid, line, column, text, callback, provider_id):
        button = QtWidgets.QPushButton(text)
        button.clicked.connect(lambda *_: callback(provider_id))
        grid.addWidget(button, line, column)
        return button

    def _save(self):
        self.folders_page.saveSettings()
        self.accept()
