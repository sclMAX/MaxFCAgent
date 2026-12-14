# SPDX-License-Identifier: LGPL-3.0-only
"""GUI commands: open the agent chat, start and stop the agent bridge."""

import FreeCADGui as Gui

from . import gui_bridge

COMMANDS = ["MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge"]


class OpenChat:
    def GetResources(self):
        return {
            "MenuText": "Agent chat",
            "ToolTip": "Open the chat dock: talk to an ACP agent (Claude by default) that drives this FreeCAD. "
            "Starts the agent bridge if it is not running.",
        }

    def IsActive(self):
        return True

    def Activated(self):
        from .chat import dock  # PySide widgets load only when the chat is opened

        dock.open_chat()


class StartBridge:
    def GetResources(self):
        return {
            "MenuText": "Start agent bridge",
            "ToolTip": "Let an MCP agent (python3 mcp/maxfcagent_mcp.py) drive this FreeCAD over 127.0.0.1. "
            "The bridge file path is printed in the report view.",
        }

    def IsActive(self):
        return not gui_bridge.is_running()

    def Activated(self):
        gui_bridge.start()


class StopBridge:
    def GetResources(self):
        return {"MenuText": "Stop agent bridge", "ToolTip": "Stop the agent bridge and remove its bridge file."}

    def IsActive(self):
        return gui_bridge.is_running()

    def Activated(self):
        gui_bridge.stop()


def register():
    Gui.addCommand("MaxFCAgent_OpenChat", OpenChat())
    Gui.addCommand("MaxFCAgent_StartBridge", StartBridge())
    Gui.addCommand("MaxFCAgent_StopBridge", StopBridge())
