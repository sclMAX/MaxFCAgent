# SPDX-License-Identifier: LGPL-3.0-only
"""S6 (odd/tasks/release-0.1.md): the tools and the question to the user before one uses a folder. The tools run with
``App.GuiUp`` set and the answers scripted; the dialog runs with its real Qt, offscreen, in FreeCAD's own Python."""

# Audited: runs FreeCAD's own Python on the DIALOG script below, no shell (added nosec B404 B603)
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import unittest
from unittest import mock

import FreeCAD as App
import Part

from _support import DocTestCase
from freecad.maxfcagent import approval, path_policy
from freecad.maxfcagent.registry import ToolError
from freecad.maxfcagent.tools import cam_common, draft_annotate, safe_write

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class AskingToolsTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(path_policy.end_approvals)
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-approval-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        self.asked, self.answer = [], None

        def ask(path, folder, write, started):
            self.asked.append((path, folder, write))
            return self.answer() if callable(self.answer) else self.answer

        for patcher in (mock.patch.object(App, "GuiUp", 1), mock.patch.object(approval, "ask", ask)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def brep(self, folder=None):
        path = os.path.join(folder or self.folder, "net.brep")
        Part.makeCircle(5).exportBrep(path)
        return path

    def assertRefused(self, tool, params):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, "invalid_params", err.message)
        self.assertIn("the user did not allow", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_a_refusal_leaves_the_document_and_the_folder_as_they_were(self):
        path = self.brep()
        self.assertRefused("part.curve_net", {"path": path})  # mutating: its transaction is open when it asks
        self.assertRefused("batch", {"steps": [{"command": "partdesign.body"},
                                               {"command": "part.curve_net", "params": {"path": path}}]})
        self.assertRefused("model.export", {"objects": ["Box"], "path": os.path.join(self.folder, "box.step")})
        self.assertEqual(os.listdir(self.folder), ["net.brep"])
        self.assertEqual([(folder, write) for _, folder, write in self.asked],
                         [(self.folder, False), (self.folder, False), (self.folder, True)])

    def test_the_call_goes_on_in_its_document_when_another_becomes_active_meanwhile(self):
        other = App.newDocument("MaxFCAgentOther")
        self.addCleanup(App.closeDocument, other.Name)
        App.setActiveDocument(self.doc.Name)

        def switch():
            App.setActiveDocument(other.Name)
            return approval.ONCE

        self.answer = switch
        net = {"path": self.brep()}
        for tool, params in (("part.curve_net", net),
                             ("batch", {"steps": [{"command": "part.curve_net", "params": net}]})):
            with self.subTest(tool=tool):
                objects, steps = len(self.doc.Objects), self.doc.UndoCount
                self.call(tool, params)
                self.assertEqual((len(self.doc.Objects), self.doc.UndoCount), (objects + 1, steps + 1))
                self.assertEqual((other.Objects, other.UndoCount), ([], 0))
                self.assertEqual(App.ActiveDocument.Name, self.doc.Name)

    def test_one_call_asks_once_for_a_folder_also_a_batch(self):
        self.answer = approval.ONCE
        net = {"command": "part.curve_net", "params": {"path": self.brep()}}
        self.call("batch", {"steps": [net, net]})
        self.assertEqual(len(self.asked), 1)
        self.call("model.export", {"objects": ["Box"], "path": os.path.join(self.folder, "box.step")})
        self.assertEqual(self.asked[1:], [(os.path.join(self.folder, "box.step"), self.folder, True)])

    def test_document_save_asks_for_a_new_file_and_not_for_its_own(self):
        path = os.path.join(self.folder, "plate.FCStd")
        self.assertRefused("document.save", {"path": path})
        self.assertEqual((self.doc.FileName, os.listdir(self.folder)), ("", []))
        self.answer = approval.ONCE
        self.call("document.save", {"path": path})
        self.asked.clear()
        self.answer = None
        self.call("document.save", {})
        self.assertEqual(self.asked, [])

    def test_a_file_property_asks_for_what_freecad_may_do_with_it(self):
        net = self.doc.addObject("Part::CurveNet", "Net")  # reads its file
        export = self.doc.addObject("Mesh::Export", "Export")  # writes it
        source, target = self.brep(), os.path.join(self.folder, "mesh.stl")
        self.assertRefused("object.set", {"object": net.Name, "property": "FileName", "value": source})
        self.assertRefused("object.set", {"object": export.Name, "property": "FileName", "value": target})
        self.assertEqual((net.FileName, export.FileName), ("", ""))
        self.assertEqual(self.asked, [(source, self.folder, False), (target, self.folder, True)])

    def test_freecads_own_fonts_are_not_asked_for(self):
        # not through the tools: Draft's need the real window once App.GuiUp is set
        font = self.call("draft.fonts", {})["fonts"][0]["path"]
        cam_common.input_file(font, "params.font", "a font", (".ttf",), also=draft_annotate._font_dirs())
        self.assertEqual(self.asked, [])

    def test_a_folder_swapped_for_a_link_before_the_write_is_asked_for(self):
        sub, other = os.path.join(self.folder, "sub"), os.path.join(self.folder, "other")
        os.mkdir(sub)
        os.mkdir(other)
        path = os.path.join(sub, "a.csv")
        self.answer = approval.CHAT
        safe_write.check_target(path, (".csv",), False)
        os.rename(sub, sub + "-moved")
        os.symlink(other, sub)
        self.answer = None
        with self.assertRaises(ToolError) as cm:
            safe_write.write_atomic(path, lambda temp: self.fail("written"), False, "test")
        self.assertIn("the user did not allow", cm.exception.message)
        self.assertEqual(([folder for _, folder, _ in self.asked], os.listdir(other)), ([sub, other], []))


DIALOG = r'''
import json, os, sys, time, types
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
sys.modules["PySide"] = types.SimpleNamespace(QtCore=QtCore, QtGui=QtGui, QtWidgets=QtWidgets)
sys.modules["freecad"] = types.ModuleType("freecad")  # the repository's package, without FreeCAD's own start-up
sys.modules["freecad"].__path__ = [os.path.join(sys.argv[1], "freecad")]
window = None
sys.modules["FreeCADGui"] = types.SimpleNamespace(getMainWindow=lambda: window)
app = QtWidgets.QApplication([])
window = QtWidgets.QMainWindow()
from freecad.maxfcagent import approval
gone = [False]
approval._client_gone = lambda: gone[0]
PATH, FOLDER = "/x/<b>a</b>\n" + "long/" * 500 + "end.step", "/x"
seen = {}

def run(act, started=None, write=False):
    """The answer of the dialog when ``act(dialog)`` is what happens once it shows."""
    gone[0] = False
    QtCore.QTimer.singleShot(50, lambda: act(app.activeModalWidget()))
    return approval.ask(PATH, FOLDER, write, time.monotonic() if started is None else started)

def click(text):
    return lambda dialog: [b for b in dialog.findChildren(QtWidgets.QPushButton) if b.text() == text][0].click()

def key(code):
    return lambda dialog: QtTest.QTest.keyClick(dialog.focusWidget() or dialog, code)

def look(dialog):
    seen["buttons"] = [b.text() for b in dialog.findChildren(QtWidgets.QPushButton)]
    seen["default"] = [b.text() for b in dialog.findChildren(QtWidgets.QPushButton) if b.isDefault()]
    seen["paths"] = [e.toPlainText() for e in dialog.findChildren(QtWidgets.QPlainTextEdit)]
    seen["labels"] = [l.text() for l in dialog.findChildren(QtWidgets.QLabel)]
    seen["plain"] = all(l.textFormat() == QtCore.Qt.TextFormat.PlainText for l in dialog.findChildren(QtWidgets.QLabel))
    seen["modal"] = dialog.isModal()
    seen["fits"] = dialog.width() < 900 and dialog.height() < 700
    dialog.close()

def leave(dialog):
    gone[0] = True

def main():
    keys = QtCore.Qt.Key
    answers = {
        "closed": run(look),
        "once": run(click("Allow once")),
        "chat": run(click("Allow this folder for this chat")),
        "deny": run(click("Do not allow")),
        "enter": run(key(keys.Key_Return)),
        "space": run(key(keys.Key_Space)),
        "escape": run(key(keys.Key_Escape)),
        "closed by the end of the chat": run(lambda dialog: approval.close()),
        "time": run(lambda dialog: None, time.monotonic() - approval.ASK_SECONDS + 0.5),
        "gone": run(leave),
    }
    reading = seen["labels"]
    run(look, write=True)
    answers["quit"] = run(lambda dialog: app.quit())
    print(json.dumps({"answers": answers, "seen": seen, "reading": reading,
                      "left": approval._open["dialog"] is None}))

QtCore.QTimer.singleShot(0, main)
app.exec()
'''


class DialogTest(unittest.TestCase):
    def test_only_the_two_buttons_allow_and_the_whole_path_is_plain_text(self):
        python = shutil.which("python", path=os.path.join(App.getHomePath(), "bin"))
        self.assertTrue(python, "FreeCAD's own Python")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        for name in ("PYTHONHOME", "PYTHONPATH"):
            env.pop(name, None)
        done = subprocess.run([python, "-c", DIALOG, REPO], capture_output=True, text=True, timeout=60,  # nosec B603
                              env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout.splitlines()[-1])
        answers, seen = result["answers"], result["seen"]
        self.assertNotIn(answers.pop("quit"), (approval.ONCE, approval.CHAT))
        self.assertEqual({name: answer for name, answer in answers.items() if answer},
                         {"once": approval.ONCE, "chat": approval.CHAT, "time": approval.LATE, "gone": approval.ENDED})
        self.assertEqual(len(answers), 10)
        self.assertEqual(sorted(seen["buttons"]),
                         ["Allow once", "Allow this folder for this chat", "Do not allow"])
        self.assertEqual(seen["default"], ["Do not allow"])
        self.assertEqual(seen["paths"], ["/x/<b>a</b>\\x0a" + "long/" * 500 + "end.step", "/x"])
        self.assertEqual((seen["plain"], seen["modal"], seen["fits"], result["left"]), (True, True, True, True))
        self.assertIn("READ", result["reading"][0])
        self.assertIn("WRITE", seen["labels"][0])
        self.assertIn("until this chat ends or the agent bridge stops:", seen["labels"][1])


if __name__ == "__main__":
    sys.exit(unittest.main())
