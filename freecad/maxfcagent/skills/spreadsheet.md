---
name: spreadsheet
description: "Trigger: model parameters, the main dimensions of a new part, a parametric model driven by named values, tables, formulas or CSV/XLSX data (varset.create, varset.property, varset.get, spreadsheet.create, spreadsheet.set, spreadsheet.get, spreadsheet.clear, spreadsheet.alias, spreadsheet.structure, spreadsheet.format, spreadsheet.merge, spreadsheet.split, spreadsheet.import, spreadsheet.export, expression.set, expression.clear, expression.list). Teaches when to use a VarSet or a Spreadsheet, binding properties to expressions, each tool and its errors."
---

# Parameters, spreadsheets and expressions

Drive a model from named values: a VarSet or a Spreadsheet holds the values, and `expression.set` binds feature
properties (a pad length, a placement, a box size) to them. Change the value once and every bound property
follows after the recompute.

## VarSet or Spreadsheet

**Use a VarSet by default for model parameters.** Use a Spreadsheet only when you need what a table gives.

This is the default for every new part, even when the user did not say "parametric": its main dimensions (overall
size, thickness, key hole diameters, counts, spacing) go to a VarSet labelled `Params` and are bound; minor detail
(small chamfers, fillets, clearances that follow from the main sizes) stays fixed. Reuse an existing `Params`
VarSet instead of making a second one. Skip it for a quick throwaway shape or when the user wants fixed values.

| Need | Use |
|---|---|
| Named model dimensions (thickness, width, hole diameter), with units | VarSet |
| A typed value: length, distance (signed), angle, area, volume, mass, force, pressure, time, float, integer, percent, bool, string | VarSet |
| A choice from a list (material, size class) | VarSet `enumeration` |
| Grouping and tooltips in the property editor, so the user finds and edits the values | VarSet `group`, `tooltip` |
| A table the user reads as a table (bill of materials, size table) | Spreadsheet |
| Chained calculations: values computed from other values, several steps | Spreadsheet formulas |
| Data from or to a file: CSV, TSV, XLSX | Spreadsheet `spreadsheet.import`, `spreadsheet.export` |
| Variants: several rows of sizes, one picked by a formula | Spreadsheet |
| Headers, bold, colors, merged titles | Spreadsheet `spreadsheet.format`, `spreadsheet.merge` |

A VarSet checks each value against its type (a length cannot be negative, a percent is 0..100) and shows it in
the property editor with its unit. A sheet cell takes any text, number, quantity or formula. A VarSet property can
also be computed by an expression (`expression.set` on the VarSet itself), which covers a few derived values
without a sheet.

## Workflow

1. **Look first.** `document.inspect` for the names; `expression.list` (no `object`) lists every binding in the
   document with its current value.
2. **Make the parameters.** `varset.create {label: "Params", properties: [...]}`, or `spreadsheet.create`, then
   `spreadsheet.set` the values and `spreadsheet.alias` the cells the model uses.
3. **Model.** Build the features with plain values first (the partdesign and sketcher skills).
4. **Bind.** `expression.set {bindings: [{object: "Pad", property: "Length", expression: "<<Params>>.Thickness"}]}`.
   A sheet alias is read as `Spreadsheet.thickness` (object name) or `<<Dims>>.thickness` (label).
5. **Change a parameter**, not the feature: `varset.property` `set`, or `spreadsheet.set` on the value cell.
6. **Check.** Read `verification` (`recompute` "ok", no `invalid_objects`), and `expression.list` for each bound
   property's value. Do several of these steps in one `batch` for one undo step.

## Expressions

- References: `Name.Property` (`Pad.Length`, `VarSet.Width`), `<<Label>>.Property` or `<<Label>>.alias`, a sheet
  cell `Spreadsheet.B2` or alias `Spreadsheet.width`, a sub-value `Box.Placement.Base.x`. Prefer `<<Label>>`: it
  also works when the label is not a plain identifier.
- Units are allowed and checked: `<<Params>>.Width * 2 + 5 mm`, `30 deg`. Functions: `sin(30 deg)`, `abs()`,
  `min()`, `max()`, `round()`... Integer and float properties take a number without a unit.
- Inside a sheet, a formula starts with `=` and refers to cells and aliases directly: `=B2 * 2`, `=width / 2`,
  `=<<Params>>.Width + 1 mm`.
- A sheet whose name or label reads like a unit (`S`, `m`) does not parse as `S.alias`; give the sheet a label such
  as `Dims` and write `<<Dims>>.alias`.

## The tools

### VarSet

- `varset.create {label?, properties?}`: a new VarSet; each property `{name, type, value?, group?, tooltip?,
  options?}` as in `add`. Returns the VarSet with its properties.
- `varset.property {varset, operations}`: an ordered list, one undo step; if one operation fails none is applied.
  The whole list is first tried on a copy, so a refused call never touches the real VarSet.
  - `add {name, type, value?, group?, tooltip?, options?}` (options: the values of an `enumeration`, required for
    it and refused for other types);
  - `set {name, value}`;
  - `rename {name, to}`: FreeCAD rewrites every expression that uses it; at most one rename of a property per
    call. A property a sheet cell uses cannot be renamed (see the errors below);
  - `remove {name}`.
- `varset.get {varset}`: read-only; each property's name, type, value, unit, group, tooltip, options and the
  expression that computes it, if any.
- Values: a quantity takes a number in the stored unit (mm, deg, mm^2, mm^3, kg, s, ...) or a string with a unit
  (`"2 cm"`, `"45 deg"`). An enumeration takes one of its options.

### Spreadsheet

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

### Expressions

- `expression.set {bindings: [{object, property, expression}]}`: any property of any object, or a sub-path such
  as `Placement.Base.x` or `Placement.Rotation.Angle` (degrees). Every binding is checked after the recompute and
  the whole call is rolled back on any error. Returns each binding with its value.
- `expression.clear {bindings: [{object, property}]}`: the property keeps its last value; set it again with
  `object.set`.
- `expression.list {object?}`: read-only; object, property, expression and current value. A binding that no
  longer evaluates has `value` null and an `error`.
- `object.set` sets plain values; it does not bind.

## Errors and how to fix them

Every refused call changes nothing.

- **Formula syntax.** `spreadsheet.set` `B3: '=A1 *' has a syntax error (FreeCAD would store it as text)`: fix the
  formula. To store text that starts with `=`, begin it with `'`. In `expression.set` a syntax error is an
  invalid param with a hint such as `Sheet.width * 2`.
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
- **VarSet rename refused.** FreeCAD 26.3 renames half-way and cannot undo it in two cases, so both are refused
  and nothing changes: `X is used by spreadsheet cells (...)`, and `FreeCAD 26.3 cannot rename X now ...: an undo
  or redo step of an open document holds spreadsheet cells` (a property expressions use, after any
  `spreadsheet.set`). Do it by hand: `varset.property` `add` the new name with the same type and value, repoint
  each binding with `expression.set` and each cell with `spreadsheet.set`, then `varset.property` `remove` the old
  one. A rename used only by expressions works while no sheet cell sits in the undo history; saving, closing and
  reopening the documents clears that history, so the plain rename works again. If a rename still
  fails half-way it is undone: `the rename was undone and nothing was changed`; an `execution_error` that says
  `undoing it failed too` names what is left, so check it with `varset.get` and `expression.list`.
- **VarSet remove refused.** `X is used by the expressions of ...; removing it would leave them pointing at nothing`
  (FreeCAD itself reports no error): change or clear those expressions first (`expression.clear`,
  `spreadsheet.set`), or rename instead. The check sees expressions in the documents that are open; a closed
  document that uses the VarSet is not seen, so open it before removing or renaming a property it uses.
- **VarSet values.** A value of the wrong type names the type and what to give (`give a number in mm or a string
  with a unit such as "20 mm"`, `give one of: Steel, Aluminium`). A value FreeCAD would clamp (a negative length,
  a percent over 100, an angle over 360) is refused: use `distance` for a signed length. A property computed by
  an expression cannot be `set`: clear the expression or set the properties it uses. An unknown type lists the
  types and the closest; a name starts with a letter (accented letters too) or `_`, then letters, digits or `_`;
  duplicate enumeration options, an empty `operations` list, an existing name, a bad name (`1bad`) and built-in
  properties (`Label`, `Visibility`, ...) are refused; an unknown property lists the closest.
- **Dangling expressions.** `expression.set` `... does not evaluate: ...`: a reference to an object, property or
  alias that does not exist. FreeCAD would accept it and only mark the object invalid later, so the call is
  refused; reference an existing object by Name or `<<Label>>` and one of its properties or aliases. A cyclic
  reference (`Pad.Length = Pad.Length + 1`) and an unknown target property (the error lists the closest names)
  are refused as well.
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
- `object.set` on a bound property is overwritten by the expression at the next recompute; clear the binding first.

## Worked examples

Each block is a `batch` call on a new, empty document.

A 100 x 60 plate whose thickness is a VarSet parameter: the pad is bound to `<<Params>>.Thickness`, the parameter
goes from 8 to 12 mm, and `expression.list` shows the pad's new length (volume 100 x 60 x 12 = 72000):

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "varset.create", "params": {"label": "Params", "properties": [
        {"name": "Thickness", "type": "length", "value": "8 mm", "group": "Plate", "tooltip": "Plate thickness"},
        {"name": "Material", "type": "enumeration", "options": ["Steel", "Aluminium"], "value": "Steel"}
      ]}},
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
        {"object": "Pad", "property": "Length", "expression": "<<Params>>.Thickness"}
      ]}},
      {"command": "varset.property", "params": {"varset": "Params", "operations": [
        {"op": "set", "name": "Thickness", "value": "12 mm"}
      ]}},
      {"command": "expression.list", "params": {"object": "Pad"}}
    ]
  }
}
```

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
