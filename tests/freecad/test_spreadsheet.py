# SPDX-License-Identifier: LGPL-3.0-only
"""spreadsheet.create/set/get/clear: cells, units, formulas, ranges and aliases (wave 2, T2, S2, S3)."""

# Audited: FreeCAD writes the XML from the test's own sheet (added nosec B314 B405)
import json
import xml.etree.ElementTree as ET  # nosec B405

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("spreadsheet.create", "spreadsheet.set", "spreadsheet.get", "spreadsheet.clear")


class SheetTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.sheet = self.call("spreadsheet.create", {})["name"]
        self.obj = self.doc.getObject(self.sheet)

    def set(self, cells):
        return self.call("spreadsheet.set", {"sheet": self.sheet, "cells": cells})

    def get(self, *cells):
        params = {"sheet": self.sheet}
        if cells:
            params["cells"] = list(cells)
        return self.call("spreadsheet.get", params)

    def cell(self, address):
        return self.get(address)["cells"][0]

    def state(self):
        cells = sorted(self.obj.getNonEmptyCells())
        return self.snapshot(), [(c, self.obj.getContents(c), self.obj.getAlias(c)) for c in cells]

    def assertUnchangedError(self, tool, params, code, path=None):
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code, err.message)
        self.assertEqual(self.state(), before)
        self.assertNotIn("Invalid", self.obj.State)
        if path is not None:
            self.assertEqual(err.details["path"], path)
            self.assertIn(path, err.message)
        return err


class CreateTest(SheetTestCase):
    def test_create_returns_name_and_label(self):
        made = self.call("spreadsheet.create", {"label": "Params"})
        obj = self.doc.getObject(made["name"])
        self.assertEqual(obj.TypeId, "Spreadsheet::Sheet")
        self.assertEqual((made["label"], obj.Label), ("Params", "Params"))
        self.assertEqual(made["verification"]["recompute"], "ok")

    def test_unknown_sheet_is_a_bad_reference(self):
        err = self.call_error("spreadsheet.get", {"sheet": "Nope"})
        self.assertEqual(err.code, "bad_reference")
        self.assertEqual(err.details["path"], "params.sheet")


class SetTest(SheetTestCase):
    def test_numbers(self):
        result = self.set({"A1": 10, "A2": 1.5, "A3": "-3", "A4": 0.1})
        self.assertEqual([c["value"] for c in result["cells"]], [10, 1.5, -3, 0.1])
        self.assertEqual(self.cell("A2")["contents"], "1.5")
        self.assertEqual(result["verification"]["recompute"], "ok")

    def test_quantities_are_value_and_unit_in_internal_units(self):
        self.set({"A1": "10 mm", "A2": "1 m", "A3": "=2 mm * 3 mm", "A4": "5 deg"})
        values = [self.cell(a)["value"] for a in ("A1", "A2", "A3", "A4")]
        self.assertEqual(
            values,
            [{"value": 10, "unit": "mm"}, {"value": 1000, "unit": "mm"}, {"value": 6, "unit": "mm^2"},
             {"value": 5, "unit": "deg"}],
        )  # fmt: skip
        self.assertEqual(self.cell("A1")["contents"], "=10 mm")

    def test_text_and_quoted_text(self):
        self.set({"A1": "hello", "A2": "'=A1"})
        self.assertEqual(self.cell("A1"), {"cell": "A1", "value": "hello", "contents": "'hello"})
        self.assertEqual(self.cell("A2")["value"], "=A1")

    def test_formula_is_evaluated(self):
        result = self.set({"A1": 10, "A2": "=A1 * 2"})
        self.assertEqual(result["cells"][1], {"cell": "A2", "value": 20, "contents": "=A1 * 2"})

    def test_formula_with_syntax_error_is_rejected_and_changes_nothing(self):
        self.set({"B1": 3})
        err = self.assertUnchangedError(
            "spreadsheet.set", {"sheet": self.sheet, "cells": {"A1": 1, "B1": "=A1*"}}, "invalid_params", "params.cells.B1"
        )
        self.assertIn("syntax", err.message)
        self.assertEqual(self.cell("B1")["value"], 3)

    def test_invalid_address_is_invalid_params(self):
        for bad in ("ZZZ1", "A0", "A16385", "a1", "A1:", "A1:ZZZ2"):
            with self.subTest(bad=bad):
                err = self.assertUnchangedError(
                    "spreadsheet.set", {"sheet": self.sheet, "cells": {bad: 1}}, "invalid_params", "params.cells." + bad
                )
                self.assertIn("alias", err.message)
        self.assertIn("A1", self.call_error("spreadsheet.set", {"sheet": self.sheet, "cells": {"a1": 1}}).message)

    def test_empty_string_is_rejected_in_favor_of_clear(self):
        self.set({"A1": 1})
        err = self.assertUnchangedError(
            "spreadsheet.set", {"sheet": self.sheet, "cells": {"A1": ""}}, "invalid_params", "params.cells.A1"
        )
        self.assertIn("spreadsheet.clear", err.message)

    def test_cell_in_error_after_recompute_rolls_back_and_names_it(self):
        self.set({"A1": "1 mm", "A2": "=A1 + 1 mm"})
        err = self.assertUnchangedError(
            "spreadsheet.set", {"sheet": self.sheet, "cells": {"B1": "=1/0", "A1": "2 s"}}, "invalid_params"
        )
        self.assertIn("B1", err.message)
        self.assertIn("division by zero", err.message)
        self.assertIn("A2", err.message)  # a dependent cell broken by the new A1
        self.assertEqual({c["cell"] for c in err.details["cells"]}, {"A2", "B1"})
        self.assertEqual(self.cell("A2")["value"], {"value": 2, "unit": "mm"})

    def test_cycle_is_rejected(self):
        self.set({"A1": 1, "A2": 2})
        err = self.assertUnchangedError(
            "spreadsheet.set", {"sheet": self.sheet, "cells": {"A1": "=A2", "A2": "=A1"}}, "invalid_params"
        )
        self.assertIn("A1", err.message)

    def test_range_fill_and_rows(self):
        self.set({"A1:B2": 7, "C1:D2": [[1, 2], [3, "=C1 + D1"]]})
        got = {c["cell"]: c["value"] for c in self.get("A1:D2")["cells"]}
        self.assertEqual(got, {"A1": 7, "B1": 7, "C1": 1, "D1": 2, "A2": 7, "B2": 7, "C2": 3, "D2": 3})

    def test_range_rows_must_match_its_shape(self):
        err = self.assertUnchangedError(
            "spreadsheet.set", {"sheet": self.sheet, "cells": {"A1:B2": [[1, 2]]}}, "invalid_params", "params.cells.A1:B2"
        )
        self.assertIn("2 rows of 2", err.message)

    def test_alias_addresses_its_cell(self):
        self.obj.setAlias("B2", "width")
        self.set({"width": "5 mm", "B3": "=width * 2"})
        self.assertEqual(self.obj.getContents("B2"), "=5 mm")
        self.assertEqual(self.cell("width"), {"cell": "B2", "value": {"value": 5, "unit": "mm"}, "contents": "=5 mm",
                                              "alias": "width"})  # fmt: skip
        self.assertEqual(self.cell("B3")["value"], {"value": 10, "unit": "mm"})


class GetTest(SheetTestCase):
    def test_used_range_when_no_cells_are_given(self):
        self.assertEqual(self.get()["cells"], [])
        self.assertIsNone(self.get()["range"])
        self.set({"A1": 1, "B3": "x"})
        got = self.get()
        self.assertEqual(got["range"], "A1:B3")
        self.assertEqual([c["cell"] for c in got["cells"]], ["A1", "B3"])

    def test_empty_cell_and_error_cell(self):
        self.obj.set("A1", "=1/0")  # an error made outside the tools
        self.doc.recompute()
        error = self.cell("A1")
        self.assertIsNone(error["value"])
        self.assertIn("division by zero", error["error"])
        self.assertEqual(self.cell("C9"), {"cell": "C9", "value": None, "contents": ""})

    def test_get_is_read_only_and_checks_addresses(self):
        before = self.state()
        self.get("A1:B2")
        self.assertEqual(self.state(), before)
        err = self.call_error("spreadsheet.get", {"sheet": self.sheet, "cells": ["nope"]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.cells[0]"))


class ClearTest(SheetTestCase):
    def test_clear_contents_keeps_alias_and_style(self):
        self.obj.setAlias("A1", "w")
        self.obj.setStyle("A1", "bold")
        self.set({"A1": 1, "B1:B2": 2})
        result = self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["A1", "B1:B2"]})
        self.assertEqual(result["cleared"], ["A1", "B1", "B2"])
        self.assertEqual(self.obj.getContents("A1"), "")
        self.assertEqual((self.obj.getAlias("A1"), self.obj.getStyle("A1")), ("w", {"bold"}))
        self.assertEqual(self.get()["cells"], [])

    def test_clear_all_removes_alias_and_style(self):
        self.obj.setAlias("A1", "w")
        self.obj.setStyle("A1", "bold")
        self.set({"A1": 1})
        self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["w"], "all": True})
        self.assertEqual((self.obj.getAlias("A1"), self.obj.getStyle("A1")), (None, None))
        self.assertIsNone(self.obj.getCellFromAlias("w"))

    def test_clear_rejects_bad_addresses(self):
        self.set({"A1": 1})
        self.assertUnchangedError("spreadsheet.clear", {"sheet": self.sheet, "cells": ["A1", "1A"]}, "invalid_params",
                                  "params.cells[1]")  # fmt: skip

    def merges(self):
        root = ET.fromstring(self.obj.Content.strip())  # nosec B314
        return [(c.get("address"), c.get("rowSpan"), c.get("colSpan")) for c in root.iter("Cell") if c.get("rowSpan")]

    def test_clear_contents_keeps_a_merge(self):
        # 26.3 deletes the whole cell, merge span included (L6)
        self.set({"A1": 1})
        self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:B2"})
        self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["A1"]})
        self.assertEqual(self.obj.getContents("A1"), "")
        self.assertEqual(self.merges(), [("A1", "2", "2")])

    def test_clear_all_also_splits_a_merge(self):
        self.set({"A1": 1})
        self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:B2"})
        self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["A1"], "all": True})
        self.assertEqual(self.merges(), [])

    def test_clearing_a_referenced_cell_is_rejected(self):
        self.set({"A1": 1, "A2": "=A1 + 1"})
        err = self.assertUnchangedError("spreadsheet.clear", {"sheet": self.sheet, "cells": ["A1"]}, "invalid_params")
        self.assertIn("A2", err.message)


class CatalogTest(SheetTestCase):
    def test_every_tool_has_a_valid_example(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = [t for t in self.reg.find(tool, 20) if t["id"] == tool]
                self.assertEqual(len(found), 1, tool)
                example = json.loads(found[0]["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found[0]["input"], example), [])
