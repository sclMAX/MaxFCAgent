# SPDX-License-Identifier: LGPL-3.0-only
"""The tools of MaxFCAgent's own agent (S7, odd/tasks/agent-config.md): the MCP server's definitions and its
``run_tool``, over the registry in this process instead of the bridge's socket. The agent has nothing else: no shell,
no files of its own and nothing of FreeCAD's Python.

They run on the thread that calls them, which must be the one that may touch FreeCAD, and one at a time: the caller
sees to both, as ``gui_bridge`` does for the bridge (``dock.PollTransport``).
"""

import json

from .. import __version__, mcp_http
from ..bridge_core import BridgeProtocol, make_methods

SCREENSHOT_TOOL = "screenshot"  # of the MCP server
SCREENSHOT_COMMAND = "view.screenshot"  # of the registry
# Audited: not a secret, both ends of this protocol are in this process and nothing listens (added nosec B105)
_TOKEN = "in-process"  # what BridgeProtocol asks for; no other program can reach this one  # nosec B105


class InProcessBridge:
    """In the place of the MCP server's ``BridgeClient``: ``request`` gives the bridge protocol a line and reads the
    line it answers, so checks, errors and the JSON both ways are those of the socket bridge."""

    def __init__(self, methods):
        self._protocol = BridgeProtocol(_TOKEN, methods)

    def request(self, method, params):
        """``(ok, result or error)``."""
        line = json.dumps({"id": 1, "token": _TOKEN, "method": method, "params": params})
        response = json.loads(self._protocol.handle_line(line))
        return response["ok"], response["result" if response["ok"] else "error"]


def agent_tools(images):
    """``(tools, run_tool)`` for ``ApiAgent``, over a new registry. Without ``images``, which the user did not turn on
    for the provider, no picture of the model goes to it: neither the tool nor the command that makes one is there."""
    from ..tools import build_registry

    mcp, registry = mcp_http.mcp_module(), build_registry()
    tools = mcp.TOOLS
    if not images:
        tools = [tool for tool in tools if tool["name"] != SCREENSHOT_TOOL]
        del registry._tools[SCREENSHOT_COMMAND]  # call_command and batch would give its data as text
    bridge = InProcessBridge(make_methods(registry, __version__))
    return tools, lambda name, arguments: mcp.run_tool(bridge, name, arguments)
