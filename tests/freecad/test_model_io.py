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

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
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
        shapes = [doc.getObject(o["name"]).Shape for o in result["objects"] if o["type"] != "App::Part"]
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
                            ("model.export", "export step iges brep file")):  # fmt: skip
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
