# SPDX-License-Identifier: LGPL-3.0-only
"""S1-S4 of odd/tasks/agent-config.md: the chat's settings dialog (freecad/maxfcagent/chat/config_dialog.py) on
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

from test_preferences import CHECK, CheckBox, ListWidget, Params, Widget  # noqa: E402

from freecad.maxfcagent.chat import agents, providers  # noqa: E402

QTCORE_STUB = mock.MagicMock()
QTCORE_STUB.Qt.CheckState = CHECK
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
        self.labels, self.tooltips = [], []

        class Label(Widget):
            def __init__(label, *args):  # noqa: N805
                super().__init__(*args)
                self.labels.append(args[0] if args else "")
                label.setToolTip = self.tooltips.append

        widgets = types.SimpleNamespace(
            QWidget=Widget, QVBoxLayout=Widget, QHBoxLayout=Widget, QGridLayout=Widget, QLabel=Label,
            QPushButton=Widget, QListWidget=ListWidget, QCheckBox=CheckBox, QTabWidget=TabWidget, QDialog=Dialog,
            QAbstractItemView=mock.MagicMock())
        freecad = types.SimpleNamespace(ParamGet=lambda path: self.params)
        patch = mock.patch.dict(sys.modules, {
            "FreeCAD": freecad, "PySide": types.SimpleNamespace(QtWidgets=widgets, QtCore=QTCORE_STUB),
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

    def test_an_installed_agent_without_npx_says_what_it_needs(self):
        self.assertEqual(self.rows({}, {"gemini": GEMINI})["gemini"],
                         ("Installed by MaxFCAgent, version 0.73.0; needs npx (Node.js) on PATH", False))

    def test_an_installed_agent_the_chat_has_not_resolved_yet_does_not_blame_npx(self):
        [claude, *_] = self.module.agent_rows([], {"claude-acp": CLAUDE}, which({}))  # e.g. the bridge did not start
        self.assertEqual((claude["state"], claude["installable"]), ("Installed by MaxFCAgent, version 0.118.0", False))

    def test_rows_say_what_maxfcagent_installed_also_when_path_wins(self):
        found = {"claude-agent-acp": "/opt/bin/claude-agent-acp"}
        installed = {"claude-acp": CLAUDE, "gemini": GEMINI}
        rows = self.module.agent_rows(providers.available_providers("", which(found), installed), installed,
                                      which(found))
        self.assertEqual({r["id"]: r["installed"] for r in rows},
                         {"claude": True, "codex": False, "gemini": True, "antigravity": False})
        self.assertEqual(rows[0]["state"], "On PATH: /opt/bin/claude-agent-acp")


class ConfigDialogTest(ConfigDialogCase):
    ROWS = [{"id": "claude", "name": "Claude", "state": "On PATH: /opt/bin/claude-agent-acp", "installable": False,
             "installed": True},
            {"id": "gemini", "name": "Gemini", "state": "Not installed", "installable": True, "installed": False}]
    APIS = [{"id": "api:2", "name": "Ollama", "url": "http://localhost:11434/v1", "models": ["a"], "images": False},
            {"id": "api:1", "name": "DeepSeek", "url": "https://api.deepseek.com", "models": ["b"], "images": True}]

    def setUp(self):
        super().setUp()
        self.params.strings["AllowedFolders"] = "/data/a"
        self.installs, self.updates, self.uninstalls = [], [], []
        self.added, self.edits, self.removals = [], [], []
        self.dialog = self.module.ConfigDialog(
            self.ROWS, self.installs.append, self.updates.append, self.uninstalls.append,
            self.module.api_rows(self.APIS), lambda: self.added.append(1), self.edits.append, self.removals.append)

    def test_the_agents_tab_comes_first_and_installs_a_missing_agent(self):
        self.assertEqual([title for title, _ in self.dialog.tabs.tabs], ["Agents", "API", "Folders"])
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

    def test_an_agent_maxfcagent_installed_offers_update_and_uninstall(self):
        self.assertEqual((list(self.dialog.update_buttons), list(self.dialog.uninstall_buttons)),
                         (["claude"], ["claude"]))
        self.dialog.update_buttons["claude"].clicked.emit()
        self.assertEqual((self.installs, self.updates, self.uninstalls), ([], ["claude"], []))
        self.dialog.uninstall_buttons["claude"].clicked.emit()
        self.assertEqual((self.installs, self.updates, self.uninstalls), ([], ["claude"], ["claude"]))
        self.dialog.set_agents(self.ROWS[1:])
        self.assertEqual((self.dialog.update_buttons, self.dialog.uninstall_buttons), ({}, {}))

    def test_set_agents_with_the_rows_shown_keeps_the_buttons(self):
        button = self.dialog.install_buttons["gemini"]
        self.labels.clear()
        self.dialog.set_agents([dict(row) for row in self.ROWS])
        self.assertIs(self.dialog.install_buttons["gemini"], button)
        self.assertEqual(self.labels, [])

    WEB_ROWS = [{"id": entry["provider"], "name": entry["name"], "state": "Not installed", "installable": True,
                 "installed": False} for entry in agents.CURATED]

    def test_claude_codex_and_gemini_have_a_web_box_with_the_saved_state_also_when_not_installed(self):
        """S9."""
        self.params.bools["WebCodex"] = False
        self.labels.clear()
        self.dialog.set_agents(self.WEB_ROWS)
        self.assertEqual({name: box.isChecked() for name, box in self.dialog.web_boxes.items()},
                         {"claude": True, "codex": False, "gemini": True})
        self.assertEqual({box.args for box in self.dialog.web_boxes.values()}, {("Web",)})
        self.assertEqual(self.labels, ["Claude", "Not installed", "Codex", "Not installed", "Gemini", "Not installed",
                                       "Antigravity", "Not installed\nThe web cannot be turned off here"])

    def test_the_agents_tab_says_what_the_web_switch_covers(self):
        [note] = [text for text in self.labels if text.startswith("Web: ")]
        for part in ("search and page tools", "next New chat", "agent's service", "programs it runs",
                     "custom command", "cannot be turned off"):
            self.assertIn(part, note)

    def test_ok_saves_the_web_boxes_that_changed(self):
        self.params.bools["WebGemini"] = False
        self.dialog.set_agents(self.WEB_ROWS)
        self.dialog.web_boxes["claude"].setChecked(False)
        self.dialog.web_boxes["gemini"].setChecked(True)
        self.assertEqual(self.params.bools, {"WebGemini": False}, "nothing is saved before OK")
        self.dialog.ok_button.clicked.emit()
        self.assertEqual((self.params.bools["WebClaude"], self.params.bools["WebGemini"]), (False, True))
        self.assertNotIn("WebCodex", self.params.bools)

    def test_cancel_saves_no_web_box(self):
        self.dialog.web_boxes["claude"].setChecked(False)
        self.dialog.cancel_button.clicked.emit()
        self.assertEqual(self.params.bools, {})

    def test_a_rebuilt_row_keeps_a_tick_not_saved_yet(self):
        """An agent installed or removed while the dialog is open replaces the rows."""
        box = self.dialog.web_boxes["claude"]
        box.setChecked(False)
        self.dialog.set_agents([dict(row, state="Installed by MaxFCAgent, version 1.0.0") for row in self.ROWS])
        self.assertIsNot(self.dialog.web_boxes["claude"], box)
        self.assertEqual({name: b.isChecked() for name, b in self.dialog.web_boxes.items()},
                         {"claude": False, "gemini": True})
        self.dialog.ok_button.clicked.emit()
        self.assertIs(self.params.bools["WebClaude"], False)

    def test_the_api_tab_lists_the_providers_by_name_with_their_server(self):
        self.assertEqual(self.module.api_rows(self.APIS), [
            {"id": "api:1", "name": "DeepSeek", "server": "api.deepseek.com"},
            {"id": "api:2", "name": "Ollama", "server": "localhost:11434"}])
        shown = [text for text in self.labels if text in ("DeepSeek", "api.deepseek.com", "Ollama", "localhost:11434")]
        self.assertEqual(shown, ["DeepSeek", "api.deepseek.com", "Ollama", "localhost:11434"])
        [note] = [text for text in self.labels if "has no web search" in text]
        for part in ("only MaxFCAgent's tools", "go to the provider's server", "system keyring", "Antigravity can read"):
            self.assertIn(part, note)

    def test_a_long_name_or_server_is_elided_in_its_row(self):
        """A server at its start: its end is the domain, whose owner gets the key."""
        self.labels.clear()
        self.tooltips.clear()
        server = "api.deepseek.com." + "s" * 200 + ".evil.example:8443"
        self.dialog.set_apis([{"id": "api:1", "name": "a<b>&" + "n" * 55, "server": server}])
        self.assertEqual(self.labels, ["a<b>&" + "n" * 34 + "…", "…" + "s" * 21 + ".evil.example:8443"])
        self.assertEqual(self.tooltips, ["<p>a&lt;b&gt;&amp;" + "n" * 55 + "</p>", "<p>%s</p>" % server])
        self.labels.clear()
        self.dialog.set_apis([{"id": "api:1", "name": "n" * 40, "server": "s" * 40}])
        self.assertEqual(self.labels, ["n" * 40, "s" * 40])

    def test_the_buttons_of_the_api_tab(self):
        self.dialog.edit_buttons["api:2"].clicked.emit()
        self.dialog.remove_buttons["api:1"].clicked.emit()
        self.dialog.add_api_button.clicked.emit()
        self.assertEqual((self.edits, self.removals, self.added), (["api:2"], ["api:1"], [1]))
        self.assertEqual((self.installs, self.updates, self.uninstalls, self.dialog.closed_with), ([], [], [], []))

    def test_set_apis_replaces_the_rows_only_when_they_differ(self):
        button = self.dialog.edit_buttons["api:1"]
        self.dialog.set_apis(self.module.api_rows(self.APIS))
        self.assertIs(self.dialog.edit_buttons["api:1"], button)
        self.dialog.set_apis(self.module.api_rows(self.APIS[:1]))
        self.assertEqual((list(self.dialog.edit_buttons), list(self.dialog.remove_buttons)), (["api:2"], ["api:2"]))
        self.assertEqual(list(self.dialog.install_buttons), ["gemini"], "the agents stay")

    def edit_folders(self):
        page = self.dialog.folders_page
        self.assertIs(self.dialog.tabs.tabs[2][1], page.form)
        self.assertEqual([item.text() for item in page.folders.items], ["/data/a"], "the saved list is shown")
        page.folders.addItem("/data/b")
        page.use_sandbox.setChecked(False)

    def test_ok_saves_the_folders_page(self):
        self.edit_folders()
        self.dialog.ok_button.clicked.emit()
        self.assertEqual(self.params.strings, {"AllowedFolders": os.pathsep.join(["/data/a", "/data/b"]),
                                               "ReadOnlyFolders": ""})
        self.assertEqual(self.params.bools, {"AgentSandbox": False})
        self.assertEqual(self.dialog.closed_with, ["accept"])

    def test_ok_saves_a_folder_checked_as_read_only(self):
        """S6: the Folders tab marks a folder read-only, as the preference page does."""
        self.dialog.folders_page.folders.items[0].setCheckState(CHECK.Checked)
        self.dialog.ok_button.clicked.emit()
        self.assertEqual(self.params.strings, {"AllowedFolders": "", "ReadOnlyFolders": "/data/a"})

    def test_cancel_saves_nothing(self):
        self.edit_folders()
        self.dialog.cancel_button.clicked.emit()
        self.assertEqual((self.params.strings, self.params.bools), ({"AllowedFolders": "/data/a"}, {}))
        self.assertEqual(self.dialog.closed_with, ["reject"])


if __name__ == "__main__":
    unittest.main()
