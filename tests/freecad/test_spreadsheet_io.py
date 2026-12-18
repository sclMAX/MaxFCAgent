# SPDX-License-Identifier: LGPL-3.0-only
"""spreadsheet.import / spreadsheet.export: CSV, TSV and XLSX files (wave 2, T5, S2, S3)."""

import os
import shutil
import tempfile
import zipfile

import FreeCAD as App

from _support import DocTestCase

HEADER = 'Name,Length,Double,Note\n"plate, top",10 mm,=B2*2,"say ""hi"""\n3,1.5,,end\n'


class IOTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.out = tempfile.mkdtemp(prefix="maxfcagent-sheet-io-")
        self.addCleanup(shutil.rmtree, self.out, True)

    def path(self, name):
        return os.path.join(self.out, name)

    def write(self, name, text, mode="w"):
        path = self.path(name)
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": ""})) as handle:
            handle.write(text)
        return path

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def sheet(self, cells=None, label=None):
        name = self.call("spreadsheet.create", {"label": label} if label else {})["name"]
        if cells:
            self.call("spreadsheet.set", {"sheet": name, "cells": cells})
        return name

    def contents(self, name):
        obj = self.doc.getObject(name)
        return {c: obj.getContents(c) for c in obj.getNonEmptyCells()}

    def state(self):
        sheets = [o for o in self.doc.Objects if o.TypeId == "Spreadsheet::Sheet"]
        return self.snapshot(), {o.Name: (self.contents(o.Name), {c: o.getAlias(c) for c in o.getUsedCells()})
                                 for o in sheets}  # fmt: skip

    def assertRefused(self, tool, params, path="params.path", code="invalid_params"):
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code, err.message)
        self.assertEqual(self.state(), before)
        if path is not None:
            self.assertEqual(err.details["path"], path)
            if code == "invalid_params":
                self.assertIn(path, err.message)
        return err


class ImportCsvTest(IOTestCase):
    def test_csv_into_a_new_sheet(self):
        path = self.write("parts.csv", HEADER)
        result = self.call("spreadsheet.import", {"path": path, "label": "Parts"})
        obj = self.doc.getObject(result["sheet"])
        self.assertEqual(obj.TypeId, "Spreadsheet::Sheet")
        self.assertEqual((result["label"], obj.Label, result["created"]), ("Parts", "Parts", True))
        self.assertEqual((result["range"], result["cells"]), ("A1:D3", 11))
        self.assertEqual(
            self.contents(result["sheet"]),
            {"A1": "'Name", "B1": "'Length", "C1": "'Double", "D1": "'Note", "A2": "'plate, top", "B2": "=10 mm",
             "C2": "=B2 * 2", "D2": "'say \"hi\"", "A3": "3", "B3": "1.5", "D3": "'end"},
        )  # fmt: skip
        got = self.call("spreadsheet.get", {"sheet": result["sheet"], "cells": ["C2"]})["cells"][0]
        self.assertEqual(got["value"], {"value": 20, "unit": "mm"})
        self.assertEqual(result["verification"]["recompute"], "ok")

    def test_into_an_existing_sheet_only_the_fields_with_values_are_written(self):
        name = self.sheet({"A2": "keep", "B1": 5, "E9": "far"})
        obj = self.doc.getObject(name)
        obj.setAlias("B1", "len")
        self.doc.recompute()
        result = self.call("spreadsheet.import", {"path": self.write("v.csv", "1,2\n,7\n"), "sheet": name})
        self.assertEqual((result["sheet"], result["created"], result["range"], result["cells"]), (name, False, "A1:B2", 3))
        self.assertEqual(self.contents(name), {"A1": "1", "B1": "2", "A2": "'keep", "B2": "7", "E9": "'far"})
        self.assertEqual(obj.getAlias("B1"), "len")

    def test_default_delimiter_is_a_comma(self):
        result = self.call("spreadsheet.import", {"path": self.write("d.csv", "1,2,3\n")})
        self.assertEqual(self.contents(result["sheet"]), {"A1": "1", "B1": "2", "C1": "3"})

    def test_tsv_splits_on_tabs_by_default(self):
        result = self.call("spreadsheet.import", {"path": self.write("d.tsv", "a, b\t2\n")})
        self.assertEqual(self.contents(result["sheet"]), {"A1": "'a, b", "B1": "2"})

    def test_explicit_delimiter_quote_and_escape(self):
        path = self.write("d.csv", "|x; y|;a\\;b;|q \\| r|\n")
        result = self.call("spreadsheet.import", {"path": path, "delimiter": ";", "quote": "|", "escape": "\\"})
        self.assertEqual(self.contents(result["sheet"]), {"A1": "'x; y", "B1": "'a;b", "C1": "'q | r"})

    def test_missing_file_is_refused(self):
        err = self.assertRefused("spreadsheet.import", {"path": self.path("nope.csv")})
        self.assertIn("does not exist", err.message)

    def test_a_directory_is_refused(self):
        os.mkdir(self.path("dir.csv"))
        self.assertRefused("spreadsheet.import", {"path": self.path("dir.csv")})

    def test_relative_path_is_refused(self):
        self.assertRefused("spreadsheet.import", {"path": "parts.csv"})

    def test_unknown_extension_is_refused(self):
        err = self.assertRefused("spreadsheet.import", {"path": self.write("parts.txt", "1\n")})
        self.assertIn(".csv", err.message)

    def test_empty_file_is_refused(self):
        self.assertRefused("spreadsheet.import", {"path": self.write("empty.csv", "\n,\n")})

    def test_non_utf8_file_is_refused(self):
        err = self.assertRefused("spreadsheet.import", {"path": self.write("bad.csv", b"\xff\xfe\x00a,b", "wb")})
        self.assertIn("UTF-8", err.message)

    def test_bad_delimiter_is_refused(self):
        path = self.write("d.csv", "1,2\n")
        self.assertRefused("spreadsheet.import", {"path": path, "delimiter": ",,"}, "params.delimiter")
        self.assertRefused("spreadsheet.import", {"path": path, "delimiter": '"'}, "params.delimiter")

    def test_label_with_an_existing_sheet_is_refused(self):
        name = self.sheet()
        path = self.write("d.csv", "1\n")
        self.assertRefused("spreadsheet.import", {"path": path, "sheet": name, "label": "X"}, "params.label")

    def test_unknown_sheet_is_a_bad_reference(self):
        path = self.write("d.csv", "1\n")
        self.assertRefused("spreadsheet.import", {"path": path, "sheet": "Nope"}, "params.sheet", "bad_reference")

    def test_formula_with_a_syntax_error_is_refused(self):
        name = self.sheet({"A1": "old"})
        err = self.assertRefused("spreadsheet.import", {"path": self.write("d.csv", "1,=A1*\n"), "sheet": name})
        self.assertIn("B1", err.message)
        self.assertIn("syntax error", err.message)

    def test_cell_in_error_after_the_recompute_is_refused_in_an_existing_sheet(self):
        name = self.sheet({"A1": "old", "C1": 4})
        err = self.assertRefused("spreadsheet.import", {"path": self.write("d.csv", "1,=A1/0\n"), "sheet": name})
        self.assertEqual([c["cell"] for c in err.details["cells"]], ["B1"])
        self.assertNotIn("Invalid", self.doc.getObject(name).State)

    def test_cell_in_error_after_the_recompute_creates_no_sheet(self):
        err = self.assertRefused("spreadsheet.import", {"path": self.write("d.csv", "=1 mm + 1 s\n")})
        self.assertEqual([c["cell"] for c in err.details["cells"]], ["A1"])

    def test_more_cells_than_the_limit_are_refused(self):
        path = self.write("big.csv", ("1," * 100 + "1\n") * 100)
        self.assertRefused("spreadsheet.import", {"path": path})


class ExportTest(IOTestCase):
    CELLS = {
        "A1": "Name", "B1": "Length", "C1": "Double", "D1": "Note",
        "A2": "plate, top", "B2": "10 mm", "C2": "=B2 * 2", "D2": 'say "hi"',
        "A3": "'1.5", "B3": 1.5, "C3": "'=x", "D4": "end",
    }  # fmt: skip
    CSV = 'Name,Length,Double,Note\n"plate, top",=10 mm,=B2 * 2,"say ""hi"""\n\'1.5,1.5,\'=x,\n,,,end\n'

    def setUp(self):
        super().setUp()
        self.name = self.sheet(self.CELLS)

    def test_csv_writes_the_contents(self):
        path = self.path("out.csv")
        before = self.state()
        result = self.call("spreadsheet.export", {"sheet": self.name, "path": path})
        self.assertEqual(self.read(path), self.CSV)
        self.assertEqual(
            (result["sheet"], result["path"], result["format"], result["range"], result["cells"], result["bytes"]),
            (self.name, path, "csv", "A1:D4", 12, os.path.getsize(path)),
        )
        self.assertEqual(self.state(), before)

    def test_tsv_writes_tabs(self):
        path = self.path("out.tsv")
        self.call("spreadsheet.export", {"sheet": self.name, "path": path, "format": "tsv"})
        self.assertEqual(self.read(path).splitlines()[1], 'plate, top\t=10 mm\t=B2 * 2\t"say ""hi"""')

    def test_explicit_delimiter_quote_and_escape(self):
        path = self.path("out.csv")
        self.call("spreadsheet.export",
                  {"sheet": self.name, "path": path, "delimiter": ";", "quote": "'", "escape": "\\"})  # fmt: skip
        self.assertEqual(self.read(path).splitlines()[2], "\\'1.5;1.5;\\'=x;")  # the quote escaped, not quoted

    def test_round_trip_gives_the_same_contents(self):
        path = self.path("out.csv")
        self.call("spreadsheet.export", {"sheet": self.name, "path": path})
        result = self.call("spreadsheet.import", {"path": path})
        self.assertEqual(self.contents(result["sheet"]), self.contents(self.name))

    def test_round_trip_with_semicolon_and_escape(self):
        path = self.path("out.csv")
        options = {"delimiter": ";", "quote": "'", "escape": "\\"}
        self.call("spreadsheet.export", dict(options, sheet=self.name, path=path))
        result = self.call("spreadsheet.import", dict(options, path=path))
        self.assertEqual(self.contents(result["sheet"]), self.contents(self.name))

    def test_relative_path_is_refused(self):
        self.assertRefused("spreadsheet.export", {"sheet": self.name, "path": "out.csv"})

    def test_extension_must_match_the_format(self):
        self.assertRefused("spreadsheet.export", {"sheet": self.name, "path": self.path("out.tsv")})
        self.assertRefused("spreadsheet.export", {"sheet": self.name, "path": self.path("out.csv"), "format": "tsv"})
        self.assertFalse(os.listdir(self.out))

    def test_missing_directory_is_refused(self):
        self.assertRefused("spreadsheet.export", {"sheet": self.name, "path": self.path("no/out.csv")})

    def test_existing_file_is_kept_without_overwrite(self):
        path = self.write("out.csv", "old\n")
        err = self.assertRefused("spreadsheet.export", {"sheet": self.name, "path": path})
        self.assertIn("overwrite", err.message)
        self.assertEqual(self.read(path), "old\n")

    def test_overwrite_replaces_the_file(self):
        path = self.write("out.csv", "old\n")
        self.call("spreadsheet.export", {"sheet": self.name, "path": path, "overwrite": True})
        self.assertEqual(self.read(path), self.CSV)

    def test_bad_delimiter_is_refused(self):
        params = {"sheet": self.name, "path": self.path("out.csv"), "delimiter": "\n"}
        self.assertRefused("spreadsheet.export", params, "params.delimiter")
        self.assertFalse(os.listdir(self.out))

    def test_unknown_sheet_is_a_bad_reference(self):
        self.assertRefused("spreadsheet.export", {"sheet": "Nope", "path": self.path("o.csv")}, "params.sheet",
                           "bad_reference")  # fmt: skip


def _xlsx(path, cells, defined=""):
    """A minimal one-worksheet .xlsx ("Data"), built by hand; ``cells`` is the <row> XML."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"/>')  # fmt: skip
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns:r="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships"><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets>'
                   "<definedNames>%s</definedNames></workbook>" % defined)  # fmt: skip
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships><Relationship Id="rId1" '
                   'Target="worksheets/sheet1.xml"/></Relationships>')  # fmt: skip
        z.writestr("xl/sharedStrings.xml", '<?xml version="1.0"?><sst><si><t>Width</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml", '<?xml version="1.0"?><worksheet><sheetData>%s</sheetData></worksheet>'
                   % cells)  # fmt: skip
    return path


class ImportXlsxTest(IOTestCase):
    ROWS = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>40</v></c><c r="C1"><f>B1*2+SQRT(4)</f><v>82</v>'
            '</c></row><row r="2"><c r="A2" t="inlineStr"><is><t>inline</t></is></c></row>')  # fmt: skip

    def setUp(self):
        super().setUp()
        other = App.newDocument("MaxFCAgentOther")
        self.addCleanup(App.closeDocument, other.Name)
        App.setActiveDocument(other.Name)

    def test_xlsx_creates_one_sheet_per_worksheet(self):
        path = _xlsx(self.path("book.xlsx"), self.ROWS, '<definedName name="width">Data!$B$1</definedName>')
        result = self.call("spreadsheet.import", {"path": path, "document": self.doc_name})
        self.assertEqual(len(result["sheets"]), 1)
        made = result["sheets"][0]
        self.assertEqual((made["label"], made["created"], made["range"], made["cells"]), ("Data", True, "A1:C2", 4))
        self.assertEqual(self.contents(made["sheet"]),
                         {"A1": "'Width", "B1": "40", "C1": "=B1 * 2 + sqrt(4)", "A2": "'inline"})  # fmt: skip
        self.assertEqual(self.doc.getObject(made["sheet"]).getAlias("B1"), "width")
        self.assertEqual(App.ActiveDocument.Name, "MaxFCAgentOther")
        self.assertEqual(result["verification"]["recompute"], "ok")

    def test_xlsx_cell_in_error_is_refused(self):
        path = _xlsx(self.path("book.xlsx"), '<row r="1"><c r="A1"><f>1/0</f></c></row>')
        err = self.assertRefused("spreadsheet.import", {"path": path, "document": self.doc_name})
        self.assertEqual([c["cell"] for c in err.details["cells"]], ["Data.A1"])
        self.assertEqual(App.ActiveDocument.Name, "MaxFCAgentOther")

    def test_not_a_zip_is_refused(self):
        err = self.assertRefused("spreadsheet.import", {"path": self.write("bad.xlsx", "nope"), "document": self.doc_name})
        self.assertIn("xlsx", err.message)

    def test_csv_options_are_refused_for_xlsx(self):
        path = _xlsx(self.path("book.xlsx"), self.ROWS)
        self.assertRefused("spreadsheet.import", {"path": path, "document": self.doc_name, "delimiter": ";"},
                           "params.delimiter")  # fmt: skip
        self.assertRefused("spreadsheet.import", {"path": path, "document": self.doc_name, "sheet": "X"}, "params.sheet")
