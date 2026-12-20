# SPDX-License-Identifier: LGPL-3.0-only
"""ACP v1 client core: newline-delimited JSON-RPC 2.0 to an agent, without I/O, threads or Qt.

The owner of the agent process (a ``QProcess`` on the Qt main thread in the chat dock) passes the
agent's stdout bytes to ``AcpClient.feed`` and gives the client a ``write(bytes)`` callback for the
agent's stdin. When the process exits it calls ``AcpClient.connection_closed``. Everything the agent
does reaches an ``AcpListener``, on the thread that called ``feed``.

Spec: https://agentclientprotocol.com/protocol/v1 (initialization, session-setup, prompt-turn,
tool-calls, schema) and https://agentclientprotocol.com/protocol/session-config-options.
"""

import json
import os
import shutil

from .. import __version__

PROTOCOL_VERSION = 1
CLIENT_INFO = {"name": "maxfcagent", "version": __version__}
# No fs/* or terminal/* methods: the agent uses its own file system and shell.
CLIENT_CAPABILITIES = {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}
MCP_SERVER_NAME = "maxfcagent"
MCP_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "mcp", "maxfcagent_mcp.py")

INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
CANCELLED = {"outcome": {"outcome": "cancelled"}}


class AcpError(RuntimeError):
    """A request the client refuses to send (closed connection, no session, not initialized)."""


class AcpListener:
    """Receives everything the agent does. Override what you need; the defaults do nothing."""

    def on_initialized(self, result):
        """The agent accepted protocol v1. ``result`` is the whole ``initialize`` result."""

    def on_version_mismatch(self, version):
        """The agent answered another protocol ``version`` (or none); the client is now closed."""

    def on_session_created(self, session_id):
        """``session/new`` succeeded; ``client.session_id`` is set."""

    def on_config_options(self, options):
        """The session's complete list of config options (each a dict with ``id``, ``name``, ``category``,
        ``type``, ``currentValue`` and, for a select, ``options``, flat or grouped). It comes from the
        ``session/new`` result (before ``on_session_created``), a ``session/set_config_option`` result or a
        ``config_option_update`` of this session."""
    def on_session_update(self, session_id, update):
        """A ``session/update`` notification. ``update["sessionUpdate"]`` names the kind; unknown
        kinds arrive too."""

    def on_permission_request(self, request_id, params):
        """A ``session/request_permission`` request; ``params`` holds ``sessionId``, ``toolCall`` and
        ``options``. Answer later with ``client.respond_permission(request_id, option_id)``."""

    def on_permission_cancelled(self, request_id):
        """The agent withdrew pending permission request ``request_id`` (``$/cancel_request``); the client
        already answered it ``cancelled``."""

    def on_prompt_finished(self, stop_reason):
        """``session/prompt`` returned; ``stop_reason`` is e.g. ``end_turn`` or ``cancelled``."""

    def on_error(self, message, method=None):
        """Something went wrong. ``method`` names the client request that failed (for example
        ``session/prompt``, so the turn is over) or is ``None`` for connection-level errors."""


class AcpClient:
    """One ACP v1 connection. Not thread-safe: call every method from one thread."""

    def __init__(self, write, listener):
        self._write = write
        self._listener = listener
        self._buffer = b""
        self._next_id = 0
        self._pending = {}  # request id -> method
        self.pending_permissions = {}  # agent request id -> session/request_permission params
        self.initialized = False
        self.closed = False
        self.session_id = None

    # Client -> Agent

    def initialize(self):
        if self.initialized:
            raise AcpError("already initialized")
        self._request("initialize", {"protocolVersion": PROTOCOL_VERSION,
                                     "clientCapabilities": CLIENT_CAPABILITIES, "clientInfo": CLIENT_INFO})

    def new_session(self, cwd, mcp_servers, system_prompt=None, meta=None):
        """``session/new`` in absolute ``cwd`` with ``mcp_servers`` (see ``maxfcagent_mcp_server``).

        A ``system_prompt`` text goes as ``systemPrompt`` in ``append`` mode; pass it only when the agent
        advertised ``agentCapabilities.sessionCapabilities.systemPrompt`` (session-setup, "System prompt").
        A ``meta`` dict goes as ``_meta``, the agent-specific extension field (``providers.session_meta``)."""
        if not self.initialized:
            self._check_open()
            raise AcpError("initialize the connection first")
        if not os.path.isabs(cwd):
            raise ValueError("cwd must be an absolute path: %r" % cwd)
        params = {"cwd": cwd, "mcpServers": list(mcp_servers)}
        if system_prompt is not None:
            params["systemPrompt"] = {"mode": "append", "content": [{"type": "text", "text": system_prompt}]}
        if meta is not None:
            params["_meta"] = meta
        self._request("session/new", params)

    def prompt(self, text, extra_blocks=(), leading_blocks=()):
        """``session/prompt`` with ``leading_blocks``, a text block, then ``extra_blocks`` (ACP content blocks)."""
        self._request("session/prompt", {"sessionId": self._session(), "prompt": [
            *leading_blocks, {"type": "text", "text": text}, *extra_blocks]})

    def set_config_option(self, config_id, value):
        """``session/set_config_option``; the agent answers the complete list (``on_config_options``)."""
        self._request("session/set_config_option", {"sessionId": self._session(), "configId": config_id,
                                                    "value": value})

    def cancel(self):
        """``session/cancel``, then answer every pending permission request with ``cancelled``."""
        self._send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self._session()}})
        self.cancel_permissions()

    def cancel_permissions(self):
        """Answer every pending permission request ``cancelled`` (no ``session/cancel``)."""
        for request_id in list(self.pending_permissions):
            self.cancel_permission(request_id)

    def cancel_permission(self, request_id):
        """Answer a pending permission request ``cancelled``. False if it is not pending or the write failed."""
        return self._answer_permission(request_id, CANCELLED)

    def respond_permission(self, request_id, option_id):
        """Answer a pending permission request with the chosen option. False if it is no longer pending or the
        write failed (the connection is then closed)."""
        return self._answer_permission(request_id, {"outcome": {"outcome": "selected", "optionId": option_id}})

    # Agent -> Client

    def feed(self, data):
        """Consume agent stdout bytes; every complete line is handled. Never raises."""
        if self.closed:
            return
        self._buffer += data
        while b"\n" in self._buffer and not self.closed:
            raw, self._buffer = self._buffer.split(b"\n", 1)
            raw = raw.strip()
            if raw:
                try:
                    self._handle_line(raw)
                except Exception as exc:  # a bug here must not take FreeCAD down
                    self._error("ACP client error: %s" % exc)

    def connection_closed(self, reason="agent connection closed"):
        """The agent exited or its stdout closed: report it and fail every pending request."""
        if self.closed:
            return
        self.closed = True
        pending, self._pending = self._pending, {}
        self.pending_permissions.clear()
        self._error(reason)
        for method in pending.values():
            self._error("%s failed: %s" % (method, reason), method)

    # Internals

    def _check_open(self):
        if self.closed:
            raise AcpError("the agent connection is closed")

    def _session(self):
        self._check_open()
        if self.session_id is None:
            raise AcpError("no session: call new_session first")
        return self.session_id

    def _request(self, method, params):
        self._check_open()
        request_id = self._next_id
        self._next_id += 1
        self._pending[request_id] = method
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})

    def _answer_permission(self, request_id, result):
        if self.closed or self.pending_permissions.pop(request_id, None) is None:
            return False
        return self._send({"jsonrpc": "2.0", "id": request_id, "result": result})

    def _send(self, msg):
        """Write ``msg``; False if the connection is closed or the write failed (which closes it)."""
        if self.closed:
            return False
        data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        try:
            self._write(data)
        except Exception as exc:
            self.connection_closed("cannot write to the agent: %s" % exc)
            return False
        return True

    def _emit(self, name, *args):
        try:
            getattr(self._listener, name)(*args)
        except Exception as exc:
            if name != "on_error":
                self._error("chat listener failed in %s: %s" % (name, exc))

    def _error(self, message, method=None):
        self._emit("on_error", message, method)

    def _handle_line(self, raw):
        try:
            msg = json.loads(raw.decode("utf-8"))
        except ValueError:  # UnicodeDecodeError is a ValueError too
            self._error("malformed line from the agent: %r" % raw[:200])
            return
        if not isinstance(msg, dict):
            self._error("malformed message from the agent: %r" % raw[:200])
        elif "method" in msg:
            if "id" in msg:
                self._handle_request(msg)
            else:
                self._handle_notification(msg)
        elif "id" in msg and ("result" in msg or "error" in msg):
            self._handle_response(msg)
        else:
            self._error("malformed message from the agent: %r" % raw[:200])

    def _handle_response(self, msg):
        method = self._pending.pop(msg["id"], None)
        if method is None:
            self._error("response to an unknown request id %r" % (msg["id"],))
            return
        if "error" in msg:
            err = msg["error"] if isinstance(msg["error"], dict) else {}
            self._error("%s failed: %s (%s)" % (method, err.get("message", "unknown error"), err.get("code")), method)
            return
        result = msg["result"] if isinstance(msg["result"], dict) else {}
        if method == "initialize":
            version = result.get("protocolVersion")
            if type(version) is not int or version != PROTOCOL_VERSION:
                self.closed = True
                self._pending.clear()
                self._emit("on_version_mismatch", version)
                return
            self.initialized = True
            self._emit("on_initialized", result)
        elif method == "session/new":
            session_id = result.get("sessionId")
            if not isinstance(session_id, str) or not session_id:
                self._error("session/new returned no sessionId", method)
                return
            self.session_id = session_id
            self._config_options(result)
            self._emit("on_session_created", session_id)
        elif method == "session/set_config_option":
            self._config_options(result)
        elif method == "session/prompt":
            stop_reason = result.get("stopReason")
            if not isinstance(stop_reason, str):
                self._error("session/prompt returned no stopReason", method)
                return
            self._emit("on_prompt_finished", stop_reason)

    def _handle_notification(self, msg):
        if msg["method"] == "$/cancel_request":
            self._handle_cancel_request(msg.get("params"))
            return
        if msg["method"] != "session/update":
            return  # JSON-RPC: notifications get no answer; nothing else is defined for v1 clients
        params = msg.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("update"), dict):
            self._error("malformed session/update from the agent")
            return
        if params["update"].get("sessionUpdate") == "config_option_update":
            if params.get("sessionId") == self.session_id:  # not a subagent's child session
                self._config_options(params["update"])
            return
        self._emit("on_session_update", params.get("sessionId"), params["update"])

    def _config_options(self, payload):
        """Deliver ``payload["configOptions"]`` when it is a list; items that are not objects are dropped."""
        options = payload.get("configOptions")
        if isinstance(options, list):
            self._emit("on_config_options", [o for o in options if isinstance(o, dict)])

    def _handle_cancel_request(self, params):
        """v1 ``$/cancel_request`` (https://agentclientprotocol.com/protocol/v1/cancellation): the agent
        withdraws a request. The receiver must still answer it; for a pending permission request that is
        the ``cancelled`` outcome. Only permission requests stay pending here, so anything else is ignored."""
        request_id = params.get("requestId") if isinstance(params, dict) else None
        if type(request_id) not in (int, str) or request_id not in self.pending_permissions:
            return
        self.cancel_permission(request_id)
        self._emit("on_permission_cancelled", request_id)

    def _handle_request(self, msg):
        request_id, method, params = msg["id"], msg["method"], msg.get("params")
        if method != "session/request_permission":
            self._send({"jsonrpc": "2.0", "id": request_id,
                        "error": {"code": METHOD_NOT_FOUND, "message": "Method not found: %s" % method}})
            return
        if request_id in self.pending_permissions:  # the first request with this id stays pending, unchanged
            self._send({"jsonrpc": "2.0", "id": request_id,
                        "error": {"code": INVALID_REQUEST, "message": "request id %s is already pending" %
                                  json.dumps(request_id)}})
            return
        if not isinstance(params, dict) or not isinstance(params.get("options"), list):
            self._send({"jsonrpc": "2.0", "id": request_id,
                        "error": {"code": INVALID_PARAMS, "message": "session/request_permission needs options"}})
            return
        self.pending_permissions[request_id] = params
        self._emit("on_permission_request", request_id, params)


def maxfcagent_mcp_server(bridge_file, python=None, script=None):
    """The ``session/new`` stdio MCP server entry for MaxFCAgent.

    ``python`` defaults to the host ``python3`` on PATH (FreeCAD's own interpreter can't run the MCP
    server), ``script`` to this addon's ``mcp/maxfcagent_mcp.py``. Every path must be absolute.
    """
    if python is None:
        python = shutil.which("python3")
        if python is None:
            raise AcpError("python3 was not found on PATH; the MaxFCAgent MCP server needs it")
    script = MCP_SCRIPT if script is None else script
    for label, path in (("bridge_file", bridge_file), ("python", python), ("script", script)):
        if not os.path.isabs(path):
            raise ValueError("%s must be an absolute path: %r" % (label, path))
    # -E: ignore PYTHON* variables; FreeCAD's AppImage exports PYTHONHOME for its own Python, the agent
    # passes it on, and the host python3 cannot start with it.
    return {"name": MCP_SERVER_NAME, "command": python, "args": ["-E", script],
            "env": [{"name": "MAXFCAGENT_BRIDGE_FILE", "value": bridge_file}]}


def maxfcagent_mcp_http_server(url, secret):
    """The ``session/new`` HTTP MCP server entry for MaxFCAgent's in-FreeCAD server (``mcp_http.py``), for an
    agent that advertises ``agentCapabilities.mcpCapabilities.http``."""
    return {"type": "http", "name": MCP_SERVER_NAME, "url": url,
            "headers": [{"name": "Authorization", "value": "Bearer " + secret}]}
