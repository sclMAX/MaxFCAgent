# SPDX-License-Identifier: LGPL-3.0-only
"""S3, S3a (odd/tasks/security-hardening.md): the tools read and write files only in the allowed folders, all
through path_policy.check: the active document's folder, the chat session folder (run_tests.py makes the test
folder the session folder) and the folders in MaxFCAgent's preferences. Any other path is refused with a clear
error, and nothing is read or written."""

import os
import secrets
import shutil
import tempfile
import zipfile
from unittest import mock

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


    def test_a_folder_given_to_the_chat_is_allowed_until_the_session_ends(self):
        """S5 (odd/tasks/agent-config.md)."""
        session = tempfile.gettempdir()  # run_tests.py's session folder
        self.addCleanup(path_policy.set_session_folder, session)
        step = os.path.join(self.outside, "box.step")
        export = {"objects": ["Box"], "path": step}
        self.assertRefused("model.export", export, words=(OUTSIDE, HINT, "Add folder…"))
        self.assertEqual(path_policy.grant_session_folder(self.outside), (self.outside, None))
        self.call("model.export", export)
        self.call("model.import", {"path": step})
        with open(step, "rb") as handle:
            written = handle.read()
        path_policy.set_session_folder(None)
        path_policy.set_session_folder(session)
        self.assertRefused("model.export", dict(export, overwrite=True))
        self.assertRefused("model.export", dict(export, path=os.path.join(self.outside, "new.step")))
        self.assertEqual(os.listdir(self.outside), ["box.step"])
        with open(step, "rb") as handle:
            self.assertEqual(handle.read(), written)


class ReadOnlyCase(PolicyCase):
    """S6 (odd/tasks/agent-config.md): ``self.allowed`` and ``self.marked`` stand in for the two preference lists."""

    MARKED = "marked read-only"

    def setUp(self):
        super().setUp()
        self.allowed, self.marked = [], []
        for name, value in (("preference_folders", lambda: self.allowed), ("read_only_folders", lambda: self.marked)):
            patcher = mock.patch.object(path_policy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def files(self, folder):
        found = {}
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    found[name] = handle.read()
        return found


class ReadOnlyFoldersTest(ReadOnlyCase):
    """S6: a folder marked read-only is read but not written, also when it holds the open document."""

    def test_saving_and_exporting_beside_a_marked_document_are_refused(self):
        library = outside_folder(self)
        below = os.path.join(library, "sub")
        os.mkdir(below)
        for folder in (library, below):  # the document in the marked folder, and in a subfolder of it
            with self.subTest(folder=folder):
                self.marked = []
                self.doc.saveAs(os.path.join(folder, "plate.FCStd"))  # as the user saves it from the GUI
                App.setActiveDocument(self.doc.Name)
                step = os.path.join(folder, "box.step")
                self.call("model.export", {"objects": ["Box"], "path": step})
                self.doc.addObject("Part::Cylinder", "Cylinder")
                self.doc.recompute()
                self.marked = [library]
                before = self.files(folder)
                words = (library, self.MARKED, "Edit > Preferences > MaxFCAgent", "Folders tab")
                self.assertRefused("document.save", {}, words=words)
                self.assertRefused("document.save", {"path": self.doc.FileName, "overwrite": True}, words=words)
                self.assertRefused("model.export", {"objects": ["Box"], "path": step, "overwrite": True}, words=words)
                self.assertRefused("model.export", {"objects": ["Box"], "path": os.path.join(folder, "new.step")},
                                   words=words)
                self.assertEqual(self.files(folder), before)
                self.call("model.import", {"path": step})  # reading stays allowed
        self.allowed = [below]  # listing the subfolder lets the tools write there
        self.call("document.save", {})
        self.call("model.export", {"objects": ["Box"], "path": step, "overwrite": True})

    def test_a_document_whose_ifc_file_is_marked_is_not_saved(self):
        """N1: NativeIFC writes a project's IfcFilePath by itself, a moment after the document is saved."""
        ifc = self.write(self.outside, "lib.ifc")
        target = os.path.join(self.inside, "plate.FCStd")
        for index, owner in enumerate((self.box, self.doc)):  # a project object, or a document locked to one file
            with self.subTest(owner=owner.Name):
                self.marked = []
                owner.addProperty("App::PropertyFile", "IfcFilePath")  # as nativeifc.ifc_tools adds it
                owner.IfcFilePath = ifc
                path = os.path.join(self.inside, "new%d.FCStd" % index)
                self.marked = [self.outside]
                field = owner.Name + ".IfcFilePath"
                self.assertRefused("document.save", {"path": path}, field, (ifc, self.MARKED))
                self.assertFalse(os.path.exists(path))
                self.marked = []
                self.call("document.save", {"path": target, "overwrite": True})
                self.marked = [self.outside]
                before = self.files(self.inside)
                self.assertRefused("document.save", {}, field, (ifc, self.MARKED))
                self.assertEqual(self.files(self.inside), before)
                owner.IfcFilePath = os.path.relpath(ifc, self.inside)  # FreeCAD: from the document's folder
                self.assertRefused("document.save", {}, field, (self.outside, self.MARKED))
                self.assertRefused("document.save", {"path": path}, field, (self.outside, self.MARKED))
                owner.IfcFilePath = ""
                self.call("document.save", {})

    def test_a_marked_folder_outside_the_others_is_readable(self):
        path = os.path.join(self.outside, "box.brep")
        self.box.Shape.exportBrep(path)
        self.assertRefused("model.import", {"path": path})
        self.marked = [self.outside]
        self.call("model.import", {"path": path})


class FilePropertyTest(ReadOnlyCase):
    """F2 (odd/tasks/agent-config.md, L14): a file property may name a file in a marked folder only when FreeCAD just
    reads it; any other one could be written there later."""

    def setUp(self):
        super().setUp()
        self.library = outside_folder(self)
        self.marked = [self.library]

    def refused(self, obj, prop, value):
        """object.set and expression.set refuse ``value`` with the mark's message and leave the property alone."""
        old = getattr(obj, prop)
        words = (value, self.library, self.MARKED, "Folders tab")
        self.assertRefused("object.set", {"object": obj.Name, "property": prop, "value": value}, "params.value", words)
        self.assertRefused("expression.set", {"bindings": [
            {"object": obj.Name, "property": prop, "expression": "<<%s>>" % value}]},
            "params.bindings[0].expression", words)  # fmt: skip
        self.assertEqual((getattr(obj, prop), obj.ExpressionEngine), (old, []))

    def test_a_property_freecad_may_write_is_refused_in_a_marked_folder(self):
        project = self.doc.addObject("App::FeaturePython", "Project")
        project.addProperty("App::PropertyFile", "IfcFilePath")  # as nativeifc.ifc_tools adds it
        export = self.doc.addObject("Mesh::Export", "Export")  # writes FileName on recompute
        solver = self.doc.addObject("Fem::FemSolverObject", "Solver")
        link = os.path.join(self.inside, "link.stl")
        os.symlink(os.path.join(self.library, "new.stl"), link)
        self.refused(project, "IfcFilePath", os.path.join(self.library, "evil.ifc"))
        self.refused(export, "FileName", os.path.join(self.library, "mesh.stl"))
        self.refused(solver, "WorkingDirectory", self.library)
        self.assertRefused("object.set", {"object": export.Name, "property": "FileName", "value": link}, "params.value",
                           (self.library, self.MARKED))
        self.assertEqual(os.listdir(self.library), [])

    def test_the_other_folders_take_them_as_before(self):
        export = self.doc.addObject("Mesh::Export", "Export")
        solver = self.doc.addObject("Fem::FemSolverObject", "Solver")
        alias = os.path.join(outside_folder(self), "alias")
        os.symlink(self.inside, alias)
        for obj, prop, value in ((export, "FileName", os.path.join(self.inside, "mesh.stl")),
                                 (solver, "WorkingDirectory", self.inside), (solver, "WorkingDirectory", alias)):
            with self.subTest(prop=prop, value=value):
                self.call("object.set", {"object": obj.Name, "property": prop, "value": value})
                self.assertEqual(getattr(obj, prop).rstrip("/"), value)
        self.assertRefused("object.set", {"object": export.Name, "property": "FileName",
                                          "value": os.path.join(self.outside, "a.stl")}, "params.value")

    def inputs(self):
        """``(object, property, file in the marked folder)`` of the inputs FreeCAD only reads."""
        import Mesh

        def copy(*parts):
            source = os.path.join(App.getResourceDir(), "Mod", "TechDraw", *parts)
            return shutil.copy(source, self.library)

        def add(kind):
            return self.doc.addObject(kind, "Input")

        shape = self.box.Shape
        files = {ext: os.path.join(self.library, "box." + ext) for ext in ("brep", "step", "iges", "stl", "png", "txt")}
        shape.exportBrep(files["brep"])
        shape.exportStep(files["step"])
        shape.exportIges(files["iges"])
        Mesh.Mesh(shape.tessellate(1)).write(files["stl"])
        self.write(self.library, "box.png", bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc0000003010100"
            "c9fe92ef0000000049454e44ae426082"))
        svg, pat = copy("Patterns", "cross.svg"), copy("PAT", "FCPAT.pat")
        template = copy("Templates", "ISO", "A4_Landscape_TD.svg")
        font = shutil.copy(self.call("draft.fonts", {})["fonts"][0]["path"], self.library)
        hatch = self.doc.getObject(self.call("draft.hatch", {"objects": ["Box"], "pattern": "Diamond"})["name"])
        text = self.call("draft.shape_string", {"string": "A", "font": font})
        return [
            (add("Part::CurveNet"), "FileName", files["brep"]),
            (add("Part::ImportBrep"), "FileName", files["brep"]),
            (add("Part::ImportStep"), "FileName", files["step"]),
            (add("Part::ImportIges"), "FileName", files["iges"]),
            (add("Mesh::Import"), "FileName", files["stl"]),
            (add("Image::ImagePlane"), "ImageFile", files["png"]),  # App::PropertyFileIncluded
            (add("App::DocumentObjectFileIncluded"), "File", files["png"]),
            (add("TechDraw::DrawSVGTemplate"), "Template", template),
            (add("TechDraw::DrawHatch"), "HatchPattern", svg),
            (add("TechDraw::DrawGeomHatch"), "FilePattern", pat),
            (add("TechDraw::DrawViewSection"), "FileHatchPattern", svg),
            (add("TechDraw::DrawViewSection"), "FileGeomPattern", pat),
            (add("TechDraw::DrawViewImage"), "ImageFile", files["png"]),
            (add("TechDraw::DrawTileWeld"), "SymbolFile", svg),
            (hatch, "File", pat),
            (self.doc.getObject(text["name"]), "FontFile", font),
        ]

    def test_an_input_freecad_only_reads_is_taken_and_never_written(self):
        inputs = self.inputs()

        def state():
            return {name: (data, os.stat(os.path.join(self.library, name)).st_mtime_ns)
                    for name, data in self.files(self.library).items()}

        before = state()
        for obj, prop, path in inputs:
            with self.subTest(type=obj.TypeId, prop=prop):
                self.call("object.set", {"object": obj.Name, "property": prop, "value": path})
                obj.touch()
                self.doc.recompute()
                self.assertEqual(state(), before)
        self.doc.saveAs(os.path.join(self.inside, "inputs.FCStd"))
        self.assertEqual(state(), before)
        curve, prop, path = inputs[0]
        self.call("expression.set", {"bindings": [{"object": curve.Name, "property": prop,
                                                   "expression": "<<%s>>" % path}]})

    def test_the_python_inputs_that_need_their_workbench_are_taken_too(self):
        """A BIM reference and a CAM custom operation, by the class of their proxy; the same name elsewhere is not."""
        import ArchReference
        from Path.Op import Custom

        path = self.write(self.library, "part.FCStd")
        for proxy, prop in ((ArchReference.ArchReference, "File"), (Custom.ObjectCustom, "GcodeFile")):
            with self.subTest(prop=prop):
                obj = self.doc.addObject("App::FeaturePython", "Input")
                obj.addProperty("App::PropertyFile", prop)
                self.refused(obj, prop, path)
                obj.Proxy = proxy.__new__(proxy)
                self.call("object.set", {"object": obj.Name, "property": prop, "value": path})
                self.assertEqual(getattr(obj, prop), path)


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

    def other_document(self, folder):
        """A second document saved in ``folder`` and left inactive; the test's document is active again."""
        other = App.newDocument("MaxFCAgentOther")
        self.addCleanup(lambda: other.Name in App.listDocuments() and App.closeDocument(other.Name))
        other.addObject("Part::Box", "Box")
        other.saveAs(os.path.join(folder, "other-%s.FCStd" % secrets.token_hex(6)))
        App.setActiveDocument(self.doc.Name)
        return other

    def test_an_inactive_document_saved_outside_is_not_saved_in_place(self):
        other = self.other_document(self.outside)
        with open(other.FileName, "rb") as handle:
            saved = handle.read()
        other.addObject("Part::Cylinder", "Cylinder")
        err = self.call_error("document.save", {"document": other.Name})
        self.assertEqual(err.code, "invalid_params")
        for word in (other.FileName, OUTSIDE, HINT):
            self.assertIn(word, err.message)
        with open(other.FileName, "rb") as handle:
            self.assertEqual(handle.read(), saved)
        self.assertEqual(os.listdir(self.outside), [os.path.basename(other.FileName)])

    def test_an_inactive_document_saved_inside_is_saved_in_place(self):
        other = self.other_document(self.inside)
        other.addObject("Part::Cylinder", "Cylinder")
        self.assertEqual(self.call("document.save", {"document": other.Name})["file"], other.FileName)
        with zipfile.ZipFile(other.FileName) as archive:
            self.assertIn(b'name="Cylinder"', archive.read("Document.xml"))

    def test_the_active_document_is_saved_in_place_in_its_own_folder(self):
        project = outside_folder(self)  # allowed only as the active document's folder (S3a)
        self.doc.saveAs(os.path.join(project, "plate-%s.FCStd" % secrets.token_hex(6)))
        App.setActiveDocument(self.doc.Name)
        self.doc.addObject("Part::Cylinder", "Cylinder")
        self.assertEqual(self.call("document.save", {})["file"], self.doc.FileName)
        self.assertEqual(os.path.dirname(self.doc.FileName), project)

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

    def test_techdraw_page_size_cannot_leave_the_templates(self):
        svg = self.write(self.outside, "evil_Landscape_ISO5457_minimal.svg",
                         b'<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm"/>')
        templates = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates", "ISO")
        size = os.path.relpath(svg[: -len("_Landscape_ISO5457_minimal.svg")], templates)
        self.assertRefused("techdraw.page", {"size": size}, "params.size", words=("params.size",))

    def test_techdraw_page_takes_a_listed_size(self):
        self.assertEqual(self.call("techdraw.page", {"size": "A3"})["template"], "ISO/A3_Landscape_ISO5457_minimal.svg")

    def test_the_standard_system_font_folders_that_exist_stay_readable(self):
        """draft.shape_string's own example points at /usr/share/fonts: the system's font folders are read-only
        additions, like FreeCAD's bundled fonts."""
        from freecad.maxfcagent.tools import draft_annotate

        system = [os.path.expanduser(p) for p in ("/usr/share/fonts", "/usr/local/share/fonts",
                                                  "~/.local/share/fonts", "~/.fonts")]
        dirs = draft_annotate._font_dirs()
        self.assertEqual(dirs[0], draft_annotate._fonts_dir())
        self.assertEqual(list(dirs[1:]), [p for p in system if os.path.isdir(p)])

    def test_a_font_in_a_user_font_folder_is_accepted(self):
        """S6, R3-004: unconditional, with a copy of a FreeCAD bundled font in ~/.fonts (HOME pointed at a temporary
        folder outside every allowed folder, so only the ~/.fonts allowance lets it in), used by draft.shape_string;
        a font outside every allowed folder stays refused."""
        from unittest import mock

        home = outside_folder(self)
        font = os.path.join(home, ".fonts", "Test.ttf")
        os.makedirs(os.path.dirname(font))
        shutil.copyfile(self.call("draft.fonts", {})["fonts"][0]["path"], font)
        with mock.patch.dict(os.environ, {"HOME": home}):
            self.call("draft.shape_string", {"string": "A", "font": font})
        self.assertRefused("draft.shape_string", {"string": "A", "font": self.write(self.outside, "a.ttf")},
                           "params.font")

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

    def curve_net(self):
        inside = os.path.join(self.inside, "net.brep")
        Part.makeCircle(5).exportBrep(inside)
        return inside, self.call("part.curve_net", {"path": inside})["name"]

    def test_an_expression_cannot_point_a_file_property_outside(self):
        inside, name = self.curve_net()
        outside = os.path.join(self.outside, "net.brep")
        Part.makeCircle(7).exportBrep(outside)
        before = self.snapshot()
        err = self.call_error("expression.set", {"bindings": [
            {"object": name, "property": "FileName", "expression": "<<%s>>" % outside}]})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn(OUTSIDE, err.message)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.doc.getObject(name).FileName, inside)
        self.assertEqual(self.call("expression.list", {"object": name})["bindings"], [])

    def test_an_expression_can_point_a_file_property_inside(self):
        _inside, name = self.curve_net()
        other = os.path.join(self.inside, "other.brep")
        Part.makeCircle(7).exportBrep(other)
        result = self.call("expression.set", {"bindings": [
            {"object": name, "property": "FileName", "expression": "<<%s>>" % other}]})
        self.assertEqual(result["bindings"][0]["value"], other)
        self.assertEqual(self.doc.getObject(name).FileName, other)

    def test_the_expression_engine_cannot_be_set_through_object_set(self):
        """Expressions go through expression.set, which checks file properties; ExpressionEngine is read-only here."""
        inside, name = self.curve_net()
        outside = os.path.join(self.outside, "net.brep")
        binding = [["FileName", "<<%s>>" % outside]]
        for value in (binding, repr(binding), "FileName"):
            with self.subTest(value=value):
                before = self.snapshot()
                err = self.call_error("object.set", {"object": name, "property": "ExpressionEngine", "value": value})
                self.assertEqual(err.code, "invalid_params", err.message)
                self.assertEqual(self.snapshot(), before)
                obj = self.doc.getObject(name)
                self.assertEqual((obj.ExpressionEngine, obj.FileName), ([], inside))

    def test_a_computed_expression_on_a_file_property_is_refused(self):
        inside, name = self.curve_net()
        before = self.snapshot()
        err = self.call_error("expression.set", {"bindings": [
            {"object": name, "property": "FileName", "expression": "%s.Label" % self.box.Name}]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.bindings[0].expression"))
        self.assertIn("literal", err.message)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.doc.getObject(name).FileName, inside)
