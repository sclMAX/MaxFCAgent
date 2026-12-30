# SPDX-License-Identifier: LGPL-3.0-only
"""The agents the user adds with a command of their own (freecad/maxfcagent/chat/custom_agents.py, custom_dialog.py and
the dock), on the stubs of test_providers and test_chat_dock: no FreeCAD, no Qt."""

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the shared helpers, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

import test_chat_dock as stubs  # noqa: E402 (its Qt and FreeCAD)
from host_os import native  # noqa: E402
from test_providers import ALL, FreeCADStub, which  # noqa: E402
from freecad.maxfcagent.chat import custom_agents, providers  # noqa: E402

GOOSE = {"id": "custom:1", "name": "Goose", "command": "my-agent --acp"}
YES, NO = stubs.QMessageBox.StandardButton.Yes, stubs.QMessageBox.StandardButton.No


class CustomAgentsTests(unittest.TestCase):
    def test_a_saved_agent_is_read_back_and_an_edit_takes_its_place(self):
        other = dict(GOOSE, id="custom:2", name="Other")
        with FreeCADStub():
            custom_agents.save(dict(GOOSE, name="  Goose ", command=" my-agent --acp "), which(ALL))
            custom_agents.save(other, which(ALL))
            self.assertEqual(custom_agents.entries(), [GOOSE, other])
            custom_agents.save(dict(GOOSE, command="agy run"), which(ALL))
            self.assertEqual(custom_agents.entries(), [dict(GOOSE, command="agy run"), other])

    def test_what_is_not_valid_is_refused_with_its_reason_and_not_saved(self):
        with FreeCADStub({"CustomAgents": json.dumps([GOOSE])}) as freecad:
            for change, reason in (({"name": " "}, "Enter a name."), ({"command": " "}, "Enter the command."),
                                   ({"command": "missing --x"}, "The program missing was not found."),
                                   ({"command": 'my-agent "open'}, "The command cannot be read: No closing quotation"),
                                   ({"name": "a\tb"}, "The name has a character that cannot be shown."),
                                   ({"command": "my-agent\u00a0--acp"},
                                    "The command has a character that cannot be shown."),
                                   ({"name": "goose"}, "There is already an agent called goose."),
                                   ({"name": "Claude"}, "There is already an agent called Claude.")):
                with self.subTest(change), self.assertRaises(providers.ChatError) as caught:
                    custom_agents.save(dict(GOOSE, id="custom:2", **{"name": "New", **change}), which(ALL))
                self.assertEqual(str(caught.exception), reason)
            self.assertEqual(freecad.params.sets, [])

    def test_a_preference_edited_by_hand_offers_only_its_valid_agents(self):
        for text, found in (("no json", []), ("{}", []), (json.dumps([GOOSE, 3, {"id": "claude", "name": "x",
                                                                               "command": "y"}]), [GOOSE])):
            with self.subTest(text), FreeCADStub({"CustomAgents": text}):
                self.assertEqual(custom_agents.entries(), found)

    def test_the_command_of_the_old_preference_is_listed_and_moves_when_edited(self):
        with FreeCADStub({"AgentCommand": "my-agent --x"}) as freecad:
            [entry] = custom_agents.entries()
            self.assertEqual(entry, {"id": "custom", "name": "Custom", "command": "my-agent --x"})
            custom_agents.save(dict(entry, name="Mine"), which(ALL))
            self.assertEqual(freecad.params.values["AgentCommand"], "")
            self.assertEqual(custom_agents.entries(), [dict(entry, name="Mine")])

    def test_remove_forgets_the_agent_its_picks_and_the_choice(self):
        for values in ({"CustomAgents": json.dumps([GOOSE])}, {"AgentCommand": "my-agent"}):
            with self.subTest(values), FreeCADStub(values) as freecad:
                [entry] = custom_agents.entries()
                providers.save(entry["id"])
                providers.save_pick(entry["id"], "model", "a")
                custom_agents.remove(entry["id"])
                self.assertEqual((custom_agents.entries(), providers.saved(), providers.saved_picks(entry["id"])),
                                 ([], "", {}))
                self.assertFalse(freecad.params.values.get("AgentCommand"))

    def test_the_chat_offers_those_whose_program_is_found_after_its_own(self):
        gone = dict(GOOSE, id="custom:2", name="Gone", command="missing")
        with FreeCADStub({"AgentCommand": "my-agent", "CustomAgents": json.dumps([GOOSE, gone])}):
            offered = providers.available(which({"codex-acp": "/usr/bin/codex-acp", "my-agent": "/opt/bin/my-agent"}))
        self.assertEqual(offered[1:], [{"id": "custom", "name": "Custom", "argv": [native("/opt/bin/my-agent")]},
                                       {"id": "custom:1", "name": "Goose",
                                        "argv": [native("/opt/bin/my-agent"), "--acp"]}])

    def test_a_hidden_agent_is_not_offered_until_it_is_shown_again(self):
        found = which({"codex-acp": "/usr/bin/codex-acp", "agy": "/usr/bin/agy"})
        with FreeCADStub() as freecad:
            providers.set_hidden("codex", True)
            providers.set_hidden("codex", True)
            self.assertEqual((providers.hidden(), [p["id"] for p in providers.available(found)]),
                             (["codex"], ["antigravity"]))
            providers.set_hidden("codex", False)
            self.assertEqual([p["id"] for p in providers.available(found)], ["codex", "antigravity"])
            freecad.params.values["HiddenAgents"] = "no json"
            self.assertEqual(providers.hidden(), [])

    def test_with_every_agent_hidden_the_chat_says_where_to_add_one(self):
        with self.assertRaises(providers.ChatError) as caught:
            providers.available_providers("", which({"claude-agent-acp": "/x"}), hidden=["claude"])
        self.assertEqual(str(caught.exception), "There is no agent to use. Add one in the chat's settings (⚙).")

    def test_which_ids_are_custom(self):
        self.assertEqual([i for i in ("custom", "custom:1", "claude", "api:1", None) if providers.is_custom(i)],
                         ["custom", "custom:1"])


class CustomDialogTests(unittest.TestCase):
    """On a chat dock, whose own tests are not run again here."""

    start_bridge, open, ready = stubs.ChatDockTest.start_bridge, stubs.ChatDockTest.open, stubs.ChatDockTest.ready
    connect = stubs.ChatDockTest.connect
    COMMAND = sys.executable + " other-agent.py"

    def setUp(self):
        stubs.ChatDockTest.setUp(self)
        self.saved_params.update(Provider="claude", CustomAgents="[]")
        real = self.dock_module.providers  # the offered ones follow the preference
        patch = mock.patch.object(real, "available", lambda: real.available_providers(
            sys.executable + " fake-agent.py", stubs.fake_which, self.installed, (), custom_agents.stored(),
            real.hidden()))
        patch.start()
        self.addCleanup(patch.stop)

    def add(self, dock, name="Goose", command=None):
        dock._open_settings()
        dock.config_dialog.add_agent_button.clicked.emit()
        dialog = dock.custom_dialog
        dialog.name.setText(name)
        dialog.command.setText(self.COMMAND if command is None else command)
        dialog.save_button.clicked.emit()
        return dialog

    def names(self, dock):
        return [name for name, _ in dock.topbar.provider_combo.items]

    def test_adding_keeps_the_running_chat_offers_the_agent_and_shows_its_card(self):
        dock, proc = self.ready()
        dialog = self.add(dock)
        dialog.accept.assert_called_once_with()
        [entry] = custom_agents.stored()
        self.assertRegex(entry["id"], r"^custom:.+")
        self.assertEqual((entry["name"], entry["command"]), ("Goose", self.COMMAND))
        self.assertEqual(self.names(dock), ["Claude", "Codex", "Custom", "Goose", "Add…"])
        self.assertEqual(dock.controller.provider, "claude")
        self.assertNotIn("terminate", proc.calls)
        self.assertEqual(list(dock.config_dialog.custom_edit_buttons), ["custom", entry["id"]])

    def test_a_refused_agent_leaves_the_dialog_open_with_the_reason(self):
        dock, _ = self.ready()
        dialog = self.add(dock, command="no-such-program")
        dialog.accept.assert_not_called()
        dialog.error.setText.assert_called_with("The program no-such-program was not found.")
        self.assertEqual(custom_agents.stored(), [])

    def test_the_edit_button_opens_the_agent_and_saves_over_it(self):
        dock, _ = self.ready()
        self.add(dock)
        [entry] = custom_agents.stored()
        dock.config_dialog.custom_edit_buttons[entry["id"]].clicked.emit()
        dialog = dock.custom_dialog
        self.assertEqual((dialog.name.text(), dialog.command.text()), ("Goose", self.COMMAND))
        dialog.name.setText("Duck")
        dialog.save_button.clicked.emit()
        self.assertEqual(custom_agents.stored(), [dict(entry, name="Duck")])
        self.assertIn("Duck", self.names(dock))

    def test_remove_asks_first(self):
        dock, _ = self.ready()
        self.add(dock)
        [entry] = custom_agents.stored()
        for answer, left in ((NO, [entry]), (YES, [])):
            stubs.QMessageBox.answer = answer
            dock.config_dialog.custom_remove_buttons[entry["id"]].clicked.emit()
            self.assertEqual(custom_agents.stored(), left)
        self.assertNotIn("Goose", self.names(dock))

    def test_an_agent_on_path_is_taken_out_of_the_chat_and_added_back(self):
        dock, _ = self.ready()
        dock._open_settings()
        dock.config_dialog.hide_buttons["codex"].clicked.emit()
        self.assertIn("Codex", self.names(dock), "it asks first")
        stubs.QMessageBox.answer = YES
        dock.config_dialog.hide_buttons["codex"].clicked.emit()
        self.assertEqual((self.names(dock), dock.controller.provider), (["Claude", "Custom", "Add…"], "claude"))
        dock.config_dialog.restore_buttons["codex"].clicked.emit()
        self.assertEqual((self.names(dock), dock.controller.provider),
                         (["Claude", "Codex", "Custom", "Add…"], "claude"))

    def test_adding_back_with_no_chat_running_shows_it_only_if_the_program_is_still_there(self):
        for found, shown in ((True, "Codex"), (False, "Claude")):
            with self.subTest(found=found):
                self.setUp()
                self.saved_params["HiddenAgents"] = '["codex"]'
                dock, _ = self.ready()
                dock.controller.close()
                dock._open_settings()
                self.assertFalse(dock.controller.running)
                real = stubs.fake_which
                with mock.patch.object(stubs, "fake_which",
                                       lambda name: real(name) if found or name != "codex-acp" else None):
                    dock.config_dialog.restore_buttons["codex"].clicked.emit()
                self.assertEqual((dock.topbar.provider_combo.current(), dock.controller.running), (shown, False))

    def test_taking_out_the_agent_in_use_ends_the_chat_and_shows_the_next_one(self):
        dock, proc = self.ready()
        dock._open_settings()
        stubs.QMessageBox.answer = YES
        dock.config_dialog.hide_buttons["claude"].clicked.emit()
        self.assertIn("terminate", proc.calls)
        self.assertEqual((dock.topbar.provider_combo.current(), dock.controller.running), ("Custom", False))

    def test_a_chat_with_an_added_agent_says_its_tools_are_not_limited(self):
        dock, _ = self.ready()
        self.add(dock)
        self.connect(dock, custom_agents.stored()[0]["id"])
        self.assertEqual(stubs.QProcess.instances[-1].arguments, ["other-agent.py"])
        self.assertIn("Custom command: its own tools are not limited, and the sandbox is off.",
                      [item.get("text") for item in dock.controller.transcript])


if __name__ == "__main__":
    unittest.main()
