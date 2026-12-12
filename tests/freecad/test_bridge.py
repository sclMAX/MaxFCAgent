# SPDX-License-Identifier: LGPL-3.0-only
"""S8 bridge inside FreeCADCmd: a real loopback socket served from the main thread, the registry behind it.

The client runs in a worker thread and only touches sockets; FreeCAD runs on the main thread.
"""

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

import FreeCAD as App

from freecad.maxfcagent import __version__, bridge


class BridgeOverSocketTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.bridge = bridge.Bridge(bridge_file=os.path.join(self.tmp, "bridge.json")).start()
        self.docs_before = set(App.listDocuments())

    def tearDown(self):
        self.bridge.stop()
        for name in set(App.listDocuments()) - self.docs_before:
            App.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def serve_client(self, requests, token=None, timeout=60):
        """Send ``requests`` on one connection from a thread; serve on the main thread; return responses."""
        box = {}

        def client():
            try:
                with socket.create_connection(("127.0.0.1", self.bridge.port), timeout=timeout) as sock:
                    reader = sock.makefile("rb")
                    out = []
                    for i, (method, params) in enumerate(requests):
                        req = {"id": i, "token": token or self.bridge.token, "method": method, "params": params}
                        sock.sendall(json.dumps(req).encode("utf-8") + b"\n")
                        out.append(json.loads(reader.readline()))
                    reader.close()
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

    def test_ping_find_call_inspect(self):
        ping, find, created, body, inspect = self.serve_client([
            ("ping", {}),
            ("find", {"query": "pad", "limit": 3}),
            ("call", {"tool": "document.create", "params": {"name": "BridgeTest"}}),
            ("call", {"tool": "partdesign.body", "params": {}}),
            ("inspect", {}),
        ])
        self.assertEqual(ping, {"id": 0, "ok": True, "result": {"version": __version__}})
        self.assertTrue(find["ok"], find)
        self.assertEqual(find["result"]["tools"][0]["id"], "partdesign.pad")
        self.assertLessEqual(len(find["result"]["tools"]), 3)
        doc = created["result"]["document"]
        self.assertIn(doc, App.listDocuments())
        self.assertTrue(body["ok"], body)
        self.assertIn("verification", body["result"])
        self.assertEqual(App.getDocument(doc).getObject(body["result"]["name"]).TypeId, "PartDesign::Body")
        self.assertEqual(inspect["result"]["document"], doc)

    def test_registry_errors_cross_the_bridge(self):
        unknown, invalid = self.serve_client([
            ("call", {"tool": "partdesign.padd", "params": {}}),
            ("call", {"tool": "document.create", "params": {"name": 5}}),
        ])
        self.assertEqual(unknown["error"]["code"], "unknown_tool")
        self.assertIn("partdesign.pad", unknown["error"]["details"]["closest"])
        self.assertEqual(invalid["error"]["code"], "invalid_params")

    def test_screenshot_headless_is_gui_required(self):
        (shot,) = self.serve_client([("screenshot", {})])
        self.assertEqual(shot["error"]["code"], "gui_required")

    def test_unauthorized_runs_nothing(self):
        (resp,) = self.serve_client([("call", {"tool": "document.create", "params": {"name": "Nope"}})],
                                    token="0" * 64)
        self.assertEqual(resp["error"]["code"], "unauthorized")
        self.assertEqual(set(App.listDocuments()), self.docs_before)
