"""S8 bridge I/O: bridge file (lookup, permissions, atomic write, removal) and the loopback JSON-lines
server, driven from host python with fake methods (no FreeCAD)."""

import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import bridge  # noqa: E402


class BridgeFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_lookup_order(self):
        env = {"MAXFCAGENT_BRIDGE_FILE": "/x/b.json", "XDG_RUNTIME_DIR": "/run/user/7"}
        self.assertEqual(bridge.bridge_file_path(env), "/x/b.json")
        self.assertEqual(bridge.bridge_file_path({"XDG_RUNTIME_DIR": "/run/user/7"}),
                         "/run/user/7/maxfcagent/bridge.json")
        self.assertEqual(bridge.bridge_file_path({"MAXFCAGENT_BRIDGE_FILE": "", "XDG_RUNTIME_DIR": ""}),
                         os.path.join(tempfile.gettempdir(), "maxfcagent-%d" % os.getuid(), "bridge.json"))

    def test_write_creates_private_dir_and_file_atomically(self):
        path = os.path.join(self.tmp, "maxfcagent", "bridge.json")
        info = {"port": 1234, "token": "t", "pid": 1, "version": "v"}
        bridge.write_bridge_file(path, info)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as fh:
            self.assertEqual(json.load(fh), info)
        self.assertEqual(os.listdir(os.path.dirname(path)), ["bridge.json"], "no temp file left behind")
        bridge.write_bridge_file(path, dict(info, port=99))  # replaces
        with open(path) as fh:
            self.assertEqual(json.load(fh)["port"], 99)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_remove_only_removes_own_file(self):
        path = os.path.join(self.tmp, "bridge.json")
        bridge.write_bridge_file(path, {"port": 1, "token": "other", "pid": 1, "version": "v"})
        bridge.remove_bridge_file(path, "mine")
        self.assertTrue(os.path.exists(path), "a newer bridge's file must survive")
        bridge.remove_bridge_file(path, "other")
        self.assertFalse(os.path.exists(path))
        bridge.remove_bridge_file(path, "other")  # missing file: no error


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.bridge_file = os.path.join(self.tmp, "run", "bridge.json")
        self.calls = []

        def ping(params):
            self.calls.append(("ping", params))
            return {"version": "test"}

        def call(params):
            self.calls.append(("call", params))
            return {"echo": params}

        self.bridge = bridge.Bridge(methods={"ping": ping, "call": call}, bridge_file=self.bridge_file,
                                    version="test").start()

    def tearDown(self):
        self.bridge.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_client(self, client, timeout=10):
        """Run ``client`` in a thread while this (main) thread serves, like FreeCAD does."""
        box = {}

        def target():
            try:
                box["result"] = client()
            except BaseException as exc:  # reported in the main thread
                box["error"] = exc

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        deadline = time.monotonic() + timeout
        while thread.is_alive() and time.monotonic() < deadline:
            self.bridge.poll(0.02)
        thread.join(0.1)
        self.assertFalse(thread.is_alive(), "client did not finish")
        if "error" in box:
            raise box["error"]
        return box["result"]

    def connect(self):
        sock = socket.create_connection(("127.0.0.1", self.bridge.port), timeout=5)
        return sock, sock.makefile("rb")

    def exchange(self, requests, token=None):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                out = []
                for req in requests:
                    req = dict(req)
                    req.setdefault("token", token or self.bridge.token)
                    sock.sendall(json.dumps(req).encode() + b"\n")
                    out.append(json.loads(reader.readline()))
                return out

        return self.run_client(client)

    def test_bridge_file_describes_the_listener(self):
        with open(self.bridge_file) as fh:
            info = json.load(fh)
        self.assertEqual(set(info), {"port", "token", "pid", "version"})
        self.assertEqual(info["port"], self.bridge.port)
        self.assertEqual(info["pid"], os.getpid())
        self.assertEqual(info["version"], "test")
        self.assertRegex(info["token"], r"^[0-9a-f]{64}$")
        self.assertEqual(stat.S_IMODE(os.stat(self.bridge_file).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.bridge_file)).st_mode), 0o700)

    def test_listens_on_loopback_only(self):
        self.assertEqual(self.bridge.address[0], "127.0.0.1")

    def test_token_is_fresh_per_start(self):
        other = bridge.Bridge(methods={}, bridge_file=os.path.join(self.tmp, "b2.json")).start()
        try:
            self.assertNotEqual(other.token, self.bridge.token)
        finally:
            other.stop()

    def test_ping_and_several_requests_on_one_connection(self):
        out = self.exchange([
            {"id": 1, "method": "ping", "params": {}},
            {"id": "two", "method": "call", "params": {"tool": "x"}},
        ])
        self.assertEqual(out, [{"id": 1, "ok": True, "result": {"version": "test"}},
                               {"id": "two", "ok": True, "result": {"echo": {"tool": "x"}}}])

    def test_one_request_per_connection(self):
        for i in range(3):
            self.assertTrue(self.exchange([{"id": i, "method": "ping", "params": {}}])[0]["ok"])
        self.assertEqual(len(self.calls), 3)

    def test_wrong_token_runs_nothing(self):
        out = self.exchange([{"id": 1, "method": "call", "params": {}}], token="0" * 64)
        self.assertEqual(out[0]["error"]["code"], "unauthorized")
        self.assertEqual(self.calls, [])

    def test_bad_json_and_unknown_method(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(b"{oops\n")
                first = json.loads(reader.readline())
                sock.sendall(json.dumps({"id": 2, "token": self.bridge.token, "method": "nope",
                                         "params": {}}).encode() + b"\n")
                return first, json.loads(reader.readline())

        bad, unknown = self.run_client(client)
        self.assertEqual((bad["id"], bad["error"]["code"]), (None, "bad_request"))
        self.assertEqual((unknown["id"], unknown["error"]["code"]), (2, "unknown_method"))

    def test_requests_run_in_arrival_order_across_connections(self):
        def client():
            a, ra = self.connect()
            b, rb = self.connect()
            with a, ra, b, rb:
                a.sendall(json.dumps({"id": 1, "token": self.bridge.token, "method": "call",
                                      "params": {"n": 1}}).encode() + b"\n")
                ra.readline()
                b.sendall(json.dumps({"id": 2, "token": self.bridge.token, "method": "call",
                                      "params": {"n": 2}}).encode() + b"\n")
                rb.readline()

        self.run_client(client)
        self.assertEqual(self.calls, [("call", {"n": 1}), ("call", {"n": 2})])

    def test_oversized_line_is_bad_request_and_closes(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(b"x" * 300)
                resp = json.loads(reader.readline())
                return resp, reader.readline()

        with mock.patch.object(bridge, "MAX_LINE", 256):
            resp, rest = self.run_client(client)
        self.assertEqual(resp["error"]["code"], "bad_request")
        self.assertEqual(rest, b"", "connection closed after an oversized line")
        self.assertEqual(self.calls, [])

    def test_stop_removes_file_and_closes_listener(self):
        port = self.bridge.port
        self.bridge.stop()
        self.assertFalse(os.path.exists(self.bridge_file))
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
        self.bridge.stop()  # idempotent


if __name__ == "__main__":
    unittest.main()
