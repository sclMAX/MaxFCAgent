"""S3 ACP v1 client core (freecad/maxfcagent/acp): host python, no FreeCAD, no Qt."""

# Audited: runs this repository's MCP server and fake agent, no shell; the /tmp paths are only text in messages, never
# opened (added nosec B108 B404 B603)
import json
import os
import queue
import subprocess  # nosec B404
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
FAKE_AGENT = os.path.join(HERE, "fake_acp_agent.py")
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.acp import (  # noqa: E402
    PROTOCOL_VERSION,
    AcpClient,
    AcpError,
    AcpListener,
    maxfcagent_mcp_server,
)
from freecad.maxfcagent.acp.client import maxfcagent_mcp_http_server  # noqa: E402

CWD = "/home/user/project"
OPTIONS = [
    {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
    {"optionId": "allow-always", "name": "Always allow", "kind": "allow_always"},
    {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"},
]


def line(obj):
    return json.dumps(obj).encode("utf-8") + b"\n"


class Recorder(AcpListener):
    """Listener that records every callback as a tuple."""

    def __init__(self):
        self.events = []

    def on_initialized(self, result):
        self.events.append(("initialized", result))

    def on_version_mismatch(self, version):
        self.events.append(("version_mismatch", version))

    def on_session_created(self, session_id):
        self.events.append(("session", session_id))

    def on_config_options(self, options):
        self.events.append(("config", options))

    def on_session_update(self, session_id, update):
        self.events.append(("update", session_id, update))

    def on_permission_request(self, request_id, params):
        self.events.append(("permission", request_id, params))

    def on_permission_cancelled(self, request_id):
        self.events.append(("permission_cancelled", request_id))

    def on_prompt_finished(self, stop_reason):
        self.events.append(("finished", stop_reason))

    def on_error(self, message, method=None):
        self.events.append(("error", message, method))

    def kinds(self):
        return [e[0] for e in self.events]

    def errors(self):
        return [e for e in self.events if e[0] == "error"]


class Wire:
    """The write callback: records every outgoing chunk."""

    def __init__(self):
        self.sent = []

    def __call__(self, data):
        self.sent.append(data)

    def messages(self):
        return [json.loads(chunk.decode("utf-8")) for chunk in self.sent]

    def last(self):
        return self.messages()[-1]


class Base(unittest.TestCase):
    def setUp(self):
        self.wire = Wire()
        self.listener = Recorder()
        self.client = AcpClient(self.wire, self.listener)

    def initialized(self):
        self.client.initialize()
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"],
                               "result": {"protocolVersion": 1, "agentCapabilities": {}}}))
        return self.client

    def ready(self, session_id="sess_1"):
        self.initialized()
        self.client.new_session(CWD, [])
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {"sessionId": session_id}}))
        self.listener.events.clear()
        self.wire.sent.clear()
        return self.client

    def permission_request(self, request_id, session_id="sess_1", options=OPTIONS):
        return line({"jsonrpc": "2.0", "id": request_id, "method": "session/request_permission",
                     "params": {"sessionId": session_id, "toolCall": {"toolCallId": "call_1"}, "options": options}})


class InitializeTests(Base):
    def test_initialize_sends_v1_without_fs_or_terminal(self):
        self.client.initialize()
        self.assertEqual(len(self.wire.sent), 1)
        self.assertTrue(self.wire.sent[0].endswith(b"\n"))
        self.assertEqual(self.wire.sent[0].count(b"\n"), 1)
        msg = self.wire.last()
        self.assertEqual(msg["jsonrpc"], "2.0")
        self.assertEqual(msg["method"], "initialize")
        self.assertIsInstance(msg["id"], int)
        params = msg["params"]
        self.assertIs(type(params["protocolVersion"]), int)
        self.assertEqual(params["protocolVersion"], 1)
        self.assertEqual(PROTOCOL_VERSION, 1)
        caps = params["clientCapabilities"]
        self.assertEqual(caps["fs"], {"readTextFile": False, "writeTextFile": False})
        self.assertIs(caps["terminal"], False)
        self.assertEqual(params["clientInfo"]["name"], "maxfcagent")
        self.assertIsInstance(params["clientInfo"]["version"], str)

    def test_v1_reply_reports_initialized(self):
        self.initialized()
        self.assertEqual(self.listener.events,
                         [("initialized", {"protocolVersion": 1, "agentCapabilities": {}})])
        self.assertFalse(self.client.closed)

    def test_other_version_reports_mismatch_and_refuses_requests(self):
        self.client.initialize()
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {"protocolVersion": 2}}))
        self.assertEqual(self.listener.events, [("version_mismatch", 2)])
        self.assertTrue(self.client.closed)
        sent = len(self.wire.sent)
        with self.assertRaises(AcpError):
            self.client.new_session(CWD, [])
        with self.assertRaises(AcpError):
            self.client.initialize()
        self.assertEqual(len(self.wire.sent), sent)
        # Input after the mismatch is ignored.
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "s", "update": {"sessionUpdate": "agent_message_chunk"}}}))
        self.assertEqual(len(self.listener.events), 1)

    def test_missing_version_is_a_mismatch(self):
        self.client.initialize()
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {}}))
        self.assertEqual(self.listener.events, [("version_mismatch", None)])
        self.assertTrue(self.client.closed)

    def test_session_new_before_initialize_is_refused(self):
        with self.assertRaises(AcpError):
            self.client.new_session(CWD, [])
        self.assertEqual(self.wire.sent, [])


class SessionTests(Base):
    def test_new_session_sends_cwd_and_mcp_servers_and_stores_id(self):
        self.initialized()
        server = maxfcagent_mcp_server("/tmp/bridge.json", python="/usr/bin/python3",  # nosec B108
                                       script="/opt/mcp/m.py")
        self.client.new_session(CWD, [server])
        msg = self.wire.last()
        self.assertEqual(msg["method"], "session/new")
        self.assertEqual(msg["params"], {"cwd": CWD, "mcpServers": [server]})
        self.assertIsNone(self.client.session_id)
        self.client.feed(line({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sess_abc"}}))
        self.assertEqual(self.client.session_id, "sess_abc")
        self.assertEqual(self.listener.events[-1], ("session", "sess_abc"))

    def test_new_session_sends_a_given_system_prompt_in_append_mode(self):
        # S8, ACP v1 session-setup "System prompt": append mode with text content blocks.
        self.initialized()
        self.client.new_session(CWD, [], system_prompt="You run inside FreeCAD.")
        self.assertEqual(self.wire.last()["params"], {
            "cwd": CWD, "mcpServers": [],
            "systemPrompt": {"mode": "append", "content": [{"type": "text", "text": "You run inside FreeCAD."}]}})

    def test_new_session_without_a_system_prompt_sends_no_system_prompt_field(self):
        self.initialized()
        self.client.new_session(CWD, [], system_prompt=None)
        self.assertEqual(self.wire.last()["params"], {"cwd": CWD, "mcpServers": []})

    def test_new_session_sends_a_given_meta_as_meta(self):
        # S2: claude-agent-acp reads _meta.claudeCode.options on session/new.
        self.initialized()
        meta = {"claudeCode": {"options": {"tools": ["Read"], "settingSources": []}}}
        self.client.new_session(CWD, [], meta=meta)
        self.assertEqual(self.wire.last()["params"], {"cwd": CWD, "mcpServers": [], "_meta": meta})

    def test_new_session_without_meta_sends_no_meta_field(self):
        self.initialized()
        self.client.new_session(CWD, [], meta=None)
        self.assertNotIn("_meta", self.wire.last()["params"])

    def test_relative_cwd_is_rejected(self):
        self.initialized()
        sent = len(self.wire.sent)
        with self.assertRaises(ValueError):
            self.client.new_session("project", [])
        self.assertEqual(len(self.wire.sent), sent)

    def test_session_new_without_session_id_is_an_error(self):
        self.initialized()
        self.client.new_session(CWD, [])
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {}}))
        self.assertIsNone(self.client.session_id)
        self.assertEqual(self.listener.kinds()[-1], "error")
        self.assertEqual(self.listener.events[-1][2], "session/new")


MODEL = {"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "default",
         "options": [{"value": "default", "name": "Default"}, {"value": "opus", "name": "Opus"}]}
EFFORT = {"id": "effort", "name": "Effort", "category": "thought_level", "type": "select", "currentValue": "low",
          "options": [{"group": "g", "name": "G", "options": [{"value": "low", "name": "Low"}]}]}


class ConfigOptionTests(Base):
    """ACP v1 session config options (https://agentclientprotocol.com/protocol/session-config-options)."""

    def config_events(self):
        return [e for e in self.listener.events if e[0] == "config"]

    def test_session_new_config_options_reach_the_listener_before_the_session(self):
        self.initialized()
        self.client.new_session(CWD, [])
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"],
                               "result": {"sessionId": "sess_1", "configOptions": [MODEL, EFFORT]}}))
        self.assertEqual(self.listener.events[1:], [("config", [MODEL, EFFORT]), ("session", "sess_1")])
        self.assertEqual(self.client.session_id, "sess_1")

    def test_session_new_without_or_with_malformed_config_options_reports_none(self):
        for result in ({"sessionId": "sess_1"}, {"sessionId": "sess_1", "configOptions": "model"},
                       {"sessionId": "sess_1", "configOptions": None}):
            with self.subTest(result=result):
                self.setUp()
                self.initialized()
                self.client.new_session(CWD, [])
                self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": result}))
                self.assertEqual(self.listener.kinds(), ["initialized", "session"])

    def test_options_that_are_not_objects_are_dropped(self):
        self.initialized()
        self.client.new_session(CWD, [])
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"],
                               "result": {"sessionId": "sess_1", "configOptions": [MODEL, "x", 3, None]}}))
        self.assertEqual(self.config_events(), [("config", [MODEL])])

    def test_set_config_option_sends_the_request_and_delivers_the_complete_list(self):
        self.ready()
        self.client.set_config_option("model", "opus")
        msg = self.wire.last()
        self.assertEqual(msg["method"], "session/set_config_option")
        self.assertEqual(msg["params"], {"sessionId": "sess_1", "configId": "model", "value": "opus"})
        self.assertEqual(self.listener.events, [])
        updated = dict(MODEL, currentValue="opus")
        self.client.feed(line({"jsonrpc": "2.0", "id": msg["id"], "result": {"configOptions": [updated, EFFORT]}}))
        self.assertEqual(self.listener.events, [("config", [updated, EFFORT])])

    def test_set_config_option_without_session_is_refused(self):
        self.initialized()
        sent = len(self.wire.sent)
        with self.assertRaises(AcpError):
            self.client.set_config_option("model", "opus")
        self.assertEqual(len(self.wire.sent), sent)

    def test_set_config_option_error_is_reported_with_its_method(self):
        self.ready()
        self.client.set_config_option("model", "gpt")
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"],
                               "error": {"code": -32602, "message": "value not offered"}}))
        self.assertEqual(self.listener.events, [
            ("error", "session/set_config_option failed: value not offered (-32602)", "session/set_config_option")])

    def test_set_config_option_result_without_a_list_reports_nothing(self):
        self.ready()
        self.client.set_config_option("model", "opus")
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {}}))
        self.assertEqual(self.listener.events, [])

    def test_config_option_update_of_this_session_reaches_the_listener_only_as_config(self):
        self.ready()
        update = {"sessionUpdate": "config_option_update", "configOptions": [EFFORT]}
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "sess_1", "update": update}}))
        self.assertEqual(self.listener.events, [("config", [EFFORT])])
        self.assertEqual(self.wire.sent, [])

    def test_config_option_update_of_another_session_is_ignored(self):
        # claude-agent-acp sends a subagent's model as a config_option_update of the child session.
        self.ready()
        update = {"sessionUpdate": "config_option_update", "configOptions": [MODEL]}
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "sess_child", "update": update}}))
        self.assertEqual(self.listener.events, [])

    def test_default_listener_ignores_config_options(self):
        client = AcpClient(self.wire, AcpListener())
        client.initialize()
        client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {"protocolVersion": 1}}))
        client.new_session(CWD, [])
        client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"],
                          "result": {"sessionId": "sess_1", "configOptions": [MODEL]}}))
        self.assertEqual(client.session_id, "sess_1")
        self.assertFalse(client.closed)


class PromptTests(Base):
    def test_prompt_sends_text_and_extra_blocks_and_reports_stop_reason(self):
        self.ready()
        extra = {"type": "resource", "resource": {"uri": "freecad://selection", "text": "Pad.Face6"}}
        self.client.prompt("make it bigger", [extra])
        msg = self.wire.last()
        self.assertEqual(msg["method"], "session/prompt")
        self.assertEqual(msg["params"], {"sessionId": "sess_1",
                                         "prompt": [{"type": "text", "text": "make it bigger"}, extra]})
        self.assertEqual(self.listener.events, [])
        self.client.feed(line({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn"}}))
        self.assertEqual(self.listener.events, [("finished", "end_turn")])

    def test_leading_blocks_go_before_the_text_and_extra_blocks_after(self):
        self.ready()
        lead = {"type": "text", "text": "context"}
        extra = {"type": "text", "text": "selection"}
        self.client.prompt("hola", [extra], leading_blocks=[lead])
        self.assertEqual(self.wire.last()["params"]["prompt"], [lead, {"type": "text", "text": "hola"}, extra])

    def test_prompt_with_text_only(self):
        self.ready()
        self.client.prompt("hola")
        self.assertEqual(self.wire.last()["params"]["prompt"], [{"type": "text", "text": "hola"}])

    def test_prompt_without_session_is_refused(self):
        self.initialized()
        sent = len(self.wire.sent)
        with self.assertRaises(AcpError):
            self.client.prompt("hola")
        self.assertEqual(len(self.wire.sent), sent)

    def test_error_response_fails_the_prompt(self):
        self.ready()
        self.client.prompt("hola")
        prompt_id = self.wire.last()["id"]
        self.client.feed(line({"jsonrpc": "2.0", "id": prompt_id,
                               "error": {"code": -32603, "message": "model overloaded"}}))
        [error] = self.listener.errors()
        self.assertIn("model overloaded", error[1])
        self.assertIn("-32603", error[1])
        self.assertEqual(error[2], "session/prompt")
        self.assertNotIn("finished", self.listener.kinds())
        # The request is no longer pending: a late answer to it is reported, not delivered.
        self.client.feed(line({"jsonrpc": "2.0", "id": prompt_id, "result": {"stopReason": "end_turn"}}))
        self.assertNotIn("finished", self.listener.kinds())
        self.assertEqual(len(self.listener.errors()), 2)

    def test_prompt_reply_without_stop_reason_is_an_error(self):
        self.ready()
        self.client.prompt("hola")
        self.client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {}}))
        self.assertEqual(self.listener.kinds(), ["error"])
        self.assertEqual(self.listener.events[0][2], "session/prompt")


class UpdateTests(Base):
    def test_session_updates_are_forwarded_including_unknown_kinds(self):
        self.ready()
        updates = [
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Hi"}},
            {"sessionUpdate": "tool_call", "toolCallId": "call_1", "title": "Pad", "kind": "edit", "status": "pending"},
            {"sessionUpdate": "tool_call_update", "toolCallId": "call_1", "status": "completed"},
            {"sessionUpdate": "some_future_kind", "payload": [1, 2]},
        ]
        self.client.feed(b"".join(line({"jsonrpc": "2.0", "method": "session/update",
                                         "params": {"sessionId": "sess_1", "update": u}}) for u in updates))
        self.assertEqual(self.listener.events, [("update", "sess_1", u) for u in updates])
        self.assertEqual(self.wire.sent, [])  # notifications get no reply

    def test_malformed_session_update_is_an_error(self):
        self.ready()
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sess_1"}}))
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update", "params": "x"}))
        self.assertEqual(self.listener.kinds(), ["error", "error"])
        self.assertEqual(self.wire.sent, [])


class PermissionTests(Base):
    def test_permission_request_is_forwarded_and_answered_later(self):
        self.ready()
        self.client.feed(self.permission_request(5))
        [event] = self.listener.events
        self.assertEqual(event[0], "permission")
        self.assertEqual(event[1], 5)
        self.assertEqual(event[2]["options"], OPTIONS)
        self.assertEqual(event[2]["toolCall"], {"toolCallId": "call_1"})
        self.assertEqual(self.wire.sent, [])  # nothing until the user chooses
        self.assertEqual(list(self.client.pending_permissions), [5])
        self.assertTrue(self.client.respond_permission(5, "allow-once"))
        self.assertEqual(self.wire.messages(), [{"jsonrpc": "2.0", "id": 5,
                                                 "result": {"outcome": {"outcome": "selected",
                                                                        "optionId": "allow-once"}}}])
        self.assertEqual(list(self.client.pending_permissions), [])
        self.assertFalse(self.client.respond_permission(5, "allow-once"))
        self.assertEqual(len(self.wire.sent), 1)

    def test_string_request_ids_round_trip(self):
        self.ready()
        self.client.feed(self.permission_request("perm-a"))
        self.client.respond_permission("perm-a", "reject-once")
        self.assertEqual(self.wire.last()["id"], "perm-a")

    def test_permission_request_without_options_is_32602(self):
        self.ready()
        self.client.feed(line({"jsonrpc": "2.0", "id": 9, "method": "session/request_permission",
                               "params": {"sessionId": "sess_1", "toolCall": {"toolCallId": "c"}}}))
        msg = self.wire.last()
        self.assertEqual((msg["id"], msg["error"]["code"]), (9, -32602))
        self.assertNotIn("permission", self.listener.kinds())
        self.assertEqual(list(self.client.pending_permissions), [])

    def test_cancel_sends_notification_and_cancels_pending_permissions(self):
        self.ready()
        self.client.prompt("hola")
        self.client.feed(self.permission_request(7))
        self.client.feed(self.permission_request(8))
        self.wire.sent.clear()
        self.client.cancel()
        msgs = self.wire.messages()
        self.assertEqual(msgs[0], {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "sess_1"}})
        self.assertEqual(sorted(msgs[1:], key=lambda m: m["id"]), [
            {"jsonrpc": "2.0", "id": 7, "result": {"outcome": {"outcome": "cancelled"}}},
            {"jsonrpc": "2.0", "id": 8, "result": {"outcome": {"outcome": "cancelled"}}},
        ])
        self.assertEqual(list(self.client.pending_permissions), [])
        self.assertFalse(self.client.respond_permission(7, "allow-once"))
        self.assertEqual(len(self.wire.sent), 3)

    def test_cancel_without_session_is_refused(self):
        self.initialized()
        sent = len(self.wire.sent)
        with self.assertRaises(AcpError):
            self.client.cancel()
        self.assertEqual(len(self.wire.sent), sent)

    def cancel_request(self, request_id):
        return line({"jsonrpc": "2.0", "method": "$/cancel_request", "params": {"requestId": request_id}})

    def test_agent_withdrawing_a_pending_request_answers_cancelled_and_tells_the_listener(self):
        self.ready()
        self.client.feed(self.permission_request(7))
        self.client.feed(self.permission_request("p8"))
        self.listener.events.clear()
        self.client.feed(self.cancel_request(7))
        self.assertEqual(self.listener.events, [("permission_cancelled", 7)])
        self.assertEqual(self.wire.messages(), [{"jsonrpc": "2.0", "id": 7,
                                                 "result": {"outcome": {"outcome": "cancelled"}}}])
        self.assertEqual(list(self.client.pending_permissions), ["p8"])
        self.assertFalse(self.client.respond_permission(7, "allow-once"))
        self.assertEqual(len(self.wire.sent), 1)

    def test_cancel_request_for_an_unknown_or_malformed_id_is_ignored(self):
        self.ready()
        self.client.feed(self.permission_request(7))
        self.listener.events.clear()
        for params in ({"requestId": 8}, {"requestId": "7"}, {"requestId": [7]}, {}, "x"):
            self.client.feed(line({"jsonrpc": "2.0", "method": "$/cancel_request", "params": params}))
        self.assertEqual(self.listener.events, [])
        self.assertEqual(self.wire.sent, [])
        self.assertEqual(list(self.client.pending_permissions), [7])

    def test_default_listener_ignores_a_withdrawn_request(self):
        client = AcpClient(self.wire, AcpListener())
        client.initialize()
        client.feed(line({"jsonrpc": "2.0", "id": self.wire.last()["id"], "result": {"protocolVersion": 1}}))
        client.feed(self.permission_request(7))
        client.feed(self.cancel_request(7))
        self.assertEqual(client.pending_permissions, {})
        self.assertEqual(self.wire.last(), {"jsonrpc": "2.0", "id": 7, "result": {"outcome": {"outcome": "cancelled"}}})

    def test_cancel_permission_answers_one_pending_request_cancelled(self):
        self.ready()
        self.client.feed(self.permission_request(7))
        self.client.feed(self.permission_request(8))
        self.assertTrue(self.client.cancel_permission(8))
        self.assertEqual(self.wire.messages(), [{"jsonrpc": "2.0", "id": 8,
                                                 "result": {"outcome": {"outcome": "cancelled"}}}])
        self.assertEqual(list(self.client.pending_permissions), [7])
        self.assertFalse(self.client.cancel_permission(8))
        self.assertFalse(self.client.cancel_permission(99))
        self.assertEqual(len(self.wire.sent), 1)

    def test_cancel_permissions_answers_every_pending_request_without_session_cancel(self):
        self.ready()
        self.client.feed(self.permission_request(7))
        self.client.feed(self.permission_request("p8"))
        self.client.cancel_permissions()
        self.assertEqual(self.wire.messages(), [
            {"jsonrpc": "2.0", "id": 7, "result": {"outcome": {"outcome": "cancelled"}}},
            {"jsonrpc": "2.0", "id": "p8", "result": {"outcome": {"outcome": "cancelled"}}},
        ])
        self.assertEqual(self.client.pending_permissions, {})
        self.client.cancel_permissions()
        self.assertEqual(len(self.wire.sent), 2)

    def test_request_reusing_a_pending_id_is_rejected_and_the_first_stays(self):
        self.ready()
        self.client.feed(self.permission_request(7))
        first = dict(self.client.pending_permissions[7])
        self.client.feed(self.permission_request(7, options=[{"optionId": "allow-always", "name": "Always"}]))
        msg = self.wire.last()
        self.assertEqual((msg["id"], msg["error"]["code"]), (7, -32600))
        self.assertNotIn("result", msg)
        self.assertEqual(len(self.wire.sent), 1)
        self.assertEqual(self.client.pending_permissions, {7: first})
        self.assertEqual(self.listener.kinds(), ["permission"])
        self.assertTrue(self.client.respond_permission(7, "allow-once"))
        self.assertEqual(self.wire.last()["result"], {"outcome": {"outcome": "selected", "optionId": "allow-once"}})

    def test_respond_permission_is_false_when_the_write_fails(self):
        self.ready()
        self.client.feed(self.permission_request(7))

        def broken(data):
            raise OSError("pipe closed")

        self.client._write = broken
        self.assertFalse(self.client.respond_permission(7, "allow-once"))
        self.assertTrue(self.client.closed)
        self.assertTrue(any("pipe closed" in e[1] for e in self.listener.errors()))


class AgentRequestTests(Base):
    def test_unimplemented_agent_request_is_32601(self):
        self.ready()
        for request_id, method in ((3, "fs/read_text_file"), ("t", "terminal/create"), (4, "x/unknown")):
            self.client.feed(line({"jsonrpc": "2.0", "id": request_id, "method": method, "params": {}}))
            msg = self.wire.last()
            self.assertEqual(msg["jsonrpc"], "2.0")
            self.assertEqual(msg["id"], request_id)
            self.assertEqual(msg["error"]["code"], -32601)
            self.assertNotIn("result", msg)
        self.assertEqual(self.listener.events, [])

    def test_unknown_notification_gets_no_reply(self):
        self.ready()
        self.client.feed(line({"jsonrpc": "2.0", "method": "x/notice", "params": {}}))
        self.assertEqual(self.wire.sent, [])
        self.assertEqual(self.listener.events, [])


class FramingTests(Base):
    def test_partial_lines_crlf_and_blank_lines(self):
        self.ready()
        data = line({"jsonrpc": "2.0", "method": "session/update",
                     "params": {"sessionId": "sess_1", "update": {"sessionUpdate": "agent_message_chunk"}}})
        data = data[:-1] + b"\r\n\n" + data
        for i in range(len(data)):
            self.client.feed(data[i:i + 1])
        self.assertEqual(self.listener.kinds(), ["update", "update"])
        self.assertEqual(self.listener.errors(), [])

    def test_malformed_lines_are_reported_and_the_client_keeps_going(self):
        self.ready()
        for bad in (b"{not json\n", b"[1, 2]\n", b"\xff\xfe\n", b'{"jsonrpc": "2.0"}\n', b'"text"\n'):
            self.client.feed(bad)
        self.assertEqual(self.listener.kinds(), ["error"] * 5)
        self.assertFalse(self.client.closed)
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "sess_1", "update": {"sessionUpdate": "plan"}}}))
        self.assertEqual(self.listener.kinds()[-1], "update")

    def test_response_to_unknown_id_is_reported(self):
        self.ready()
        self.client.feed(line({"jsonrpc": "2.0", "id": 999, "result": {}}))
        self.assertEqual(self.listener.kinds(), ["error"])

    def test_listener_exception_does_not_escape_feed(self):
        self.ready()

        def boom(session_id, update):
            raise RuntimeError("listener bug")

        self.listener.on_session_update = boom
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "sess_1", "update": {"sessionUpdate": "plan"}}}))
        [error] = self.listener.errors()
        self.assertIn("listener bug", error[1])

    def test_write_failure_inside_feed_closes_the_connection(self):
        self.ready()
        self.client.prompt("hola")

        def broken(data):
            raise OSError("pipe closed")

        self.client._write = broken
        self.client.feed(line({"jsonrpc": "2.0", "id": 1, "method": "fs/read_text_file", "params": {}}))
        self.assertTrue(self.client.closed)
        errors = self.listener.errors()
        self.assertTrue(any("pipe closed" in e[1] for e in errors), errors)
        self.assertIn("session/prompt", [e[2] for e in errors])


class ConnectionClosedTests(Base):
    def test_close_reports_error_fails_pending_and_refuses_requests(self):
        self.ready()
        self.client.prompt("hola")
        self.client.feed(self.permission_request(7))
        self.listener.events.clear()
        self.wire.sent.clear()
        self.client.connection_closed("agent exited with code 1")
        self.assertTrue(self.client.closed)
        errors = self.listener.errors()
        self.assertEqual(len(errors), 2, errors)
        self.assertIn("agent exited with code 1", errors[0][1])
        self.assertIsNone(errors[0][2])
        self.assertEqual(errors[1][2], "session/prompt")
        self.assertEqual(list(self.client.pending_permissions), [])
        self.assertFalse(self.client.respond_permission(7, "allow-once"))
        with self.assertRaises(AcpError):
            self.client.prompt("again")
        self.client.feed(line({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "sess_1", "update": {"sessionUpdate": "plan"}}}))
        self.client.connection_closed("again")
        self.assertEqual(len(self.listener.events), 2)
        self.assertEqual(self.wire.sent, [])


class McpServerEntryTests(unittest.TestCase):
    def test_explicit_paths_build_a_stdio_entry(self):
        entry = maxfcagent_mcp_server("/run/bridge.json", python="/usr/bin/python3", script="/opt/mcp/m.py")
        self.assertEqual(entry, {
            "name": "maxfcagent",
            "command": "/usr/bin/python3",
            "args": ["-E", "/opt/mcp/m.py"],
            "env": [{"name": "MAXFCAGENT_BRIDGE_FILE", "value": "/run/bridge.json"}],
        })

    def test_defaults_are_absolute_host_python_and_repo_script(self):
        entry = maxfcagent_mcp_server("/run/bridge.json")
        self.assertTrue(os.path.isabs(entry["command"]))
        self.assertTrue(os.path.basename(entry["command"]).startswith("python3"))
        self.assertEqual(entry["args"], ["-E", os.path.join(REPO, "mcp", "maxfcagent_mcp.py")])
        self.assertTrue(os.path.isfile(entry["args"][1]))

    def test_entry_starts_despite_freecads_pythonhome(self):
        # The FreeCAD AppImage exports PYTHONHOME for its own Python; the agent passes it on to the
        # MCP server, and the host python3 cannot start with it unless it ignores PYTHON* variables.
        entry = maxfcagent_mcp_server("/run/bridge.json")
        env = dict(os.environ, PYTHONHOME="/nonexistent/freecad/usr")
        env.update({e["name"]: e["value"] for e in entry["env"]})
        request = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "test", "version": "0"}}}
        proc = subprocess.run([entry["command"], *entry["args"]], input=json.dumps(request) + "\n",  # nosec B603
                              capture_output=True, text=True, env=env, timeout=30)
        reply = json.loads(proc.stdout.splitlines()[0])
        self.assertEqual(reply["id"], 1)
        self.assertIn("result", reply)

    def test_http_entry_carries_the_url_and_the_bearer_secret(self):
        entry = maxfcagent_mcp_http_server("http://127.0.0.1:4321/mcp", "s3cret")
        self.assertEqual(entry, {
            "type": "http",
            "name": "maxfcagent",
            "url": "http://127.0.0.1:4321/mcp",
            "headers": [{"name": "Authorization", "value": "Bearer s3cret"}],
        })

    def test_relative_paths_are_rejected(self):
        for kwargs in ({"bridge_file": "bridge.json"},
                       {"bridge_file": "/b.json", "python": "python3"},
                       {"bridge_file": "/b.json", "script": "mcp/m.py"}):
            with self.assertRaises(ValueError):
                maxfcagent_mcp_server(**kwargs)


class AgentProcess:
    """tests/host/fake_acp_agent.py as a real subprocess, its stdout fed to the client in this thread."""

    def __init__(self, *args):
        self.proc = subprocess.Popen([sys.executable, FAKE_AGENT, *args],  # nosec B603
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.chunks = queue.Queue()
        self.stderr = []
        self._readers = [threading.Thread(target=self._pump, daemon=True),
                         threading.Thread(target=self._drain, daemon=True)]
        for reader in self._readers:
            reader.start()

    def _pump(self):
        fd = self.proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 37)  # small reads: lines arrive split across feeds
            if not chunk:
                break
            self.chunks.put(chunk)
        self.chunks.put(None)

    def _drain(self):
        for raw in self.proc.stderr:
            self.stderr.append(raw.decode("utf-8", "replace"))

    def write(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def pump(self, client, until, timeout=20):
        """Feed agent output to ``client`` until ``until()`` holds or the agent closes stdout."""
        while not until():
            try:
                chunk = self.chunks.get(timeout=timeout)
            except queue.Empty:
                raise AssertionError("fake agent went quiet; stderr:\n" + "".join(self.stderr)) from None
            if chunk is None:
                client.connection_closed("agent exited with code %s" % self.proc.wait(10))
                return
            client.feed(chunk)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for reader in self._readers:
            reader.join(5)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            stream.close()


class EndToEndTests(unittest.TestCase):
    def start(self, *args):
        self.agent = AgentProcess(*args)
        self.addCleanup(self.agent.close)
        self.listener = Recorder()
        self.client = AcpClient(self.agent.write, self.listener)
        return self.agent

    def has(self, kind):
        return lambda: kind in self.listener.kinds()

    def open_session(self):
        agent = self.agent
        self.client.initialize()
        agent.pump(self.client, self.has("initialized"))
        server = maxfcagent_mcp_server("/tmp/maxfcagent-bridge.json")  # nosec B108
        self.client.new_session(REPO, [server])
        agent.pump(self.client, self.has("session"))
        self.assertEqual(self.client.session_id, "sess_fake_1")

    def test_full_turn_with_streamed_update_permission_and_end_turn(self):
        agent = self.start()
        self.open_session()
        self.client.prompt("hola")
        agent.pump(self.client, self.has("permission"))
        [perm] = [e for e in self.listener.events if e[0] == "permission"]
        self.assertEqual([o["optionId"] for o in perm[2]["options"]], ["allow-once", "reject-once"])
        self.client.respond_permission(perm[1], "allow-once")
        agent.pump(self.client, self.has("finished"))
        self.assertEqual(self.listener.errors(), [])
        updates = [e[2] for e in self.listener.events if e[0] == "update"]
        self.assertEqual([u["sessionUpdate"] for u in updates],
                         ["agent_message_chunk", "tool_call", "tool_call_update", "agent_message_chunk"])
        self.assertEqual(updates[0]["content"], {"type": "text", "text": "echo: hola"})
        # The fake agent checked the session/new shape and reports what it saw.
        self.assertEqual(updates[-1]["content"]["text"], "mcp: maxfcagent ok")
        self.assertEqual(updates[2]["status"], "completed")
        self.assertEqual(self.listener.events[-1], ("finished", "end_turn"))

    def test_cancel_during_permission_ends_turn_cancelled(self):
        agent = self.start()
        self.open_session()
        self.client.prompt("hola")
        agent.pump(self.client, self.has("permission"))
        self.client.cancel()
        agent.pump(self.client, self.has("finished"))
        self.assertEqual(self.listener.events[-1], ("finished", "cancelled"))
        self.assertEqual(self.listener.errors(), [])

    def test_agent_exit_mid_turn_reports_error(self):
        agent = self.start("--exit-on-prompt")
        self.open_session()
        self.client.prompt("hola")
        agent.pump(self.client, lambda: self.client.closed)
        errors = self.listener.errors()
        self.assertIn("agent exited with code 3", errors[0][1])
        self.assertEqual(errors[-1][2], "session/prompt")
        self.assertNotIn("finished", self.listener.kinds())

    def test_config_options_round_trip_against_fake_agent(self):
        agent = self.start("--config-options")
        self.open_session()
        [(_, options)] = [e for e in self.listener.events if e[0] == "config"]
        self.assertEqual([(o["id"], o["category"], o["currentValue"]) for o in options],
                         [("mode", "mode", "default"), ("model", "model", "default"),
                          ("effort", "thought_level", "medium")])
        self.client.set_config_option("effort", "high")
        agent.pump(self.client, lambda: len([e for e in self.listener.events if e[0] == "config"]) == 2)
        options = self.listener.events[-1][1]
        self.assertEqual([o["currentValue"] for o in options], ["default", "default", "high"])
        self.assertEqual(self.listener.errors(), [])

    def test_version_mismatch_against_fake_agent(self):
        agent = self.start("--protocol-version", "2")
        self.client.initialize()
        agent.pump(self.client, lambda: self.client.closed)
        self.assertEqual(self.listener.events, [("version_mismatch", 2)])


if __name__ == "__main__":
    unittest.main()
