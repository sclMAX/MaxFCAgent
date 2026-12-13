"""End to end: MCP stdio server -> --headless tools/freecadcmd-locked -> FreeCADCmd 26.3 bridge -> registry.

Runs ``python3 mcp/maxfcagent_mcp.py --headless tools/freecadcmd-locked`` and models a padded rectangle
over MCP. Skipped when the extracted 26.3 binary is missing.
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
FREECADCMD = os.path.join(REPO, ".freecad-test", "26.3", "squashfs-root", "usr", "bin", "freecadcmd")
LOCKED = os.path.join(REPO, "tools", "freecadcmd-locked")
sys.path.insert(0, HERE)

from test_mcp_server import McpProcess  # noqa: E402

# The first tool call waits for the shared lock (S10; up to freecadcmd-locked's flock -w 1800), then for the
# headless FreeCAD. The server reports a dead launcher or a FreeCAD that never writes its bridge file at once (S9).
FIRST_CALL_TIMEOUT = 1800 + 120
CALL_TIMEOUT = 120
WIDTH, HEIGHT, LENGTH = 30.0, 20.0, 7.0


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@unittest.skipUnless(os.access(FREECADCMD, os.X_OK),
                     "FreeCAD 26.3 not extracted at %s (see S4 in odd/tasks/phase0-spike.md)" % FREECADCMD)
class EndToEndHeadlessTest(unittest.TestCase):
    def setUp(self):
        # The MCP server makes its private bridge dir under TMPDIR: point it at a dir this test owns,
        # so the test can read the bridge file (FreeCAD pid) and clean up.
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-e2e-")
        env = dict(os.environ, TMPDIR=self.tmp)
        env.pop("MAXFCAGENT_BRIDGE_FILE", None)
        self.mcp = McpProcess(env, ["--headless", LOCKED])

    def tearDown(self):
        self.mcp.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tool(self, name, arguments, timeout=CALL_TIMEOUT):
        resp = self.mcp.call_tool(name, arguments, timeout)
        self.assertIn("result", resp, resp)
        result = resp["result"]
        text = result["content"][0]["text"]
        self.assertFalse(result.get("isError", False), "%s failed: %s\nstderr:\n%s"
                         % (name, text, "".join(self.mcp.stderr)[-4000:]))
        return json.loads(text)

    def command(self, command, params):
        result = self.tool("call_command", {"command": command, "params": params})
        verification = result.get("verification")
        if verification is not None:
            self.assertEqual(verification["recompute"], "ok", verification)
            self.assertEqual(verification["invalid_objects"], [], verification)
        return result

    def freecad_pid(self):
        for root, _dirs, files in os.walk(self.tmp):
            if "bridge.json" in files:
                with open(os.path.join(root, "bridge.json")) as fh:
                    return json.load(fh)["pid"]
        self.fail("no bridge file under %s" % self.tmp)

    def test_pad_a_sketch_over_mcp(self):
        mcp = self.mcp
        init = mcp.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "e2e", "version": "0"}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "maxfcagent")
        mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

        names = {t["name"] for t in mcp.request("tools/list")["result"]["tools"]}
        self.assertEqual(names, {"find_commands", "call_command", "inspect_document", "screenshot"})

        found = self.tool("find_commands", {"query": "pad"}, timeout=FIRST_CALL_TIMEOUT)
        self.assertIn("partdesign.pad", [t["id"] for t in found["tools"]])
        pid = self.freecad_pid()

        doc = self.command("document.create", {"name": "E2E"})["document"]
        body = self.command("partdesign.body", {})["name"]
        sketch = self.command("sketch.create", {
            "body": body,
            "plane": "XY",
            "geometry": [{"type": "rectangle", "corner": [0, 0], "width": WIDTH, "height": HEIGHT}],
            "constraints": [
                {"type": "lock", "geo1": 0, "pos1": "start"},
                {"type": "distance", "geo1": 0, "value": WIDTH},
                {"type": "distance", "geo1": 1, "value": HEIGHT},
            ],
        })["name"]
        self.command("partdesign.pad", {"sketch": sketch, "length": LENGTH})

        tree = self.tool("inspect_document", {})
        self.assertEqual(tree["document"], doc)
        node = next(n for n in tree["objects"] if n["name"] == body)
        self.assertTrue(node["valid"], node)
        self.assertEqual(node["solids"], 1, node)
        self.assertAlmostEqual(node["volume"], WIDTH * HEIGHT * LENGTH, places=3)

        mcp.close()  # stdin EOF: the MCP server stops its headless FreeCAD
        deadline = time.monotonic() + 15
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(alive(pid), "headless FreeCAD still running after the MCP server exited")


if __name__ == "__main__":
    unittest.main()
