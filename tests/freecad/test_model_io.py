# SPDX-License-Identifier: LGPL-3.0-only
"""model.import / model.export: BREP, IGES, STEP and STEPZ, with the shared safe-write rules (wave 5, T4, S5)."""

import errno
import gzip
import json
import math
import os
import shutil
import stat
import tempfile
import zipfile
from unittest import mock

import FreeCAD as App
import Part

from freecad.maxfcagent import approval, schema
from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, GUI_REQUIRED, INVALID_PARAMS, ToolError
from freecad.maxfcagent.tools import model_io, safe_write

from _support import DocTestCase

BOX_VOLUME = 10 * 20 * 30
CYLINDER_VOLUME = math.pi * 4 * 4 * 12
FORMATS = (("brep", ".brep"), ("iges", ".igs"), ("step", ".step"), ("stepz", ".stpZ"))


class ModelIOTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix="maxfcagent-model-io-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, data=b"old contents"):
        path = self.path(name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def read(self, path):
        with open(path, "rb") as handle:
            return handle.read()

    def models(self):
        """A 10x20x30 box at (0, 0, 0) and a r4 h12 cylinder at (30, 0, 0), at the document root."""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height, box.Label = 10, 20, 30, "Main block"
        cylinder = self.doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius, cylinder.Height, cylinder.Label = 4, 12, "Pin"
        cylinder.Placement.Base = App.Vector(30, 0, 0)
        self.doc.recompute()
        return box.Name, cylinder.Name

    def nested(self):
        """PBox (10x10x10) in Body at (0, 50, 0) in App::Part Asm at (0, 0, 100): global box (0,50,100)-(10,60,110)."""
        asm = self.doc.addObject("App::Part", "Asm")
        asm.Placement.Base = App.Vector(0, 0, 100)
        body = self.doc.addObject("PartDesign::Body", "Body")
        asm.addObject(body)
        body.Placement.Base = App.Vector(0, 50, 0)
        box = self.doc.addObject("PartDesign::AdditiveBox", "PBox")
        body.addObject(box)
        self.doc.recompute()
        return body.Name, box.Name

    def reimport(self, path):
        """``(result, shapes)`` of importing ``path`` into a new document: the created objects with a shape."""
        name = self.call("document.create", {"name": "Reimport"})["document"]
        self.addCleanup(lambda: name in App.listDocuments() and App.closeDocument(name))
        result = self.call("model.import", {"document": name, "path": path})
        App.setActiveDocument(self.doc_name)  # document.create made the new one active
        doc = App.getDocument(name)
        shapes = [doc.getObject(o["name"]).Shape for o in result["objects"]
                  if o["type"] != "App::Part" and "shape" in o]  # not DXF's layer objects either
        return result, shapes

    def assertBox(self, shape, lo, hi, places=3):
        box = shape.BoundBox
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin], lo, places)
        self.assertVectorAlmostEqual([box.XMax, box.YMax, box.ZMax], hi, places)

    def assertRefused(self, tool, params, code=INVALID_PARAMS, path="params.path", words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before), err.message)
        if path is not None:
            self.assertEqual(err.details.get("path"), path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class RoundTripTest(ModelIOTestCase):
    def test_every_format_round_trips_volume_and_bounding_box(self):
        box, cylinder = self.models()
        for fmt, ext in FORMATS:
            with self.subTest(format=fmt):
                path = self.path("parts" + ext)
                result = self.call("model.export", {"objects": [box, cylinder], "path": path})
                self.assertEqual((result["format"], result["path"], result["objects"]), (fmt, path, [box, cylinder]))
                self.assertEqual(result["bytes"], os.path.getsize(path))
                self.assertGreater(result["bytes"], 0)
                self.assertEqual(result["bbox"], {"min": [0.0, -4.0, 0.0], "max": [34.0, 20.0, 30.0]})
                self.assertNotIn("verification", result)  # read-only on the document
                imported, shapes = self.reimport(path)
                self.assertEqual(imported["format"], fmt)
                self.assertAlmostEqual(sum(s.Volume for s in shapes), BOX_VOLUME + CYLINDER_VOLUME, delta=0.5)
                self.assertBox(Part.makeCompound(shapes), [0, -4, 0], [34, 20, 30])
                self.assertEqual(imported["verification"]["recompute"], "ok")
        self.assertEqual(sorted(os.listdir(self.dir)), sorted("parts" + ext for _, ext in FORMATS))

    def test_the_stepz_file_is_gzipped_step(self):
        box, _ = self.models()
        path = self.path("box.stpz")
        self.call("model.export", {"objects": [box], "path": path})
        with gzip.open(path, "rb") as handle:
            self.assertTrue(handle.read().startswith(b"ISO-10303-21;"))

    def test_step_keeps_the_object_labels(self):
        box, cylinder = self.models()
        path = self.path("named.step")
        self.call("model.export", {"objects": [box, cylinder], "path": path})
        result, _ = self.reimport(path)
        labels = [o["label"] for o in result["objects"]]
        self.assertIn("Main block", labels)
        self.assertIn("Pin", labels)

    def test_objects_in_a_body_and_an_app_part_export_with_their_container_placement(self):
        body, feature = self.nested()
        for fmt, ext in FORMATS:
            for ref in (body, feature):
                with self.subTest(format=fmt, object=ref):
                    path = self.path("%s%s" % (ref, ext))
                    result = self.call("model.export", {"objects": [ref], "path": path})
                    self.assertEqual(result["bbox"], {"min": [0.0, 50.0, 100.0], "max": [10.0, 60.0, 110.0]})
                    _, shapes = self.reimport(path)
                    self.assertBox(Part.makeCompound(shapes), [0, 50, 100], [10, 60, 110])

    def test_import_inserts_into_the_named_document_as_one_undo_step_and_keeps_the_active_one(self):
        box, _ = self.models()
        path = self.path("box.brep")
        self.call("model.export", {"objects": [box], "path": path})
        target = App.getDocument(self.call("document.create", {"name": "Target"})["document"])
        self.addCleanup(App.closeDocument, target.Name)
        App.setActiveDocument(self.doc.Name)
        result = self.call("model.import", {"document": target.Name, "path": path})
        self.assertEqual(App.ActiveDocument.Name, self.doc.Name)
        self.assertEqual(target.UndoCount, 1)
        [made] = result["objects"]
        obj = target.getObject(made["name"])
        self.assertEqual((made["label"], made["type"], obj.Label), ("box", "Part::Feature", "box"))
        self.assertAlmostEqual(made["shape"]["volume"], BOX_VOLUME, places=3)
        target.undo()
        self.assertEqual(target.Objects, [])


class ExportRulesTest(ModelIOTestCase):
    def test_an_existing_file_is_kept_without_overwrite_and_replaced_with_it(self):
        box, _ = self.models()
        path = self.write("box.step")
        self.assertRefused("model.export", {"objects": [box], "path": path}, words=("already exists", "overwrite"))
        self.assertEqual(self.read(path), b"old contents")
        result = self.call("model.export", {"objects": [box], "path": path, "overwrite": True})
        self.assertTrue(self.read(path).startswith(b"ISO-10303-21;"))
        self.assertEqual(result["bytes"], os.path.getsize(path))
        self.assertEqual(os.listdir(self.dir), ["box.step"])

    def test_symbolic_links_are_refused_dangling_or_not(self):
        box, _ = self.models()
        target = self.write("target.brep")
        for name, points_to in (("live.brep", target), ("dangling.brep", self.path("nowhere.brep"))):
            link = self.path(name)
            os.symlink(points_to, link)
            for overwrite in (False, True):
                with self.subTest(link=name, overwrite=overwrite):
                    params = {"objects": [box], "path": link, "overwrite": overwrite}
                    self.assertRefused("model.export", params, words=("symbolic link",))
        self.assertEqual(self.read(target), b"old contents")
        self.assertFalse(os.path.lexists(self.path("nowhere.brep")))
        self.assertEqual(sorted(os.listdir(self.dir)), ["dangling.brep", "live.brep", "target.brep"])

    def test_bad_paths_are_refused(self):
        box, _ = self.models()
        os.mkdir(self.path("folder.step"))
        for path, words in (
            ("box.step", ("absolute",)),
            (self.path("box.txt"), (".brep", ".step", ".stpz")),
            (self.path("box"), (".iges",)),
            (self.path("missing/box.step"), ("does not exist",)),
            (self.path("folder.step"), ("not a regular file",)),
        ):
            with self.subTest(path=path):
                self.assertRefused("model.export", {"objects": [box], "path": path, "overwrite": True}, words=words)
        self.assertEqual(os.listdir(self.dir), ["folder.step"])

    def test_objects_are_checked(self):
        self.models()
        group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        path = self.path("x.step")
        self.assertRefused("model.export", {"objects": ["Nope"], "path": path}, BAD_REFERENCE, "params.objects[0]")
        self.assertRefused("model.export", {"objects": ["Box", group.Name], "path": path}, BAD_REFERENCE,
                           "params.objects[1]", ("no shape",))  # fmt: skip
        self.assertRefused("model.export", {"objects": [], "path": path}, INVALID_PARAMS, "params.objects")
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_failing_exporter_leaves_no_file_and_the_old_one_intact(self):
        box, _ = self.models()

        def failing(path, items, final):
            with open(path, "wb") as handle:
                handle.write(b"ISO-10303-21; half")
            raise OSError("disk full")

        old = self.write("old.step")
        with mock.patch.dict(model_io.WRITERS, {"step": failing}):
            for path, overwrite in ((self.path("new.step"), False), (old, True)):
                with self.subTest(path=path):
                    err = self.assertRefused("model.export", {"objects": [box], "path": path, "overwrite": overwrite},
                                             EXECUTION_ERROR, None, ("disk full", "no file was written"))  # fmt: skip
                    self.assertIn(path, err.message)
        self.assertEqual(os.listdir(self.dir), ["old.step"])
        self.assertEqual(self.read(old), b"old contents")

    def test_an_exporter_that_writes_nothing_is_an_error(self):
        box, _ = self.models()
        with mock.patch.dict(model_io.WRITERS, {"brep": lambda path, items, final: None}):
            self.assertRefused("model.export", {"objects": [box], "path": self.path("empty.brep")}, EXECUTION_ERROR,
                               None, ("wrote no data",))  # fmt: skip
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_file_that_appears_during_the_write_is_never_replaced_without_overwrite(self):
        path = self.path("race.step")

        def write(temp):
            with open(temp, "wb") as handle:
                handle.write(b"new")
            with open(path, "wb") as handle:  # another program creates the target meanwhile
                handle.write(b"theirs")

        with self.assertRaises(ToolError) as cm:
            safe_write.write_atomic(path, write, False, "model.export")
        self.assertEqual(cm.exception.code, EXECUTION_ERROR)
        self.assertIn("already exists", cm.exception.message)
        self.assertEqual(self.read(path), b"theirs")
        self.assertEqual(os.listdir(self.dir), ["race.step"])


class ImportRulesTest(ModelIOTestCase):
    def test_bad_files_are_refused_and_the_document_is_unchanged(self):
        self.models()
        empty = self.write("empty.step", b"")
        cases = [
            ("box.step", ("absolute",)),
            (self.write("box.txt"), (".brep", ".step")),
            (self.path("missing.step"), ("does not exist",)),
            (empty, ("empty",)),
        ]
        for fmt, ext in FORMATS:
            cases.append((self.write("junk" + ext, b"this is not a model\n" * 20), ("readable", fmt.upper())))
        os.symlink(self.write("real.txt"), self.path("alias.step"))
        cases.append((self.path("alias.step"), ("resolves to",)))
        for path, words in cases:
            with self.subTest(path=path):
                self.assertRefused("model.import", {"path": path}, words=words)

    def test_a_valid_file_without_shapes_is_refused(self):
        self.models()
        path = self.path("nothing.brep")
        Part.Compound([]).exportBrep(path)
        self.assertRefused("model.import", {"path": path}, words=("no shape",))


class SafeWriteTest(ModelIOTestCase):
    def write_with(self, path, overwrite=False, data=b"new data"):
        def write(temp):
            with open(temp, "wb") as handle:
                handle.write(data)

        return safe_write.write_atomic(path, write, overwrite, "model.export")

    def umask(self, mask):
        self.addCleanup(os.umask, os.umask(mask))

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_a_new_file_gets_the_mode_the_umask_allows(self):
        box, _ = self.models()
        for mask, mode in ((0o077, 0o600), (0o002, 0o664)):
            self.umask(mask)
            for fmt, ext in FORMATS:
                with self.subTest(umask=oct(mask), format=fmt):
                    path = self.path("new-%o%s" % (mask, ext))
                    self.call("model.export", {"objects": [box], "path": path})
                    self.assertEqual(oct(self.mode(path)), oct(mode))

    def test_an_overwrite_keeps_the_mode_of_the_replaced_file(self):
        box, _ = self.models()
        self.umask(0o022)
        for fmt, ext in FORMATS:
            with self.subTest(format=fmt):
                path = self.write("private" + ext)
                os.chmod(path, 0o600)
                self.call("model.export", {"objects": [box], "path": path, "overwrite": True})
                self.assertNotEqual(self.read(path), b"old contents")
                self.assertEqual(oct(self.mode(path)), oct(0o600))

    def test_without_hard_links_a_new_file_is_placed_and_an_existing_one_never_replaced(self):
        for code in (errno.EPERM, errno.EOPNOTSUPP, errno.EMLINK):
            with self.subTest(errno=errno.errorcode[code]), mock.patch("os.link", side_effect=OSError(code, "no")):
                path = self.path("new-%d.step" % code)
                self.assertEqual(self.write_with(path), len(b"new data"))
                self.assertEqual(self.read(path), b"new data")
                race = self.path("race-%d.step" % code)

                def write(temp):
                    with open(temp, "wb") as handle:
                        handle.write(b"new")
                    with open(race, "wb") as handle:  # another program creates the target meanwhile
                        handle.write(b"theirs")

                with self.assertRaises(ToolError) as cm:
                    safe_write.write_atomic(race, write, False, "model.export")
                self.assertEqual(cm.exception.code, EXECUTION_ERROR)
                self.assertIn("already exists", cm.exception.message)
                self.assertEqual(self.read(race), b"theirs")
        self.assertEqual(sorted(os.listdir(self.dir)), sorted("%s-%d.step" % (n, c) for n in ("new", "race")
                                                              for c in (errno.EPERM, errno.EOPNOTSUPP, errno.EMLINK)))

    def test_without_hard_links_a_failed_placement_leaves_no_file(self):
        path = self.path("failed.step")
        with mock.patch("os.link", side_effect=OSError(errno.EPERM, "no")), \
                mock.patch("os.replace", side_effect=OSError(errno.EIO, "Input/output error")):
            with self.assertRaises(ToolError) as cm:
                self.write_with(path)
        self.assertEqual(cm.exception.code, EXECUTION_ERROR)
        for word in (path, "Input/output error", "no file was written"):
            self.assertIn(word, cm.exception.message)
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_directory_that_cannot_be_written_names_the_users_path(self):
        box, _ = self.models()
        locked = self.path("locked")
        os.mkdir(locked)
        os.chmod(locked, 0o555)
        self.addCleanup(os.chmod, locked, 0o755)
        path = os.path.join(locked, "box.step")
        err = self.assertRefused("model.export", {"objects": [box], "path": path}, EXECUTION_ERROR, None,
                                 (path, "cannot write", "no file was written"))  # fmt: skip
        self.assertNotIn(".box.step.", err.message)
        self.assertEqual(os.listdir(locked), [])

    def test_a_symlink_to_a_directory_and_a_fifo_are_refused_even_with_overwrite(self):
        box, _ = self.models()
        os.mkdir(self.path("dir"))
        os.symlink(self.path("dir"), self.path("todir.step"))
        os.mkfifo(self.path("pipe.step"))
        for name, words in (("todir.step", ("symbolic link",)), ("pipe.step", ("not a regular file",))):
            with self.subTest(target=name):
                params = {"objects": [box], "path": self.path(name), "overwrite": True}
                self.assertRefused("model.export", params, words=words)
        self.assertEqual(sorted(os.listdir(self.dir)), ["dir", "pipe.step", "todir.step"])
        self.assertEqual(os.listdir(self.path("dir")), [])

    def test_a_refused_overwrite_keeps_the_files_mode_time_and_size(self):
        box, _ = self.models()
        path = self.write("kept.step")
        os.chmod(path, 0o640)
        os.utime(path, ns=(10**18, 10**18))
        before = os.stat(path)
        self.assertRefused("model.export", {"objects": [box], "path": path}, words=("already exists",))
        after = os.stat(path)
        for attr in ("st_mode", "st_mtime_ns", "st_size", "st_ino"):
            self.assertEqual(getattr(after, attr), getattr(before, attr), attr)


class ExportDocumentTest(ModelIOTestCase):
    def test_export_opens_no_document_and_keeps_the_active_one(self):
        box, _ = self.models()
        user = App.newDocument("Model")
        self.addCleanup(lambda: "Model" in App.listDocuments() and App.closeDocument("Model"))
        user.addObject("Part::Box", "Mine")
        user.recompute()
        for active in (self.doc.Name, "Model", None):
            if active:
                App.setActiveDocument(active)
            else:  # 26.3 has no active document once the active one is closed
                App.closeDocument(App.newDocument("Closed").Name)
            self.assertEqual(App.ActiveDocument and App.ActiveDocument.Name, active)
            for fmt, ext in FORMATS:
                with self.subTest(active=active, format=fmt):
                    documents = sorted(App.listDocuments())
                    self.call("model.export", {"document": self.doc.Name, "objects": [box],
                                               "path": self.path("%s%s" % (active, ext))})  # fmt: skip
                    self.assertEqual(sorted(App.listDocuments()), documents)
                    self.assertEqual(App.ActiveDocument and App.ActiveDocument.Name, active)
        self.assertEqual([o.Name for o in user.Objects], ["Mine"])

    def test_upper_case_extensions_round_trip(self):
        box, cylinder = self.models()
        for fmt, ext in (("step", ".STEP"), ("step", ".STP"), ("iges", ".IGS"), ("iges", ".IGES"),
                         ("brep", ".BREP"), ("brep", ".BRP"), ("stepz", ".STPZ")):  # fmt: skip
            with self.subTest(extension=ext):
                path = self.path("upper" + ext)
                self.assertEqual(self.call("model.export", {"objects": [box, cylinder], "path": path})["format"], fmt)
                imported, shapes = self.reimport(path)
                self.assertEqual(imported["format"], fmt)
                self.assertAlmostEqual(sum(s.Volume for s in shapes), BOX_VOLUME + CYLINDER_VOLUME, delta=0.5)
                self.assertBox(Part.makeCompound(shapes), [0, -4, 0], [34, 20, 30])

    def test_the_stepz_header_names_the_step_file_not_the_temp_file(self):
        box, _ = self.models()
        path = self.path("box.stpz")
        self.call("model.export", {"objects": [box], "path": path})
        data = self.read(path)
        self.assertTrue(data[3] & gzip.FNAME)
        self.assertEqual(data[10 : data.index(b"\0", 10)], b"box.step")

    def test_app_parts_and_nested_app_parts_export_in_document_coordinates(self):
        outer = self.doc.addObject("App::Part", "Outer")
        outer.Placement.Base = App.Vector(0, 0, 100)
        inner = self.doc.addObject("App::Part", "Inner")
        inner.Placement.Base = App.Vector(0, 50, 0)
        outer.addObject(inner)
        box = self.doc.addObject("Part::Box", "Cube")
        inner.addObject(box)
        self.doc.recompute()
        for fmt, ext in FORMATS:
            for ref in (outer.Name, inner.Name, box.Name):
                with self.subTest(format=fmt, object=ref):
                    path = self.path("%s%s" % (ref, ext))
                    result = self.call("model.export", {"objects": [ref], "path": path})
                    self.assertEqual(result["bbox"], {"min": [0.0, 50.0, 100.0], "max": [10.0, 60.0, 110.0]})
                    _, shapes = self.reimport(path)
                    self.assertBox(Part.makeCompound(shapes), [0, 50, 100], [10, 60, 110])


class StepzReadTest(ModelIOTestCase):
    def step_data(self):
        box, _ = self.models()
        path = self.path("source.step")
        self.call("model.export", {"objects": [box], "path": path})
        data = self.read(path)
        os.remove(path)
        return data

    def archive(self, name, members):
        path = self.path(name)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for member, data in members:
                archive.writestr(zipfile.ZipInfo(member) if member.endswith("/") else member, data)
        return path

    def test_a_zip_with_a_folder_a_readme_and_a_step_imports(self):
        members = [("docs/", b""), ("README.txt", b"read me"), ("docs/part.STP", self.step_data())]
        path = self.archive("pack.stpz", members)
        _, shapes = self.reimport(path)
        self.assertAlmostEqual(sum(s.Volume for s in shapes), BOX_VOLUME, delta=0.5)

    def test_a_zip_of_two_steps_imports_as_one_undo_step(self):
        data = self.step_data()
        path = self.archive("two.stpz", [("a.step", data), ("b.stp", data)])
        before = self.snapshot()
        result = self.call("model.import", {"path": path})
        shapes = [self.shape(o["name"]) for o in result["objects"] if o["type"] != "App::Part"]
        self.assertAlmostEqual(sum(s.Volume for s in shapes), 2 * BOX_VOLUME, delta=0.5)
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before[0])

    def test_a_zip_without_a_step_file_is_refused(self):
        path = self.archive("none.stpz", [("docs/", b""), ("README.txt", b"read me")])
        self.assertRefused("model.import", {"path": path}, words=(path, "no .step or .stp file"))

    def test_too_many_zip_entries_are_refused_before_reading(self):
        data = self.step_data()
        path = self.archive("many.stpz", [("a.step", data), ("b.step", data), ("c.step", data)])
        with mock.patch.object(model_io, "STEPZ_MAX_ENTRIES", 2), \
                mock.patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("read")):
            self.assertRefused("model.import", {"path": path}, words=(path, "3 entries", "at most 2"))

    def test_a_zip_entry_declared_over_the_limit_is_refused_before_reading(self):
        path = self.archive("big.stpz", [("big.step", b"x" * 5000)])
        with mock.patch.object(model_io, "STEPZ_MAX_BYTES", 1000), \
                mock.patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("read")):
            self.assertRefused("model.import", {"path": path}, words=(path, "more than 1000 bytes"))

    def test_a_gzip_over_the_limit_is_refused_without_reading_it_all(self):
        path = self.path("big.stpz")
        with gzip.open(path, "wb") as handle:
            handle.write(bytes(8 << 20))
        sizes, read = [], gzip.GzipFile.read

        def counting(handle, size=-1):
            data = read(handle, size)
            sizes.append(len(data))
            return data

        with mock.patch.object(model_io, "STEPZ_MAX_BYTES", 1 << 20), \
                mock.patch.object(gzip.GzipFile, "read", counting):
            self.assertRefused("model.import", {"path": path}, words=(path, "more than %d bytes" % (1 << 20)))
        self.assertLess(sum(sizes), 2 << 20)

    def test_an_unreadable_step_inside_a_stpz_names_the_users_file(self):
        path = self.path("junk.stpz")
        with gzip.open(path, "wb") as handle:
            handle.write(b"this is not a model\n" * 20)
        err = self.assertRefused("model.import", {"path": path}, words=(path, "STEPZ"))
        self.assertNotIn("maxfcagent-stepz", err.message)


class CatalogTest(ModelIOTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (("model.import", "import step iges brep file"),
                            ("model.export", "export step iges brep file"),
                            ("model.export", "export stl obj 3mf mesh file"),
                            ("model.import", "import dxf svg file")):  # fmt: skip
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])


# --- T5: mesh formats, DXF, SVG and glTF (S5, S8) ------------------------------------------------------------------

MESH_FORMATS = (("stl", ".stl"), ("ast", ".ast"), ("bms", ".bms"), ("obj", ".obj"), ("off", ".off"),
                ("ply", ".ply"), ("smf", ".smf"), ("3mf", ".3mf"))  # fmt: skip
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'
       '<rect x="10" y="10" width="30" height="20"/>'
       '<path d="M 50 10 L 90 10 L 70 40 Z" fill="none" stroke="black"/></svg>')  # fmt: skip


class MeshFormatsTest(ModelIOTestCase):
    def meshes(self):
        """Mesh::Features: a 10x20x30 box at (0, 0, 0) and a r4 h12 cylinder moved to (30, 0, 0)."""
        import Mesh
        import MeshPart

        box = self.doc.addObject("Mesh::Feature", "BoxMesh")
        box.Mesh = MeshPart.meshFromShape(Shape=Part.makeBox(10, 20, 30), LinearDeflection=0.1)
        cylinder = self.doc.addObject("Mesh::Feature", "PinMesh")
        cylinder.Mesh = Mesh.Mesh(MeshPart.meshFromShape(Shape=Part.makeCylinder(4, 12), LinearDeflection=0.1))
        cylinder.Placement.Base = App.Vector(30, 0, 0)
        self.doc.recompute()
        return box, cylinder

    def mesh_import(self, path):
        """``(result, meshes)`` of importing ``path`` into a new document."""
        name = self.call("document.create", {"name": "Reimport"})["document"]
        self.addCleanup(lambda: name in App.listDocuments() and App.closeDocument(name))
        result = self.call("model.import", {"document": name, "path": path})
        App.setActiveDocument(self.doc_name)
        doc = App.getDocument(name)
        return result, [doc.getObject(o["name"]).Mesh for o in result["objects"]]

    def assertMeshBox(self, meshes, lo, hi, delta=0.05):
        """Within ``delta``: a tessellated circle lies inside the true one."""
        box = App.BoundBox()
        for mesh in meshes:
            box.add(mesh.BoundBox)
        self.assertBboxDict({"min": [box.XMin, box.YMin, box.ZMin], "max": [box.XMax, box.YMax, box.ZMax]}, lo, hi,
                            delta)  # fmt: skip

    def assertBboxDict(self, bbox, lo, hi, delta=0.05):
        for got, wanted in zip(bbox["min"] + bbox["max"], lo + hi):
            self.assertAlmostEqual(got, wanted, delta=delta, msg=bbox)

    def test_every_mesh_format_round_trips_facets_volume_and_bounding_box(self):
        box, cylinder = self.meshes()
        facets = box.Mesh.CountFacets + cylinder.Mesh.CountFacets
        volume = box.Mesh.Volume + cylinder.Mesh.Volume
        for fmt, ext in MESH_FORMATS:
            with self.subTest(format=fmt):
                path = self.path("meshes" + ext)
                result = self.call("model.export", {"objects": [box.Name, cylinder.Name], "path": path})
                self.assertEqual((result["format"], result["objects"], result["facets"]),
                                 (fmt, [box.Name, cylinder.Name], facets))  # fmt: skip
                self.assertEqual(result["bytes"], os.path.getsize(path))
                self.assertBboxDict(result["bbox"], [0, -4, 0], [34, 20, 30])
                imported, meshes = self.mesh_import(path)
                self.assertEqual(imported["format"], fmt)
                self.assertEqual({o["type"] for o in imported["objects"]}, {"Mesh::Feature"})
                self.assertEqual(len(meshes), 2 if fmt == "obj" else 1)  # OBJ keeps one group per object
                self.assertEqual(sum(o["mesh"]["facets"] for o in imported["objects"]), facets)
                self.assertAlmostEqual(sum(m.Volume for m in meshes), volume, delta=0.01)
                self.assertMeshBox(meshes, [0, -4, 0], [34, 20, 30])
        self.assertEqual(sorted(os.listdir(self.dir)), sorted("meshes" + ext for _, ext in MESH_FORMATS))

    def test_stl_is_binary_by_default_and_ascii_on_request(self):
        box, _ = self.meshes()
        binary, ascii = self.path("binary.stl"), self.path("ascii.stl")
        self.call("model.export", {"objects": [box.Name], "path": binary})
        self.call("model.export", {"objects": [box.Name], "path": ascii, "ascii": True})
        self.assertFalse(self.read(binary).startswith(b"solid"))
        self.assertTrue(self.read(ascii).startswith(b"solid"))
        for path in (binary, ascii):
            _, [mesh] = self.mesh_import(path)
            self.assertEqual(mesh.CountFacets, box.Mesh.CountFacets)

    def test_amf_is_written_but_not_read(self):
        box, _ = self.meshes()
        path = self.path("box.amf")
        result = self.call("model.export", {"objects": [box.Name], "path": path})
        self.assertEqual(result["format"], "amf")
        self.assertTrue(self.read(path).startswith(b"PK"))  # a compressed AMF file
        self.assertRefused("model.import", {"path": path}, words=(".stl", ".dxf"))

    def test_part_objects_are_tessellated_with_the_deflection_settings(self):
        box, cylinder = self.models()
        coarse = self.call("model.export", {"objects": [cylinder], "path": self.path("coarse.stl"),
                                            "linear_deflection": 1, "angular_deflection": 60})  # fmt: skip
        fine = self.call("model.export", {"objects": [cylinder], "path": self.path("fine.stl"),
                                          "linear_deflection": 0.01})  # fmt: skip
        self.assertLess(coarse["facets"], fine["facets"])
        self.assertEqual((coarse["tessellation"]["linear_deflection"], coarse["tessellation"]["angular_deflection"]),
                         (1, 60))  # fmt: skip
        self.assertEqual(fine["tessellation"]["linear_deflection"], 0.01)
        meshes = [self.mesh_import(self.path(name + ".stl"))[1][0] for name in ("coarse", "fine")]
        self.assertLess(meshes[0].Volume, meshes[1].Volume)
        self.assertAlmostEqual(meshes[1].Volume, CYLINDER_VOLUME, delta=CYLINDER_VOLUME * 0.005)
        self.assertMeshBox(meshes[1:], [26, -4, 0], [34, 4, 12])
        mixed = self.call("model.export", {"objects": [box, cylinder], "path": self.path("mixed.3mf")})
        self.assertBboxDict(mixed["bbox"], [0, -4, 0], [34, 20, 30])

    def test_part_and_mesh_objects_export_together(self):
        box, _ = self.models()
        _, mesh = self.meshes()
        result = self.call("model.export", {"objects": [box, mesh.Name], "path": self.path("mixed.obj")})
        _, meshes = self.mesh_import(self.path("mixed.obj"))
        self.assertEqual(len(meshes), 2)
        self.assertEqual(sum(m.CountFacets for m in meshes), result["facets"])
        self.assertAlmostEqual(sum(m.Volume for m in meshes), BOX_VOLUME + mesh.Mesh.Volume, delta=0.5)

    def test_bad_mesh_settings_are_refused_and_write_nothing(self):
        box, _ = self.models()
        for extra, path, field, words in (
            ({"linear_deflection": 0}, "a.stl", "params.linear_deflection", ("> 0",)),
            ({"angular_deflection": 200}, "a.stl", "params.angular_deflection", ("180",)),
            ({"linear_deflection": 0.5}, "a.step", "params.linear_deflection", ("mesh format",)),
            ({"ascii": True}, "a.obj", "params.ascii", (".stl",)),
            ({"ascii": True}, "a.step", "params.ascii", (".stl",)),
        ):
            with self.subTest(extra=extra, path=path):
                params = dict(extra, objects=[box], path=self.path(path))
                self.assertRefused("model.export", params, path=field, words=words)
        self.assertEqual(os.listdir(self.dir), [])

    def test_objects_in_containers_export_with_their_global_placement(self):
        body, feature = self.nested()
        asm = self.doc.getObject("Asm")
        mesh, _ = self.meshes()
        mesh.Placement.Base = App.Vector(0, 50, 0)
        asm.addObject(mesh)
        self.doc.recompute()
        for ref, hi in ((body, [10, 60, 110]), (feature, [10, 60, 110]), (mesh.Name, [10, 70, 130])):
            for fmt, ext in (("stl", ".stl"), ("3mf", ".3mf")):
                with self.subTest(object=ref, format=fmt):
                    path = self.path(ref + ext)
                    result = self.call("model.export", {"objects": [ref], "path": path})
                    self.assertEqual(result["bbox"], {"min": [0.0, 50.0, 100.0], "max": [float(v) for v in hi]})
                    _, meshes = self.mesh_import(path)
                    self.assertMeshBox(meshes, [0, 50, 100], hi)

    def test_import_is_one_undo_step_and_summarises_the_mesh(self):
        box, _ = self.meshes()
        path = self.path("one.stl")
        self.call("model.export", {"objects": [box.Name], "path": path})
        before = self.snapshot()
        result = self.call("model.import", {"path": path})
        [made] = result["objects"]
        self.assertEqual((made["type"], made["label"]), ("Mesh::Feature", "one"))
        self.assertEqual(made["mesh"]["facets"], box.Mesh.CountFacets)
        self.assertAlmostEqual(made["mesh"]["volume"], BOX_VOLUME, places=3)
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before[0])

    def test_upper_case_mesh_extensions_round_trip(self):
        box, _ = self.meshes()
        for fmt, ext in (("stl", ".STL"), ("obj", ".OBJ"), ("3mf", ".3MF"), ("ply", ".Ply")):
            with self.subTest(extension=ext):
                path = self.path("upper" + ext)
                self.assertEqual(self.call("model.export", {"objects": [box.Name], "path": path})["format"], fmt)
                imported, meshes = self.mesh_import(path)
                self.assertEqual(imported["format"], fmt)
                self.assertEqual(sum(m.CountFacets for m in meshes), box.Mesh.CountFacets)

    def test_unreadable_mesh_files_are_refused_and_the_document_is_unchanged(self):
        self.meshes()
        for fmt, ext in MESH_FORMATS:
            with self.subTest(format=fmt):
                path = self.write("junk" + ext, b"this is not a model\n" * 20)
                self.assertRefused("model.import", {"path": path}, words=("readable", fmt.upper()))

    def test_a_mesh_cannot_go_to_a_shape_format(self):
        box, _ = self.meshes()
        for ext in (".step", ".dxf"):
            with self.subTest(extension=ext):
                self.assertRefused("model.export", {"objects": [box.Name], "path": self.path("m" + ext)},
                                   BAD_REFERENCE, "params.objects[0]", ("part.from_mesh",))  # fmt: skip
        self.assertEqual(os.listdir(self.dir), [])


class DxfSvgTest(ModelIOTestCase):
    def sketch(self):
        """A 40x20 rectangle and a r5 circle at (20, 10) in a sketch, in a Body moved to (0, 0, 10)."""
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.Placement.Base = App.Vector(0, 0, 10)
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        points = [App.Vector(0, 0, 0), App.Vector(40, 0, 0), App.Vector(40, 20, 0), App.Vector(0, 20, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 4]))
        sketch.addGeometry(Part.Circle(App.Vector(20, 10, 0), App.Vector(0, 0, 1), 5))
        self.doc.recompute()
        return sketch.Name

    def test_a_sketch_round_trips_through_dxf_in_document_coordinates(self):
        sketch = self.sketch()
        path = self.path("plate.dxf")
        result = self.call("model.export", {"objects": [sketch], "path": path})
        self.assertEqual((result["format"], result["bytes"]), ("dxf", os.path.getsize(path)))
        self.assertEqual(result["bbox"], {"min": [0.0, 0.0, 10.0], "max": [40.0, 20.0, 10.0]})
        imported, shapes = self.reimport(path)
        self.assertEqual(imported["format"], "dxf")
        edges = [e for s in shapes for e in s.Edges]
        self.assertEqual(len(edges), 5)
        self.assertEqual(sorted(type(e.Curve).__name__ for e in edges), ["Circle"] + ["Line"] * 4)
        self.assertBox(Part.makeCompound(shapes), [0, 0, 10], [40, 20, 10])

    def test_a_sketch_has_no_faces_for_a_mesh_format(self):
        sketch = self.sketch()
        self.assertRefused("model.export", {"objects": [sketch], "path": self.path("plate.stl")}, BAD_REFERENCE,
                           "params.objects[0]", ("no faces to mesh",))  # fmt: skip
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_solid_goes_to_dxf_as_its_edges(self):
        box, _ = self.models()
        path = self.path("box.dxf")
        self.call("model.export", {"objects": [box], "path": path})
        _, shapes = self.reimport(path)
        self.assertEqual(sum(len(s.Faces) for s in shapes), 0)
        self.assertGreaterEqual(sum(len(s.Edges) for s in shapes), 12)
        self.assertBox(Part.makeCompound(shapes), [0, 0, 0], [10, 20, 30])

    def test_dxf_import_is_one_undo_step(self):
        sketch = self.sketch()
        path = self.path("plate.dxf")
        self.call("model.export", {"objects": [sketch], "path": path})
        before = self.snapshot()
        self.call("model.import", {"path": path})
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before[0])

    def test_svg_import_gives_part_shapes_with_y_mirrored(self):
        path = self.write("drawing.svg", SVG.encode())
        before = self.snapshot()
        result = self.call("model.import", {"path": path})
        self.assertEqual(result["format"], "svg")
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        shapes = [self.shape(o["name"]) for o in result["objects"]]
        self.assertEqual(sorted(len(s.Edges) for s in shapes), [3, 4])
        self.assertBox(Part.makeCompound(shapes), [10, -40, 0], [90, -10, 0])

    def test_unreadable_dxf_and_svg_files_are_refused(self):
        self.models()
        for fmt in ("dxf", "svg"):
            with self.subTest(format=fmt):
                path = self.write("junk." + fmt, b"this is not a model\n" * 20)
                self.assertRefused("model.import", {"path": path}, words=("readable", fmt.upper()))
        empty = self.write("empty.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        self.assertRefused("model.import", {"path": empty}, words=("no shape",))

    def test_svg_is_import_only(self):
        box, _ = self.models()
        self.assertRefused("model.export", {"objects": [box], "path": self.path("box.svg")}, words=(".dxf",))
        self.assertEqual(os.listdir(self.dir), [])


class GltfTest(ModelIOTestCase):
    def test_without_the_gui_gltf_is_refused_and_nothing_changes(self):
        box, _ = self.models()
        for ext in (".gltf", ".glb", ".GLB"):
            with self.subTest(extension=ext):
                path = self.path("box" + ext)
                err = self.assertRefused("model.export", {"objects": [box], "path": path}, GUI_REQUIRED, None,
                                         ("GUI", "glTF"))  # fmt: skip
                self.assertIn("nothing was written", err.message)
                source = self.write("model" + ext, b"glTF")
                err = self.assertRefused("model.import", {"path": source}, GUI_REQUIRED, None, ("GUI", "glTF"))
                self.assertIn("nothing was changed", err.message)
                os.remove(source)
        self.assertEqual(os.listdir(self.dir), [])

    def with_gui(self):
        calls = []

        def export(objects, path):
            calls.append(("export", [(o.Label, o.Shape.BoundBox) for o in objects], path))
            with open(path, "wb") as handle:
                handle.write(b"glTF")

        def insert(path, name):
            calls.append(("insert", path, name))
            feature = App.getDocument(name).addObject("Part::Feature", "Imported")
            feature.Shape = Part.makeBox(1, 2, 3)

        gui = mock.Mock(export=export, insert=insert)
        self.ask = mock.Mock(return_value=approval.ONCE)
        for patch in (mock.patch.object(App, "GuiUp", 1), mock.patch.dict("sys.modules", {"ImportGui": gui}),
                      mock.patch.object(approval, "ask", self.ask)):
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def test_with_the_gui_gltf_goes_through_importgui_and_the_safe_write(self):
        body, _ = self.nested()
        calls = self.with_gui()
        path = self.path("asm.glb")
        result = self.call("model.export", {"objects": [body], "path": path})
        self.assertEqual((result["format"], result["bytes"]), ("gltf", 4))
        self.assertEqual([call.args[:3] for call in self.ask.call_args_list],
                         [(os.path.realpath(path), os.path.realpath(self.dir), True)])
        [(kind, objects, temp)] = calls
        self.assertEqual(kind, "export")
        self.assertNotEqual(temp, path)
        self.assertTrue(temp.endswith(".glb"))
        [(label, box)] = objects
        self.assertEqual(label, "Body")
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin], [0, 50, 100])
        self.assertEqual((os.listdir(self.dir), self.read(path)), (["asm.glb"], b"glTF"))
        before = self.snapshot()
        result = self.call("model.import", {"path": path})
        self.assertEqual(calls[1], ("insert", path, self.doc.Name))
        self.assertEqual([o["type"] for o in result["objects"]], ["Part::Feature"])
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
