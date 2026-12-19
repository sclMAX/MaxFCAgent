# SPDX-License-Identifier: LGPL-3.0-only
"""assembly.* (wave 6 T3, S6): BOM, snapshots and ASMT export."""

import json
import os
import shutil
import tempfile

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase


class OutputTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")
        self.doc.addObject("Part::Cylinder", "Cylinder")
        self.doc.recompute()
        self.asm = self.call("assembly.create", {})["name"]
        self.parts = [self.call("assembly.insert_link", {"assembly": self.asm, "object": o})["name"]
                      for o in ("Box", "Box", "Cylinder")]  # fmt: skip
        self.dir = tempfile.mkdtemp(prefix="maxfcagent-asmt-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def files(self):
        """{name: contents} of the temp directory, symbolic links as ("link", target)."""
        found = {}
        for name in sorted(os.listdir(self.dir)):
            path = self.path(name)
            if os.path.islink(path):
                found[name] = ("link", os.readlink(path))
            else:
                with open(path, "rb") as handle:
                    found[name] = handle.read()
        return found

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, err.details.get("path"), self.snapshot()), (code, path, before), err.message)
        return err


class BomTest(OutputTestCase):
    def test_create_with_options_lists_names_and_quantities(self):
        before = self.snapshot()
        params = {"assembly": self.asm, "columns": ["Index", "Name", "Quantity"], "detail_parts": False,
                  "detail_sub_assemblies": False, "only_parts": False}  # fmt: skip
        result = self.call("assembly.bom_create", params)
        bom = self.doc.getObject(result["name"])
        self.assertEqual(bom.TypeId, "Assembly::BomObject")
        self.assertIn("Assembly::BomGroup", [o.TypeId for o in bom.InList])
        self.assertEqual((bom.columnsNames, bom.detailParts, bom.detailSubAssemblies, bom.onlyParts),
                         (["Index", "Name", "Quantity"], False, False, False))  # fmt: skip
        self.assertEqual(result["header"], ["Index", "Name", "Quantity"])
        self.assertEqual(result["rows"], [["1", "Box", 2], ["2", "Cylinder", 1]])
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        read_before = self.snapshot()
        read = self.call("assembly.bom_read", {"bom": result["name"]})
        self.assertEqual(self.snapshot(), read_before)
        self.assertEqual((read["header"], read["rows"]), (result["header"], result["rows"]))
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before[0])

    def test_default_columns_are_every_bom_column(self):
        result = self.call("assembly.bom_create", {"assembly": self.asm})
        self.assertEqual(result["header"], ["Index", "Name", "Description", "File Name", "Quantity"])
        self.assertEqual([(r[1], r[4]) for r in result["rows"]], [("Box", 2), ("Cylinder", 1)])

    def test_only_parts_lists_app_parts_and_not_solids(self):
        self.call("assembly.new_part", {"assembly": self.asm, "name": "Bracket"})
        result = self.call("assembly.bom_create", {"assembly": self.asm, "columns": ["Name"], "only_parts": True})
        self.assertEqual(result["rows"], [["Bracket"]])

    def test_bad_options_are_refused_and_the_document_is_unchanged(self):
        for columns, path in ((["Name", "Price"], "params.columns[1]"), (["Name", "Name"], "params.columns"),
                              ([], "params.columns")):  # fmt: skip
            with self.subTest(columns=columns):
                err = self.refused("assembly.bom_create", {"assembly": self.asm, "columns": columns},
                                   "invalid_params", path)  # fmt: skip
                if columns == ["Name", "Price"]:
                    self.assertIn("Quantity", err.message)
        self.refused("assembly.bom_create", {"assembly": "Box"}, "bad_reference", "params.assembly")

    def test_read_refuses_what_is_not_a_bom(self):
        self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        for ref in ("Sheet", "Nope"):
            with self.subTest(ref=ref):
                self.refused("assembly.bom_read", {"bom": ref}, "bad_reference", "params.bom")


class SnapshotTest(OutputTestCase):
    def test_restore_brings_the_parts_back_and_undo_returns_them(self):
        result = self.call("assembly.snapshot_create", {"assembly": self.asm, "label": "Home"})
        snap = self.doc.getObject(result["name"])
        self.assertEqual((snap.Label, result["components"]), ("Home", self.parts))
        self.assertIn("Assembly::SnapshotGroup", [o.TypeId for o in snap.InList])
        link = self.doc.getObject(self.parts[2])
        link.Placement.Base = App.Vector(99, 0, 0)
        self.doc.recompute()
        result = self.call("assembly.snapshot_restore", {"assembly": self.asm, "snapshot": "Home"})
        self.assertEqual(result["restored"], self.parts)
        self.assertEqual(result["solve"]["code"], 0)
        self.assertAlmostEqual(link.Placement.Base.Length, 0)
        self.doc.undo()
        self.assertAlmostEqual(link.Placement.Base.x, 99)

    def test_undo_of_create_removes_the_snapshot(self):
        before = self.snapshot()[0]
        name = self.call("assembly.snapshot_create", {"assembly": self.asm})["name"]
        self.assertIn(name, self.snapshot()[0])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)

    def test_restore_refuses_an_unknown_snapshot(self):
        self.refused("assembly.snapshot_restore", {"assembly": self.asm, "snapshot": "Nope"}, "bad_reference",
                     "params.snapshot")  # fmt: skip
        self.refused("assembly.snapshot_restore", {"assembly": self.asm, "snapshot": self.parts[0]}, "bad_reference",
                     "params.snapshot")  # fmt: skip


class ExportTest(OutputTestCase):
    def test_export_writes_an_asmt_file_and_leaves_the_document_unchanged(self):
        before = self.snapshot()
        path = self.path("robot.asmt")
        result = self.call("assembly.export_asmt", {"assembly": self.asm, "path": path})
        data = self.files()["robot.asmt"]
        self.assertTrue(data.startswith(b"OndselSolver"))
        self.assertEqual((result["path"], result["bytes"]), (path, len(data)))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.files()), ["robot.asmt"])  # no temp file left

    def test_refusals_leave_every_file_as_it_was(self):
        with open(self.path("old.asmt"), "wb") as handle:
            handle.write(b"old contents")
        os.symlink(self.path("old.asmt"), self.path("alias.asmt"))
        os.symlink(self.path("missing.asmt"), self.path("dangling.asmt"))
        before = self.files()
        for path, overwrite in (("robot.asmt", False), (self.path("robot.txt"), False),
                                (self.path("nodir/robot.asmt"), False), (self.path("old.asmt"), False),
                                (self.path("alias.asmt"), True), (self.path("dangling.asmt"), True)):  # fmt: skip
            with self.subTest(path=path):
                self.refused("assembly.export_asmt", {"assembly": self.asm, "path": path, "overwrite": overwrite},
                             "invalid_params", "params.path")  # fmt: skip
                self.assertEqual(self.files(), before)

    def test_overwrite_replaces_an_existing_file(self):
        path = self.path("old.asmt")
        with open(path, "wb") as handle:
            handle.write(b"old contents")
        result = self.call("assembly.export_asmt", {"assembly": self.asm, "path": path, "overwrite": True})
        data = self.files()["old.asmt"]
        self.assertTrue(data.startswith(b"OndselSolver"))
        self.assertEqual(result["bytes"], len(data))


class CatalogTest(OutputTestCase):
    def test_examples_match_their_schemas(self):
        for tool in ("assembly.bom_create", "assembly.bom_read", "assembly.snapshot_create",
                     "assembly.snapshot_restore", "assembly.export_asmt"):  # fmt: skip
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 20) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
