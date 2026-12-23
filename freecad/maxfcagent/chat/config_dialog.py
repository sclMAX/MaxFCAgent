# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's settings dialog (S1-S4, S7 of odd/tasks/agent-config.md), opened by the top bar's "Add…" and ⚙.

The Agents tab lists each curated agent with its state, an Install… button for a missing one, and Update… and
Uninstall for one MaxFCAgent installed. The API tab lists the providers reached through an API key, with Edit… and
Remove, and adds one (``api_dialog``). The Folders tab is the page of Edit > Preferences > MaxFCAgent
(``preferences.AllowedFoldersPage``): the same list and sandbox switch, saved by OK. The rows are decided by the
Qt-free ``agent_rows`` and ``api_rows``, tested on the host. OK also saves the Agents tab's "Web"
boxes (S9). The dialog sets no colors: it keeps FreeCAD's theme.
"""

import html
import shutil

from PySide import QtCore, QtWidgets

from .. import preferences
from ..i18n import translate
from . import agents, install_dialog, providers
from .api_client import ApiClient
from .topbar import elided

API_TEXT_LENGTH = 40  # characters of a name or a server shown in a row of the API tab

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


def api_rows(entries):
    """One ``{"id", "name", "server"}`` per entry of ``api_providers.entries()``, by name as the chat offers them."""
    return [{"id": entry["id"], "name": entry["name"], "server": ApiClient(entry["url"]).server}
            for entry in sorted(entries, key=lambda entry: entry["name"].casefold())]


# Qt widget


class ConfigDialog(QtWidgets.QDialog):
    """The settings, showing ``rows`` (``agent_rows``); ``on_install(provider_id)`` runs for an Install… click,
    ``on_update`` and ``on_uninstall`` for the other two buttons. ``apis`` are ``api_rows``; ``on_add_api()``,
    ``on_edit_api(provider_id)`` and ``on_remove_api(provider_id)`` run for the buttons of that tab."""

    def __init__(self, rows, on_install, on_update, on_uninstall, apis, on_add_api, on_edit_api, on_remove_api,
                 parent=None):
        super().__init__(parent)
        self._on_install, self._on_update, self._on_uninstall = on_install, on_update, on_uninstall
        self._on_edit_api, self._on_remove_api = on_edit_api, on_remove_api
        self._rows = self._api_rows = None  # the rows shown
        self.web_boxes = {}  # provider id -> its Web check box
        self._agents = self._apis = None  # the widgets holding them, replaced by set_agents and set_apis
        self.setWindowTitle(translate("MaxFCAgent", "MaxFCAgent settings"))
        layout = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        layout.addWidget(self.tabs)
        agents_tab = QtWidgets.QWidget()
        self._agents_layout = QtWidgets.QVBoxLayout(agents_tab)
        web_note = QtWidgets.QLabel(translate(
            "MaxFCAgent",
            "Web: the agent's own search and page tools. A change applies from the next New chat. It does not cut the "
            "network: the agent's service, the programs it runs and its MCP servers still have it. The web of a "
            "custom command cannot be turned off here.",
        ))  # fmt: skip
        web_note.setWordWrap(True)
        self._agents_layout.addWidget(web_note)
        self._agents_layout.addStretch(1)  # below the rows and the note
        self.tabs.addTab(agents_tab, translate("MaxFCAgent", "Agents"))
        api_tab = QtWidgets.QWidget()
        self._api_layout = QtWidgets.QVBoxLayout(api_tab)
        note = QtWidgets.QLabel(translate(
            "MaxFCAgent",
            "MaxFCAgent's own agent works with any model behind an OpenAI-compatible API. It can use only MaxFCAgent's "
            "tools and has no web search. Your messages and the data of the model it reads go to the provider's "
            "server. The API keys are kept in the system keyring, which Antigravity can read.",
        ))  # fmt: skip
        note.setWordWrap(True)
        self._api_layout.addWidget(note)
        add_row = QtWidgets.QHBoxLayout()
        self.add_api_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Add provider…"))
        self.add_api_button.clicked.connect(lambda *_: on_add_api())
        add_row.addWidget(self.add_api_button)
        add_row.addStretch(1)
        self._api_layout.addLayout(add_row)
        self._api_layout.addStretch(1)
        self.tabs.addTab(api_tab, translate("MaxFCAgent", "API"))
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
        self.set_apis(apis)

    def set_agents(self, rows):
        """Show ``rows`` in the Agents tab instead of the ones there. The same rows keep their widgets: new ones would
        lose the keyboard focus and could drop a click. The Web boxes keep their ticks, saved or not."""
        if rows == self._rows:
            return
        self._rows = rows
        ticks = {provider_id: box.isChecked() for provider_id, box in self.web_boxes.items()}
        self.web_boxes = {}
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
            switched = row["id"] in providers.PREF_WEB
            state = QtWidgets.QLabel(row["state"] if switched else "%s\n%s" % (
                row["state"], translate("MaxFCAgent", "The web cannot be turned off here")))
            state.setWordWrap(True)
            grid.addWidget(state, line, 1)
            if switched:
                box = self.web_boxes[row["id"]] = QtWidgets.QCheckBox(translate("MaxFCAgent", "Web"))
                box.setChecked(ticks.get(row["id"], providers.web_enabled(row["id"])))
                grid.addWidget(box, line, 2)
            if row["installable"]:
                self.install_buttons[row["id"]] = self._button(
                    grid, line, 3, translate("MaxFCAgent", "Install…"), self._on_install, row["id"])
            if row["installed"]:
                self.update_buttons[row["id"]] = self._button(
                    grid, line, 3, translate("MaxFCAgent", "Update…"), self._on_update, row["id"])
                self.uninstall_buttons[row["id"]] = self._button(
                    grid, line, 4, translate("MaxFCAgent", "Uninstall"), self._on_uninstall, row["id"])
        self._agents_layout.insertWidget(0, self._agents)

    def set_apis(self, rows):
        """Show ``rows`` in the API tab, as ``set_agents`` does in its own."""
        if rows == self._api_rows:
            return
        self._api_rows = rows
        if self._apis is not None:
            self._apis.hide()
            self._apis.deleteLater()
        self._apis = QtWidgets.QWidget()
        self.edit_buttons, self.remove_buttons = {}, {}  # provider id -> its button
        grid = QtWidgets.QGridLayout(self._apis)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        for line, row in enumerate(rows):
            # The end of a server is its domain, whose owner gets the key: a long start must not hide it
            for column, (text, start) in enumerate(((row["name"], False), (row["server"], True))):
                label = QtWidgets.QLabel(elided(text, API_TEXT_LENGTH, start))
                label.setToolTip("<p>%s</p>" % html.escape(text))
                label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                grid.addWidget(label, line, column)
            self.edit_buttons[row["id"]] = self._button(
                grid, line, 2, translate("MaxFCAgent", "Edit…"), self._on_edit_api, row["id"])
            self.remove_buttons[row["id"]] = self._button(
                grid, line, 3, translate("MaxFCAgent", "Remove"), self._on_remove_api, row["id"])
        self._api_layout.insertWidget(1, self._apis)  # below the note

    @staticmethod
    def _button(grid, line, column, text, callback, provider_id):
        button = QtWidgets.QPushButton(text)
        button.clicked.connect(lambda *_: callback(provider_id))
        grid.addWidget(button, line, column)
        return button

    def event(self, event):
        handled = super().event(event)
        install_dialog.fit_height(self, event)
        return handled

    def _save(self):
        self.folders_page.saveSettings()
        for provider_id, box in self.web_boxes.items():
            if box.isChecked() != providers.web_enabled(provider_id):
                providers.save_web(provider_id, box.isChecked())
        self.accept()
