# SPDX-License-Identifier: LGPL-3.0-only
"""S7, S8 adding, editing and removing a provider in the chat's settings (freecad/maxfcagent/chat/api_dialog.py and the
dock), on the stubs of test_chat_dock: no Qt, no FreeCAD, a fake keyring and a server on 127.0.0.1."""

import json
import os
import socket
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the shared helpers, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

import test_api_client as loopback  # noqa: E402 (its loopback server)
import test_chat_dock as stubs  # noqa: E402 (its Qt and FreeCAD)
from freecad.maxfcagent.chat import api_providers, theme  # noqa: E402,F401 (for good, not under the stubs)

KEY, NEW_KEY = "sk-first-1234567890", "sk-second-0987654321"
DEEPSEEK = {"id": "api:1", "name": "DeepSeek", "url": "https://api.deepseek.com", "models": ["deepseek-chat"],
            "images": False}
ORIGIN = "https://api.deepseek.com:443"
YES = stubs.QMessageBox.StandardButton.Yes
MEMORY_ONLY = "The key could not be saved in the system keyring (no). It is kept in memory only, until FreeCAD closes."


class DialogCase(unittest.TestCase):
    """A chat dock on the stubs of ``ChatDockTest``, whose tests are not run again here."""

    start_bridge, open, ready = stubs.ChatDockTest.start_bridge, stubs.ChatDockTest.open, stubs.ChatDockTest.ready
    connect = stubs.ChatDockTest.connect
    pick_add, send = stubs.ChatDockTest.pick_add, stubs.ChatDockTest.send

    def setUp(self):
        stubs.ChatDockTest.setUp(self)
        self.module = self.dock_module.api_dialog
        self.saved_params["Provider"] = "claude"
        self.threads = set()  # that dialled
        for patch in (mock.patch.object(socket, "create_connection", self.dial),
                      mock.patch.object(self.dock_module.api_providers, "agent_tools", lambda images: ([], None))):
            patch.start()
            self.addCleanup(patch.stop)

    def dial(self, address, timeout=None, source_address=None):
        assert address[0] == "127.0.0.1", "a test would reach the network: %s" % (address,)
        self.threads.add(threading.current_thread())
        return loopback.create_connection(address, timeout)

    def store(self, *entries, **keys):
        """Provider entries in the preference, and the key of the first one."""
        self.saved_params["ApiProviders"] = json.dumps(entries)
        if "key" in keys:
            url = self.dock_module.api_providers.url_origin(entries[0]["url"])
            self.key_store.saved[entries[0]["id"]] = (url, keys["key"])

    def entries(self):
        return json.loads(self.saved_params.get("ApiProviders", "[]"))

    @staticmethod
    def pump(until, turns=2000):
        """Run what waits in Qt's event loop, one timer at a time, until ``until()``."""
        for _ in range(turns):
            if until():
                return
            if stubs.QTimer.pending:
                stubs.QTimer.pending.pop(0)[1]()
            for timer in list(stubs.QTimer.instances):
                timer.fire()
            threading.Event().wait(0.002)
        raise AssertionError("it does not happen")

    def settle(self, dialog):
        self.pump(lambda: not dialog._jobs)

    def add(self, dock):
        """Click "Add provider…"; returns the dialog."""
        self.pick_add(dock).add_api_button.clicked.emit()
        return dock.api_dialog

    def edit(self, dock, provider_id="api:1"):
        self.pick_add(dock).edit_buttons[provider_id].clicked.emit()
        return dock.api_dialog

    @staticmethod
    def fill(dialog, **fields):
        for name, value in fields.items():
            widget = getattr(dialog, name)
            (widget.setPlainText if name == "models" else widget.setText)(value)

    @staticmethod
    def key_error(text):
        return api_providers.KeyStoreError(text)

    def names(self, dock):
        return [name for name, _ in dock.topbar.provider_combo.items]


class DecisionTests(DialogCase):
    def test_a_preset_fills_in_the_name_and_the_address(self):
        fill, (deepseek, nan, *_) = self.module.fill, self.dock_module.api_providers.PRESETS
        self.assertEqual(fill(nan, "", ""), ("NaN", nan.url))
        self.assertEqual(fill(nan, "DeepSeek", deepseek.url), ("NaN", nan.url))
        self.assertEqual(fill(nan, "Mine", "https://x"), ("Mine", nan.url))
        self.assertEqual(fill(None, "NaN", nan.url), ("", ""))
        self.assertEqual(fill(None, "Mine", "https://x"), ("Mine", "https://x"))

    def test_the_names_of_the_models(self):
        self.assertEqual(self.module.models_of(" a \n\nb, c,a\r\n"), ["a", "b", "c"])
        self.assertEqual(self.module.with_model("b\na", "c", True), "b\na\nc")
        self.assertEqual(self.module.with_model("b\na\nc", "a", False), "b\nc")

    def test_the_filter_wants_every_word_in_any_case(self):
        for words, found in (("", True), ("QWEN 32", True), ("32b coder", True), ("qwen 7b", False)):
            self.assertEqual(self.module.matches(words, "qwen/Qwen3-Coder-32B"), found, words)

    def test_what_is_said_of_the_key(self):
        note, needed = self.module.key_note, "This provider needs a key."
        moved = "The address is on another server: enter the key again. The saved one is not sent there."
        url, same, other = "https://api.deepseek.com", "https://API.deepseek.com:443/v1", "https://api.deepseek.org"
        for arguments, text in (
                ((url,), needed),
                (("http://localhost:11434/v1",), "No key is needed for most servers on this computer."),
                (("https:/",), "The key is kept in the system keyring."),
                ((same, url, "keyring"), "Saved: leave empty to keep it."),
                ((same, url, "session"), "Saved only until FreeCAD closes: leave empty to keep it."),
                ((same, url, "looking"), "Looking for the saved key…"), ((same, url, None), needed),
                ((same, url, "It is locked."), "It is locked. Leave empty to keep the saved key, if there is one."),
                ((other, url, "keyring"), moved), ((other, url, "looking"), moved), ((other, url, None), needed)):
            with self.subTest(arguments):
                self.assertEqual(note(*arguments), text)

    def test_when_a_key_has_to_be_typed(self):
        url, local = "https://api.deepseek.com", "http://localhost:11434"
        for arguments, missing in (((url, None, None), True), ((local, None, None), False),
                                   ((url, url, "keyring"), False), ((url, url, "looking"), False),
                                   ((url, url, None), True), (("https://a.example", url, "keyring"), True),
                                   ((local, url, "keyring"), False)):
            self.assertEqual(self.module.key_missing(*arguments), missing, arguments)


class AddTests(DialogCase):
    def test_the_dialog_as_it_opens(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        self.assertEqual([name for name, _ in dialog.preset.items],
                         ["DeepSeek", "NaN", "OpenCode Go", "OpenRouter", "Ollama", "Other"])
        self.assertEqual((dialog.name.text(), dialog.url.text(), dialog.key.text(), dialog.images.isChecked()),
                         ("DeepSeek", "https://api.deepseek.com", "", False))
        dialog.key.setEchoMode.assert_called_once_with(stubs.QLineEdit.EchoMode.Password)
        self.assertIs(dialog.args[-1], dock.config_dialog)
        dialog.open.assert_called_once_with()
        dialog.save_button.setDefault.assert_called_once_with(True)
        dialog.key_note.setText.assert_called_with("This provider needs a key.")
        dialog.preset.setCurrentIndex(4)
        self.assertEqual((dialog.name.text(), dialog.url.text()), ("Ollama", "http://localhost:11434/v1"))
        dialog.key_note.setText.assert_called_with("No key is needed for most servers on this computer.")
        self.assertEqual(self.key_store.calls, [])
        for url, preset in (("http://localhost:11434/v2", "Other"), ("https://openrouter.ai/api/v1/", "OpenRouter")):
            dialog.url.setText(url)
            self.assertEqual((dialog.preset.current(), dialog.name.text(), dialog.url.text()), (preset, "Ollama", url))

    def test_the_text_of_servers_and_keyrings_is_plain(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        for label in (dialog.error, dialog.status, dialog.key_note):
            label.setTextFormat.assert_called_once_with(self.qt.TextFormat.PlainText)

    def test_every_field_has_a_label_with_a_mnemonic(self):
        dock, _ = self.ready()
        since = len(stubs.Widget.instances)
        dialog = self.add(dock)
        buddies = {w.setBuddy.call_args[0][0]: w.args[0] for w in stubs.Widget.instances[since:]
                   if type(w).__name__ == "QLabel" and w.setBuddy.called}
        self.assertEqual(buddies, {dialog.preset: "&Preset:", dialog.name: "&Name:", dialog.url: "&Address:",
                                   dialog.key: "API &key:", dialog.models: "&Models:"})

    def test_adding_keeps_the_running_chat_and_offers_the_provider(self):
        dock, proc = self.ready()
        dialog = self.add(dock)
        self.fill(dialog, key=" %s " % KEY, models="deepseek-chat\ndeepseek-reasoner")
        dialog.images.setChecked(True)
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        [entry] = self.entries()
        self.assertEqual(entry, dict(DEEPSEEK, id=entry["id"], models=["deepseek-chat", "deepseek-reasoner"],
                                     images=True))
        self.assertEqual(self.key_store.saved, {entry["id"]: (ORIGIN, KEY)})
        dialog.accept.assert_called_once_with()
        self.assertEqual(self.names(dock), ["Claude", "Codex", "Custom", "DeepSeek", "Add…"])
        self.assertEqual((dock.controller.provider, self.saved_params["Provider"]), ("claude", "claude"))
        self.assertEqual(list(dock.config_dialog.edit_buttons), [entry["id"]], "the open settings follow")
        self.assertNotIn("terminate", proc.calls)
        self.assertTrue(dock.controller.can_send)
        self.assertEqual(dialog.key.text(), "")
        self.assertNotIn(KEY, repr(self.saved_params) + repr(dock.controller.transcript) + repr(vars(dialog)))

    def test_the_first_provider_is_shown_ready_to_connect(self):
        providers = self.dock_module.providers
        entries = self.dock_module.api_providers.entries
        with mock.patch.object(providers, "available", lambda: providers.available_providers(
                "", lambda name: None, {}, entries())):
            dock = self.dock_module.open_chat()
            self.assertFalse(dock.controller.running)
            dialog = self.add(dock)
            dialog.preset.setCurrentIndex(4)  # Ollama
            self.fill(dialog, models="qwen3")
            dialog.save_button.clicked.emit()
            self.assertFalse(dock.controller.running)
            self.connect(dock)
        [entry] = self.entries()
        self.assertTrue(dock.controller.running)
        self.assertEqual(dock.controller.provider, entry["id"])
        self.assertEqual(self.names(dock), ["Ollama", "Add…"])
        self.assertEqual(self.key_store.calls, [], "none was typed")

    def test_what_is_missing_is_said_and_nothing_is_saved(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        for fields, text in (({}, "Enter at least one model."), ({"models": "m"}, "Enter the API key."),
                             ({"name": " "}, "Enter a name."),
                             ({"name": "X", "url": "http://api.example.com"}, "The provider's address must start with "
                              "https://; http:// is only for a server on this computer (localhost).")):
            self.fill(dialog, **fields)
            dialog.save_button.clicked.emit()
            dialog.error.setText.assert_called_with(text)
        dialog.accept.assert_not_called()
        self.assertEqual((self.entries(), self.key_store.calls), ([], []))

    def test_a_key_that_is_refused_is_said_and_can_be_corrected(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        self.fill(dialog, key=KEY, models="m")
        self.key_store.fail = "The API key was not saved."
        dialog.save_button.clicked.emit()
        dialog.form.setEnabled.assert_called_with(False)
        dialog.save_button.clicked.emit()  # even if the click got through
        self.settle(dialog)
        dialog.error.setText.assert_called_with("The API key was not saved.")
        dialog.form.setEnabled.assert_called_with(True)
        self.assertEqual((len(self.key_store.calls), self.entries(), dialog.key.text()), (1, [], KEY))
        self.key_store.fail = None
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        self.assertEqual(len(self.entries()), 1)

    def test_a_key_kept_only_in_memory_is_said_before_the_dialog_closes(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        self.key_store.note = MEMORY_ONLY
        self.fill(dialog, key=KEY, models="m")
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        dialog.status.setText.assert_called_with(MEMORY_ONLY)
        dialog.accept.assert_not_called()
        dialog.save_button.hide.assert_called_once_with()
        dialog.cancel_button.setText.assert_called_with("Close")
        self.assertEqual((len(self.entries()), dialog.key.text()), (1, ""))
        dialog.cancel_button.clicked.emit()
        stubs.run_event_loop()
        self.assertEqual((len(self.entries()), len(self.key_store.saved)), (1, 1))

    def test_cancel_while_the_key_is_being_saved_adds_nothing(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        self.fill(dialog, key=KEY, models="m")
        self.key_store.open.clear()  # the unlock prompt
        dialog.save_button.clicked.emit()
        self.assertTrue(self.key_store.waiting.wait(loopback.PATIENCE))
        dialog.cancel_button.clicked.emit()
        dialog.reject.assert_called_once_with()
        self.assertEqual(dialog.key.text(), "")
        self.key_store.open.set()
        self.pump(lambda: not stubs.QTimer.pending)
        self.assertEqual([name for name, *_ in self.key_store.calls], ["save", "delete"])
        self.assertEqual((self.entries(), self.key_store.saved), ([], {}))

    def test_a_cancel_after_the_key_was_saved_still_adds_nothing(self):
        """R3-late-cancel-still-adds-provider: the worker is done, and the dialog has not heard of it yet."""
        for fail in (None, "The key could not be removed from the system keyring (no)."):
            with self.subTest(fail):
                self.setUp()
                dock, _ = self.ready()
                dialog = self.add(dock)
                self.fill(dialog, key=KEY, models="m")
                dialog.save_button.clicked.emit()
                dialog._jobs["save"][0]._thread.join(loopback.PATIENCE)
                self.key_store.fail = fail
                dialog.cancel_button.clicked.emit()
                self.pump(lambda: not stubs.QTimer.pending)
                self.assertEqual([name for name, *_ in self.key_store.calls], ["save", "delete"])
                self.assertEqual((self.entries(), len(self.key_store.saved)), ([], 1 if fail else 0))
                self.assertEqual([call[2] for call in stubs.QMessageBox.warnings], [fail] if fail else [])

    def test_a_cancel_while_the_key_is_being_saved_tells_that_it_stayed(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        self.fill(dialog, key=KEY, models="m")
        self.key_store.open.clear()  # the unlock prompt
        dialog.save_button.clicked.emit()
        self.assertTrue(self.key_store.waiting.wait(loopback.PATIENCE))
        dialog.cancel_button.clicked.emit()
        dock.config_dialog.reject()  # the settings are closed too
        text = "The key could not be removed from the system keyring (no)."
        with mock.patch.object(self.key_store, "delete", side_effect=self.key_error(text)):
            self.key_store.open.set()
            self.pump(lambda: not stubs.QTimer.pending)
        self.assertEqual((self.entries(), len(self.key_store.saved)), ([], 1))
        self.assertEqual([(call[0], call[2]) for call in stubs.QMessageBox.warnings], [(dock, text)])

    def test_a_closed_dialog_is_released(self):
        dock, _ = self.ready()
        dialog = self.add(dock)
        dialog.setAttribute.assert_called_once_with(self.qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect.call_args[0][0](0)
        self.assertIsNone(dock.api_dialog)


class ModelListTests(DialogCase):
    LIST = loopback.full({"data": [{"id": "qwen-32b"}, {"id": "Llama"}, {"id": "qwen-7b"}]})

    def fetch(self, *replies, **fields):
        """The add dialog, once its list came, or failed, from a server that gives ``replies``."""
        self.server = loopback.Server(*replies)
        self.addCleanup(self.server.close)
        dock, _ = self.ready()
        dialog = self.add(dock)
        self.fill(dialog, url="http://127.0.0.1:%d/v1" % self.server.port, **fields)
        dialog.fetch_button.clicked.emit()
        return dialog

    def checked(self, dialog):
        return [item.text() for item in dialog.list.items if item.state is self.qt.CheckState.Checked]

    def test_the_user_picks_from_the_list_with_a_filter(self):
        dialog = self.fetch(self.LIST, key=KEY, models="typed\nLlama")
        dialog.fetch_button.setEnabled.assert_called_with(False)
        self.settle(dialog)
        self.assertIn(b"Bearer " + KEY.encode(), self.server.requests[0])
        self.assertNotIn(threading.main_thread(), self.threads)
        dialog.fetch_button.setEnabled.assert_called_with(True)
        dialog.picker.show.assert_called_once_with()
        self.assertEqual([item.text() for item in dialog.list.items], ["Llama", "qwen-32b", "qwen-7b"])
        self.assertEqual(self.checked(dialog), ["Llama"])
        dialog.filter.setText("qwen")
        self.assertEqual([item.hidden for item in dialog.list.items], [True, False, False])
        dialog.list.items[2].setCheckState(self.qt.CheckState.Checked)
        dialog.list.items[0].setCheckState(self.qt.CheckState.Unchecked)
        self.assertEqual(dialog.models.toPlainText(), "typed\nqwen-7b")
        dialog.models.setPlainText("qwen-32b")
        self.assertEqual(self.checked(dialog), ["qwen-32b"], "the marks follow what is typed")

    def test_an_error_is_shown_without_the_key(self):
        dialog = self.fetch(loopback.full({"error": {"message": "<b>no</b> " + KEY}}, "401 No"), key=KEY)
        self.settle(dialog)
        dialog.error.setText.assert_called_with("The server answered with error 401: <b>no</b> ***")
        dialog.picker.show.assert_not_called()

    def test_an_empty_list_and_a_bad_address(self):
        dialog = self.fetch(loopback.full({"data": []}))
        self.settle(dialog)
        dialog.status.setText.assert_called_with("The provider lists no models. Type their names.")
        self.fill(dialog, url="nowhere")
        dialog.fetch_button.clicked.emit()
        dialog.error.setText.assert_called_with("The provider's address must be http:// or https:// followed by a "
                                                "server name.")
        self.assertEqual(dialog._jobs, {})

    def test_cancel_ends_the_request(self):
        dialog = self.fetch(loopback.hold(loopback.head()))
        self.assertTrue(self.server.reached.wait(loopback.PATIENCE))
        job = dialog._jobs["fetch"][0]
        dialog.cancel_button.clicked.emit()
        job._thread.join(loopback.PROMPT)
        self.assertFalse(job._thread.is_alive())
        dialog.reject.assert_called_once_with()

    def test_saving_does_not_wait_for_the_list(self):
        dialog = self.fetch(loopback.hold(loopback.head()), models="m")
        self.assertTrue(self.server.reached.wait(loopback.PATIENCE))
        dialog.save_button.clicked.emit()
        dialog.accept.assert_called_once_with()
        self.assertEqual((dialog._jobs, len(self.entries())), ({}, 1))

    def test_the_list_can_be_fetched_again_after_a_save_that_failed(self):
        """R2/R3-fetch-button-stays-disabled-after-failed-save"""
        dialog = self.fetch(loopback.hold(loopback.head()), self.LIST, key=KEY, models="m")
        self.assertTrue(self.server.reached.wait(loopback.PATIENCE))
        self.key_store.fail = "no"
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        dialog.error.setText.assert_called_with("no")
        dialog.fetch_button.setEnabled.assert_called_with(True)
        dialog.fetch_button.clicked.emit()
        self.settle(dialog)
        self.assertEqual(len(dialog.list.items), 3)

    def test_an_edit_uses_the_saved_key_only_on_its_server(self):
        first, second = (loopback.Server(self.LIST) for _ in range(2))
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        self.store(dict(DEEPSEEK, url="http://127.0.0.1:%d/v1" % first.port), key=KEY)
        dock, _ = self.ready()
        dialog = self.edit(dock)
        for server in (first, second):
            self.fill(dialog, url="http://127.0.0.1:%d/v1" % server.port)
            dialog.fetch_button.clicked.emit()
            self.settle(dialog)
        self.assertIn(KEY.encode(), first.requests[0])
        self.assertNotIn(b"authorization", second.requests[0].lower())


class EditTests(DialogCase):
    def test_the_dialog_says_there_is_a_key_and_never_shows_it(self):
        self.store(DEEPSEEK, key=KEY)
        dock, _ = self.ready()
        dialog = self.edit(dock)
        dialog.setWindowTitle.assert_called_with("Edit DeepSeek")
        dialog.key_note.setText.assert_called_with("Looking for the saved key…")
        self.settle(dialog)
        dialog.key_note.setText.assert_called_with("Saved: leave empty to keep it.")
        self.assertEqual((dialog.preset.current(), dialog.name.text(), dialog.url.text(), dialog.models.toPlainText(),
                          dialog.key.text()), ("DeepSeek", "DeepSeek", DEEPSEEK["url"], "deepseek-chat", ""))
        self.assertNotIn(KEY, repr(vars(dialog)) + repr(dialog.key_note.setText.mock_calls))
        dialog.url.setText("https://api.deepseek.org")
        dialog.key_note.setText.assert_called_with("The address is on another server: enter the key again. The saved "
                                                   "one is not sent there.")
        dialog.save_button.clicked.emit()
        dialog.error.setText.assert_called_with("Enter the API key.")
        self.assertEqual(self.entries(), [DEEPSEEK])

    def test_every_way_to_close_ends_every_job(self):
        """R3-key-lookup-outlives-accepted-dialog: a later poll would use deleted widgets."""
        for close in (lambda dialog: dialog.save_button.clicked.emit(), lambda dialog: dialog.reject(),  # Esc
                      lambda dialog: dialog.cancel_button.clicked.emit()):
            self.setUp()
            self.store(DEEPSEEK, key=KEY)
            dock, _ = self.ready()
            self.key_store.open.clear()  # the keyring waits for the user
            dialog = self.edit(dock)
            self.assertEqual(list(dialog._jobs), ["look"])
            job = dialog._jobs["look"][0]
            close(dialog)
            self.assertEqual(dialog._jobs, {})
            said = len(dialog.key_note.setText.mock_calls)
            self.key_store.open.set()
            job._thread.join(loopback.PATIENCE)
            self.pump(lambda: not stubs.QTimer.pending)
            self.assertEqual(len(dialog.key_note.setText.mock_calls), said)

    def test_an_edit_lets_the_chat_ask_the_keyring_again(self):
        """With or without a key typed; that of another provider does not count."""
        self.store(DEEPSEEK, dict(DEEPSEEK, id="api:2", name="Two"))
        dock, _ = self.ready()
        keys, asked = self.dock_module.api_providers.KEYS, []
        for provider_id in ("api:2", "api:1"):
            before = keys.version("api:1")
            dialog = self.edit(dock, provider_id)
            self.settle(dialog)
            self.fill(dialog, key=KEY, models="x")
            dialog.save_button.clicked.emit()
            self.settle(dialog)
            asked.append(keys.version("api:1") != before)
        before = keys.version("api:1")
        dialog = self.edit(dock)
        self.settle(dialog)
        dialog.save_button.clicked.emit()
        self.assertEqual((asked, keys.version("api:1") != before), ([False, True], True))

    def test_an_edit_of_other_fields_keeps_the_key_in_memory(self):
        """R3-metadata-edit-drops-old-server-key: a chat still on the server the provider then leaves needs it."""
        self.store(DEEPSEEK, key=KEY)
        dock, _ = self.ready()
        keys = self.dock_module.api_providers.KEYS
        reading = threading.Thread(target=keys.read, args=("api:1", DEEPSEEK["url"]))
        reading.start()
        reading.join(loopback.PATIENCE)
        dialog = self.edit(dock)
        self.settle(dialog)
        self.fill(dialog, name="Mine")
        dialog.save_button.clicked.emit()
        dialog = self.edit(dock)
        self.settle(dialog)
        self.fill(dialog, url="https://api.example.com", key=NEW_KEY)
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        self.assertEqual(keys.read("api:1", DEEPSEEK["url"]), KEY)  # on this thread: the keyring is not asked

    def test_without_a_new_key_the_saved_one_stays(self):
        self.store(DEEPSEEK, key=KEY)
        dock, proc = self.ready()
        dialog = self.edit(dock)
        dialog.in_use_note.show.assert_not_called()
        self.fill(dialog, name="Mine", models="x")
        dialog.save_button.clicked.emit()
        dialog.accept.assert_called_once_with()
        self.assertEqual(self.entries(), [dict(DEEPSEEK, name="Mine", models=["x"])])
        self.assertIn("Mine", self.names(dock))
        self.pump(lambda: not stubs.QTimer.pending)
        self.assertEqual((self.key_store.saved, len(self.key_store.calls)), ({"api:1": (ORIGIN, KEY)}, 1))
        self.assertNotIn("terminate", proc.calls)

    def test_a_new_key_replaces_it(self):
        self.store(DEEPSEEK, key=KEY)
        dock, _ = self.ready()
        dialog = self.edit(dock)
        self.fill(dialog, url="https://api.example.com/v1", key=NEW_KEY)
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        self.assertEqual(self.key_store.saved, {"api:1": ("https://api.example.com:443", NEW_KEY)})
        self.assertEqual([entry["url"] for entry in self.entries()], ["https://api.example.com/v1"])

    def test_a_new_chat_asks_again_when_the_one_in_use_moved_to_another_server(self):
        """Its id is the same, but its data would go to a service the user never accepted."""
        self.store(DEEPSEEK, key=KEY)
        self.saved_params["Provider"] = "api:1"
        dock = self.dock_module.open_chat()
        self.connect(dock)
        client = dock.controller._client
        dialog = self.edit(dock)
        self.fill(dialog, url="https://openrouter.ai/api/v1", key=NEW_KEY)
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        moved = lambda provider: "openrouter" in provider.get("url", "")  # noqa: E731
        with mock.patch.object(self.dock_module.consent, "needed", moved):
            stubs.QMessageBox.answer, stubs.QMessageBox.questions = stubs.QMessageBox.StandardButton.No, []
            dock.topbar.new_button.clicked.emit()
            self.assertIn("gets this at openrouter.ai:", stubs.QMessageBox.questions[0][2])
            self.assertIs(dock.controller._client, client, "No keeps the chat")
            dock.controller.start()  # whoever calls it
            self.assertFalse(dock.controller.running)
            self.assertEqual(dock.controller.transcript[-1]["text"],
                             "DeepSeek is not accepted yet: click Connect to see what it gets.")

    def test_the_one_in_use_goes_on_until_the_next_new_chat(self):
        self.store(DEEPSEEK, key=KEY)
        self.saved_params["Provider"] = "api:1"
        dock = self.dock_module.open_chat()
        self.connect(dock)
        client = dock.controller._client
        dialog = self.edit(dock)
        dialog.in_use_note.setText.assert_called_with(
            "The chat is using this provider: the changes apply from the next New chat.")
        self.fill(dialog, models="other")
        dialog.save_button.clicked.emit()
        self.assertIs(dock.controller._client, client)
        self.assertEqual((client.closed, client.models), (False, ["deepseek-chat"]))
        dock.topbar.new_button.clicked.emit()
        self.assertEqual(dock.controller._client.models, ["other"])

    def test_a_cancel_after_the_key_was_replaced_finishes_the_edit(self):
        """Else the provider would stay on the old server without its key."""
        self.store(DEEPSEEK, key=KEY)
        dock, _ = self.ready()
        dialog = self.edit(dock)
        self.settle(dialog)
        self.key_store.waiting.clear()
        self.key_store.open.clear()
        self.fill(dialog, url="https://api.example.com", key=NEW_KEY)
        dialog.save_button.clicked.emit()
        self.assertTrue(self.key_store.waiting.wait(loopback.PATIENCE))
        dialog.cancel_button.clicked.emit()
        self.key_store.open.set()
        self.pump(lambda: not stubs.QTimer.pending)
        self.assertEqual([entry["url"] for entry in self.entries()], ["https://api.example.com"])
        self.assertEqual(self.key_store.saved, {"api:1": ("https://api.example.com:443", NEW_KEY)})

    def test_an_edit_of_a_provider_removed_meanwhile_leaves_no_key(self):
        self.store(DEEPSEEK, key=KEY)
        dock, _ = self.ready()
        dialog = self.edit(dock)
        self.fill(dialog, key=NEW_KEY)
        self.dock_module.api_providers.remove("api:1")
        dialog.save_button.clicked.emit()
        self.pump(lambda: not stubs.QTimer.pending)
        self.assertEqual((self.entries(), self.key_store.saved), ([], {}))


class RemoveTests(DialogCase):
    def remove(self, answer=YES, in_use=False, fail=None):
        self.store(DEEPSEEK, key=KEY)
        self.saved_params["ConfigPicks"] = json.dumps({"api:1": {"model": "deepseek-chat"}})
        if in_use:
            self.saved_params["Provider"] = "api:1"
        dock = self.dock_module.open_chat()
        self.connect(dock)
        client = dock.controller._client
        stubs.QMessageBox.answer = answer
        self.key_store.fail = fail
        self.pick_add(dock).remove_buttons["api:1"].clicked.emit()
        self.pump(lambda: not stubs.QTimer.pending)
        return dock, client

    def test_no_changes_nothing(self):
        dock, _ = self.remove(stubs.QMessageBox.StandardButton.No)
        [(parent, _, text, _, default)] = stubs.QMessageBox.questions
        self.assertIs(parent, dock.config_dialog)
        self.assertEqual(text, "Remove DeepSeek? Its API key is removed from the system keyring too.")
        self.assertEqual(default, stubs.QMessageBox.StandardButton.No)
        self.assertEqual((self.entries(), self.key_store.calls), ([DEEPSEEK], []))

    def test_another_one_goes_with_its_key_and_picks(self):
        dock, client = self.remove()
        self.assertEqual((self.entries(), self.key_store.saved, self.saved_params["ConfigPicks"]), ([], {}, "{}"))
        self.assertEqual((dock.controller._client, dock.controller.provider), (client, "claude"))
        self.assertNotIn("DeepSeek", self.names(dock))
        self.assertEqual(dock.config_dialog.remove_buttons, {})

    def test_the_one_in_use_ends_the_chat_and_the_next_provider_is_shown(self):
        dock, client = self.remove(in_use=True)
        self.assertIn("It is the agent in use: the current chat ends.", stubs.QMessageBox.questions[0][2])
        self.assertTrue(client.closed)
        self.assertEqual((self.saved_params["Provider"], self.entries(), self.key_store.saved), ("", [], {}))
        self.assertEqual((dock.topbar.provider_combo.current(), dock.controller.running), ("Custom", False))

    def test_a_keyring_that_fails_does_not_stop_it_and_is_told(self):
        text = "The key could not be removed from the system keyring (it is locked)."
        dock, _ = self.remove(fail=text)
        self.assertEqual((self.entries(), self.names(dock)), ([], ["Claude", "Codex", "Custom", "Add…"]))
        self.assertEqual([call[2] for call in stubs.QMessageBox.warnings], [text])


    def restart(self):
        """Quit FreeCAD, and open the chat again."""
        self.about_to_quit.emit()
        stubs.QTimer.pending.clear()
        self.dock_module._state["dock"] = None
        return self.dock_module.open_chat()

    def test_a_removal_cut_short_by_quitting_is_tried_again_at_the_next_start(self):
        text = "The key could not be removed from the system keyring (no)."
        for fail in (None, text):
            with self.subTest(fail):
                self.setUp()
                self.store(DEEPSEEK, key=KEY)
                dock = self.dock_module.open_chat()
                stubs.QMessageBox.answer = YES
                asked, cut = threading.Event(), threading.Event()
                self.addCleanup(cut.set)

                def delete(provider_id):
                    asked.set()
                    cut.wait(20)

                with mock.patch.object(self.key_store, "delete", side_effect=delete):
                    self.pick_add(dock).remove_buttons["api:1"].clicked.emit()
                    self.assertTrue(asked.wait(loopback.PATIENCE), "the thread has to ask before the patch goes")
                self.assertEqual(self.saved_params["ApiKeysToRemove"], '["api:1"]')
                cut.set()
                self.key_store.fail = fail
                dock = self.restart()
                self.pump(lambda: not stubs.QTimer.pending)
                self.assertEqual(len(self.key_store.saved), 1 if fail else 0)
                self.assertEqual([(call[0], call[2]) for call in stubs.QMessageBox.warnings], [
                    (dock, "MaxFCAgent tried again to remove the API key of a provider you removed.\n" + text)]
                    if fail else [])
                self.assertEqual(self.saved_params["ApiKeysToRemove"], "[]", "the user knows now")
                calls = len(self.key_store.calls)
                self.restart()
                self.pump(lambda: not stubs.QTimer.pending)
                self.assertEqual(len(self.key_store.calls), calls)

    def test_a_removal_the_keyring_answered_is_not_tried_again(self):
        for fail in (None, "no"):
            self.setUp()
            self.remove(fail=fail)
            self.assertEqual(self.saved_params["ApiKeysToRemove"], "[]")


class WholePathTests(DialogCase):
    def test_from_add_provider_to_an_answer(self):
        """The real dialog, storage, controller, agent and HTTP client; only Qt, FreeCAD, the tools and the keyring are
        stand-ins."""
        server = loopback.Server(loopback.full({"data": [{"id": "m1"}, {"id": "m2"}]}), loopback.chunked(
            loopback.delta(content="Hello "), loopback.delta(content="there"), loopback.delta("stop"), loopback.DONE))
        self.addCleanup(server.close)
        dock, proc = self.ready()
        dialog = self.add(dock)
        dialog.preset.setCurrentIndex(5)  # Other
        self.fill(dialog, name="Mine", url="http://127.0.0.1:%d/v1" % server.port, key=KEY)
        dialog.fetch_button.clicked.emit()
        self.settle(dialog)
        dialog.list.items[1].setCheckState(self.qt.CheckState.Checked)
        dialog.save_button.clicked.emit()
        self.settle(dialog)
        dock.topbar.provider_combo.setCurrentIndex(self.names(dock).index("Mine"))
        self.connect(dock)
        self.assertIn("terminate", proc.calls)
        self.pump(lambda: dock.controller.can_send)
        self.assertTrue(self.send(dock, "hi"))
        self.pump(lambda: not dock.controller.can_stop)
        self.assertEqual([(e["kind"], e["text"]) for e in dock.controller.transcript[-3:]],
                         [("info", "Session ready."), ("user", "hi"), ("agent", "Hello there")])
        request = server.requests[1]
        self.assertIn(b"Bearer " + KEY.encode(), request)
        self.assertEqual(json.loads(request.partition(b"\r\n\r\n")[2])["model"], "m2")
        self.assertNotIn(threading.main_thread(), self.threads)
        self.assertNotIn(KEY, repr(self.saved_params) + repr(dock.controller.transcript) + repr(vars(dialog))
                         + repr(vars(dock.controller)))


if __name__ == "__main__":
    unittest.main()
