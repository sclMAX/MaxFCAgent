"""Tests for mcp/maxfcagent_mcp.py, run against a fake bridge (no FreeCAD)."""

# Audited: runs this repository's MCP server with this Python, no shell; the token is invented
# (added nosec B105 B404 B603)
import importlib.util
import json
import os
import queue
import shutil
import socket
import stat
import subprocess  # nosec B404
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(REPO, "mcp", "maxfcagent_mcp.py")
sys.path.insert(0, HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from fake_bridge import PNG_B64, FakeBridge  # noqa: E402
from host_os import WINDOWS, without_getuid  # noqa: E402

from freecad.maxfcagent import bridge  # noqa: E402

NEEDS_OWNERS = unittest.skipIf(WINDOWS, "needs POSIX owners and modes; Windows uses %LOCALAPPDATA%")
TOOL_NAMES = {"find_commands", "call_command", "inspect_document", "screenshot"}


def load_server_module():
    """The MCP server as a module, to drive its bridge client in this process."""
    spec = importlib.util.spec_from_file_location("maxfcagent_mcp", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class McpProcess:
    """The real MCP server as a subprocess, spoken to over stdio."""

    def __init__(self, env, args=(), server=SERVER):
        self.proc = subprocess.Popen(  # nosec B603
            [sys.executable, server, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.lines = queue.Queue()
        self.stderr = []
        self._readers = [
            threading.Thread(target=self._pump, args=(self.proc.stdout, self.lines), daemon=True),
            threading.Thread(target=self._drain, daemon=True),
        ]
        for reader in self._readers:
            reader.start()
        self._next = 0

    @staticmethod
    def _pump(stream, q):
        for line in stream:
            q.put(line)
        q.put(None)

    def _drain(self):
        for line in self.proc.stderr:
            self.stderr.append(line.decode("utf-8", "replace"))

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, obj):
        self.send_raw(json.dumps(obj).encode("utf-8") + b"\n")

    def recv(self, timeout=20):
        line = self.lines.get(timeout=timeout)
        if line is None:
            raise AssertionError("server closed stdout; stderr:\n" + "".join(self.stderr))
        return json.loads(line.decode("utf-8"))  # every stdout line must be JSON

    def request(self, method, params=None, timeout=20):
        self._next += 1
        msg = {"jsonrpc": "2.0", "id": self._next, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        resp = self.recv(timeout)
        assert resp.get("id") == self._next, resp
        return resp

    def call_tool(self, name, arguments, timeout=20):
        return self.request("tools/call", {"name": name, "arguments": arguments}, timeout)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for reader in self._readers:  # closing a stream a thread still reads from raises in that thread
            reader.join(5)
        for s in (self.proc.stdout, self.proc.stderr):
            s.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.bridge_file = os.path.join(self.tmp, "bridge.json")
        self.env = dict(os.environ, MAXFCAGENT_BRIDGE_FILE=self.bridge_file)
        self.bridge = None
        self.mcp = None

    def tearDown(self):
        if self.mcp is not None:
            self.mcp.close()
        if self.bridge is not None:
            self.bridge.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, with_bridge=True):
        if with_bridge:
            self.bridge = FakeBridge(self.bridge_file).start()
        self.mcp = McpProcess(self.env)
        return self.mcp

    def result_text(self, resp):
        self.assertIn("result", resp, resp)
        content = resp["result"]["content"]
        texts = [c["text"] for c in content if c["type"] == "text"]
        self.assertTrue(texts, content)
        return texts[0]


class ProtocolTests(Base):
    def test_initialize_echoes_supported_version(self):
        mcp = self.start(with_bridge=False)
        resp = mcp.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                          "clientInfo": {"name": "t", "version": "0"}})
        self.assertEqual(resp["jsonrpc"], "2.0")
        res = resp["result"]
        self.assertEqual(res["protocolVersion"], "2025-03-26")
        self.assertEqual(res["capabilities"], {"tools": {}})
        self.assertEqual(res["serverInfo"]["name"], "maxfcagent")

    def test_initialize_instructions_keep_the_tools_and_add_the_skill_index(self):
        mcp = self.start(with_bridge=False)
        instructions = mcp.request("initialize", {"protocolVersion": "2025-06-18"})["result"]["instructions"]
        self.assertIn("find_commands to discover commands", instructions)
        self.assertIn('call_command {"command": "skill_reference", "params": {"name": "<name>"}}', instructions)
        for name in ("partdesign", "sketcher", "techdraw"):
            self.assertIn("\n- %s: Trigger: " % name, instructions)

    def test_initialize_instructions_without_the_skill_index_script_keep_the_tools(self):
        module = load_server_module()
        with mock.patch.object(module, "SKILL_INDEX_SCRIPT", os.path.join(REPO, "no-such-skill_index.py")):
            self.assertIsNone(module._load_skill_index())
        with mock.patch.object(module, "skill_index", None):
            self.assertEqual(module._instructions(), module.TOOL_INSTRUCTIONS)

    def test_initialize_without_a_loadable_skill_index_still_answers_with_the_tool_instructions(self):
        # The server copied into a tree whose freecad/maxfcagent/skill_index.py is missing, or raises on load.
        cases = {"missing": None, "raises": "raise RuntimeError('broken index')\n"}
        for case, source in cases.items():
            with self.subTest(case=case):
                root = os.path.join(self.tmp, case)
                os.makedirs(os.path.join(root, "mcp"))
                os.makedirs(os.path.join(root, "freecad", "maxfcagent"))
                server = os.path.join(root, "mcp", "maxfcagent_mcp.py")
                shutil.copy(SERVER, server)
                if source is not None:
                    with open(os.path.join(root, "freecad", "maxfcagent", "skill_index.py"), "w") as fh:
                        fh.write(source)
                mcp = McpProcess(self.env, server=server)
                try:
                    resp = mcp.request("initialize", {"protocolVersion": "2025-06-18"})
                    self.assertIn("result", resp, "".join(mcp.stderr))
                    self.assertEqual(resp["result"]["instructions"], load_server_module().TOOL_INSTRUCTIONS)
                finally:
                    mcp.close()
                self.assertIn("maxfcagent_mcp: no skill index", "".join(mcp.stderr))

    def test_initialize_unknown_version_falls_back(self):
        mcp = self.start(with_bridge=False)
        for version in ("2024-11-05", "2025-06-18"):
            self.assertEqual(mcp.request("initialize", {"protocolVersion": version})["result"]["protocolVersion"],
                             version)
        resp = mcp.request("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(resp["result"]["protocolVersion"], "2025-06-18")

    def test_initialized_notification_gets_no_reply_and_ping_works(self):
        mcp = self.start(with_bridge=False)
        mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        resp = mcp.request("ping")
        self.assertEqual(resp["result"], {})

    def test_unknown_method_is_32601(self):
        mcp = self.start(with_bridge=False)
        resp = mcp.request("resources/list")
        self.assertEqual(resp["error"]["code"], -32601)
        self.assertNotIn("result", resp)

    def test_malformed_line_is_32700_and_server_keeps_going(self):
        mcp = self.start(with_bridge=False)
        mcp.send_raw(b"{not json\n")
        resp = mcp.recv()
        self.assertEqual(resp["error"]["code"], -32700)
        self.assertIsNone(resp["id"])
        self.assertEqual(mcp.request("ping")["result"], {})

    def test_unknown_tool_is_32602(self):
        mcp = self.start(with_bridge=False)
        resp = mcp.call_tool("no_such_tool", {})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_tools_list_names_and_schemas(self):
        mcp = self.start(with_bridge=False)
        tools = {t["name"]: t for t in mcp.request("tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), TOOL_NAMES)
        for tool in tools.values():
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["description"].strip())
        find = tools["find_commands"]["inputSchema"]
        self.assertEqual(find["required"], ["query"])
        self.assertEqual(find["properties"]["query"]["type"], "string")
        self.assertEqual(find["properties"]["limit"]["type"], "integer")
        call = tools["call_command"]["inputSchema"]
        self.assertEqual(sorted(call["required"]), ["command", "params"])
        self.assertEqual(call["properties"]["command"]["type"], "string")
        self.assertEqual(call["properties"]["params"]["type"], "object")
        self.assertEqual(tools["inspect_document"]["inputSchema"].get("properties", {}), {})
        shot = tools["screenshot"]["inputSchema"]
        self.assertEqual(set(shot["properties"]), {"view", "width", "height"})
        self.assertEqual(shot.get("required", []), [])
        # The descriptions teach the workflow to the LLM.
        self.assertIn("find_commands", tools["call_command"]["description"])
        self.assertIn("verification", tools["call_command"]["description"])

    def test_tools_list_annotations_say_what_each_tool_does(self):
        mcp = self.start(with_bridge=False)
        tools = {t["name"]: t["annotations"] for t in mcp.request("tools/list")["result"]["tools"]}
        reads = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
        self.assertEqual(tools, {
            "find_commands": reads,
            "inspect_document": reads,
            "screenshot": dict(reads, readOnlyHint=False),  # it moves the user's camera
            "call_command": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False,
                             "openWorldHint": False},
        })


class ForwardingTests(Base):
    def test_find_commands_forwards_exact_request(self):
        mcp = self.start()
        resp = mcp.call_tool("find_commands", {"query": "pad", "limit": 5})
        self.assertFalse(resp["result"].get("isError", False))
        self.assertEqual(json.loads(self.result_text(resp)), self.bridge.results["find"])
        req = self.bridge.requests[-1]
        self.assertEqual(set(req), {"id", "token", "method", "params"})
        self.assertEqual(req["token"], self.bridge.token)
        self.assertEqual(req["method"], "find")
        self.assertEqual(req["params"], {"query": "pad", "limit": 5})

    def test_find_commands_without_limit(self):
        mcp = self.start()
        mcp.call_tool("find_commands", {"query": "sketch"})
        self.assertEqual(self.bridge.requests[-1]["params"], {"query": "sketch"})

    def test_call_command_forwards_tool_and_params(self):
        mcp = self.start()
        resp = mcp.call_tool("call_command", {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 10}})
        self.assertFalse(resp["result"].get("isError", False))
        self.assertEqual(json.loads(self.result_text(resp)), self.bridge.results["call"])
        req = self.bridge.requests[-1]
        self.assertEqual(req["token"], self.bridge.token)
        self.assertEqual(req["method"], "call")
        self.assertEqual(req["params"], {"tool": "partdesign.pad", "params": {"sketch": "Sketch", "length": 10}})

    def test_request_ids_are_distinct(self):
        mcp = self.start()
        mcp.call_tool("inspect_document", {})
        mcp.call_tool("inspect_document", {})
        ids = [r["id"] for r in self.bridge.requests]
        self.assertEqual(len(set(ids)), 2)

    def test_inspect_document(self):
        mcp = self.start()
        resp = mcp.call_tool("inspect_document", {})
        self.assertEqual(json.loads(self.result_text(resp)), self.bridge.results["inspect"])
        req = self.bridge.requests[-1]
        self.assertEqual((req["method"], req["params"]), ("inspect", {}))

    def test_bridge_error_becomes_is_error_with_error_json(self):
        mcp = self.start()
        error = {"code": "invalid_params", "message": "length: must be > 0", "details": {"field": "length"}}
        self.bridge.errors["call"] = error
        resp = mcp.call_tool("call_command", {"command": "partdesign.pad", "params": {"length": -1}})
        self.assertIs(resp["result"]["isError"], True)
        self.assertEqual(json.loads(self.result_text(resp)), error)

    def test_screenshot_returns_image_content(self):
        mcp = self.start()
        resp = mcp.call_tool("screenshot", {"view": "iso", "width": 640, "height": 480})
        self.assertFalse(resp["result"].get("isError", False))
        content = resp["result"]["content"]
        self.assertEqual(content[0], {"type": "image", "data": PNG_B64, "mimeType": "image/png"})
        self.assertEqual(content[1]["type"], "text")
        self.assertIn("640", content[1]["text"])
        req = self.bridge.requests[-1]
        self.assertEqual((req["method"], req["params"]), ("screenshot", {"view": "iso", "width": 640, "height": 480}))

    def test_screenshot_without_args_sends_empty_params(self):
        mcp = self.start()
        mcp.call_tool("screenshot", {})
        self.assertEqual(self.bridge.requests[-1]["params"], {})

    def test_screenshot_gui_required_error(self):
        mcp = self.start()
        self.bridge.errors["screenshot"] = {"code": "gui_required", "message": "no GUI"}
        resp = mcp.call_tool("screenshot", {})
        self.assertIs(resp["result"]["isError"], True)
        self.assertEqual(json.loads(self.result_text(resp))["code"], "gui_required")

    def test_unauthorized_from_bridge_is_error(self):
        mcp = self.start()
        self.bridge.write_file(token="00" * 16)  # file token no longer matches the bridge
        resp = mcp.call_tool("inspect_document", {})
        self.assertIs(resp["result"]["isError"], True)
        self.assertEqual(json.loads(self.result_text(resp))["code"], "unauthorized")

    def test_missing_required_argument_is_error(self):
        mcp = self.start()
        resp = mcp.call_tool("find_commands", {})
        self.assertIs(resp["result"]["isError"], True)
        self.assertIn("query", self.result_text(resp))
        self.assertEqual(self.bridge.requests, [])


class BridgeDownTests(Base):
    def assert_actionable(self, resp):
        self.assertIs(resp["result"]["isError"], True)
        text = self.result_text(resp)
        self.assertIn(self.bridge_file, text)
        self.assertIn("--headless", text)
        self.assertIn("FreeCAD", text)

    def test_no_bridge_file(self):
        mcp = self.start(with_bridge=False)
        self.assert_actionable(mcp.call_tool("inspect_document", {}))

    def test_stale_bridge_file(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        with open(self.bridge_file, "w") as fh:
            json.dump({"port": port, "token": "ab", "pid": 1, "version": "x"}, fh)  # nosec B105
        mcp = self.start(with_bridge=False)
        self.assert_actionable(mcp.call_tool("find_commands", {"query": "pad"}))

    def test_bridge_started_later_is_picked_up(self):
        mcp = self.start(with_bridge=False)
        self.assertIs(mcp.call_tool("inspect_document", {})["result"]["isError"], True)
        self.bridge = FakeBridge(self.bridge_file).start()
        resp = mcp.call_tool("inspect_document", {})
        self.assertFalse(resp["result"].get("isError", False))


class FallbackBridgeFileTests(Base):
    """S4: the fallback bridge file (no env, no XDG_RUNTIME_DIR) lives in a shared temp dir: trust it only
    when it and its directory belong to this user and the directory is 0700."""

    def setUp(self):
        super().setUp()
        self.env = {k: v for k, v in os.environ.items() if k not in ("MAXFCAGENT_BRIDGE_FILE", "XDG_RUNTIME_DIR")}
        self.env["TMPDIR"] = self.tmp
        if not WINDOWS:
            self.dir = os.path.join(self.tmp, "maxfcagent-%d" % os.getuid())
            self.bridge_file = os.path.join(self.dir, "bridge.json")

    def make_dir(self, mode):
        os.mkdir(self.dir)
        os.chmod(self.dir, mode)

    @NEEDS_OWNERS
    def test_directory_open_to_others_is_refused(self):
        self.make_dir(0o755)
        mcp = self.start()
        resp = mcp.call_tool("call_command", {"command": "partdesign.pad", "params": {}})
        self.assertIs(resp["result"]["isError"], True)
        self.assertIn("refusing to trust bridge file %s: its directory %s has mode 0755, not 0700"
                      % (self.bridge_file, self.dir), self.result_text(resp))
        self.assertEqual(self.bridge.requests, [], "nothing was sent to the untrusted bridge")

    @NEEDS_OWNERS
    def test_private_directory_is_used(self):
        self.make_dir(0o700)
        mcp = self.start()
        resp = mcp.call_tool("inspect_document", {})
        self.assertFalse(resp["result"].get("isError", False), resp)
        self.assertEqual(self.bridge.requests[-1]["method"], "inspect")

    @NEEDS_OWNERS
    def test_bridge_file_or_directory_of_another_user_is_refused(self):
        self.make_dir(0o700)
        self.bridge = FakeBridge(self.bridge_file).start()
        server = load_server_module()
        other = os.getuid() + 4242
        with mock.patch.object(tempfile, "tempdir", self.tmp), mock.patch.object(os, "getuid", return_value=other):
            # This user is now ``other``: the fallback dir of ``other`` belongs to the real user.
            other_dir = os.path.join(self.tmp, "maxfcagent-%d" % other)
            os.rename(self.dir, other_dir)
            client = server.BridgeClient(os.path.join(other_dir, "bridge.json"))
            result = server.run_tool(client, "inspect_document", {})
        self.assertIs(result["isError"], True)
        self.assertIn("its directory %s belongs to uid %d, not %d" % (other_dir, os.getuid(), other),
                      result["content"][0]["text"])
        self.assertEqual(self.bridge.requests, [])

    def test_windows_finds_and_uses_the_bridge_without_getuid(self):
        """Windows has no os.getuid: the server looks where the bridge writes, %LOCALAPPDATA%, and calls it."""
        env = dict(self.env, LOCALAPPDATA=os.path.join(self.tmp, "Local"))
        server = load_server_module()
        with mock.patch.dict(os.environ, env, clear=True), without_getuid():
            path = server.bridge_file_path()
            self.assertEqual(path, os.path.join(self.tmp, "Local", "maxfcagent", "bridge.json"))
            self.assertEqual(path, bridge.bridge_file_path(), "the bridge writes it there")
            os.makedirs(os.path.dirname(path))
            self.bridge = FakeBridge(path).start()
            result = server.run_tool(server.BridgeClient(path), "inspect_document", {})
            os.environ["XDG_RUNTIME_DIR"] = self.tmp
            self.assertEqual(server.bridge_file_path(), path)
            del os.environ["LOCALAPPDATA"]
            self.assertEqual(server.bridge_file_path(), bridge.bridge_file_path())
        self.assertFalse(result.get("isError", False), result)
        self.assertEqual([r["method"] for r in self.bridge.requests], ["inspect"])


class CallTimeoutTests(Base):
    def test_timeout_says_the_outcome_is_unknown_and_to_inspect_first(self):
        self.bridge = FakeBridge(self.bridge_file).start()
        self.bridge.delays["call"] = 2
        server = load_server_module()
        with mock.patch.object(server, "CALL_TIMEOUT", 0.5):
            result = server.run_tool(server.BridgeClient(self.bridge_file), "call_command",
                                     {"command": "partdesign.pad", "params": {}})
        self.assertIs(result["isError"], True)
        text = result["content"][0]["text"]
        self.assertIn("did not answer within 0.5 s", text)
        self.assertIn("The outcome of the command is unknown", text)
        self.assertIn("Run inspect_document before retrying", text)
        self.assertEqual(len(self.bridge.requests), 1, "sent once, never retried")


class ConcurrencyTests(Base):
    def test_ping_is_answered_while_a_tool_call_is_in_flight(self):
        mcp = self.start()
        self.bridge.delays["call"] = 3
        mcp.send({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                  "params": {"name": "call_command", "arguments": {"command": "partdesign.pad", "params": {}}}})
        time.sleep(0.3)  # the call is in flight
        mcp.send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(mcp.recv(timeout=1.5), {"jsonrpc": "2.0", "id": 2, "result": {}})
        call = mcp.recv(timeout=20)
        self.assertEqual(call["id"], 1)
        self.assertFalse(call["result"].get("isError", False), call)
        self.assertEqual(json.loads(self.result_text(call)), self.bridge.results["call"])

    def test_calls_still_run_one_at_a_time_in_order(self):
        mcp = self.start()
        self.bridge.delays["call"] = 0.5
        for rid in (1, 2):
            mcp.send({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {
                "name": "call_command", "arguments": {"command": "c%d" % rid, "params": {}}}})
        self.assertEqual([mcp.recv()["id"], mcp.recv()["id"]], [1, 2])
        self.assertEqual([r["params"]["tool"] for r in self.bridge.requests], ["c1", "c2"])


# Python imports sitecustomize before the script it was given, here headless_serve.py.
FAKE_IN_PYTHON = """import os, runpy, sys
if os.path.basename(sys.orig_argv[-1]) == "headless_serve.py":
    sys.argv = sys.orig_argv
    runpy.run_path(%r, run_name="__main__")
    os._exit(0)
""" % os.path.join(HERE, "fake_bridge.py")


class HeadlessTests(Base):
    def fake_freecadcmd(self, **env):
        log = os.path.join(self.tmp, "fake.log")
        if WINDOWS:  # it runs no script as a program: this Python is FreeCADCmd, and turns into the fake as it starts
            with open(os.path.join(self.tmp, "sitecustomize.py"), "w", encoding="utf-8") as fh:
                fh.write(FAKE_IN_PYTHON)
            env = dict(os.environ, MAXFCAGENT_FAKE_LOG=log, PYTHONPATH=self.tmp, **env)
            env.pop("MAXFCAGENT_BRIDGE_FILE", None)
            return sys.executable, env, log
        fake_cmd = os.path.join(self.tmp, "FreeCADCmd")
        with open(fake_cmd, "w") as fh:
            fh.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, os.path.join(HERE, "fake_bridge.py")))
        os.chmod(fake_cmd, 0o700)
        env = dict(os.environ, MAXFCAGENT_FAKE_LOG=log, **env)
        env.pop("MAXFCAGENT_BRIDGE_FILE", None)
        return fake_cmd, env, log

    def test_dead_child_is_reported_with_its_exit_code_on_every_call(self):
        fake_cmd, env, log = self.fake_freecadcmd(MAXFCAGENT_FAKE_CRASH_AFTER="1")
        self.mcp = mcp = McpProcess(env, ["--headless", fake_cmd])
        self.assertFalse(mcp.call_tool("inspect_document", {}, timeout=60)["result"].get("isError", False))
        with open(log) as fh:
            pid = json.loads(fh.readline())["pid"]
        deadline = time.time() + 10
        while time.time() < deadline and not _exited(pid):
            time.sleep(0.05)
        for _ in range(2):
            resp = mcp.call_tool("call_command", {"command": "partdesign.pad", "params": {}})
            self.assertIs(resp["result"]["isError"], True)
            text = self.result_text(resp)
            self.assertIn("the headless FreeCAD exited with code 7", text)
            self.assertNotIn("--headless", text)
        with open(log) as fh:
            requests = [json.loads(line) for line in fh if '"request"' in line]
        self.assertEqual(len(requests), 1, "nothing was sent after the child died")

    def test_child_that_cannot_start_leaves_no_private_dir(self):
        tmpdir = os.path.join(self.tmp, "t")
        os.mkdir(tmpdir)
        env = dict(os.environ, TMPDIR=tmpdir)
        env.pop("MAXFCAGENT_BRIDGE_FILE", None)
        proc = subprocess.run([sys.executable, SERVER, "--headless",  # nosec B603
                               os.path.join(self.tmp, "missing-FreeCADCmd")],
                              stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=30)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, b"")
        self.assertIn(b"cannot start headless FreeCAD", proc.stderr)
        self.assertEqual(os.listdir(tmpdir), [], "the private bridge dir was removed")

    def test_headless_spawns_child_with_private_bridge_file_and_terminates_it(self):
        fake_cmd, env, log = self.fake_freecadcmd()
        self.mcp = mcp = McpProcess(env, ["--headless", fake_cmd])
        mcp.request("initialize", {"protocolVersion": "2025-06-18"})
        resp = mcp.call_tool("find_commands", {"query": "pad"}, timeout=60)
        self.assertFalse(resp["result"].get("isError", False), resp)

        with open(log) as fh:
            entries = [json.loads(line) for line in fh]
        start = entries[0]
        self.assertEqual(start["argv"], [os.path.join(REPO, "freecad", "maxfcagent", "headless_serve.py")])
        bridge_dir = os.path.dirname(start["bridge_file"])
        if not WINDOWS:  # which has no such modes
            self.assertEqual(stat.S_IMODE(os.stat(bridge_dir).st_mode), 0o700)
        self.assertNotEqual(start["bridge_file"], self.bridge_file)
        self.assertEqual(entries[-1]["request"]["method"], "find")

        mcp.proc.stdin.close()  # EOF -> server terminates the child and exits
        mcp.proc.wait(timeout=20)
        deadline = time.time() + 10
        while time.time() < deadline and _alive(start["pid"]):
            time.sleep(0.1)
        self.assertFalse(_alive(start["pid"]), "headless child still running")


# The real server with a short start-up budget: argv is <budget seconds> <server args...>.
SHORT_BUDGET_SERVER = """import importlib.util, sys
spec = importlib.util.spec_from_file_location("maxfcagent_mcp", %r)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
server.HEADLESS_START_TIMEOUT = float(sys.argv[1])
server.LOCK_WAIT_TIMEOUT = float(sys.argv[2])
sys.exit(server.main(sys.argv[3:]))
""" % SERVER

# Stands in for tools/freecadcmd-locked: queued on the shared lock for $FAKE_LOCK_WAIT s, then either gives up
# like flock -w (exit $FAKE_LOCK_EXIT) or starts "FreeCAD": the fake bridge, or one that never writes its file.
FAKE_LOCKED = """#!/bin/sh
echo waiting > "$MAXFCAGENT_LOCK_STATE_FILE"
sleep "$FAKE_LOCK_WAIT"
[ -n "$FAKE_LOCK_EXIT" ] && exit "$FAKE_LOCK_EXIT"
echo locked > "$MAXFCAGENT_LOCK_STATE_FILE"
[ -n "$FAKE_NO_BRIDGE" ] && exec sleep 60
exec "%s" "%s" "$@"
""" % (sys.executable, os.path.join(HERE, "fake_bridge.py"))


@unittest.skipIf(WINDOWS, "only tools/freecadcmd-locked, a Linux shell script, waits for the shared lock")
class HeadlessLockWaitTests(Base):
    """S9: time queued on the shared FreeCAD lock does not count against the start-up budget."""

    BUDGET = 2.0
    LOCK_WAIT = 60.0  # the server's ceiling on the launcher's lock wait, far above every fake wait but one

    def start_server(self, lock_wait=LOCK_WAIT, **env):
        runner = os.path.join(self.tmp, "server.py")
        launcher = os.path.join(self.tmp, "freecadcmd-locked")
        with open(runner, "w") as fh:
            fh.write(SHORT_BUDGET_SERVER)
        with open(launcher, "w") as fh:
            fh.write(FAKE_LOCKED)
        os.chmod(launcher, 0o700)
        env = dict(os.environ, MAXFCAGENT_FAKE_LOG=os.path.join(self.tmp, "fake.log"), **env)
        env.pop("MAXFCAGENT_BRIDGE_FILE", None)
        self.started = time.monotonic()
        self.mcp = McpProcess(env, [str(self.BUDGET), str(lock_wait), "--headless", launcher], server=runner)
        return self.mcp

    def first_call(self):
        resp = self.mcp.call_tool("find_commands", {"query": "pad"}, timeout=30)
        return resp, time.monotonic() - self.started

    def stderr(self):
        return "".join(self.mcp.stderr)

    def test_lock_wait_longer_than_the_budget_succeeds(self):
        self.start_server(FAKE_LOCK_WAIT="4")
        resp, elapsed = self.first_call()
        self.assertFalse(resp["result"].get("isError", False), resp)
        self.assertGreaterEqual(elapsed, 4)
        self.assertIn("waiting for the shared FreeCAD lock", self.stderr())

    def test_start_that_never_writes_the_bridge_file_fails_within_the_budget_after_start(self):
        self.start_server(FAKE_LOCK_WAIT="3", FAKE_NO_BRIDGE="1")
        resp, elapsed = self.first_call()
        self.assertIs(resp["result"]["isError"], True)
        self.assertIn("the headless FreeCAD did not write the bridge file within 2 s of starting",
                      self.result_text(resp))
        self.assertGreaterEqual(elapsed, 3 + self.BUDGET - 0.5)  # the budget may start one 0.1 s poll early
        self.assertLess(elapsed, 3 + self.BUDGET + 5)

    def test_child_that_dies_while_waiting_for_the_lock_fails_at_once(self):
        self.start_server(FAKE_LOCK_WAIT="3", FAKE_LOCK_EXIT="1")
        resp, elapsed = self.first_call()
        self.assertIs(resp["result"]["isError"], True)
        self.assertIn("the headless FreeCAD launcher exited with code 1 while waiting for the shared FreeCAD lock",
                      self.result_text(resp))
        self.assertGreaterEqual(elapsed, 3)
        self.assertLess(elapsed, 3 + 5)

    def test_lock_wait_that_never_ends_fails_after_the_lock_wait_plus_the_budget(self):
        # S10: a launcher that stays "waiting" (it hangs, or its own -w is longer) does not hang the server.
        self.start_server(lock_wait=1, FAKE_LOCK_WAIT="20")
        resp, elapsed = self.first_call()
        self.assertIs(resp["result"].get("isError"), True, resp)
        self.assertIn("the headless FreeCAD launcher still waits for the shared FreeCAD lock after 3 s",
                      self.result_text(resp))
        self.assertGreaterEqual(elapsed, 1 + self.BUDGET - 0.5)
        self.assertLess(elapsed, 1 + self.BUDGET + 5)


class FakeChild:
    """A headless child for BridgeClient: alive until ``exit_code`` is set; ``on_poll`` runs at each poll."""

    def __init__(self, exit_code=None, on_poll=None):
        self.exit_code, self.on_poll = exit_code, on_poll

    def poll(self):
        if self.on_poll is not None:
            self.on_poll()
        return self.exit_code


class BridgeClientLockStateTests(unittest.TestCase):
    """S10: the start-up wait of BridgeClient, in this process."""

    def setUp(self):
        self.server = load_server_module()
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bridge_file = os.path.join(self.tmp, "bridge.json")
        self.state = os.path.join(self.tmp, "lock-state")

    def write_state(self, text):
        with open(self.state, "w") as fh:
            fh.write(text + "\n")

    def test_lock_state_is_read_after_poll_reports_the_exit(self):
        # The launcher got the lock and FreeCAD died between two reads: the exit is not blamed on the lock wait.
        self.write_state("waiting")
        child = FakeChild(exit_code=1, on_poll=lambda: self.write_state("locked"))
        client = self.server.BridgeClient(self.bridge_file, child, time.monotonic() + 30, self.state)
        with self.assertRaises(self.server.BridgeUnavailable) as caught:
            client._wait_for_child_file()
        self.assertIn("the headless FreeCAD exited with code 1 before writing the bridge file", str(caught.exception))

    def test_failed_state_write_is_not_reported_as_an_exit_while_waiting(self):
        # S5: the launcher could not write "locked" over "waiting"; it exits with LAUNCHER_STATE_WRITE_FAILED.
        self.write_state("waiting")
        child = FakeChild(exit_code=self.server.LAUNCHER_STATE_WRITE_FAILED)
        client = self.server.BridgeClient(self.bridge_file, child, time.monotonic() + 30, self.state)
        with self.assertRaises(self.server.BridgeUnavailable) as caught:
            client._wait_for_child_file()
        self.assertIn("the headless FreeCAD launcher could not write its lock state file %s (exit code 3)"
                      % self.state, str(caught.exception))
        self.assertNotIn("while waiting", str(caught.exception))

    def test_without_a_lock_state_file_the_start_up_budget_still_applies(self):
        client = self.server.BridgeClient(self.bridge_file, FakeChild(), time.monotonic() - 1)
        with self.assertRaises(self.server.BridgeUnavailable) as caught:
            client._wait_for_child_file()
        self.assertIn("the headless FreeCAD did not write the bridge file within 90 s of starting",
                      str(caught.exception))


def _alive(pid):
    if WINDOWS:  # os.kill(pid, 0) would send it a Ctrl+C there
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel32.OpenProcess(0x00100000, False, pid))  # SYNCHRONIZE
        try:
            return bool(handle) and kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
        finally:
            if handle:
                kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _exited(pid):
    """True once ``pid`` is a zombie (its parent has not reaped it yet) or gone."""
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] in ("Z", "X")
    except FileNotFoundError:
        return True


if __name__ == "__main__":
    unittest.main()
