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

from chat_test_support import fake_settings_widgets  # noqa: E402
from host_os import native  # noqa: E402
from test_preferences import CHECK, CheckBox, ListWidget, Params, Widget  # noqa: E402
from test_theme import DARK, LIGHT  # noqa: E402

from freecad.maxfcagent.chat import agents, providers, theme  # noqa: E402

QTCORE_STUB = mock.MagicMock()
QTCORE_STUB.Qt.CheckState = CHECK
MODULES = ("freecad.maxfcagent.chat.config_dialog", "freecad.maxfcagent.preferences")


class StackedWidget(Widget):
    def __init__(self, *args):
        super().__init__(*args)
        self.widgets, self.index = [], None

    def addWidget(self, widget):  # noqa: N802
        self.widgets.append(widget)

    def setCurrentIndex(self, index):  # noqa: N802
        self.index = index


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
        self.labels, self.tooltips, self.scrolled = [], [], []

        class Label(Widget):
            def __init__(label, *args):  # noqa: N805
                super().__init__(*args)
                label.name = None
                self.labels.append(label)
                label.setToolTip = self.tooltips.append

            def setObjectName(label, name):  # noqa: N802, N805
                label.name = name

        class ScrollArea(Widget):
            def setWidget(area, widget):  # noqa: N802, N805
                self.scrolled.append(widget)

        widgets = types.SimpleNamespace(
            QWidget=Widget, QVBoxLayout=Widget, QHBoxLayout=Widget, QGridLayout=Widget, QLabel=Label,
            QPushButton=CheckBox, QListWidget=ListWidget, QFrame=Widget, QScrollArea=ScrollArea,
            QStackedWidget=StackedWidget, QDialog=Dialog, QAbstractItemView=mock.MagicMock())
        freecad = types.SimpleNamespace(ParamGet=lambda path: self.params)
        patch = mock.patch.dict(sys.modules, {
            "FreeCAD": freecad, "PySide": types.SimpleNamespace(
                QtWidgets=widgets, QtCore=QTCORE_STUB, QtGui=mock.MagicMock()),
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
        fake_settings_widgets(self, CheckBox, Widget)
        self.module = importlib.import_module(MODULES[0])

    def texts(self, *names):
        """The texts of the labels, all but the avatars or only those with one of these object names."""
        return [label.args[0] for label in self.labels
                if label.args and (label.name in names if names else label.name != "avatar")]


class AgentRowsTest(ConfigDialogCase):
    def rows(self, found, installed):
        """The rows for what available_providers really offers with ``found`` on PATH and ``installed``."""
        try:
            offered = providers.available_providers("", which(found), installed)
        except providers.ChatError:
            offered = []
        rows = self.module.agent_rows(offered, installed, which(found))
        self.assertEqual({r["id"]: r["name"] for r in rows}, {e["provider"]: e["name"] for e in agents.CURATED})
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
        self.assertEqual(rows["claude"], ("On PATH: " + native("/opt/bin/claude-agent-acp"), False))
        self.assertEqual(rows["antigravity"], ("On PATH: " + native("/opt/bin/agy"), False))

    def test_an_agent_that_is_not_offered_can_be_installed(self):
        self.assertEqual(set(self.rows({}, {}).values()), {("Not installed", True)})

    def test_the_agents_not_installed_come_last(self):
        offered = [{"id": "antigravity", "argv": ["/opt/bin/agy"]}, {"id": "claude", "argv": ["/opt/bin/claude"]}]
        rows = self.module.agent_rows(offered, {"gemini": GEMINI}, which({}))
        self.assertEqual([r["id"] for r in rows], ["claude", "gemini", "antigravity", "codex"])

    def test_the_custom_agents_follow_the_ready_ones_with_their_command_or_what_is_wrong(self):
        customs = [{"id": "custom:1", "name": "Goose", "command": "goose acp"},
                   {"id": "custom:2", "name": "Gone", "command": "gone"}]
        rows = self.module.agent_rows([{"id": "claude", "argv": ["/opt/bin/claude"]}], {},
                                      which({"goose": "/opt/bin/goose"}), customs)
        self.assertEqual([r["id"] for r in rows], ["claude", "custom:1", "custom:2", "codex", "gemini", "antigravity"])
        self.assertEqual(rows[1:3], [
            {"id": "custom:1", "name": "Goose", "state": "Command: goose acp", "ready": True, "installable": False,
             "installed": False, "custom": True},
            {"id": "custom:2", "name": "Gone", "state": "The program gone was not found.", "ready": False,
             "installable": False, "installed": False, "custom": True}])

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
        self.assertEqual(rows[0]["state"], "On PATH: " + native("/opt/bin/claude-agent-acp"))

    def test_an_agent_is_ready_when_the_chat_can_run_it(self):
        installed = {"gemini": GEMINI}
        for found, ready in ((NPX, {"claude": True, "gemini": True}), ({}, {"claude": False, "gemini": False})):
            with self.subTest(found=found):
                offered = providers.available_providers("", which(found), installed) if found else []
                rows = {r["id"]: r["ready"] for r in self.module.agent_rows(offered, installed, which(found))}
                self.assertEqual(rows, {"codex": False, "antigravity": False, **ready})


class ApiRowsTest(ConfigDialogCase):
    def test_the_models_are_the_default_one_and_how_many_more(self):
        for models, shown in (([], ""), (["a"], "a"), (["a", "b", "c"], "a +2"), (["m" * 40], "m" * 40),
                              (["m" * 41, "b"], "m" * 39 + "… +1")):
            with self.subTest(models=models):
                [row] = self.module.api_rows([{"id": "api:1", "name": "X", "url": "https://x.example",
                                               "models": models}])
                self.assertEqual(row["models"], shown)


class StylesheetTest(ConfigDialogCase):
    def test_it_takes_its_colors_from_the_tokens(self):
        for roles in (DARK, LIGHT):
            tokens = theme.tokens(roles)
            qss = self.module.stylesheet(tokens)
            self.assertIn("QWidget#settingsBody { background: %s; }" % tokens["window"], qss)
            self.assertNotIn("{{", qss)


class ConfigDialogTest(ConfigDialogCase):
    ROWS = [{"id": "claude", "name": "Claude", "state": "On PATH: /opt/bin/claude-agent-acp", "ready": True,
             "installable": False, "installed": True},
            {"id": "gemini", "name": "Gemini", "state": "Not installed", "ready": False, "installable": True,
             "installed": False}]
    APIS = [{"id": "api:2", "name": "Ollama", "url": "http://localhost:11434/v1", "models": ["a"], "images": False},
            {"id": "api:1", "name": "DeepSeek", "url": "https://api.deepseek.com", "models": ["b"], "images": True}]

    def setUp(self):
        super().setUp()
        self.params.strings["AllowedFolders"] = "/data/a"
        self.installs, self.updates, self.uninstalls = [], [], []
        self.added, self.edits, self.removals = [], [], []
        self.customs = []
        self.dialog = self.module.ConfigDialog(
            self.ROWS, self.installs.append, self.updates.append, self.uninstalls.append,
            self.module.api_rows(self.APIS), lambda: self.added.append(1), self.edits.append, self.removals.append,
            lambda: self.customs.append("add"), lambda i: self.customs.append(("edit", i)),
            lambda i: self.customs.append(("remove", i)), lambda i: self.customs.append(("hide", i)),
            lambda i: self.customs.append(("restore", i)))

    def test_the_agents_tab_comes_first_and_installs_a_missing_agent(self):
        self.assertEqual([button.args[0] for button in self.dialog.nav_buttons], ["Agents", "API", "Folders"])
        self.assertEqual(self.dialog.pages.index, 0)
        for text in ("Claude", "On PATH: /opt/bin/claude-agent-acp", "Gemini", "Not installed"):
            self.assertIn(text, self.texts())
        self.assertEqual(list(self.dialog.install_buttons), ["gemini"])
        self.dialog.install_buttons["gemini"].clicked.emit()
        self.assertEqual((self.installs, self.dialog.closed_with), (["gemini"], []))

    def test_the_buttons_at_the_left_switch_the_pages(self):
        self.assertEqual(len(self.dialog.pages.widgets), 3)
        self.assertTrue(self.dialog.nav_buttons[0].isChecked())
        for index in (2, 1, 0):
            self.dialog.nav_buttons[index].setChecked(False)
            self.dialog.nav_buttons[index].clicked.emit()
            self.assertEqual((self.dialog.pages.index, self.dialog.nav_buttons[index].isChecked()), (index, True))

    def test_an_agent_is_marked_ready_or_not_installed(self):
        """One that is installed but cannot run has no mark: its state says what it needs."""
        needs = "Installed by MaxFCAgent, version 0.73.0; needs npx (Node.js) on PATH"
        self.labels.clear()
        self.dialog.set_agents([*self.ROWS, {"id": "codex", "name": "Codex", "state": needs, "ready": False,
                                             "installable": False, "installed": True}])
        self.assertEqual((self.texts("ready"), self.texts("missing"), self.texts("detail")),
                         (["Ready"], ["Not installed"], ["On PATH: /opt/bin/claude-agent-acp", needs]))

    def test_set_agents_replaces_the_rows(self):
        self.labels.clear()
        self.dialog.set_agents([dict(self.ROWS[1], state="Installed by MaxFCAgent, version 0.73.0",
                                     ready=True, installable=False)])
        self.assertEqual(self.texts(), ["Gemini", "Ready", "Installed by MaxFCAgent, version 0.73.0"])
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

    def test_only_an_agent_maxfcagent_did_not_install_can_be_taken_out_and_added_back(self):
        path = {"claude-agent-acp": "/opt/claude", "agy": "/opt/agy"}
        installed = {"claude-acp": CLAUDE}
        self.dialog.set_agents(self.module.agent_rows(
            providers.available_providers("", which(path), installed, hidden=["codex"]), installed, which(path),
            hidden=["codex"]))
        self.assertEqual((list(self.dialog.hide_buttons), list(self.dialog.restore_buttons)),
                         (["antigravity"], ["codex"]))
        self.assertEqual((list(self.dialog.install_buttons), list(self.dialog.uninstall_buttons)),
                         (["gemini"], ["claude"]))
        self.assertNotIn("codex", self.dialog.web_boxes)
        self.dialog.hide_buttons["antigravity"].clicked.emit()
        self.dialog.restore_buttons["codex"].clicked.emit()
        self.assertEqual(self.customs, [("hide", "antigravity"), ("restore", "codex")])

    def test_a_custom_agent_offers_edit_and_remove(self):
        self.dialog.set_agents([{"id": "custom:1", "name": "Goose", "state": "Command: goose acp", "ready": True,
                                 "installable": False, "installed": False, "custom": True}])
        self.dialog.custom_edit_buttons["custom:1"].clicked.emit()
        self.dialog.custom_remove_buttons["custom:1"].clicked.emit()
        self.dialog.add_agent_button.clicked.emit()
        self.assertEqual(self.customs, [("edit", "custom:1"), ("remove", "custom:1"), "add"])
        self.assertEqual((self.dialog.web_boxes, self.dialog.uninstall_buttons), ({}, {}))

    def test_set_agents_with_the_rows_shown_keeps_the_buttons(self):
        button = self.dialog.install_buttons["gemini"]
        self.labels.clear()
        self.dialog.set_agents([dict(row) for row in self.ROWS])
        self.assertIs(self.dialog.install_buttons["gemini"], button)
        self.assertEqual(self.labels, [])

    WEB_ROWS = [{"id": entry["provider"], "name": entry["name"], "state": "Not installed", "ready": False,
                 "installable": True, "installed": False} for entry in agents.CURATED]

    def test_claude_codex_and_gemini_have_a_web_switch_with_the_saved_state_also_when_not_installed(self):
        """S9."""
        self.params.bools["WebCodex"] = False
        self.labels.clear()
        self.dialog.set_agents(self.WEB_ROWS)
        self.assertEqual({name: box.isChecked() for name, box in self.dialog.web_boxes.items()},
                         {"claude": True, "codex": False, "gemini": True})
        self.assertEqual({box.args for box in self.dialog.web_boxes.values()}, {("Web",)})
        self.assertEqual(self.texts(), ["Claude", "Not installed", "Codex", "Not installed", "Gemini", "Not installed",
                                        "Antigravity", "Not installed", "The web cannot be turned off here"])

    def test_the_agents_tab_says_what_the_web_switch_covers(self):
        [note] = [text for text in self.texts() if text.startswith("Web: ")]
        for part in ("search and page tools", "next New chat", "agent's service", "programs it runs",
                     "custom command", "cannot be turned off"):
            self.assertIn(part, note)

    def test_ok_saves_the_web_switches_that_changed(self):
        self.params.bools["WebGemini"] = False
        self.dialog.set_agents(self.WEB_ROWS)
        self.dialog.web_boxes["claude"].setChecked(False)
        self.dialog.web_boxes["gemini"].setChecked(True)
        self.assertEqual(self.params.bools, {"WebGemini": False}, "nothing is saved before OK")
        self.dialog.ok_button.clicked.emit()
        self.assertEqual((self.params.bools["WebClaude"], self.params.bools["WebGemini"]), (False, True))
        self.assertNotIn("WebCodex", self.params.bools)

    def test_cancel_saves_no_web_switch(self):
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
            {"id": "api:1", "name": "DeepSeek", "server": "api.deepseek.com", "models": "b"},
            {"id": "api:2", "name": "Ollama", "server": "localhost:11434", "models": "a"}])
        shown = [text for text in self.texts() if text in ("DeepSeek", "api.deepseek.com", "Ollama", "localhost:11434")]
        self.assertEqual(shown, ["DeepSeek", "api.deepseek.com", "Ollama", "localhost:11434"])
        self.assertEqual(self.texts("detail")[-4:], ["api.deepseek.com", "b", "localhost:11434", "a"])
        [note] = [text for text in self.texts() if "has no web search" in text]
        for part in ("only MaxFCAgent's tools", "go to the provider's server", "system keyring", "Antigravity can read"):
            self.assertIn(part, note)

    def test_a_long_name_or_server_is_elided_in_its_row(self):
        """A server at its start: its end is the domain, whose owner gets the key."""
        self.labels.clear()
        self.tooltips.clear()
        server = "api.deepseek.com." + "s" * 200 + ".evil.example:8443"
        self.dialog.set_apis([{"id": "api:1", "name": "a<b>&" + "n" * 55, "server": server, "models": ""}])
        self.assertEqual(self.texts(), ["a<b>&" + "n" * 34 + "…", "…" + "s" * 21 + ".evil.example:8443"])
        self.assertEqual(self.tooltips, ["<p>a&lt;b&gt;&amp;" + "n" * 55 + "</p>", "<p>%s</p>" % server])
        self.labels.clear()
        self.dialog.set_apis([{"id": "api:1", "name": "n" * 40, "server": "s" * 40, "models": ""}])
        self.assertEqual(self.texts(), ["n" * 40, "s" * 40])

    def test_without_providers_the_api_tab_says_so(self):
        self.assertNotIn("No providers yet", self.texts())
        self.labels.clear()
        self.dialog.set_apis([])
        self.assertEqual(self.texts("empty"), ["No providers yet"])

    def test_a_web_switch_not_saved_yet_outlives_taking_the_agent_out(self):
        self.dialog.set_agents(self.WEB_ROWS)
        self.dialog.web_boxes["codex"].setChecked(False)
        self.dialog.set_agents([dict(row, hidden=row["id"] == "codex") for row in self.WEB_ROWS])
        self.assertNotIn("codex", self.dialog.web_boxes)
        self.dialog.set_agents(self.WEB_ROWS)
        self.assertIs(self.dialog.web_boxes["codex"].isChecked(), False)
        self.dialog.set_agents([dict(row, hidden=row["id"] == "codex") for row in self.WEB_ROWS])
        self.dialog.ok_button.clicked.emit()
        self.assertEqual(self.params.bools, {"WebCodex": False, "AgentSandbox": True})

    def test_the_agents_and_api_tabs_say_who_answers_for_the_use_of_a_provider(self):
        notes = [text for text in self.texts() if "terms of its provider and of your account" in text]
        self.assertEqual(len(notes), 2)
        self.assertIn("You are responsible for that use", notes[0])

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
        self.assertIs(self.scrolled[2], page.form)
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
        self.assertEqual(self.params.strings, {"AllowedFolders": "", "ReadOnlyFolders": native("/data/a")})

    def test_cancel_saves_nothing(self):
        self.edit_folders()
        self.dialog.cancel_button.clicked.emit()
        self.assertEqual((self.params.strings, self.params.bools), ({"AllowedFolders": "/data/a"}, {}))
        self.assertEqual(self.dialog.closed_with, ["reject"])


if __name__ == "__main__":
    unittest.main()
