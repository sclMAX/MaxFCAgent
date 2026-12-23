# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's settings dialog (S1, S2, S4 of odd/tasks/agent-config.md), opened by the top bar's "Add…" and ⚙.

The Agents tab lists each curated agent with its state and an Install… button for a missing one. The Folders tab is
the page of Edit > Preferences > MaxFCAgent (``preferences.AllowedFoldersPage``): the same list and sandbox switch,
saved by OK. The rows are decided by the Qt-free ``agent_rows``, tested on the host. The dialog sets no colors: it
keeps FreeCAD's theme.
"""

import shutil

from PySide import QtWidgets

from .. import preferences
from ..i18n import translate
from . import agents, providers

# Qt-free decisions


def agent_rows(offered, installed, which=shutil.which):
    """One ``{"id", "name", "state", "installable"}`` per ``agents.CURATED`` entry, in that order. ``offered`` is
    ``providers.available()`` (what the chat would run) and ``installed`` is ``agents.installed()``."""
    argvs = {p["id"]: p["argv"] for p in offered}
    return [{"id": entry["provider"], "name": entry["name"],
             "state": _state(argvs.get(entry["provider"]), installed.get(entry["id"]), which),
             "installable": entry["provider"] not in argvs} for entry in agents.CURATED]


def _state(argv, manifest, which):
    """Where the agent that ``argv`` starts comes from; None is an agent the chat does not offer."""
    if argv is None:
        return translate("MaxFCAgent", "Not installed")
    if manifest is not None and agents.launch_argv(manifest, which) == argv:
        return translate("MaxFCAgent", "Installed by MaxFCAgent, version %s") % manifest["version"]
    if argv[1:] == ["-y", providers.DEFAULT_PACKAGE]:
        return translate("MaxFCAgent", "Runs through npx: %s") % providers.DEFAULT_PACKAGE
    return translate("MaxFCAgent", "On PATH: %s") % argv[0]


# Qt widget


class ConfigDialog(QtWidgets.QDialog):
    """The settings, showing ``rows`` (``agent_rows``); ``on_install(provider_id)`` runs for an Install… click."""

    def __init__(self, rows, on_install, parent=None):
        super().__init__(parent)
        self._on_install = on_install
        self._agents = None  # the widget holding the rows, replaced by set_agents
        self.install_buttons = {}  # provider id -> its Install… button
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
        """Show ``rows`` in the Agents tab instead of the ones there."""
        if self._agents is not None:
            self._agents.hide()
            self._agents.deleteLater()
        self._agents = QtWidgets.QWidget()
        self.install_buttons = {}
        grid = QtWidgets.QGridLayout(self._agents)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        for line, row in enumerate(rows):
            grid.addWidget(QtWidgets.QLabel(row["name"]), line, 0)
            state = QtWidgets.QLabel(row["state"])
            state.setWordWrap(True)
            grid.addWidget(state, line, 1)
            if row["installable"]:
                button = self.install_buttons[row["id"]] = QtWidgets.QPushButton(translate("MaxFCAgent", "Install…"))
                button.clicked.connect(lambda *_, provider_id=row["id"]: self._on_install(provider_id))
                grid.addWidget(button, line, 2)
        self._agents_layout.insertWidget(0, self._agents)

    def _save(self):
        self.folders_page.saveSettings()
        self.accept()
