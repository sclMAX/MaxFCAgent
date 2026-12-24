# SPDX-License-Identifier: LGPL-3.0-only
"""MCP over HTTP inside FreeCADCmd: the agent's HTTP request -> mcp_http -> the real bridge -> the registry.

The HTTP client runs in a worker thread; the bridge is polled on the main thread, as the GUI's Qt timer does.
"""

# Audited: the only URL is that of the test's own server on the loopback; the secret is a wrong one on purpose
# (added nosec B106 B310)
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

import FreeCAD as App

from freecad.maxfcagent import bridge, mcp_http


class McpHttpOverBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.bridge = bridge.Bridge(bridge_file=os.path.join(self.tmp, "bridge.json")).start()
        self.server = mcp_http.start(self.bridge.bridge_file)
        self.docs_before = set(App.listDocuments())

    def tearDown(self):
        self.server.stop()
        self.bridge.stop()
        for name in set(App.listDocuments()) - self.docs_before:
            App.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, messages, secret=None, timeout=60):
        """POST each JSON-RPC message from a thread while the bridge is polled here; [(status, body)]."""
        box = {}

        def client():
            out = []
            try:
                for msg in messages:
                    request = urllib.request.Request(
                        self.server.url, json.dumps(msg).encode("utf-8"), method="POST",
                        headers={"Authorization": "Bearer " + (secret or self.server.secret),
                                 "Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(request, timeout=timeout) as resp:  # nosec B310
                            out.append((resp.status, json.loads(resp.read() or b"null")))
                    except urllib.error.HTTPError as exc:
                        out.append((exc.code, None))
                box["out"] = out
            except BaseException as exc:
                box["error"] = exc

        thread = threading.Thread(target=client, daemon=True)
        thread.start()
        deadline = time.monotonic() + timeout
        while thread.is_alive() and time.monotonic() < deadline:
            self.bridge.poll(0.02)
        thread.join(1)
        self.assertFalse(thread.is_alive(), "client did not finish")
        if "error" in box:
            raise box["error"]
        return box["out"]

    @staticmethod
    def call(rid, name, arguments):
        return {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": arguments}}

    def test_call_command_and_inspect_run_in_freecad(self):
        init, created, inspected = self.post([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            self.call(2, "call_command", {"command": "document.create", "params": {"name": "HttpTest"}}),
            self.call(3, "inspect_document", {}),
        ])
        self.assertEqual(init[0], 200)
        self.assertEqual(init[1]["result"]["serverInfo"]["name"], "maxfcagent")
        self.assertIn("\n- sketcher: Trigger: ", init[1]["result"]["instructions"])
        self.assertFalse(created[1]["result"]["isError"], created)
        doc = json.loads(created[1]["result"]["content"][0]["text"])["document"]
        self.assertIn(doc, App.listDocuments())
        self.assertEqual(json.loads(inspected[1]["result"]["content"][0]["text"])["document"], doc)

    def test_wrong_secret_runs_nothing(self):
        [(status, _)] = self.post([self.call(1, "call_command", {"command": "document.create",
                                                                 "params": {"name": "Nope"}})],
                                  secret="wrong")  # nosec B106
        self.assertEqual(status, 401)
        self.assertEqual(set(App.listDocuments()), self.docs_before)
