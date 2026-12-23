# SPDX-License-Identifier: LGPL-3.0-only
"""S7 the native agent's tools (freecad/maxfcagent/chat/api_tools.py): host python, with a stand-in registry. The real
one is in tests/freecad/test_api_agent_tools.py."""

import json
import os
import sys
import types
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import mcp_http  # noqa: E402
from freecad.maxfcagent.bridge_core import make_methods  # noqa: E402
from freecad.maxfcagent.chat.api_tools import InProcessBridge  # noqa: E402
from freecad.maxfcagent.errors import ToolError  # noqa: E402


class InProcessBridgeTests(unittest.TestCase):
    def setUp(self):
        self.calls, self.outcome = [], {"done": True}
        registry = types.SimpleNamespace(find=lambda query, limit: [{"id": query, "limit": limit}], call=self.call)
        self.bridge = InProcessBridge(make_methods(registry, "1.2"))

    def call(self, tool, params):
        self.calls.append((tool, params))
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome

    def run_tool(self, name, arguments):
        result = mcp_http.mcp_module().run_tool(self.bridge, name, arguments)
        return result["isError"], json.loads(result["content"][0]["text"])

    def test_the_mcp_tools_reach_the_registry(self):
        self.assertEqual(self.run_tool("find_commands", {"query": "ñ", "limit": 2}),
                         (False, {"tools": [{"id": "ñ", "limit": 2}]}))
        arguments = {"command": "part.box", "params": {"a": [1]}}
        self.assertEqual(self.run_tool("call_command", arguments), (False, {"done": True}))
        self.assertEqual(self.run_tool("inspect_document", {}), (False, {"done": True}))
        self.assertEqual(self.calls, [("part.box", {"a": [1]}), ("document.inspect", {})])
        self.assertIsNot(self.calls[0][1], arguments["params"], "a tool cannot change what the agent keeps")

    def test_errors_are_those_of_the_bridge(self):
        cyclic = {}
        cyclic["self"] = cyclic
        for outcome, code, text in (
                (ToolError("bad_reference", "no Pad", {"closest": ["Pad001"]}), "bad_reference", "no Pad"),
                (RuntimeError("boom"), "execution_error", "call failed: RuntimeError: boom"),
                (SystemExit(3), "execution_error", "call failed: SystemExit: 3"),
                ({"a": {1}}, "execution_error", "the result cannot be encoded as JSON: TypeError"),
                (cyclic, "execution_error", "the result cannot be encoded as JSON: ValueError")):
            with self.subTest(text):
                self.outcome = outcome
                failed, error = self.run_tool("call_command", {"command": "x", "params": {}})
                self.assertEqual((failed, error["code"]), (True, code))
                self.assertIn(text, error["message"])
                self.assertEqual(error.get("details"), {"closest": ["Pad001"]} if code == "bad_reference" else None)


if __name__ == "__main__":
    unittest.main()
