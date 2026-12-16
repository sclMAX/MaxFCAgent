# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD GUI entry point: the chat command on a global toolbar, and every MaxFCAgent command (chat, bridge, Add
note) in a minimal workbench's menu.

Nothing starts automatically: the user opens the chat (MaxFCAgent_OpenChat) or runs MaxFCAgent_StartBridge.
"""

import FreeCAD as App
import FreeCADGui as Gui

from freecad.maxfcagent import commands

GLOBAL_TOOLBARS = "User parameter:BaseApp/Workbench/Global/Toolbar"
TOOLBAR = "MaxFCAgent"
CHAT_COMMAND = "MaxFCAgent_OpenChat"
TOOLBAR_COMMANDS = [CHAT_COMMAND]
# The toolbar's command sets in earlier releases: the bridge only, then the chat, then Add note.
OLD_DEFAULTS = [
    {"MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge"},
    {"MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge", CHAT_COMMAND},
    {CHAT_COMMAND, "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge", commands.NOTE_COMMAND},
]

commands.register()


def _ensure_global_toolbar():
    """A toolbar shown in every workbench, created once with the chat command (the user may customize it afterwards).

    A toolbar that still holds exactly an earlier release's default commands is reduced to the chat command, keeping
    its name and visibility. Any other toolbar is the user's and is left alone: nothing is re-added on a later start."""
    toolbars = App.ParamGet(GLOBAL_TOOLBARS)
    if TOOLBAR in toolbars.GetGroups():
        group = toolbars.GetGroup(TOOLBAR)
        entries = set(group.GetStrings()) - {"Name"}
        if entries in OLD_DEFAULTS:
            for name in entries - set(TOOLBAR_COMMANDS):
                group.RemString(name)
            for name in TOOLBAR_COMMANDS:
                if name not in entries:
                    group.SetString(name, "FreeCAD")
        return
    group = toolbars.GetGroup(TOOLBAR)
    group.SetString("Name", TOOLBAR)
    group.SetBool("Active", True)
    for name in TOOLBAR_COMMANDS:
        group.SetString(name, "FreeCAD")


_ensure_global_toolbar()


class MaxFCAgentWorkbench(Gui.Workbench):
    MenuText = "MaxFCAgent"
    ToolTip = "Let an AI agent drive FreeCAD through the MaxFCAgent bridge (MCP)"

    def GetClassName(self):
        return "Gui::PythonWorkbench"

    def Initialize(self):
        self.appendMenu("MaxFCAgent", commands.COMMANDS)


Gui.addWorkbench(MaxFCAgentWorkbench())
