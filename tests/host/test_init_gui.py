# SPDX-License-Identifier: LGPL-3.0-only
"""init_gui (S1 to S5 and S8 of odd/tasks/no-workbench.md): the toolbar, the Tools submenu, and what is done once with the
toolbar that versions before 0.3.0 wrote. FreeCAD and FreeCADGui are stand-ins: the stub FreeCADGui has no Workbench
and no addWorkbench, so using them fails."""

import importlib
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import test_annotation_commands  # noqa: E402

GLOBAL_TOOLBARS = "User parameter:BaseApp/Workbench/Global/Toolbar"
VISIBLE_TOOLBARS = "User parameter:BaseApp/MainWindow/Toolbars"
PREFERENCES = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
CHAT, START, STOP, NOTE, SETTINGS = ("MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge",
                                     "MaxFCAgent_AddNote", "MaxFCAgent_Settings")


class ParamGroup:
    """A FreeCAD ParameterGrp: string and bool entries in insertion order, and subgroups."""

    def __init__(self):
        self.strings, self.bools, self.groups = {}, {}, {}

    def GetGroups(self):  # noqa: N802
        return list(self.groups)

    def GetGroup(self, name):  # noqa: N802
        return self.groups.setdefault(name, ParamGroup())

    def RemGroup(self, name):  # noqa: N802
        del self.groups[name]

    def GetStrings(self):  # noqa: N802
        return list(self.strings)

    def GetString(self, name, default=""):  # noqa: N802
        return self.strings.get(name, default)

    def SetString(self, name, value):  # noqa: N802
        self.strings[name] = value

    def RemString(self, name):  # noqa: N802
        self.strings.pop(name, None)

    def GetBools(self):  # noqa: N802
        return list(self.bools)

    def SetBool(self, name, value):  # noqa: N802
        self.bools[name] = value

    def GetBool(self, name, default=False):  # noqa: N802
        return self.bools.get(name, default)


class InitGuiTest(test_annotation_commands.GuiStubTestCase):
    def setUp(self):
        super().setUp()
        self.params = {}
        self.app.ParamGet = lambda path: self.params.setdefault(path, ParamGroup())
        gui = sys.modules["FreeCADGui"]
        self.workbenches = {"NoneWorkbench": object(), "PartWorkbench": object()}
        self.active = "PartWorkbench"
        gui.listWorkbenches = lambda: self.workbenches
        gui.activeWorkbench = lambda: self.workbenches[self.active]

    def load(self):
        """A start of FreeCAD."""
        self.manipulators.clear()
        sys.modules.pop("freecad.maxfcagent.init_gui", None)
        importlib.import_module("freecad.maxfcagent.init_gui")

    def toolbars(self):
        return self.app.ParamGet(GLOBAL_TOOLBARS)

    def shown(self):
        """{toolbar: its commands} once a workbench is activated, as FreeCAD 26.3 builds them: the active global
        toolbars, then what the manipulator asks for ("" is the root), less those hidden in MainWindow/Toolbars."""
        bars = [(group.strings["Name"], [name for name in group.strings if name != "Name"])
                for group in self.toolbars().groups.values() if group.GetBool("Active", True)]
        for change in self.manipulators[0].modifyToolBars():
            if change["toolBar"] == "":
                bars.append((change["append"], []))
            else:
                next(entries for name, entries in bars if name == change["toolBar"]).append(change["append"])
        names = [name for name, _ in bars]
        self.assertEqual(len(names), len(set(names)), "two toolbars with one name")
        visible = self.app.ParamGet(VISIBLE_TOOLBARS)
        return {name: entries for name, entries in bars if visible.GetBool(name, True)}

    def old_toolbar(self, *commands, active=True, set_up=True, name="MaxFCAgent"):
        """What a version before 0.3.0 left: its global toolbar, and its mark (the earliest ones had none)."""
        old = self.toolbars().GetGroup("MaxFCAgent")
        old.strings = {"Name": name, **{command: "FreeCAD" for command in commands}}
        old.bools = {"Active": active}
        if set_up:
            self.app.ParamGet(PREFERENCES).SetBool("ToolbarSetUp", True)
        return old

    def test_the_allowed_folders_page_is_in_the_preferences(self):
        """S3a: Edit > Preferences > MaxFCAgent lists the folders the tools may use."""
        pages = []
        sys.modules["FreeCADGui"].addPreferencePage = lambda page, group: pages.append((page, group))
        self.load()
        from freecad.maxfcagent import preferences

        self.assertEqual(pages, [(preferences.AllowedFoldersPage, "MaxFCAgent")])

    def test_translations_load_before_the_commands_register(self):
        """S1, S3: FreeCAD loads MaxFCAgent_<locale>.qm from the package's translations folder."""
        calls = []
        gui = sys.modules["FreeCADGui"]
        gui.addLanguagePath = lambda path: calls.append(("path", path))
        gui.updateLocale = lambda: calls.append("locale")
        gui.addCommand = lambda name, command: calls.append("command")
        self.load()
        folder = os.path.join(test_annotation_commands.REPO, "freecad", "maxfcagent", "translations")
        self.assertEqual(calls[:2], [("path", folder), "locale"])
        self.assertIn("command", calls[2:])

    def test_a_new_profile_shows_the_chat_button_and_nothing_is_written(self):
        """S2, S4"""
        self.load()
        self.assertEqual(self.shown(), {"MaxFCAgent": [CHAT]})
        for path, group in self.params.items():
            self.assertEqual((group.strings, group.bools, group.groups), ({}, {}, {}), path)

    def test_the_empty_workbench_gets_no_toolbar(self):
        """S2: FreeCAD activates it at start, before its window shows, and then saves as hidden the toolbars it has."""
        self.load()
        self.active = "NoneWorkbench"
        self.assertEqual(self.shown(), {})

    def test_the_tools_menu_gets_a_submenu_with_the_commands(self):
        """S3, S8: FreeCAD shows a group command in a menu as a submenu; without Activated, it runs the one clicked."""
        self.load()
        (change,) = self.manipulators[0].modifyMenuBar()
        self.assertEqual(change["menuItem"], "Std_DlgCustomize")  # "append": at the end of the menu that has it
        menu = self.added[change["append"]]
        self.assertEqual(menu.GetResources()["MenuText"], "MaxFCAgent")
        self.assertEqual(list(menu.GetCommands()), [CHAT, START, STOP, NOTE, "Separator", SETTINGS])
        self.assertFalse(hasattr(menu, "Activated"))
        actions = [mock.MagicMock(name=name) for name in menu.GetCommands()]
        sys.modules["FreeCADGui"].Command = types.SimpleNamespace(
            get=lambda name: types.SimpleNamespace(getAction=lambda: actions if name == change["append"] else []))
        ((made,), _), = self.main_window.workbenchActivated.connect.call_args_list
        made("PartWorkbench")  # FreeCAD made one action for each name: the separator is one of them
        self.assertEqual([action.setSeparator.call_args_list for action in actions],
                         [[]] * 4 + [[mock.call(True)]] + [[]])

    def test_an_old_toolbar_with_default_commands_is_replaced_and_stays_hidden_if_it_was(self):
        """S5: one button, and nothing else of the user's parameters changes."""
        for commands in ((CHAT,), (START, STOP), (START, STOP, CHAT), (CHAT, START, STOP, NOTE)):
            for set_up in (True, False):
                for active in (True, False):
                    with self.subTest(commands=commands, set_up=set_up, active=active):
                        self.params.clear()
                        self.old_toolbar(*commands, active=active, set_up=set_up)
                        other = self.toolbars().GetGroup("Custom_1")
                        other.strings = {"Name": "Mine", "Std_Open": "Std"}
                        visible = self.app.ParamGet(VISIBLE_TOOLBARS)
                        visible.bools = {"File": False}
                        self.load()
                        self.assertEqual(self.toolbars().GetGroups(), ["Custom_1"])
                        self.assertEqual((other.strings, other.bools), ({"Name": "Mine", "Std_Open": "Std"}, {}))
                        self.assertEqual(visible.bools,
                                         {"File": False} if active else {"File": False, "MaxFCAgent": False})
                        expected = {"Mine": ["Std_Open"], **({"MaxFCAgent": [CHAT]} if active else {})}
                        self.assertEqual(self.shown(), expected)
                        self.load()
                        self.assertEqual(self.shown(), expected)

    def test_an_old_toolbar_the_user_deleted_starts_hidden_only_once(self):
        """S5: they did not want it; if they show it later, it stays."""
        self.app.ParamGet(PREFERENCES).SetBool("ToolbarSetUp", True)
        self.load()
        self.assertEqual(self.shown(), {})
        self.assertEqual(self.app.ParamGet(VISIBLE_TOOLBARS).bools, {"MaxFCAgent": False})
        self.app.ParamGet(VISIBLE_TOOLBARS).SetBool("MaxFCAgent", True)  # View > Toolbars > MaxFCAgent
        self.load()
        self.assertEqual(self.shown(), {"MaxFCAgent": [CHAT]})

    def test_an_old_toolbar_with_the_users_commands_is_left_alone(self):
        """S5: the new one is not added while that one holds the chat command. FreeCAD tells toolbars apart by name,
        so one still named MaxFCAgent without the chat command shows the button itself, and nothing is written."""
        for commands, active, name, expected in (
                ((CHAT, "Std_New"), True, "MaxFCAgent", {"MaxFCAgent": [CHAT, "Std_New"]}),
                ((CHAT, "Std_New"), False, "MaxFCAgent", {}),
                ((CHAT, "Std_New"), True, "Agent", {"Agent": [CHAT, "Std_New"]}),
                ((NOTE,), True, "MaxFCAgent", {"MaxFCAgent": [NOTE, CHAT]}),
                ((NOTE,), False, "MaxFCAgent", {"MaxFCAgent": [CHAT]}),
                ((NOTE,), True, "Agent", {"Agent": [NOTE], "MaxFCAgent": [CHAT]})):
            with self.subTest(commands=commands, active=active, name=name):
                self.params.clear()
                old = self.old_toolbar(*commands, active=active, name=name)
                before = dict(old.strings), dict(old.bools)
                self.load()
                self.assertEqual(self.shown(), expected)
                self.assertEqual((old.strings, old.bools), before)
                self.assertEqual(self.app.ParamGet(VISIBLE_TOOLBARS).bools, {})

    def test_the_new_toolbar_comes_when_the_chat_command_leaves_the_users_one(self):
        """S5: "while that one holds the chat command", without a restart."""
        old = self.old_toolbar(CHAT, "Std_New", name="Agent")
        self.load()
        old.RemString(CHAT)
        self.assertEqual(self.shown(), {"Agent": ["Std_New"], "MaxFCAgent": [CHAT]})

    def test_the_old_toolbar_is_looked_at_once(self):
        """S5: one that the user later takes back to a default set is theirs to keep."""
        for set_up in (True, False):
            with self.subTest(set_up=set_up):
                self.params.clear()
                old = self.old_toolbar(CHAT, "Std_New", set_up=set_up)
                self.load()
                old.RemString("Std_New")
                self.load()
                self.assertEqual(self.toolbars().GetGroups(), ["MaxFCAgent"])
                self.assertEqual(self.shown(), {"MaxFCAgent": [CHAT]})


if __name__ == "__main__":
    unittest.main()
