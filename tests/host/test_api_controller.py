# SPDX-License-Identifier: LGPL-3.0-only
"""S7 the native agent in the chat: the real ChatController and ApiAgent, with a scripted client and fake tools. Host
python, no FreeCAD, no Qt. The tests poll in the place of the dock's timer."""

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the shared helpers, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

import test_api_agent as native  # noqa: E402 (its scripted client)
import test_chat_controller as acp  # noqa: E402 (its fake process and view)
from chat_test_support import FakeProviders, FakeTurns  # noqa: E402
from freecad.maxfcagent import path_policy  # noqa: E402
from freecad.maxfcagent.chat import controller as chat  # noqa: E402
from freecad.maxfcagent.chat.api_agent import ApiAgent  # noqa: E402
from freecad.maxfcagent.chat.api_client import ApiError  # noqa: E402
from freecad.maxfcagent.chat.keyring_store import KeyStoreError  # noqa: E402

answer, call, FakeClient, PATIENCE = native.answer, native.call, native.FakeClient, native.PATIENCE
API = {"id": "api:deepseek", "name": "DeepSeek", "kind": "api"}
IMAGES_OFF = ("\"This model accepts images\" is off for this provider. If the model takes images, check that box in "
              "the chat's settings (⚙), on the API tab, with Edit…, and start a New chat")
NO_PDFS = "this provider's server takes no PDF files. Attach images of its pages instead"
STARTING = "Starting MaxFCAgent's own agent: %s at api.example.com"


def until_cancelled(on_text, cancel):
    on_text("par")
    return answer("par", cancelled=cancel.wait(PATIENCE))


class FakePoller:
    """In the place of the dock's timer."""

    def __init__(self, agent):
        self.agent, self.started, self.terminated = agent, 0, 0

    def start(self):
        self.started += 1

    def terminate(self):
        self.terminated += 1
        self.agent.close()


class Base(unittest.TestCase):
    def setUp(self):
        acp.FakeTransport.instances = []
        root = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-api-test-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.cwd, self.given, self.made = (os.path.join(root, name) for name in ("cwd", "given", "made"))
        os.mkdir(self.cwd)
        os.mkdir(self.given)
        self.document_folder = self.cwd
        group = types.SimpleNamespace(GetString=lambda key, default: default)
        freecad = types.SimpleNamespace(ActiveDocument=None, ParamGet=lambda path: group)
        patcher = mock.patch.dict(sys.modules, {"FreeCAD": freecad})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(path_policy.set_session_folder, None)
        self.view, self.turns, self.providers = acp.RecordingView(), FakeTurns(), FakeProviders([API, acp.CLAUDE])
        self.providers.saved_id = API["id"]
        self.bridge_starts, self.selection, self.pollers, self.asked, self.ran = 0, [], [], [], []
        self.clients, self.failure = [], None  # the clients of the next agents, and why the factory fails
        self.takes = {}  # what the next agents take: images, pdfs
        self.tool = native.ok
        self.ctl = chat.ChatController(
            self.view, acp.FakeTransport, start_bridge=self.start_bridge, agent_command=None,
            session_cwd=lambda: self.document_folder, selection=lambda: self.selection, turns=self.turns, capture=None,
            providers=self.providers, new_session_folder=self.new_folder, sandbox=self.sandbox,
            make_api_agent=self.make_agent, make_api_transport=self.make_poller)
        self.addCleanup(self.ctl.close)

    def start_bridge(self):
        self.bridge_starts += 1
        return types.SimpleNamespace(bridge_file="/b.json")

    def new_folder(self):
        os.mkdir(self.made)
        return self.made

    def sandbox(self, argv, *rest):
        return ["/usr/bin/bwrap", *argv], "sandboxed", None

    def make_agent(self, provider, listener):
        self.asked.append(provider)
        if self.failure:
            raise self.failure
        return ApiAgent(self.clients.pop(0), "m1", native.TOOLS, self.run_tool, listener, models=["m1", "m2"],
                        **self.takes)

    def make_poller(self, agent):
        self.pollers.append(FakePoller(agent))
        return self.pollers[-1]

    def run_tool(self, name, arguments):
        self.ran.append(name)
        return self.tool()

    @property
    def agent(self):
        return self.pollers[-1].agent

    def start(self, *script):
        """A new chat, ready, whose client has ``script``."""
        client = FakeClient(*script)
        self.clients.append(client)
        self.ctl.start()
        self.agent.poll()
        self.assertTrue(self.ctl.can_send, self.ctl.transcript)
        return client

    def finish(self):
        for _ in range(1000):
            if not self.ctl.can_stop:
                return
            self.agent.poll()
            native.AgentTestCase.join()
        self.fail("the turn does not end")

    def texts(self, kind):
        return [e["text"] for e in self.ctl.transcript if e["kind"] == kind]


class StartTests(Base):
    def test_the_start(self):
        self.document_folder = None
        with mock.patch.object(chat.mcp_http, "start") as http, mock.patch.object(chat, "maxfcagent_mcp_server") as mcp:
            self.start()
        self.assertEqual(self.asked, [API])
        self.assertEqual((self.bridge_starts, acp.FakeTransport.instances, self.pollers[0].started), (0, [], 1))
        http.assert_not_called()
        mcp.assert_not_called()
        self.assertIsNone(self.ctl.mcp_transport)
        self.assertEqual([(e["kind"], e["text"]) for e in self.ctl.transcript],
                         [("info", STARTING % "m1"), ("info", "Session ready.")])
        self.assertEqual((self.ctl.provider, self.ctl.providers), (API["id"], [API, acp.CLAUDE]))
        self.assertTrue(self.ctl.running and self.ctl.can_attach)
        self.assertEqual(self.ctl.session_folder, self.made)
        path_policy.check(os.path.join(self.made, "a.step"), write=True)

    def test_a_factory_that_fails_shows_its_text_and_the_chat_stays_usable(self):
        self.document_folder = None
        for failure, text in ((KeyStoreError("There is no key."), "There is no key."),
                              (ApiError("Bad address."), "Bad address."), (chat.ChatError("Gone."), "Gone."),
                              (RuntimeError("boom"), "Cannot start the chat: RuntimeError: boom")):
            with self.subTest(text):
                self.failure = failure
                self.ctl.start()
                self.assertEqual(self.texts("error")[-1], text)
                self.assertFalse(self.ctl.running or self.ctl.can_send or os.path.exists(self.made))
                self.assertEqual((self.ctl.provider, len(self.ctl.providers), self.pollers), (API["id"], 2, []))
        self.failure = None
        self.start(answer("Hi"))
        self.assertTrue(self.ctl.send("hi"))
        self.finish()
        self.assertEqual(self.texts("agent"), ["Hi"])

    def test_a_failing_bridge_does_not_matter_to_it(self):
        self.ctl._start_bridge = mock.Mock(side_effect=OSError("no socket"))
        self.start()
        self.assertEqual(self.texts("error"), [])


class TurnTests(Base):
    def shown(self):
        return [(e["kind"], e.get("command") or e.get("text") or e["title"], e.get("status"))
                for e in self.ctl.transcript[2:]]

    def test_a_turn_in_the_transcript(self):
        client = self.start(answer("Looking", call("a"), call("a", "find_commands", '{"query": "x"}')),
                            answer("", call("a", arguments="{")), answer("Done"))
        self.selection = [acp.picked("Doc", "Pad", "Pad", ["Face6"])]
        self.view.events.clear()
        self.assertTrue(self.ctl.send("hi"))
        self.assertTrue(self.ctl.can_stop and self.ctl.busy_since and not self.ctl.can_send)
        self.finish()
        self.assertEqual(self.shown(), [
            ("user", "hi", None), ("agent", "Looking", None), ("tool", "part.box", "completed"),
            ("tool", "mcp__maxfcagent__find_commands", "completed"),
            ("tool", "mcp__maxfcagent__call_command", "failed"), ("agent", "Done", None)])
        self.assertEqual((self.turns.calls, self.ctl.busy_since), (["begin", "end"], None))
        self.assertEqual(client.bodies[-1]["messages"][:2], [
            {"role": "system", "content": chat.AGENT_CONTEXT},
            {"role": "user", "content": "hi\n\n" + chat.selection_blocks(self.selection)[0]["text"]}])
        self.assertTrue(self.ctl.can_undo)
        self.ctl.undo_turn()
        self.assertEqual(self.turns.calls[-1], "undo")

    def test_the_text_is_shown_while_it_comes_and_stop_ends_it(self):
        self.start(until_cancelled, ApiError("The server answered with error 401.", 401), answer("Hi"))
        self.ctl.send("one")
        for _ in range(1000):
            self.agent.poll()
            if self.texts("agent"):
                break
            threading.Event().wait(0.01)
        self.assertEqual((self.texts("agent"), self.ctl.can_stop), (["par"], True))
        self.ctl.stop()
        self.finish()
        for text in ("two", "three"):
            self.assertTrue(self.ctl.send(text))
            self.finish()
        self.assertEqual([text for _, text, _ in self.shown()], [
            "one", "par", "Turn ended: cancelled", "two",
            "The server answered with error 401.\nCheck the provider's API key.", "three", "Hi"])
        self.assertEqual(self.turns.calls, ["begin", "end"] * 3)

    def test_a_failure_at_the_end_of_a_turn_leaves_the_chat_usable(self):
        """R3-end-failure-before-listener-records-it, with the real controller: what it calls to end a turn fails."""
        for owner, name in ((self.turns, "end"), (self.view, "state_changed"), (self.view, "permissions_changed")):
            with self.subTest(name):
                self.start(answer("one"), answer("two"))
                self.ctl.transcript.clear()
                self.ctl.send("hi")
                self.ctl.permissions["r"] = {}  # so that the end has some to clear
                with mock.patch.object(owner, name, side_effect=ValueError("broken")):
                    self.finish()
                self.assertEqual(self.texts("error"), ["MaxFCAgent had an internal error: ValueError: broken"])
                self.assertEqual((self.ctl.can_stop, self.ctl.can_send, self.ctl.busy_since), (False, True, None))
                self.turns.running = False
                self.assertTrue(self.ctl.send("again"))
                self.finish()
                self.assertEqual(self.texts("agent"), ["one", "two"])

    def test_new_chat_in_a_turn(self):
        self.start(until_cancelled)
        self.ctl.send("one")
        self.agent.poll()
        old = self.pollers[0]
        client = self.start(answer("Hi"))
        self.assertEqual((old.terminated, old.agent.closed, self.turns.calls), (1, True, ["begin", "end"]))
        native.AgentTestCase.join()
        before = list(self.ctl.transcript)
        old.agent.poll()
        self.assertEqual(self.ctl.transcript, before)
        self.ctl.send("two")
        self.finish()
        self.assertEqual([m["content"] for m in client.bodies[0]["messages"]], [chat.AGENT_CONTEXT, "two"])

    def test_new_chat_inside_a_tool(self):
        """A tool may run the event loop, where the user can click."""
        self.start(answer("", call("a"), call("b")))
        client = FakeClient(answer("Hi"))
        self.clients.append(client)
        self.tool = lambda: self.ctl.start() or native.ok()
        self.ctl.send("one")
        old = self.agent
        for _ in range(1000):
            old.poll()
            if self.ran:
                break
            native.AgentTestCase.join()
        old.poll()
        self.assertEqual((self.ran, self.turns.calls), (["call_command"], ["begin", "end"]))
        self.agent.poll()
        self.assertTrue(self.ctl.send("two"))
        self.finish()
        self.assertEqual(self.texts("agent"), ["Hi"])

    def test_close_in_a_turn(self):
        self.start(until_cancelled)
        self.ctl.send("one")
        self.agent.poll()
        self.ctl.close()
        self.assertEqual((self.pollers[0].terminated, self.turns.calls), (1, ["begin", "end"]))
        self.assertFalse(self.ctl.running or self.ctl.can_send or self.ctl.can_stop)
        with self.assertRaises(chat.ToolError):
            path_policy.check(os.path.join(self.cwd, "a.step"), write=True)


class ProviderTests(Base):
    def test_to_an_acp_agent_and_back(self):
        self.start()
        self.assertTrue(self.ctl.set_provider("claude"))
        self.assertEqual((self.pollers[0].terminated, self.agent.closed, self.ctl.config_options), (1, True, []))
        [process] = acp.FakeTransport.instances
        self.assertEqual(process.started, ("/usr/bin/bwrap", acp.CLAUDE["argv"], self.cwd))
        self.assertEqual(self.bridge_starts, 1)
        process.reply({"id": process.last()["id"], "result": {"protocolVersion": 1}})
        self.assertEqual(process.last()["method"], "session/new")
        self.assertEqual(len(process.last()["params"]["mcpServers"]), 1)
        process.reply({"id": process.last()["id"], "result": {"sessionId": "s"}})
        self.assertTrue(self.ctl.can_send)
        self.clients.append(FakeClient(answer("Hi")))
        self.assertTrue(self.ctl.set_provider(API["id"]))
        self.assertEqual((process.terminated, self.bridge_starts, len(self.pollers)), (1, 1, 2))
        self.assertEqual(self.providers.saves, ["claude", API["id"]])
        self.agent.poll()
        self.ctl.send("hi")  # the context, left pending by the other agent, is only the system prompt here
        self.finish()
        self.assertEqual(self.texts("agent"), ["Hi"])

    def test_the_model_pick_is_saved_and_sent_again(self):
        client = self.start(answer("Hi"))
        self.assertEqual(self.ctl.config_option("model")["currentValue"], "m1")
        self.assertTrue(self.ctl.set_config("model", "m2"))
        self.assertEqual(self.providers.picks, {})
        self.agent.poll()
        self.assertEqual(self.ctl.config_option("model")["currentValue"], "m2")
        self.assertEqual(self.providers.picks, {API["id"]: {"model": "m2"}})
        self.ctl.send("hi")
        self.finish()
        self.assertEqual(client.bodies[0]["model"], "m2")
        client = self.start(answer("Hi"))
        self.assertEqual(self.texts("info")[-2], STARTING % "m2")
        self.assertEqual(self.ctl.config_option("model")["currentValue"], "m2")
        self.ctl.send("hi")
        self.finish()
        self.assertEqual(client.bodies[0]["model"], "m2")

    def test_a_saved_model_that_is_not_offered_is_not_used(self):
        self.providers.picks = {API["id"]: {"model": "gone"}}
        self.start()
        self.assertEqual(self.texts("info")[0], STARTING % "m1")
        self.assertEqual(self.ctl.config_option("model")["currentValue"], "m1")


class SessionTests(Base):
    def test_a_given_folder_says_nothing_of_a_sandbox_and_the_model_is_told(self):
        self.providers.saved_id = "gemini"
        self.providers.offered = [acp.GEMINI, API]
        self.ctl.start()  # sandboxed: the native agent that follows is not
        client = FakeClient(answer("Hi"))
        self.clients.append(client)
        self.ctl.set_provider(API["id"])
        self.agent.poll()
        self.assertTrue(self.ctl.grant_folder(self.given))
        self.assertEqual(self.texts("info")[-1], "For this chat, MaxFCAgent's tools may also read and write in %s. It "
                                                 "ends with the chat." % self.given)
        self.assertEqual(self.ctl.granted_folders, [self.given])
        path_policy.check(os.path.join(self.given, "a.step"), write=True)
        self.ctl.send("hi")
        self.finish()
        self.assertEqual(client.bodies[0]["messages"][1]["content"],
                         chat.GRANT_CONTEXT + "- %s\n\nhi" % json.dumps(self.given, ensure_ascii=False))
        self.ctl.close()
        self.assertEqual(self.ctl.granted_folders, [])

    def test_a_refused_attachment_says_what_to_do(self):
        self.start()
        self.assertFalse(self.ctl.add_image("Screenshot", acp.PNG))
        # Audited: the file is refused before it is opened (added nosec B108)
        self.assertFalse(self.ctl.add_file("/tmp/plan.pdf"))  # nosec B108
        self.assertEqual(self.texts("error"), ["Cannot attach Screenshot: %s." % IMAGES_OFF,
                                               "Cannot attach plan.pdf: %s." % NO_PDFS])
        self.assertEqual(self.ctl.attachments, [])

    def attach(self):
        """An image and a PDF, pending."""
        path = os.path.join(self.cwd, "plan.pdf")
        with open(path, "wb") as pdf:
            pdf.write(b"%PDF-1.7")
        self.assertTrue(self.ctl.add_image("Screenshot", acp.PNG))
        self.assertTrue(self.ctl.add_file(path))

    def pending(self):
        return [attachment["name"] for attachment in self.ctl.attachments]

    def test_attachments_go_with_the_message_and_show_in_the_transcript(self):
        self.takes = {"images": True, "pdfs": True}
        client = self.start(answer("I see"))
        self.attach()
        self.assertTrue(self.ctl.send("hi"))
        self.assertEqual(self.pending(), [])
        self.finish()
        png = base64.b64encode(acp.PNG).decode()
        self.assertEqual(client.bodies[0]["messages"][1]["content"], [
            {"type": "text", "text": "hi"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + png}},
            {"type": "file", "file": {"filename": "plan.pdf",
                                      "file_data": "data:application/pdf;base64,JVBERi0xLjc="}}])
        [message] = [entry for entry in self.ctl.transcript if entry["kind"] == "user"]
        self.assertEqual(message["attachments"], [
            {"name": "Screenshot", "mimeType": "image/png", "data": png},
            {"name": "plan.pdf", "mimeType": "application/pdf", "data": None}])

    def test_what_keeps_the_pending_attachments(self):
        """New chat, a message that is not sent, and Stop for those added in the turn; as with the other agents."""
        self.takes = {"images": True, "pdfs": True}
        self.start()
        self.attach()
        self.start(until_cancelled)
        self.assertEqual(self.pending(), ["Screenshot", "plan.pdf"])
        with mock.patch.object(self.agent, "prompt", side_effect=chat.AcpError("not sent")):
            self.assertFalse(self.ctl.send("hi"))
        self.assertEqual((self.texts("error"), self.pending()), (["not sent"], ["Screenshot", "plan.pdf"]))
        self.assertTrue(self.ctl.send("hi"))
        self.assertTrue(self.ctl.add_image("Later", acp.PNG))
        self.ctl.stop()
        self.finish()
        self.assertEqual(self.pending(), ["Later"])

    def test_an_attachment_left_by_another_agent_stops_the_prompt(self):
        self.providers.saved_id = "claude"
        self.ctl.start()
        [process] = acp.FakeTransport.instances
        process.reply({"id": process.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": {
            "promptCapabilities": acp.ALL_CAPS}}})
        self.assertTrue(self.ctl.add_image("Screenshot", acp.PNG))
        client = FakeClient(answer("Hi"))
        self.clients.append(client)
        self.ctl.set_provider(API["id"])
        self.agent.poll()
        self.assertFalse(self.ctl.send("hi"))
        self.assertEqual(self.texts("error"), ["Cannot send: %s: Screenshot. Remove them to send." % IMAGES_OFF])
        self.assertEqual((client.bodies, self.turns.calls), ([], []))


class AcpStartTests(Base):
    """What an ACP agent's start did before the native agent came."""

    def test_an_agent_that_is_not_found_still_leaves_the_bridge_running(self):
        self.providers.offered = chat.ChatError("Cannot find the agent")
        self.ctl.start()
        self.assertEqual((self.bridge_starts, self.texts("error")), (1, ["Cannot find the agent"]))

    def test_the_error_of_the_bridge_comes_before_that_of_the_agent(self):
        self.providers.offered = chat.ChatError("Cannot find the agent")
        self.ctl._start_bridge = mock.Mock(side_effect=OSError("no socket"))
        self.ctl.start()
        self.assertEqual(self.texts("error"), ["Cannot start the chat: OSError: no socket"])


if __name__ == "__main__":
    unittest.main()
