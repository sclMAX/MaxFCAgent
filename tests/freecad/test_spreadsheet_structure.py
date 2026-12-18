# SPDX-License-Identifier: LGPL-3.0-only
"""spreadsheet.alias and spreadsheet.structure: aliases, rows, columns and sizes (wave 2, T3, S2, S3)."""

from _support import DocTestCase


class StructureTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.sheet = self.call("spreadsheet.create", {})["name"]
        self.obj = self.doc.getObject(self.sheet)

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
            {"action": "insert_rows", "at": 100}]}, "params.operations[0]", "A16384")  # fmt: skip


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
            {"action": "remove_rows", "at": 2}]}, "params.operations[0]", "B3")  # fmt: skip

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
            {"action": "remove_columns", "at": "A"}]}, "params.operations[0]", "C3")  # fmt: skip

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
