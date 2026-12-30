#!/usr/bin/env python3
"""MaxFCAgent MCP server: MCP over stdio, forwarding to the FreeCAD bridge.

Host python3 >= 3.10, standard library only. Any MCP client can launch it:

    python3 mcp/maxfcagent_mcp.py                       # use a running FreeCAD bridge
    python3 mcp/maxfcagent_mcp.py --headless FreeCADCmd # spawn a private headless bridge

stdout carries only MCP protocol (newline-delimited JSON-RPC 2.0); logs go to stderr.
"""

import sys

if sys.version_info < (3, 10):
    sys.stderr.write("maxfcagent_mcp: python >= 3.10 is required\n")
    sys.exit(2)

import argparse
import importlib.util
import itertools
import json
import os
import queue
import shutil
import signal
import socket
import stat
# Audited: only runs the FreeCAD program of --headless, with an argument list and no shell (added nosec B404)
import subprocess  # nosec B404
import tempfile
import threading
import time

SERVER_NAME = "maxfcagent"
SERVER_VERSION = "1.0.1"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
CALL_TIMEOUT = 120.0
CONNECT_TIMEOUT = 5.0
HEADLESS_START_TIMEOUT = 90.0
# tools/freecadcmd-locked's flock -w: the longest a launcher may say "waiting" (tests/host/test_lock_path.py
# fails if the two differ).
LOCK_WAIT_TIMEOUT = 1800.0
# tools/freecadcmd-locked's exit code when it cannot write its lock state file; flock itself exits 1 or 64-78.
LAUNCHER_STATE_WRITE_FAILED = 3
CHILD_GRACE = 5.0
# After a failed or dropped connection: a crashing FreeCAD drops its sockets a moment before it can be
# reaped, so wait this long for its exit code before reporting a generic connection failure.
CHILD_EXIT_GRACE = 2.0
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADLESS_SCRIPT = os.path.join(REPO, "freecad", "maxfcagent", "headless_serve.py")
SKILL_INDEX_SCRIPT = os.path.join(REPO, "freecad", "maxfcagent", "skill_index.py")


TOOL_INSTRUCTIONS = (
    "Drive FreeCAD through its command registry: find_commands to discover commands and their "
    "params schema, call_command to run them, inspect_document and screenshot to check results."
)


def _load_skill_index():
    """``freecad/maxfcagent/skill_index.py`` by path (stdlib only): the chat's AGENT_CONTEXT uses the same index.
    None when it cannot be loaded: the index is advisory, so the server still starts without it."""
    try:
        spec = importlib.util.spec_from_file_location("maxfcagent_skill_index", SKILL_INDEX_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception as exc:
        sys.stderr.write("maxfcagent_mcp: no skill index (%s: %s)\n" % (type(exc).__name__, exc))
        return None


skill_index = _load_skill_index()


def _instructions():
    """The initialize instructions: how to use the tools, then the skill index when it loaded."""
    if skill_index is None:
        return TOOL_INSTRUCTIONS
    return TOOL_INSTRUCTIONS + "\n\n" + skill_index.index_text()


def log(msg):
    sys.stderr.write("maxfcagent_mcp: %s\n" % msg)
    sys.stderr.flush()


def bridge_file_path():
    """Bridge file lookup (S8): env, then XDG_RUNTIME_DIR (not on Windows), then the per-user fallback. Same as in
    freecad/maxfcagent/bridge.py."""
    env = os.environ.get("MAXFCAGENT_BRIDGE_FILE")
    if env:
        return env
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and hasattr(os, "getuid"):
        return os.path.join(runtime, "maxfcagent", "bridge.json")
    return fallback_bridge_file()


def fallback_bridge_file():
    """The per-user temp dir bridge file; it sits in a directory other users can also create. Windows has no
    ``os.getuid`` to check its owner: there it is in ``%LOCALAPPDATA%``, by default closed to other users."""
    if not hasattr(os, "getuid"):
        local = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(local, "maxfcagent", "bridge.json")
    return os.path.join(tempfile.gettempdir(), "maxfcagent-%d" % os.getuid(), "bridge.json")


# --------------------------------------------------------------------------- bridge client


class BridgeUnavailable(Exception):
    """The bridge could not be reached or did not answer properly."""


class BridgeClient:
    def __init__(self, bridge_file, child=None, child_deadline=None, lock_state_file=None):
        self.bridge_file = bridge_file
        self.child = child
        self.child_deadline = child_deadline
        self.lock_state_file = lock_state_file
        self._waiting_since = None
        self._ids = itertools.count(1)

    def unavailable(self, reason):
        if self.child is not None:
            return BridgeUnavailable(
                "The headless FreeCAD bridge is not reachable: %s. Restart this MCP server; its stderr has the "
                "FreeCAD output." % reason
            )
        return BridgeUnavailable(
            "FreeCAD bridge is not reachable: %s. Bridge file: %s. "
            "Start FreeCAD and start the MaxFCAgent bridge in it, or restart this MCP server "
            "with --headless <path to FreeCADCmd> to run its own headless FreeCAD." % (reason, self.bridge_file)
        )

    def _check_child(self, grace=0.0):
        try:
            code = self.child.wait(timeout=grace) if grace else self.child.poll()
        except subprocess.TimeoutExpired:
            code = None
        if code is not None:
            raise self.unavailable("the headless FreeCAD exited with code %s" % code)

    def _lock_state(self):
        """What a launcher such as tools/freecadcmd-locked says: "waiting" (queued on the shared FreeCAD lock),
        "locked" (FreeCAD started), or None."""
        if self.lock_state_file is None:
            return None
        try:
            with open(self.lock_state_file, encoding="utf-8") as fh:
                return fh.read().strip()
        except (OSError, ValueError):
            return None

    def _wait_for_child_file(self):
        while not os.path.exists(self.bridge_file):
            code = self.child.poll()
            state = self._lock_state()  # after poll: an exit is blamed on the lock wait only if it was one
            waiting = state == "waiting"
            if code is not None:
                if self.lock_state_file is not None and state != "locked" and code == LAUNCHER_STATE_WRITE_FAILED:
                    raise self.unavailable("the headless FreeCAD launcher could not write its lock state file %s "
                                           "(exit code %s)" % (self.lock_state_file, code))
                if waiting:
                    raise self.unavailable("the headless FreeCAD launcher exited with code %s while waiting for "
                                           "the shared FreeCAD lock" % code)
                raise self.unavailable("the headless FreeCAD exited with code %s before writing the bridge file"
                                       % code)
            if waiting:  # the start-up budget starts only once FreeCAD has started
                now = time.monotonic()
                if self._waiting_since is None:
                    log("waiting for the shared FreeCAD lock; the %g s start-up timeout starts once FreeCAD "
                        "has started" % HEADLESS_START_TIMEOUT)
                    self._waiting_since = now
                ceiling = LOCK_WAIT_TIMEOUT + HEADLESS_START_TIMEOUT  # the launcher's -w should end it first
                if now - self._waiting_since > ceiling:
                    raise self.unavailable("the headless FreeCAD launcher still waits for the shared FreeCAD lock "
                                           "after %g s" % ceiling)
                self.child_deadline = now + HEADLESS_START_TIMEOUT
            elif time.monotonic() > self.child_deadline:
                raise self.unavailable("the headless FreeCAD did not write the bridge file within %g s of starting"
                                       % HEADLESS_START_TIMEOUT)
            time.sleep(0.1)

    def _check_private(self):
        """Trust the fallback bridge file only if it and its directory are this user's, the directory 0700."""
        directory = os.path.dirname(self.bridge_file)
        uid = os.getuid()
        try:
            dir_st, file_st = os.lstat(directory), os.lstat(self.bridge_file)
        except FileNotFoundError:
            raise self.unavailable("no bridge file") from None
        except OSError as exc:
            raise self.unavailable("unreadable bridge file (%s)" % exc) from None
        if not stat.S_ISDIR(dir_st.st_mode):
            problem = "its directory %s is not a directory" % directory
        elif dir_st.st_uid != uid:
            problem = "its directory %s belongs to uid %d, not %d" % (directory, dir_st.st_uid, uid)
        elif stat.S_IMODE(dir_st.st_mode) != 0o700:
            problem = "its directory %s has mode %04o, not 0700" % (directory, stat.S_IMODE(dir_st.st_mode))
        elif file_st.st_uid != uid:
            problem = "it belongs to uid %d, not %d" % (file_st.st_uid, uid)
        else:
            return
        raise self.unavailable("refusing to trust bridge file %s: %s" % (self.bridge_file, problem))

    def _read_file(self):
        if hasattr(os, "getuid") and self.bridge_file == fallback_bridge_file():
            self._check_private()
        try:
            with open(self.bridge_file, encoding="utf-8") as fh:
                data = json.load(fh)
            port, token = int(data["port"]), data["token"]
        except FileNotFoundError:
            raise self.unavailable("no bridge file") from None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise self.unavailable("unreadable bridge file (%s)" % exc) from None
        if not isinstance(token, str):
            raise self.unavailable("bridge file has no token")
        return port, token

    def _connect(self):
        """Connect using the current bridge file; on failure re-read it and retry once."""
        last = None
        for attempt in range(2):
            if attempt:
                time.sleep(0.5)
            try:
                port, token = self._read_file()
            except BridgeUnavailable as exc:
                last = exc
                continue
            try:
                return socket.create_connection(("127.0.0.1", port), timeout=CONNECT_TIMEOUT), token
            except OSError as exc:
                last = self.unavailable("nothing answers on 127.0.0.1:%d (%s); the bridge file may be stale"
                                        % (port, exc.strerror or exc))
        raise last

    def request(self, method, params):
        """Send one request. Returns (ok, result_or_error). Raises BridgeUnavailable."""
        if self.child is not None:
            self._check_child()
            self._wait_for_child_file()
        try:
            sock, token = self._connect()
        except BridgeUnavailable:
            if self.child is not None:
                self._check_child(CHILD_EXIT_GRACE)
            raise
        rid = next(self._ids)
        line = json.dumps({"id": rid, "token": token, "method": method, "params": params}) + "\n"
        try:
            with sock:
                sock.settimeout(CALL_TIMEOUT)
                sock.sendall(line.encode("utf-8"))
                with sock.makefile("rb") as reader:
                    raw = reader.readline()
        except socket.timeout:
            raise BridgeUnavailable(
                "FreeCAD bridge did not answer within %g s (FreeCAD may be busy or blocked by a modal dialog). "
                "The outcome of the command is unknown: it may still be running, or it may have finished. "
                "Run inspect_document before retrying it." % CALL_TIMEOUT) from None
        except OSError as exc:
            if self.child is not None:
                self._check_child(CHILD_EXIT_GRACE)
            raise self.unavailable("connection failed (%s)" % exc) from None
        if not raw:
            if self.child is not None:
                self._check_child(CHILD_EXIT_GRACE)
            raise self.unavailable("the bridge closed the connection without answering")
        try:
            resp = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise BridgeUnavailable("FreeCAD bridge sent an invalid response line.") from None
        if not isinstance(resp, dict) or resp.get("id") != rid:
            raise BridgeUnavailable("FreeCAD bridge sent a response for another request.")
        if resp.get("ok") is True:
            return True, resp.get("result")
        error = resp.get("error")
        if not isinstance(error, dict):
            error = {"code": "execution_error", "message": "bridge returned ok=false without an error"}
        return False, error


# --------------------------------------------------------------------------- MCP tools

def _annotations(read_only, destructive, idempotent):
    """MCP hints for the client. None reaches the open world: the tools work on the FreeCAD of this computer."""
    return {"readOnlyHint": read_only, "destructiveHint": destructive, "idempotentHint": idempotent,
            "openWorldHint": False}


TOOLS = [
    {
        "name": "find_commands",
        "annotations": _annotations(True, False, True),
        "description": (
            "Search the FreeCAD command registry. Always start here: describe what you want to do "
            "(e.g. 'pad sketch', 'fillet edges', 'sketch circle constraint', 'face topology') and get "
            "the matching commands, each with its exact id, documentation and the JSON schema of its "
            "params. Then run one with call_command using that id and params that follow the schema."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words describing the operation you need."},
                "limit": {"type": "integer", "minimum": 1, "description": "Maximum number of commands to return."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "call_command",
        "annotations": _annotations(False, True, False),  # some commands delete or overwrite
        "description": (
            "Run one FreeCAD registry command. Use an id returned by find_commands (e.g. "
            "'partdesign.pad') and params that match exactly the params schema find_commands showed; "
            "params are validated before anything runs and an error names the offending field. "
            "Each mutating command runs as one undoable transaction followed by a recompute, and its "
            "result includes `verification`: recompute status, invalid/errored objects, and for "
            "sketches their degrees of freedom and conflicting/redundant/malformed constraints. "
            "Read `verification` after every call and fix problems before continuing. Errors list "
            "valid options or closest matches for unknown commands and references."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command id from find_commands, e.g. 'sketch.create'."},
                "params": {"type": "object", "description": "Arguments following the command's params schema; {} if none."},
            },
            "required": ["command", "params"],
            "additionalProperties": False,
        },
    },
    {
        "name": "inspect_document",
        "annotations": _annotations(True, False, True),
        "description": (
            "Describe the active FreeCAD document: object tree with type, label, placement, bounding "
            "box and validity, and sketches with their degrees of freedom. Use it to orient yourself "
            "before modelling and to check the result after changes."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "screenshot",
        "annotations": _annotations(False, False, True),  # it moves the user's camera
        "description": (
            "Capture the FreeCAD 3D view as a PNG image to check the model visually. The view is fit "
            "to all objects. Requires the FreeCAD GUI; a headless FreeCAD returns a gui_required error."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "view": {"type": "string", "description": "Camera direction: iso, front, back, top, bottom, left or right."},
                "width": {"type": "integer", "minimum": 1, "description": "Image width in pixels."},
                "height": {"type": "integer", "minimum": 1, "description": "Image height in pixels."},
            },
            "additionalProperties": False,
        },
    },
]
TOOL_NAMES = {t["name"] for t in TOOLS}


class ToolInputError(Exception):
    pass


def _check_args(name, args):
    """Validate arguments against the tool's inputSchema (flat subset used above)."""
    schema = next(t["inputSchema"] for t in TOOLS if t["name"] == name)
    props = schema["properties"]
    for key in schema.get("required", []):
        if key not in args:
            raise ToolInputError("%s: missing required argument '%s'" % (name, key))
    for key, value in args.items():
        if key not in props:
            raise ToolInputError("%s: unknown argument '%s' (allowed: %s)" % (name, key, ", ".join(props) or "none"))
        kind = props[key]["type"]
        ok = {
            "string": isinstance(value, str),
            "object": isinstance(value, dict),
            "integer": isinstance(value, int) and not isinstance(value, bool),
        }[kind]
        if not ok:
            raise ToolInputError("%s: argument '%s' must be of type %s" % (name, key, kind))
        if kind == "integer" and value < props[key].get("minimum", value):
            raise ToolInputError("%s: argument '%s' must be >= %d" % (name, key, props[key]["minimum"]))


def _text(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _json_text(obj, is_error=False):
    return _text(json.dumps(obj, ensure_ascii=False), is_error)


def run_tool(bridge, name, args):
    """Return an MCP CallToolResult for a known tool name."""
    try:
        _check_args(name, args)
    except ToolInputError as exc:
        return _text(str(exc), True)

    if name == "find_commands":
        method, params = "find", dict(args)
    elif name == "call_command":
        method, params = "call", {"tool": args["command"], "params": args["params"]}
    elif name == "inspect_document":
        method, params = "inspect", {}
    else:
        method, params = "screenshot", dict(args)

    try:
        ok, payload = bridge.request(method, params)
    except BridgeUnavailable as exc:
        return _text(str(exc), True)
    if not ok:
        return _json_text(payload, True)
    if name != "screenshot":
        return _json_text(payload)

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), str):
        return _text("FreeCAD bridge returned a screenshot without image data.", True)
    note = "Screenshot %sx%s PNG, view %s." % (payload.get("width", "?"), payload.get("height", "?"),
                                              args.get("view", "current"))
    return {
        "content": [
            {"type": "image", "data": payload["data"], "mimeType": payload.get("mime") or "image/png"},
            {"type": "text", "text": note},
        ],
        "isError": False,
    }


# --------------------------------------------------------------------------- JSON-RPC loop


def _error(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def handle_message(bridge, msg):
    """Return the response object for one parsed message, or None for notifications."""
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        if isinstance(msg, dict) and "method" not in msg and ("result" in msg or "error" in msg):
            return None  # a response to a request we never send; ignore
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method = msg["method"]
    if "id" not in msg:
        return None  # notification (notifications/initialized, cancelled, ...): never answered
    rid = msg["id"]
    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _error(rid, -32602, "params must be an object")

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": _instructions(),
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        if name not in TOOL_NAMES:
            return _error(rid, -32602, "Unknown tool: %r (available: %s)" % (name, ", ".join(sorted(TOOL_NAMES))))
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _error(rid, -32602, "arguments must be an object")
        result = run_tool(bridge, name, args)
    else:
        return _error(rid, -32601, "Method not found: %s" % method)
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _respond(bridge, msg):
    try:
        return handle_message(bridge, msg)
    except Exception as exc:  # never die on one bad request
        log("internal error: %r" % exc)
        rid = msg.get("id") if isinstance(msg, dict) else None
        return _error(rid, -32603, "Internal error: %s" % exc)


def serve(bridge, stdin, stdout):
    """Read messages on this thread; tool calls run one at a time, in order, on a worker thread.

    Everything else (ping, initialize, tools/list) is answered at once, also while a tool call runs.
    """
    write_lock = threading.Lock()

    def reply(resp):
        if resp is None:
            return
        try:
            data = json.dumps(resp, ensure_ascii=False).encode("utf-8") + b"\n"
        except UnicodeEncodeError:  # a lone surrogate (JSON allows "\ud800"): send it escaped
            data = json.dumps(resp).encode("ascii") + b"\n"
        with write_lock:
            stdout.write(data)
            stdout.flush()

    calls = queue.Queue()

    def run_calls():
        while True:
            msg = calls.get()
            if msg is None:
                return
            reply(_respond(bridge, msg))

    worker = threading.Thread(target=run_calls, name="tool-calls", daemon=True)
    worker.start()
    try:
        for raw in stdin:
            if not raw.strip():
                continue
            try:
                msg = json.loads(raw.decode("utf-8"))
            except ValueError:
                reply(_error(None, -32700, "Parse error"))
                continue
            if isinstance(msg, dict) and msg.get("method") == "tools/call" and "id" in msg:
                calls.put(msg)
            else:
                reply(_respond(bridge, msg))
    finally:
        calls.put(None)
    worker.join()  # stdin EOF: answer the calls already received


# --------------------------------------------------------------------------- headless child


def start_headless(freecadcmd):
    tmpdir = tempfile.mkdtemp(prefix="maxfcagent-")  # created 0700
    bridge_file = os.path.join(tmpdir, "bridge.json")
    lock_state_file = os.path.join(tmpdir, "lock-state")  # written by tools/freecadcmd-locked
    env = dict(os.environ, MAXFCAGENT_BRIDGE_FILE=bridge_file, MAXFCAGENT_LOCK_STATE_FILE=lock_state_file)
    log("starting headless FreeCAD: %s %s" % (freecadcmd, HEADLESS_SCRIPT))
    try:
        # Audited: the user who starts the server names the program in --headless, the script is ours, no shell
        # (added nosec B603)
        child = subprocess.Popen(  # nosec B603
            [freecadcmd, HEADLESS_SCRIPT],
            stdin=subprocess.DEVNULL,
            stdout=sys.stderr.fileno(),  # FreeCAD console output must never reach the MCP stdout
            env=env,
        )
    except BaseException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    return child, tmpdir, bridge_file, lock_state_file


def stop_child(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=CHILD_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main(argv=None):
    parser = argparse.ArgumentParser(description="MaxFCAgent MCP stdio server (FreeCAD bridge client).")
    parser.add_argument("--headless", metavar="FREECADCMD",
                        help="spawn a private headless FreeCAD bridge with this FreeCADCmd executable")
    opts = parser.parse_args(argv)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    child = tmpdir = None
    try:
        if opts.headless:
            try:
                child, tmpdir, bridge_file, lock_state_file = start_headless(opts.headless)
            except OSError as exc:
                log("cannot start headless FreeCAD %r: %s" % (opts.headless, exc))
                return 2
            bridge = BridgeClient(bridge_file, child, time.monotonic() + HEADLESS_START_TIMEOUT, lock_state_file)
        else:
            bridge = BridgeClient(bridge_file_path())
        serve(bridge, sys.stdin.buffer, sys.stdout.buffer)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    finally:
        if child is not None:
            stop_child(child)
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
