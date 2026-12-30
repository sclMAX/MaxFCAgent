"""S4-S8 chat controller (freecad/maxfcagent/chat/controller.py): host python, no FreeCAD, no Qt."""

# Audited: runs this repository's fake agent, no shell; the environment values are invented, no real secret and no path
# that is opened (added nosec B105 B108 B404 B603)
import base64
import contextlib
import datetime
import json
import os
import pathlib
import queue
import socket
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
FAKE_AGENT = os.path.join(HERE, "fake_acp_agent.py")
for path in (REPO, HERE):  # HERE: chat_test_support, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from chat_test_support import FakeProviders, FakeTurns  # noqa: E402
from fake_bridge import DEFAULT_RESULTS, FakeBridge  # noqa: E402
from host_os import home_environ, native  # noqa: E402
from freecad.maxfcagent import path_policy  # noqa: E402
from freecad.maxfcagent.chat import controller as chat  # noqa: E402
from freecad.maxfcagent.chat.controller import ChatController, ChatError  # noqa: E402

AGENT_ARGV = ["/usr/bin/agent", "--acp"]
CWD = "/home/u/parts"
BRIDGE_FILE = "/run/test/bridge.json"
OPTIONS = [
    {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
    {"optionId": "allow-always", "name": "Always allow", "kind": "allow_always"},
    {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"},
]
PNG = b"\x89PNG\r\n\x1a\n" + b"png body"
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg body"
PDF = b"%PDF-1.7\n" + b"pdf body"
ALL_CAPS = {"image": True, "embeddedContext": True, "audio": False}
CLAUDE = {"id": "claude", "name": "Claude", "argv": ["/usr/bin/claude-agent-acp"]}
CODEX = {"id": "codex", "name": "Codex", "argv": ["/usr/bin/codex-acp"]}
GEMINI = {"id": "gemini", "name": "Gemini", "argv": ["/usr/bin/gemini", "--experimental-acp"]}
CUSTOM = {"id": "custom", "name": "Custom", "argv": ["/opt/my-agent", "--acp"]}
MODE = {"id": "mode", "name": "Mode", "category": "mode", "type": "select", "currentValue": "default",
        "options": [{"value": "default", "name": "Default"}, {"value": "plan", "name": "Plan"}]}
MODEL = {"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "default",
         "options": [{"value": "default", "name": "Default"}, {"value": "opus", "name": "Opus"}]}
EFFORT_VALUES = [{"value": "low", "name": "Low"}, {"value": "medium", "name": "Medium", "description": "Balanced"},
                 {"value": "high", "name": "High"}]
EFFORT = {"id": "effort", "name": "Effort", "category": "thought_level", "type": "select", "currentValue": "medium",
          "options": [{"group": "fast", "name": "Fast", "options": EFFORT_VALUES[:1]},
                      {"group": "deep", "name": "Deep", "options": EFFORT_VALUES[1:]}]}
FAST = {"id": "fast", "name": "Fast mode", "category": "speed", "type": "boolean", "currentValue": False}
CONFIG = [MODE, MODEL, EFFORT, FAST]


def no_capture():
    raise AssertionError("capture not expected")


class FakeTransport:
    instances = []

    def __init__(self, on_stdout, on_stderr, on_exit):
        self.on_stdout, self.on_stderr, self.on_exit = on_stdout, on_stderr, on_exit
        self.started = None
        self.written = []
        self.terminated = 0
        self.written_before_terminate = None  # what was written when terminate() was first called
        self.write_error = None
        FakeTransport.instances.append(self)

    def start(self, program, args, cwd, env):
        self.started = (program, list(args), cwd)
        self.env = env

    def write(self, data):
        if self.write_error:
            raise self.write_error
        self.written.append(data)

    def terminate(self):
        if self.written_before_terminate is None:
            self.written_before_terminate = list(self.written)
        self.terminated += 1

    def messages(self, written=None):
        return [json.loads(chunk.decode("utf-8")) for chunk in (self.written if written is None else written)]

    def last(self):
        return self.messages()[-1]

    def reply(self, msg):
        self.on_stdout(json.dumps(dict(msg, jsonrpc="2.0")).encode("utf-8") + b"\n")


class RecordingView:
    def __init__(self):
        self.events = []

    def transcript_changed(self):
        self.events.append("transcript")

    def permissions_changed(self):
        self.events.append("permissions")

    def state_changed(self):
        self.events.append("state")

    def attachments_changed(self):
        self.events.append("attachments")

    def config_changed(self):
        self.events.append("config")


def picked(doc, name, label, subs=()):
    """A Gui.Selection.getSelectionEx() item."""
    return types.SimpleNamespace(DocumentName=doc, ObjectName=name, Object=types.SimpleNamespace(Label=label),
                                 SubElementNames=tuple(subs))


class Base(unittest.TestCase):
    def setUp(self):
        FakeTransport.instances = []
        self.view = RecordingView()
        self.turns = FakeTurns()
        self.selection = []
        self.bridge_starts = 0
        self.captures = []  # what each capture returns (bytes) or raises (an exception), in order
        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=lambda: list(AGENT_ARGV),
            session_cwd=lambda: CWD, selection=lambda: list(self.selection), turns=self.turns,
            capture=self.capture)

    def capture(self):
        result = self.captures.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def start_bridge(self):
        self.bridge_starts += 1
        return types.SimpleNamespace(bridge_file=BRIDGE_FILE)

    @property
    def transport(self):
        return FakeTransport.instances[-1]

    def ready(self, prompt_capabilities=None):
        """A session with an agent that takes the S8 context as its system prompt, so prompts carry only the
        user's message and its context blocks (AgentContextTests covers the other path)."""
        self.ctl.start()
        t = self.transport
        agent = {"sessionCapabilities": {"systemPrompt": {}}}
        if prompt_capabilities is not None:
            agent["promptCapabilities"] = prompt_capabilities
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": agent}})
        t.reply({"id": t.last()["id"], "result": {"sessionId": "sess_1"}})
        t.written.clear()
        return t

    def sent_prompt(self, text="hola"):
        t = self.ready()
        self.assertTrue(self.ctl.send(text))
        prompt = t.last()
        self.assertEqual(prompt["method"], "session/prompt")
        return t, prompt["id"]

    def entries(self, kind):
        return [e for e in self.ctl.transcript if e["kind"] == kind]

    def texts(self, kind):
        return [e["text"] for e in self.entries(kind)]

    def permission(self, t, request_id, options=OPTIONS, title=None):
        tool_call = {"toolCallId": "call_1"}
        if title:
            tool_call["title"] = title
        t.reply({"id": request_id, "method": "session/request_permission",
                 "params": {"sessionId": "sess_1", "toolCall": tool_call, "options": options}})

    def responses(self, t):
        """Answers the client wrote to agent requests (messages with an id and a result)."""
        return [m for m in t.messages() if "result" in m]

    def selected(self, *transports):
        """Every ``selected`` permission answer written to ``transports``."""
        return [m for t in transports for m in self.responses(t)
                if isinstance(m["result"], dict) and m["result"].get("outcome", {}).get("outcome") == "selected"]

    def cancelled(self, request_id):
        return {"jsonrpc": "2.0", "id": request_id, "result": {"outcome": {"outcome": "cancelled"}}}

    def answer_session(self, options=CONFIG):
        """Answer initialize and session/new (with ``options`` as configOptions unless None) on the current
        transport; it then holds only what the controller wrote after session/new was answered."""
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": {
            "sessionCapabilities": {"systemPrompt": {}}}}})
        new_id = t.last()["id"]
        t.written.clear()
        result = {"sessionId": "sess_1"}
        if options is not None:
            result["configOptions"] = options
        t.reply({"id": new_id, "result": result})
        return t

    def config_session(self, options=CONFIG):
        """Start (New chat) and answer the session with ``options``."""
        self.ctl.start()
        return self.answer_session(options)

    def set_requests(self, t):
        return [m["params"] for m in t.messages() if m.get("method") == "session/set_config_option"]

    def update(self, t, options, session_id="sess_1"):
        """A config_option_update with ``options``."""
        t.reply({"method": "session/update", "params": {"sessionId": session_id, "update": {
            "sessionUpdate": "config_option_update", "configOptions": options}}})

    def answer(self, t, options, request_id=None):
        """Answer the last request (or ``request_id``), a session/set_config_option, with ``options``."""
        t.reply({"id": t.last()["id"] if request_id is None else request_id, "result": {"configOptions": options}})


class StartTests(Base):
    def test_start_launches_agent_with_bridge_cwd_and_mcp_server(self):
        self.ctl.start()
        t = self.transport
        self.assertEqual(self.bridge_starts, 1)
        self.assertEqual(t.started, ("/usr/bin/agent", ["--acp"], CWD))
        self.assertEqual(t.last()["method"], "initialize")
        self.assertFalse(self.ctl.can_send)
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1}})
        new = t.last()
        self.assertEqual(new["method"], "session/new")
        self.assertEqual(new["params"]["cwd"], CWD)
        [server] = new["params"]["mcpServers"]
        self.assertEqual(server["env"], [{"name": "MAXFCAGENT_BRIDGE_FILE", "value": BRIDGE_FILE}])
        t.reply({"id": new["id"], "result": {"sessionId": "sess_1"}})
        self.assertTrue(self.ctl.can_send)
        self.assertFalse(self.ctl.can_stop)
        self.assertIn("state", self.view.events)

    def test_missing_agent_command_is_shown_and_nothing_starts(self):
        def missing():
            raise ChatError("Cannot find the agent")

        ctl = ChatController(self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=missing,
                             session_cwd=lambda: CWD, selection=list, turns=self.turns, capture=no_capture)
        ctl.start()
        self.assertEqual(FakeTransport.instances, [])
        self.assertEqual([e["text"] for e in ctl.transcript if e["kind"] == "error"], ["Cannot find the agent"])
        self.assertFalse(ctl.can_send)

    def test_version_mismatch_kills_the_agent_and_tells_the_user(self):
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 2}})
        self.assertEqual(t.terminated, 1)
        self.assertEqual(self.texts("error"),
                         ["The agent speaks ACP protocol version 2; MaxFCAgent needs version 1. The agent was stopped."])
        self.assertFalse(self.ctl.can_send)

    def test_new_chat_replaces_the_process_and_ignores_the_old_one(self):
        first = self.ready()
        self.ctl.start()
        second = self.transport
        self.assertIsNot(first, second)
        self.assertEqual((first.terminated, second.terminated), (1, 0))
        self.assertEqual(self.bridge_starts, 2)
        before = list(self.ctl.transcript)
        first.on_exit("agent exited with code 0")  # the old process's late signal
        first.reply({"jsonrpc": "2.0", "method": "session/update",
                     "params": {"sessionId": "sess_1", "update": {"sessionUpdate": "agent_message_chunk",
                                                                  "content": {"type": "text", "text": "late"}}}})
        self.assertEqual(self.ctl.transcript, before)


def refused(port):
    """True if nothing listens on 127.0.0.1:``port`` any more."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
    except ConnectionRefusedError:
        return True
    return False


class McpTransportTests(Base):
    """S1/S3: HTTP MCP from inside FreeCAD when the agent advertises mcpCapabilities.http, else stdio."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.ctl.close)

    def session_new(self, agent_capabilities):
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": agent_capabilities}})
        return t.last()

    def test_http_capability_gets_the_in_freecad_server_with_a_bearer_secret(self):
        new = self.session_new({"mcpCapabilities": {"http": True, "sse": True}})
        self.assertEqual(new["method"], "session/new")
        server = self.ctl._mcp_http
        self.assertEqual(new["params"]["mcpServers"], [{
            "type": "http", "name": "maxfcagent", "url": "http://127.0.0.1:%d/mcp" % server.port,
            "headers": [{"name": "Authorization", "value": "Bearer " + server.secret}]}])
        self.assertEqual(self.ctl.mcp_transport, "http")
        self.assertFalse(refused(server.port), "the server listens")

    def test_http_works_without_host_python3(self):
        with mock.patch("shutil.which", return_value=None):
            new = self.session_new({"mcpCapabilities": {"http": True}})
        self.assertEqual(new["params"]["mcpServers"][0]["type"], "http")
        self.assertEqual(self.texts("error"), [])

    def test_no_http_capability_keeps_the_stdio_entry_and_starts_no_server(self):
        for caps in ({}, {"mcpCapabilities": {"sse": True}}, {"mcpCapabilities": {"http": False}},
                     {"mcpCapabilities": {"http": "yes"}}, {"mcpCapabilities": True}):
            with mock.patch.object(chat.mcp_http, "start") as start:
                new = self.session_new(caps)
            start.assert_not_called()
            [server] = new["params"]["mcpServers"]
            self.assertEqual(server["env"], [{"name": "MAXFCAGENT_BRIDGE_FILE", "value": BRIDGE_FILE}], caps)
            self.assertEqual(self.ctl.mcp_transport, "stdio")

    def test_bind_failure_falls_back_to_stdio_and_says_so(self):
        with mock.patch.object(chat.mcp_http, "start", side_effect=OSError(98, "Address already in use")):
            new = self.session_new({"mcpCapabilities": {"http": True}})
        [server] = new["params"]["mcpServers"]
        self.assertEqual(server["env"], [{"name": "MAXFCAGENT_BRIDGE_FILE", "value": BRIDGE_FILE}])
        self.assertEqual(self.ctl.mcp_transport, "stdio")
        self.assertIn("The MCP server over HTTP could not start ([Errno 98] Address already in use); "
                      "using the stdio MCP server, which needs python3.", self.texts("info"))

    def test_any_http_start_failure_falls_back_to_stdio(self):
        # Review R4-002/R3-003: not only OSError, e.g. the MCP script failing to load inside FreeCAD.
        with mock.patch.object(chat.mcp_http, "start", side_effect=ImportError("no module named x")):
            new = self.session_new({"mcpCapabilities": {"http": True}})
        [server] = new["params"]["mcpServers"]
        self.assertEqual(server["env"], [{"name": "MAXFCAGENT_BRIDGE_FILE", "value": BRIDGE_FILE}])
        self.assertEqual(self.ctl.mcp_transport, "stdio")
        self.assertIn("The MCP server over HTTP could not start (ImportError: no module named x); "
                      "using the stdio MCP server, which needs python3.", self.texts("info"))

    def test_stdio_without_python3_is_the_existing_error_and_stops_the_agent(self):
        with mock.patch("shutil.which", return_value=None):
            new = self.session_new({})
        self.assertEqual(new["method"], "initialize", "no session/new")
        self.assertEqual(self.texts("error"), ["python3 was not found on PATH; the MaxFCAgent MCP server needs it"])
        self.assertEqual(self.transport.terminated, 1)
        self.assertFalse(self.ctl.can_send)
        self.assertIsNone(self.ctl.mcp_transport)

    def test_close_stops_the_server_and_frees_its_port(self):
        self.session_new({"mcpCapabilities": {"http": True}})
        port = self.ctl._mcp_http.port
        self.ctl.close()
        self.assertTrue(refused(port))
        self.assertIsNone(self.ctl._mcp_http)
        self.assertIsNone(self.ctl.mcp_transport)

    def test_new_chat_and_agent_exit_stop_the_old_server(self):
        self.session_new({"mcpCapabilities": {"http": True}})
        first = self.ctl._mcp_http
        self.session_new({"mcpCapabilities": {"http": True}})  # New chat (also what a provider switch does)
        second = self.ctl._mcp_http
        self.assertTrue(refused(first.port))
        self.assertNotEqual(first.secret, second.secret)
        self.transport.on_exit("agent exited with code 1")
        self.assertTrue(refused(second.port))

    def test_secret_is_not_in_the_transcript(self):
        t = self.session_new({"mcpCapabilities": {"http": True}, "sessionCapabilities": {"systemPrompt": {}}})
        secret = self.ctl._mcp_http.secret
        self.transport.reply({"id": t["id"], "result": {"sessionId": "sess_1"}})
        self.assertTrue(self.ctl.can_send)
        self.assertNotIn(secret, json.dumps(self.ctl.transcript))


class SelectionTests(Base):
    def test_selection_block_lists_document_object_label_and_subelements(self):
        blocks = chat.selection_blocks([picked("Unnamed", "Pad", "Pad", ["Face6", "Edge3"]),
                                        picked("Unnamed", "Sketch", "Base sketch")])
        self.assertEqual(blocks, [{"type": "text", "text":
                                   "Current FreeCAD selection (context for this message):\n"
                                   "- document \"Unnamed\", object \"Pad\" (label \"Pad\"), subelements: Face6, Edge3\n"
                                   "- document \"Unnamed\", object \"Sketch\" (label \"Base sketch\")"}])

    def test_no_selection_no_block(self):
        self.assertEqual(chat.selection_blocks([]), [])

    def test_prompt_carries_the_selection_block(self):
        self.selection = [picked("Unnamed", "Pad", "Pad", ["Face6"])]
        t, _ = self.sent_prompt("agrandá esta cara")
        prompt = t.last()["params"]["prompt"]
        self.assertEqual(prompt[0], {"type": "text", "text": "agrandá esta cara"})
        self.assertEqual(prompt[1:], chat.selection_blocks(self.selection))

    def test_prompt_without_selection_has_only_the_text(self):
        t, _ = self.sent_prompt("hola")
        self.assertEqual(t.last()["params"]["prompt"], [{"type": "text", "text": "hola"}])
        self.assertEqual(self.texts("user"), ["hola"])


class SelectionSummaryTests(Base):
    def test_summary_names_the_object_its_subelements_and_how_many_more(self):
        cases = [
            ([], ""),
            ([picked("Unnamed", "Pad001", "Pad", ["Face6"])], "Pad001 · Face6"),
            ([picked("Unnamed", "Pad001", "Pad", ["Face6", "Edge2"])], "Pad001 · Face6, Edge2"),
            ([picked("Unnamed", "Pad001", "Pad", ["Face6"]), picked("Unnamed", "Sketch", "Base")],
             "Pad001 · Face6 +1"),
            ([picked("Unnamed", "Sketch", "Base sketch")], "Sketch"),
            ([picked("Unnamed", "Sketch", "S", [""]), picked("Unnamed", "Pad", "P"), picked("Other", "Box", "B")],
             "Sketch +2"),
        ]
        for selection, summary in cases:
            with self.subTest(summary=summary):
                self.selection = selection
                self.assertEqual(self.ctl.selection_summary(), summary)


class PromptCapabilityTests(Base):
    def test_initialize_result_prompt_capabilities_are_stored(self):
        self.assertEqual(self.ctl.prompt_capabilities, {})
        self.ready(ALL_CAPS)
        self.assertEqual(self.ctl.prompt_capabilities, ALL_CAPS)

    def test_missing_or_malformed_prompt_capabilities_are_empty(self):
        for agent in ({}, {"promptCapabilities": "image"}, "caps", None):
            with self.subTest(agent=agent):
                self.setUp()
                self.ctl.start()
                t = self.transport
                t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": agent}})
                self.assertEqual(self.ctl.prompt_capabilities, {})
                self.assertEqual(t.last()["method"], "session/new")

    def test_new_chat_resets_prompt_capabilities(self):
        self.ready(ALL_CAPS)
        self.ctl.start()
        self.assertEqual(self.ctl.prompt_capabilities, {})
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1}})
        self.assertEqual(self.ctl.prompt_capabilities, {})


class AgentContextTests(Base):
    """S8: the agent is told it runs inside FreeCAD and must use the maxfcagent tools for the user's model."""

    @property
    def CONTEXT_BLOCK(self):
        return {"type": "text", "text": chat.AGENT_CONTEXT}

    def open(self, agent):
        """Start, answer initialize with ``agentCapabilities`` ``agent``; returns (transport, session/new message)."""
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": agent}})
        new = t.last()
        self.assertEqual(new["method"], "session/new")
        t.reply({"id": new["id"], "result": {"sessionId": "sess_1"}})
        return t, new

    def prompt_of(self, t, text):
        """Send ``text``, end the turn, and return the prompt blocks that were written."""
        self.assertTrue(self.ctl.send(text))
        msg = t.last()
        self.assertEqual(msg["method"], "session/prompt")
        t.reply({"id": msg["id"], "result": {"stopReason": "end_turn"}})
        return msg["params"]["prompt"]

    def test_context_text_says_where_the_agent_runs_and_which_tools_are_for_the_users_model(self):
        text = chat.AGENT_CONTEXT
        for phrase in ("inside the user's open FreeCAD session", "MaxFCAgent chat dock",
                       "only the maxfcagent MCP tools", "find_commands", "skill_reference",
                       "When a FreeCAD document is open, work in it.",
                       "When no FreeCAD document is open, ask the user before creating one: offer to create a new "
                       "document or to let them open an existing file, and create it with document.create only after "
                       "the user agrees.",
                       "other CAD tools or MCP servers", "outside this FreeCAD session",
                       "not for the user's model", "selection and attachments come with each message"):
            self.assertIn(phrase, text)

    def test_advertised_system_prompt_goes_on_session_new_and_not_in_the_prompts(self):
        for system_prompt in ({}, {"mode": {"override": {}}}):
            with self.subTest(system_prompt=system_prompt):
                self.setUp()
                t, new = self.open({"sessionCapabilities": {"systemPrompt": system_prompt}})
                self.assertEqual(new["params"]["systemPrompt"],
                                 {"mode": "append", "content": [self.CONTEXT_BLOCK]})
                self.assertEqual(self.prompt_of(t, "hola"), [{"type": "text", "text": "hola"}])
                self.assertEqual(self.prompt_of(t, "otra"), [{"type": "text", "text": "otra"}])
                self.assertEqual(self.texts("user"), ["hola", "otra"])

    def test_without_the_capability_the_context_leads_only_the_first_prompt(self):
        for agent in ({}, {"sessionCapabilities": None}, {"sessionCapabilities": {}},
                      {"sessionCapabilities": {"systemPrompt": None}}, {"sessionCapabilities": "systemPrompt"}, None):
            with self.subTest(agent=agent):
                self.setUp()
                self.selection = [picked("Unnamed", "Pad", "Pad", ["Face6"])]
                t, new = self.open(agent)
                self.assertEqual(set(new["params"]), {"cwd", "mcpServers"})
                selection = chat.selection_blocks(self.selection)
                self.assertEqual(self.prompt_of(t, "hola"),
                                 [self.CONTEXT_BLOCK, {"type": "text", "text": "hola"}, *selection])
                self.assertEqual(self.prompt_of(t, "otra"), [{"type": "text", "text": "otra"}, *selection])
                self.assertEqual(self.texts("user"), ["hola", "otra"], "the transcript shows only the user's text")

    def test_a_prompt_that_was_not_sent_leaves_the_context_for_the_first_one_sent(self):
        t, _ = self.open({})
        self.turns.running = True  # the turn is refused: nothing is written
        self.assertFalse(self.ctl.send("hola"))
        self.turns.running = False
        self.assertEqual(self.prompt_of(t, "hola"), [self.CONTEXT_BLOCK, {"type": "text", "text": "hola"}])

    def test_new_chat_starts_over(self):
        for agent, advertised in (({"sessionCapabilities": {"systemPrompt": {}}}, True), ({}, False)):
            with self.subTest(advertised=advertised):
                self.setUp()
                t, _ = self.open(agent)
                self.prompt_of(t, "hola")
                t, new = self.open(agent)  # New chat: a fresh agent process and session
                if advertised:
                    self.assertEqual(new["params"]["systemPrompt"],
                                     {"mode": "append", "content": [self.CONTEXT_BLOCK]})
                    self.assertEqual(self.prompt_of(t, "de nuevo"), [{"type": "text", "text": "de nuevo"}])
                else:
                    self.assertNotIn("systemPrompt", new["params"])
                    self.assertEqual(self.prompt_of(t, "de nuevo"),
                                     [self.CONTEXT_BLOCK, {"type": "text", "text": "de nuevo"}])


class AttachmentTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-chat-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def file(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def sparse(self, name, size):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.truncate(size)
        return path

    def names(self):
        return [a["name"] for a in self.ctl.attachments]

    def image(self, data, mime):
        return {"type": "image", "mimeType": mime, "data": base64.b64encode(data).decode("ascii")}

    def pdf(self, path, data):
        return {"type": "resource", "resource": {"uri": pathlib.Path(os.path.abspath(path)).as_uri(),
                                                "mimeType": "application/pdf",
                                                "blob": base64.b64encode(data).decode("ascii")}}

    def prompt_blocks(self, t, text="hola"):
        self.assertTrue(self.ctl.send(text))
        prompt = t.last()
        self.assertEqual(prompt["method"], "session/prompt")
        return prompt["params"]["prompt"]

    def refused(self, ok, message):
        self.assertFalse(ok)
        self.assertEqual(self.texts("error")[-1], message)
        self.assertEqual(self.ctl.attachments, [])

    def test_images_go_as_image_blocks_after_the_selection_and_are_then_cleared(self):
        t = self.ready(ALL_CAPS)
        self.selection = [picked("Unnamed", "Pad", "Pad", ["Face6"])]
        self.assertTrue(self.ctl.add_image("Screenshot", PNG))
        self.assertTrue(self.ctl.add_image("photo", JPEG))
        self.assertEqual(self.names(), ["Screenshot", "photo"])
        self.assertEqual(self.view.events.count("attachments"), 2)
        blocks = self.prompt_blocks(t, "agujero acá")
        self.assertEqual(blocks, [{"type": "text", "text": "agujero acá"}, *chat.selection_blocks(self.selection),
                                  self.image(PNG, "image/png"), self.image(JPEG, "image/jpeg")])
        self.assertEqual(self.ctl.attachments, [])
        self.assertEqual(self.view.events[-1:], ["attachments"], "the dock's list is told it emptied")
        t.reply({"id": t.last()["id"], "result": {"stopReason": "end_turn"}})
        self.selection = []
        self.assertEqual(self.prompt_blocks(t, "again"), [{"type": "text", "text": "again"}], "sent only once")

    def test_pdf_file_goes_as_an_embedded_resource_with_a_file_uri(self):
        t = self.ready(ALL_CAPS)
        path = self.file("plano pieza.pdf", PDF)
        self.assertTrue(self.ctl.add_file(path))
        self.assertEqual(self.names(), ["plano pieza.pdf"])
        blocks = self.prompt_blocks(t)
        self.assertEqual(blocks[1:], [self.pdf(path, PDF)])
        self.assertTrue(blocks[1]["resource"]["uri"].startswith("file:///"), blocks[1]["resource"]["uri"])
        self.assertEqual(self.ctl.attachments, [])

    def test_extensions_are_matched_case_insensitively(self):
        t = self.ready(ALL_CAPS)
        files = [self.file("A.PDF", PDF), self.file("b.Png", PNG), self.file("c.JPG", JPEG),
                 self.file("d.jpeg", JPEG)]
        for path in files:
            self.assertTrue(self.ctl.add_file(path), path)
        self.assertEqual(self.names(), ["A.PDF", "b.Png", "c.JPG", "d.jpeg"])
        self.assertEqual(self.prompt_blocks(t)[1:], [self.pdf(files[0], PDF), self.image(PNG, "image/png"),
                                                     self.image(JPEG, "image/jpeg"), self.image(JPEG, "image/jpeg")])

    def test_other_file_types_are_refused(self):
        self.ready(ALL_CAPS)
        for name in ("notes.txt", "part.step", "README", "drawing.pdf.zip"):
            with self.subTest(name):
                self.refused(self.ctl.add_file(self.file(name, PDF)),
                             "Cannot attach %s: only PDF, PNG and JPEG files can be attached." % name)

    def test_refusals_go_through_the_translator(self):
        self.ready(ALL_CAPS)
        marked = types.SimpleNamespace(Qt=types.SimpleNamespace(translate=lambda context, text: "‹%s›" % text))
        with mock.patch.dict(sys.modules, {"FreeCAD": marked}):
            self.ctl.add_file(self.file("notes.txt", PDF))
        self.assertEqual(self.ctl.transcript[-1]["text"],
                         "‹Cannot attach %s: %s.›" % ("notes.txt", "‹only PDF, PNG and JPEG files can be attached›"))

    def test_image_whose_content_is_not_png_or_jpeg_is_refused(self):
        self.ready(ALL_CAPS)
        self.refused(self.ctl.add_file(self.file("fake.png", b"GIF89a...")),
                     "Cannot attach fake.png: it is not a PNG or JPEG image.")
        self.refused(self.ctl.add_image("Markup", b""), "Cannot attach Markup: it is not a PNG or JPEG image.")

    def test_unreadable_file_is_refused(self):
        self.ready(ALL_CAPS)
        self.assertFalse(self.ctl.add_file(os.path.join(self.folder, "gone.pdf")))
        self.assertTrue(self.texts("error")[-1].startswith("Cannot attach gone.pdf: "), self.texts("error"))
        self.assertEqual(self.ctl.attachments, [])

    def test_size_caps(self):
        self.ready(ALL_CAPS)
        self.assertEqual(chat.IMAGE_MAX_BYTES, 3932160)  # Claude's 5 MB per image, measured on its base64
        self.assertEqual(chat.PDF_MAX_BYTES, 20 * 1024 * 1024)
        self.refused(self.ctl.add_image("Screenshot", PNG.ljust(chat.IMAGE_MAX_BYTES + 1, b"\0")),
                     "Cannot attach Screenshot: it is over the 3.75 MB limit for an image.")
        self.refused(self.ctl.add_file(self.sparse("big.pdf", chat.PDF_MAX_BYTES + 1)),
                     "Cannot attach big.pdf: it is over the 20 MB limit for a PDF.")
        big_png = self.sparse("big.png", chat.IMAGE_MAX_BYTES + 1)
        self.refused(self.ctl.add_file(big_png), "Cannot attach big.png: it is over the 3.75 MB limit for an image.")
        self.assertTrue(self.ctl.add_image("edge", PNG.ljust(chat.IMAGE_MAX_BYTES, b"\0")))
        self.assertTrue(self.ctl.add_file(self.file("edge.pdf", PDF.ljust(chat.PDF_MAX_BYTES, b"\0"))))
        self.assertEqual(self.names(), ["edge", "edge.pdf"])

    def test_unadvertised_capability_is_refused_when_adding(self):
        self.ready({"image": True})
        self.refused(self.ctl.add_file(self.file("plano.pdf", PDF)),
                     "Cannot attach plano.pdf: the agent does not accept embedded files "
                     "(it did not advertise promptCapabilities.embeddedContext).")
        self.setUp()
        self.ready({"embeddedContext": True, "image": False})
        self.refused(self.ctl.add_image("Screenshot", PNG),
                     "Cannot attach Screenshot: the agent does not accept images "
                     "(it did not advertise promptCapabilities.image).")
        self.refused(self.ctl.add_file(self.file("photo.jpg", JPEG)),
                     "Cannot attach photo.jpg: the agent does not accept images "
                     "(it did not advertise promptCapabilities.image).")

    def test_attachment_the_new_agent_did_not_advertise_is_refused_when_sending(self):
        self.ready(ALL_CAPS)
        self.ctl.add_image("Screenshot", PNG)
        self.ctl.add_file(self.file("plano.pdf", PDF))
        self.ctl.add_image("Markup", PNG)
        t = self.ready({})  # New chat with an agent that advertises nothing
        self.assertFalse(self.ctl.send("hola"))
        self.assertEqual(self.texts("error")[-1],
                         "Cannot send: the agent does not accept images (it did not advertise "
                         "promptCapabilities.image): Screenshot, Markup; the agent does not accept embedded files (it "
                         "did not advertise promptCapabilities.embeddedContext): plano.pdf. Remove them to send.")
        self.assertEqual(t.written, [], "no prompt was sent")
        self.assertEqual(self.turns.calls, [])
        self.assertEqual(self.names(), ["Screenshot", "plano.pdf", "Markup"], "nothing is dropped silently")
        self.assertTrue(self.ctl.can_send)

    def test_remove_an_attachment_before_sending(self):
        t = self.ready(ALL_CAPS)
        self.ctl.add_image("one", PNG)
        self.ctl.add_image("two", JPEG)
        self.view.events.clear()
        self.assertTrue(self.ctl.remove_attachment(0))
        self.assertEqual(self.names(), ["two"])
        self.assertEqual(self.view.events, ["attachments"])
        for index in (1, -1, "0", None):
            self.assertFalse(self.ctl.remove_attachment(index), index)
        self.assertEqual(self.names(), ["two"])
        self.assertEqual(self.prompt_blocks(t)[1:], [self.image(JPEG, "image/jpeg")])

    def test_attachments_stay_when_the_prompt_could_not_be_sent(self):
        t = self.ready(ALL_CAPS)
        self.ctl.add_image("Screenshot", PNG)
        t.write_error = OSError("pipe closed")
        self.assertFalse(self.ctl.send("hola"))
        self.assertEqual(self.names(), ["Screenshot"])

    def test_replace_image_keeps_the_position(self):
        t = self.ready(ALL_CAPS)
        pdf = self.file("plano.pdf", PDF)
        self.ctl.add_image("one", PNG)
        self.ctl.add_file(pdf)
        self.ctl.add_image("three", PNG)
        self.view.events.clear()
        self.assertTrue(self.ctl.replace_image(0, "markup-1.png", JPEG))
        self.assertEqual(self.names(), ["markup-1.png", "plano.pdf", "three"])
        self.assertEqual(self.ctl.attachments[0]["mimeType"], "image/jpeg")
        self.assertEqual(self.view.events, ["attachments"])
        self.assertEqual(self.prompt_blocks(t)[1:], [self.image(JPEG, "image/jpeg"), self.pdf(pdf, PDF),
                                                     self.image(PNG, "image/png")])

    def test_replace_image_refusals_leave_the_attachment(self):
        self.ready(ALL_CAPS)
        self.ctl.add_image("one", PNG)
        self.view.events.clear()
        for data, message in ((b"GIF89a", "Cannot attach m.png: it is not a PNG or JPEG image."),
                              (PNG.ljust(chat.IMAGE_MAX_BYTES + 1, b"\0"),
                               "Cannot attach m.png: it is over the 3.75 MB limit for an image.")):
            with self.subTest(message):
                self.assertFalse(self.ctl.replace_image(0, "m.png", data))
                self.assertEqual(self.texts("error")[-1], message)
        errors = list(self.texts("error"))
        for index in (1, -1, "0", None):
            self.assertFalse(self.ctl.replace_image(index, "m.png", PNG), index)
        self.assertEqual(self.texts("error"), errors, "a stale index is not an error to show")
        self.assertEqual(self.names(), ["one"])
        self.assertEqual(self.ctl.attachments[0]["block"], self.image(PNG, "image/png"))
        self.assertNotIn("attachments", self.view.events)

    def test_replace_image_needs_an_agent_that_accepts_images(self):
        self.ready(ALL_CAPS)
        self.ctl.add_image("one", PNG)
        self.ready({"embeddedContext": True})  # New chat with an agent that takes no images
        self.assertFalse(self.ctl.replace_image(0, "m.png", PNG))
        self.assertEqual(self.texts("error")[-1], "Cannot attach m.png: the agent does not accept images "
                                                   "(it did not advertise promptCapabilities.image).")
        self.assertEqual(self.names(), ["one"])

    def test_can_attach_follows_the_session(self):
        self.assertFalse(self.ctl.can_attach)
        t = self.ready(ALL_CAPS)
        self.assertTrue(self.ctl.can_attach)
        t.on_exit("agent exited with code 0")
        self.assertFalse(self.ctl.can_attach)


class CaptureTests(Base):
    def test_screenshot_attaches_the_current_view_as_a_png(self):
        t = self.ready(ALL_CAPS)
        self.captures = [PNG]
        self.assertTrue(self.ctl.attach_screenshot())
        self.assertEqual([(a["name"], a["mimeType"]) for a in self.ctl.attachments], [("Screenshot", "image/png")])
        self.assertTrue(self.ctl.send("hola"))
        self.assertEqual(t.last()["params"]["prompt"][1:], [
            {"type": "image", "mimeType": "image/png", "data": base64.b64encode(PNG).decode("ascii")}])

    def test_capture_failure_is_shown_and_nothing_is_attached(self):
        from freecad.maxfcagent.errors import GUI_REQUIRED, ToolError

        self.ready(ALL_CAPS)
        self.captures = [ToolError(GUI_REQUIRED, "there is no active 3D view to capture"), RuntimeError("boom")]
        self.assertFalse(self.ctl.attach_screenshot())
        self.assertEqual(self.texts("error"), ["Cannot capture the view: there is no active 3D view to capture"])
        self.assertIsNone(self.ctl.capture_view())
        self.assertEqual(self.texts("error")[-1], "Cannot capture the view: RuntimeError: boom")
        self.assertEqual(self.ctl.attachments, [])

    def test_capture_view_returns_the_png_without_attaching_it(self):
        self.ready(ALL_CAPS)
        self.captures = [PNG]
        self.assertEqual(self.ctl.capture_view(), PNG)
        self.assertEqual(self.ctl.attachments, [])


class TurnTests(Base):
    def test_turn_ends_on_end_turn(self):
        t, prompt_id = self.sent_prompt()
        self.assertEqual(self.turns.calls, ["begin"])
        self.assertTrue(self.ctl.can_stop)
        self.assertFalse(self.ctl.can_send)
        t.reply({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertTrue(self.ctl.can_send)
        self.assertFalse(self.ctl.can_stop)

    def test_stop_cancels_and_turn_ends_on_cancelled(self):
        t, prompt_id = self.sent_prompt()
        self.ctl.stop()
        self.assertEqual(t.last(), {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "sess_1"}})
        self.assertEqual(self.turns.calls, ["begin"], "the turn runs until the agent answers the prompt")
        t.reply({"id": prompt_id, "result": {"stopReason": "cancelled"}})
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertIn("Turn ended: cancelled", self.texts("info"))

    def test_turn_ends_on_prompt_error(self):
        t, prompt_id = self.sent_prompt()
        t.reply({"id": prompt_id, "error": {"code": -32603, "message": "boom"}})
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertEqual(self.texts("error"), ["session/prompt failed: boom (-32603)"])
        self.assertTrue(self.ctl.can_send)

    def test_turn_ends_on_agent_exit_and_stderr_tail_is_shown(self):
        t, _ = self.sent_prompt()
        t.on_stderr(b"line 1\nTraceback: agent died\n")
        t.on_exit("agent exited with code 1")
        self.assertEqual(self.turns.calls, ["begin", "end"])
        errors = self.texts("error")
        self.assertEqual(errors[0], "agent exited with code 1")
        self.assertEqual(errors[-1], "Agent stderr (last lines):\nline 1\nTraceback: agent died")
        self.assertFalse(self.ctl.can_send)
        self.assertFalse(self.ctl.can_stop)

    def test_agent_exit_without_a_turn_does_not_touch_turns(self):
        t = self.ready()
        t.on_exit("agent exited with code 0")
        self.assertEqual(self.turns.calls, [])
        self.assertEqual(self.texts("error"), ["agent exited with code 0"])

    def test_refused_begin_sends_no_prompt(self):
        t = self.ready()
        self.turns.running = True  # someone else left a turn open
        self.assertFalse(self.ctl.send("hola"))
        self.assertEqual(t.written, [])
        self.assertEqual(self.texts("error"), ["a turn is already running; end it first"])

    def test_send_is_ignored_while_a_turn_runs(self):
        t, _ = self.sent_prompt()
        count = len(t.written)
        self.assertFalse(self.ctl.send("again"))
        self.assertEqual(len(t.written), count)
        self.assertEqual(self.turns.calls, ["begin"])

    def test_write_failure_during_prompt_ends_the_turn(self):
        t = self.ready()
        t.write_error = OSError("pipe closed")
        self.assertFalse(self.ctl.send("hola"))
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertFalse(self.ctl.can_stop)


class BusyTests(Base):
    def test_busy_since_is_the_turn_start_while_it_runs(self):
        t = self.ready()
        self.assertIsNone(self.ctl.busy_since)
        seen = []
        self.view.state_changed = lambda: seen.append(self.ctl.busy_since)
        with mock.patch.object(chat.time, "monotonic", return_value=1234.5):
            self.assertTrue(self.ctl.send("hola"))
        self.assertEqual(self.ctl.busy_since, 1234.5)
        self.assertEqual(seen, [1234.5], "the view is told when the turn starts")
        t.reply({"id": t.last()["id"], "result": {"stopReason": "end_turn"}})
        self.assertIsNone(self.ctl.busy_since)
        self.assertEqual(seen, [1234.5, None], "and when it ends")

    def test_busy_since_clears_however_the_turn_ends(self):
        def stop(t, prompt_id):
            self.ctl.stop()
            t.reply({"id": prompt_id, "result": {"stopReason": "cancelled"}})

        endings = {
            "stop": stop,
            "prompt error": lambda t, i: t.reply({"id": i, "error": {"code": -32603, "message": "boom"}}),
            "agent exit": lambda t, i: t.on_exit("agent exited with code 1"),
            "close": lambda t, i: self.ctl.close(),
            "new chat": lambda t, i: self.ctl.start(),
        }
        for label, end in endings.items():
            with self.subTest(label):
                self.setUp()
                t, prompt_id = self.sent_prompt()
                self.assertIsNotNone(self.ctl.busy_since)
                end(t, prompt_id)
                self.assertIsNone(self.ctl.busy_since)

    def test_a_prompt_that_was_not_sent_leaves_it_none(self):
        t = self.ready()
        self.turns.running = True
        self.assertFalse(self.ctl.send("hola"))
        self.assertIsNone(self.ctl.busy_since)
        self.turns.running = False
        t.write_error = OSError("pipe closed")
        self.assertFalse(self.ctl.send("hola"))
        self.assertIsNone(self.ctl.busy_since)


class PermissionTests(Base):
    def test_buttons_answer_only_the_clicked_option(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7, title="Pad the sketch")
        self.assertEqual(self.responses(t), [], "nothing is answered before the click")
        self.assertEqual(self.ctl.permissions, {7: {"title": "Pad the sketch", "options": OPTIONS}})
        self.assertIn("permissions", self.view.events)
        self.assertTrue(self.ctl.choose_permission(7, "reject-once"))
        self.assertEqual(self.responses(t), [{"jsonrpc": "2.0", "id": 7, "result": {
            "outcome": {"outcome": "selected", "optionId": "reject-once"}}}])
        self.assertEqual(self.ctl.permissions, {})
        self.assertIn("You chose: Reject", self.texts("info"))

    def test_unknown_option_or_request_answers_nothing(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        self.assertFalse(self.ctl.choose_permission(7, "allow-everything"))
        self.assertFalse(self.ctl.choose_permission(8, "allow-once"))
        self.assertEqual(self.responses(t), [])
        self.assertIn(7, self.ctl.permissions)

    def test_a_second_click_answers_nothing(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        self.ctl.choose_permission(7, "allow-once")
        self.assertFalse(self.ctl.choose_permission(7, "allow-always"))
        self.assertEqual(len(self.responses(t)), 1)

    def test_stop_answers_pending_requests_cancelled_and_clears_the_buttons(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        self.permission(t, 8)
        self.ctl.stop()
        self.assertEqual(self.responses(t), [
            {"jsonrpc": "2.0", "id": 7, "result": {"outcome": {"outcome": "cancelled"}}},
            {"jsonrpc": "2.0", "id": 8, "result": {"outcome": {"outcome": "cancelled"}}},
        ])
        self.assertEqual(self.ctl.permissions, {})
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"))
        self.assertEqual(len(self.responses(t)), 2)

    def test_buttons_disappear_when_the_turn_ends_and_the_request_is_cancelled(self):
        t, prompt_id = self.sent_prompt()
        self.permission(t, 7)
        t.reply({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        self.assertEqual(self.ctl.permissions, {})
        self.assertEqual(self.responses(t), [self.cancelled(7)], "a request pending at turn end is cancelled")
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"), "a stale button answers nothing")
        self.assertEqual(self.responses(t), [self.cancelled(7)])

    def test_pending_requests_are_cancelled_when_the_prompt_fails(self):
        t, prompt_id = self.sent_prompt()
        self.permission(t, 7)
        self.permission(t, 8)
        t.reply({"id": prompt_id, "error": {"code": -32603, "message": "boom"}})
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertEqual(self.responses(t), [self.cancelled(7), self.cancelled(8)])
        self.assertEqual(self.ctl.permissions, {})

    def test_agent_withdrawing_a_request_removes_its_buttons(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7, title="Pad")
        self.permission(t, 8, title="Pocket")
        self.view.events.clear()
        t.reply({"method": "$/cancel_request", "params": {"requestId": 7}})
        self.assertEqual(list(self.ctl.permissions), [8])
        self.assertEqual(self.view.events, ["permissions"])
        self.assertEqual(self.responses(t), [self.cancelled(7)])
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"))
        self.assertEqual(self.selected(t), [])
        self.assertTrue(self.ctl.can_stop, "the turn goes on")

    def test_request_outside_a_turn_is_cancelled_at_once_without_buttons(self):
        t = self.ready()
        self.view.events.clear()
        self.permission(t, 7, title="Pad the sketch")
        self.assertEqual(self.responses(t), [self.cancelled(7)])
        self.assertEqual(self.ctl.permissions, {})
        self.assertNotIn("permissions", self.view.events)
        self.assertEqual(self.texts("info")[-1],
                         "The agent asked permission outside a turn; it was cancelled: Pad the sketch")
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"))
        self.assertEqual(self.turns.calls, [])

    def test_request_after_the_turn_ended_is_cancelled_at_once(self):
        t, prompt_id = self.sent_prompt()
        t.reply({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        self.permission(t, 9, title="Late")
        self.assertEqual(self.responses(t), [self.cancelled(9)])
        self.assertEqual(self.ctl.permissions, {})
        self.assertEqual(self.turns.calls, ["begin", "end"])

    def test_request_reusing_a_pending_id_is_rejected_and_the_first_buttons_stay(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7, title="Pad")
        self.permission(t, 7, options=[{"optionId": "allow-always", "name": "Always"}], title="rm -rf")
        last = t.last()
        self.assertEqual((last["id"], last["error"]["code"]), (7, -32600))
        self.assertEqual(self.ctl.permissions, {7: {"title": "Pad", "options": OPTIONS}})
        self.assertEqual(self.responses(t), [])

    def test_request_outside_a_turn_whose_cancel_write_fails_shows_no_cancelled_note(self):
        t = self.ready()
        t.write_error = OSError("pipe closed")
        self.permission(t, 7, title="Pad the sketch")
        self.assertEqual(self.texts("info")[-1], "Session ready.", "no 'it was cancelled' note")
        self.assertEqual(self.texts("error"), ["cannot write to the agent: pipe closed"])
        self.assertEqual(self.ctl.permissions, {})
        self.assertEqual(self.turns.calls, [])

    def test_failed_write_of_a_choice_is_not_reported_as_chosen(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        t.write_error = OSError("pipe closed")
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"))
        self.assertFalse(any(text.startswith("You chose") for text in self.texts("info")), self.texts("info"))
        self.assertTrue(any("pipe closed" in text for text in self.texts("error")))
        self.assertEqual(self.ctl.permissions, {})

    def test_buttons_disappear_when_the_agent_exits(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        t.on_exit("agent exited with code 1")
        self.assertEqual(self.ctl.permissions, {})
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"))

    def test_title_falls_back_to_the_streamed_tool_call(self):
        t, _ = self.sent_prompt()
        t.reply({"method": "session/update", "params": {"sessionId": "sess_1", "update": {
            "sessionUpdate": "tool_call", "toolCallId": "call_1", "title": "Pad the sketch", "status": "pending"}}})
        self.permission(t, 7)
        self.assertEqual(self.ctl.permissions[7]["title"], "Pad the sketch")


class PermissionSafetyProbes(Base):
    """The independent verifier's regression probes (L6 item i): no ``selected`` answer without a click."""

    def test_stale_and_late_requests_after_new_chat_are_never_selected(self):
        old, _ = self.sent_prompt()
        self.permission(old, 7)
        self.ctl.start()  # New chat
        new = self.transport
        self.assertIsNot(old, new)
        self.assertEqual(self.ctl.permissions, {})
        self.permission(old, 8)  # a late request from the dropped process
        self.assertEqual(self.ctl.permissions, {})
        for request_id in (7, 8):
            for option in OPTIONS:
                self.assertFalse(self.ctl.choose_permission(request_id, option["optionId"]))
        new.reply({"id": new.last()["id"], "result": {"protocolVersion": 1}})
        new.reply({"id": new.last()["id"], "result": {"sessionId": "sess_2"}})
        self.permission(new, 7)  # the old id on the new session, outside a turn
        self.assertFalse(self.ctl.choose_permission(7, "allow-once"))
        self.assertEqual(self.selected(old, new), [])
        self.assertEqual(self.turns.calls, ["begin", "end"])

    def test_unoffered_option_or_mistyped_id_sends_nothing(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7, options=OPTIONS[:1])
        written = len(t.written)
        for request_id, option_id in ((7, "allow-always"), (7, "Allow-Once"), (7, "allow-once "), (7, None),
                                      ("7", "allow-once"), (7.5, "allow-once"), (None, "allow-once")):
            self.assertFalse(self.ctl.choose_permission(request_id, option_id), (request_id, option_id))
        self.assertEqual(len(t.written), written)
        self.assertIn(7, self.ctl.permissions)

    def test_request_after_stop_stays_answerable_and_a_second_stop_cancels_it(self):
        # Adapted to L6 (e): a request arriving after Stop while the turn still runs is a request inside a
        # turn, so it shows buttons and waits for a click; a second Stop (or the turn ending, (d)) cancels it.
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        self.ctl.stop()
        self.assertEqual(self.responses(t), [self.cancelled(7)])
        self.permission(t, 9, title="After stop")
        self.assertEqual(list(self.ctl.permissions), [9])
        self.assertEqual(self.responses(t), [self.cancelled(7)], "nothing is answered for it yet")
        self.ctl.stop()
        self.assertEqual(self.responses(t), [self.cancelled(7), self.cancelled(9)])
        self.assertEqual(self.ctl.permissions, {})
        self.assertEqual(self.selected(t), [])

    def test_request_after_stop_is_cancelled_when_the_turn_ends(self):
        t, prompt_id = self.sent_prompt()
        self.ctl.stop()
        self.permission(t, 9)
        t.reply({"id": prompt_id, "result": {"stopReason": "cancelled"}})
        self.assertEqual(self.responses(t), [self.cancelled(9)])
        self.assertEqual(self.ctl.permissions, {})
        self.assertEqual(self.turns.calls, ["begin", "end"])

    def test_malformed_prompt_result_ends_the_turn(self):
        for result in ({}, "done", {"stopReason": 3}):
            with self.subTest(result=result):
                self.setUp()
                t, prompt_id = self.sent_prompt()
                t.reply({"id": prompt_id, "result": result})
                self.assertEqual(self.turns.calls, ["begin", "end"])
                self.assertEqual(self.texts("error"), ["session/prompt returned no stopReason"])
                self.assertTrue(self.ctl.can_send)
                self.assertFalse(self.ctl.can_stop)

    def test_new_chat_or_close_during_a_turn_cancels_pending_requests_before_terminating(self):
        for action in ("start", "close"):  # New chat; dock closed or FreeCAD quitting
            with self.subTest(action):
                self.setUp()
                t, _ = self.sent_prompt()
                self.permission(t, 7)
                self.permission(t, 8)
                getattr(self.ctl, action)()
                self.assertEqual(t.terminated, 1)
                answered = [m for m in t.messages(t.written_before_terminate) if "result" in m]
                self.assertEqual(answered, [self.cancelled(7), self.cancelled(8)])
                self.assertEqual(self.responses(t), answered, "nothing is written after terminate")
                self.assertEqual(self.ctl.permissions, {})
                self.assertEqual(self.turns.calls, ["begin", "end"])
                for option in OPTIONS:
                    self.assertFalse(self.ctl.choose_permission(7, option["optionId"]))
                self.assertEqual(self.selected(*FakeTransport.instances), [])

    def test_close_during_a_turn_with_a_failing_write_ends_the_turn_once(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        t.write_error = OSError("pipe closed")
        self.ctl.close()
        self.assertEqual((t.terminated, self.turns.calls), (1, ["begin", "end"]))
        self.assertEqual(self.ctl.permissions, {})
        self.assertFalse(self.ctl.can_stop)
        self.assertEqual(self.selected(t), [])

    def test_stop_with_a_failing_write_ends_the_turn_once(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        t.write_error = OSError("pipe closed")
        self.ctl.stop()
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertFalse(self.ctl.can_stop)
        self.assertEqual(self.ctl.permissions, {})
        self.ctl.stop()
        t.on_exit("agent exited with code 1")
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertEqual(self.selected(t), [])


class TranscriptTests(Base):
    def update(self, t, payload, session_id="sess_1"):
        t.reply({"method": "session/update", "params": {"sessionId": session_id, "update": payload}})

    def test_chunks_merge_and_tool_calls_update_in_place(self):
        t, _ = self.sent_prompt()
        self.update(t, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Hel"}})
        self.update(t, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "lo"}})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "c1", "title": "Pad", "status": "pending"})
        self.update(t, {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "in_progress"})
        self.update(t, {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "completed"})
        self.update(t, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Done"}})
        self.update(t, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "other"}},
                    session_id="sess_other")
        self.assertEqual([(e["kind"], e["text"]) for e in self.ctl.transcript if e["kind"] in ("user", "agent")],
                         [("user", "hola"), ("agent", "Hello"), ("agent", "Done")])
        self.assertEqual([(e["id"], e["title"], e["status"]) for e in self.entries("tool")],
                         [("c1", "Pad", "completed")])

    def test_user_entry_carries_its_attachments_and_selection(self):
        t = self.ready(ALL_CAPS)
        folder = tempfile.mkdtemp(prefix="maxfcagent-chat-test-")
        self.addCleanup(shutil.rmtree, folder)
        pdf = os.path.join(folder, "plano.pdf")
        with open(pdf, "wb") as f:
            f.write(PDF)
        self.selection = [picked("Unnamed", "Pad001", "Pad", ["Face6"])]
        self.ctl.add_image("Screenshot", PNG)
        self.ctl.add_file(pdf)
        self.assertTrue(self.ctl.send("hola"))
        self.assertEqual(self.entries("user"), [{
            "kind": "user", "text": "hola", "selection": "Pad001 · Face6",
            "attachments": [{"name": "Screenshot", "mimeType": "image/png",
                             "data": base64.b64encode(PNG).decode("ascii")},
                            {"name": "plano.pdf", "mimeType": "application/pdf", "data": None}]}])

    def test_user_entry_without_attachments_or_selection(self):
        self.sent_prompt("hola")
        self.assertEqual(self.entries("user"), [{"kind": "user", "text": "hola", "attachments": [], "selection": ""}])

    def test_the_summary_describes_the_selection_that_was_sent(self):
        t = self.ready()
        pad = [picked("Unnamed", "Pad001", "Pad", ["Face6"])]
        selections = iter([pad, [picked("Unnamed", "Box", "Box")]])  # the selection changes between reads
        self.ctl._selection = lambda: next(selections)
        self.assertTrue(self.ctl.send("hola"))
        self.assertEqual(self.entries("user")[0]["selection"], "Pad001 · Face6")
        self.assertEqual(t.last()["params"]["prompt"][1:], chat.selection_blocks(pad))

    def test_tool_entries_carry_the_acp_kind_and_the_called_command(self):
        t, _ = self.sent_prompt()
        call = "mcp__maxfcagent__call_command"
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "c1", "title": call, "kind": "other",
                        "status": "pending", "rawInput": {}})
        self.assertIsNone(self.entries("tool")[0]["command"], "the input is still streaming")
        self.update(t, {"sessionUpdate": "tool_call_update", "toolCallId": "c1",
                        "rawInput": {"command": "partdesign.pad", "args": {"length": 10}}})
        self.update(t, {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "completed"})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "c2", "title": call, "kind": "other",
                        "status": "pending", "rawInput": {"command": "sketcher.add_line"}})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "c3", "title": "mcp__maxfcagent__find_commands",
                        "kind": "search", "status": "pending", "rawInput": {"command": "pad"}})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "c4", "title": "Read file"})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "c5", "title": call, "rawInput": {"command": 3}})
        self.assertEqual(self.entries("tool"), [
            {"kind": "tool", "id": "c1", "title": call, "status": "completed", "toolKind": "other",
             "command": "partdesign.pad"},
            {"kind": "tool", "id": "c2", "title": call, "status": "pending", "toolKind": "other",
             "command": "sketcher.add_line"},
            {"kind": "tool", "id": "c3", "title": "mcp__maxfcagent__find_commands", "status": "pending",
             "toolKind": "search", "command": None},
            {"kind": "tool", "id": "c4", "title": "Read file", "status": "pending", "toolKind": None, "command": None},
            {"kind": "tool", "id": "c5", "title": call, "status": "pending", "toolKind": None, "command": None},
        ])

    def test_the_called_command_is_read_from_codex_and_antigravity_tool_calls(self):
        # Shapes observed in the phase 5 spike (odd/spikes/phase5-http-mcp.md).
        t, _ = self.sent_prompt()
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "x1", "title": "mcp.maxfcagent.call_command",
                        "rawInput": {"server": "maxfcagent", "tool": "call_command",
                                     "arguments": {"command": "partdesign.pad", "params": {}}}})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "a1", "title": "MCP Tool call_command",
                        "rawInput": {"ServerName": "maxfcagent", "ToolName": "call_command",
                                     "Arguments": {"command": "sketch.create", "params": {}}}})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "o1", "title": "mcp.other.call_command",
                        "rawInput": {"server": "other", "tool": "call_command", "arguments": {"command": "x"}}})
        self.update(t, {"sessionUpdate": "tool_call", "toolCallId": "o2", "title": "MCP Tool find_commands",
                        "rawInput": {"ServerName": "maxfcagent", "ToolName": "find_commands",
                                     "Arguments": {"command": "y"}}})
        self.assertEqual([(e["id"], e["command"]) for e in self.entries("tool")],
                         [("x1", "partdesign.pad"), ("a1", "sketch.create"), ("o1", None), ("o2", None)])


class ConfigTests(Base):
    """S7 model and effort: the agent's session config options."""

    def test_session_new_options_are_kept_and_the_view_is_told(self):
        t = self.config_session()
        self.assertEqual(self.ctl.config_options, CONFIG)
        self.assertEqual(self.view.events.count("config"), 1)
        self.assertEqual(t.written, [], "nothing to re-apply")

    def test_config_option_is_the_first_of_its_category_with_flat_values(self):
        self.config_session([MODE, MODEL, EFFORT, dict(MODEL, id="model2"), FAST])
        self.assertEqual(self.ctl.config_option("model"), MODEL)
        self.assertEqual(self.ctl.config_option("thought_level"), dict(EFFORT, options=EFFORT_VALUES))
        self.assertEqual(self.ctl.config_option("speed"), FAST)
        self.assertIsNone(self.ctl.config_option("model_config"))
        self.assertEqual(self.ctl.config_options[2], EFFORT, "the agent's list is left as it came")

    def test_no_options_before_a_session_or_from_an_agent_that_offers_none(self):
        self.assertEqual(self.ctl.config_options, [])
        self.assertIsNone(self.ctl.config_option("model"))
        self.config_session(None)
        self.assertEqual(self.ctl.config_options, [])
        self.assertIsNone(self.ctl.config_option("thought_level"))
        self.assertNotIn("config", self.view.events)

    def test_set_config_sends_the_request_and_the_answer_updates_the_options(self):
        t = self.config_session()
        self.view.events.clear()
        self.assertTrue(self.ctl.set_config("effort", "high"))
        msg = t.last()
        self.assertEqual((msg["method"], msg["params"]), ("session/set_config_option", {
            "sessionId": "sess_1", "configId": "effort", "value": "high"}))
        self.assertEqual(self.ctl.config_option("thought_level")["currentValue"], "medium", "until the agent answers")
        updated = [MODE, MODEL, dict(EFFORT, currentValue="high"), FAST]
        self.answer(t, updated)
        self.assertEqual(self.ctl.config_options, updated)
        self.assertEqual(self.view.events, ["config"])

    def test_set_config_refuses_what_is_not_offered(self):
        t = self.config_session()
        for config_id, value in (("model", "gpt"), ("model", None), ("model", ["opus"]), ("missing", "opus"),
                                 ("effort", "fast"), ("fast", True), ("fast", "on")):
            with self.subTest(config_id=config_id, value=value):
                self.assertFalse(self.ctl.set_config(config_id, value))
        self.assertEqual(t.written, [])
        t = self.config_session()
        self.assertEqual(self.set_requests(t), [], "a refused value is not re-applied")

    def test_set_config_to_the_current_value_sends_nothing(self):
        t = self.config_session()
        self.assertTrue(self.ctl.set_config("model", "default"))
        self.assertEqual(t.written, [])

    def test_set_config_without_a_session_sends_nothing(self):
        self.assertFalse(self.ctl.set_config("model", "opus"))
        t = self.config_session()
        t.on_exit("agent exited with code 0")
        self.assertFalse(self.ctl.set_config("model", "opus"))
        self.assertEqual(self.set_requests(t), [])

    def test_set_config_failure_is_shown_and_the_options_stay(self):
        t = self.config_session()
        self.assertTrue(self.ctl.set_config("model", "opus"))
        t.reply({"id": t.last()["id"], "error": {"code": -32602, "message": "nope"}})
        self.assertEqual(self.texts("error"), ["session/set_config_option failed: nope (-32602)"])
        self.assertEqual(self.ctl.config_options, CONFIG)

    def test_set_config_write_failure_returns_false_and_is_not_remembered(self):
        t = self.config_session()
        t.write_error = OSError("pipe closed")
        self.assertFalse(self.ctl.set_config("model", "opus"))
        self.assertIn("cannot write to the agent: pipe closed", self.texts("error"))
        t = self.config_session()
        self.assertEqual(self.set_requests(t), [])

    def test_config_option_update_replaces_the_options(self):
        t = self.config_session()
        self.view.events.clear()
        self.update(t, [dict(MODEL, currentValue="opus")])
        self.assertEqual(self.ctl.config_options, [dict(MODEL, currentValue="opus")])
        self.assertEqual(self.view.events, ["config"])
        self.update(t, [EFFORT], session_id="sess_child")
        self.assertEqual(self.ctl.config_options, [dict(MODEL, currentValue="opus")])
        self.assertEqual(self.view.events, ["config"])

    def test_new_chat_and_close_clear_the_options(self):
        for action in ("start", "close"):
            with self.subTest(action):
                self.setUp()
                self.config_session()
                self.view.events.clear()
                getattr(self.ctl, action)()
                self.assertEqual(self.ctl.config_options, [])
                self.assertIsNone(self.ctl.config_option("model"))
                self.assertEqual(self.view.events.count("config"), 1)

    def test_picks_are_reapplied_after_new_chat(self):
        t = self.config_session()
        self.assertTrue(self.ctl.set_config("model", "opus"))
        self.answer(t, [MODE, dict(MODEL, currentValue="opus"), EFFORT, FAST])
        self.assertTrue(self.ctl.set_config("effort", "high"))
        t = self.config_session()  # New chat: the new agent starts at its defaults
        self.assertEqual(self.set_requests(t), [{"sessionId": "sess_1", "configId": "model", "value": "opus"}])
        self.answer(t, [MODE, dict(MODEL, currentValue="opus"), EFFORT, FAST])  # the effort after the model (S1)
        self.assertEqual(self.set_requests(t), [{"sessionId": "sess_1", "configId": "model", "value": "opus"},
                                                {"sessionId": "sess_1", "configId": "effort", "value": "high"}])
        self.assertEqual(self.texts("info")[-1], "Session ready.")

    def test_a_failed_reapply_write_is_shown_once_and_the_view_is_updated(self):
        self.config_session()
        self.ctl.set_config("model", "opus")
        self.ctl.set_config("effort", "high")
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1}})
        new_id = t.last()["id"]
        t.write_error = OSError("pipe closed")
        errors = len(self.texts("error"))
        self.view.events.clear()
        t.reply({"id": new_id, "result": {"sessionId": "sess_1", "configOptions": CONFIG}})
        self.assertEqual(self.texts("error")[errors:], ["cannot write to the agent: pipe closed",
                                                       "session/set_config_option failed: cannot write to the agent: "
                                                       "pipe closed"])
        self.assertEqual(self.view.events[-1], "state")

    def test_picks_no_longer_offered_or_already_current_are_not_reapplied(self):
        t = self.config_session()
        self.ctl.set_config("model", "opus")
        self.ctl.set_config("effort", "high")
        t = self.config_session([dict(MODEL, options=MODEL["options"][:1]), dict(EFFORT, currentValue="high")])
        self.assertEqual(self.set_requests(t), [])
        t = self.config_session(None)
        self.assertEqual(self.set_requests(t), [])
        t = self.config_session()
        self.answer(t, [MODE, dict(MODEL, currentValue="opus"), EFFORT, FAST])  # the effort after the model (S1)
        self.assertEqual(len(self.set_requests(t)), 2, "remembered for the dock's lifetime")


class ProviderTests(Base):
    """S7 providers: the agent command comes from the chosen provider."""

    def make(self, offered, saved_id=None):
        def no_agent_command():
            raise AssertionError("the provider's command is used")

        self.providers = FakeProviders(offered, saved_id)
        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=no_agent_command,
            session_cwd=lambda: CWD, selection=lambda: list(self.selection), turns=self.turns, capture=no_capture,
            providers=self.providers)

    def test_codex_mode_stays_read_only(self):
        """S9b: the controller refuses any Codex mode other than read-only, even when the agent offers it."""
        mode = {"id": "mode", "name": "Mode", "category": "mode", "type": "select", "currentValue": "auto",
                "options": [{"value": v, "name": v} for v in ("read-only", "auto", "full-access")]}
        self.make([CODEX])
        t = self.config_session([mode, MODEL])
        for value in ("auto", "full-access"):
            with self.subTest(value):
                self.assertFalse(self.ctl.set_config("mode", value))
        self.assertEqual(self.set_requests(t), [])
        self.assertTrue(self.ctl.set_config("mode", "read-only"))
        self.assertTrue(self.ctl.set_config("model", "opus"), "other options are not locked")
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["mode", "model"])

    def test_codex_mode_without_a_category_stays_read_only(self):
        """S2 (followups-3): the lock also matches an option whose id is mode."""
        mode = {"id": "mode", "name": "Mode", "type": "select", "currentValue": "read-only",
                "options": [{"value": v, "name": v} for v in ("read-only", "full-access")]}
        self.make([CODEX])
        t = self.config_session([mode, MODEL])
        self.assertFalse(self.ctl.set_config("mode", "full-access"))
        self.assertEqual(self.set_requests(t), [])

    def test_claude_modes_that_approve_without_asking_are_refused(self):
        """S1 (followups-3): only default, plan and dontAsk; auto, acceptEdits and bypassPermissions are refused."""
        values = ("default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions")
        mode = {"id": "mode", "name": "Mode", "category": "mode", "type": "select", "currentValue": "default",
                "options": [{"value": v, "name": v} for v in values]}
        self.make([CLAUDE])
        t = self.config_session([mode, MODEL])
        for value in values:
            with self.subTest(value):
                self.assertEqual(self.ctl.set_config("mode", value), value in ("default", "plan", "dontAsk"))
        self.assertEqual([p["value"] for p in self.set_requests(t)], ["plan", "dontAsk"])

    def test_other_providers_modes_are_not_locked(self):
        self.make([GEMINI])
        t = self.config_session([MODE, MODEL])
        self.assertTrue(self.ctl.set_config("mode", "plan"))
        self.assertEqual(self.set_requests(t)[0]["value"], "plan")

    def test_model_and_effort_picks_are_saved_per_provider_and_reapplied_after_a_restart(self):
        """S8 (followups-3): the model and effort picks are saved; other options only for the dock's lifetime."""
        self.make([CLAUDE, CODEX])
        t = self.config_session([MODE, MODEL, EFFORT])
        self.assertTrue(self.ctl.set_config("model", "opus"))
        self.assertTrue(self.ctl.set_config("effort", "high"))
        self.assertTrue(self.ctl.set_config("mode", "plan"))
        self.answer(t, [dict(MODE, currentValue="plan"), dict(MODEL, currentValue="opus"),
                        dict(EFFORT, currentValue="high")])  # saved once the agent has them (S2)
        self.assertEqual(self.providers.picks, {"claude": {"model": "opus", "effort": "high"}})
        saved = self.providers.picks
        self.make([CLAUDE, CODEX])  # FreeCAD restarted: a new dock with the same saved preferences
        self.providers.picks = saved
        t = self.config_session([MODE, MODEL, EFFORT])
        self.answer(t, [MODE, dict(MODEL, currentValue="opus"), EFFORT])  # the effort after the model (S1)
        self.assertEqual(self.set_requests(t), [{"sessionId": "sess_1", "configId": "model", "value": "opus"},
                                                {"sessionId": "sess_1", "configId": "effort", "value": "high"}])
        self.ctl.set_provider("codex")
        t = self.answer_session([MODE, MODEL, EFFORT])
        self.assertEqual(self.set_requests(t), [], "Claude's saved picks are not Codex's")

    def test_a_saved_pick_never_switches_claude_or_codex_to_a_locked_mode(self):
        """S8 + S1/S2 (followups-3, verify B1): a mode in ConfigPicks (a hand-edited preference) is never sent."""
        claude_mode = {"id": "mode", "name": "Mode", "category": "mode", "type": "select", "currentValue": "default",
                       "options": [{"value": v, "name": v} for v in ("default", "plan", "auto", "bypassPermissions")]}
        codex_mode = {"id": "mode", "name": "Mode", "type": "select", "currentValue": "read-only",
                      "options": [{"value": v, "name": v} for v in ("read-only", "full-access")]}
        self.make([CLAUDE, CODEX])
        self.providers.picks = {"claude": {"mode": "bypassPermissions", "model": "opus"},
                                "codex": {"mode": "full-access"}}
        t = self.config_session([claude_mode, MODEL])
        self.assertEqual([(p["configId"], p["value"]) for p in self.set_requests(t)], [("model", "opus")])
        self.ctl.set_provider("codex")
        t = self.answer_session([codex_mode, MODEL])
        self.assertEqual(self.set_requests(t), [])

    def test_the_saved_model_is_sent_before_the_saved_effort(self):
        """S8 (review R4-001): effort levels depend on the model, so the model goes first whatever the saved order."""
        self.make([CLAUDE])
        self.providers.picks = {"claude": {"effort": "high", "model": "opus"}}  # as the sorted JSON reads back
        t = self.config_session([EFFORT, MODEL])
        self.answer(t, [EFFORT, dict(MODEL, currentValue="opus")])  # the effort waits for the model's answer (S1)
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["model", "effort"])

    def test_a_saved_pick_no_longer_offered_is_not_sent(self):
        self.make([CLAUDE])
        self.providers.picks = {"claude": {"model": "retired-model", "effort": "high"}}
        t = self.config_session([MODEL, EFFORT])
        self.assertEqual(self.set_requests(t), [{"sessionId": "sess_1", "configId": "effort", "value": "high"}])

    def set_ids(self, t):
        return [m["id"] for m in t.messages() if m.get("method") == "session/set_config_option"]

    def test_a_pick_is_saved_once_the_agent_answers_it_as_current(self):
        """S2: saved when the set_config_option result or a config_option_update shows it current."""
        self.make([CLAUDE])
        t = self.config_session([MODE, MODEL, EFFORT])
        self.assertTrue(self.ctl.set_config("model", "opus"))
        self.assertEqual(self.providers.picks, {}, "not before the agent answers")
        self.answer(t, [MODE, dict(MODEL, currentValue="opus"), EFFORT])
        self.assertEqual(self.providers.picks, {"claude": {"model": "opus"}})
        self.assertTrue(self.ctl.set_config("effort", "high"))
        self.assertEqual(self.providers.picks, {"claude": {"model": "opus"}})
        self.update(t, [MODE, dict(MODEL, currentValue="opus"), dict(EFFORT, currentValue="high")])
        self.assertEqual(self.providers.picks, {"claude": {"model": "opus", "effort": "high"}})
        self.assertTrue(self.ctl.set_config("mode", "plan"))
        self.answer(t, [dict(MODE, currentValue="plan"), dict(MODEL, currentValue="opus"),
                        dict(EFFORT, currentValue="high")])
        self.assertEqual(self.providers.picks, {"claude": {"model": "opus", "effort": "high"}}, "modes are not saved")

    def test_a_pick_the_agent_changes_or_refuses_is_not_saved(self):
        """S2: an answer with another current value, or a failed request, saves nothing."""
        self.make([CLAUDE])
        t = self.config_session([MODEL, EFFORT])
        self.assertTrue(self.ctl.set_config("model", "opus"))
        self.answer(t, [MODEL, EFFORT])  # the agent kept its default
        self.assertEqual(self.providers.picks, {})
        self.assertTrue(self.ctl.set_config("effort", "high"))
        t.reply({"id": t.last()["id"], "error": {"code": -32602, "message": "nope"}})
        self.update(t, [MODEL, dict(EFFORT, currentValue="high")])
        self.assertEqual(self.providers.picks, {}, "the failed pick is not saved by a later update")
        self.assertEqual(self.ctl.config_option("thought_level")["currentValue"], "high")

    def test_an_answer_for_a_replaced_pick_does_not_save_it(self):
        """S2: pick A then B before the agent answers: only B can be saved."""
        self.make([CLAUDE])
        t = self.config_session([MODEL, EFFORT])
        self.assertTrue(self.ctl.set_config("effort", "high"))
        self.assertTrue(self.ctl.set_config("effort", "low"))
        first, second = self.set_ids(t)
        self.answer(t, [MODEL, dict(EFFORT, currentValue="high")], first)
        self.assertEqual(self.providers.picks, {})
        self.answer(t, [MODEL, dict(EFFORT, currentValue="low")], second)
        self.assertEqual(self.providers.picks, {"claude": {"effort": "low"}})

    def test_a_pick_unanswered_when_the_session_ends_is_not_saved(self):
        """S2: the pending save goes with the session; the pick is still remembered for the dock's lifetime."""
        self.make([CLAUDE])
        self.config_session([MODEL, EFFORT])
        self.assertTrue(self.ctl.set_config("model", "opus"))
        t = self.config_session([dict(MODEL, currentValue="opus"), EFFORT])
        self.assertEqual(self.providers.picks, {})
        t = self.config_session([MODEL, EFFORT])
        self.assertEqual(self.set_requests(t), [{"sessionId": "sess_1", "configId": "model", "value": "opus"}])

    def test_after_a_restart_the_saved_effort_is_checked_against_the_saved_models_levels(self):
        """S1: the saved model goes first; the effort is checked and sent once the agent answers the model."""
        deep = dict(EFFORT, options=EFFORT_VALUES + [{"value": "max", "name": "Max"}])
        for answered, expected in (([dict(MODEL, currentValue="opus"), deep], [("effort", "max")]),
                                   ([dict(MODEL, currentValue="opus"), dict(deep, currentValue="max")], []),
                                   ([dict(MODEL, currentValue="opus"), EFFORT], [])):
            with self.subTest(answered=answered):
                self.make([CLAUDE])
                self.providers.picks = {"claude": {"effort": "max", "model": "opus"}}
                t = self.config_session([EFFORT, MODEL])  # the default model offers no "max"
                self.assertEqual([(p["configId"], p["value"]) for p in self.set_requests(t)], [("model", "opus")])
                self.answer(t, answered)
                self.assertEqual([(p["configId"], p["value"]) for p in self.set_requests(t)][1:], expected)

    def test_the_rest_waits_for_a_model_update_too_and_is_sent_once(self):
        self.make([CLAUDE])
        self.providers.picks = {"claude": {"effort": "high", "model": "opus"}}
        t = self.config_session([MODEL, EFFORT])
        self.update(t, [dict(MODEL, currentValue="opus"), EFFORT])
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["model", "effort"])
        self.update(t, [dict(MODEL, currentValue="opus"), EFFORT])
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["model", "effort"])

    def test_when_the_model_request_fails_the_rest_is_not_sent(self):
        """S1: a failed model switch leaves the effort unsent."""
        self.make([CLAUDE])
        self.providers.picks = {"claude": {"effort": "high", "model": "opus"}}
        t = self.config_session([MODEL, EFFORT])
        t.reply({"id": t.last()["id"], "error": {"code": -32602, "message": "nope"}})
        self.update(t, [MODEL, EFFORT])
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["model"])

    def test_picks_waiting_for_the_model_are_dropped_with_the_session(self):
        self.make([CLAUDE])
        self.providers.picks = {"claude": {"effort": "high", "model": "opus"}}
        self.config_session([MODEL, EFFORT])
        t = self.config_session([dict(MODEL, currentValue="opus"), EFFORT])  # no model to send: all at once
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["effort"])
        self.update(t, [dict(MODEL, currentValue="opus"), EFFORT])
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["effort"], "nothing left from the old session")

    def test_an_option_with_id_model_and_no_category_goes_first(self):
        """S3: model first also by the id model, as the mode lock matches mode."""
        model = {key: value for key, value in MODEL.items() if key != "category"}
        self.make([CLAUDE])
        self.providers.picks = {"claude": {"effort": "high", "model": "opus"}}
        t = self.config_session([EFFORT, model])
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["model"])
        self.answer(t, [EFFORT, dict(model, currentValue="opus")])
        self.assertEqual([p["configId"] for p in self.set_requests(t)], ["model", "effort"])

    def test_a_custom_command_starts_with_a_notice(self):
        """S9c: a custom command's own tools are not limited; the chat says so, and says when the sandbox is off."""
        for wrap, notice in (
                (True, "Custom command: its own tools are not limited, only the sandbox limits it."),
                (False, "Custom command: its own tools are not limited, and the sandbox is off.")):
            with self.subTest(wrap=wrap):
                FakeTransport.instances.clear()
                self.view = type(self.view)()
                self.ctl = ChatController(
                    self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=list,
                    session_cwd=lambda: CWD, selection=list, turns=self.turns, capture=no_capture,
                    providers=FakeProviders([CUSTOM]),
                    sandbox=lambda argv, *rest: (["/usr/bin/bwrap", "--", *argv], "In a sandbox.", None) if wrap
                    else (argv, "Sandbox off.", None))
                self.ctl.start()
                self.assertEqual(self.texts("info")[1:], ["In a sandbox." if wrap else "Sandbox off.", notice])

    def test_other_providers_get_no_custom_notice(self):
        self.make([CLAUDE])
        self.ctl.start()
        self.assertFalse([text for text in self.texts("info") if text.startswith("Custom command")])

    def test_without_providers_the_agent_command_is_used(self):
        self.ctl.start()
        self.assertEqual(self.transport.started, ("/usr/bin/agent", ["--acp"], CWD))
        self.assertEqual((self.ctl.providers, self.ctl.provider), ([], None))
        self.assertFalse(self.ctl.set_provider("claude"))
        self.assertEqual(len(FakeTransport.instances), 1)

    def test_start_runs_the_saved_provider(self):
        self.make([CLAUDE, CODEX])
        self.assertEqual((self.ctl.providers, self.ctl.provider), ([], None), "resolved when the chat starts")
        self.ctl.start()
        self.assertEqual(self.transport.started, ("/usr/bin/claude-agent-acp", [], CWD))
        self.assertEqual(self.ctl.provider, "claude")
        self.assertEqual(self.ctl.providers, [CLAUDE, CODEX])
        self.assertEqual(self.providers.saves, [])

    def test_saved_choice_else_custom(self):
        for offered, saved_id, expected in (([CLAUDE, CODEX, CUSTOM], "codex", CODEX),
                                            ([CLAUDE, CODEX, CUSTOM], "", CUSTOM)):
            with self.subTest(saved_id=saved_id):
                self.setUp()
                self.make(offered, saved_id)
                self.ctl.start()
                self.assertEqual(self.ctl.provider, expected["id"])
                self.assertEqual([self.transport.started[0], *self.transport.started[1]], expected["argv"])

    def test_nothing_starts_until_one_is_picked(self):
        for saved_id in ("", "gemini"):  # none, or one no longer offered
            with self.subTest(saved_id=saved_id):
                self.setUp()
                self.make([CLAUDE, CODEX], saved_id)
                self.ctl.start()
                self.assertEqual(FakeTransport.instances, [])
                self.assertEqual(self.texts("error"), ["Pick an agent first."])
                self.assertEqual((self.ctl.providers, self.ctl.provider), ([CLAUDE, CODEX], None))
                self.assertEqual(self.providers.saves, [])

    def test_no_provider_available_is_shown_and_nothing_starts(self):
        self.make(ChatError("Cannot find the agent: install it"))
        self.ctl.start()
        self.assertEqual(FakeTransport.instances, [])
        self.assertEqual(self.texts("error"), ["Cannot find the agent: install it"])
        self.assertEqual((self.ctl.providers, self.ctl.provider), ([], None))
        self.assertFalse(self.ctl.can_send)

    def test_set_provider_saves_it_and_starts_a_new_chat_with_its_command(self):
        self.make([CLAUDE, CODEX])
        first = self.ready()
        self.view.events.clear()
        self.assertTrue(self.ctl.set_provider("codex"))
        self.assertEqual(first.terminated, 1)
        second = self.transport
        self.assertEqual(second.started, ("/usr/bin/codex-acp", [], CWD))
        self.assertEqual(second.last()["method"], "initialize")
        self.assertEqual((self.ctl.provider, self.providers.saves), ("codex", ["codex"]))
        self.assertEqual(self.texts("info")[-1], "Starting the agent: /usr/bin/codex-acp (in %s)" % CWD)
        self.assertIn("state", self.view.events)
        self.ctl.start()  # New chat keeps the provider
        self.assertEqual(self.transport.started[0], "/usr/bin/codex-acp")

    def test_set_provider_refuses_a_provider_that_is_not_offered(self):
        self.make([CLAUDE, CODEX])
        self.assertFalse(self.ctl.set_provider("claude"), "nothing is offered before the chat starts")
        t = self.ready()
        for provider_id in ("custom", "gemini", None):
            self.assertFalse(self.ctl.set_provider(provider_id))
        self.assertEqual((t.terminated, len(FakeTransport.instances)), (0, 1))
        self.assertEqual((self.ctl.provider, self.providers.saves), ("claude", []))

    def test_set_provider_to_the_current_one_changes_nothing(self):
        self.make([CLAUDE, CODEX])
        t = self.ready()
        self.assertTrue(self.ctl.set_provider("claude"))
        self.assertEqual((t.terminated, len(FakeTransport.instances), self.providers.saves), (0, 1, []))

    def test_set_provider_during_a_turn_ends_it(self):
        self.make([CLAUDE, CODEX])
        t, _ = self.sent_prompt()
        self.assertTrue(self.ctl.set_provider("codex"))
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertEqual(t.terminated, 1)
        self.assertFalse(self.ctl.can_stop)

    def test_picks_are_remembered_per_provider(self):
        self.make([CLAUDE, CODEX])
        t = self.config_session()
        self.assertTrue(self.ctl.set_config("model", "opus"))
        self.ctl.set_provider("codex")
        t = self.answer_session()
        self.assertEqual(self.set_requests(t), [], "Claude's picks are not Codex's")
        self.assertTrue(self.ctl.set_config("effort", "low"))
        self.ctl.set_provider("claude")
        t = self.answer_session()
        self.assertEqual(self.set_requests(t), [{"sessionId": "sess_1", "configId": "model", "value": "opus"}])


class UndoTests(Base):
    def test_undo_is_enabled_only_after_a_finished_turn_while_idle(self):
        self.assertFalse(self.ctl.can_undo)
        t, prompt_id = self.sent_prompt()
        self.assertFalse(self.ctl.can_undo)
        t.reply({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        self.assertTrue(self.ctl.can_undo)

    def test_undo_success_is_shown(self):
        t, prompt_id = self.sent_prompt()
        t.reply({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        self.turns.undo_result = {"Unnamed": 3, "Other": 1}
        self.ctl.undo_turn()
        self.assertEqual(self.turns.calls, ["begin", "end", "undo"])
        self.assertEqual(self.texts("info")[-1], "Turn undone: Other: 1 step, Unnamed: 3 steps")
        self.assertFalse(self.ctl.can_undo)

    def test_turn_error_message_is_shown(self):
        t, prompt_id = self.sent_prompt()
        t.reply({"id": prompt_id, "result": {"stopReason": "end_turn"}})
        self.turns.undo_error = "you edited document 'Unnamed' by hand during the turn"
        self.ctl.undo_turn()
        self.assertEqual(self.texts("error"), ["you edited document 'Unnamed' by hand during the turn"])

    def test_undo_does_nothing_while_disabled(self):
        self.sent_prompt()
        self.ctl.undo_turn()
        self.assertEqual(self.turns.calls, ["begin"])


class CloseTests(Base):
    def test_close_terminates_the_agent_and_ends_the_running_turn(self):
        t, _ = self.sent_prompt()
        self.permission(t, 7)
        self.ctl.close()
        self.assertEqual(t.terminated, 1)
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertEqual(self.ctl.permissions, {})
        self.assertFalse(self.ctl.can_send)
        errors = list(self.texts("error"))
        t.on_exit("agent exited with code 15")  # the terminated process's signal arrives afterwards
        self.assertEqual(self.texts("error"), errors)
        self.assertEqual(self.turns.calls, ["begin", "end"])

    def test_close_without_process_is_a_noop(self):
        self.ctl.close()
        self.assertEqual(self.turns.calls, [])


class FakeParams:
    def __init__(self, value):
        self.value = value
        self.reads = []

    def GetString(self, key, default=""):
        self.reads.append(key)
        return self.value if self.value is not None else default


class CommandTests(unittest.TestCase):
    def which(self, found):
        return lambda name: found.get(name)

    def test_preference_command_is_split_and_resolved(self):
        argv = chat.resolve_command('my-agent --flag "a b"', which=self.which({"my-agent": "/opt/bin/my-agent"}))
        self.assertEqual(argv, [native("/opt/bin/my-agent"), "--flag", "a b"])

    def test_posix_preference_split_is_unchanged(self):
        seen = []

        def which(name):
            seen.append(name)
            return "/opt/bin/my-agent"

        with mock.patch.object(chat.os, "name", "posix"):
            argv = chat.resolve_command(r"""my\ agent --name 'a b' "c d" back\\slash 'it''s'""", which=which)
        self.assertEqual(seen, ["my agent"])
        self.assertEqual(argv, [native("/opt/bin/my-agent"), "--name", "a b", "c d", "back\\slash", "its"])

    def test_windows_preference_keeps_backslash_paths_and_strips_surrounding_quotes(self):
        cases = {
            r'"C:\Program Files\Agent\agent.exe" --config C:\Users\u\cfg.json "a b" ' + "'x'":
                (r"C:\Program Files\Agent\agent.exe", ["--config", r"C:\Users\u\cfg.json", "a b", "'x'"]),
            # Windows: only double quotes group words; '#' and apostrophes are ordinary characters.
            r"C:\Users\O'Brien\agent#2\agent.exe --tag=#1":
                (r"C:\Users\O'Brien\agent#2\agent.exe", ["--tag=#1"]),
            r"C:\nodejs\npx.cmd -y @agentclientprotocol/claude-agent-acp":
                (r"C:\nodejs\npx.cmd", ["-y", "@agentclientprotocol/claude-agent-acp"]),
        }
        for preference, (program, args) in cases.items():
            with self.subTest(preference):
                seen = []

                def which(name):
                    seen.append(name)
                    return "/opt/agent"  # an absolute path on the host running the test

                with mock.patch.object(chat.os, "name", "nt"):
                    argv = chat.resolve_command(preference, which=which)
                self.assertEqual(seen, [program])
                self.assertEqual(argv, [native("/opt/agent"), *args])

    def test_windows_keeps_quoted_value_inside_an_argument(self):
        with mock.patch.object(chat.os, "name", "nt"):
            argv = chat.resolve_command(r'C:\agent.exe --name="a b" --dir="C:\Program Files\x"',
                                        which=lambda n: "/opt/agent")
        self.assertEqual(argv, [native("/opt/agent"), "--name=a b", r"--dir=C:\Program Files\x"])

    def test_windows_unparsable_preference(self):
        with mock.patch.object(chat.os, "name", "nt"), self.assertRaises(ChatError) as cm:
            chat.resolve_command(r'"C:\Program Files\agent.exe', which=self.which({}))
        self.assertIn("Cannot parse the agent command preference", str(cm.exception))

    def test_preference_command_not_found(self):
        with self.assertRaises(ChatError) as cm:
            chat.resolve_command("my-agent", which=self.which({"claude-agent-acp": "/usr/bin/claude-agent-acp"}))
        self.assertEqual(str(cm.exception),
                         "Cannot find the agent command 'my-agent' set in the preference "
                         "User parameter:BaseApp/Preferences/Mod/MaxFCAgent/AgentCommand.")

    def test_default_adapter_on_path(self):
        argv = chat.resolve_command("", which=self.which({"claude-agent-acp": "/usr/bin/claude-agent-acp",
                                                          "npx": "/usr/bin/npx"}))
        self.assertEqual(argv, [native("/usr/bin/claude-agent-acp")])

    def test_default_falls_back_to_npx(self):
        argv = chat.resolve_command("  ", which=self.which({"npx": "/usr/bin/npx"}))
        self.assertEqual(argv, [native("/usr/bin/npx"), "-y", "@agentclientprotocol/claude-agent-acp@0.100.0"])

    def test_default_missing(self):
        with self.assertRaises(ChatError) as cm:
            chat.resolve_command("", which=self.which({}))
        self.assertEqual(str(cm.exception),
                         "Cannot find the agent: neither claude-agent-acp nor npx is on PATH. Install it with "
                         "\"npm install -g @agentclientprotocol/claude-agent-acp@0.100.0\" or set the agent command "
                         "in the preference User parameter:BaseApp/Preferences/Mod/MaxFCAgent/AgentCommand.")

    def test_unparsable_preference(self):
        with self.assertRaises(ChatError) as cm:
            chat.resolve_command('agent "open', which=self.which({}))
        self.assertIn("Cannot parse the agent command preference", str(cm.exception))

    def test_resolved_program_is_absolute(self):
        argv = chat.resolve_command("", which=self.which({"claude-agent-acp": "bin/claude-agent-acp"}))
        self.assertEqual(argv, [os.path.abspath("bin/claude-agent-acp")])

    def test_preference_is_read_from_the_addon_group(self):
        params = FakeParams("my-agent --x")
        groups = []

        def param_get(path):
            groups.append(path)
            return params

        with mock.patch.dict(sys.modules, {"FreeCAD": types.SimpleNamespace(ParamGet=param_get)}):
            self.assertEqual(chat.read_agent_preference(), "my-agent --x")
        self.assertEqual(groups, ["User parameter:BaseApp/Preferences/Mod/MaxFCAgent"])
        self.assertEqual(params.reads, ["AgentCommand"])


class CwdTests(unittest.TestCase):
    def cwd_with(self, doc):
        with mock.patch.dict(sys.modules, {"FreeCAD": types.SimpleNamespace(ActiveDocument=doc)}):
            return chat.session_cwd()

    def test_saved_document_folder(self):
        doc = types.SimpleNamespace(FileName="/home/u/parts/p1.FCStd")
        self.assertEqual(self.cwd_with(doc), native("/home/u/parts"))

    def test_unsaved_document_or_none_has_no_folder(self):
        self.assertIsNone(self.cwd_with(types.SimpleNamespace(FileName="")))
        self.assertIsNone(self.cwd_with(None))


def clock(*stamp):
    return lambda: datetime.datetime(*stamp)


class SessionFolderTests(unittest.TestCase):
    """S4a: a session without a saved document works in a new ~/MaxFCAgent/<date-time> folder."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="maxfcagent-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.root = os.path.join(self.home, "MaxFCAgent")

    def test_creates_the_root_and_a_folder_named_by_local_date_and_time(self):
        folder = chat.new_session_folder(self.home, clock(2026, 12, 20, 9, 5, 7))
        self.assertEqual(folder, os.path.join(self.root, "2026-12-20_09-05-07"))
        self.assertTrue(os.path.isdir(folder))
        self.assertEqual(os.listdir(folder), [])

    def test_an_existing_name_gets_a_numbered_suffix(self):
        now = clock(2026, 12, 20, 9, 5, 7)
        folders = [chat.new_session_folder(self.home, now) for _ in range(3)]
        self.assertEqual([os.path.basename(f) for f in folders],
                         ["2026-12-20_09-05-07", "2026-12-20_09-05-07-2", "2026-12-20_09-05-07-3"])
        self.assertEqual(sorted(os.listdir(self.root)), sorted(os.path.basename(f) for f in folders))

    def test_an_existing_root_is_reused_as_it_is(self):
        os.mkdir(self.root, 0o750)
        mode = os.stat(self.root).st_mode  # Windows has no such modes
        open(os.path.join(self.root, "keep.txt"), "w").close()
        chat.new_session_folder(self.home, clock(2026, 1, 2, 3, 4, 5))
        self.assertEqual(os.stat(self.root).st_mode, mode)
        self.assertEqual(sorted(os.listdir(self.root)), ["2026-01-02_03-04-05", "keep.txt"])

    def test_the_default_home_is_the_user_home(self):
        with mock.patch.dict(os.environ, home_environ(self.home)):
            folder = chat.new_session_folder(now=clock(2026, 1, 2, 3, 4, 5))
        self.assertEqual(folder, os.path.join(self.root, "2026-01-02_03-04-05"))


class SessionFolderPolicyTests(Base):
    """S3a: the folder the agent works in is an allowed folder of MaxFCAgent's tools while its session lives."""

    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-policy-test-")
        self.addCleanup(shutil.rmtree, self.folder)
        self.ctl._session_cwd = lambda: self.folder
        freecad = types.SimpleNamespace(
            ActiveDocument=None, ParamGet=lambda path: types.SimpleNamespace(GetString=lambda key, default: ""))
        patcher = mock.patch.dict(sys.modules, {"FreeCAD": freecad})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(path_policy.set_session_folder, None)

    def test_an_agent_crash_drops_the_session_folder(self):
        self.ctl.start()
        self.transport.on_exit("crashed")
        self.assertEqual(path_policy.allowed_folders(), [])

    def test_a_new_chat_that_cannot_start_leaves_no_folder_allowed(self):
        self.ctl.start()

        def missing():
            raise ChatError("Cannot find the agent")

        self.ctl._agent_command = missing
        self.ctl.start()
        self.assertEqual(path_policy.allowed_folders(), [])

    def test_a_failing_shutdown_still_drops_the_session_folder(self):
        self.ctl.start()
        self.transport.terminate = mock.Mock(side_effect=RuntimeError("kill failed"))
        with self.assertRaises(RuntimeError):
            self.ctl.close()
        self.assertEqual(path_policy.allowed_folders(), [])

    def test_the_session_folder_is_allowed_until_the_chat_closes(self):
        self.assertEqual(path_policy.allowed_folders(), [])
        self.ctl.start()
        self.assertEqual(path_policy.allowed_folders(), [os.path.realpath(self.folder)])
        self.ctl.close()
        self.assertEqual(path_policy.allowed_folders(), [])


class FolderGrantTests(Base):
    """S5 (odd/tasks/agent-config.md, L19): the user gives a folder to this chat; it ends with the session."""

    GIVEN = "For this chat, MaxFCAgent's tools may also read and write in %s. It ends with the chat."
    OWN_TOOLS = " The agent's own tools get no new access: the running sandbox stays as it started."

    def setUp(self):
        super().setUp()
        root = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-grant-test-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.cwd, self.folder, self.other = [os.path.join(root, name) for name in ("cwd", "given", "ñandú")]
        for folder in (self.cwd, self.folder, self.other):
            os.mkdir(folder)
        self.read_only = ""
        self.saved = []
        group = types.SimpleNamespace(
            GetString=lambda key, default: self.read_only if key == "ReadOnlyFolders" else default,
            SetString=lambda *args: self.saved.append(args))
        freecad = types.SimpleNamespace(ActiveDocument=None, ParamGet=lambda path: group)
        patcher = mock.patch.dict(sys.modules, {"FreeCAD": freecad})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(path_policy.set_session_folder, None)
        self.make([CLAUDE, CODEX])

    def make(self, offered, sandboxed=True):
        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=list,
            session_cwd=lambda: self.cwd, selection=lambda: list(self.selection), turns=self.turns, capture=no_capture,
            providers=FakeProviders(offered),
            sandbox=lambda argv, *rest: (["/usr/bin/bwrap", "--", *argv] if sandboxed else argv, None, None))

    def allowed(self):
        path_policy.check(os.path.join(self.folder, "a.step"), write=True)

    def assertEnded(self):
        self.assertEqual((path_policy.session_grants(), self.ctl.granted_folders), ([], []))
        with self.assertRaises(chat.ToolError):
            self.allowed()

    def prompt_texts(self, t, text):
        self.assertTrue(self.ctl.send(text))
        msg = t.last()
        t.reply({"id": msg["id"], "result": {"stopReason": "end_turn"}})
        return [block["text"] for block in msg["params"]["prompt"]]

    def told(self, *folders):
        return ("The user gave this chat access to these folders; the maxfcagent tools may now read and write in "
                "them until the chat ends:\n" + "\n".join(
                    "- " + json.dumps(folder, ensure_ascii=False) for folder in folders))

    def test_without_a_live_session_nothing_is_granted(self):
        self.assertFalse(self.ctl.grant_folder(self.folder))
        self.ctl.start()  # the agent has not made its session yet
        before = list(self.ctl.transcript)
        self.assertFalse(self.ctl.grant_folder(self.folder))
        self.assertEqual((self.ctl.transcript, path_policy.session_grants()), (before, []))

    def test_a_grant_works_at_once_and_is_shown(self):
        self.ready()
        with self.assertRaises(chat.ToolError):
            self.allowed()
        self.view.events.clear()
        self.assertTrue(self.ctl.grant_folder(self.folder))
        self.allowed()
        self.assertEqual(self.ctl.granted_folders, [self.folder])
        self.assertEqual(self.texts("info")[-1], self.GIVEN % self.folder)
        self.assertIn("state", self.view.events)
        self.assertEqual(self.saved, [], "nothing goes to the preferences")

    def test_a_refused_grant_says_why_and_the_agent_is_not_told(self):
        t = self.ready()
        self.read_only = self.folder
        self.assertFalse(self.ctl.grant_folder(self.folder))
        self.assertIn("%s was not given to this chat: it is in the folder %s, which is marked read-only."
                      % (self.folder, self.folder), self.texts("info")[-1])
        self.assertFalse(self.ctl.grant_folder(self.cwd))
        self.assertEqual(self.texts("info")[-1], "%s was not given to this chat: MaxFCAgent's tools may already "
                                                 "write there." % self.cwd)
        self.assertEqual(self.prompt_texts(t, "hola"), ["hola"])
        self.assertEnded()

    def test_the_line_says_when_the_agents_own_tools_cannot_write_there(self):
        antigravity = {"id": "antigravity", "name": "Antigravity", "argv": ["/usr/bin/agy", "acp"]}
        for provider, noted in ((CLAUDE, False), (CODEX, False), (GEMINI, True), (antigravity, True), (CUSTOM, True)):
            for sandboxed in (True, False):
                with self.subTest(provider=provider["id"], sandboxed=sandboxed):
                    self.make([provider], sandboxed)
                    self.ready()
                    self.ctl.grant_folder(self.folder)
                    self.assertEqual(self.texts("info")[-1], self.GIVEN % self.folder
                                     + (self.OWN_TOOLS if noted and sandboxed else ""))

    def test_the_next_prompt_tells_the_agent_once(self):
        t = self.ready()
        self.ctl.grant_folder(self.folder)
        self.ctl.grant_folder(self.other)
        self.assertEqual(self.prompt_texts(t, "hola"), [self.told(self.folder, self.other), "hola"])
        self.assertEqual(self.prompt_texts(t, "otra"), ["otra"])
        self.assertEqual(self.texts("user"), ["hola", "otra"], "the transcript shows only the user's text")

    def test_it_follows_the_context_of_an_agent_without_a_system_prompt(self):
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1}})
        t.reply({"id": t.last()["id"], "result": {"sessionId": "sess_1"}})
        self.ctl.grant_folder(self.folder)
        self.assertEqual(self.prompt_texts(t, "hola"), [chat.AGENT_CONTEXT, self.told(self.folder), "hola"])

    def test_a_prompt_that_was_not_sent_leaves_it_for_the_next_one(self):
        t = self.ready()
        self.ctl.grant_folder(self.folder)
        with mock.patch.object(self.ctl._client, "prompt", side_effect=chat.AcpError("not written")):
            self.assertFalse(self.ctl.send("hola"))
        self.assertEqual(self.prompt_texts(t, "hola"), [self.told(self.folder), "hola"])

    def test_every_way_a_session_ends_clears_the_grants(self):
        def missing():
            raise ChatError("Cannot find the agent")

        def failed_start():
            self.ctl._session_cwd = missing
            self.ctl.start()

        def failed_shutdown():
            self.transport.terminate = mock.Mock(side_effect=RuntimeError("kill failed"))
            with self.assertRaises(RuntimeError):
                self.ctl.close()

        for name, end in (("New chat", lambda: self.ctl.start()), ("provider", lambda: self.ctl.set_provider("codex")),
                          ("close", lambda: self.ctl.close()), ("exit", lambda: self.transport.on_exit("crashed")),
                          ("failed start", failed_start), ("failed shutdown", failed_shutdown)):
            with self.subTest(name):
                self.make([CLAUDE, CODEX])
                self.ready()
                self.assertTrue(self.ctl.grant_folder(self.folder))
                self.allowed()
                end()
                self.assertEnded()

    def test_the_agent_is_told_only_of_folders_it_can_still_write(self):
        """Verification F4: one folder is gone and the other marked read-only before the next message."""
        t = self.ready()
        self.assertTrue(self.ctl.grant_folder(self.folder))
        self.assertTrue(self.ctl.grant_folder(self.other))
        os.rmdir(self.other)
        self.read_only = self.folder
        self.assertEqual(self.prompt_texts(t, "hola"), ["hola"])

    def test_a_grant_taken_back_is_refused_and_the_agent_is_not_told_of_it(self):
        transport = self.ready()
        self.ctl.grant_folder(self.folder)
        self.ctl.folder_removed(self.folder)
        self.assertEqual(self.ctl.granted_folders, [])
        with self.assertRaises(chat.ToolError):
            self.allowed()
        self.assertEqual(self.texts("info")[-1],
                         "%s was removed from the folders of MaxFCAgent's tools." % self.folder)
        self.assertEqual(self.prompt_texts(transport, "hola"), ["hola"])

    def test_removing_a_folder_of_the_settings_says_when_the_agent_keeps_its_access(self):
        """Its running sandbox could write there from the start; in a folder given to the chat it never could."""
        kept = " The agent's own tools keep the access they had until the next New chat: the running sandbox stays " \
               "as it started."
        for provider, sandboxed, granted, said in ((GEMINI, True, False, True), (GEMINI, True, True, False),
                                                   (GEMINI, False, False, False), (CLAUDE, True, False, False)):
            with self.subTest(provider=provider["id"], sandboxed=sandboxed, granted=granted):
                self.ready()
                self.ctl.provider, self.ctl._sandboxed = provider["id"], sandboxed
                if granted:
                    self.ctl.grant_folder(self.folder)
                self.ctl.folder_removed(self.folder)
                self.assertEqual(self.texts("info")[-1], "%s was removed from the folders of MaxFCAgent's tools.%s"
                                 % (self.folder, kept if said else ""))

    def test_the_next_session_is_not_told_of_an_ended_grant(self):
        self.ready()
        self.ctl.grant_folder(self.folder)
        self.assertEqual(self.prompt_texts(self.ready(), "hola"), ["hola"])


class SessionFolderStartTests(Base):
    """S4a in the controller: the document's folder when saved, else a new session folder per start."""

    def setUp(self):
        super().setUp()
        self.home = tempfile.mkdtemp(prefix="maxfcagent-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.folders = []
        self.document_folder = None
        times = iter([clock(2026, 12, 20, 9, 5, 7), clock(2026, 12, 20, 9, 6, 0)])

        def new_folder():
            folder = chat.new_session_folder(self.home, next(times))
            self.folders.append(folder)
            return folder

        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=lambda: list(AGENT_ARGV),
            session_cwd=lambda: self.document_folder, selection=list, turns=self.turns, capture=no_capture,
            new_session_folder=new_folder)

    def test_no_saved_document_starts_in_a_new_folder_and_new_chat_makes_another(self):
        self.ctl.start()
        first = os.path.join(self.home, "MaxFCAgent", "2026-12-20_09-05-07")
        self.assertEqual(self.transport.started, ("/usr/bin/agent", ["--acp"], first))
        self.assertEqual(self.ctl.session_folder, first)
        self.assertEqual(self.texts("info"), ["Starting the agent: /usr/bin/agent --acp (in %s)" % first])
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1}})
        self.assertEqual(t.last()["params"]["cwd"], first)
        self.ctl.start()
        second = os.path.join(self.home, "MaxFCAgent", "2026-12-20_09-06-00")
        self.assertEqual((self.transport.started[2], self.ctl.session_folder), (second, second))
        self.assertEqual(self.folders, [first, second])

    def test_a_saved_document_uses_its_folder_and_creates_none(self):
        self.document_folder = CWD
        self.ctl.start()
        self.assertEqual(self.transport.started[2], CWD)
        self.assertIsNone(self.ctl.session_folder)
        self.assertEqual(self.folders, [])

    def test_no_folder_is_created_when_no_agent_resolves(self):
        def missing():
            raise ChatError("Cannot find the agent")

        self.ctl._agent_command = missing
        self.ctl.start()
        self.assertEqual((self.folders, FakeTransport.instances), ([], []))
        self.assertIsNone(self.ctl.session_folder)

    def test_a_folder_that_cannot_be_created_is_shown_and_nothing_starts(self):
        def refuse():
            raise PermissionError(13, "Permission denied")

        self.ctl._new_session_folder = refuse
        self.ctl.start()
        self.assertEqual(FakeTransport.instances, [])
        self.assertEqual(self.texts("error"), ["Cannot start the chat: PermissionError: [Errno 13] Permission denied"])

    def refusing_sandbox(self, argv, cwd, bridge_file, provider_id):
        self.sandbox_cwds.append(cwd)
        raise ChatError("Install bubblewrap.")

    def test_a_refused_sandbox_leaves_no_new_session_folder_behind(self):
        self.sandbox_cwds = []
        self.ctl._sandbox = self.refusing_sandbox
        self.ctl.start()
        made = os.path.join(self.home, "MaxFCAgent", "2026-12-20_09-05-07")
        self.assertEqual((self.sandbox_cwds, self.folders), ([made], [made]))
        self.assertEqual(os.listdir(os.path.join(self.home, "MaxFCAgent")), [])
        self.assertIsNone(self.ctl.session_folder)
        self.assertEqual((self.texts("error"), FakeTransport.instances), (["Install bubblewrap."], []))

    def test_a_refused_sandbox_keeps_the_saved_documents_folder(self):
        self.sandbox_cwds = []
        self.document_folder = tempfile.mkdtemp(prefix="maxfcagent-doc-")
        self.addCleanup(shutil.rmtree, self.document_folder, True)
        self.ctl._sandbox = self.refusing_sandbox
        self.ctl.start()
        self.assertEqual(self.sandbox_cwds, [self.document_folder])
        self.assertTrue(os.path.isdir(self.document_folder), "an empty document folder is the user's: kept")
        self.assertEqual(self.folders, [])


class AgentEnvironmentStartTests(Base):
    """S4b: the agent process gets only the allowlisted environment of its provider."""

    ENVIRON = {"PATH": "/usr/bin", "HOME": "/home/u", "ANTHROPIC_API_KEY": "a", "OPENAI_API_KEY": "o",
               "GITHUB_TOKEN": "gh", "PYTHONHOME": "/tmp/.mount/usr"}  # nosec B105 B108

    def start_with(self, offered):
        providers = FakeProviders(offered) if offered is not None else None
        ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=lambda: list(AGENT_ARGV),
            session_cwd=lambda: CWD, selection=list, turns=self.turns, capture=no_capture, providers=providers)
        with mock.patch.dict(os.environ, self.ENVIRON, clear=True):
            ctl.start()
        return self.transport.env

    def test_the_provider_decides_which_variables_pass(self):
        base = {"PATH": "/usr/bin", "HOME": "/home/u"}
        self.assertEqual(self.start_with([CLAUDE]), dict(base, ANTHROPIC_API_KEY="a"))
        self.assertEqual(self.start_with([CODEX]), dict(
            base, OPENAI_API_KEY="o", INITIAL_AGENT_MODE="read-only", CODEX_CONFIG='{"features": {"apps": false}}'))
        self.assertEqual(self.start_with([CUSTOM]), dict(base, ANTHROPIC_API_KEY="a", OPENAI_API_KEY="o"))
        self.assertEqual(self.start_with(None), dict(base, ANTHROPIC_API_KEY="a", OPENAI_API_KEY="o"),
                         "the agent command without providers gets every provider's variables")


class SessionMetaTests(Base):
    """S2: the provider's session/new _meta restricts the agent's own tools (Claude); others send none."""

    def session_new(self, offered):
        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=lambda: list(AGENT_ARGV),
            session_cwd=lambda: CWD, selection=list, turns=self.turns, capture=no_capture,
            providers=FakeProviders(offered) if offered is not None else None)
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1}})
        new = t.last()
        self.assertEqual(new["method"], "session/new")
        return new["params"]

    def test_claude_gets_its_tool_list_and_no_setting_sources(self):
        self.assertEqual(self.session_new([CLAUDE])["_meta"], {"claudeCode": {"options": {
            "tools": ["Read", "Glob", "Grep", "WebSearch", "WebFetch"], "settingSources": [],
            "allowDangerouslySkipPermissions": False, "strictMcpConfig": True,
            "settings": {"disableClaudeAiConnectors": True},
            "allowedTools": ["mcp__maxfcagent"]}}})

    def test_other_providers_and_the_agent_command_send_no_meta(self):
        for offered in ([CODEX], [CUSTOM], None):
            with self.subTest(offered):
                self.assertNotIn("_meta", self.session_new(offered))


class SandboxStartTests(Base):
    """S1: the sandbox decision wraps the agent's argv, adds its line, or stops the start with its error."""

    def setUp(self):
        super().setUp()
        self.calls = []

    def with_sandbox(self, decide):
        def sandbox(argv, cwd, bridge_file, provider_id):
            self.calls.append((argv, cwd, bridge_file, provider_id))
            return decide(argv)

        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=lambda: list(AGENT_ARGV),
            session_cwd=lambda: CWD, selection=list, turns=self.turns, capture=no_capture,
            providers=FakeProviders([CLAUDE]), sandbox=sandbox)

    def test_a_sandboxed_agent_runs_inside_bwrap_with_one_info_line(self):
        self.with_sandbox(lambda argv: (["/usr/bin/bwrap", "--ro-bind", "/", "/", "--", *argv], "In a sandbox.", None))
        self.ctl.start()
        self.assertEqual(self.calls, [(["/usr/bin/claude-agent-acp"], CWD, BRIDGE_FILE, "claude")])
        self.assertEqual(self.transport.started,
                         ("/usr/bin/bwrap", ["--ro-bind", "/", "/", "--", "/usr/bin/claude-agent-acp"], CWD))
        self.assertEqual(self.texts("info"), ["Starting the agent: /usr/bin/claude-agent-acp (in %s)" % CWD,
                                              "In a sandbox."])
        self.assertEqual(self.transport.last()["method"], "initialize")

    def test_no_line_when_the_decision_has_none(self):
        self.with_sandbox(lambda argv: (argv, None, None))
        self.ctl.start()
        self.assertEqual(self.transport.started, ("/usr/bin/claude-agent-acp", [], CWD))
        self.assertEqual(self.texts("info"), ["Starting the agent: /usr/bin/claude-agent-acp (in %s)" % CWD])

    def test_a_refused_sandbox_shows_its_error_and_nothing_starts(self):
        def refuse(argv):
            raise ChatError("Install bubblewrap.")

        self.with_sandbox(refuse)
        self.ctl.start()
        self.assertEqual(FakeTransport.instances, [])
        self.assertEqual((self.texts("error"), self.texts("info")), (["Install bubblewrap."], []))
        self.assertFalse(self.ctl.running)

    def with_stops(self):
        """A sandbox decision whose every start hands back a stop (Antigravity's keyring proxy) that records, when
        called, how many times its agent's transport was terminated by then."""
        self.stops = []

        def decide(argv):
            index = len(self.stops)
            self.stops.append([])
            return argv, "In a sandbox.", lambda: self.stops[index].append(FakeTransport.instances[index].terminated)

        self.with_sandbox(decide)

    def test_the_decisions_stop_runs_once_after_its_agent_is_terminated_when_the_agent_is_dropped(self):
        """S2 (odd/tasks/antigravity-keyring.md): what the sandbox started for an agent ends with it: New chat, the
        agent's exit, closing the dock."""
        self.with_stops()
        self.ctl.start()
        self.assertEqual(self.stops, [[]], "runs while the agent does")
        self.ctl.start()  # New chat
        self.assertEqual(self.stops, [[1], []])
        self.transport.on_exit("exited with code 1")
        self.assertEqual(self.stops, [[1], [1]])
        self.ctl.start()
        self.ctl.close()
        self.ctl.close()
        self.assertEqual(self.stops, [[1], [1], [1]])

    def test_a_provider_change_runs_the_stop(self):
        self.with_stops()
        self.ctl._provider_source = FakeProviders([CLAUDE, CODEX])
        self.ctl.start()
        self.assertTrue(self.ctl.set_provider("codex"))
        self.assertEqual(self.stops, [[1], []])

    def test_a_refused_start_after_a_stopped_session_runs_no_stop_again(self):
        self.with_stops()
        self.ctl.start()

        def refuse(argv, cwd, bridge_file, provider_id):
            raise ChatError("Install bubblewrap.")

        self.ctl._sandbox = refuse
        self.ctl.start()
        self.ctl.close()
        self.assertEqual(self.stops, [[1]])

    def test_an_agent_launch_that_fails_after_the_decision_runs_its_stop_once(self):
        """R3-003: the decision started its proxy, then the agent did not: the transport's start raised, the agent
        exited at once, or initialize could not be written. The stop still runs, once."""
        def raising(transport, *args):
            raise RuntimeError("cannot start")

        def exiting(transport, *args):
            transport.on_exit("failed to start")

        def unwritable(transport, *args):
            transport.write_error = OSError("broken pipe")

        for name, start in (("raising", raising), ("exiting", exiting), ("unwritable", unwritable)):
            with self.subTest(name), mock.patch.object(FakeTransport, "start", start):
                FakeTransport.instances.clear()
                self.with_stops()
                with contextlib.suppress(RuntimeError):
                    self.ctl.start()
                self.ctl.close()
                self.ctl.close()
                self.assertEqual(self.stops, [[1]])


class PopenTransport:
    """A stdlib transport: the agent as a subprocess, its output delivered on the test thread by pump()."""

    def __init__(self, on_stdout, on_stderr, on_exit):
        self.on_stdout, self.on_stderr, self.on_exit = on_stdout, on_stderr, on_exit
        self.events = queue.Queue()
        self.proc = None
        self.readers = []

    def start(self, program, args, cwd, env):
        self.proc = subprocess.Popen([program, *args], cwd=cwd, env=env, stdin=subprocess.PIPE,  # nosec B603
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.readers = [threading.Thread(target=self._read, args=(self.proc.stdout, "out"), daemon=True),
                        threading.Thread(target=self._read, args=(self.proc.stderr, "err"), daemon=True)]
        for reader in self.readers:
            reader.start()

    def _read(self, stream, kind):
        fd = stream.fileno()
        while True:
            chunk = os.read(fd, 41)
            if not chunk:
                break
            self.events.put((kind, chunk))
        if kind == "out":
            self.events.put(("exit", None))

    def write(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def terminate(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(10)

    def pump(self, until, timeout=20):
        while not until():
            try:
                kind, chunk = self.events.get(timeout=timeout)
            except queue.Empty:
                raise AssertionError("fake agent went quiet") from None
            if kind == "out":
                self.on_stdout(chunk)
            elif kind == "err":
                self.on_stderr(chunk)
            else:
                self.on_exit("agent exited with code %s" % self.proc.wait(10))
                return

    def close(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)
        for reader in self.readers:
            reader.join(5)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            stream.close()


class EndToEndTests(unittest.TestCase):
    """The controller against tests/host/fake_acp_agent.py as a real process."""

    def start(self, *agent_args, bridge_file=BRIDGE_FILE):
        self.view = RecordingView()
        self.turns = FakeTurns()
        self.transports = []

        def make(*callbacks):
            transport = PopenTransport(*callbacks)
            self.transports.append(transport)
            self.addCleanup(transport.close)
            return transport

        self.ctl = ChatController(
            self.view, make, start_bridge=lambda: types.SimpleNamespace(bridge_file=bridge_file),
            agent_command=lambda: [sys.executable, FAKE_AGENT, *agent_args], session_cwd=lambda: REPO,
            selection=lambda: [picked("Unnamed", "Pad", "Pad", ["Face6"])], turns=self.turns, capture=no_capture)
        self.ctl.start()
        self.agent = self.transports[-1]
        self.agent.pump(lambda: self.ctl.can_send)

    def agent_text(self):
        return [e["text"] for e in self.ctl.transcript if e["kind"] == "agent"]

    def test_full_turn_with_selection_permission_click_and_end_turn(self):
        self.start()
        self.ctl.send("hola")
        self.agent.pump(lambda: self.ctl.permissions)
        [request_id] = self.ctl.permissions
        self.assertEqual([o["optionId"] for o in self.ctl.permissions[request_id]["options"]],
                         ["allow-once", "reject-once"])
        self.ctl.choose_permission(request_id, "allow-once")
        self.agent.pump(lambda: not self.ctl.can_stop)
        self.assertEqual(self.turns.calls, ["begin", "end"])
        echo = self.agent_text()[0]
        self.assertTrue(echo.startswith("echo: %s hola " % chat.AGENT_CONTEXT), echo)
        self.assertIn('object "Pad" (label "Pad"), subelements: Face6', echo, "the selection block reached the agent")
        self.assertIn("mcp: maxfcagent ok", "".join(self.agent_text()))
        tool = [e for e in self.ctl.transcript if e["kind"] == "tool"]
        self.assertEqual([(e["title"], e["status"]) for e in tool], [("Pad the sketch", "completed")])
        self.assertEqual([e for e in self.ctl.transcript if e["kind"] == "error"], [])
        self.assertTrue(self.ctl.can_undo)

    def finish_turn(self, text):
        self.ctl.send(text)
        self.agent.pump(lambda: self.ctl.permissions)
        [request_id] = self.ctl.permissions
        self.ctl.choose_permission(request_id, "allow-once")
        self.agent.pump(lambda: not self.ctl.can_stop)
        self.assertEqual([e for e in self.ctl.transcript if e["kind"] == "error"], [])
        return "".join(self.agent_text())

    def test_system_prompt_reaches_an_agent_that_advertises_it(self):
        self.start("--system-prompt")
        said = self.finish_turn("hola")
        self.assertIn("system prompt: %s\necho: hola " % chat.AGENT_CONTEXT, said)
        self.assertEqual(said.count(chat.AGENT_CONTEXT), 1, "not repeated in the prompt")

    def test_context_leads_the_first_prompt_of_an_agent_without_system_prompt(self):
        # The fake agent rejects session/new with a systemPrompt it did not advertise.
        self.start()
        said = self.finish_turn("hola")
        self.assertIn("echo: %s hola " % chat.AGENT_CONTEXT, said)
        self.assertNotIn("system prompt:", said)

    def test_stop_during_permission_ends_the_turn_cancelled(self):
        self.start()
        self.ctl.send("hola")
        self.agent.pump(lambda: self.ctl.permissions)
        self.ctl.stop()
        self.assertEqual(self.ctl.permissions, {})
        self.agent.pump(lambda: not self.ctl.can_stop)
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertIn("Turn ended: cancelled", [e["text"] for e in self.ctl.transcript if e["kind"] == "info"])

    def test_agent_exit_mid_turn_ends_the_turn(self):
        self.start("--exit-on-prompt")
        self.ctl.send("hola")
        self.agent.pump(lambda: not self.ctl.can_stop)
        self.assertEqual(self.turns.calls, ["begin", "end"])
        errors = [e["text"] for e in self.ctl.transcript if e["kind"] == "error"]
        self.assertEqual(errors[0], "agent exited with code 3")

    def test_model_and_effort_round_trip_and_survive_new_chat(self):
        self.start("--config-options")
        self.assertEqual(self.ctl.config_option("model")["currentValue"], "default")
        effort = self.ctl.config_option("thought_level")
        self.assertEqual([o["value"] for o in effort["options"]], ["low", "medium", "high"])
        self.assertTrue(self.ctl.set_config("effort", "high"))
        self.agent.pump(lambda: self.ctl.config_option("thought_level")["currentValue"] == "high")
        self.ctl.start()  # New chat: a fresh fake agent at its defaults
        self.agent = self.transports[-1]
        self.agent.pump(lambda: (self.ctl.config_option("thought_level") or {}).get("currentValue") == "high")
        self.assertEqual([e for e in self.ctl.transcript if e["kind"] == "error"], [])

    def test_http_mcp_round_trip_from_the_agent_to_the_bridge(self):
        # The fake agent advertises mcpCapabilities.http and calls inspect_document over the HTTP entry it gets.
        tmp = tempfile.mkdtemp(prefix="maxfcagent-e2e-")
        self.addCleanup(shutil.rmtree, tmp, True)
        bridge = FakeBridge(os.path.join(tmp, "bridge.json")).start()
        self.addCleanup(bridge.stop)
        record = os.path.join(tmp, "servers.json")
        self.start("--mcp-http", "--record", record, bridge_file=bridge.bridge_file)
        self.addCleanup(self.ctl.close)
        said = self.finish_turn("hola")
        self.assertIn("mcp: maxfcagent ok over http: " + json.dumps(DEFAULT_RESULTS["inspect"]), said)
        self.assertEqual([r["method"] for r in bridge.requests], ["inspect"])
        with open(record, encoding="utf-8") as fh:
            [server] = json.load(fh)
        self.assertEqual(server["type"], "http")
        self.assertEqual(self.ctl.mcp_transport, "http")
        secret = server["headers"][0]["value"][len("Bearer "):]
        self.assertNotIn(secret, json.dumps(self.ctl.transcript))
        port = self.ctl._mcp_http.port
        self.ctl.close()
        self.assertTrue(refused(port))

    def test_agent_without_http_capability_still_gets_stdio(self):
        tmp = tempfile.mkdtemp(prefix="maxfcagent-e2e-")
        self.addCleanup(shutil.rmtree, tmp, True)
        record = os.path.join(tmp, "servers.json")
        self.start("--record", record)
        self.assertIn("mcp: maxfcagent ok", self.finish_turn("hola"))
        with open(record, encoding="utf-8") as fh:
            [server] = json.load(fh)
        self.assertEqual(set(server), {"name", "command", "args", "env"})
        self.assertEqual(self.ctl.mcp_transport, "stdio")

    def test_close_terminates_the_agent_process(self):
        self.start()
        self.ctl.close()
        self.assertIsNotNone(self.agent.proc.poll(), "the agent process is gone")


if __name__ == "__main__":
    unittest.main()
