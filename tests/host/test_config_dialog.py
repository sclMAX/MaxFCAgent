# SPDX-License-Identifier: LGPL-3.0-only
"""S1, S2, S4 of odd/tasks/agent-config.md: the chat's settings dialog (freecad/maxfcagent/chat/config_dialog.py) on
stub QtWidgets, with the real Allowed folders page on a stub FreeCAD parameter group: no FreeCAD, no Qt."""

import importlib
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: test_preferences' widget stubs, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from test_preferences import CheckBox, ListWidget, Params, Widget  # noqa: E402

from freecad.maxfcagent.chat import agents, providers  # noqa: E402

MODULES = ("freecad.maxfcagent.chat.config_dialog", "freecad.maxfcagent.preferences")


class TabWidget(Widget):
    def __init__(self, *args):
        super().__init__(*args)
        self.tabs = []

    def addTab(self, widget, title):  # noqa: N802
        self.tabs.append((title, widget))


class Dialog(Widget):
    def __init__(self, *args):
        super().__init__(*args)
        self.closed_with = []

    def accept(self):
        self.closed_with.append("accept")

    def reject(self):
        self.closed_with.append("reject")


def which(found):
    return lambda name: found.get(name)


NPX = {"npx": "/usr/bin/npx"}
GEMINI = {"id": "gemini", "version": "0.73.0", "kind": "npx", "package": "@google/gemini-cli@0.73.0",
          "args": ["--acp"], "dir": "/data/MaxFCAgent/agents/gemini/0.73.0"}
CLAUDE = {"id": "claude-acp", "version": "0.118.0", "kind": "binary", "cmd": "claude-agent-acp", "args": [],
          "dir": "/data/MaxFCAgent/agents/claude-acp/0.118.0"}


class ConfigDialogCase(unittest.TestCase):
    def setUp(self):
        self.params = Params()
        self.labels = []

        class Label(Widget):
            def __init__(label, *args):  # noqa: N805
                super().__init__(*args)
                self.labels.append(args[0] if args else "")

        widgets = types.SimpleNamespace(
            QWidget=Widget, QVBoxLayout=Widget, QHBoxLayout=Widget, QGridLayout=Widget, QLabel=Label,
            QPushButton=Widget, QListWidget=ListWidget, QCheckBox=CheckBox, QTabWidget=TabWidget, QDialog=Dialog,
            QAbstractItemView=mock.MagicMock())
        freecad = types.SimpleNamespace(ParamGet=lambda path: self.params)
        patch = mock.patch.dict(sys.modules, {
            "FreeCAD": freecad, "PySide": types.SimpleNamespace(QtWidgets=widgets, QtCore=mock.MagicMock()),
            "PySide.QtWidgets": widgets})
        patch.start()
        self.addCleanup(patch.stop)
        for name in MODULES:  # imported under the stubs, and forgotten afterwards
            package, _, child = name.rpartition(".")
            attributes = mock.patch.dict(vars(sys.modules[package]))
            attributes.start()
            self.addCleanup(attributes.stop)
            vars(sys.modules[package]).pop(child, None)
            sys.modules.pop(name, None)
        self.module = importlib.import_module(MODULES[0])


class AgentRowsTest(ConfigDialogCase):
    def rows(self, found, installed):
        """The rows for what available_providers really offers with ``found`` on PATH and ``installed``."""
        try:
            offered = providers.available_providers("", which(found), installed)
        except providers.ChatError:
            offered = []
        rows = self.module.agent_rows(offered, installed, which(found))
        self.assertEqual([(r["id"], r["name"]) for r in rows], [(e["provider"], e["name"]) for e in agents.CURATED])
        return {r["id"]: (r["state"], r["installable"]) for r in rows}

    def test_installed_by_maxfcagent_shows_the_version(self):
        rows = self.rows(NPX, {"gemini": GEMINI, "claude-acp": CLAUDE})
        self.assertEqual(rows["gemini"], ("Installed by MaxFCAgent, version 0.73.0", False))
        self.assertEqual(rows["claude"], ("Installed by MaxFCAgent, version 0.118.0", False))

    def test_claude_through_npx_names_the_package(self):
        self.assertEqual(self.rows(NPX, {})["claude"],
                         ("Runs through npx: %s" % providers.DEFAULT_PACKAGE, False))

    def test_on_path_names_the_program_also_when_one_is_installed(self):
        rows = self.rows({"claude-agent-acp": "/opt/bin/claude-agent-acp", "agy": "/opt/bin/agy"},
                         {"claude-acp": CLAUDE})
        self.assertEqual(rows["claude"], ("On PATH: /opt/bin/claude-agent-acp", False))
        self.assertEqual(rows["antigravity"], ("On PATH: /opt/bin/agy", False))

    def test_an_agent_that_is_not_offered_can_be_installed(self):
        self.assertEqual(set(self.rows({}, {}).values()), {("Not installed", True)})
        # its npx install cannot run without npx: it is not offered
        self.assertEqual(self.rows({}, {"gemini": GEMINI})["gemini"], ("Not installed", True))


class ConfigDialogTest(ConfigDialogCase):
    ROWS = [{"id": "claude", "name": "Claude", "state": "On PATH: /opt/bin/claude-agent-acp", "installable": False},
            {"id": "gemini", "name": "Gemini", "state": "Not installed", "installable": True}]

    def setUp(self):
        super().setUp()
        self.params.strings["AllowedFolders"] = "/data/a"
        self.installs = []
        self.dialog = self.module.ConfigDialog(self.ROWS, self.installs.append)

    def test_the_agents_tab_comes_first_and_installs_a_missing_agent(self):
        self.assertEqual([title for title, _ in self.dialog.tabs.tabs], ["Agents", "Folders"])
        for text in ("Claude", "On PATH: /opt/bin/claude-agent-acp", "Gemini", "Not installed"):
            self.assertIn(text, self.labels)
        self.assertEqual(list(self.dialog.install_buttons), ["gemini"])
        self.dialog.install_buttons["gemini"].clicked.emit()
        self.assertEqual((self.installs, self.dialog.closed_with), (["gemini"], []))

    def test_set_agents_replaces_the_rows(self):
        self.labels.clear()
        self.dialog.set_agents([dict(self.ROWS[1], state="Installed by MaxFCAgent, version 0.73.0",
                                     installable=False)])
        self.assertEqual(self.labels, ["Gemini", "Installed by MaxFCAgent, version 0.73.0"])
        self.assertEqual(self.dialog.install_buttons, {})

    def edit_folders(self):
        page = self.dialog.folders_page
        self.assertIs(self.dialog.tabs.tabs[1][1], page.form)
        self.assertEqual([item.text() for item in page.folders.items], ["/data/a"], "the saved list is shown")
        page.folders.addItem("/data/b")
        page.use_sandbox.setChecked(False)

    def test_ok_saves_the_folders_page(self):
        self.edit_folders()
        self.dialog.ok_button.clicked.emit()
        self.assertEqual(self.params.strings, {"AllowedFolders": os.pathsep.join(["/data/a", "/data/b"])})
        self.assertEqual(self.params.bools, {"AgentSandbox": False})
        self.assertEqual(self.dialog.closed_with, ["accept"])

    def test_cancel_saves_nothing(self):
        self.edit_folders()
        self.dialog.cancel_button.clicked.emit()
        self.assertEqual((self.params.strings, self.params.bools), ({"AllowedFolders": "/data/a"}, {}))
        self.assertEqual(self.dialog.closed_with, ["reject"])


if __name__ == "__main__":
    unittest.main()
