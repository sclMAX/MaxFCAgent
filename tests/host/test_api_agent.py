# SPDX-License-Identifier: LGPL-3.0-only
"""S7 native agent (freecad/maxfcagent/chat/api_agent.py): host python, no FreeCAD, no Qt.

``FakeClient`` gives scripted answers on the agent's worker thread, and the tests wait for that thread, or for an event
it sets, never for a time. Every test that ends a turn sends another prompt (``history``): what that request carries is
the conversation, which must be valid for a strict server."""

# Audited: runs this Python on the test's own code, no shell; ApiAgent ignores the folder it is given, "/tmp" is never
# used (added nosec B108 B404 B603)
import io
import json
import os
import subprocess  # nosec B404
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
from freecad.maxfcagent.acp.client import AcpError, AcpListener  # noqa: E402
from freecad.maxfcagent.chat import api_agent  # noqa: E402
from freecad.maxfcagent.chat.api_agent import ApiAgent  # noqa: E402
from freecad.maxfcagent.chat.api_client import Answer, ApiClient, ApiError  # noqa: E402
from freecad.maxfcagent.chat.controller import IMAGE_MAX_BYTES, PDF_MAX_BYTES  # noqa: E402

PATIENCE = 20  # seconds before a stuck test gives up
TOOLS = [{"name": name, "description": "About " + name, "inputSchema": {"type": "object", "properties": {}}}
         for name in ("find_commands", "call_command", "screenshot")]
CANCELLED = "Cancelled by the user: this call did not run."
PNG = {"type": "image", "data": "aVZC", "mimeType": "image/png"}
PDF = {"type": "resource", "resource": {"uri": "file:///home/ana/Plano%20%C3%B1.pdf", "mimeType": "application/pdf",
                                        "blob": "JVBERi0="}}
PNG_PART = {"type": "image_url", "image_url": {"url": "data:image/png;base64,aVZC"}}
PDF_PART = {"type": "file", "file": {"filename": "Plano ñ.pdf", "file_data": "data:application/pdf;base64,JVBERi0="}}


def ok(text="done", *more):
    return {"content": [{"type": "text", "text": text}, *more], "isError": False}


def call(call_id, name="call_command", arguments='{"command": "part.box", "params": {}}'):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def answer(content="", *calls, finish=None, cancelled=False, **extra):
    message = {"role": "assistant", "content": content, **extra}
    if calls:
        message["tool_calls"] = list(calls)
    return Answer(message, None if cancelled else finish or ("tool_calls" if calls else "stop"), None, cancelled)


class FakeClient:
    """``script``: per request an Answer, whose text is streamed, an exception, or a function of (on_text, cancel)
    that returns or raises one."""

    server = "api.example.com"

    @staticmethod
    def shown(text):
        return text.replace("KEY", "***")

    def __init__(self, *script):
        self.script, self.bodies, self.threads = list(script), [], []

    def chat(self, body, on_text, cancel):
        self.threads.append(threading.get_ident())
        self.bodies.append(json.loads(json.dumps(body)))
        step = self.script.pop(0)
        if callable(step):
            step = step(on_text, cancel)
        elif isinstance(step, Answer) and step.message["content"]:
            on_text(step.message["content"])
        if isinstance(step, Exception):
            raise step
        return step


class Listener(AcpListener):
    def __init__(self):
        self.events, self.threads = [], set()

    def note(self, *event):
        self.threads.add(threading.get_ident())
        self.events.append(event)

    def on_initialized(self, result):
        self.note("initialized", result)

    def on_session_created(self, session_id):
        self.note("session", session_id)

    def on_config_options(self, options):
        self.note("config", options)

    def on_session_update(self, session_id, update):
        self.note("update", session_id, update)

    def on_prompt_finished(self, stop_reason):
        self.note("finished", stop_reason)

    def on_error(self, message, method=None):
        self.note("error", message, method)

    def ends(self):
        """How each turn ended: its stop reason or its error."""
        return [e[1] for e in self.events if e[0] == "finished" or (e[0] == "error" and e[2] == "session/prompt")]

    def text(self):
        return "".join(e[2]["content"]["text"] for e in self.events
                       if e[0] == "update" and e[2]["sessionUpdate"] == "agent_message_chunk")

    def tools(self):
        """The status changes of the tool calls in order: (number of the call, status)."""
        ids, changes = [], []
        for event in self.events:
            if event[0] == "update" and event[2]["sessionUpdate"] in ("tool_call", "tool_call_update"):
                if event[2]["sessionUpdate"] == "tool_call":
                    ids.append(event[2]["toolCallId"])
                changes.append((ids.index(event[2]["toolCallId"]), event[2]["status"]))
        assert len(set(ids)) == len(ids), "an id was used for two calls"
        return changes


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        self.listener, self.ran, self.results = Listener(), [], {}

    def run_tool(self, name, arguments):
        """Runs what ``results`` has for the tool's name: a result, an exception or a function."""
        self.assertEqual(threading.get_ident(), threading.main_thread().ident)
        self.ran.append((name, arguments))
        result = self.results.get(name, ok())
        if callable(result):
            result = result()
        if isinstance(result, Exception):
            raise result
        return result

    def start(self, *script, **options):
        self.client = FakeClient(*script)
        return self.start_with(self.client, **options)

    def start_with(self, client, **options):
        self.agent = ApiAgent(client, "m1", TOOLS, self.run_tool, self.listener, **options)
        self.addCleanup(self.agent.close)
        self.agent.initialize()
        self.agent.poll()
        self.agent.new_session("/tmp", [], "You are in FreeCAD.")  # nosec B108
        self.agent.poll()
        self.listener.events.clear()
        return self.agent

    @staticmethod
    def join():
        """Wait for the request under way, whose outcome the next poll then has."""
        for thread in threading.enumerate():
            if thread.name == "MaxFCAgent API request":
                thread.join(PATIENCE)
                assert not thread.is_alive()

    def finish(self):
        """Poll until the turn ends."""
        before = len(self.listener.ends())
        for _ in range(1000):
            self.agent.poll()
            if len(self.listener.ends()) > before:
                return self.listener.ends()[-1]
            self.join()
        self.fail("the turn does not end")

    def ask(self, *script, **options):
        """Start, send one prompt and poll to its end."""
        self.start(*script, **options)
        self.agent.prompt("hi")
        return self.finish()

    def poll_until(self, condition):
        for _ in range(1000):
            if condition():
                return
            self.agent.poll()
            self.join()
        self.fail("it does not happen")

    def check(self, messages):
        """What a strict server asks of a conversation."""
        self.assertEqual(messages[0], {"role": "system", "content": "You are in FreeCAD."})
        waiting = []
        for message in messages[1:]:
            if message["role"] == "tool":
                self.assertEqual(message["tool_call_id"], waiting.pop(0))
                self.assertIsInstance(message["content"], str)
                continue
            self.assertEqual(waiting, [], "calls without a result")
            if message["role"] == "assistant":
                self.assertTrue(message["content"] or message.get("tool_calls"))
                self.assertNotEqual(message.get("tool_calls"), [])
                for item in message.get("tool_calls", ()):
                    waiting.append(item["id"])
                    self.assertRegex(item["function"]["name"], r"\A[A-Za-z0-9_-]{1,64}\Z")
                    self.assertIsInstance(json.loads(item["function"]["arguments"]), dict)
                self.assertEqual(len(set(waiting)), len(waiting), "an id twice")
            else:
                self.assertEqual(message["role"], "user")
        self.assertEqual(waiting, [], "calls without a result")

    def history(self):
        """The conversation the next prompt sends, without the system message and that prompt."""
        self.client.script[:] = [answer("fine")]
        self.agent.prompt("next")
        self.assertEqual(self.finish(), "end_turn")
        messages = self.client.bodies[-1]["messages"]
        self.check(messages)
        self.assertEqual(messages[-1], {"role": "user", "content": "next"})
        self.assertEqual(self.listener.threads, {threading.main_thread().ident})
        return messages[1:-1]


class SessionTests(AgentTestCase):
    def test_the_start_of_a_session(self):
        agent = ApiAgent(FakeClient(), "m1", TOOLS, self.run_tool, self.listener, models=["m2", "m1"])
        self.assertEqual((agent.session_id, agent.closed), (None, False))
        agent.initialize()
        self.assertEqual(self.listener.events, [])  # only poll() calls the listener
        agent.poll()
        [(kind, result)] = self.listener.events
        self.assertEqual((kind, result["agentCapabilities"]), ("initialized", {
            "promptCapabilities": {}, "sessionCapabilities": {"systemPrompt": {}}}))
        agent.new_session("/tmp", [], "You are in FreeCAD.", None)  # nosec B108
        agent.poll()
        option = {"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "m1",
                  "options": [{"value": "m2", "name": "m2"}, {"value": "m1", "name": "m1"}]}
        self.assertEqual(self.listener.events[1:], [("config", [option]), ("session", agent.session_id)])
        self.assertIsInstance(agent.session_id, str)

    def test_only_what_holds_is_advertised(self):
        for options, flags in (({"images": True}, {"image": True}), ({"pdfs": True}, {"embeddedContext": True}),
                               ({"images": True, "pdfs": True}, {"image": True, "embeddedContext": True})):
            listener = Listener()
            agent = ApiAgent(FakeClient(), "m1", TOOLS, self.run_tool, listener, **options)
            agent.initialize()
            agent.poll()
            self.assertEqual(listener.events[0][1]["agentCapabilities"]["promptCapabilities"], flags)

    def test_a_prompt_needs_an_open_session_without_a_turn(self):
        agent = ApiAgent(FakeClient(), "m1", TOOLS, self.run_tool, self.listener)
        self.assertRaises(AcpError, agent.prompt, "hi")
        self.start(answer("a"))
        self.agent.prompt("hi")
        self.assertRaises(AcpError, self.agent.prompt, "again")
        self.assertEqual(self.finish(), "end_turn")
        self.agent.close()
        self.assertRaises(AcpError, self.agent.prompt, "hi")

    def test_another_model_from_the_next_request_on(self):
        def pick():
            self.agent.set_config_option("model", "m2")
            return ok()

        self.results["call_command"] = pick
        self.assertEqual(self.ask(answer("", call("a")), answer("b"), models=["m1", "m2"]), "end_turn")
        self.assertEqual([body["model"] for body in self.client.bodies], ["m1", "m2"])
        [options] = [e[1] for e in self.listener.events if e[0] == "config"]
        self.assertEqual(options[0]["currentValue"], "m2")

    def test_the_model_is_offered_when_the_list_lacks_it(self):
        self.start(models=["m2"])
        self.agent.set_config_option("model", "m2")
        self.agent.poll()
        self.assertEqual([o["value"] for o in self.listener.events[-1][1][0]["options"]], ["m1", "m2"])


class TurnTests(AgentTestCase):
    def test_a_plain_answer(self):
        self.start(answer("Hola"))
        self.agent.prompt("hi", [{"type": "text", "text": "selection"}], [{"type": "text", "text": "folders"}])
        self.assertEqual(self.finish(), "end_turn")
        self.assertEqual(self.listener.events, [
            ("update", self.agent.session_id, {"sessionUpdate": "agent_message_chunk",
                                               "content": {"type": "text", "text": "Hola"}}),
            ("finished", "end_turn")])
        body = self.client.bodies[0]
        self.assertEqual(body["messages"], [{"role": "system", "content": "You are in FreeCAD."},
                                            {"role": "user", "content": "folders\n\nhi\n\nselection"}])
        self.assertEqual(body["tools"][0], {"type": "function", "function": {
            "name": "find_commands", "description": "About find_commands",
            "parameters": {"type": "object", "properties": {}}}})
        self.assertEqual((len(body["tools"]), body["model"]), (3, "m1"))
        self.assertNotIn(threading.get_ident(), self.client.threads)
        self.assertEqual(self.history()[1:], [{"role": "assistant", "content": "Hola"}])

    def test_the_text_is_shown_while_it_comes(self):
        sent, go = threading.Event(), threading.Event()

        def stream(on_text, cancel):
            on_text("Ho")
            on_text("la")
            sent.set()
            go.wait(PATIENCE)
            on_text("!")
            return answer("Hola!")

        self.start(stream)
        self.agent.prompt("hi")
        self.agent.poll()
        self.assertTrue(sent.wait(PATIENCE))
        self.agent.poll()
        self.assertEqual((self.listener.text(), self.listener.ends()), ("Hola", []))
        go.set()
        self.assertEqual(self.finish(), "end_turn")
        self.assertEqual(self.listener.text(), "Hola!")

    def test_the_tools_run_in_order_until_an_answer_without_calls(self):
        self.results["find_commands"] = {"content": [{"type": "text", "text": "no such command"}], "isError": True}
        first = answer("Let me see", call("a"), call("b", "find_commands", '{"query": "ñ"}'),
                       reasoning_content="thinking")
        self.assertEqual(self.ask(first, answer("", call("c"), finish="stop"), answer("Done")), "end_turn")
        box = {"command": "part.box", "params": {}}
        self.assertEqual(self.ran, [("call_command", box), ("find_commands", {"query": "ñ"}), ("call_command", box)])
        self.assertEqual(self.listener.tools(), [(0, "pending"), (1, "pending"), (0, "completed"), (1, "failed"),
                                                 (2, "pending"), (2, "completed")])
        started = next(e[2] for e in self.listener.events if e[2]["sessionUpdate"] == "tool_call")
        self.assertEqual((started["title"], started["kind"], started["rawInput"]),
                         ("mcp__maxfcagent__call_command", "other", box))
        self.assertEqual(self.listener.text(), "Let me seeDone")  # the reasoning is not shown
        self.assertEqual(self.client.bodies[1]["messages"][2:], [
            first.message, {"role": "tool", "tool_call_id": "a", "content": "done"},
            {"role": "tool", "tool_call_id": "b", "content": "Error: no such command"}])
        self.assertEqual(self.history()[1], first.message)

    def test_a_tool_that_raises_gives_the_model_an_error(self):
        self.results["call_command"] = RuntimeError("boom")
        self.assertEqual(self.ask(answer("", call("a")), answer("sorry")), "end_turn")
        self.assertEqual(self.listener.tools(), [(0, "pending"), (0, "failed")])
        self.assertEqual(self.history()[2]["content"], "Error: RuntimeError: boom")

    def test_a_tool_that_ends_the_program_gives_the_model_an_error(self):
        for error in (SystemExit(3), KeyboardInterrupt()):
            self.ran.clear()
            self.results["call_command"] = mock.Mock(side_effect=error)
            self.assertEqual(self.ask(answer("", call("a"), call("b", "find_commands")), answer("sorry")), "end_turn")
            self.assertEqual(self.ran, [("call_command", {"command": "part.box", "params": {}}),
                                        ("find_commands", {"command": "part.box", "params": {}})])
            self.assertEqual(self.history()[2]["content"], "Error: %s: %s" % (type(error).__name__, error))

    def test_calls_that_cannot_run(self):
        cases = (("call_command", '{"a": '), ("call_command", "[1]"), ("call_command", "[" * 200000),
                 ("rm", "{}"), ("call_command<|channel|>x", "{}"), ("", "{}"))
        script = [answer("", *(call("c%d" % i, *case) for i, case in enumerate(cases))), answer("sorry")]
        self.assertEqual(self.ask(*script), "end_turn")
        self.assertEqual(self.ran, [])
        self.assertEqual([status for _, status in self.listener.tools()], ["pending"] * 6 + ["failed"] * 6)
        results = [m["content"] for m in self.history() if m["role"] == "tool"]
        self.assertEqual(results[0], "Error: nothing ran: the arguments are not a JSON object: {\"a\": ")
        self.assertTrue(results[1].endswith("not a JSON object: [1]"))
        self.assertLess(len(results[2]), 1000)
        self.assertEqual(results[3], "Error: nothing ran: there is no tool named 'rm'. The tools are: find_commands, "
                                     "call_command, screenshot.")
        self.assertIn("'call_command<|channel|>x'", results[4])

    def test_constants_that_are_not_json_run_nothing(self):
        cases = ['{"a": NaN}', '{"a": [Infinity]}', '{"a": -Infinity}']
        self.ask(answer("", *(call("c%d" % i, arguments=text) for i, text in enumerate(cases))), answer("sorry"))
        self.assertEqual(self.ran, [])
        messages = self.history()
        self.assertEqual([item["function"]["arguments"] for item in messages[1]["tool_calls"]], ["{}"] * 3)
        self.assertEqual([m["content"] for m in messages[2:5]],
                         ["Error: nothing ran: the arguments are not a JSON object: " + text for text in cases])

    def test_no_arguments_at_all_are_an_empty_object(self):
        self.ask(answer("", call("a", "screenshot", "")), answer("ok"))
        self.assertEqual(self.ran, [("screenshot", {})])
        self.history()

    def test_ids_used_twice(self):
        self.ask(answer("", call("a"), call("a")), answer("", call("a")), answer("ok"))
        self.assertEqual([status for _, status in self.listener.tools()],
                         ["pending", "pending", "completed", "completed", "pending", "completed"])
        self.history()

    def test_a_replaced_id_is_none_of_the_servers(self):
        self.ask(answer("", *(call("call-%d" % number) for number in (2, 2, 4, 4, 3))), answer("ok"))
        self.assertEqual(len(self.ran), 5)
        ids = [item["id"] for item in self.history()[1]["tool_calls"]]
        self.assertEqual((ids[0], ids[2], ids[4]), ("call-2", "call-4", "call-3"))

    def test_an_answer_cut_by_its_length_runs_nothing(self):
        for finish, reason in (("length", "max_tokens"), ("content_filter", "refusal")):
            self.assertEqual(self.ask(answer("Half", call("a"), finish=finish)), reason)
            self.assertEqual((self.ran, self.listener.tools()), ([], []))
            self.assertEqual(self.history()[1:], [{"role": "assistant", "content": "Half"}])
            self.ask(answer("", call("a"), finish=finish))
            self.assertEqual(len(self.history()), 1)  # nothing is left of it

    def test_the_reasons_that_run_the_calls(self):
        for finish in ("tool_calls", "function_call", "stop", "end_turn", "eos", "eos_token", "stop_sequence", None):
            self.ran.clear()
            whole = answer("", call("a"))._replace(finish_reason=finish)
            self.assertEqual(self.ask(whole, answer("ok")._replace(finish_reason=finish)), "end_turn", finish)
            self.assertEqual(len(self.ran), 1)

    def test_an_answer_ended_for_any_other_reason_runs_nothing_and_is_an_error(self):
        for finish in ("insufficient_system_resource", "error", "abort", "model_length", "KEY"):
            for calls in ((call("a"),), ()):
                with self.subTest(finish, calls=len(calls)):
                    end = self.ask(answer("Half", *calls, finish=finish))
                    self.assertEqual(end, "The server ended the answer before it was whole: %s." % (
                        "***" if finish == "KEY" else finish))
                    self.assertEqual((self.ran, self.listener.tools(), len(self.client.bodies)), ([], [], 1))
                    self.assertEqual(self.history()[1:], [{"role": "assistant", "content": "Half"}])

    def test_the_rounds_of_one_prompt_are_limited(self):
        self.assertEqual(api_agent.MAX_ROUNDS, 50)
        with mock.patch.object(api_agent, "MAX_ROUNDS", 2):
            for _ in range(2):  # it counts from the start in each prompt
                end = self.ask(*(answer("", call("a")) for _ in range(3)))
                self.assertEqual(end, "The model was stopped after 2 rounds of tool calls in one turn. Send a message "
                                      "to let it go on.")
                self.assertEqual(len(self.client.bodies), 2)
                self.assertEqual(len(self.history()), 5)
        self.assertEqual(len(self.ran), 4)

    def test_a_long_result_is_cut_with_a_note(self):
        size = api_agent.MAX_RESULT
        for length in (size, size + 1):
            self.results["call_command"] = ok("x" * length)
            self.ask(answer("", call("a")), answer("ok"))
            text = self.history()[2]["content"]
            self.assertEqual(text, "x" * size + ("" if length == size else
                                                 "\n[Cut: these are the first %d of %d characters. Ask for less.]"
                                                 % (size, length)))

    def test_images_follow_the_results_when_the_provider_takes_them(self):
        self.results["screenshot"] = ok("Screenshot", PNG)
        self.ask(answer("", call("a", "screenshot"), call("b"), call("c", "screenshot")), answer("I see"), images=True)
        messages = self.history()
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "tool", "tool", "tool", "user",
                                                         "assistant"])
        self.assertEqual(messages[2]["content"], "Screenshot\n[The image is in the next user message.]")
        text, *images = messages[5]["content"]
        self.assertEqual(text, {"type": "text", "text": "The images of the tool results above, in order:"})
        self.assertEqual(images, [{"type": "image_url", "image_url": {"url": "data:image/png;base64,aVZC"}}] * 2)

    def test_images_are_replaced_by_a_note_when_it_does_not(self):
        self.results["screenshot"] = ok("Screenshot", PNG)
        self.ask(answer("", call("a", "screenshot")), answer("ok"))
        self.assertEqual(self.history()[2]["content"],
                         "Screenshot\n[The image is left out: this model gets no images.]")
        self.assertNotIn("aVZC", json.dumps(self.client.bodies))


    LEFT_OUT = ("The images of the tool results above, in order:\n"
                "[They were left out of the conversation: the model may not take images.]")

    def look(self, *script):
        """A turn with a picture in its result, then ``script``."""
        self.results["screenshot"] = ok("Screenshot", PNG)
        return self.ask(answer("", call("a", "screenshot")), *script, images=True, models=["m1", "m2"])

    def test_images_the_server_refuses_leave_the_conversation(self):
        told = ("\nThe images were left out of the conversation, since the model may not take them. Send a message to "
                "go on.")
        for status, text, dropped in (
                (400, "bad", True), (404, "No endpoints found", True), (413, "", True), (415, "", True),
                (422, "", True), (500, "image input is not supported", True), (200, "no vision here", True),
                (500, "down", False), (429, "slow", False), (401, "key", False), (None, "cut", False)):
            with self.subTest(status=status, text=text):
                self.assertEqual(self.look(ApiError(text, status)).endswith(told), dropped)
                self.assertIn("aVZC", json.dumps(self.client.bodies[1]))
                kept = self.history()[3]["content"]
                if dropped:
                    self.assertEqual(kept, self.LEFT_OUT)
                    self.assertNotIn("aVZC", json.dumps(self.client.bodies[-1]))
                else:
                    self.assertEqual(kept[1]["type"], "image_url")

    def test_an_error_without_images_says_nothing_of_them(self):
        self.assertEqual(self.ask(ApiError("bad", 400), images=True), "bad")

    def test_another_model_gets_no_images_of_the_one_before(self):
        self.assertEqual(self.look(answer("I see")), "end_turn")
        self.agent.set_config_option("model", "m1")
        self.assertEqual(self.history()[3]["content"][1]["type"], "image_url")
        self.agent.set_config_option("model", "m2")
        self.assertEqual(self.history()[3]["content"], self.LEFT_OUT)

    def test_another_model_in_the_middle_of_a_round_gets_only_the_images_after_it(self):
        """R3-model-switch-keeps-pending-images: those of the round are not in the conversation yet."""
        self.results["screenshot"] = ok("Screenshot", PNG)
        for tool, last in (("call_command", self.LEFT_OUT), ("screenshot", [
                *({"type": "text", "text": text} for text in self.LEFT_OUT.split("\n")),
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,aVZC"}}])):
            with self.subTest(tool):
                self.start(answer("", call("a", "screenshot"), call("b", tool)), answer("I see"), images=True,
                           models=["m1", "m2"])
                self.agent.prompt("hi")
                self.poll_until(lambda: (0, "completed") in self.listener.tools())
                self.assertNotIn((1, "completed"), self.listener.tools())
                self.agent.set_config_option("model", "m2")
                self.assertEqual(self.finish(), "end_turn")
                self.assertEqual((self.client.bodies[1]["model"], self.client.bodies[1]["messages"][-1]["content"]),
                                 ("m2", last))
                self.agent.set_config_option("model", "m1")
                self.assertEqual(self.history()[-2]["content"], self.LEFT_OUT, "the note is there once")


class AttachmentTests(AgentTestCase):
    TEXT = "folders\n\nhi\n\nselection"
    LEFT_OUT = (TEXT + "\n[The attachments of this message were left out of the conversation: the model may not take "
                       "them.]")

    def attach(self, blocks, *script):
        """A turn with ``blocks`` attached."""
        self.start(*script, images=True, pdfs=True, models=["m1", "m2"])
        self.agent.prompt("hi", [{"type": "text", "text": "selection"}, *blocks], [{"type": "text", "text": "folders"}])
        return self.finish()

    def test_the_text_goes_first_and_then_the_attachments(self):
        self.assertEqual(self.attach([PNG, PDF], answer("I see")), "end_turn")
        content = [{"type": "text", "text": self.TEXT}, PNG_PART, PDF_PART]
        self.assertEqual(self.client.bodies[0]["messages"][1:], [{"role": "user", "content": content}])
        self.assertNotIn("/home/ana", json.dumps(self.client.bodies))
        self.assertEqual(self.history()[0]["content"], content)  # they stay in the conversation

    def test_attachments_the_server_refuses_leave_the_conversation(self):
        images = ("\nThe images were left out of the conversation, since the model may not take them. Send a message "
                  "to go on.")
        files = images.replace("images", "images and files")
        for blocks, status, text, told in (
                ([PNG], 400, "bad", images), ([PDF], 400, "bad", files), ([PNG, PDF], 422, "bad", files),
                ([PDF], 500, "Failed to parse Plano.pdf", files), ([PDF], 200, "file parts are not supported", files),
                ([PDF], 500, "down", ""), ([PDF], 429, "slow", ""), ([PDF], 401, "key", ""), ([PDF], None, "cut", "")):
            with self.subTest(status=status, text=text, blocks=len(blocks)):
                end = self.attach(blocks, ApiError(text, status))
                self.assertEqual(end.replace("\nCheck the provider's API key.", ""), text + told)
                kept = self.history()[0]["content"]
                if told:
                    self.assertEqual(kept, self.LEFT_OUT)
                else:
                    self.assertEqual(kept[1:], [PDF_PART])

    def test_the_servers_reading_of_a_file_goes_back_until_the_file_leaves(self):
        read = [{"type": "file", "file": {"hash": "h", "content": [{"type": "text", "text": "drawing"}]}}]
        self.assertEqual(self.attach([PDF], answer("One", annotations=read)), "end_turn")
        self.assertEqual(self.history()[1]["annotations"], read)
        self.agent.set_config_option("model", "m2")
        self.assertEqual(self.history()[1], {"role": "assistant", "content": "One"})

    def test_another_model_gets_no_attachments_of_the_one_before(self):
        self.assertEqual(self.attach([PNG, PDF], answer("I see")), "end_turn")
        self.agent.set_config_option("model", "m2")
        self.assertEqual(self.history()[0]["content"], self.LEFT_OUT)


class ErrorTests(AgentTestCase):
    def test_an_error_ends_the_turn_and_the_next_prompt_goes_on(self):
        def broken(on_text, cancel):
            on_text("par")
            raise ApiError("The connection ended.")

        self.assertEqual(self.ask(answer("", call("a")), broken), "The connection ended.")
        self.assertEqual(self.listener.events[-1], ("error", "The connection ended.", "session/prompt"))
        self.assertEqual(self.listener.text(), "par")
        self.assertEqual([m["role"] for m in self.history()], ["user", "assistant", "tool"])

    def test_hints(self):
        key = "\nCheck the provider's API key."
        long = "\nThe conversation may be too long for this model: start a new chat."
        for text, status, hint in (
                ("no", 401, key), ("no", 403, key), ("no", 404, ""), ("no", None, ""), ("no", 413, long),
                ("This model's maximum context length is 65536 tokens.", 400, long),
                ("the request exceeds the available context size", 400, long),
                ("prompt is too long: 210000 tokens > 200000 maximum", 400, long),
                ("Your input exceeds the context window of this model", 200, long),
                ("context canceled", 500, ""), ("Too many tokens per minute.", 429, "")):
            with self.subTest(text, status=status):
                self.assertEqual(self.ask(ApiError(text, status)), text + hint)

    def test_an_unexpected_error_of_the_worker_ends_the_turn(self):
        self.assertEqual(self.ask(RuntimeError("boom")), "MaxFCAgent had an internal error: RuntimeError: boom")
        self.history()

    def test_an_error_of_the_listener_ends_the_turn_and_the_request(self):
        stopped = threading.Event()

        def stream(on_text, cancel):
            on_text("a")
            sent.set()
            if cancel.wait(PATIENCE):
                stopped.set()
            return answer("a", cancelled=True)

        sent = threading.Event()
        self.start(stream)
        self.agent.prompt("hi")
        self.agent.poll()
        self.assertTrue(sent.wait(PATIENCE))
        self.listener.on_session_update = mock.Mock(side_effect=ValueError("view"))
        self.agent.poll()
        self.assertEqual(self.listener.ends(), ["MaxFCAgent had an internal error: ValueError: view"])
        self.assertTrue(stopped.wait(PATIENCE))
        del self.listener.on_session_update
        self.join()
        self.history()

    def test_an_error_of_the_listener_between_the_calls_keeps_the_history_valid(self):
        self.start(answer("", call("a"), call("b")))
        update, seen = self.listener.on_session_update, []

        def fails_once(session_id, changes):
            seen.append(changes)
            if len(seen) == 3:  # the end of the first call
                raise ValueError("view")
            update(session_id, changes)

        self.listener.on_session_update = fails_once
        self.agent.prompt("hi")
        self.assertEqual(self.finish(), "MaxFCAgent had an internal error: ValueError: view")
        self.assertEqual(len(self.ran), 1)
        self.assertEqual([m["content"] for m in self.history()[2:]],
                         ["done", "MaxFCAgent had an internal error: this call did not run."])


    def test_an_error_is_reported_when_the_listener_goes_on_failing(self):
        """The first error is the one shown, once, and every call gets its result."""
        self.start(answer("", call("a"), call("b"), call("c")))
        fail = mock.Mock(side_effect=ValueError("view"))
        self.agent.prompt("hi")
        self.poll_until(lambda: self.listener.tools())
        update, self.listener.on_session_update = self.listener.on_session_update, fail
        self.agent.poll()
        self.assertEqual(self.listener.ends(), ["MaxFCAgent had an internal error: ValueError: view"])
        for _ in range(3):
            self.agent.poll()
        self.assertEqual(len(self.listener.ends()), 1)
        self.listener.on_session_update = update
        self.assertEqual(len(self.history()), 5)

    def test_a_listener_that_fails_at_the_end_does_not_end_the_turn_twice(self):
        self.start(answer("a"))
        finished = self.listener.on_prompt_finished

        def fails(reason):
            finished(reason)
            raise ValueError("view")

        self.listener.on_prompt_finished = fails
        self.agent.prompt("hi")
        self.assertEqual(self.finish(), "end_turn")
        self.assertEqual(self.listener.ends(), ["end_turn"])
        self.assertEqual(self.listener.events[-1],
                         ("error", "MaxFCAgent had an internal error: ValueError: view", None))
        del self.listener.on_prompt_finished
        self.history()

    def test_an_error_whose_report_fails_is_reported_again(self):
        self.start(ApiError("no"))
        report, tries = self.listener.on_error, []

        def fails_once(message, method=None):
            tries.append(message)
            if len(tries) == 1:
                raise ValueError("view")
            report(message, method)

        self.listener.on_error = fails_once
        self.agent.prompt("hi")
        self.assertEqual(self.finish(), "no")
        self.assertEqual(tries, ["no", "no"])

    def test_a_listener_that_takes_no_error_does_not_break_the_timer(self):
        self.start(ApiError("no"))
        self.listener.on_error = mock.Mock(side_effect=ValueError("view"))
        self.agent.prompt("hi")
        with mock.patch("sys.stderr", io.StringIO()) as stderr:
            self.agent.poll()
            self.join()
            self.agent.poll()
        self.assertEqual(stderr.getvalue(), "MaxFCAgent's own agent: no; reporting it failed: ValueError: view\n")
        del self.listener.on_error
        self.history()


class CancelTests(AgentTestCase):
    def test_while_the_answer_comes(self):
        sent = threading.Event()

        def stream(on_text, cancel):
            on_text("par")
            sent.set()
            self.assertTrue(cancel.wait(PATIENCE))
            return answer("par", cancelled=True, reasoning_content="r")

        self.start(stream)
        self.agent.prompt("hi")
        self.agent.poll()
        self.assertTrue(sent.wait(PATIENCE))
        self.agent.cancel()
        self.assertEqual(self.listener.ends(), [])  # only poll() calls the listener
        self.assertEqual(self.finish(), "cancelled")
        self.assertEqual(self.history()[1:], [{"role": "assistant", "content": "par", "reasoning_content": "r"}])

    def test_before_any_text(self):
        self.start(lambda on_text, cancel: answer(cancelled=cancel.wait(PATIENCE)))
        self.agent.prompt("hi")
        self.agent.poll()
        self.agent.cancel()
        self.assertEqual(self.finish(), "cancelled")
        self.assertEqual(len(self.history()), 1)

    def test_before_the_request_nothing_is_sent(self):
        self.start()
        self.agent.prompt("hi")
        self.agent.cancel()
        self.assertEqual(self.finish(), "cancelled")
        self.assertEqual(self.client.bodies, [])
        self.history()

    def test_after_the_answer_came_and_before_its_calls(self):
        for script in (answer("", call("a"), call("b")), answer("Done"), ApiError("late")):
            self.ran.clear()
            self.start(script)
            self.agent.prompt("hi")
            self.agent.poll()
            self.join()  # the outcome waits for the next poll
            self.agent.cancel()
            self.assertEqual(self.finish(), "cancelled")
            self.assertEqual(self.ran, [])
            self.assertNotIn("late", str(self.listener.events))
            results = [m["content"] for m in self.history() if m["role"] == "tool"]
            self.assertEqual(results, [CANCELLED] * 2 if isinstance(script, Answer) and not script.message["content"]
                             else [])

    def test_between_two_tools(self):
        self.start(answer("", call("a"), call("b"), call("c")))
        self.agent.prompt("hi")
        self.poll_until(lambda: self.ran)
        self.agent.cancel()
        self.assertEqual(self.finish(), "cancelled")
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(self.listener.tools()[3:], [(0, "completed"), (1, "failed"), (2, "failed")])
        self.assertEqual([m["content"] for m in self.history()[2:]], ["done", CANCELLED, CANCELLED])

    def test_in_a_tool_it_finishes_and_no_other_starts(self):
        def tool():
            self.agent.cancel()
            self.agent.poll()  # the timer of a nested event loop
            self.assertEqual(self.listener.ends(), [])
            return ok("finished", PNG)

        self.results["call_command"] = tool
        self.assertEqual(self.ask(answer("", call("a"), call("b")), images=True), "cancelled")
        self.assertEqual(len(self.ran), 1)
        messages = self.history()
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "tool", "tool", "user"])
        self.assertTrue(messages[2]["content"].startswith("finished"))
        self.assertEqual(messages[3]["content"], CANCELLED)

    def test_in_the_last_tool_nothing_more_is_asked(self):
        self.results["call_command"] = lambda: self.agent.cancel() or ok()
        self.assertEqual(self.ask(answer("", call("a"))), "cancelled")
        self.assertEqual(len(self.client.bodies), 1)
        self.assertEqual(self.history()[-1]["content"], "done")

    def test_without_a_turn_it_does_nothing(self):
        self.start(answer("a"))
        self.agent.cancel()
        self.agent.cancel_permissions()
        self.agent.poll()
        self.assertEqual(self.listener.events, [])
        self.agent.prompt("hi")
        self.assertEqual(self.finish(), "end_turn")


class ReentryTests(AgentTestCase):
    def test_a_poll_inside_a_tool_does_nothing(self):
        depth = []

        def tool():
            self.assertEqual(depth, [])
            depth.append(1)
            before = len(self.listener.events)
            for _ in range(5):
                self.agent.poll()
            self.assertEqual((len(self.listener.events), len(self.client.bodies)), (before, 1))
            depth.pop()
            return ok()

        self.results["call_command"] = tool
        self.assertEqual(self.ask(answer("", call("a"), call("b")), answer("ok")), "end_turn")
        self.assertEqual(len(self.ran), 2)
        self.history()

    def test_a_poll_inside_the_listener_does_nothing(self):
        self.start(answer("a", call("a")), answer("b"))
        update = self.listener.on_session_update
        self.listener.on_session_update = lambda *args: (self.agent.poll(), update(*args))
        self.agent.prompt("hi")
        self.assertEqual(self.finish(), "end_turn")
        self.assertEqual((self.listener.text(), len(self.ran)), ("ab", 1))
        self.history()


class CloseTests(AgentTestCase):
    def test_a_late_result_of_the_worker_is_ignored(self):
        started, go, asked = threading.Event(), threading.Event(), []

        def stream(on_text, cancel):
            asked.append(cancel)
            started.set()
            go.wait(PATIENCE)  # a request that ends late, cancelled or not
            on_text("late")
            return answer("late", call("a"))

        self.start(stream)
        self.agent.prompt("hi")
        self.agent.poll()
        self.assertTrue(started.wait(PATIENCE))
        self.agent.close()
        self.assertTrue(self.agent.closed and asked[0].cancelled)
        go.set()
        self.join()
        self.agent.poll()
        self.agent.cancel()
        self.agent.close()
        self.assertEqual((self.listener.events, self.ran), ([], []))

    def test_inside_a_tool(self):
        self.results["call_command"] = lambda: self.agent.close() or ok()
        self.start(answer("", call("a"), call("b")))
        self.agent.prompt("hi")
        self.poll_until(lambda: self.ran)
        events = len(self.listener.events)
        for _ in range(5):
            self.agent.poll()
        self.assertEqual((len(self.ran), len(self.listener.events), len(self.client.bodies)), (1, events, 1))
        self.assertEqual(self.listener.tools(), [(0, "pending"), (1, "pending")])

    def test_inside_the_listener(self):
        self.start(answer("a", call("a")))
        self.listener.on_session_update = lambda *args: (self.listener.note("update", *args), self.agent.close())
        self.agent.prompt("hi")
        self.poll_until(lambda: self.agent.closed)
        self.agent.poll()
        self.assertEqual((len(self.listener.events), self.ran), (1, []))

    def test_a_request_under_way_does_not_keep_the_program_running(self):
        code = ("import sys, threading; sys.path.insert(0, %r)\n"
                "from freecad.maxfcagent.acp.client import AcpListener\n"
                "from freecad.maxfcagent.chat.api_agent import ApiAgent\n"
                "reached = threading.Event()\n"
                "class Client:\n"
                "    def chat(self, *args):\n"
                "        reached.set()\n"
                "        threading.Event().wait()\n"
                "agent = ApiAgent(Client(), 'm', [], None, AcpListener())\n"
                "agent.initialize(); agent.new_session('/tmp', []); agent.prompt('hi'); agent.poll()\n"
                "assert reached.wait(20)\n"
                "agent.close(); print('end')\n") % REPO
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,  # nosec B603
                              timeout=PATIENCE * 2)
        self.assertEqual((done.stdout, done.returncode), ("end\n", 0), done.stderr)


class LoopbackTests(loopback.ApiTestCase):
    """The whole way, with the real ApiClient and a server on 127.0.0.1."""

    join = staticmethod(AgentTestCase.join)
    check = AgentTestCase.check

    def test_the_largest_attachments(self):
        """An image and a PDF at the controller's limits: some 32 MB of JSON."""
        server = self.serve(loopback.OK)
        listener = Listener()
        agent = ApiAgent(self.client(server), "m1", TOOLS, None, listener, images=True, pdfs=True)
        self.addCleanup(agent.close)
        agent.initialize()
        agent.new_session("/tmp", [], "You are in FreeCAD.")  # nosec B108
        image, pdf = ("A" * (-(-size // 3) * 4) for size in (IMAGE_MAX_BYTES, PDF_MAX_BYTES))
        agent.prompt("hi", [dict(PNG, data=image), {"type": "resource", "resource": dict(PDF["resource"], blob=pdf)}])
        for _ in range(1000):
            agent.poll()
            if listener.ends():
                break
            self.join()
        self.assertEqual((listener.ends(), listener.text()), (["end_turn"], "ok"))
        content = json.loads(server.requests[0].partition(b"\r\n\r\n")[2])["messages"][1]["content"]
        # assertTrue: a failure must not print them
        self.assertTrue(content[1]["image_url"]["url"] == "data:image/png;base64," + image)
        self.assertTrue(content[2]["file"]["file_data"] == "data:application/pdf;base64," + pdf)

    def test_two_rounds_of_tools(self):
        def round_of(call_id, query):
            return loopback.chunked(
                loopback.delta(reasoning_content="think " + call_id), loopback.delta(content="Step " + call_id + ". "),
                loopback.tool(index=0, id=call_id, function={"name": "find_commands", "arguments": '{"query": '}),
                loopback.tool(index=0, function={"arguments": '"%s"}' % query}), loopback.delta("tool_calls"),
                loopback.DONE)

        server = self.serve(round_of("a", "box"), round_of("b", "pad"),
                            loopback.chunked(loopback.delta(content="Done"), loopback.delta("stop"), loopback.DONE))
        listener, ran = Listener(), []
        agent = ApiAgent(self.client(server), "m1", TOOLS,
                         lambda name, arguments: ran.append((name, arguments)) or ok("result ñ"), listener)
        self.addCleanup(agent.close)
        agent.initialize()
        agent.new_session("/tmp", [], "You are in FreeCAD.")  # nosec B108
        agent.prompt("hi")
        for _ in range(1000):
            agent.poll()
            if listener.ends():
                break
            self.join()
        self.assertEqual((listener.ends(), listener.text()), (["end_turn"], "Step a. Step b. Done"))
        self.assertEqual(ran, [("find_commands", {"query": "box"}), ("find_commands", {"query": "pad"})])
        body = json.loads(server.requests[-1].partition(b"\r\n\r\n")[2])
        self.check(body["messages"])
        self.assertEqual([m["role"] for m in body["messages"]],
                         ["system", "user", "assistant", "tool", "assistant", "tool"])
        self.assertEqual((body["messages"][2]["reasoning_content"], body["messages"][3]["content"], body["stream"]),
                         ("think a", "result ñ", True))


if __name__ == "__main__":
    unittest.main()
