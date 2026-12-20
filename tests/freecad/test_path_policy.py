# SPDX-License-Identifier: LGPL-3.0-only
"""S3, S3a (odd/tasks/security-hardening.md): the tools read and write files only in the allowed folders, all
through path_policy.check: the active document's folder, the chat session folder (run_tests.py makes the test
folder the session folder) and the folders in MaxFCAgent's preferences. Any other path is refused with a clear
error, and nothing is read or written."""

import os
import secrets
import shutil
import tempfile

import FreeCAD as App
import Part

from _support import DocTestCase, outside_folder
from freecad.maxfcagent import path_policy

OUTSIDE = "is outside the folders MaxFCAgent may use"
HINT = "add the folder in Edit > Preferences > MaxFCAgent"


class PolicyCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.inside = tempfile.mkdtemp(prefix="maxfcagent-policy-")
        self.addCleanup(shutil.rmtree, self.inside, True)
        self.outside = outside_folder(self)
        self.box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()

    def write(self, folder, name, data=b"user data"):
        path = os.path.join(folder, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def assertRefused(self, tool, params, field="params.path", words=(OUTSIDE, HINT)):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", field), err.message)
        for word in words:
            self.assertIn(word, err.message)
        self.assertEqual(self.snapshot(), before)
        return err


class AllowedFoldersTest(PolicyCase):
    def test_the_test_folder_is_the_session_folder(self):
        self.assertIn(os.path.realpath(tempfile.gettempdir()), path_policy.allowed_folders())
        self.assertNotIn(self.outside, path_policy.allowed_folders())

    def test_the_saved_active_document_folder_is_allowed(self):
        project = outside_folder(self)
        self.doc.saveAs(os.path.join(project, "plate.FCStd"))  # as the user saves it from the GUI
        App.setActiveDocument(self.doc.Name)
        self.assertIn(project, path_policy.allowed_folders())
        self.call("model.export", {"objects": ["Box"], "path": os.path.join(project, "box.step")})
        self.assertTrue(os.path.isfile(os.path.join(project, "box.step")))

    def test_a_folder_in_the_preferences_is_allowed(self):
        group = App.ParamGet(path_policy.PREFERENCES)
        saved = group.GetString(path_policy.ALLOWED_FOLDERS, "")
        self.addCleanup(group.SetString, path_policy.ALLOWED_FOLDERS, saved)
        if not saved:
            self.addCleanup(group.RemString, path_policy.ALLOWED_FOLDERS)
        path_policy.set_preference_folders([self.outside])
        self.assertEqual(path_policy.preference_folders(), [self.outside])
        self.assertIn(self.outside, path_policy.allowed_folders())
        self.call("model.export", {"objects": ["Box"], "path": os.path.join(self.outside, "box.step")})


class WriteToolsTest(PolicyCase):
    def test_model_export_outside_is_refused_and_writes_nothing(self):
        path = os.path.join(self.outside, "box.step")
        self.assertRefused("model.export", {"objects": ["Box"], "path": path}, words=(path, OUTSIDE, HINT))
        self.assertEqual(os.listdir(self.outside), [])

    def test_techdraw_and_spreadsheet_exports_outside_are_refused(self):
        page = self.call("techdraw.page", {})["name"]
        self.call("techdraw.view", {"page": page, "objects": ["Box"]})
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "1")
        self.doc.recompute()
        self.assertRefused("techdraw.export", {"page": page, "format": "dxf", "path": os.path.join(self.outside, "a.dxf")})
        self.assertRefused("spreadsheet.export", {"sheet": "Sheet", "path": os.path.join(self.outside, "a.csv")})
        self.assertEqual(os.listdir(self.outside), [])

    def test_techdraw_and_spreadsheet_exports_refuse_a_symbolic_link(self):
        page = self.call("techdraw.page", {})["name"]
        self.call("techdraw.view", {"page": page, "objects": ["Box"]})
        self.doc.addObject("Spreadsheet::Sheet", "Sheet").set("A1", "1")
        self.doc.recompute()
        for tool, params, name in (
            ("techdraw.export", {"page": page, "format": "dxf"}, "link.dxf"),
            ("spreadsheet.export", {"sheet": "Sheet"}, "link.csv"),
        ):
            with self.subTest(tool=tool):
                target = self.write(self.inside, "target" + os.path.splitext(name)[1])
                link = os.path.join(self.inside, name)
                os.symlink(target, link)
                self.assertRefused(tool, dict(params, path=link, overwrite=True), words=("symbolic link",))
                with open(target, "rb") as handle:
                    self.assertEqual(handle.read(), b"user data")

    def test_cam_and_fem_style_writes_go_through_the_same_check(self):
        # safe_write.check_target is the one write check: every exporter using it refuses an outside path
        from freecad.maxfcagent.tools import safe_write

        path = os.path.join(self.outside, "a.csv")
        with self.assertRaises(Exception) as cm:
            safe_write.check_target(path, (".csv",), False)
        self.assertIn(OUTSIDE, str(cm.exception))


class DocumentSaveTest(PolicyCase):
    def test_relative_and_home_paths_are_refused(self):
        token = secrets.token_hex(6)  # names no earlier run left behind
        name, sub = "maxfcagent-%s.FCStd" % token, "maxfcagent-%s" % token
        for path in (name, sub + "/" + name, "~/" + name):
            with self.subTest(path=path):
                self.assertRefused("document.save", {"path": path}, words=("absolute", repr(path)))
                self.assertEqual(self.doc.FileName, "")
        for written in (os.path.abspath(name), os.path.abspath(sub), os.path.expanduser("~/" + name)):
            self.assertFalse(os.path.lexists(written), written)

    def test_a_path_outside_is_refused(self):
        path = os.path.join(self.outside, "plate.FCStd")
        self.assertRefused("document.save", {"path": path})
        self.assertEqual((self.doc.FileName, os.listdir(self.outside)), ("", []))

    def test_a_symbolic_link_is_refused(self):
        target = self.write(self.inside, "real.FCStd")
        link = os.path.join(self.inside, "link.FCStd")
        os.symlink(target, link)
        self.assertRefused("document.save", {"path": link, "overwrite": True}, words=("symbolic link",))
        with open(target, "rb") as handle:
            self.assertEqual(handle.read(), b"user data")


class ReadToolsTest(PolicyCase):
    def brep(self, folder):
        path = os.path.join(folder, "net.brep")
        Part.makeCircle(5).exportBrep(path)
        return path

    def test_model_import_outside_is_refused(self):
        path = self.brep(self.outside)
        self.assertRefused("model.import", {"path": path}, words=(path, OUTSIDE, HINT))

    def test_a_link_inside_to_a_file_outside_is_refused(self):
        link = os.path.join(self.inside, "net.brep")
        os.symlink(self.brep(self.outside), link)
        self.assertRefused("model.import", {"path": link})
        self.assertRefused("part.curve_net", {"path": link})

    def test_other_readers_refuse_an_outside_file(self):
        csv = self.write(self.outside, "a.csv", b"1,2\n")
        template = self.write(self.outside, "job.json", b'{"Version": 1}')
        pat = self.write(self.outside, "my.pat", b"*Diag\n45,0,0,0,1\n")
        for tool, params, field in (
            ("spreadsheet.import", {"path": csv}, "params.path"),
            ("part.curve_net", {"path": self.brep(self.outside)}, "params.path"),
            ("cam.job_create", {"models": ["Box"], "template": template}, "params.template"),
            ("draft.hatch", {"objects": ["Box"], "pattern": "Diag", "file": pat}, "params.file"),
        ):
            with self.subTest(tool=tool):
                self.assertRefused(tool, params, field)

    def test_freecad_bundled_fonts_and_patterns_stay_readable(self):
        font = self.call("draft.fonts", {})["fonts"][0]["path"]
        self.call("draft.shape_string", {"string": "A", "font": font})
        self.call("draft.hatch", {"objects": ["Box"], "pattern": "Diamond"})


class ObjectSetTest(PolicyCase):
    def test_a_file_property_cannot_point_outside(self):
        inside = os.path.join(self.inside, "net.brep")
        Part.makeCircle(5).exportBrep(inside)
        name = self.call("part.curve_net", {"path": inside})["name"]
        outside = os.path.join(self.outside, "net.brep")
        Part.makeCircle(7).exportBrep(outside)
        self.assertRefused("object.set", {"object": name, "property": "FileName", "value": outside}, "params.value")
        self.assertEqual(self.doc.getObject(name).FileName, inside)
        self.call("object.set", {"object": name, "property": "Label", "value": outside})  # a plain string is not a path
