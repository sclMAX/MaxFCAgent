---
name: spreadsheet
description: "Trigger: tables, formulas, a size table or bill of materials, CSV/TSV/XLSX data, a model driven by spreadsheet cells or aliases (spreadsheet.create, spreadsheet.set, spreadsheet.get, spreadsheet.clear, spreadsheet.alias, spreadsheet.structure, spreadsheet.format, spreadsheet.merge, spreadsheet.split, spreadsheet.import, spreadsheet.export). Teaches cells, aliases, formulas, formatting, import and export, each tool and its errors."
---

# Spreadsheets: tables, formulas and CSV/XLSX

A Spreadsheet holds a table: values with units, aliases, formulas, formatting, and data from or to CSV, TSV or
XLSX files. For model parameters use a VarSet by default; the VarSet skill has the "VarSet or Spreadsheet" table,
the parameter workflow and `expression.set`, `expression.clear` and `expression.list` with the reference syntax.

## Driving a model from a sheet

The VarSet skill's workflow, with a sheet in place of the VarSet:

1. **Make the parameters.** `spreadsheet.create`, then `spreadsheet.set` the values and `spreadsheet.alias` the
   cells the model uses.
2. **Bind** with `expression.set`. A sheet alias is read as `Spreadsheet.thickness` (object name) or
   `<<Dims>>.thickness` (label).
3. **Change a parameter**, not the feature: `spreadsheet.set` on the value cell.

## Formulas

- Inside a sheet, a formula starts with `=` and refers to cells and aliases directly: `=B2 * 2`, `=width / 2`,
  `=<<Params>>.Width + 1 mm`.
- A sheet whose name or label reads like a unit (`S`, `m`) does not parse as `S.alias`; give the sheet a label such
  as `Dims` and write `<<Dims>>.alias`.

## The tools

- `spreadsheet.create {label?}`: a new sheet; returns its name and label.
- `spreadsheet.set {sheet, cells}`: `cells` maps an address to a value. The address is a cell `"B3"`, a range
  `"A1:C4"` or an alias. A number stays a number; a string is read like the sheet editor: `"10 mm"` a quantity,
  `"=B1 * 2"` a formula, anything else text; start with `'` to keep text that looks like a formula. A range takes
  one value for every cell, or an array of rows of values. Returns the cells read back.
- `spreadsheet.get {sheet, cells?}`: read-only. Each cell is `{cell, value, contents}`, plus `alias` and `error`
  when there are any; without `cells`, every non-empty cell and the used `range`. A quantity's `value` is
  `{value, unit}` in FreeCAD's internal units: `"1 m"` reads `{"value": 1000, "unit": "mm"}`, `"1 N"` reads
  `{"value": 1000, "unit": "mm*kg/s^2"}`. `contents` is what was typed.
- `spreadsheet.clear {sheet, cells, all?}`: by default only the contents; alias, style, alignment, display unit,
  colors and a merge stay. `all: true` removes them too and splits a merged cell.
- `spreadsheet.alias {sheet, aliases}`: map a cell (or its current alias) to an alias, or to `null` to clear it.
  Clears run first, so an alias can move to another cell in one call (`{A1: null, A2: "w"}`): formulas and
  bindings keep using `w`. Clearing an alias for good is different: FreeCAD turns `=w * 2` into `=A1 * 2`, listed
  in `rewritten`. Clearing or renaming an alias that another open document uses is refused.
- `spreadsheet.structure {sheet, operations}`: `insert_rows`, `remove_rows`, `insert_columns`, `remove_columns`
  (`at` a row number or column letters, `count`), `column_width` and `row_height` (`size` in pixels; leave it out
  to reset to 100 / 30). Inserted lines go before `at`. FreeCAD moves cells and rewrites formulas and bindings in
  this document; `rewritten` lists each one with `was` (its address before). A reference from another open
  document by cell address (`Doc#Sheet.A5`) would not follow, so that change is refused: give the cell an alias
  and reference the alias instead. Closed documents cannot be checked.
- `spreadsheet.format {sheet, cells, ...}`: `style` (bold, italic, underline) with `style_mode` replace, add or
  remove; `horizontal` (left, center, right) and `vertical` (top, vcenter, bottom), an axis left out stays;
  `display_unit` (how a quantity is shown, e.g. 25.4 mm as `in`; the value does not change); `background` and
  `foreground` `[r, g, b]` or `[r, g, b, a]`, each 0 to 1; `clear` to remove colors or the display unit.
- `spreadsheet.merge {sheet, range}`: a title over a table. The top-left cell (anchor) keeps its contents.
  `spreadsheet.split {sheet, cell}` takes any cell of the merged range.
- `spreadsheet.import {path, sheet?, label?, delimiter?, quote?, escape?}`: an absolute `.csv`, `.tsv` or `.xlsx`
  path. CSV fields go to their cells from A1 and are read like `spreadsheet.set` values. Without `sheet` a new
  sheet is made; into an existing sheet only the file's non-empty fields change cells, and aliases and styles
  stay. `.xlsx` makes one new sheet per worksheet with its defined names as aliases, without units, and takes no
  `sheet`, `label` or CSV options.
- `spreadsheet.export {sheet, path, format?, overwrite?, delimiter?, quote?, escape?}`: read-only on the document.
  Writes each cell's contents from A1 (formulas and quantities as typed), so `spreadsheet.import` rebuilds the
  sheet.

## Errors and how to fix them

Every refused call changes nothing.

- **Formula syntax.** `spreadsheet.set` `B3: '=A1 *' has a syntax error (FreeCAD would store it as text)`: fix the
  formula. To store text that starts with `=`, begin it with `'`.
- **Error cells roll back.** `these cells evaluate to an error, so nothing was changed: B3: ...`: division by zero,
  units that do not match in `+` and `-` (`=10 mm + 2 kg`), an unknown alias, or a cycle. The cells the call set,
  and the cells that depend on them, are checked; errors already in the sheet do not block unrelated edits. Fix
  the formula or the cells it uses, or change them in the same call.
- **Addresses are upper case.** `'b3' is not a cell ... cell addresses are upper case: 'B3'` (FreeCAD reads `b3`
  as an alias). Cells go from A1 to ZZ16384, and one range holds at most 10000 cells. The error lists the sheet's
  aliases.
- **Empty string.** `an empty string would delete the cell; use spreadsheet.clear`.
- **Alias rules.** An alias starts with a letter, then letters, digits or `_`. Refused: a cell address (`B2`), a
  unit (`mm`, `in`), a constant (`pi`), an alias another cell already has (clear it in the same call: clears run
  first), the name or label of any object in the document (`=Box.Length` would then read the cell), an empty
  string (give `null` to clear), and a range (an alias names one cell).
- **Removing rows or columns others use.** `removing row 3 would leave these formulas pointing at other
  cells or at nothing: ...`, or `changing row 2 breaks these formulas: ...` (a formula that used an alias of a
  removed cell): FreeCAD would silently point them at the wrong cell or at nothing. Change those formulas
  (`spreadsheet.set`) or bindings (`expression.set`) first, or remove other lines. An insert that would push a cell
  past ZZ16384 is refused too. Removing lines inside a range (not its first or last cell) shrinks the range, as
  in any spreadsheet (`=sum(A1:A5)` becomes `=sum(A1:A4)`), listed in `rewritten`. `FreeCAD 26.3 cannot remove
  rows 1-5 while these cells in them hold formulas that use cells of the removed lines: B1 (=sum(A1:A5))`: those
  cells go with the lines anyway, so `spreadsheet.clear` them first. Any other FreeCAD failure reads `FreeCAD 26.3
  could not change rows 1-5: ...`, with FreeCAD's own text, also in `details.freecad_error`.
- **Merge.** A one-cell or backwards range (give the top-left cell first), a range that overlaps a merge (split it
  first), or hidden cells that hold contents or an alias (`the merge would delete what the hidden cells hold`:
  move it to the anchor or `spreadsheet.clear` it, `all: true` for an alias) are refused. `spreadsheet.split` on a
  cell that is not merged lists the merged ranges.
- **Format.** A `display_unit` on a cell that is empty, holds a plain number or text, or a quantity of another
  kind is refused; store a quantity first (`"10 mm"`). A color component outside 0..1, `style_mode` without
  `style`, or nothing to change is refused.
- **CSV delimiter.** The delimiter is `,` unless given (a tab for `.tsv`); a file separated by `;` needs
  `"delimiter": ";"`, or each whole line lands in column A. `delimiter`, `quote` and `escape` are one character
  each and all different. A file that is not UTF-8, has no values, or holds a formula with a syntax error is
  refused.
- **Export path.** An absolute path whose extension matches `format` (`.csv` by default, `.tsv`); an existing file
  is replaced only with `"overwrite": true`. Import paths are absolute and must name an existing `.csv`, `.tsv`
  or `.xlsx` file.

## Pitfalls (FreeCAD 26.3)

- A quantity comes back in internal units (mm, mm^2, kg, s, mm*kg/s^2 for N); `display_unit` only changes what the
  sheet shows.
- `spreadsheet.set` on a cell hidden by a merge writes the anchor.
- An alias must exist before a formula uses it: `=wall * 2` set in the same call that should create `wall` fails
  with `Property 'wall' not found`. Set the values, then `spreadsheet.alias`, then the formulas (a cell can get
  its alias while still empty), or write `=B2 * 2`.
- Renaming a sheet alias with `spreadsheet.alias` rewrites the formulas and bindings that used it; read
  `rewritten`.

## Worked example

A `batch` call on a new, empty document.

A size table in a sheet: a merged bold title, values with units, aliases, and a formula; the pad length is bound to
the `height` alias, which is twice `thickness` (volume 100 x 60 x 12 = 72000):

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "spreadsheet.create", "params": {"label": "Dims"}},
      {"command": "spreadsheet.set", "params": {"sheet": "Dims", "cells": {
        "A1": "Plate sizes",
        "A2:B2": [["thickness", "6 mm"]],
        "A3:B3": [["height", "=B2 * 2"]]
      }}},
      {"command": "spreadsheet.alias", "params": {"sheet": "Dims", "aliases": {"B2": "thickness", "B3": "height"}}},
      {"command": "spreadsheet.merge", "params": {"sheet": "Dims", "range": "A1:B1"}},
      {"command": "spreadsheet.format", "params": {"sheet": "Dims", "cells": ["A1"], "style": ["bold"],
        "horizontal": "center", "background": [0.9, 0.9, 0.9]}},
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 100, "height": 60}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 100},
          {"type": "distance", "geo1": 1, "value": 60}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 5}},
      {"command": "expression.set", "params": {"bindings": [
        {"object": "Pad", "property": "Length", "expression": "<<Dims>>.height"}
      ]}},
      {"command": "spreadsheet.get", "params": {"sheet": "Dims", "cells": ["thickness", "height"]}}
    ]
  }
}
```
