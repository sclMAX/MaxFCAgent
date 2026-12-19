---
name: varset
description: "Trigger: model parameters, the main dimensions of a new part, a parametric model driven by named values, binding feature properties to expressions (varset.create, varset.property, varset.get, expression.set, expression.clear, expression.list). Teaches the Params VarSet default, when to use a VarSet or a Spreadsheet, the reference syntax, each tool and its errors."
---

# Parameters and expressions (VarSet)

Drive a model from named values: a VarSet (or a Spreadsheet, the spreadsheet skill) holds the values, and
`expression.set` binds feature properties (a pad length, a placement, a box size, a sketch dimension) to them.
Change the value once and every bound property follows after the recompute.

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

A VarSet `enumeration` such as `Material` only records a choice: the part's physical material, and the density
for a mass, come from a material card (`material.assign`, the material skill).

A VarSet checks each value against its type (a length cannot be negative, a percent is 0..100) and shows it in
the property editor with its unit. A sheet cell takes any text, number, quantity or formula. A VarSet property can
also be computed by an expression (`expression.set` on the VarSet itself), which covers a few derived values
without a sheet. For a Spreadsheet, read the spreadsheet skill.

## Workflow

1. **Look first.** `document.inspect` for the names; `expression.list` (no `object`) lists every binding in the
   document with its current value.
2. **Make the parameters.** `varset.create {label: "Params", properties: [...]}`.
3. **Model.** Build the features with plain values first (the partdesign and sketcher skills).
4. **Bind.** `expression.set {bindings: [{object: "Pad", property: "Length", expression: "<<Params>>.Thickness"}]}`.
5. **Change a parameter**, not the feature: `varset.property` `set`.
6. **Check.** Read `verification` (`recompute` "ok", no `invalid_objects`), and `expression.list` for each bound
   property's value. Do several of these steps in one `batch` for one undo step.

## Expressions

- References: `Name.Property` (`Pad.Length`, `VarSet.Width`), `<<Label>>.Property` or `<<Label>>.alias`, a sheet
  cell `Spreadsheet.B2` or alias `Spreadsheet.width`, a sub-value `Box.Placement.Base.x`. Prefer `<<Label>>`: it
  also works when the label is not a plain identifier.
- Units are allowed and checked: `<<Params>>.Width * 2 + 5 mm`, `30 deg`. Functions: `sin(30 deg)`, `abs()`,
  `min()`, `max()`, `round()`... Integer and float properties take a number without a unit.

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

### Expressions

- `expression.set {bindings: [{object, property, expression}]}`: any property of any object, or a sub-path such
  as `Placement.Base.x` or `Placement.Rotation.Angle` (degrees). A sketch dimension is `Constraints.<name>`: a
  named, driving dimension (name it with `sketch.edit` `rename_constraint`; the sketcher skill). Every binding
  is checked after the recompute and the whole call is rolled back on any error. Returns each binding with its value.
- `expression.clear {bindings: [{object, property}]}`: the property keeps its last value; set it again with
  `object.set`. It clears any binding as `expression.list` names it, also a sketch's `Constraints[3]` that the
  FreeCAD GUI made for an unnamed constraint.
- `expression.list {object?}`: read-only; object, property, expression and current value. A binding that no
  longer evaluates has `value` null and an `error`.
- `object.set` sets plain values; it does not bind.

## Errors and how to fix them

Every refused call changes nothing.

- **Expression syntax.** In `expression.set` a syntax error is an invalid param with a hint such as
  `Sheet.width * 2`.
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

## Pitfalls (FreeCAD 26.3)

- `object.set` on a bound property is overwritten by the expression at the next recompute; clear the binding first.

## Worked example

A `batch` call on a new, empty document.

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
