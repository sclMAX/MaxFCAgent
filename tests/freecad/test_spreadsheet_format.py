# SPDX-License-Identifier: LGPL-3.0-only
"""spreadsheet.format, spreadsheet.merge and spreadsheet.split (wave 2, T4, S2, S3).

26.3 reads merges only from the sheet's Content XML (an anchor <Cell> with rowSpan/colSpan), so ``merges``
below reads them the same way.
"""

# Audited: FreeCAD writes the XML from the test's own sheet (added nosec B314 B405)
import json
import xml.etree.ElementTree as ET  # nosec B405

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("spreadsheet.format", "spreadsheet.merge", "spreadsheet.split")


class FormatTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.sheet = self.call("spreadsheet.create", {})["name"]
        self.obj = self.doc.getObject(self.sheet)

    def set(self, cells):
        return self.call("spreadsheet.set", {"sheet": self.sheet, "cells": cells})

    def fmt(self, cells, **params):
        params.update(sheet=self.sheet, cells=cells)
        return self.call("spreadsheet.format", params)

    def merges(self):
        root = ET.fromstring(self.obj.Content.strip())  # nosec B314
        return sorted(
            (c.get("address"), int(c.get("rowSpan")), int(c.get("colSpan")))
            for c in root.iter("Cell")
            if c.get("rowSpan") is not None
        )

    def state(self):
        return self.snapshot(), self.obj.Content

    def assertUnchangedError(self, tool, params, path=None, code="invalid_params"):
        params = dict(params, sheet=self.sheet)
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, code, err.message)
        self.assertEqual(self.state(), before)
        self.assertNotIn("Invalid", self.obj.State)
        if path is not None:
            self.assertEqual(err.details.get("path"), path, err.message)
            self.assertIn(path, err.message)
        return err


class StyleTest(FormatTestCase):
    def test_style_replace_add_remove(self):
        self.set({"A1:B1": 1})
        result = self.fmt(["A1:B1"], style=["bold", "italic"])
        self.assertEqual(result["cells"], [{"cell": "A1", "style": ["bold", "italic"]},
                                           {"cell": "B1", "style": ["bold", "italic"]}])  # fmt: skip
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.fmt(["A1"], style=["underline"], style_mode="add")
        self.assertEqual(self.obj.getStyle("A1"), {"bold", "italic", "underline"})
        self.fmt(["A1"], style=["bold", "italic"], style_mode="remove")
        self.assertEqual(self.obj.getStyle("A1"), {"underline"})
        self.fmt(["B1"], style=["underline"])
        self.assertEqual(self.obj.getStyle("B1"), {"underline"})
        self.fmt(["B1"], style=[])  # replace with nothing removes every style
        self.assertIsNone(self.obj.getStyle("B1"))

    def test_unknown_style_is_refused(self):
        # 26.3 stores an unknown style name as given
        err = self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], "style": ["bold", "strike"]})
        self.assertIn("underline", err.message)

    def test_style_mode_that_would_do_nothing_is_refused(self):
        self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], "style_mode": "add"}, "params.style_mode")
        for mode in ("add", "remove"):
            with self.subTest(mode=mode):
                err = self.assertUnchangedError(
                    "spreadsheet.format", {"cells": ["A1"], "style": [], "style_mode": mode}, "params.style"
                )
                self.assertIn("bold", err.message)


class AlignmentTest(FormatTestCase):
    def test_horizontal_and_vertical(self):
        result = self.fmt(["A1"], horizontal="right", vertical="bottom")
        self.assertEqual(result["cells"][0]["alignment"], {"horizontal": "right", "vertical": "bottom"})
        self.fmt(["A1"], horizontal="center")  # the vertical alignment stays
        self.assertEqual(self.obj.getAlignment("A1"), {"center", "bottom"})
        self.fmt(["A1"], vertical="vcenter")
        self.assertEqual(self.obj.getAlignment("A1"), {"center", "vcenter"})

    def test_unknown_alignment_is_refused(self):
        for key, bad in (("horizontal", "top"), ("vertical", "left"), ("horizontal", "left|right")):
            with self.subTest(bad=bad):
                err = self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], key: bad})
                self.assertIn("params." + key, err.message)


class DisplayUnitTest(FormatTestCase):
    def test_display_unit_changes_only_the_display(self):
        self.set({"A1": "25.4 mm", "A2": "=A1 * 2"})
        result = self.fmt(["A1:A2"], display_unit="in")
        self.assertEqual([c["display_unit"] for c in result["cells"]], ["in", "in"])
        self.assertEqual(self.obj.getDisplayUnit("A2"), "in")
        got = self.call("spreadsheet.get", {"sheet": self.sheet, "cells": ["A1"]})["cells"][0]
        self.assertEqual(got["value"], {"value": 25.4, "unit": "mm"})

    def test_bad_unit_is_refused(self):
        self.set({"A1": "10 mm"})
        for unit in ("bogus", "1 kg + 1 mm"):
            err = self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], "display_unit": unit},
                                            "params.display_unit")  # fmt: skip
            self.assertIn("is not a unit", err.message)

    def test_display_unit_on_a_non_quantity_is_refused(self):
        self.set({"A1": "hello", "A2": 5, "B1": "10 mm"})
        for cell in ("A1", "A2", "A3"):  # text, plain number, empty: 26.3 stores the unit and shows nothing
            with self.subTest(cell=cell):
                err = self.assertUnchangedError(
                    "spreadsheet.format", {"cells": ["B1", cell], "display_unit": "cm"}, "params.display_unit"
                )
                self.assertIn(cell, err.message)
                self.assertIn("quantity", err.message)

    def test_display_unit_of_another_kind_is_refused(self):
        self.set({"A1": "10 mm"})
        err = self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], "display_unit": "s"},
                                        "params.display_unit")  # fmt: skip
        self.assertIn("A1", err.message)

    def test_clear_display_unit(self):
        self.set({"A1": "10 mm"})
        self.fmt(["A1"], display_unit="cm")
        result = self.fmt(["A1"], clear=["display_unit"])
        self.assertNotIn("display_unit", result["cells"][0])
        self.assertIsNone(self.obj.getDisplayUnit("A1"))


class ColorTest(FormatTestCase):
    def test_rgb_gets_alpha_one_and_rgba_is_kept(self):
        result = self.fmt(["A1"], background=[1, 0.5, 0], foreground=[0, 0, 1, 0.5])
        self.assertEqual(result["cells"][0]["background"], [1, 0.5, 0, 1])
        self.assertEqual(result["cells"][0]["foreground"], [0, 0, 1, 0.5])
        self.assertEqual(self.obj.getBackground("A1"), (1.0, 0.5, 0.0, 1.0))

    def test_bad_color_is_refused(self):
        for bad in ([1, 0], [1, 0, 0, 1, 1], [2, 0, 0], [-0.1, 0, 0]):
            with self.subTest(bad=bad):
                err = self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], "background": bad},
                                                "params.background")  # fmt: skip
                self.assertIn("0 to 1", err.message)

    def test_clear_colors(self):
        self.fmt(["A1:A2"], background=[1, 0, 0], foreground=[0, 1, 0])
        result = self.fmt(["A1:A2"], clear=["background", "foreground"])
        self.assertEqual(result["cells"], [{"cell": "A1"}, {"cell": "A2"}])
        self.assertIsNone(self.obj.getBackground("A1"))
        self.assertIsNone(self.obj.getForeground("A2"))

    def test_set_and_clear_of_the_same_thing_is_refused(self):
        self.assertUnchangedError(
            "spreadsheet.format", {"cells": ["A1"], "background": [1, 0, 0], "clear": ["background"]}, "params.clear"
        )


class FormatCallTest(FormatTestCase):
    def test_nothing_to_change_is_refused(self):
        err = self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"]})
        self.assertIn("style", err.message)
        self.assertUnchangedError("spreadsheet.format", {"cells": [], "style": ["bold"]}, "params.cells")

    def test_bad_address_is_refused(self):
        self.assertUnchangedError("spreadsheet.format", {"cells": ["A1", "a1"], "style": ["bold"]},
                                  "params.cells[1]")  # fmt: skip

    def test_merged_range_formats_its_anchor(self):
        self.set({"A1": "10 mm", "C1": "1 mm"})
        self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:B2"})
        result = self.fmt(["A1:B2", "C1"], display_unit="cm")  # B1, A2, B2 are hidden by the merge
        self.assertEqual([c["cell"] for c in result["cells"]], ["A1", "C1"])
        self.assertEqual(self.merges(), [("A1", 2, 2)])


class MergeTest(FormatTestCase):
    def test_merge_keeps_the_anchor(self):
        self.set({"A1": "Title"})
        result = self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:C2"})
        self.assertEqual((result["merged"], result["anchor"]), ("A1:C2", "A1"))
        self.assertEqual(self.merges(), [("A1", 2, 3)])
        self.assertEqual(self.obj.getContents("A1"), "'Title")
        self.assertEqual(result["verification"]["recompute"], "ok")

    def test_one_cell_is_refused(self):
        for bad in ("A1", "A1:A1"):
            with self.subTest(bad=bad):
                err = self.assertUnchangedError("spreadsheet.merge", {"range": bad}, "params.range")
                self.assertIn("2 cells", err.message)

    def test_reversed_range_is_refused(self):
        # 26.3 stores F2:E1 as a broken cell with a span of 0
        for bad, good in (("F2:E1", "E1:F2"), ("B1:A2", "A1:B2"), ("A2:B1", "A1:B2")):
            with self.subTest(bad=bad):
                err = self.assertUnchangedError("spreadsheet.merge", {"range": bad}, "params.range")
                self.assertIn(good, err.message)

    def test_overlapping_merge_is_refused(self):
        self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:B2"})
        for bad in ("B2:C3", "A1:B2", "A1:D4"):
            with self.subTest(bad=bad):
                err = self.assertUnchangedError("spreadsheet.merge", {"range": bad}, "params.range")
                self.assertIn("A1:B2", err.message)
                self.assertIn("spreadsheet.split", err.message)

    def test_content_that_the_merge_would_delete_is_refused(self):
        self.set({"A1": 1, "B2": 2})
        self.obj.setAlias("A2", "w")
        self.doc.recompute()
        err = self.assertUnchangedError("spreadsheet.merge", {"range": "A1:B2"}, "params.range")
        self.assertIn("B2", err.message)
        self.assertIn("A2", err.message)
        self.assertIn("spreadsheet.clear", err.message)


class SplitTest(FormatTestCase):
    def test_split_by_anchor_or_hidden_cell(self):
        self.set({"A1": 1})
        for cell in ("A1", "B2"):
            with self.subTest(cell=cell):
                self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:B2"})
                result = self.call("spreadsheet.split", {"sheet": self.sheet, "cell": cell})
                self.assertEqual(result["split"], "A1:B2")
                self.assertEqual(self.merges(), [])
                self.assertEqual(self.obj.getContents("A1"), "1")

    def test_cell_that_is_not_merged_is_refused(self):
        self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "C3:D4"})
        err = self.assertUnchangedError("spreadsheet.split", {"cell": "A1"}, "params.cell")
        self.assertIn("C3:D4", err.message)
        self.assertUnchangedError("spreadsheet.split", {"cell": "A1:B2"}, "params.cell")


class CrashOrderTest(FormatTestCase):
    def test_l2_crash_order_runs_through_the_tools(self):
        # L2: merge, split, clear(all), then an invalid style option once ended FreeCAD with exit 139
        self.set({"A1": 1, "C1": "=A1 + 1"})
        self.call("spreadsheet.merge", {"sheet": self.sheet, "range": "A1:B2"})
        self.call("spreadsheet.split", {"sheet": self.sheet, "cell": "A1"})
        self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["C1"], "all": True})
        self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["A1"], "all": True})
        self.assertUnchangedError("spreadsheet.format", {"cells": ["A1"], "style": ["bold"], "style_mode": "invert"})
        self.assertEqual(self.obj.getNonEmptyCells(), [])


class CatalogTest(FormatTestCase):
    def test_every_tool_has_a_valid_example(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = [t for t in self.reg.find(tool, 20) if t["id"] == tool]
                self.assertEqual(len(found), 1, tool)
                example = json.loads(found[0]["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found[0]["input"], example), [])
