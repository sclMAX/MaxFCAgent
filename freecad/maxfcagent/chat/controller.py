# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's logic without Qt: agent process, ACP session, turn, permissions and transcript.

A thin PySide dock (dock.py) is the ``view`` and supplies a transport that runs the agent process
on the Qt main thread. Everything here runs on that thread too: the transport delivers the agent's
output by calling back into the controller, never from another thread.

The transport interface (``make_transport(on_stdout, on_stderr, on_exit)`` returns one per process):

- ``start(program, args, cwd, env)`` launches the agent with exactly the ``env`` variables (a dict);
  ``write(bytes)`` feeds its stdin (raises ``OSError`` on failure); ``terminate()`` stops it and returns once it
  is gone (no-op if it is), except when called from inside one of the transport's own callbacks: then it may
  finish on the next event-loop pass. The controller forgets the transport after ``terminate()``.
- ``on_stdout(bytes)`` and ``on_stderr(bytes)`` deliver its output; ``on_exit(reason)`` reports that
  it exited or could not start.

``capture()`` returns PNG bytes of the active 3D view as the user sees it, or raises (a ToolError says why).

The view is told what changed: ``transcript_changed()``, ``permissions_changed()``, ``attachments_changed()``
(re-read ``attachments``), ``config_changed()`` (re-read ``config_options`` or ``config_option(category)``) and
``state_changed()`` (re-read ``can_send``, ``can_stop``, ``can_undo``, ``can_attach``, ``busy_since``,
``providers``, ``provider`` and ``granted_folders``).

The session works in ``session_cwd()``, the saved active document's folder; when that is None, in a new folder
from ``new_session_folder()`` (S4a), kept in ``session_folder``.

With a ``providers`` source (``chat/providers.py`` or a stand-in with ``available()``, ``saved()``,
``save(provider_id)`` and ``web_enabled(provider_id)``) the agent command is the chosen provider's; without one it is
``agent_command()``. An agent whose web is not enabled starts as ``web_switch.turn_off`` says.

With a ``sandbox(argv, cwd, bridge_file, provider_id)`` decision (``chat/sandbox.py`` ``for_chat``) the agent runs
the argv it returns, and its info line, if any, is shown; a ChatError it raises is shown and nothing starts. Its
third value, a callable or None, is called once when that agent is dropped (after its process is terminated).

A provider whose entry has ``kind: "api"`` (S7, odd/tasks/agent-config.md) has no ``argv``: MaxFCAgent's own agent
answers, inside FreeCAD, without a process, the sandbox, the bridge or an MCP server.
``make_api_agent(provider, listener)`` returns the ``ApiAgent`` of that entry, or raises (a ChatError, a KeyStoreError
or an ApiError says why). ``make_api_transport(agent)`` returns what runs it: ``start()``, and ``terminate()``, which
closes the agent. It must call the agent only on this thread, and never inside another tool call.

``may_start(provider)`` is asked at every start, whoever asked for it: False starts nothing, and the transcript says so.
"""

import base64
import datetime
import json
import os
import pathlib
import time

from .. import mcp_http, path_policy, skill_index
from ..acp.client import (MCP_SERVER_NAME, PROTOCOL_VERSION, AcpError, AcpListener, AcpClient,
                          maxfcagent_mcp_http_server, maxfcagent_mcp_server)
from ..errors import ToolError
from ..i18n import QT_TRANSLATE_NOOP, translate
from . import web_switch
from .agent_env import agent_environment, codex_config
from .api_client import ApiError
from .keyring_store import KeyStoreError
from .providers import (  # noqa: F401 (re-exported: dock.py and the tests import them from here)
    ALLOWED_MODES, PREF_AGENT_COMMAND, PREF_GROUP, ChatError, choose_provider, is_custom, read_agent_preference,
    resolve_command, session_meta)

STDERR_TAIL_LINES = 20
# The option categories whose picks are saved in the preferences (S8 of followups-3): the model and the effort.
SAVED_CATEGORIES = ("model", "thought_level")
STDERR_TAIL_CHARS = 2000
MB = 1024 * 1024
# Claude's API refuses an image over 5 MB, measured on its base64 data, which is 4/3 of the file.
IMAGE_MAX_BYTES = 5 * MB * 3 // 4
# Claude's API takes requests up to 32 MB and a PDF travels as base64 (4/3 of the file): a 20 MB PDF is about
# 28 MB encoded, which leaves room for the rest of the conversation.
PDF_MAX_BYTES = 20 * MB
# kind -> (the promptCapabilities flag its ACP block needs, size limit, what the size message calls it); the
# what is marked for the catalog here and translated where the message is built
ATTACHMENT_KINDS = {"image": ("image", IMAGE_MAX_BYTES, QT_TRANSLATE_NOOP("MaxFCAgent", "an image")),
                    "pdf": ("embeddedContext", PDF_MAX_BYTES, QT_TRANSLATE_NOOP("MaxFCAgent", "a PDF"))}
FILE_KINDS = {".pdf": "pdf", ".png": "image", ".jpg": "image", ".jpeg": "image"}
IMAGE_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))
# Marked for the catalog here, translated where the message is built
CAPABILITY_NAMES = {"image": QT_TRANSLATE_NOOP("MaxFCAgent", "images"),
                    "embeddedContext": QT_TRANSLATE_NOOP("MaxFCAgent", "embedded files")}
# Told to the agent at the start of every session: as its system prompt when it advertises
# sessionCapabilities.systemPrompt, else as a text block before the user's first message. Without it an agent
# with other CAD MCP servers in its own config may model outside FreeCAD. It ends with the core skill index, as the
# MCP server's initialize instructions do.
AGENT_CONTEXT = (
    "You are running inside the user's open FreeCAD session, in the MaxFCAgent chat dock. To inspect or change "
    "the user's model, use only the maxfcagent MCP tools: start with find_commands and the skill_reference "
    "command. When a FreeCAD document is open, work in it. When no FreeCAD document is open, ask the user before "
    "creating one: offer to create a new document or to let them open an existing file, and create it with "
    "document.create only after the user agrees. Any other CAD tools or MCP servers you may have work outside "
    "this FreeCAD session and are not for the user's model. The user's FreeCAD selection and attachments come "
    "with each message.\n\n" + skill_index.index_text())
# Leads the first prompt after the user gave folders to the chat (S5, odd/tasks/agent-config.md); then their list.
GRANT_CONTEXT = ("The user gave this chat access to these folders; the maxfcagent tools may now read and write in them "
                 "until the chat ends:\n")
# The providers whose own tools write no files, sandbox or not (docs/security.md, "The agent's own tools")
READING_PROVIDERS = ("claude", "codex")
# claude-agent-acp titles an MCP tool call with its tool name; this one runs a FreeCAD command named in its
# "command" argument.
CALL_COMMAND_TOOL = "mcp__maxfcagent__call_command"


def _call_command_arguments(title, raw_input):
    """The arguments of a call to MaxFCAgent's call_command tool, or None for any other tool call.

    Each agent reports MCP calls its own way (odd/spikes/phase5-http-mcp.md): Claude titles them
    ``mcp__<server>__<tool>`` with the arguments as rawInput, Codex sends rawInput
    ``{server, tool, arguments}`` and Antigravity ``{ServerName, ToolName, Arguments}``.
    """
    if title == CALL_COMMAND_TOOL:
        return raw_input
    for server, tool, arguments in (("server", "tool", "arguments"), ("ServerName", "ToolName", "Arguments")):
        if (raw_input.get(server) == MCP_SERVER_NAME and raw_input.get(tool) == "call_command"
                and isinstance(raw_input.get(arguments), dict)):
            return raw_input[arguments]
    return None


def session_cwd():
    """The active document's folder if it was saved, else None."""
    import FreeCAD as App

    doc = App.ActiveDocument
    path = getattr(doc, "FileName", "") if doc is not None else ""
    return os.path.dirname(os.path.abspath(path)) if path else None


def new_session_folder(home=None, now=datetime.datetime.now):
    """Create and return a new ``<home>/MaxFCAgent/<YYYY-MM-DD_HH-MM-SS>`` folder (local time ``now()``; ``-2``,
    ``-3``... when the name is taken). ``home`` defaults to the user's home; MaxFCAgent is created when missing."""
    root = os.path.join(home or os.path.expanduser("~"), "MaxFCAgent")
    os.makedirs(root, exist_ok=True)
    stamp = now().strftime("%Y-%m-%d_%H-%M-%S")
    path, number = os.path.join(root, stamp), 1
    while True:
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            number += 1
            path = os.path.join(root, "%s-%d" % (stamp, number))


def selection_blocks(selection):
    """The ACP text block describing ``Gui.Selection.getSelectionEx()`` items; none for no selection."""
    lines = []
    for item in selection:
        line = "- document %s, object %s (label %s)" % (
            json.dumps(item.DocumentName, ensure_ascii=False), json.dumps(item.ObjectName, ensure_ascii=False),
            json.dumps(item.Object.Label, ensure_ascii=False))
        subs = [s for s in item.SubElementNames if s]
        if subs:
            line += ", subelements: " + ", ".join(subs)
        lines.append(line)
    if not lines:
        return []
    return [{"type": "text", "text": "Current FreeCAD selection (context for this message):\n" + "\n".join(lines)}]


def summarize_selection(selection):
    """The first selected object's name and subelements, and how many more objects: "Pad001 · Face6, Edge2 +1";
    "" for no selection. Names, not labels: what ``selection_blocks`` gives the agent to address them."""
    if not selection:
        return ""
    first = selection[0]
    summary = first.ObjectName
    subs = [s for s in first.SubElementNames if s]
    if subs:
        summary += " · " + ", ".join(subs)
    if len(selection) > 1:
        summary += " +%d" % (len(selection) - 1)
    return summary


def _flat_values(options):
    """A select option's values, with grouped values flattened in order."""
    values = []
    for item in options if isinstance(options, list) else ():
        if isinstance(item, dict) and isinstance(item.get("options"), list):
            values += [value for value in item["options"] if isinstance(value, dict)]
        elif isinstance(item, dict):
            values.append(item)
    return values


def _offers(option, value):
    """``value`` is one of the select ``option``'s values. Boolean options are not offered to the client:
    it does not advertise ``sessionCapabilities.configOptions.boolean``."""
    return (option.get("type") == "select" and isinstance(value, str)
            and value in [v.get("value") for v in _flat_values(option.get("options"))])


class ChatController(AcpListener):
    """One chat: at most one agent process and session at a time, and at most one running turn."""

    def __init__(self, view, make_transport, start_bridge, agent_command, session_cwd, selection, turns, capture,
                 providers=None, new_session_folder=new_session_folder, sandbox=None, make_api_agent=None,
                 make_api_transport=None, may_start=None):
        self._view = view
        self._sandbox = sandbox
        self._make_api_agent, self._make_api_transport = make_api_agent, make_api_transport
        self._may_start = may_start
        self._api_provider = None  # the entry of the provider in use when it is an API, else None
        self._new_session_folder = new_session_folder
        self.session_folder = None  # the folder new_session_folder made for this session; None: the document's
        self._provider_source = providers
        self.providers = []  # offered providers, {"id", "name", "argv"} or an API's, as of the last start
        self.provider = None  # the id of the provider in use
        self.config_options = []  # the session's config options, as the agent last sent them
        self.busy_since = None  # time.monotonic() when the running turn started
        self._picks = {}  # provider id -> {config id: value the user picked}, for the dock's lifetime (model and effort
        # also saved, S8)
        self._unsaved = {}  # config id -> model or effort pick to save once the agent answers it as current (S2)
        self._rest_after_model = False  # the replayed model was sent; the other picks wait for its answer (S1)
        self._capture = capture
        self._make_transport = make_transport
        self._start_bridge = start_bridge
        self._agent_command = agent_command
        self._session_cwd = session_cwd
        self._selection = selection
        self._turns = turns
        self.transcript = []  # entries: {"kind": user|agent|tool|error|info, ...}, oldest first
        self.permissions = {}  # agent request id -> {"title": str, "options": [ACP permission options]}
        # pending attachments, in order: {"name", "mimeType", "capability", "block": the ACP content block}
        self.attachments = []
        self.prompt_capabilities = {}  # the agent's agentCapabilities.promptCapabilities from initialize
        self._tools = {}  # tool call id -> its transcript entry
        self._generation = 0  # bumped whenever a process is dropped; stale callbacks carry an older one
        self._transport = None
        self._client = None
        self._cwd = None
        self._bridge_file = None
        self._mcp_http = None  # the in-FreeCAD MCP server over HTTP while this session uses it
        self._sandbox_stop = None  # ends what the sandbox decision started for this agent (Antigravity's keyring proxy)
        self.mcp_transport = None  # "http" or "stdio": how this session's agent reaches the MaxFCAgent tools
        self._stderr = ""
        self._turn_running = False
        self._finished_turn = False
        self._context_pending = False  # AGENT_CONTEXT still has to lead this session's first prompt
        self._sandboxed = False  # this session's agent runs in the sandbox
        self._web_off = False  # this session's agent was started with its web switch off
        self._await_policy_warning = False  # Gemini got the policy that turns its web off and may still refuse it
        self._untold_grants = []  # folders the user gave to this session that no prompt has told the agent of yet

    # State the view reads

    @property
    def running(self):
        """An agent process is running (or starting)."""
        return self._transport is not None

    @property
    def can_send(self):
        client = self._client
        return client is not None and not client.closed and client.session_id is not None and not self._turn_running

    @property
    def can_stop(self):
        return self._turn_running

    @property
    def can_undo(self):
        return self._finished_turn and not self._turn_running

    @property
    def can_attach(self):
        """A session is up, so the agent's prompt capabilities are known."""
        client = self._client
        return client is not None and not client.closed and client.session_id is not None

    @property
    def session(self):
        """What tells this chat's session from another: New chat replaces it."""
        return self._generation

    @property
    def granted_folders(self):
        """The folders the user gave to this session."""
        return path_policy.session_grants()

    def config_option(self, category):
        """The first config option of ``category`` ("model", "thought_level", ...), with a select's grouped
        values flattened in order into ``options``; None when the agent offers none."""
        for option in self.config_options:
            if option.get("category") == category:
                return dict(option, options=_flat_values(option["options"])) if "options" in option else dict(option)
        return None

    def selection_summary(self):
        """The current FreeCAD selection in short, as the next message would carry it."""
        return summarize_selection(self._selection())

    # Actions

    def look(self):
        """Re-read the offered providers without starting anything. With none, the transcript says why."""
        try:
            self.providers = self._provider_source.available()
        except ChatError as exc:
            self.providers = []
            self._add("error", str(exc))
        self._view.state_changed()

    def start(self):
        """Start a fresh agent process and session (New chat), dropping the current one."""
        self._drop_process()
        self.session_folder = None
        folder = api_agent = problem = web_line = None
        self._web_off = False
        try:
            try:
                argv = self._resolve_agent()
            except Exception as exc:  # told once the bridge runs: other programs use it too
                problem = exc
            bridge = None if self._api_provider else self._start_bridge()
            if problem is not None:
                raise problem
            cwd = self._session_cwd()
            folder = None if cwd else self._new_session_folder()
            if self._api_provider:
                api_agent = self._make_api_agent(self._api_provider, self)
            else:
                env = agent_environment(os.environ, self.provider)
                self._web_off = (self._provider_source is not None
                                 and not self._provider_source.web_enabled(self.provider))
                if self._web_off:
                    argv, env, web_kind, web_line = web_switch.turn_off(self.provider, argv, env)
                launch, sandbox_line, self._sandbox_stop = (
                    (argv, None, None) if self._sandbox is None else
                    self._sandbox(argv, cwd or folder, bridge.bridge_file, self.provider))
        except Exception as exc:
            if folder:  # made for this start, which did not happen: not left behind while still empty
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
            self._add("error", str(exc) if isinstance(exc, (ChatError, AcpError, KeyStoreError, ApiError)) else
                      translate("MaxFCAgent", "Cannot start the chat: %s: %s") % (type(exc).__name__, exc))
            self._view.state_changed()
            return
        generation = self._generation
        self._sandboxed = api_agent is None and launch != argv
        self._stderr = ""
        self.session_folder = folder
        cwd = cwd or folder
        path_policy.set_session_folder(cwd)  # the agent's folder stays allowed to the tools for this session (S3a)
        self._cwd = cwd
        if api_agent is not None:
            self._start_api_agent(api_agent)
            return
        self._bridge_file = bridge.bridge_file
        self._transport = self._make_transport(
            lambda data: self._on_stdout(generation, data),
            lambda data: self._on_stderr(generation, data),
            lambda reason: self._on_exit(generation, reason))
        self._client = AcpClient(self._transport.write, self)
        self._add("info", translate("MaxFCAgent", "Starting the agent: %s (in %s)") % (" ".join(argv), cwd))
        if sandbox_line:
            self._add("info", sandbox_line)
        if self.provider == "codex" and codex_config(os.environ.get("CODEX_CONFIG"))[1]:
            self._add("info", translate("MaxFCAgent", "The environment variable CODEX_CONFIG is not a JSON object, so "
                                                      "this agent starts without what it holds."))
        self._await_policy_warning = False
        if web_line:
            self._add(web_kind, web_line)
            self._await_policy_warning = self.provider == "gemini" and web_kind == "info"
        if is_custom(self.provider):  # S9c: no session restrictions reach a custom command
            if self._sandboxed:
                notice = translate("MaxFCAgent", "Custom command: its own tools are not limited, only the sandbox "
                                                "limits it.")
            else:
                notice = translate("MaxFCAgent", "Custom command: its own tools are not limited, and the sandbox is off.")
            self._add("info", notice)
        self._transport.start(launch[0], launch[1:], cwd, env)
        if generation == self._generation and not self._client.closed:
            self._client.initialize()
        self._view.state_changed()

    def _start_api_agent(self, agent):
        self._client, self._transport = agent, self._make_api_transport(agent)
        model = self._provider_picks().get("model")  # sent once the session is up, if it is still offered
        self._add("info", translate("MaxFCAgent", "Starting MaxFCAgent's own agent: %s at %s") % (
            model if model in agent.models else agent.model, agent.server))
        self._transport.start()
        agent.initialize()
        self._view.state_changed()

    def send(self, text):
        """Send ``text`` as a prompt with the current selection and the pending attachments, which are then
        cleared. False if nothing was sent."""
        if not self.can_send or not text.strip():
            return False
        unaccepted = {}
        for attachment in self.attachments:
            if self.prompt_capabilities.get(attachment["capability"]) is not True:
                unaccepted.setdefault(attachment["capability"], []).append(attachment["name"])
        if unaccepted:
            self._add("error", translate("MaxFCAgent", "Cannot send: %s. Remove them to send.") % "; ".join(
                "%s: %s" % (self._not_accepted(capability), ", ".join(names))
                for capability, names in unaccepted.items()))
            return False
        selection = self._selection()
        blocks = selection_blocks(selection) + [attachment["block"] for attachment in self.attachments]
        try:
            self._turns.begin()
        except self._turns.TurnError as exc:
            self._add("error", str(exc))
            return False
        self._turn_running = True
        self.busy_since = time.monotonic()
        self._add("user", text, selection=summarize_selection(selection), attachments=[
            {"name": a["name"], "mimeType": a["mimeType"],
             "data": a["block"]["data"] if a["block"]["type"] == "image" else None} for a in self.attachments])
        self._view.state_changed()
        leading = [{"type": "text", "text": AGENT_CONTEXT}] if self._context_pending else []
        self._context_pending = False
        # one given may be gone or marked read-only by now
        writable = path_policy.writable_folders() if self._untold_grants else ()
        given = [folder for folder in self._untold_grants if folder in writable]
        if given:
            leading.append({"type": "text", "text": GRANT_CONTEXT + "\n".join(
                "- " + json.dumps(folder, ensure_ascii=False) for folder in given)})
        try:
            self._client.prompt(text, blocks, leading)
        except AcpError as exc:
            self._add("error", str(exc))
            self._end_turn()
        if self._turn_running:  # sent
            self._untold_grants.clear()
        if self._turn_running and self.attachments:  # sent; a failed write keeps them for the next try
            self.attachments.clear()
            self._view.attachments_changed()
        return self._turn_running

    def grant_folder(self, folder):
        """The user picked ``folder`` for this chat only: MaxFCAgent's tools may read and write in it until the
        session ends. False without a live session or, with the reason in the transcript, if refused."""
        if not self.can_attach:
            return False
        granted, refusal = path_policy.grant_session_folder(folder)
        if granted is None:
            self._add("info", refusal)
            return False
        self._untold_grants.append(granted)
        line = translate("MaxFCAgent", "For this chat, MaxFCAgent's tools may also read and write in %s. It ends with "
                                       "the chat.") % granted
        if self._sandboxed and self.provider not in READING_PROVIDERS:
            line += " " + translate("MaxFCAgent", "The agent's own tools get no new access: the running sandbox stays "
                                                  "as it started.")
        self._add("info", line)
        self._view.state_changed()
        return True

    def folder_removed(self, folder):
        """The user took ``folder`` back from this chat or off the settings: say what it changes for this chat."""
        granted = folder in path_policy.session_grants()
        path_policy.revoke_session_folder(folder)
        self._untold_grants = [item for item in self._untold_grants if item != folder]
        if self.can_attach:
            line = translate("MaxFCAgent", "%s was removed from the folders of MaxFCAgent's tools.") % folder
            if not granted and self._sandboxed and self.provider not in READING_PROVIDERS:
                line += " " + translate("MaxFCAgent", "The agent's own tools keep the access they had until the next "
                                                      "New chat: the running sandbox stays as it started.")
            self._add("info", line)
        self._view.state_changed()

    def add_image(self, name, data):
        """Attach PNG or JPEG bytes as ``name``. False, with the reason in the transcript, if refused."""
        return self._accepts(name, "image") and self._attach(name, "image", data)

    def replace_image(self, index, name, data):
        """Put PNG or JPEG bytes as ``name`` in place of pending attachment number ``index`` (a marked-up
        thumbnail). False if there is no such attachment, or, with the reason in the transcript, if refused."""
        if type(index) is not int or not 0 <= index < len(self.attachments):
            return False
        attachment = self._accepts(name, "image") and self._attachment(name, "image", data)
        if not attachment:
            return False
        self.attachments[index] = attachment
        self._view.attachments_changed()
        return True

    def add_file(self, path):
        """Attach a PDF, PNG or JPEG file. False, with the reason in the transcript, if refused."""
        name = os.path.basename(path)
        kind = FILE_KINDS.get(os.path.splitext(name)[1].lower())
        if kind is None:
            return self._refuse(name, translate("MaxFCAgent", "only PDF, PNG and JPEG files can be attached"))
        if not self._accepts(name, kind):
            return False
        try:
            with open(path, "rb") as attached:
                data = attached.read(ATTACHMENT_KINDS[kind][1] + 1)  # one byte over the limit is enough to refuse
        except OSError as exc:
            return self._refuse(name, exc.strerror or str(exc))
        return self._attach(name, kind, data, path)

    def remove_attachment(self, index):
        """Drop pending attachment number ``index``. False if there is none."""
        if type(index) is not int or not 0 <= index < len(self.attachments):
            return False
        del self.attachments[index]
        self._view.attachments_changed()
        return True

    def capture_view(self):
        """A fresh PNG of the current 3D view (no refit, no camera change), or None with the reason shown."""
        try:
            return self._capture()
        except Exception as exc:
            reason = exc.message if isinstance(exc, ToolError) else "%s: %s" % (type(exc).__name__, exc)
            self._add("error", translate("MaxFCAgent", "Cannot capture the view: %s") % reason)
            return None

    def attach_screenshot(self):
        """Screenshot: attach the current 3D view as a PNG. False, with the reason shown, if it failed."""
        data = self.capture_view()
        return data is not None and self.add_image(translate("MaxFCAgent", "Screenshot"), data)

    def _provider_picks(self):
        """The current provider's picks: those of this dock's lifetime, starting from the saved ones (S8)."""
        if self.provider not in self._picks:
            saved = self._provider_source.saved_picks(self.provider) if self.provider else {}
            self._picks[self.provider] = dict(saved)
        return self._picks[self.provider]

    def _mode_allowed(self, option, value):
        """False when ``option`` is the session mode and ``value`` a mode the provider may not be switched to: Codex
        stays read-only, Claude never approves on its own (``ALLOWED_MODES``)."""
        allowed = ALLOWED_MODES.get(self.provider)
        return not (allowed and "mode" in (option.get("category"), option.get("id")) and value not in allowed)

    def _send_picks(self, after_model):
        """Send the provider's picks the agent offers and does not have yet. When a model pick is among them only
        it goes now, and the others once the agent answers it (``after_model``), checked against the new options:
        the effort levels depend on the model (S1)."""
        models, others = [], []
        for config_id, value in self._provider_picks().items():
            option = next((o for o in self.config_options if o.get("id") == config_id), None)
            if option is not None and _offers(option, value) and option.get("currentValue") != value \
                    and self._mode_allowed(option, value):  # also a saved pick from a hand-edited preference
                (models if "model" in (option.get("category"), option.get("id")) else others).append((config_id, value))
        if models and not after_model:
            others, self._rest_after_model = models, True
        for config_id, value in others:
            if self._client.closed:  # a write failed; it is in the transcript
                break
            self._client.set_config_option(config_id, value)

    def set_config(self, config_id, value):
        """Ask the agent to set config option ``config_id`` to one of its offered ``value``s, and remember the
        pick for this provider; a model or effort pick is saved once the agent's answer shows it current. The
        agent's answer updates ``config_options``. False if not offered or not sent."""
        option = next((o for o in self.config_options if o.get("id") == config_id), None)
        if option is None or not self.can_attach or not _offers(option, value):
            return False
        if not self._mode_allowed(option, value):
            return False
        if option.get("currentValue") != value:
            self._client.set_config_option(config_id, value)
            if self._client.closed:  # the write failed; the error is in the transcript
                return False
        self._provider_picks()[config_id] = value
        if self.provider and option.get("category") in SAVED_CATEGORIES:  # saved once the agent has it (S2)
            self._unsaved[config_id] = value
            self._save_confirmed()
        return True

    def set_provider(self, provider_id):
        """Switch to offered provider ``provider_id``: save the choice and start a new chat with it. False if it
        is not offered; choosing the current provider changes nothing."""
        if provider_id not in [p["id"] for p in self.providers]:
            return False
        if provider_id != self.provider:
            self._provider_source.save(provider_id)
            self.provider = provider_id
            self.start()
        return True

    def stop(self):
        """``session/cancel``; the client answers every pending permission request ``cancelled``."""
        if not self._turn_running or self._client is None or self._client.closed:
            return
        self._client.cancel()
        self._clear_permissions()

    def choose_permission(self, request_id, option_id):
        """The user clicked ``option_id`` of permission request ``request_id``: the only way one is approved."""
        entry = self.permissions.get(request_id)
        if entry is None:
            return False
        names = {o.get("optionId"): o.get("name") for o in entry["options"]}
        if option_id not in names:
            return False
        del self.permissions[request_id]
        sent = self._client is not None and self._client.respond_permission(request_id, option_id)
        if sent:
            self._add("info", translate("MaxFCAgent", "You chose: %s") % (names[option_id] or option_id))
        self._view.permissions_changed()
        return sent

    def undo_turn(self):
        """Undo turn: undo every step the last finished turn left, or show why not."""
        if not self.can_undo:
            return
        try:
            undone = self._turns.undo_turn()
        except self._turns.TurnError as exc:
            self._add("error", str(exc))
            return
        self._finished_turn = False
        self._add("info", translate("MaxFCAgent", "Turn undone: %s") % ", ".join(
            (translate("MaxFCAgent", "%s: %d step") if count == 1 else translate("MaxFCAgent", "%s: %d steps"))
            % (name, count) for name, count in sorted(undone.items())))
        self._view.state_changed()

    def close(self):
        """Terminate the agent process (dock closed, FreeCAD quitting); a running turn ends."""
        self._drop_process()
        self._view.state_changed()

    # Transport callbacks

    def _on_stdout(self, generation, data):
        if generation == self._generation:
            self._client.feed(data)

    def _on_stderr(self, generation, data):
        if generation == self._generation:
            stderr = self._stderr + data.decode("utf-8", "replace")
            if self._await_policy_warning and web_switch.GEMINI_IGNORES in stderr:
                self._await_policy_warning = False
                self._add("error", web_switch.gemini_ignored())
            self._stderr = stderr[-STDERR_TAIL_CHARS:]

    def _on_exit(self, generation, reason):
        if generation != self._generation:
            return
        self._client.connection_closed(reason)  # reports it and fails the pending prompt, ending the turn
        tail = "\n".join(self._stderr.strip().splitlines()[-STDERR_TAIL_LINES:])
        if tail:
            self._add("error", translate("MaxFCAgent", "Agent stderr (last lines):\n%s") % tail)
        self._drop_process()
        self._view.state_changed()

    # AcpListener

    def on_initialized(self, result):
        agent = result.get("agentCapabilities")
        prompt = agent.get("promptCapabilities") if isinstance(agent, dict) else None
        self.prompt_capabilities = dict(prompt) if isinstance(prompt, dict) else {}
        session = agent.get("sessionCapabilities") if isinstance(agent, dict) else None
        system_prompt = isinstance(session, dict) and isinstance(session.get("systemPrompt"), dict)
        self._context_pending = not system_prompt
        mcp = agent.get("mcpCapabilities") if isinstance(agent, dict) else None
        try:  # an API's agent has its tools already
            servers = [] if self._api_provider else [
                self._mcp_server(isinstance(mcp, dict) and mcp.get("http") is True)]
        except Exception as exc:
            self._add("error", str(exc) if isinstance(exc, AcpError) else
                      translate("MaxFCAgent", "Cannot start the chat: %s: %s") % (type(exc).__name__, exc))
            self._drop_process()
            self._view.state_changed()
            return
        self._client.new_session(self._cwd, servers, AGENT_CONTEXT if system_prompt else None,
                                 session_meta(self.provider, web=not self._web_off))

    def on_version_mismatch(self, version):
        self._add("error", translate("MaxFCAgent", "The agent speaks ACP protocol version %r; MaxFCAgent needs "
                                                   "version %d. The agent was stopped.") % (version, PROTOCOL_VERSION))
        self._drop_process()
        self._view.state_changed()

    def on_session_created(self, session_id):
        self._add("info", translate("MaxFCAgent", "Session ready."))
        self._send_picks(after_model=False)  # New chat keeps the user's picks
        self._view.state_changed()

    def on_config_options(self, options):
        self.config_options = options
        self._save_confirmed()
        self._view.config_changed()
        if self._rest_after_model:  # the agent answered the model switch
            self._rest_after_model = False
            self._send_picks(after_model=True)
            self._view.state_changed()

    def on_session_update(self, session_id, update):
        if session_id != self._client.session_id:
            return
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content")
            if isinstance(content, dict) and content.get("type") == "text":
                self._add_agent_text(str(content.get("text", "")))
        elif kind in ("tool_call", "tool_call_update"):
            self._tool_call(update)

    def on_permission_request(self, request_id, params):
        tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        known = self._tools.get(tool_call.get("toolCallId"))
        title = tool_call.get("title") or (known["title"] if known else translate("MaxFCAgent", "a tool call"))
        if not self._turn_running:  # nobody is there to approve it: no buttons
            if self._client.cancel_permission(request_id):  # else the failed write is reported as an error
                self._add("info", translate("MaxFCAgent", "The agent asked permission outside a turn; it was "
                                                          "cancelled: %s") % title)
            return
        options = [o for o in params["options"] if isinstance(o, dict) and isinstance(o.get("optionId"), str)]
        self.permissions[request_id] = {"title": str(title), "options": options}
        self._view.permissions_changed()

    def on_permission_cancelled(self, request_id):
        if self.permissions.pop(request_id, None) is not None:
            self._view.permissions_changed()

    def on_prompt_finished(self, stop_reason):
        if not self._turn_running:
            return
        self._end_turn()
        if stop_reason != "end_turn":
            self._add("info", translate("MaxFCAgent", "Turn ended: %s") % stop_reason)

    def on_error(self, message, method=None):
        if method == "session/set_config_option":  # which pick failed is not known: none is saved or sent on
            self._unsaved.clear()
            self._rest_after_model = False
        self._add("error", message)
        if method == "session/prompt" and self._turn_running:
            self._end_turn()

    # Internals

    def _mcp_server(self, http):
        """The session/new MCP server entry: the in-FreeCAD HTTP server if the agent takes ``http`` and it
        starts, else the stdio server, which needs host python3."""
        if http:
            try:
                self._mcp_http = mcp_http.start(self._bridge_file)
            except Exception as exc:  # any failure here still leaves the stdio server
                reason = str(exc) if isinstance(exc, OSError) else "%s: %s" % (type(exc).__name__, exc)
                self._add("info", translate("MaxFCAgent", "The MCP server over HTTP could not start (%s); using the "
                                                          "stdio MCP server, which needs python3.") % reason)
            else:
                self.mcp_transport = "http"
                return maxfcagent_mcp_http_server(self._mcp_http.url, self._mcp_http.secret)
        server = maxfcagent_mcp_server(self._bridge_file)
        self.mcp_transport = "stdio"
        return server

    def _save_confirmed(self):
        """Save the model and effort picks the agent's options show as current (S2)."""
        for config_id, value in list(self._unsaved.items()):
            option = next((o for o in self.config_options if o.get("id") == config_id), None)
            if option is not None and option.get("currentValue") == value:
                del self._unsaved[config_id]
                self._provider_source.save_pick(self.provider, config_id, value)

    def _add(self, kind, text, **extra):
        self.transcript.append({"kind": kind, "text": text, **extra})
        self._view.transcript_changed()

    def _resolve_agent(self):
        """The agent's argv: the chosen provider's (offered providers are resolved again), else ``agent_command``.
        None for an API, whose entry is then ``_api_provider``."""
        self._api_provider = None
        if self._provider_source is None:
            return self._agent_command()
        current = self.provider
        self.providers, self.provider = [], None
        offered = self._provider_source.available()  # raises ChatError when none is
        self.providers = offered
        if current not in [p["id"] for p in offered]:
            current = choose_provider(offered, self._provider_source.saved())
        if current is None:
            raise ChatError(translate("MaxFCAgent", "Pick an agent first."))
        self.provider = current
        chosen = next(p for p in offered if p["id"] == current)
        if self._may_start is not None and not self._may_start(chosen):
            raise ChatError(translate("MaxFCAgent", "%s is not accepted yet: click Connect to see what it gets.")
                            % chosen["name"])
        if chosen.get("kind") == "api":
            self._api_provider = chosen
            return None
        return chosen["argv"]

    def _not_accepted(self, capability):
        if self._api_provider and capability == "image":
            return translate("MaxFCAgent", "\"%s\" is off for this provider. If the model takes images, check that "
                                           "box in the chat's settings (⚙), on the API tab, with Edit…, and start a "
                                           "New chat") % (
                translate("MaxFCAgent", "This model accepts images"))
        if self._api_provider:
            return translate("MaxFCAgent", "this provider's server takes no PDF files. Attach images of its pages "
                                           "instead")
        what = translate("MaxFCAgent", CAPABILITY_NAMES[capability])  # values marked by QT_TRANSLATE_NOOP
        return translate("MaxFCAgent", "the agent does not accept %s (it did not advertise promptCapabilities.%s)") % (
            what, capability)

    def _refuse(self, name, reason):
        self._add("error", translate("MaxFCAgent", "Cannot attach %s: %s.") % (name, reason))
        return False

    def _accepts(self, name, kind):
        capability = ATTACHMENT_KINDS[kind][0]
        return self.prompt_capabilities.get(capability) is True or self._refuse(name, self._not_accepted(capability))

    def _attach(self, name, kind, data, path=None):
        attachment = self._attachment(name, kind, data, path)
        if not attachment:
            return False
        self.attachments.append(attachment)
        self._view.attachments_changed()
        return True

    def _attachment(self, name, kind, data, path=None):
        """The pending attachment for ``data``, or False with the reason in the transcript."""
        capability, limit, what = ATTACHMENT_KINDS[kind]
        if len(data) > limit:
            return self._refuse(name, translate("MaxFCAgent", "it is over the %g MB limit for %s")
                                % (limit / MB, translate("MaxFCAgent", what)))  # what: marked by QT_TRANSLATE_NOOP
        if kind == "image":
            mime = next((mime for signature, mime in IMAGE_SIGNATURES if data.startswith(signature)), None)
            if mime is None:
                return self._refuse(name, translate("MaxFCAgent", "it is not a PNG or JPEG image"))
        encoded = base64.b64encode(data).decode("ascii")
        if kind == "image":
            block = {"type": "image", "mimeType": mime, "data": encoded}
        else:
            mime = "application/pdf"
            block = {"type": "resource", "resource": {"uri": pathlib.Path(os.path.abspath(path)).as_uri(),
                                                    "mimeType": mime, "blob": encoded}}
        return {"name": name, "mimeType": mime, "capability": capability, "block": block}

    def _add_agent_text(self, text):
        last = self.transcript[-1] if self.transcript else None
        if last is not None and last["kind"] == "agent":
            last["text"] += text
            self._view.transcript_changed()
        else:
            self._add("agent", text)

    def _tool_call(self, update):
        call_id = update.get("toolCallId")
        entry = self._tools.get(call_id)
        if entry is None:
            entry = {"kind": "tool", "id": call_id, "title": "tool call", "status": "pending", "toolKind": None,
                     "command": None}
            self._tools[call_id] = entry
            self.transcript.append(entry)
        if update.get("title"):
            entry["title"] = str(update["title"])
        if update.get("status"):
            entry["status"] = str(update["status"])
        if update.get("kind"):
            entry["toolKind"] = str(update["kind"])
        raw_input = update.get("rawInput")  # complete only in a later update while the input streams
        if isinstance(raw_input, dict):
            arguments = _call_command_arguments(entry["title"], raw_input)
            if arguments is not None:
                command = arguments.get("command")
                entry["command"] = command if isinstance(command, str) else None
        self._view.transcript_changed()

    def _clear_permissions(self):
        if self.permissions:
            self.permissions.clear()
            self._view.permissions_changed()

    def _end_turn(self):
        """Every way a turn ends comes here, so turns.end() pairs every turns.begin()."""
        self._turn_running = False
        self.busy_since = None
        self._finished_turn = True
        if self._client is not None:  # requests left unanswered: the agent must not wait for a click
            self._client.cancel_permissions()
        self._clear_permissions()
        self._turns.end()
        self._view.state_changed()

    def _drop_process(self):
        """Forget the current process (its late callbacks are ignored) and terminate it."""
        self._generation += 1
        self._unsaved.clear()  # picks the agent did not confirm are not saved (S2)
        self._rest_after_model = False
        # first: a failing shutdown below must not leave the folder, or those given to the session, allowed
        path_policy.set_session_folder(None)
        self._untold_grants.clear()
        self.prompt_capabilities = {}  # the next agent advertises its own
        if self._client is not None:  # before the process goes: the agent must not wait for a click
            self._client.cancel_permissions()
        transport, self._transport, self._client = self._transport, None, None
        if self._turn_running:
            self._end_turn()
        self._clear_permissions()
        self._tools.clear()
        if self.config_options:  # the next session sends its own
            self.config_options = []
            self._view.config_changed()
        if transport is not None:
            transport.terminate()
        stop, self._sandbox_stop = self._sandbox_stop, None
        if stop is not None:  # after the agent that uses it
            stop()
        server, self._mcp_http, self.mcp_transport = self._mcp_http, None, None
        if server is not None:  # after the agent that talks to it; this frees its port
            server.stop()
