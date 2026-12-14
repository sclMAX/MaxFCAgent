# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD GUI entry point: the chat, bridge and Add note commands on a global toolbar and in a minimal workbench's
menu.

Nothing starts automatically: the user opens the chat (MaxFCAgent_OpenChat) or runs MaxFCAgent_StartBridge.
"""

import FreeCAD as App
import FreeCADGui as Gui

from freecad.maxfcagent import commands

GLOBAL_TOOLBARS = "User parameter:BaseApp/Workbench/Global/Toolbar"
TOOLBAR = "MaxFCAgent"
CHAT_COMMAND = "MaxFCAgent_OpenChat"

commands.register()


def _ensure_global_toolbar():
    """A toolbar shown in every workbench, created once (the user may customize it afterwards).

    A toolbar made before the chat or the Add note command existed gains the missing one at its end; nothing else in
    it changes."""
    toolbars = App.ParamGet(GLOBAL_TOOLBARS)
    if TOOLBAR in toolbars.GetGroups():
        group = toolbars.GetGroup(TOOLBAR)
        for name in (CHAT_COMMAND, commands.NOTE_COMMAND):
            if name not in group.GetStrings():
                group.SetString(name, "FreeCAD")
        return
    group = toolbars.GetGroup(TOOLBAR)
    group.SetString("Name", TOOLBAR)
    group.SetBool("Active", True)
    for name in commands.COMMANDS:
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
