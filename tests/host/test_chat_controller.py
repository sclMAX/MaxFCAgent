"""S4-S8 chat controller (freecad/maxfcagent/chat/controller.py): host python, no FreeCAD, no Qt."""

import json
import os
import queue
import subprocess
import sys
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

from chat_test_support import FakeTurns  # noqa: E402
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

    def start(self, program, args, cwd):
        self.started = (program, list(args), cwd)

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
        self.ctl = ChatController(
            self.view, FakeTransport, start_bridge=self.start_bridge, agent_command=lambda: list(AGENT_ARGV),
            session_cwd=lambda: CWD, selection=lambda: list(self.selection), turns=self.turns)

    def start_bridge(self):
        self.bridge_starts += 1
        return types.SimpleNamespace(bridge_file=BRIDGE_FILE)

    @property
    def transport(self):
        return FakeTransport.instances[-1]

    def ready(self):
        self.ctl.start()
        t = self.transport
        t.reply({"id": t.last()["id"], "result": {"protocolVersion": 1, "agentCapabilities": {}}})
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
                             session_cwd=lambda: CWD, selection=list, turns=self.turns)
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

    def test_render_escapes_html(self):
        html = chat.render_html([{"kind": "agent", "text": "<b>x</b> & y"}])
        self.assertIn("&lt;b&gt;x&lt;/b&gt; &amp; y", html)
        self.assertNotIn("<b>x</b>", html)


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
        argv = chat.resolve_command("my-agent --flag 'a b'", which=self.which({"my-agent": "/opt/bin/my-agent"}))
        self.assertEqual(argv, ["/opt/bin/my-agent", "--flag", "a b"])

    def test_posix_preference_split_is_unchanged(self):
        seen = []

        def which(name):
            seen.append(name)
            return "/opt/bin/my-agent"

        with mock.patch.object(chat.os, "name", "posix"):
            argv = chat.resolve_command(r"""my\ agent --name 'a b' "c d" back\\slash 'it''s'""", which=which)
        self.assertEqual(seen, ["my agent"])
        self.assertEqual(argv, ["/opt/bin/my-agent", "--name", "a b", "c d", "back\\slash", "its"])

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
                self.assertEqual(argv, ["/opt/agent", *args])

    def test_windows_keeps_quoted_value_inside_an_argument(self):
        with mock.patch.object(chat.os, "name", "nt"):
            argv = chat.resolve_command(r'C:\agent.exe --name="a b" --dir="C:\Program Files\x"',
                                        which=lambda n: "/opt/agent")
        self.assertEqual(argv, ["/opt/agent", "--name=a b", r"--dir=C:\Program Files\x"])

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
        self.assertEqual(argv, ["/usr/bin/claude-agent-acp"])

    def test_default_falls_back_to_npx(self):
        argv = chat.resolve_command("  ", which=self.which({"npx": "/usr/bin/npx"}))
        self.assertEqual(argv, ["/usr/bin/npx", "-y", "@agentclientprotocol/claude-agent-acp"])

    def test_default_missing(self):
        with self.assertRaises(ChatError) as cm:
            chat.resolve_command("", which=self.which({}))
        self.assertEqual(str(cm.exception),
                         "Cannot find the agent: neither claude-agent-acp nor npx is on PATH. Install it with "
                         "\"npm install -g @agentclientprotocol/claude-agent-acp\" or set the agent command in the "
                         "preference User parameter:BaseApp/Preferences/Mod/MaxFCAgent/AgentCommand.")

    def test_unparsable_preference(self):
        with self.assertRaises(ChatError) as cm:
            chat.resolve_command("agent 'open", which=self.which({}))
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
        self.assertEqual(self.cwd_with(doc), "/home/u/parts")

    def test_unsaved_document_or_none_uses_home(self):
        home = os.path.expanduser("~")
        self.assertEqual(self.cwd_with(types.SimpleNamespace(FileName="")), home)
        self.assertEqual(self.cwd_with(None), home)


class PopenTransport:
    """A stdlib transport: the agent as a subprocess, its output delivered on the test thread by pump()."""

    def __init__(self, on_stdout, on_stderr, on_exit):
        self.on_stdout, self.on_stderr, self.on_exit = on_stdout, on_stderr, on_exit
        self.events = queue.Queue()
        self.proc = None
        self.readers = []

    def start(self, program, args, cwd):
        self.proc = subprocess.Popen([program, *args], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE)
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

    def start(self, *agent_args):
        self.view = RecordingView()
        self.turns = FakeTurns()
        self.transports = []

        def make(*callbacks):
            transport = PopenTransport(*callbacks)
            self.transports.append(transport)
            self.addCleanup(transport.close)
            return transport

        self.ctl = ChatController(
            self.view, make, start_bridge=lambda: types.SimpleNamespace(bridge_file=BRIDGE_FILE),
            agent_command=lambda: [sys.executable, FAKE_AGENT, *agent_args], session_cwd=lambda: REPO,
            selection=lambda: [picked("Unnamed", "Pad", "Pad", ["Face6"])], turns=self.turns)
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
        self.assertTrue(echo.startswith("echo: hola "), echo)
        self.assertIn('object "Pad" (label "Pad"), subelements: Face6', echo, "the selection block reached the agent")
        self.assertIn("mcp: maxfcagent ok", "".join(self.agent_text()))
        tool = [e for e in self.ctl.transcript if e["kind"] == "tool"]
        self.assertEqual([(e["title"], e["status"]) for e in tool], [("Pad the sketch", "completed")])
        self.assertEqual([e for e in self.ctl.transcript if e["kind"] == "error"], [])
        self.assertTrue(self.ctl.can_undo)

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

    def test_close_terminates_the_agent_process(self):
        self.start()
        self.ctl.close()
        self.assertIsNotNone(self.agent.proc.poll(), "the agent process is gone")


if __name__ == "__main__":
    unittest.main()
