# SPDX-License-Identifier: LGPL-3.0-only
"""S7, S8 the providers reached through an API key (freecad/maxfcagent/chat/api_providers.py): their preference, how
they are offered, their keys and the agent of a chat. Host python, no FreeCAD, no Qt; a fake keyring and a server on
127.0.0.1."""

import json
import os
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the shared helpers, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

import test_api_agent as native  # noqa: E402
import test_api_client as loopback  # noqa: E402 (its loopback server)
from chat_test_support import FakeKeyStore  # noqa: E402
from freecad.maxfcagent.chat import api_providers, providers  # noqa: E402
from freecad.maxfcagent.chat.api_client import ApiError, Cancel  # noqa: E402
from test_providers import ALL, FreeCADStub, which  # noqa: E402

KEY, NEW_KEY = "sk-first-1234567890", "sk-second-0987654321"
DEEPSEEK = {"id": "api:1", "name": "DeepSeek", "url": "https://api.deepseek.com", "models": ["deepseek-chat"],
            "images": False}
OLLAMA = {"id": "api:2", "name": "Ollama", "url": "http://localhost:11434/v1", "models": ["qwen3", "llama"],
          "images": True}
ASK_FOR_THE_KEY = "There is no API key for %s. Enter it in the chat's settings (⚙), on the API tab."
ASKED_AGAIN = "\nYour next message asks the keyring again."


def stub(*entries, **values):
    """A FreeCAD whose preferences have ``entries``."""
    return FreeCADStub({"ApiProviders": json.dumps(entries), **values})


class StorageTests(unittest.TestCase):
    def test_entries_are_kept_in_the_addons_group(self):
        with FreeCADStub() as freecad:
            self.assertEqual(api_providers.entries(), [])
            self.assertTrue(api_providers.put(DEEPSEEK, new=True))
            self.assertTrue(api_providers.put(OLLAMA, new=True))
            self.assertEqual(api_providers.entries(), [DEEPSEEK, OLLAMA])
            self.assertEqual(json.loads(freecad.params.values["ApiProviders"]), [DEEPSEEK, OLLAMA])
            changed = dict(DEEPSEEK, name="Mine", models=["a", "b"])
            self.assertTrue(api_providers.put(changed, new=False))
            self.assertEqual(api_providers.entries(), [changed, OLLAMA])
        self.assertEqual(set(freecad.groups), {providers.PREF_GROUP})

    def test_an_entry_removed_meanwhile_is_not_put_back(self):
        with stub(OLLAMA) as freecad:
            self.assertFalse(api_providers.put(DEEPSEEK, new=False))
            self.assertEqual((api_providers.entries(), freecad.params.sets), ([OLLAMA], []))

    def test_an_id_is_new_each_time_and_one_the_key_store_takes(self):
        ids = {api_providers.new_id() for _ in range(20)}
        self.assertEqual(len(ids), 20)
        for provider_id in ids:
            self.assertRegex(provider_id, r"\Aapi:[0-9a-f-]{36}\Z")

    def test_a_key_in_the_preference_is_never_kept(self):
        with stub(dict(DEEPSEEK, key=KEY, api_key=KEY)) as freecad:
            self.assertEqual(api_providers.entries(), [DEEPSEEK])
            api_providers.put(dict(OLLAMA, key=KEY), new=True)
            self.assertNotIn(KEY, freecad.params.values["ApiProviders"])

    def test_damaged_text_gives_the_entries_that_are_valid(self):
        for text in ("", "{not json", "null", "3", '"x"', "{}", '{"id": 1}', "[" * 100000, "[1" + "0" * 5000 + "]",
                     "[null, 1, [], {}]", "\ud800"):
            with self.subTest(text[:20]), FreeCADStub({"ApiProviders": text}):
                self.assertEqual(api_providers.entries(), [])
        broken = [dict(DEEPSEEK, id="api:3", **change) for change in (
            {"name": ""}, {"name": "  "}, {"name": 5}, {"name": "a\nb"}, {"name": "\ud800"}, {"url": "http://api.deepseek.com"},
            {"url": "file:///etc"}, {"url": "https://u:p@h"}, {"url": "https://h:port"}, {"url": None}, {"url": ["x"]},
            {"models": []}, {"models": "abc"}, {"models": None}, {"models": [1, "", "\ud800"]}, {"models": {"a": 1}},
            {"url": "https://h/" + "x" * 500}, {"models": ["m" * 201]})] + [
            dict(DEEPSEEK, id=value) for value in (
                "claude", "api:", "api:a b", 7, "api:x\n", None, ["api:1"], "api:" + "x" * 200)]
        without = [{name: value for name, value in DEEPSEEK.items() if name != left} for left in ("id", "name", "url",
                                                                                                 "models")]
        with stub(*broken, DEEPSEEK, *without, dict(OLLAMA, id="api:1"), OLLAMA, 5):
            self.assertEqual(api_providers.entries(), [DEEPSEEK, OLLAMA])

    def test_what_cannot_be_read_stays_when_others_are_written(self):
        """R1-invalid-entries-dropped-on-write"""
        broken = [dict(DEEPSEEK, id="api:3", url="htps://typo"), 5, {"id": "api:4", "later": {"x": [None, "\ud800"]}}]
        changed = dict(DEEPSEEK, name="Mine")
        with stub(broken[0], DEEPSEEK, broken[1], broken[2]) as freecad:
            for write, expected in (
                    (lambda: api_providers.put(OLLAMA, new=True), [broken[0], DEEPSEEK, *broken[1:], OLLAMA]),
                    (lambda: api_providers.put(changed, new=False), [broken[0], changed, *broken[1:], OLLAMA]),
                    (lambda: api_providers.remove("api:1"), [*broken, OLLAMA])):
                write()
                self.assertEqual(json.loads(freecad.params.values["ApiProviders"]), expected)
            self.assertNotIn("ApiProvidersDamaged", freecad.params.values)

    def test_a_removed_entry_leaves_no_other_with_its_id(self):
        with stub(DEEPSEEK, dict(OLLAMA, id="api:1")):
            api_providers.remove("api:1")
            self.assertEqual(api_providers.entries(), [])

    def test_text_that_is_no_list_is_copied_once_before_it_is_replaced(self):
        for text in ('[{"id": "api:1", ]', '{"id": "api:1"}', "[" * 100000):
            with self.subTest(text[:20]), FreeCADStub({"ApiProviders": text}) as freecad:
                values = freecad.params.values
                self.assertEqual(api_providers.entries(), [])
                self.assertFalse(api_providers.put(DEEPSEEK, new=False))
                self.assertEqual(values, {"ApiProviders": text}, "reading changes nothing")
                api_providers.put(DEEPSEEK, new=True)
                self.assertEqual((json.loads(values["ApiProviders"]), values["ApiProvidersDamaged"]),
                                 ([DEEPSEEK], text))
                self.assertEqual([name for name, _ in freecad.params.sets], ["ApiProvidersDamaged", "ApiProviders"])
                api_providers.put(OLLAMA, new=True)
                values["ApiProviders"] = "damaged again"
                api_providers.remove("api:1")
                self.assertEqual(values["ApiProvidersDamaged"], text)
        with FreeCADStub() as freecad:
            api_providers.put(DEEPSEEK, new=True)
            self.assertEqual(list(freecad.params.values), ["ApiProviders"])

    def test_what_can_be_corrected_is(self):
        with stub(dict(DEEPSEEK, name=" Deep ", url=" https://api.deepseek.com ", models=[" a ", 1, "a", "", "b"],
                       images="yes")):
            self.assertEqual(api_providers.entries(),
                             [dict(DEEPSEEK, name="Deep", models=["a", "b"], images=False)])

    def test_a_long_name_is_cut_as_the_dialog_does(self):
        with stub(dict(DEEPSEEK, name="n" * 1000), dict(OLLAMA, url="http://localhost/" + "x" * 483,
                                                         models=["m" * 200])):
            first, second = api_providers.entries()
            self.assertEqual((first["name"], len(second["url"]), len(second["models"][0])), ("n" * 60, 500, 200))

    def test_a_model_name_that_is_too_long_does_not_take_its_provider_away(self):
        long = "m" * 201
        only = dict(OLLAMA, models=[long])
        with stub(dict(DEEPSEEK, models=["a", long, 1, "b"]), only) as freecad:
            self.assertEqual(api_providers.entries(), [dict(DEEPSEEK, models=["a", "b"])])
            api_providers.remove("api:1")
            self.assertEqual(json.loads(freecad.params.values["ApiProviders"]), [only], "it stays as it is")

    def test_the_removals_the_keyring_has_not_answered(self):
        with stub() as freecad:
            self.assertEqual(api_providers.pending_removals(), [])
            for provider_id in ("api:1", "api:2", "api:1"):
                api_providers.set_removal(provider_id, True)
            self.assertEqual(json.loads(freecad.params.values["ApiKeysToRemove"]), ["api:2", "api:1"])
            self.assertEqual(api_providers.pending_removals(), ["api:2", "api:1"])
            api_providers.set_removal("api:2", False)
            self.assertEqual(api_providers.pending_removals(), ["api:1"])
        for text in ("{", "3", '{"api:1": 1}', "[" * 100000, '[1, null, "claude", "api:a b", ["api:1"]]'):
            with self.subTest(text[:20]), FreeCADStub({"ApiKeysToRemove": text}):
                self.assertEqual(api_providers.pending_removals(), [])
        with stub(DEEPSEEK, ApiKeysToRemove='["api:1", "api:2"]'):
            self.assertEqual(api_providers.pending_removals(), ["api:2"], "one in use again keeps its key")

    def test_the_text_of_each_mistake(self):
        for change, text in (({"name": " "}, "Enter a name."), ({"models": []}, "Enter at least one model."),
                             ({"url": "https://h/" + "x" * 500}, "The address can have at most 500 characters."),
                             ({"models": ["m" * 201]}, "A model name can have at most 200 characters."),
                             ({"url": ""}, "The provider's address must be http:// or https:// followed by a server "
                                           "name.")):
            with self.assertRaises(ApiError) as caught:
                api_providers.checked(dict(DEEPSEEK, **change))
            self.assertEqual(str(caught.exception), text)

    def test_removing_drops_the_picks_and_the_saved_choice(self):
        picks = {"api:1": {"model": "x"}, "claude": {"model": "opus"}}
        for saved, left in (("api:1", ""), ("claude", "claude")):
            with stub(DEEPSEEK, OLLAMA, Provider=saved, ConfigPicks=json.dumps(picks)) as freecad:
                api_providers.remove("api:1")
                self.assertEqual(api_providers.entries(), [OLLAMA])
                self.assertEqual(json.loads(freecad.params.values["ConfigPicks"]), {"claude": {"model": "opus"}})
                self.assertEqual(providers.saved(), left)

    def test_presets(self):
        self.assertEqual([(p.name, p.url, api_providers.needs_key(p.url)) for p in api_providers.PRESETS], [
            ("DeepSeek", "https://api.deepseek.com", True), ("NaN", "https://api.nan.builders/v1", True),
            ("OpenCode Go", "https://opencode.ai/inference/go/openai/v1", True),
            ("OpenRouter", "https://openrouter.ai/api/v1", True), ("Ollama", "http://localhost:11434/v1", False)])


class OfferedTests(unittest.TestCase):
    def offered(self, entries, found=ALL, custom="my-agent"):
        return [(p["id"], p["name"]) for p in providers.available_providers(custom, which(found), {}, entries)]

    def test_after_the_agents_and_the_custom_command_by_name(self):
        other = dict(DEEPSEEK, id="api:3", name="alpha")
        self.assertEqual(self.offered([OLLAMA, DEEPSEEK, other]), [
            ("claude", "Claude"), ("codex", "Codex"), ("antigravity", "Antigravity"), ("custom", "Custom"),
            ("api:3", "alpha"), ("api:1", "DeepSeek"), ("api:2", "Ollama")])

    def test_one_alone_is_enough_and_says_what_the_controller_needs(self):
        with stub(DEEPSEEK):
            self.assertEqual(providers.available(which({})), [dict(DEEPSEEK, kind="api")])
        with stub():
            self.assertRaises(providers.ChatError, providers.available, which({}))

    def test_a_name_used_twice_is_told_apart(self):
        entries = [DEEPSEEK, dict(DEEPSEEK, id="api:3", name="deepseek", url="https://proxy.example.com:8443/v1"),
                   dict(OLLAMA, name="Codex"), dict(OLLAMA, id="api:4", name="Only")]
        self.assertEqual(self.offered(entries)[4:], [
            ("api:2", "Codex (localhost:11434)"), ("api:1", "DeepSeek (api.deepseek.com)"),
            ("api:3", "deepseek (proxy.example.com:8443)"), ("api:4", "Only")])

    def test_two_of_the_same_name_and_server_are_numbered(self):
        entries = [dict(DEEPSEEK, id="api:%d" % number) for number in range(3)]
        self.assertEqual([name for _, name in self.offered(entries, {}, "")], [
            "DeepSeek (api.deepseek.com)", "DeepSeek (api.deepseek.com) 2", "DeepSeek (api.deepseek.com) 3"])


class KeyCase(loopback.ApiTestCase):
    def setUp(self):
        super().setUp()
        self.store = FakeKeyStore()
        self.keys = api_providers.Keys(self.store)
        self.addCleanup(self.store.open.set)

    def entry(self, server, **changes):
        return dict(DEEPSEEK, url="http://127.0.0.1:%d/v1" % server.port, **changes)

    @staticmethod
    def in_thread(function, *args):
        """What ``function`` returns or raises on another thread."""
        outcome = []

        def run():
            try:
                outcome.append(function(*args))
            except Exception as exc:
                outcome.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        thread.join(loopback.PATIENCE)
        return outcome[0]

    def chat(self, client, cancel=None):
        """The text of the answer, or the error."""
        result = self.in_thread(client.chat, loopback.BODY, lambda text: None, cancel or Cancel())
        return result if isinstance(result, Exception) else result.message["content"]

    @staticmethod
    def sent_key(request):
        found = [line for line in request.split(b"\r\n") if line.lower().startswith(b"authorization:")]
        return found[0].decode().rpartition(" ")[2] if found else None


class ClientTests(KeyCase):
    def test_the_key_is_read_at_the_first_request_and_kept(self):
        server = self.serve(loopback.OK, loopback.OK)
        self.store.saved["api:1"] = ("http://127.0.0.1:%d" % server.port, KEY)
        client = api_providers.KeyedClient(self.entry(server), self.keys)
        self.assertEqual((self.store.calls, client.server), ([], "127.0.0.1:%d" % server.port))
        for _ in range(2):
            self.assertEqual(self.chat(client), "ok")
        self.assertEqual([self.sent_key(r) for r in server.requests], [KEY, KEY])
        self.assertEqual([call[0] for call in self.store.calls], ["read"])

    def test_after_a_401_it_is_read_again(self):
        refused = loopback.full({"error": {"message": "bad key " + KEY}}, "401 Unauthorized")
        server = self.serve(refused, loopback.OK)
        origin = "http://127.0.0.1:%d" % server.port
        self.store.saved["api:1"] = (origin, KEY)
        client = api_providers.KeyedClient(self.entry(server), self.keys)
        error = self.chat(client)
        self.assertEqual((str(error), error.status), ("The server answered with error 401: bad key ***", 401))
        self.assertEqual(client.shown("x " + KEY), "x ***")
        self.store.saved["api:1"] = (origin, NEW_KEY)
        self.assertEqual(self.chat(client), "ok")
        self.assertEqual([self.sent_key(r) for r in server.requests], [KEY, NEW_KEY])

    def test_after_an_edit_it_is_read_again(self):
        server = self.serve(loopback.OK, loopback.OK)
        entry = self.entry(server)
        client = api_providers.KeyedClient(entry, self.keys)
        for key in (KEY, NEW_KEY):
            self.in_thread(self.keys.save, "api:1", entry["url"], key)
            self.assertEqual(self.chat(client), "ok")
        self.assertEqual([self.sent_key(r) for r in server.requests], [KEY, NEW_KEY])

    def test_the_key_of_one_server_never_goes_to_another(self):
        """An edit that changes the address keeps the id."""
        first, second = self.serve(loopback.OK), self.serve(loopback.OK, loopback.OK)
        self.in_thread(self.keys.save, "api:1", self.entry(first)["url"], KEY)
        self.assertEqual(self.chat(api_providers.KeyedClient(self.entry(first), self.keys)), "ok")
        moved = api_providers.KeyedClient(self.entry(second), self.keys)
        self.assertEqual(self.chat(moved), "ok")  # a server on this computer needs no key
        self.assertEqual(self.sent_key(second.requests[0]), None)
        away = api_providers.KeyedClient(dict(DEEPSEEK, name="Away", url="https://api.example.com"), self.keys)
        self.assertEqual(str(self.chat(away)), ASK_FOR_THE_KEY % "Away")

    def test_a_chat_goes_on_with_its_server_after_the_provider_moved_to_another(self):
        first, second = self.serve(loopback.OK, loopback.OK), self.serve(loopback.OK)
        self.in_thread(self.keys.save, "api:1", self.entry(first)["url"], KEY)
        running = api_providers.KeyedClient(self.entry(first), self.keys)
        self.assertEqual(self.chat(running), "ok")
        self.in_thread(self.keys.save, "api:1", self.entry(second)["url"], NEW_KEY)
        self.assertEqual(self.chat(running), "ok")
        self.assertEqual(self.chat(api_providers.KeyedClient(self.entry(second), self.keys)), "ok")
        self.assertEqual([self.sent_key(r) for r in [*first.requests, *second.requests]], [KEY, KEY, NEW_KEY])
        self.in_thread(self.keys.delete, "api:1")
        self.assertEqual(self.keys._held, {}, "a removed provider leaves none in memory")

    def test_without_a_key(self):
        remote = api_providers.KeyedClient(DEEPSEEK, self.keys)
        error = self.chat(remote)
        self.assertIsInstance(error, ApiError)
        self.assertEqual(str(error), ASK_FOR_THE_KEY % "DeepSeek")
        self.store.fail = "The system keyring could not be read (it is locked)."
        locked = api_providers.KeyedClient(DEEPSEEK, self.keys)
        self.assertEqual(str(self.chat(locked)), self.store.fail + ASKED_AGAIN)
        self.assertEqual(self.dialled, [])
        server = self.serve(loopback.OK)  # no keyring at all is no obstacle to a server that needs no key
        self.assertEqual(self.chat(api_providers.KeyedClient(self.entry(server), self.keys)), "ok")

    def test_an_unexpected_error_of_the_keyring_is_not_lost(self):
        with mock.patch.object(self.store, "read", side_effect=OSError("broken")):
            self.assertEqual(str(self.chat(api_providers.KeyedClient(DEEPSEEK, self.keys))),
                             "OSError: broken" + ASKED_AGAIN)

    def reads(self):
        return [name for name, *_ in self.store.calls].count("read")

    def test_a_missing_key_is_looked_for_once_in_a_chat(self):
        """R3-missing-key-is-read-again-for-every-request: each tool round is a request."""
        server = self.serve(*[loopback.OK] * 12)
        entry = self.entry(server)
        for fail in (None, "locked"):
            self.store.fail, before = fail, self.reads()
            client = api_providers.KeyedClient(entry, self.keys)
            for _ in range(3):
                self.assertEqual(self.chat(client), "ok")
            self.assertEqual(self.reads(), before + 1)
            self.assertEqual(self.chat(api_providers.KeyedClient(entry, self.keys)), "ok")
            self.assertEqual(self.reads(), before + 2, "a new chat asks again")
        self.store.fail = None
        self.in_thread(self.keys.save, "api:1", entry["url"], KEY)
        self.assertEqual(self.chat(client), "ok")
        self.assertEqual([self.sent_key(r) for r in server.requests][-2:], [None, KEY], "a save counts at once")
        remote, before = api_providers.KeyedClient(dict(DEEPSEEK, id="api:5"), self.keys), self.reads()
        for _ in range(2):
            self.assertEqual(str(self.chat(remote)), ASK_FOR_THE_KEY % "DeepSeek")
        self.assertEqual(self.reads(), before + 1)

    def test_a_keyring_that_failed_is_asked_again_with_the_next_message(self):
        """R4-transient-keyring-failure-sticks-for-remote-chat: an unlock prompt closed by mistake."""
        server = self.serve(loopback.OK)
        self.route[("api.deepseek.com", 443)] = ("127.0.0.1", server.port)
        self.store.saved["api:1"] = ("https://api.deepseek.com:443", KEY)
        client = api_providers.KeyedClient(DEEPSEEK, self.keys)
        self.store.fail = "locked"
        for reads in (1, 2):
            self.assertEqual((str(self.chat(client)), self.reads()), ("locked" + ASKED_AGAIN, reads))
        self.store.fail = None
        with mock.patch.object(loopback.ssl, "create_default_context", return_value=loopback.PlainContext()):
            self.assertEqual(self.chat(client), "ok")
        self.assertEqual((self.sent_key(server.requests[0]), self.reads()), (KEY, 3))

    def test_a_chat_whose_provider_moved_before_its_first_message_says_so(self):
        moved = "DeepSeek was edited and now uses another server. Start a New chat to use it."
        client = api_providers.KeyedClient(DEEPSEEK, self.keys)
        self.in_thread(self.keys.save, "api:1", "https://api.example.com/v1", NEW_KEY)
        self.assertEqual((str(self.chat(client)), self.dialled), (moved, []))
        self.in_thread(self.keys.save, "api:2", "https://api.example.com/v1", NEW_KEY)
        other = api_providers.KeyedClient(dict(DEEPSEEK, id="api:3"), self.keys)
        self.assertEqual(str(self.chat(other)), ASK_FOR_THE_KEY % "DeepSeek", "another one moved")

    def test_a_401_without_a_key_does_not_ask_the_keyring_again(self):
        server = self.serve(*[loopback.full(b"", "401 No")] * 2)
        client = api_providers.KeyedClient(self.entry(server), self.keys)
        for _ in range(2):
            self.assertEqual(self.chat(client).status, 401)
        self.assertEqual(self.reads(), 1)

    def test_after_a_cancel_at_the_prompt_a_local_server_does_not_wait_again(self):
        server = self.serve(loopback.OK, loopback.OK)
        self.store.saved["api:1"] = ("http://127.0.0.1:%d" % server.port, KEY)
        self.store.open.clear()
        cancel, client = Cancel(), api_providers.KeyedClient(self.entry(server), self.keys)
        thread = threading.Thread(target=client.chat, args=(loopback.BODY, print, cancel))
        thread.start()
        self.assertTrue(self.store.waiting.wait(loopback.PATIENCE))
        cancel.cancel()
        thread.join(loopback.PROMPT)
        self.assertEqual(self.chat(client), "ok")  # the prompt is still open
        self.store.open.set()
        for other in threading.enumerate():
            if other.name == "MaxFCAgent API key":
                other.join(loopback.PATIENCE)
        self.assertEqual(self.chat(client), "ok")
        self.assertEqual(([self.sent_key(r) for r in server.requests], self.reads()), ([None, KEY], 1))

    def test_a_key_in_memory_does_not_wait_for_another_providers_prompt(self):
        """Nor does ``forget``, which also the GUI thread calls (R2-keys-forget-unlocked-contract)."""
        url = DEEPSEEK["url"]
        self.store.saved["api:1"] = ("https://api.deepseek.com:443", KEY)
        self.assertEqual(self.in_thread(self.keys.read, "api:1", url), KEY)
        self.store.open.clear()
        self.store.waiting.clear()
        prompt = threading.Thread(target=self.keys.read, args=("api:2", url))
        prompt.start()
        self.assertTrue(self.store.waiting.wait(loopback.PATIENCE))
        done = []
        thread = threading.Thread(target=lambda: done.append((self.keys.read("api:1", url),
                                                              self.keys.forget("api:1", url))), daemon=True)
        thread.start()
        thread.join(loopback.PROMPT)
        self.assertEqual(done, [(KEY, None)])
        self.store.open.set()
        prompt.join(loopback.PATIENCE)

    def test_a_read_under_way_does_not_bring_back_a_key_that_was_forgotten(self):
        url = DEEPSEEK["url"]
        self.store.saved["api:1"] = ("https://api.deepseek.com:443", KEY)
        self.store.open.clear()
        thread = threading.Thread(target=self.keys.read, args=("api:1", url))
        thread.start()
        self.assertTrue(self.store.waiting.wait(loopback.PATIENCE))
        self.keys.forget("api:1", url)
        self.store.open.set()
        thread.join(loopback.PATIENCE)
        self.store.saved["api:1"] = ("https://api.deepseek.com:443", NEW_KEY)
        self.assertEqual(self.in_thread(self.keys.read, "api:1", url), NEW_KEY)

    def test_a_cancel_at_the_unlock_prompt_ends_the_request_at_once(self):
        self.store.open.clear()
        cancel, answers = Cancel(), []
        client = api_providers.KeyedClient(DEEPSEEK, self.keys)
        thread = threading.Thread(target=lambda: answers.append(client.chat(loopback.BODY, print, cancel)))
        thread.start()
        self.assertTrue(self.store.waiting.wait(loopback.PATIENCE))
        cancel.cancel()
        thread.join(loopback.PROMPT)
        self.assertEqual((answers[0].cancelled, answers[0].message["content"], self.dialled), (True, "", []))
        self.assertIsNone(client.models(cancel))

    def test_the_session_header_of_opencode_go(self):
        ids = []
        for _ in range(2):  # chats
            server = self.serve(loopback.OK, loopback.OK)
            self.route[("opencode.ai", 443)] = ("127.0.0.1", server.port)
            entry = dict(DEEPSEEK, url="https://opencode.ai/inference/go/openai/v1/")
            self.store.saved["api:1"] = ("https://opencode.ai:443", KEY)
            client = api_providers.KeyedClient(entry, self.keys)
            with mock.patch.object(loopback.ssl, "create_default_context", return_value=loopback.PlainContext()):
                self.assertEqual([self.chat(client), self.chat(client)], ["ok", "ok"])
            for request in server.requests:
                self.assertTrue(request.startswith(b"POST /inference/go/openai/v1/chat/completions "))
                [line] = [x for x in request.split(b"\r\n") if x.lower().startswith(b"x-opencode-session: ")]
                ids.append(line)
        self.assertEqual((ids[0], ids[2]), (ids[1], ids[3]))
        self.assertNotEqual(ids[0], ids[2])
        server = self.serve(loopback.OK)
        self.chat(api_providers.KeyedClient(self.entry(server), self.keys))
        self.assertNotIn(b"x-opencode-session", server.requests[0].lower())

    def test_no_repr_shows_the_key(self):
        server = self.serve(loopback.OK)
        self.in_thread(self.keys.save, "api:1", self.entry(server)["url"], KEY)
        client = api_providers.KeyedClient(self.entry(server), self.keys)
        self.assertEqual(self.chat(client), "ok")
        self.assertNotIn(KEY, repr((client, vars(client), self.keys, vars(self.keys))))
        typed = api_providers.KeyedClient(self.entry(server), self.keys, NEW_KEY)
        self.assertNotIn(NEW_KEY, repr((typed, vars(typed))))


class ModelListTests(KeyCase):
    LIST = loopback.full({"data": [{"id": "b"}, {"id": "A"}, {"id": "b"}, {"id": "x\ny"}, {"id": " "}]})

    def test_in_order_each_once_with_the_key_typed_or_saved(self):
        server = self.serve(self.LIST, self.LIST)
        self.store.saved["api:1"] = ("http://127.0.0.1:%d" % server.port, KEY)
        client = api_providers.KeyedClient(self.entry(server), self.keys)
        self.assertEqual(self.in_thread(client.models, Cancel()), ["A", "b"])
        client = api_providers.KeyedClient(self.entry(server), self.keys, NEW_KEY)
        self.assertEqual(self.in_thread(client.models, Cancel()), ["A", "b"])
        self.assertEqual([self.sent_key(r) for r in server.requests], [KEY, NEW_KEY])
        self.assertEqual(len(self.store.calls), 1)

    def test_without_a_key_the_server_decides(self):
        """The lists of OpenRouter and OpenCode Go are public. The latter's has an address of its own."""
        server = self.serve(self.LIST)
        self.route[("opencode.ai", 443)] = ("127.0.0.1", server.port)
        client = api_providers.KeyedClient(dict(DEEPSEEK, url="https://opencode.ai/inference/go/openai/v1/"), self.keys)
        with mock.patch.object(loopback.ssl, "create_default_context", return_value=loopback.PlainContext()):
            self.assertEqual(self.in_thread(client.models, Cancel()), ["A", "b"])
        self.assertTrue(server.requests[0].startswith(b"GET /inference/go/v1/models "))
        self.assertIsNone(self.sent_key(server.requests[0]))


class AgentTests(KeyCase):
    def test_only_the_servers_that_document_it_get_pdfs(self):
        for url, takes in (("https://openrouter.ai/api/v1", True), ("https://OpenRouter.ai:443/api/v1/", True),
                           ("https://api.openai.com/v1", True), ("https://api.openai.com:8443/v1", False),
                           ("https://api.openai.com.example.com/v1", False), ("https://api.deepseek.com", False),
                           ("http://localhost:11434/v1", False)):
            with self.subTest(url), mock.patch.object(api_providers, "KEYS", self.keys), mock.patch.object(
                    api_providers, "agent_tools", lambda images: (native.TOOLS, None)):
                listener = native.Listener()
                agent = api_providers.make_agent(dict(DEEPSEEK, url=url), listener)
                agent.initialize()
                agent.poll()
                self.assertEqual(listener.events[0][1]["agentCapabilities"]["promptCapabilities"],
                                 {"embeddedContext": True} if takes else {})

    def test_the_agent_of_a_chat(self):
        """No keyring, request or thread before the first prompt; the entry decides the models and the images."""
        made = []
        with mock.patch.object(api_providers, "KEYS", self.keys), mock.patch.object(
                api_providers, "agent_tools", lambda images: made.append(images) or (native.TOOLS, None)):
            for entry in (DEEPSEEK, OLLAMA):
                agent = api_providers.make_agent(dict(entry, kind="api"), native.Listener())
                self.assertEqual((agent.model, agent.models), (entry["models"][0], entry["models"]))
                self.assertEqual(agent._images, entry["images"])
            self.assertEqual(agent.server, "localhost:11434")
        self.assertEqual((made, self.store.calls, self.dialled), ([False, True], [], []))


if __name__ == "__main__":
    unittest.main()
