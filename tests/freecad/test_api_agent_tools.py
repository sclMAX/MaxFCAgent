# SPDX-License-Identifier: LGPL-3.0-only
"""S7 the native agent inside FreeCAD: the real ChatController, ApiAgent, tools, registry and undo of a turn, with a
scripted client in the place of the model."""

import json
import os
import tempfile
import threading
import types
from unittest import mock

import FreeCAD as App

from _support import DocTestCase, SYSTEM_TEMP, outside_folder
from freecad.maxfcagent import mcp_http, path_policy, turns
from freecad.maxfcagent.chat import api_providers, controller as chat
from freecad.maxfcagent.chat.api_agent import ApiAgent
from freecad.maxfcagent.chat.api_client import Answer
from freecad.maxfcagent.chat.api_tools import agent_tools
from freecad.maxfcagent.tools import gui

PROVIDER = {"id": "api:test", "name": "Test", "kind": "api"}


class ScriptedClient:
    """``rounds``: per request the tool calls ``(name, arguments)`` of the answer, or its text."""

    server = "api.example.com"

    def __init__(self):
        self.rounds, self.bodies = [], []

    def chat(self, body, on_text, cancel):
        self.bodies.append(json.loads(json.dumps(body)))
        step = self.rounds.pop(0)
        if isinstance(step, str):
            on_text(step)
            return Answer({"role": "assistant", "content": step}, "stop", None, False)
        return Answer({"role": "assistant", "content": "", "tool_calls": [
            {"id": "c%d" % number, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
            for number, (name, arguments) in enumerate(step)]}, "tool_calls", None, False)


def command(name, **params):
    return "call_command", {"command": name, "params": params}


class View:
    def __getattr__(self, name):
        return lambda: None


class ApiAgentToolsTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(path_policy.set_session_folder, path_policy._session["folder"])  # the whole run's
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-api-", dir=tempfile.gettempdir()))
        self.client = ScriptedClient()
        source = types.SimpleNamespace(available=lambda: [PROVIDER], saved=lambda: PROVIDER["id"],
                                       saved_picks=lambda _: {})
        transport = types.SimpleNamespace(start=lambda: None, terminate=lambda: self.agent.close())
        self.ctl = chat.ChatController(
            View(), None, start_bridge=None, agent_command=None, session_cwd=lambda: self.folder, selection=list,
            turns=turns, capture=None, providers=source, make_api_agent=self.make_agent,
            make_api_transport=lambda agent: transport)
        self.images = False
        self.addCleanup(self.ctl.close)

    def make_agent(self, provider, listener):
        tools, run_tool = agent_tools(self.images)
        self.agent = ApiAgent(self.client, "m1", tools, run_tool, listener, images=self.images)
        return self.agent

    def ask(self, *rounds):
        """One turn of the chat; returns the results the model got for its calls, as (is error, text)."""
        if not self.ctl.running:
            self.ctl.start()
            self.agent.poll()
        self.client.rounds = [*rounds, "Done"]
        self.assertTrue(self.ctl.send("go"), self.ctl.transcript)
        for _ in range(1000):
            self.agent.poll()
            if not self.ctl.can_stop:
                break
            for thread in threading.enumerate():
                if thread.name == "MaxFCAgent API request":
                    thread.join(20)
        self.assertEqual(self.ctl.transcript[-1]["text"], "Done", self.ctl.transcript)
        messages = self.client.bodies[-1]["messages"]
        last = max(i for i, message in enumerate(messages) if message["role"] == "user")
        results = [message["content"] for message in messages[last:] if message["role"] == "tool"]
        return [(text.startswith("Error: "), json.loads(text.removeprefix("Error: "))) for text in results]

    def test_a_turn_makes_a_body_and_is_undone_whole(self):
        before = self.snapshot()
        box = command("partdesign.primitive", body="Body", shape="box", length=10, width=20, height=30)
        found, body, failed, solid, seen = self.ask(
            [("find_commands", {"query": "partdesign body", "limit": 3})],
            [command("partdesign.body"), command("partdesign.pad", sketch="Nope", length=8)],
            [box], [("inspect_document", {})])
        self.assertIn("partdesign.body", [tool["id"] for tool in found[1]["tools"]])
        self.assertEqual(body[1]["name"], "Body")
        self.assertEqual((failed[0], failed[1]["code"]), (True, "bad_reference"))
        self.assertIn("Nope", failed[1]["message"])
        self.assertEqual((solid[0], solid[1]["verification"]["recompute"]), (False, "ok"))
        self.assertAlmostEqual(self.shape("Body").Volume, 6000, places=3)
        self.assertEqual(seen[1]["document"], self.doc_name)
        self.assertEqual([entry["status"] for entry in self.ctl.transcript if entry["kind"] == "tool"],
                         ["completed", "completed", "failed", "completed", "completed"])
        self.assertEqual(self.doc.UndoCount, before[1] + 2)
        self.ctl.undo_turn()
        self.assertEqual(self.ctl.transcript[-1]["text"], "Turn undone: %s: 2 steps" % self.doc_name)
        self.assertEqual(self.snapshot(), before)

    def test_an_export_respects_the_folders(self):
        marked, outside = os.path.join(self.folder, "library"), outside_folder(self)
        os.mkdir(marked)
        self.ask([command("part.primitive", shape="box", length=1, width=1, height=1)])
        name = self.doc.Objects[-1].Name
        paths = [os.path.join(folder, "a.step") for folder in (self.folder, marked, outside)]
        with mock.patch.object(path_policy, "read_only_folders", lambda: [marked]):
            here, refused, away = self.ask([command("model.export", objects=[name], path=path) for path in paths])
        self.assertEqual([os.path.exists(path) for path in paths], [True, False, False])
        self.assertFalse(here[0])
        self.assertTrue(refused[0] and away[0])
        self.assertIn("marked read-only", refused[1]["message"])
        self.assertIn("is outside the folders MaxFCAgent may use", away[1]["message"])
        self.assertTrue(outside.startswith(SYSTEM_TEMP))

    def test_only_the_tools_are_offered(self):
        shot = command("view.screenshot")
        with mock.patch.object(gui, "screenshot", side_effect=AssertionError("it ran")):
            self.client.rounds = []
            single, batch, found = self.ask(
                [shot, command("batch", steps=[{"command": "view.screenshot"}]),
                 ("find_commands", {"query": "screenshot view", "limit": 500})])
        self.assertEqual([tool["function"]["name"] for tool in self.client.bodies[0]["tools"]],
                         ["find_commands", "call_command", "inspect_document"])
        self.assertEqual((single[1]["code"], batch[1]["code"]), ("unknown_tool", "unknown_tool"))
        self.assertNotIn("view.screenshot", [tool["id"] for tool in found[1]["tools"]])

    def test_a_tool_that_is_not_offered_runs_nothing(self):
        self.ctl.start()
        self.agent.poll()
        self.client.rounds = [[("screenshot", {}), ("bash", {"command": "ls"})], "Done"]
        self.ctl.send("go")
        while self.ctl.can_stop:
            self.agent.poll()
        results = [m["content"] for m in self.client.bodies[-1]["messages"] if m["role"] == "tool"]
        self.assertEqual(results, ["Error: nothing ran: there is no tool named %r. The tools are: find_commands, "
                                   "call_command, inspect_document." % name for name in ("screenshot", "bash")])

    def test_with_images_every_tool_of_the_mcp_server_is_there(self):
        tools, run_tool = agent_tools(True)
        self.assertEqual(tools, mcp_http.mcp_module().TOOLS)
        result = run_tool("screenshot", {})  # headless: it reaches the command, which needs the GUI
        self.assertEqual((result["isError"], json.loads(result["content"][0]["text"])["code"]), (True, "gui_required"))

    def test_the_agent_the_chat_makes_for_a_provider(self):
        """The product's own factory, with the real tools; a request would fail: there is no such keyring here."""
        entry = {"id": "api:test", "name": "Test", "url": "https://api.example.com/v1", "models": ["m1", "m2"],
                 "kind": "api"}
        for images, names in ((False, ["find_commands", "call_command", "inspect_document"]),
                              (True, ["find_commands", "call_command", "screenshot", "inspect_document"])):
            with mock.patch.object(api_providers, "KEYS", api_providers.Keys(None)):
                agent = api_providers.make_agent(dict(entry, images=images), None)
            self.assertEqual(sorted(agent._names), sorted(names))
            self.assertEqual((agent.model, agent.models, agent.server), ("m1", ["m1", "m2"], "api.example.com"))

    def test_the_call_is_the_registrys_not_the_users(self):
        """The bridge gives this through the registry: without it the turn could not be undone."""
        self.ask([command("part.primitive", shape="box", length=1, width=1, height=1)])
        self.assertEqual(App.getDocument(self.doc_name).UndoNames[0], "part.primitive")
        [result] = self.ask([command("part.primitive", shape="box", length=2, width=1, height=1)])
        self.assertEqual(result[1]["user_changes_since_last_call"], [])
