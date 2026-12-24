# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD GUI entry point: the chat command on a global toolbar, every MaxFCAgent command (chat, bridge, Add
note) in a minimal workbench's menu, and the MaxFCAgent preferences page (allowed folders).

Nothing starts automatically: the user opens the chat (MaxFCAgent_OpenChat) or runs MaxFCAgent_StartBridge.
"""

import os

import FreeCAD as App
import FreeCADGui as Gui

from freecad.maxfcagent import commands, preferences
from freecad.maxfcagent.i18n import translate

# MaxFCAgent_<locale>.qm for FreeCAD's language, loaded before anything below translates (S1, S3)
Gui.addLanguagePath(os.path.join(os.path.dirname(os.path.abspath(commands.__file__)), "translations"))
Gui.updateLocale()

ICONS = os.path.join(os.path.dirname(os.path.abspath(commands.__file__)), "icons")
GLOBAL_TOOLBARS = "User parameter:BaseApp/Workbench/Global/Toolbar"
TOOLBAR = "MaxFCAgent"
# Set once the toolbar has been created or migrated; from then on the toolbar is the user's.
PREFERENCES = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
TOOLBAR_SET_UP = "ToolbarSetUp"
CHAT_COMMAND, START_BRIDGE, STOP_BRIDGE, NOTE_COMMAND = commands.COMMANDS
TOOLBAR_COMMANDS = [CHAT_COMMAND]
# The toolbar's command sets in earlier releases: the bridge only, then the chat, then Add note.
OLD_DEFAULTS = [
    {START_BRIDGE, STOP_BRIDGE},
    {START_BRIDGE, STOP_BRIDGE, CHAT_COMMAND},
    {CHAT_COMMAND, START_BRIDGE, STOP_BRIDGE, NOTE_COMMAND},
]

commands.register()
Gui.addIconPath(ICONS)  # preferences-maxfcagent.svg is the icon of the preferences page
# Edit > Preferences > MaxFCAgent: the folders the tools may use (S3a, path_policy)
Gui.addPreferencePage(preferences.AllowedFoldersPage, "MaxFCAgent")


def _ensure_global_toolbar():
    """A toolbar shown in every workbench, created once with the chat command (the user may customize it afterwards).

    On the first start of this release, a toolbar that still holds exactly an earlier release's default commands is
    reduced to the chat command, keeping its name and visibility; any other toolbar is left alone. This runs once:
    afterwards the toolbar is the user's, so nothing is re-added, reduced or recreated on a later start."""
    preferences = App.ParamGet(PREFERENCES)
    if preferences.GetBool(TOOLBAR_SET_UP, False):
        return
    preferences.SetBool(TOOLBAR_SET_UP, True)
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
    Icon = os.path.join(ICONS, "maxfcagent.svg")
    ToolTip = translate("MaxFCAgent", "Let an AI agent drive FreeCAD through the MaxFCAgent bridge (MCP)")

    def GetClassName(self):
        return "Gui::PythonWorkbench"

    def Initialize(self):
        self.appendMenu("MaxFCAgent", commands.COMMANDS)


Gui.addWorkbench(MaxFCAgentWorkbench())
