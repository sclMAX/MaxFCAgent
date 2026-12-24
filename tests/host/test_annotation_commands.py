# SPDX-License-Identifier: LGPL-3.0-only
"""S6 user side: the "Add note" GUI command and the note's GUI view provider, with stubbed FreeCAD, FreeCADGui
and PySide (host python, no GUI)."""

import importlib
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: chat_test_support, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from chat_test_support import fake_settings_widgets  # noqa: E402

MODULES = ("freecad.maxfcagent.annotations", "freecad.maxfcagent.commands", "freecad.maxfcagent.gui_bridge",
           "freecad.maxfcagent.init_gui", "freecad.maxfcagent.preferences")


class FakeObject:
    """A document object: properties are plain attributes; addProperty records their types."""

    def __init__(self, doc, name):
        self.Document, self.Name, self.Label = doc, name, name
        self.properties = {}
        self.ViewObject = types.SimpleNamespace(Proxy=None)

    def addProperty(self, type_id, name, group="", doc="", attr=0, read_only=False, hidden=False):
        self.properties[name] = type_id
        setattr(self, name, None)

    @property
    def PropertiesList(self):
        return list(self.properties)


class FakeDoc:
    def __init__(self, name, *object_names):
        self.Name = name
        self.log = []
        self.objects = {n: FakeObject(self, n) for n in object_names}

    def getObject(self, name):
        return self.objects.get(name)

    def addObject(self, type_id, name):
        obj = FakeObject(self, name)
        obj.TypeId = type_id
        self.objects[name] = obj
        self.log.append("add " + type_id)
        return obj

    def openTransaction(self, title):
        self.log.append("open " + title)

    def commitTransaction(self):
        self.log.append("commit")

    def abortTransaction(self):
        self.log.append("abort")

    def recompute(self):
        self.log.append("recompute")


def selected(doc, obj, *subs):
    """One Gui.Selection.getSelectionEx() item."""
    return types.SimpleNamespace(DocumentName=doc, ObjectName=obj, SubElementNames=tuple(subs))


class GuiStubTestCase(unittest.TestCase):
    def setUp(self):
        self.selection = []
        self.dialog = ("", False)
        self.dialog_calls = []
        self.added = {}
        self.workbenches = []
        self.app = types.SimpleNamespace(ActiveDocument=None, GuiUp=True, Console=mock.MagicMock(),
                                         ParamGet=lambda path: mock.MagicMock())

        def get_text(*args):
            self.dialog_calls.append(args)
            return self.dialog

        qtwidgets = types.SimpleNamespace(QInputDialog=types.SimpleNamespace(getMultiLineText=get_text))
        qtcore = types.SimpleNamespace(QTimer=mock.MagicMock())

        class Workbench:
            def __init__(wb):
                wb.menus = []

            def appendMenu(wb, name, commands):
                wb.menus.append((name, list(commands)))

        modules = {
            "FreeCAD": self.app,
            "FreeCADGui": types.SimpleNamespace(
                addCommand=lambda name, command: self.added.update({name: command}),
                addWorkbench=self.workbenches.append,
                addLanguagePath=lambda path: None, addIconPath=lambda path: None,
                updateLocale=lambda: None,
                addPreferencePage=lambda page, group: None,
                Workbench=Workbench,
                getMainWindow=lambda: "main window",
                Selection=types.SimpleNamespace(getSelectionEx=lambda: list(self.selection)),
            ),
            "PySide": types.SimpleNamespace(QtCore=qtcore, QtWidgets=qtwidgets),
            "PySide.QtCore": qtcore,
            "PySide.QtWidgets": qtwidgets,
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        fake_settings_widgets(self)
        package = importlib.import_module("freecad.maxfcagent")
        for name in MODULES:
            sys.modules.pop(name, None)
            self.addCleanup(sys.modules.pop, name, None)
            attribute = name.rsplit(".", 1)[1]  # importing a submodule binds it on the package; put back the old one
            if hasattr(package, attribute):
                self.addCleanup(setattr, package, attribute, getattr(package, attribute))
            else:
                self.addCleanup(lambda attribute=attribute: package.__dict__.pop(attribute, None))
        # annotations first: commands' ``from . import annotations`` reuses the package attribute this import sets
        self.annotations = importlib.import_module("freecad.maxfcagent.annotations")
        self.commands = importlib.import_module("freecad.maxfcagent.commands")


class AddNoteTest(GuiStubTestCase):
    def test_note_anchor_is_the_first_selected_object_of_the_document_with_its_subelements(self):
        anchor = self.commands.note_anchor
        self.assertEqual(anchor([], "Doc"), (None, []))
        self.assertEqual(anchor([("Doc", "Pad", ("Face6", "Face2")), ("Doc", "Body", ())], "Doc"), ("Pad", ["Face6", "Face2"]))
        self.assertEqual(anchor([("Other", "Box", ("Face1",)), ("Doc", "Body", ())], "Doc"), ("Body", []))
        self.assertEqual(anchor([("Other", "Box", ())], "Doc"), (None, []))

    def test_add_note_makes_a_user_note_on_the_selection_as_one_undo_step(self):
        doc = FakeDoc("Doc", "Pad")
        with mock.patch.object(self.annotations, "make_note", return_value="note") as make_note:
            result = self.commands.add_note(doc, [("Doc", "Pad", ("Face6",))], "agujero acá")
        self.assertEqual(result, "note")
        make_note.assert_called_once_with(doc, "agujero acá", doc.objects["Pad"], ["Face6"], author="user")
        self.assertEqual(doc.log, ["open Add note", "commit", "recompute"])

    def test_add_note_without_selection_has_no_anchor(self):
        doc = FakeDoc("Doc")
        with mock.patch.object(self.annotations, "make_note", return_value="note") as make_note:
            self.commands.add_note(doc, [], "revisar")
        make_note.assert_called_once_with(doc, "revisar", None, [], author="user")

    def test_blank_text_makes_no_note_and_no_undo_step(self):
        doc = FakeDoc("Doc", "Pad")
        with mock.patch.object(self.annotations, "make_note") as make_note:
            self.assertIsNone(self.commands.add_note(doc, [("Doc", "Pad", ())], " \n "))
        make_note.assert_not_called()
        self.assertEqual(doc.log, [])

    def test_a_failed_note_aborts_its_transaction(self):
        doc = FakeDoc("Doc")
        with mock.patch.object(self.annotations, "make_note", side_effect=ValueError("text: boom")):
            with self.assertRaises(ValueError):
                self.commands.add_note(doc, [], "x")
        self.assertEqual(doc.log, ["open Add note", "abort"])

    def test_command_asks_the_text_and_notes_the_current_selection(self):
        doc = FakeDoc("Doc", "Pad")
        self.app.ActiveDocument = doc
        self.selection = [selected("Doc", "Pad", "Face6")]
        command = self.commands.AddNote()
        self.assertTrue(command.IsActive())
        self.assertEqual(command.GetResources()["MenuText"], "Add note")
        self.dialog = ("redondear", True)
        with mock.patch.object(self.annotations, "make_note") as make_note:
            command.Activated()
        make_note.assert_called_once_with(doc, "redondear", doc.objects["Pad"], ["Face6"], author="user")
        self.assertEqual(self.dialog_calls[0][0], "main window")

    def test_cancelled_dialog_makes_no_note(self):
        doc = FakeDoc("Doc", "Pad")
        self.app.ActiveDocument = doc
        self.dialog = ("texto", False)
        with mock.patch.object(self.annotations, "make_note") as make_note:
            self.commands.AddNote().Activated()
        make_note.assert_not_called()
        self.assertEqual(doc.log, [])

    def test_command_is_inactive_without_a_document(self):
        self.assertFalse(self.commands.AddNote().IsActive())

    def test_gui_registers_the_command_in_the_workbench_menu(self):
        importlib.import_module("freecad.maxfcagent.init_gui")
        self.assertIsInstance(self.added[self.commands.NOTE_COMMAND], self.commands.AddNote)
        self.assertEqual(self.commands.NOTE_COMMAND, "MaxFCAgent_AddNote")
        workbench = self.workbenches[0]
        workbench.Initialize()
        self.assertEqual(workbench.menus, [("MaxFCAgent", self.commands.COMMANDS)])
        self.assertIn("MaxFCAgent_AddNote", self.commands.COMMANDS)

    def test_register_adds_every_command(self):
        self.commands.register()
        self.assertEqual(sorted(self.added), sorted(self.commands.COMMANDS))
        self.assertIsInstance(self.added["MaxFCAgent_AddNote"], self.commands.AddNote)


class NoteViewProviderTest(GuiStubTestCase):
    def test_with_the_gui_up_a_note_gets_the_note_view_provider_and_icon(self):
        doc = FakeDoc("Doc")
        note = self.annotations.make_note(doc, "nota")
        provider = note.ViewObject.Proxy
        self.assertIsInstance(provider, self.annotations.ViewProviderNote)
        self.assertTrue(provider.getIcon().startswith("/* XPM */"))
        self.assertIsNone(provider.dumps())

    def test_without_the_gui_no_view_provider_is_attached(self):
        self.app.GuiUp = False
        note = self.annotations.make_note(FakeDoc("Doc"), "nota")
        self.assertIsNone(note.ViewObject.Proxy)

    def test_restoring_a_proxy_less_note_with_the_gui_up_gives_back_its_view_provider(self):
        note = self.annotations.make_note(FakeDoc("Doc"), "nota")
        note.Proxy, note.ViewObject.Proxy = None, None  # reopened from a file re-saved without the addon
        self.assertTrue(self.annotations.is_note(note))
        self.annotations.restore(note)
        self.assertIsInstance(note.Proxy, self.annotations.Note)
        self.assertIsInstance(note.ViewObject.Proxy, self.annotations.ViewProviderNote)


class PackageIsolationTest(unittest.TestCase):
    def test_stubbed_imports_leave_the_package_attributes_as_they_were(self):
        package = importlib.import_module("freecad.maxfcagent")
        missing = object()

        def attributes():
            return {name: getattr(package, name.rsplit(".", 1)[1], missing) for name in MODULES}

        before = attributes()
        result = unittest.TestResult()
        AddNoteTest("test_add_note_without_selection_has_no_anchor").run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        after = attributes()
        for name in MODULES:
            self.assertIs(after[name], before[name], name)


if __name__ == "__main__":
    unittest.main()
