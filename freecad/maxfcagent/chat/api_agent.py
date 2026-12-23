# SPDX-License-Identifier: LGPL-3.0-only
"""MaxFCAgent's own agent for a model behind an OpenAI-compatible API (S7, odd/tasks/agent-config.md), without Qt or
FreeCAD: it keeps the conversation and runs the loop of one prompt, request, tool calls, request, until an answer
without calls.

``ApiAgent`` has the part of ``AcpClient`` that ``ChatController`` uses, and tells its ``AcpListener`` the same things.
Every method is for the main thread. A request runs on a thread of its own, which only fills a queue; ``poll()``, which
the owner calls from a timer, takes from it, and it alone calls the listener and runs the tools. A tool may spin an
event loop: a ``poll()`` inside another one does nothing, and ``cancel()`` and ``close()`` are safe there.

What the server sends is untrusted. The conversation is always one the server takes back: each tool call has one
result, and a call's id, name or arguments that would make it refuse every later request are replaced.
"""

import collections
import json
import queue
import re
import secrets
import sys
import threading
import urllib.parse

from ..acp.client import MCP_SERVER_NAME, PROTOCOL_VERSION, AcpError
from ..i18n import translate
from .api_client import ApiError, Cancel

MAX_ROUNDS = 50  # of tool calls in one prompt: each is a paid request, and a model may repeat itself for ever
MAX_RESULT = 50000  # characters of a tool result sent to the model: some 15,000 tokens, paid again in each request
MAX_QUOTE = 300  # characters of the model's own text quoted back to it or shown as a tool's title

# Finish reasons of an answer that is not whole, as ACP stop reasons, and those of one that is; any other is an error
_CUT = {"length": "max_tokens", "content_filter": "refusal"}
_WHOLE = ("tool_calls", "function_call", "stop", "end_turn", "eos", "eos_token", "stop_sequence", None)
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # the names OpenAI's API accepts
_TOO_LONG = re.compile(r"context.{0,20}(length|window|size)|(prompt|input|request) is too (long|large)", re.IGNORECASE)

# How a server says that the model takes no pictures or files; the statuses are also those of other refusals of the
# content
_REFUSED_STATUSES = (400, 404, 413, 415, 422)
_REFUSED_WORDS = re.compile(r"image|\bvision|multi-?modal|\bpdf|\bfile[ _-]?(?:data|input|part|pars|content|type)",
                            re.IGNORECASE)

_IMAGES_ABOVE = {"type": "text", "text": "The images of the tool results above, in order:"}
_LEFT_OUT = {"type": "text", "text": "[They were left out of the conversation: the model may not take images.]"}
_ATTACHMENTS_LEFT_OUT = {"type": "text", "text": "[The attachments of this message were left out of the conversation: "
                                                 "the model may not take them.]"}

_Call = collections.namedtuple("_Call", "id shown name arguments problem")  # problem: why it cannot run, or None


class _Turn:
    def __init__(self):
        self.cancel = Cancel()
        self.inbox = None  # what the request under way gives: texts, then its Answer or exception
        self.calls = collections.deque()  # the calls of the last answer without a result yet
        self.images = []  # the pictures in the results of this round
        self.rounds = 0


def _quote(text):
    return text if len(text) <= MAX_QUOTE else text[:MAX_QUOTE] + "…"


def _data_url(mime, data):
    return "data:%s;base64,%s" % (mime, data)


def _part(block):
    """The content part of an ACP ``image`` block or, for a PDF, of a ``resource`` one, whose path stays here: only the
    name goes."""
    if block["type"] == "image":
        return {"type": "image_url", "image_url": {"url": _data_url(block["mimeType"], block["data"])}}
    resource = block["resource"]
    name = urllib.parse.unquote(urllib.parse.urlsplit(resource["uri"]).path.rpartition("/")[2])
    return {"type": "file", "file": {"filename": name, "file_data": _data_url(resource["mimeType"], resource["blob"])}}


def _not_json(constant):
    raise ValueError("%s is not JSON" % constant)


def _internal(exc):
    return translate("MaxFCAgent", "MaxFCAgent had an internal error: %s") % ("%s: %s" % (type(exc).__name__, exc))


def _error_text(error):
    """An ApiError's text and, when it helps, what to do."""
    text = str(error)
    if error.status in (401, 403):
        return text + "\n" + translate("MaxFCAgent", "Check the provider's API key.")
    if error.status == 413 or _TOO_LONG.search(text):
        return text + "\n" + translate("MaxFCAgent", "The conversation may be too long for this model: start a new "
                                                     "chat.")
    return text


def _request(client, body, cancel, inbox):
    """The worker thread: one request, which holds nothing of the agent."""
    try:
        outcome = client.chat(body, inbox.put, cancel)
    except Exception as exc:
        outcome = exc
    inbox.put(outcome)


class ApiAgent:
    """One session with ``model`` through ``client``, an ``ApiClient``.

    ``tools`` are MCP tool definitions (``name``, ``description``, ``inputSchema``), and ``run_tool(name, arguments)``
    returns an MCP CallToolResult; what it raises becomes an error the model reads. ``models`` are the ids offered by
    the model selector. ``images``: the provider accepts pictures; without it leave out the tools that only give one.
    ``pdfs``: its server takes PDF files.

    ``model`` is the one the next request goes to, ``server`` the address it goes to, as text for the user."""

    def __init__(self, client, model, tools, run_tool, listener, models=(), images=False, pdfs=False):
        self._client, self.model, self._run_tool, self._listener = client, model, run_tool, listener
        self.models = list(models) if model in models else [model, *models]
        self._names = [tool["name"] for tool in tools]
        self._tools = [{"type": "function", "function": {
            "name": tool["name"], "description": tool["description"], "parameters": tool["inputSchema"]}}
            for tool in tools]
        self._images, self._pdfs = images, pdfs
        self._messages = []
        self._events = collections.deque()  # (listener method, arguments...) for the next poll
        self._turn = None
        self._polling = False
        self._shown = 0  # tool calls so far: the server's ids may repeat, those of the transcript may not
        self.session_id = None
        self.closed = False

    @property
    def server(self):
        return self._client.server

    @property
    def busy(self):
        """Whether ``poll()`` has something to do, or may have soon."""
        return self._turn is not None or bool(self._events)

    # What ChatController calls

    def initialize(self):
        prompt = {name: True for name, holds in (("image", self._images), ("embeddedContext", self._pdfs)) if holds}
        self._events.append(("on_initialized", {"protocolVersion": PROTOCOL_VERSION, "agentCapabilities": {
            "promptCapabilities": prompt, "sessionCapabilities": {"systemPrompt": {}}}}))

    def new_session(self, cwd, mcp_servers, system_prompt=None, meta=None):
        """Only ``system_prompt`` counts: the tools are those given to the agent, and they need no folder."""
        if system_prompt:
            self._messages.append({"role": "system", "content": system_prompt})
        self.session_id = "api"
        self._tell_config()
        self._events.append(("on_session_created", self.session_id))

    def prompt(self, text, extra_blocks=(), leading_blocks=()):
        """Start a turn. The blocks are ACP text blocks and, in ``extra_blocks``, also those of the attachments that
        were advertised, which go after the text. AcpError when the agent cannot take a prompt."""
        if self.closed or self.session_id is None or self._turn is not None:
            raise AcpError("the agent has no open session or is still answering")
        content = "\n\n".join([*(block["text"] for block in leading_blocks), text,
                               *(block["text"] for block in extra_blocks if block["type"] == "text")])
        attached = [_part(block) for block in extra_blocks if block["type"] != "text"]
        if attached:
            content = [{"type": "text", "text": content}, *attached]
        self._messages.append({"role": "user", "content": content})
        self._turn = _Turn()

    def set_config_option(self, config_id, value):
        """The only option is the model, for the next request. Another one may not take the pictures and files so
        far."""
        if value != self.model:
            self._drop_attachments()
        self.model = value
        self._tell_config()

    def cancel(self):
        """End the request under way, and start no other tool; ``poll()`` then ends the turn as cancelled."""
        if self._turn is not None:
            self._turn.cancel.cancel()

    def cancel_permissions(self):
        """This agent asks for none."""

    # What its owner calls

    def poll(self):
        """Do what there is to do, without waiting: at most one tool runs in each call, so that the window stays
        alive between two."""
        if self._polling or self.closed:
            return
        self._polling = True
        try:
            while self._events:
                self._emit(*self._events.popleft())
            if self._turn is not None:
                self._step(self._turn)
        except Exception as exc:  # a bug here must not take FreeCAD down, nor leave the turn without an end
            self._fail(_internal(exc))
        finally:
            self._polling = False

    def close(self):
        """Drop everything; the listener is not called again. A request under way ends on its own, unheard."""
        self.closed = True
        self.cancel()
        self._turn = None
        self._events.clear()
        self._messages = []

    # Internals

    def _emit(self, name, *arguments):
        if not self.closed:
            getattr(self._listener, name)(*arguments)

    def _update(self, session_update, **fields):
        self._emit("on_session_update", self.session_id, {"sessionUpdate": session_update, **fields})

    def _tell_config(self):
        self._events.append(("on_config_options", [{
            "id": "model", "name": translate("MaxFCAgent", "Model"), "category": "model", "type": "select",
            "currentValue": self.model, "options": [{"value": name, "name": name} for name in self.models]}]))

    def _step(self, turn):
        if turn.inbox is not None:
            self._receive(turn)
        elif turn.cancel.cancelled:
            self._end("cancelled")
        elif turn.calls:
            self._run(turn)
        elif turn.rounds >= MAX_ROUNDS:
            self._fail(translate("MaxFCAgent", "The model was stopped after %d rounds of tool calls in one turn. Send "
                                               "a message to let it go on.") % turn.rounds)
        else:
            body = {"model": self.model, "messages": list(self._messages)}
            if self._tools:
                body["tools"] = self._tools
            turn.inbox = queue.SimpleQueue()
            threading.Thread(target=_request, args=(self._client, body, turn.cancel, turn.inbox),
                             name="MaxFCAgent API request", daemon=True).start()

    def _receive(self, turn):
        """Take what the request gave so far."""
        items = [turn.inbox.get() for _ in range(turn.inbox.qsize())]  # no other thread takes from it
        outcome = items.pop() if items and not isinstance(items[-1], str) else None
        if items:
            self._update("agent_message_chunk", content={"type": "text", "text": "".join(items)})
        if outcome is None or self.closed:  # the listener may have closed it
            return
        turn.inbox = None
        if isinstance(outcome, Exception):
            if turn.cancel.cancelled:
                self._end("cancelled")
            elif isinstance(outcome, ApiError):
                text = _error_text(outcome)
                refused = outcome.status in _REFUSED_STATUSES or _REFUSED_WORDS.search(str(outcome))
                dropped = self._drop_attachments() if refused else ()  # else every later request would be refused too
                if "file" in dropped:
                    text += "\n" + translate("MaxFCAgent", "The images and files were left out of the conversation, "
                                                           "since the model may not take them. Send a message to go "
                                                           "on.")
                elif dropped:
                    text += "\n" + translate("MaxFCAgent", "The images were left out of the conversation, since the "
                                                           "model may not take them. Send a message to go on.")
                self._fail(text)
            else:
                self._fail(_internal(outcome))
            return
        message, reason = dict(outcome.message), outcome.finish_reason
        calls = message.pop("tool_calls", None)
        if calls and reason in _WHOLE:
            turn.calls = collections.deque(self._checked(calls))
            message["tool_calls"] = calls = [
                {"id": call.id, "type": "function", "function": {
                    "name": call.name if _NAME.fullmatch(call.name) else "invalid_name",
                    "arguments": "{}" if call.arguments is None else raw["function"]["arguments"].strip() or "{}"}}
                for call, raw in zip(turn.calls, calls)]
            turn.rounds += 1
        if message["content"] or turn.calls:  # some servers refuse an empty message
            self._messages.append(message)
        if reason not in _WHOLE and reason not in _CUT and not turn.cancel.cancelled:
            self._fail(translate("MaxFCAgent", "The server ended the answer before it was whole: %s.")
                       % self._client.shown(reason))
        elif not turn.calls:
            self._end(_CUT.get(reason, "end_turn"))
        for call in list(turn.calls):
            self._update("tool_call", toolCallId=call.shown, title=_quote("mcp__%s__%s" % (MCP_SERVER_NAME, call.name)),
                         kind="other", status="pending", rawInput=call.arguments or {})

    def _checked(self, calls):
        """The ``_Call`` of each of the server's tool calls."""
        ids = set()
        for item in calls:
            self._shown += 1
            shown, name, text = "call-%d" % self._shown, item["function"]["name"], item["function"]["arguments"]
            call_id = "call_" + secrets.token_hex(12) if item["id"] in ids else item["id"]
            ids.add(call_id)
            problem = None
            try:
                # some models send nothing for no arguments
                arguments = json.loads(text, parse_constant=_not_json) if text.strip() else {}
            except (ValueError, RecursionError):
                arguments = None
            if not isinstance(arguments, dict):
                arguments = None
                problem = "the arguments are not a JSON object: " + _quote(text)
            if name not in self._names:
                problem = "there is no tool named %r. The tools are: %s." % (_quote(name), ", ".join(self._names))
            yield _Call(call_id, shown, name, arguments, problem)

    def _run(self, turn):
        """Run the next call, or tell the model why not."""
        call = turn.calls[0]
        if call.problem:
            text, failed = "nothing ran: " + call.problem, True
        else:
            try:
                result = self._run_tool(call.name, call.arguments)
                text, failed = self._read(turn, result), bool(result.get("isError"))
            except BaseException as exc:  # SystemExit too: else the call would stay the next one for ever
                text, failed = "%s: %s" % (type(exc).__name__, exc), True
        if len(text) > MAX_RESULT:
            text = text[:MAX_RESULT] + "\n[Cut: these are the first %d of %d characters. Ask for less.]" % (
                MAX_RESULT, len(text))
        self._answer(turn, "Error: " + text if failed else text, failed)
        if not turn.calls:
            self._show_images(turn)

    def _read(self, turn, result):
        """The text of a CallToolResult for the model; its pictures are kept for the end of the round."""
        lines, pictures = [], 0
        for part in result["content"]:
            if part["type"] == "text":
                lines.append(part["text"])
            elif part["type"] == "image":
                pictures += 1
                if self._images:
                    turn.images.append({"type": "image_url", "image_url": {
                        "url": _data_url(part["mimeType"], part["data"])}})
        if pictures:
            lines.append("[The image is in the next user message.]" if self._images else
                         "[The image is left out: this model gets no images.]")
        return "\n".join(lines)

    def _answer(self, turn, text, failed):
        """Give the first call its result."""
        call = turn.calls.popleft()
        self._messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
        self._update("tool_call_update", toolCallId=call.shown, status="failed" if failed else "completed")

    def _show_images(self, turn):
        if turn.images:
            only_note = turn.images == [_LEFT_OUT]
            self._messages.append({"role": "user", "content":
                                   _IMAGES_ABOVE["text"] + "\n" + _LEFT_OUT["text"] if only_note else
                                   [_IMAGES_ABOVE, *turn.images]})
            turn.images = []

    def _drop_attachments(self):
        """Put a note in the place of the conversation's pictures and files, those waiting for the end of the round
        included; the types of the parts that went."""
        found = set()
        if self._turn is not None and self._turn.images:
            self._turn.images = [_LEFT_OUT]
            found.add("image_url")
        for index, message in enumerate(self._messages):
            if "annotations" in message:  # the text of a file, as the server read it
                message = self._messages[index] = {
                    name: value for name, value in message.items() if name != "annotations"}
            content = message["content"]
            if isinstance(content, list):  # a new message: a request under way may be reading the old one
                note = _LEFT_OUT if content[0] is _IMAGES_ABOVE else _ATTACHMENTS_LEFT_OUT
                texts = [part["text"] for part in [*content, note] if part["type"] == "text"]
                self._messages[index] = dict(message, content="\n".join(dict.fromkeys(texts)))
                found.update(part["type"] for part in content if part["type"] != "text")
        return found

    def _settle(self, text):
        """Forget the turn, once each call without a result has ``text`` as its own."""
        turn = self._turn
        if turn is not None:
            while turn.calls:
                self._answer(turn, text, True)
            self._show_images(turn)
            self._turn = None

    def _end(self, reason):
        if self._turn.cancel.cancelled:
            reason = "cancelled"
        self._settle("Cancelled by the user: this call did not run.")
        self._emit("on_prompt_finished", reason)

    def _fail(self, text):
        """End the turn, if there is one, with an error. The listener may be what failed, and may fail again: the
        turn still ends, and the error is told once more before it is given up."""
        self.cancel()  # its request may still be under way
        method = None if self._turn is None else "session/prompt"  # a turn that has ended does not end again
        while self._turn is not None:
            try:
                self._settle("MaxFCAgent had an internal error: this call did not run.")
            except Exception:
                pass  # ``text`` tells of an error already; each pass settles at least one call
        for _ in range(2):
            try:
                self._emit("on_error", text, method)
                return
            except Exception as exc:
                problem = exc
        print("MaxFCAgent's own agent: %s; reporting it failed: %s: %s" % (text, type(problem).__name__, problem),
              file=sys.stderr)
