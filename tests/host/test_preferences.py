# SPDX-License-Identifier: LGPL-3.0-only
"""S3a, S1a: the MaxFCAgent preference page (freecad/maxfcagent/preferences.py) on stub QtWidgets and a stub FreeCAD
parameter group: host python, no FreeCAD, no Qt."""

import importlib
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: chat_test_support, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from chat_test_support import fake_settings_widgets  # noqa: E402
from host_os import native  # noqa: E402

import freecad.maxfcagent  # noqa: E402,F401

GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"

CHECK = types.SimpleNamespace(Unchecked="unchecked", Checked="checked")
QTCORE = types.SimpleNamespace(Qt=types.SimpleNamespace(CheckState=CHECK, AlignmentFlag=mock.MagicMock()))


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self):
        for slot in self.slots:
            slot()


class Widget:
    """Any widget or layout the page builds; only whether it is shown and enabled is read back."""

    def __init__(self, *args):
        self.args = args
        self.clicked = Signal()
        self.visible = self.enabled = True

    def setVisible(self, visible):  # noqa: N802
        self.visible = visible

    def setEnabled(self, enabled):  # noqa: N802
        self.enabled = enabled

    def layout(self):
        return Widget()

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class Item:
    def __init__(self, text):
        self._text = text
        self._state = CHECK.Unchecked

    def text(self):
        return self._text

    def checkState(self):  # noqa: N802
        return self._state

    def setCheckState(self, state):  # noqa: N802
        self._state = state


class ListWidget(Widget):
    def __init__(self, *args):
        super().__init__(*args)
        self.items = []
        self.selected = []
        self.itemSelectionChanged = Signal()

    def clear(self):
        self.items, self.selected = [], []

    def select(self, *rows):
        self.selected = [self.items[row] for row in rows]
        self.itemSelectionChanged.emit()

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
        item = self.items.pop(row)
        self.selected = [other for other in self.selected if other is not item]
        return item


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
        self.labels = []

        class Label(Widget):
            def __init__(label, *args):  # noqa: N805
                super().__init__(*args)
                self.labels.append(args[0])

        class Button(Widget):
            def __init__(self, *args):
                super().__init__(*args)
                buttons[args[0]] = self

        widgets = types.SimpleNamespace(
            QWidget=Widget, QVBoxLayout=Widget, QHBoxLayout=Widget, QLabel=Label, QPushButton=Button,
            QListWidget=ListWidget, QFrame=Widget, QFileDialog=dialog, QMessageBox=message_box,
            QAbstractItemView=types.SimpleNamespace(SelectionMode=types.SimpleNamespace(ExtendedSelection=3)))
        groups = []
        self.groups = groups
        freecad = types.SimpleNamespace(ParamGet=lambda path: groups.append(path) or self.params)
        patch = mock.patch.dict(sys.modules, {"FreeCAD": freecad, "PySide": types.SimpleNamespace(
            QtWidgets=widgets, QtCore=QTCORE), "PySide.QtWidgets": widgets, "PySide.QtCore": QTCORE})
        patch.start()
        self.addCleanup(patch.stop)
        fake_settings_widgets(self, CheckBox, Widget)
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

    def marked(self):
        return [item.text() for item in self.page.folders.items if item.checkState() == CHECK.Checked]

    def test_a_folder_starting_or_ending_with_white_space_is_not_added(self):
        """F3: the list strips it on reading, so its mark would fall on another path."""
        self.page.loadSettings()
        for picked in ("/data/a ", "/data/a\t", "/data/a\n"):
            with self.subTest(picked):
                self.warnings.clear()
                self.picked = picked
                self.add.clicked.emit()
                self.assertEqual(self.listed(), [])
                self.assertEqual(self.warnings, [("MaxFCAgent", "%r cannot be added: its name starts or ends with white "
                                                               "space, which the list does not keep." % picked)])

    def test_a_picked_link_is_added_as_the_folder_it_leads_to(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-page-"))
        self.addCleanup(shutil.rmtree, root, True)
        real, self.picked = os.path.join(root, "real"), os.path.join(root, "alias")
        os.mkdir(real)
        os.symlink(real, self.picked)
        self.page.loadSettings()
        self.add.clicked.emit()
        self.add.clicked.emit()  # again: it is in the list already
        self.assertEqual(self.listed(), [real])

    def test_every_folder_is_in_one_list_and_the_read_only_ones_are_checked(self):
        """S6 (odd/tasks/agent-config.md): one list, a read-only switch per folder; a folder in both preferences shows
        once, read-only."""
        self.params.strings.update(AllowedFolders=os.pathsep.join(["/data/a", "/data/b"]),
                                   ReadOnlyFolders=os.pathsep.join(["/data/b", "/data/c"]))
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.marked()), (["/data/a", "/data/b", "/data/c"], ["/data/b", "/data/c"]))
        self.assertTrue(any("read-only" in text for text in self.labels), self.labels)

    def test_checking_a_folder_saves_it_as_read_only_and_a_new_one_is_writable(self):
        a, b = native("/data/a"), native("/data/b")
        self.params.strings["AllowedFolders"] = a  # as today's version saved it
        self.page.loadSettings()
        self.assertEqual(self.marked(), [])
        self.picked = b
        self.add.clicked.emit()
        self.assertEqual(self.marked(), [])
        self.page.folders.items[0].setCheckState(CHECK.Checked)
        self.page.saveSettings()
        self.assertEqual(self.params.strings, {"AllowedFolders": b, "ReadOnlyFolders": a})
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.marked()), ([b, a], [a]))
        self.page.folders.items[1].setCheckState(CHECK.Unchecked)
        self.page.saveSettings()
        self.assertEqual(self.params.strings, {"AllowedFolders": os.pathsep.join([b, a]),
                                               "ReadOnlyFolders": ""})

    def test_an_empty_list_says_so(self):
        def shown():
            return self.page.empty.visible, self.page.folders.visible

        self.assertEqual(self.page.empty.args, ("No folders in the list yet",))
        self.page.loadSettings()
        self.assertEqual(shown(), (True, False))
        self.picked = "/data/a"
        self.add.clicked.emit()
        self.assertEqual(shown(), (False, True))
        self.page.folders.select(0)
        self.remove.clicked.emit()
        self.assertEqual(shown(), (True, False))
        self.params.strings["AllowedFolders"] = "/data/a"
        self.page.loadSettings()
        self.assertEqual(shown(), (False, True))

    def test_remove_is_enabled_only_with_a_folder_selected(self):
        self.params.strings["AllowedFolders"] = os.pathsep.join(["/data/a", "/data/b"])
        self.page.loadSettings()
        self.assertFalse(self.remove.enabled)
        self.page.folders.select(0)
        self.assertTrue(self.remove.enabled)
        self.page.folders.select()
        self.assertFalse(self.remove.enabled)
        self.page.folders.select(1)
        self.remove.clicked.emit()
        self.assertEqual((self.listed(), self.remove.enabled), (["/data/a"], False))

    def test_load_shows_the_saved_folders_and_the_sandbox_switch(self):
        self.params.strings["AllowedFolders"] = os.pathsep.join(["/data/a", "/data/b"])
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.page.use_sandbox.isChecked()), (["/data/a", "/data/b"], True))
        self.params.bools["AgentSandbox"] = False
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.page.use_sandbox.isChecked()), (["/data/a", "/data/b"], False))
        self.assertEqual(set(self.groups), {GROUP})

    def test_add_remove_and_save_round_trip(self):
        a, b, c = native("/data/a"), native("/data/b"), native("/data/c")
        self.params.strings["AllowedFolders"] = os.pathsep.join([a, b])
        self.page.loadSettings()
        self.picked = c
        self.add.clicked.emit()
        self.picked = a  # already listed
        self.add.clicked.emit()
        self.assertEqual(self.warnings, [], "only a folder holding the separator is warned about")
        self.picked = ""  # Cancel
        self.add.clicked.emit()
        self.page.folders.selected = [self.page.folders.items[1]]
        self.remove.clicked.emit()
        self.page.use_sandbox.setChecked(False)
        self.page.saveSettings()
        self.assertEqual(self.params.strings["AllowedFolders"], os.pathsep.join([a, c]))
        self.assertIs(self.params.bools["AgentSandbox"], False)
        self.page.loadSettings()
        self.assertEqual((self.listed(), self.page.use_sandbox.isChecked()), ([a, c], False))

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
