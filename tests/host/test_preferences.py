# SPDX-License-Identifier: LGPL-3.0-only
"""S3a, S1a: the MaxFCAgent preference page (freecad/maxfcagent/preferences.py) on stub QtWidgets and a stub FreeCAD
parameter group: host python, no FreeCAD, no Qt."""

import importlib
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import freecad.maxfcagent  # noqa: E402,F401

GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self):
        for slot in self.slots:
            slot()


class Widget:
    """Any widget or layout the page builds and does not read back."""

    def __init__(self, *args):
        self.args = args
        self.clicked = Signal()

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class Item:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class ListWidget(Widget):
    def __init__(self, *args):
        super().__init__(*args)
        self.items = []
        self.selected = []

    def clear(self):
        self.items = []

    def addItem(self, text):  # noqa: N802
        self.items.append(Item(text))

    def addItems(self, texts):  # noqa: N802
        for text in texts:
            self.addItem(text)

    def count(self):
        return len(self.items)

    def item(self, row):
        return self.items[row]

    def selectedItems(self):  # noqa: N802
        return list(self.selected)

    def row(self, item):
        return self.items.index(item)

    def takeItem(self, row):  # noqa: N802
        return self.items.pop(row)


class CheckBox(Widget):
    def __init__(self, *args):
        super().__init__(*args)
        self.checked = None

    def setChecked(self, value):  # noqa: N802
        self.checked = bool(value)

    def isChecked(self):  # noqa: N802
        return self.checked


class Params:
    def __init__(self):
        self.strings, self.bools = {}, {}

    def GetString(self, key, default=""):  # noqa: N802
        return self.strings.get(key, default)

    def SetString(self, key, value):  # noqa: N802
        self.strings[key] = value

    def GetBool(self, key, default=False):  # noqa: N802
        return self.bools.get(key, default)

    def SetBool(self, key, value):  # noqa: N802
        self.bools[key] = value


class AllowedFoldersPageTests(unittest.TestCase):
    def setUp(self):
        self.params = Params()
        self.picked = ""  # what the folder dialog returns; "" is Cancel
        dialog = types.SimpleNamespace(getExistingDirectory=lambda parent, title: self.picked)
        self.warnings = []
        message_box = types.SimpleNamespace(warning=lambda parent, title, text: self.warnings.append((title, text)))
        buttons = {}

        class Button(Widget):
            def __init__(self, *args):
                super().__init__(*args)
                buttons[args[0]] = self

        widgets = types.SimpleNamespace(
            QWidget=Widget, QVBoxLayout=Widget, QHBoxLayout=Widget, QLabel=Widget, QPushButton=Button,
            QListWidget=ListWidget, QCheckBox=CheckBox, QFileDialog=dialog, QMessageBox=message_box,
            QAbstractItemView=types.SimpleNamespace(SelectionMode=types.SimpleNamespace(ExtendedSelection=3)))
        groups = []
        self.groups = groups
        freecad = types.SimpleNamespace(ParamGet=lambda path: groups.append(path) or self.params)
        patch = mock.patch.dict(sys.modules, {"FreeCAD": freecad, "PySide": types.SimpleNamespace(QtWidgets=widgets),
                                              "PySide.QtWidgets": widgets})
        patch.start()
        self.addCleanup(patch.stop)
        package = vars(sys.modules["freecad.maxfcagent"])
        sys.modules.pop("freecad.maxfcagent.preferences", None)
        self.addCleanup(sys.modules.pop, "freecad.maxfcagent.preferences", None)
        if "preferences" in package:  # put back what an earlier test left, so the stub-bound module does not leak
            self.addCleanup(package.__setitem__, "preferences", package["preferences"])
        else:
            self.addCleanup(package.pop, "preferences", None)
        package.pop("preferences", None)
        self.page = importlib.import_module("freecad.maxfcagent.preferences").AllowedFoldersPage()
        self.add, self.remove = buttons["Add…"], buttons["Remove"]

    def listed(self):
        return [item.text() for item in self.page.folders.items]

    def test_load_shows_the_saved_folders_and_the_sandbox_switch(self):
        self.params.strings["AllowedFolders"] = os.pathsep.join(["/data/a", "/data/b"])
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.page.use_sandbox.isChecked()), (["/data/a", "/data/b"], True))
        self.params.bools["AgentSandbox"] = False
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.page.use_sandbox.isChecked()), (["/data/a", "/data/b"], False))
        self.assertEqual(set(self.groups), {GROUP})

    def test_add_remove_and_save_round_trip(self):
        self.params.strings["AllowedFolders"] = os.pathsep.join(["/data/a", "/data/b"])
        self.page.loadSettings()
        self.picked = "/data/c"
        self.add.clicked.emit()
        self.picked = "/data/a"  # already listed
        self.add.clicked.emit()
        self.assertEqual(self.warnings, [], "only a folder holding the separator is warned about")
        self.picked = ""  # Cancel
        self.add.clicked.emit()
        self.page.folders.selected = [self.page.folders.items[1]]
        self.remove.clicked.emit()
        self.page.use_sandbox.setChecked(False)
        self.page.saveSettings()
        self.assertEqual(self.params.strings["AllowedFolders"], os.pathsep.join(["/data/a", "/data/c"]))
        self.assertIs(self.params.bools["AgentSandbox"], False)
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.page.use_sandbox.isChecked()), (["/data/a", "/data/c"], False))

    def test_a_folder_holding_the_list_separator_is_not_added(self):
        """The preference joins folders with os.pathsep: such a folder would read back as two."""
        self.page.loadSettings()
        self.picked = "/data/a%sb" % os.pathsep
        self.add.clicked.emit()
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.warnings, [("MaxFCAgent", "%s cannot be added: its name holds %r, which separates the "
                                                       "folders in the list." % (self.picked, os.pathsep))])
        self.page.saveSettings()
        self.assertEqual(self.params.strings["AllowedFolders"], "")


if __name__ == "__main__":
    unittest.main()
