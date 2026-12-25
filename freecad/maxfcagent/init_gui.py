# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD GUI entry point: in every workbench, the chat command on a toolbar and every MaxFCAgent command (chat,
bridge, Add note, settings) in Tools > MaxFCAgent, and the MaxFCAgent preferences page (allowed folders). There is no
MaxFCAgent workbench (docs/adr/0006-no-workbench.md).

Nothing starts automatically: the user opens the chat (MaxFCAgent_OpenChat) or runs MaxFCAgent_StartBridge.
"""

import os

import FreeCAD as App
import FreeCADGui as Gui

from freecad.maxfcagent import commands, preferences

# MaxFCAgent_<locale>.qm for FreeCAD's language, loaded before anything below translates (S1, S3)
Gui.addLanguagePath(os.path.join(os.path.dirname(os.path.abspath(commands.__file__)), "translations"))
Gui.updateLocale()

ICONS = os.path.join(os.path.dirname(os.path.abspath(commands.__file__)), "icons")
GLOBAL_TOOLBARS = "User parameter:BaseApp/Workbench/Global/Toolbar"
TOOLBAR = "MaxFCAgent"  # its name is also the key of its visibility
VISIBLE_TOOLBARS = "User parameter:BaseApp/MainWindow/Toolbars"
# True: a version before 0.3.0 set its global toolbar up. False: this version has dealt with that toolbar.
PREFERENCES = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
TOOLBAR_SET_UP = "ToolbarSetUp"
CHAT_COMMAND, START_BRIDGE, STOP_BRIDGE, NOTE_COMMAND, SETTINGS_COMMAND = commands.COMMANDS
MENU_COMMAND = "MaxFCAgent_Menu"
# The global toolbar's command sets in earlier versions: the bridge only, then the chat, then Add note, then the chat.
OLD_DEFAULTS = [
    {START_BRIDGE, STOP_BRIDGE},
    {START_BRIDGE, STOP_BRIDGE, CHAT_COMMAND},
    {CHAT_COMMAND, START_BRIDGE, STOP_BRIDGE, NOTE_COMMAND},
    {CHAT_COMMAND},
]

commands.register()
Gui.addIconPath(ICONS)  # preferences-maxfcagent.svg is the icon of the preferences page
# Edit > Preferences > MaxFCAgent: the folders the tools may use (S3a, path_policy)
Gui.addPreferencePage(preferences.AllowedFoldersPage, "MaxFCAgent")


def _retire_global_toolbar():
    """Versions before 0.3.0 wrote a global toolbar in the user's parameters; the manipulator's replaces it.

    One with exactly a default set of commands is removed; one with the user's own commands is left alone. If it was
    hidden, or the user had deleted it, the new one starts hidden. This runs once: from then on the mark is false."""
    preferences = App.ParamGet(PREFERENCES)
    toolbars = App.ParamGet(GLOBAL_TOOLBARS)
    written = TOOLBAR in toolbars.GetGroups()
    # The earliest versions wrote the toolbar without the mark
    if not (preferences.GetBool(TOOLBAR_SET_UP, False) or written and TOOLBAR_SET_UP not in preferences.GetBools()):
        return
    preferences.SetBool(TOOLBAR_SET_UP, False)
    hidden = True
    if written:
        group = toolbars.GetGroup(TOOLBAR)
        if set(group.GetStrings()) - {"Name"} not in OLD_DEFAULTS:
            return
        hidden = not group.GetBool("Active", True)
        toolbars.RemGroup(TOOLBAR)
    if hidden:
        App.ParamGet(VISIBLE_TOOLBARS).SetBool(TOOLBAR, False)


class ToolsMenu:
    """The Tools > MaxFCAgent submenu: a manipulator only adds commands, and FreeCAD shows a group command as a
    submenu. It has no Activated, so FreeCAD runs the command that was clicked."""

    def GetResources(self):
        return {"MenuText": "MaxFCAgent"}

    def GetCommands(self):
        return (CHAT_COMMAND, START_BRIDGE, STOP_BRIDGE, NOTE_COMMAND, "Separator", SETTINGS_COMMAND)

    def mark_separator(self, *_):
        """After a workbench has made the menu: a Python group command has no separators, so FreeCAD made an empty
        entry of that name."""
        for name, action in zip(self.GetCommands(), Gui.Command.get(MENU_COMMAND).getAction()):
            if name == "Separator":
                action.setSeparator(True)


class Manipulator:
    """Adds the toolbar and the submenu to each workbench when it is activated, and writes no parameter."""

    def modifyToolBars(self):
        # FreeCAD activates its empty workbench at start, while its window is hidden, and then saves the toolbars that
        # one has as hidden. It shows no global toolbar either. Its name() can fail this early.
        if Gui.activeWorkbench() is Gui.listWorkbenches().get("NoneWorkbench"):
            return []
        toolbars = App.ParamGet(GLOBAL_TOOLBARS)
        changes = [{"append": TOOLBAR, "toolBar": ""}, {"append": CHAT_COMMAND, "toolBar": TOOLBAR}]
        if TOOLBAR in toolbars.GetGroups():  # the user's own version of the old toolbar
            group = toolbars.GetGroup(TOOLBAR)
            if CHAT_COMMAND in group.GetStrings():
                return []
            if group.GetBool("Active", True) and group.GetString("Name") == TOOLBAR:
                return changes[1:]  # FreeCAD tells toolbars apart by name: the button goes in that one
        return changes

    def modifyMenuBar(self):
        return [{"append": MENU_COMMAND, "menuItem": "Std_DlgCustomize"}]  # at the end of Tools


_retire_global_toolbar()
tools_menu = ToolsMenu()
Gui.addCommand(MENU_COMMAND, tools_menu)
Gui.getMainWindow().workbenchActivated.connect(tools_menu.mark_separator)
manipulator = Manipulator()  # kept: FreeCAD calls it at each workbench activation
Gui.addWorkbenchManipulator(manipulator)
