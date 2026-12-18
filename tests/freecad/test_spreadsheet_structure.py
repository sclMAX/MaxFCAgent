# SPDX-License-Identifier: LGPL-3.0-only
"""spreadsheet.alias and spreadsheet.structure: aliases, rows, columns and sizes (wave 2, T3, S2, S3)."""

import shutil
import tempfile
from unittest import mock

import FreeCAD as App
from _support import DocTestCase

from freecad.maxfcagent.tools import spreadsheet_structure


class StructureTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.sheet = self.call("spreadsheet.create", {})["name"]
        self.obj = self.doc.getObject(self.sheet)
        self.other = None

    def tearDown(self):
        if self.other is not None:
            App.closeDocument(self.other.Name)
            shutil.rmtree(self.folder)
        super().tearDown()

    def other_box(self, expression):
        """A Part::Box in a second open document whose Height is bound to ``expression`` (prefixed with this
        document's name); 26.3 needs both documents saved for a reference across them."""
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-t3-")
        self.doc.saveAs("%s/main.FCStd" % self.folder)
        self.other = App.newDocument("OtherDoc")
        self.other.saveAs("%s/other.FCStd" % self.folder)
        box = self.other.addObject("Part::Box", "Box2")
        self.other.recompute()
        self.call("expression.set", {"document": self.other.Name, "bindings": [
            {"object": box.Name, "property": "Height", "expression": "%s#%s" % (self.doc.Name, expression)}]})  # fmt: skip
        App.setActiveDocument(self.doc.Name)  # the calls without a document go to the sheet's
        return box

    def other_height(self, box):
        self.other.recompute()
        self.assertNotIn("Invalid", box.State)
        return box.Height.Value

    def set(self, cells):
        return self.call("spreadsheet.set", {"sheet": self.sheet, "cells": cells})

    def alias(self, aliases):
        return self.call("spreadsheet.alias", {"sheet": self.sheet, "aliases": aliases})

    def structure(self, *operations):
        return self.call("spreadsheet.structure", {"sheet": self.sheet, "operations": list(operations)})

    def box(self, **bindings):
        """A Part::Box whose properties are bound to ``bindings`` (property -> expression)."""
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        if bindings:
            self.call("expression.set", {"bindings": [
                {"object": box.Name, "property": p, "expression": e} for p, e in bindings.items()
            ]})  # fmt: skip
        return box

    def contents(self):
        return {c: (self.obj.getContents(c), self.obj.getAlias(c)) for c in self.obj.getUsedCells()}

    def state(self):
        bindings = sorted((o.Name, p, e) for o in self.doc.Objects for p, e in o.ExpressionEngine)
        sizes = [self.obj.getColumnWidth(c) for c in "ABCD"] + [self.obj.getRowHeight(str(r)) for r in range(1, 5)]
        return self.snapshot(), self.contents(), bindings, sizes

    def assertRefused(self, tool, params, path, *named):
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, "invalid_params", err.message)
        self.assertEqual(err.details["path"] if "path" in err.details else err.details["errors"][0]["path"], path)
        self.assertIn(path, err.message)
        for text in named:
            self.assertIn(text, err.message)
        self.assertEqual(self.state(), before)
        for obj in self.doc.Objects:
            self.assertNotIn("Invalid", obj.State, obj.Name)
        return err


class AliasTest(StructureTestCase):
    def test_sets_several_aliases_and_returns_them(self):
        self.set({"A1": 40, "A2": 20})
        result = self.alias({"A1": "width", "A2": "height"})
        self.assertEqual(result["aliases"], [{"cell": "A1", "alias": "width"}, {"cell": "A2", "alias": "height"}])
        self.assertEqual((self.obj.getAlias("A1"), self.obj.getAlias("A2")), ("width", "height"))
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.UndoCount, 3)  # create, set, alias: one undo step for the whole call
        self.set({"B1": "=width * height"})
        self.assertEqual(self.obj.get("B1"), 800)

    def test_clear_returns_the_cleared_alias_and_the_rewritten_formulas(self):
        self.set({"A1": 5})
        self.alias({"A1": "w"})
        self.set({"B1": "=w * 2"})
        box = self.box(Height="%s.w" % self.sheet)
        result = self.alias({"A1": None})
        self.assertEqual(result["cleared"], [{"cell": "A1", "alias": "w"}])
        self.assertIsNone(self.obj.getAlias("A1"))
        self.assertIn({"object": self.sheet, "cell": "B1", "before": "=w * 2", "after": "=A1 * 2"}, result["rewritten"])
        self.assertIn(
            {"object": box.Name, "property": "Height", "before": "%s.w" % self.sheet, "after": "%s.A1" % self.sheet},
            result["rewritten"],
        )
        self.assertEqual(self.obj.get("B1"), 10)

    def test_clear_by_alias_name(self):
        self.set({"A1": 5})
        self.alias({"A1": "w"})
        self.assertEqual(self.alias({"w": None})["cleared"], [{"cell": "A1", "alias": "w"}])

    def test_cell_like_alias_is_invalid_and_changes_nothing(self):
        self.set({"A1": 5, "A2": 6})
        err = self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": "ok", "A2": "B2"}},
                                 "params.aliases.A2", "'B2'", "cell address")  # fmt: skip
        self.assertIsNone(self.obj.getAlias("A1"))
        self.assertIn("letter", err.message)

    def test_alias_starting_with_a_digit_is_invalid(self):
        self.set({"A1": 5})
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": "1width"}},
                           "params.aliases.A1", "'1width'", "starts with a letter")  # fmt: skip

    def test_duplicate_alias_names_the_cell_that_has_it(self):
        self.set({"A1": 5, "A2": 6})
        self.alias({"A1": "w"})
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A2": "w"}},
                           "params.aliases.A2", "'w'", "already the alias of A1")  # fmt: skip

    def test_unit_and_constant_names_are_invalid(self):
        self.set({"A1": 5})
        for name, what in (("mm", "unit"), ("pi", "constant")):
            with self.subTest(name=name):
                self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": name}},
                                   "params.aliases.A1", repr(name), what)  # fmt: skip

    def test_alias_named_like_an_object_is_invalid(self):
        # 26.3 accepts it, then "=Box.Length" in the sheet reads the cell and fails.
        box = self.box()
        self.set({"A1": 5, "B1": "=Box.Length"})
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": box.Name}},
                           "params.aliases.A1", "'Box'", "object")  # fmt: skip

    def test_clearing_a_cell_without_alias_is_invalid(self):
        self.set({"A1": 5})
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": None}},
                           "params.aliases.A1", "A1 has no alias")  # fmt: skip

    def test_empty_alias_and_empty_map_are_invalid(self):
        self.set({"A1": 5})
        self.alias({"A1": "w"})
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": ""}},
                           "params.aliases.A1", "null")  # fmt: skip
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {}}, "params.aliases")
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": []}, "params.operations")

    def test_address_must_be_one_cell(self):
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1:B2": "w"}},
                           "params.aliases.A1:B2", "one cell")  # fmt: skip


class InsertTest(StructureTestCase):
    def test_insert_rows_moves_cells_and_returns_the_rewritten_formulas(self):
        self.set({"A1": 5, "A2": 3, "B2": "=A2 + A1", "C3": "=sum(A1:A2)"})
        box = self.box(Height="%s.A2" % self.sheet)
        result = self.structure({"action": "insert_rows", "at": 2, "count": 2})
        self.assertEqual(result["operations"], [{"action": "insert_rows", "at": 2, "count": 2}])
        self.assertEqual(self.contents(), {
            "A1": ("5", None), "A4": ("3", None), "B4": ("=A4 + A1", None), "C5": ("=sum(A1:A4)", None)
        })  # fmt: skip
        rewritten = result["rewritten"]
        self.assertIn({"object": self.sheet, "cell": "B4", "was": "B2", "before": "=A2 + A1", "after": "=A4 + A1"},
                      rewritten)  # fmt: skip
        self.assertIn({"object": box.Name, "property": "Height", "before": "%s.A2" % self.sheet,
                       "after": "%s.A4" % self.sheet}, rewritten)  # fmt: skip
        self.assertEqual(box.Height.Value, 3)
        self.assertEqual(self.doc.UndoCount, 4)  # create, set, expression.set, structure

    def test_insert_columns(self):
        self.set({"A1": 5, "B1": "=A1 * 2"})
        result = self.structure({"action": "insert_columns", "at": "A"})
        self.assertEqual(result["operations"], [{"action": "insert_columns", "at": "A", "count": 1}])
        self.assertEqual(self.contents(), {"B1": ("5", None), "C1": ("=B1 * 2", None)})
        self.assertEqual(result["rewritten"],
                         [{"object": self.sheet, "cell": "C1", "was": "B1", "before": "=A1 * 2", "after": "=B1 * 2"}])

    def test_count_zero_is_invalid(self):
        self.set({"A1": 5})
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "insert_rows", "at": 1, "count": 0}]}, "params.operations[0].count")  # fmt: skip

    def test_row_must_be_a_number_and_column_letters(self):
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "insert_rows", "at": "B"}]}, "params.operations[0].at", "row number")  # fmt: skip
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "insert_columns", "at": "b"}]}, "params.operations[0].at", "'B'")  # fmt: skip

    def test_insert_that_pushes_cells_off_the_sheet_is_invalid(self):
        self.set({"A16384": 1})
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "insert_rows", "at": 100}]}, "params.operations[0]", "A16384", "inserting row 100 ")  # fmt: skip


class RemoveTest(StructureTestCase):
    def test_remove_rows_moves_cells_up(self):
        self.set({"A1": 5, "A2": "x", "B2": "y", "A4": 3, "B4": "=A4 + A1"})
        result = self.structure({"action": "remove_rows", "at": 2, "count": 2})
        self.assertEqual(self.contents(), {"A1": ("5", None), "A2": ("3", None), "B2": ("=A2 + A1", None)})
        self.assertEqual(result["rewritten"],
                         [{"object": self.sheet, "cell": "B2", "was": "B4", "before": "=A4 + A1", "after": "=A2 + A1"}])
        self.assertEqual(self.obj.get("B2"), 8)

    def test_remove_columns(self):
        self.set({"A1": 5, "B1": 1, "C1": "=A1 * 2"})
        self.structure({"action": "remove_columns", "at": "B"})
        self.assertEqual(self.contents(), {"A1": ("5", None), "B1": ("=A1 * 2", None)})

    def test_removing_a_cell_a_formula_uses_is_refused(self):
        # 26.3 would rewrite B3 "=A2" to "=A1" and read the wrong cell without an error.
        self.set({"A1": 5, "A2": 3, "A3": 9, "B3": "=A2"})
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 2}]}, "params.operations[0]", "B3", "removing row 2 ")  # fmt: skip

    def test_removing_a_cell_another_object_uses_is_refused(self):
        # 26.3 keeps Box.Height = Spreadsheet.A1 and reads what moves into A1.
        self.set({"A1": 5, "A2": 7})
        box = self.box(Height="%s.A1" % self.sheet)
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 1}]}, "params.operations[0]", "%s.Height" % box.Name)  # fmt: skip

    def test_removing_the_first_cell_of_a_range_is_refused(self):
        # 26.3 raises half-way through the remove.
        self.set({"A1": 5, "A2": 3, "C3": "=sum(A1:A2)"})
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_columns", "at": "A"}]}, "params.operations[0]", "C3", "column A ")  # fmt: skip

    def test_removing_an_aliased_cell_a_formula_uses_is_refused(self):
        self.set({"A1": 5})
        self.alias({"A1": "w"})
        self.set({"B3": "=w * 2"})
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 1}]}, "params.operations[0]", "B3", "'w'")  # fmt: skip

    def test_removing_inside_a_range_shrinks_it(self):
        self.set({"A1": 1, "A2": 2, "A3": 4, "B1": "=sum(A1:A3)"})
        result = self.structure({"action": "remove_rows", "at": 2})
        self.assertEqual(self.obj.getContents("B1"), "=sum(A1:A2)")
        self.assertEqual(self.obj.get("B1"), 5)
        self.assertEqual(result["rewritten"],
                         [{"object": self.sheet, "cell": "B1", "before": "=sum(A1:A3)", "after": "=sum(A1:A2)"}])

    def test_a_removed_formula_over_the_removed_lines_is_named_with_the_fix(self):
        # 26.3 raises "Invalid cell address 'A0'" while it rewrites B1, which goes with the rows anyway.
        cells = {"A1": 1, "A2": 2, "A3": 3, "A4": 4, "A5": 5, "B1": "=sum(A1:A5)"}
        self.set(cells)
        err = self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 1, "count": 5}]}, "params.operations[0]", "B1 (=sum(A1:A5))",
            "spreadsheet.clear", "cannot remove rows 1-5 ")  # fmt: skip
        self.assertEqual(self.contents(), {c: (str(v), None) for c, v in cells.items()})  # right after the refusal
        self.assertNotIn("A0", err.message)
        self.assertIn("Invalid cell address", err.details["freecad_error"])
        self.assertEqual(err.details["users"], ["B1 (=sum(A1:A5))"])
        self.call("spreadsheet.clear", {"sheet": self.sheet, "cells": ["B1"]})  # the fix the error gives
        self.structure({"action": "remove_rows", "at": 1, "count": 5})
        self.assertEqual(self.contents(), {})

    def test_a_removed_formula_over_the_removed_columns_is_named_with_the_fix(self):
        cells = {"A1": 1, "B1": 2, "C1": 3, "D1": 4, "E1": 5, "A2": "=sum(A1:E1)"}
        self.set(cells)
        err = self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_columns", "at": "A", "count": 5}]}, "params.operations[0]", "A2 (=sum(A1:E1))",
            "spreadsheet.clear", "cannot remove columns A-E ")  # fmt: skip
        self.assertEqual(self.contents(), {c: (str(v), None) for c, v in cells.items()})
        self.assertEqual(err.details["users"], ["A2 (=sum(A1:E1))"])

    def test_another_freecad_error_is_not_blamed_on_held_cells(self):
        # Held cells exist, but FreeCAD fails for another reason: its own error is reported, not the held cells.
        self.set({"A1": 1, "A2": 2, "B1": "=sum(A1:A2)"})
        def stand_in(sheet, echo, index):
            raise RuntimeError("stand-in failure")

        with mock.patch.object(spreadsheet_structure, "_apply", stand_in):
            err = self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
                {"action": "remove_rows", "at": 1, "count": 2}]}, "params.operations[0]",
                "could not change rows 1-2: stand-in failure", "nothing was changed")  # fmt: skip
        self.assertNotIn("B1", err.message)
        self.assertEqual(err.details["freecad_error"], "stand-in failure")


class SizeTest(StructureTestCase):
    def test_column_width_and_row_height(self):
        result = self.structure({"action": "column_width", "at": "B", "count": 2, "size": 150},
                                {"action": "row_height", "at": 3, "size": 45})  # fmt: skip
        self.assertEqual([self.obj.getColumnWidth(c) for c in "ABCD"], [100, 150, 150, 100])
        self.assertEqual(self.obj.getRowHeight("3"), 45)
        self.assertEqual(result["operations"][1], {"action": "row_height", "at": 3, "count": 1, "size": 45})
        self.assertEqual(result["rewritten"], [])

    def test_size_defaults_to_100_and_30(self):
        self.structure({"action": "column_width", "at": "B", "size": 150}, {"action": "row_height", "at": 2, "size": 60})
        result = self.structure({"action": "column_width", "at": "B"}, {"action": "row_height", "at": 2})
        self.assertEqual((self.obj.getColumnWidth("B"), self.obj.getRowHeight("2")), (100, 30))
        self.assertEqual([o["size"] for o in result["operations"]], [100, 30])

    def test_size_below_one_is_invalid(self):
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "column_width", "at": "A", "size": 0}]}, "params.operations[0].size")  # fmt: skip

    def test_size_needs_a_size_action(self):
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "insert_rows", "at": 1, "size": 20}]}, "params.operations[0].size")  # fmt: skip


class AliasMoveTest(StructureTestCase):
    def test_moving_an_alias_keeps_formulas_and_bindings_on_the_alias(self):
        self.set({"A1": 5, "A2": 7})
        self.alias({"A1": "w"})
        self.set({"B1": "=w * 2"})
        box = self.box(Height="%s.w" % self.sheet)
        result = self.alias({"A1": None, "A2": "w"})
        self.assertEqual((self.obj.getAlias("A1"), self.obj.getAlias("A2")), (None, "w"))
        self.assertEqual(self.obj.getContents("B1"), "=w * 2")
        self.assertEqual(box.ExpressionEngine, [("Height", "%s.w" % self.sheet)])
        self.assertEqual((self.obj.get("B1"), box.Height.Value), (14, 7))
        self.assertEqual(result["cleared"], [{"cell": "A1", "alias": "w"}])
        self.assertEqual(result["aliases"], [{"cell": "A2", "alias": "w"}])
        self.assertEqual(result["rewritten"], [])
        self.assertEqual(self.doc.UndoCount, 6)  # create, set, alias, set, expression.set, and the move as one

    def test_moving_an_alias_onto_a_cell_with_an_alias_is_invalid(self):
        self.set({"A1": 5, "A2": 7})
        self.alias({"A1": "w", "A2": "ht"})
        self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": None, "A2": "w"}},
                           "params.aliases.A2", "'ht'")  # fmt: skip

    def test_renaming_an_alias_in_place_rewrites_formulas_and_bindings(self):
        self.set({"A1": 5})
        self.alias({"A1": "w"})
        self.set({"B1": "=w * 2"})
        box = self.box(Height="%s.w" % self.sheet)
        result = self.alias({"A1": "v"})
        self.assertEqual(self.obj.getAlias("A1"), "v")
        self.assertEqual((self.obj.getContents("B1"), self.obj.get("B1"), box.Height.Value), ("=v * 2", 10, 5))
        self.assertEqual(result["rewritten"], [
            {"object": self.sheet, "cell": "B1", "before": "=w * 2", "after": "=v * 2"},
            {"object": box.Name, "property": "Height", "before": "%s.w" % self.sheet, "after": "%s.v" % self.sheet},
        ])  # fmt: skip


class CrossDocumentTest(StructureTestCase):
    """26.3 rewrites references in the sheet's own document when cells move, but not those of other documents."""

    def test_bindings_below_the_band_in_the_same_document_follow_their_cell(self):
        self.set({"A%d" % r: r * 10 for r in range(1, 8)})
        self.alias({"A6": "w"})
        box = self.box(Height="%s.A5" % self.sheet, Length="%s.w" % self.sheet)
        for op in ({"action": "remove_rows", "at": 2}, {"action": "insert_rows", "at": 2, "count": 2}):
            with self.subTest(action=op["action"]):
                self.structure(op)
                self.assertEqual((box.Height.Value, box.Length.Value), (50, 60))

    def test_a_binding_from_another_document_below_the_band_by_cell_is_refused(self):
        self.set({"A%d" % r: r * 10 for r in range(1, 8)})
        box = self.other_box("%s.A5" % self.sheet)
        for op in ({"action": "remove_rows", "at": 2}, {"action": "insert_rows", "at": 2}):
            with self.subTest(action=op["action"]):
                self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [op]},
                                   "params.operations[0]", "OtherDoc#Box2.Height", "other documents")  # fmt: skip
                self.assertEqual(self.other_height(box), 50)
                self.assertEqual(box.ExpressionEngine, [("Height", "%s#%s.A5" % (self.doc.Name, self.sheet))])

    def test_a_binding_from_another_document_by_column_is_refused(self):
        self.set({"C5": 500})
        box = self.other_box("%s.C5" % self.sheet)
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_columns", "at": "B"}]}, "params.operations[0]", "OtherDoc#Box2.Height")  # fmt: skip
        self.assertEqual(self.other_height(box), 500)

    def test_a_binding_from_another_document_into_the_removed_band_is_refused(self):
        self.set({"A1": 5, "A2": 7})
        box = self.other_box("%s.A1" % self.sheet)
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 1}]}, "params.operations[0]", "OtherDoc#Box2.Height")  # fmt: skip
        self.assertEqual(self.other_height(box), 5)

    def test_a_binding_from_another_document_by_alias_follows_the_cell(self):
        self.set({"A%d" % r: r * 10 for r in range(1, 8)})
        self.alias({"A5": "w"})
        box = self.other_box("%s.w" % self.sheet)
        for op in ({"action": "remove_rows", "at": 2}, {"action": "insert_rows", "at": 2, "count": 2}):
            with self.subTest(action=op["action"]):
                self.structure(op)
                self.assertEqual(self.other_height(box), 50)

    def test_removing_an_aliased_cell_another_document_uses_is_refused(self):
        self.set({"A1": 5, "A2": 7})
        self.alias({"A1": "w"})
        box = self.other_box("%s.w" % self.sheet)
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 1}]}, "params.operations[0]", "OtherDoc#Box2.Height")  # fmt: skip
        self.assertEqual(self.other_height(box), 5)

    def test_clearing_or_renaming_an_alias_another_document_uses_is_refused(self):
        self.set({"A1": 5, "A2": 7})
        self.alias({"A1": "w"})
        box = self.other_box("%s.w" % self.sheet)
        for alias in (None, "v"):
            with self.subTest(alias=alias):
                self.assertRefused("spreadsheet.alias", {"sheet": self.sheet, "aliases": {"A1": alias}},
                                   "params.aliases.A1", "OtherDoc#Box2.Height")  # fmt: skip
                self.assertEqual(self.other_height(box), 5)

    def test_moving_an_alias_another_document_uses_moves_its_reference(self):
        self.set({"A1": 5, "A2": 7})
        self.alias({"A1": "w"})
        box = self.other_box("%s.w" % self.sheet)
        self.alias({"A1": None, "A2": "w"})
        self.assertEqual(self.other_height(box), 7)


class ColumnLettersTest(StructureTestCase):
    def test_a_cell_address_is_not_a_column(self):
        self.set({"A1": 5, "B1": 6})
        for action in ("insert_columns", "remove_columns", "column_width"):
            with self.subTest(action=action):
                self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
                    {"action": action, "at": "B2"}]}, "params.operations[0].at", "'B2'")  # fmt: skip


class AllOrNothingTest(StructureTestCase):
    """An earlier operation that applied is undone with the rest when a later one is refused."""

    def test_insert_then_a_refused_remove_names_the_original_address(self):
        self.set({"A1": 5, "A2": 3, "A3": 9, "B4": "=A2"})
        err = self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "insert_rows", "at": 1}, {"action": "remove_rows", "at": 3}]},
            "params.operations[1]", "B4 (=A3)")  # fmt: skip
        self.assertEqual(err.details["users"], ["B4 (=A3)"])

    def test_remove_then_a_refused_remove_names_the_original_address(self):
        self.set({"A1": 5, "A2": 3, "A3": 9, "C5": "=A3"})
        box = self.box(Height="%s.A3" % self.sheet)
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 1}, {"action": "remove_rows", "at": 2}]},
            "params.operations[1]", "C5 (=A2)", "%s.Height" % box.Name)  # fmt: skip
        self.assertEqual(box.Height.Value, 9)

    def test_column_width_then_a_refused_remove_resets_the_width(self):
        self.set({"A1": 5, "B1": "=A1"})
        self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "column_width", "at": "A", "size": 180}, {"action": "remove_columns", "at": "A"}]},
            "params.operations[1]", "B1 (=A1)")  # fmt: skip
        self.assertEqual(self.obj.getColumnWidth("A"), 100)


class MidChangeFailureTest(StructureTestCase):
    """A stand-in for a FreeCAD call that raises after it changed part of the sheet."""

    def fail_after(self, change):
        def apply(sheet, echo, index):
            change(sheet)
            raise RuntimeError("stand-in failure")

        original = spreadsheet_structure._apply
        spreadsheet_structure._apply = apply
        self.addCleanup(setattr, spreadsheet_structure, "_apply", original)

    def test_a_change_the_abort_undoes_is_reported_as_nothing_changed(self):
        self.set({"A1": 5, "A2": 7})
        self.fail_after(lambda sheet: sheet.set("A1", "99"))
        err = self.assertRefused("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 3}]}, "params.operations[0]", "stand-in failure")  # fmt: skip
        self.assertIn("nothing was changed", err.message)

    def test_a_change_the_abort_cannot_undo_is_an_execution_error_naming_it(self):
        self.set({"A1": 5, "A2": 7})
        box = self.box(Height="%s.A2" % self.sheet)

        def change(sheet):
            sheet.Document.commitTransaction()  # outside any transaction, so the abort cannot undo it
            sheet.set("A1", "99")
            box.setExpression("Height", "%s.A1" % self.sheet)

        self.fail_after(change)
        err = self.call_error("spreadsheet.structure", {"sheet": self.sheet, "operations": [
            {"action": "remove_rows", "at": 3}]})  # fmt: skip
        self.assertEqual(err.code, "execution_error", err.message)
        self.assertIn("stand-in failure", err.message)
        self.assertIn("A1", err.message)
        self.assertIn("%s.Height" % box.Name, err.message)
        self.assertNotIn("nothing was changed", err.message)
        self.assertEqual(err.details["cells"], ["A1"])
        self.assertEqual(err.details["bindings"], ["%s.Height" % box.Name])
