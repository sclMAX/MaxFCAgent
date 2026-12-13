"""Tests for mcp/maxfcagent_mcp.py, run against a fake bridge (no FreeCAD)."""

import json
import os
import queue
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(REPO, "mcp", "maxfcagent_mcp.py")
sys.path.insert(0, HERE)

from fake_bridge import PNG_B64, FakeBridge  # noqa: E402

TOOL_NAMES = {"find_commands", "call_command", "inspect_document", "screenshot"}


class McpProcess:
    """The real MCP server as a subprocess, spoken to over stdio."""

    def __init__(self, env, args=()):
        self.proc = subprocess.Popen(
            [sys.executable, SERVER, *args],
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
            json.dump({"port": port, "token": "ab", "pid": 1, "version": "x"}, fh)
        mcp = self.start(with_bridge=False)
        self.assert_actionable(mcp.call_tool("find_commands", {"query": "pad"}))

    def test_bridge_started_later_is_picked_up(self):
        mcp = self.start(with_bridge=False)
        self.assertIs(mcp.call_tool("inspect_document", {})["result"]["isError"], True)
        self.bridge = FakeBridge(self.bridge_file).start()
        resp = mcp.call_tool("inspect_document", {})
        self.assertFalse(resp["result"].get("isError", False))


class HeadlessTests(Base):
    def test_headless_spawns_child_with_private_bridge_file_and_terminates_it(self):
        log = os.path.join(self.tmp, "fake.log")
        fake_cmd = os.path.join(self.tmp, "FreeCADCmd")
        with open(fake_cmd, "w") as fh:
            fh.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, os.path.join(HERE, "fake_bridge.py")))
        os.chmod(fake_cmd, 0o700)
        env = dict(os.environ, MAXFCAGENT_FAKE_LOG=log)
        env.pop("MAXFCAGENT_BRIDGE_FILE", None)
        self.mcp = mcp = McpProcess(env, ["--headless", fake_cmd])
        mcp.request("initialize", {"protocolVersion": "2025-06-18"})
        resp = mcp.call_tool("find_commands", {"query": "pad"}, timeout=60)
        self.assertFalse(resp["result"].get("isError", False), resp)

        with open(log) as fh:
            entries = [json.loads(line) for line in fh]
        start = entries[0]
        self.assertEqual(start["argv"], [os.path.join(REPO, "freecad", "maxfcagent", "headless_serve.py")])
        bridge_dir = os.path.dirname(start["bridge_file"])
        self.assertEqual(stat.S_IMODE(os.stat(bridge_dir).st_mode), 0o700)
        self.assertNotEqual(start["bridge_file"], self.bridge_file)
        self.assertEqual(entries[-1]["request"]["method"], "find")

        mcp.proc.stdin.close()  # EOF -> server terminates the child and exits
        mcp.proc.wait(timeout=20)
        deadline = time.time() + 10
        while time.time() < deadline and _alive(start["pid"]):
            time.sleep(0.1)
        self.assertFalse(_alive(start["pid"]), "headless child still running")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
