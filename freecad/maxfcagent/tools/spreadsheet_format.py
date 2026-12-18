# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 2, T4: spreadsheet.format, spreadsheet.merge and spreadsheet.split (odd/tasks/wave2-spreadsheet.md).

Every call that 26.3 would ignore, or store as garbage, without a word is refused up front: an unknown style
(stored as given), conflicting alignments (the last one wins), a display unit on a cell that holds no quantity
or a quantity of another kind, a color component outside 0..1, a one-cell or overlapping merge (no-op), a
reversed merge range (stored as a broken cell with a span of 0), splitting a cell that is not merged (no-op),
and a merge that would delete the contents or alias of its hidden cells.
"""

import FreeCAD as App

from .. import refs
from ..errors import EXECUTION_ERROR, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .spreadsheet import _invalid, _json_value, cell_name, expand, find_sheet, merged_ranges, parse_cell, parse_range, \
    range_text

STYLES = ("bold", "italic", "underline")
HORIZONTAL = ("left", "center", "right")
VERTICAL = ("top", "vcenter", "bottom")
CLEARABLE = ("background", "foreground", "display_unit")
_CHANGES = ("style", "horizontal", "vertical", "display_unit", "background", "foreground", "clear")


def _inside(bounds, column, row):
    return bounds[0] <= column <= bounds[2] and bounds[1] <= row <= bounds[3]


def _merge_of(merges, column, row):
    """``(anchor, bounds)`` of the merged range that holds the cell, or None."""
    for anchor, bounds in merges.items():
        if _inside(bounds, column, row):
            return anchor, bounds
    return None


def _listed(merges):
    return ", ".join(sorted(range_text(b) for b in merges.values())) or "none"


def _targets(sheet, addresses):
    """Every cell of ``addresses``; a cell hidden by a merge counts as its anchor, which 26.3 formats instead."""
    if not addresses:
        raise _invalid("params.cells", "give at least one cell, range or alias, e.g. [\"A1:C1\"]")
    merges = merged_ranges(sheet)
    cells = []
    for index, text in enumerate(addresses):
        for cell in expand(sheet, text, "params.cells[%d]" % index):
            merge = _merge_of(merges, *parse_cell(cell))
            cells.append(merge[0] if merge else cell)
    return list(dict.fromkeys(cells))


def _color(value, path):
    if len(value) not in (3, 4) or any(not 0 <= v <= 1 for v in value):
        raise _invalid(path, "give [r, g, b] or [r, g, b, a], each 0 to 1, e.g. [1, 0.5, 0]; got %s" % (value,))
    return tuple(float(v) for v in value) + ((1.0,) if len(value) == 3 else ())


def _quantity_kind(sheet, cell):
    """``(unit, None)`` of a cell that holds a quantity, or ``(None, what it holds instead)``."""
    if not sheet.getContents(cell):
        return None, "is empty"
    try:
        value = sheet.get(cell)
    except ValueError:
        return None, "has no value (a pending recompute or a cycle)"
    if hasattr(value, "Unit") and hasattr(value, "Value"):
        return value.Unit, None
    if isinstance(value, (int, float)):
        return None, "holds a number without a unit"
    return None, "holds text"


def _check_display_unit(sheet, cells, unit):
    path = "params.display_unit"
    if not unit.strip():
        raise _invalid(path, "give a unit such as \"cm\"; to remove a display unit use clear: [\"display_unit\"]")
    try:
        wanted = App.Units.Quantity(unit).Unit
    except Exception:  # 26.3 raises ValueError or a Base.ParserError for text that is not a unit
        wanted = None
    if wanted is None or wanted == App.Units.Quantity("1").Unit:
        raise _invalid(path, "%r is not a unit; give one such as mm, cm, in, m^2, deg or N/mm^2" % unit)
    wrong = []
    for cell in cells:
        held, what = _quantity_kind(sheet, cell)
        if held is None:
            wrong.append("%s %s" % (cell, what))
        elif held != wanted:
            wrong.append("%s is %s, another kind of quantity than %r" % (cell, _json_value(sheet.get(cell)), unit))
    if wrong:
        raise _invalid(path, "a display unit only changes how a quantity is shown, and %s. Give only cells that "
                       "hold a quantity of the same kind (store one with spreadsheet.set, e.g. \"10 mm\")"
                       % "; ".join(wrong))  # fmt: skip


def _check_format(sheet, params, cells):
    mode = params.get("style_mode", "replace")
    if "style_mode" in params and "style" not in params:
        raise _invalid("params.style_mode", "style_mode needs style, e.g. {\"style\": [\"bold\"], \"style_mode\": "
                       "\"add\"}")  # fmt: skip
    if not any(key in params for key in _CHANGES):
        raise _invalid("params", "nothing to change; give at least one of %s" % ", ".join(_CHANGES))
    if mode != "replace" and not params.get("style"):
        raise _invalid("params.style", "style_mode %s needs at least one of %s" % (mode, ", ".join(STYLES)))
    clear = params.get("clear")
    if clear is not None:
        if not clear:
            raise _invalid("params.clear", "give at least one of %s" % ", ".join(CLEARABLE))
        both = [name for name in clear if name in params]
        if both:
            raise _invalid("params.clear", "%s is both set and cleared; give it once" % ", ".join(both))
    colors = {key: _color(params[key], "params." + key) for key in ("background", "foreground") if key in params}
    if "display_unit" in params:
        _check_display_unit(sheet, cells, params["display_unit"])
    return colors


def read_format(sheet, cell):
    """``{cell}`` plus style, alignment, display_unit, background and foreground when the cell has them."""
    entry = {"cell": cell}
    style = sheet.getStyle(cell)
    if style:
        entry["style"] = sorted(style)
    alignment = sheet.getAlignment(cell) or ()
    axes = {"horizontal": [a for a in alignment if a in HORIZONTAL],
            "vertical": [a for a in alignment if a in VERTICAL]}
    if any(axes.values()):
        entry["alignment"] = {axis: found[0] for axis, found in axes.items() if found}
    unit = sheet.getDisplayUnit(cell)
    if unit:
        entry["display_unit"] = unit
    for key, getter in (("background", sheet.getBackground), ("foreground", sheet.getForeground)):
        color = getter(cell)
        if color is not None:
            entry[key] = [round(v, 4) for v in color]
    return entry


def format_cells(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    cells = _targets(sheet, params["cells"])
    colors = _check_format(sheet, params, cells)
    mode = params.get("style_mode", "replace")
    alignment = "|".join(params[axis] for axis in ("horizontal", "vertical") if axis in params)
    clear = params.get("clear", ())
    for cell in cells:
        if "style" in params:
            sheet.setStyle(cell, "|".join(params["style"]), mode)
        if alignment:
            sheet.setAlignment(cell, alignment, "keep")  # keep: an axis left out stays as it is
        if "display_unit" in params:
            sheet.setDisplayUnit(cell, params["display_unit"])
        if "display_unit" in clear:
            sheet.setDisplayUnit(cell, "")
        for key, setter, clearer in (("background", sheet.setBackground, sheet.clearBackground),
                                     ("foreground", sheet.setForeground, sheet.clearForeground)):  # fmt: skip
            if key in colors:
                setter(cell, colors[key])
            if key in clear:
                clearer(cell)
    return {"sheet": sheet.Name, "cells": [read_format(sheet, c) for c in cells]}


def _corners(sheet, text, path):
    """``(first, last)`` corners, as written, of a range "A1:B2"."""
    parse_range(sheet, text, path)  # a bad address or alias is refused with the usual message
    parts = text.split(":")
    return [parse_range(sheet, part, path)[:2] for part in (parts[0], parts[-1])]


def merge(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    path, text = "params.range", params["range"]
    (c1, r1), (c2, r2) = _corners(sheet, text, path)
    bounds = (min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2))
    if (c1, r1) == (c2, r2):
        raise _invalid(path, "%r is one cell; a merge needs a range of at least 2 cells, e.g. \"A1:B1\"" % text)
    if c2 < c1 or r2 < r1:
        raise _invalid(path, "%r runs backwards; give the top-left cell first: %r" % (text, range_text(bounds)))
    merges = merged_ranges(sheet)
    overlapped = {a: b for a, b in merges.items() if not (b[2] < bounds[0] or b[0] > bounds[2] or b[3] < bounds[1]
                                                           or b[1] > bounds[3])}  # fmt: skip
    if overlapped:
        raise _invalid(path, "%s overlaps the merged range %s; split it first with spreadsheet.split"
                       % (range_text(bounds), _listed(overlapped)))  # fmt: skip
    anchor = cell_name(bounds[0], bounds[1])
    lost = []
    for cell in sheet.getUsedCells():
        if cell == anchor or not _inside(bounds, *parse_cell(cell)):
            continue
        if sheet.getContents(cell):
            lost.append("%s (contents %r)" % (cell, sheet.getContents(cell)))
        if sheet.getAlias(cell):
            lost.append("%s (alias %r)" % (cell, sheet.getAlias(cell)))
    if lost:
        raise _invalid(path, "the merge would delete what the hidden cells hold: %s. Only %s is kept; move it "
                       "there, or remove it first with spreadsheet.clear (all: true also removes an alias)"
                       % (", ".join(lost), anchor))  # fmt: skip
    sheet.mergeCells(range_text(bounds))
    if merged_ranges(sheet).get(anchor) != bounds:
        raise ToolError(EXECUTION_ERROR, "spreadsheet.merge: FreeCAD did not merge %s" % range_text(bounds))
    return {"sheet": sheet.Name, "merged": range_text(bounds), "anchor": anchor}


def split(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    path, text = "params.cell", params["cell"]
    if ":" in text:
        raise _invalid(path, "give one cell of the merged range, e.g. its top-left cell, not the range %r" % text)
    column, row = parse_range(sheet, text, path)[:2]
    merges = merged_ranges(sheet)
    found = _merge_of(merges, column, row)
    if found is None:
        raise _invalid(path, "%s is not in a merged range; merged ranges: %s" % (text, _listed(merges)))
    anchor, bounds = found
    sheet.splitCell(anchor)
    if anchor in merged_ranges(sheet):
        raise ToolError(EXECUTION_ERROR, "spreadsheet.split: FreeCAD did not split %s" % range_text(bounds))
    return {"sheet": sheet.Name, "split": range_text(bounds), "anchor": anchor}


_SHEET_PARAM = {"type": "string", "description": "Spreadsheet name or label."}
_COLOR = {"type": "array", "items": {"type": "number"}, "description": "[r, g, b] or [r, g, b, a], each 0 to 1; "
          "alpha defaults to 1."}  # fmt: skip

FORMAT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "cells"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "cells": {
            "type": "array",
            "items": {"type": "string"},
            "description": 'Cells ("B3"), ranges ("A1:C4") or aliases. A cell hidden by a merge formats its anchor.',
        },
        "style": {"type": "array", "items": {"type": "string", "enum": list(STYLES)},
                  "description": "Text styles; with style_mode replace, [] removes every style."},
        "style_mode": {"type": "string", "enum": ["replace", "add", "remove"],
                       "description": "replace (default): the cell gets exactly style; add or remove: only those."},
        "horizontal": {"type": "string", "enum": list(HORIZONTAL), "description": "Horizontal alignment."},
        "vertical": {"type": "string", "enum": list(VERTICAL), "description": "Vertical alignment (vcenter: middle)."},
        "display_unit": {"type": "string", "description": "Unit a quantity is shown in, e.g. \"cm\"; the value does "
                         "not change. Only for cells that hold a quantity of the same kind."},
        "background": dict(_COLOR, description="Background color: " + _COLOR["description"]),
        "foreground": dict(_COLOR, description="Text color: " + _COLOR["description"]),
        "clear": {"type": "array", "items": {"type": "string", "enum": list(CLEARABLE)},
                  "description": "Formatting to remove."},
    },
}  # fmt: skip

MERGE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "range"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "range": {"type": "string", "description": 'Range of at least 2 cells, top-left first, e.g. "A1:C1".'},
    },
}

SPLIT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "cell"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "cell": {"type": "string", "description": "Any cell of the merged range, e.g. its top-left cell."},
    },
}

FORMAT_DOC = (
    "Format spreadsheet cells, one call, one undo step: style (bold, italic, underline; style_mode replace, add "
    "or remove), horizontal and vertical alignment (an axis left out stays), display_unit (how a quantity is "
    "shown, e.g. 25.4 mm as 1 in; the value does not change), background and foreground colors, and clear to "
    "remove colors or the display unit. A display unit on a cell without a quantity of that kind, a color "
    "component outside 0..1 or nothing to change is refused and changes nothing. Returns each cell's formatting."
)

MERGE_DOC = (
    "Merge a range of spreadsheet cells into one (e.g. a title over a table); the top-left cell (the anchor) "
    "keeps its contents and shows over the range. A one-cell or backwards range, a range that overlaps a merge "
    "(split it first), or hidden cells that hold contents or an alias (the merge would delete them; clear or move "
    "them first) are refused. Returns the merged range and its anchor."
)

SPLIT_DOC = (
    "Split a merged spreadsheet range back into cells, given any cell of it; the anchor keeps its contents. A "
    "cell that is not merged is refused and the error lists the merged ranges. Returns the range that was split."
)


def register(registry):
    registry.register(
        "spreadsheet.format",
        _with_example(FORMAT_DOC, {"sheet": "Spreadsheet", "cells": ["A1:C1"], "style": ["bold"],
                                   "horizontal": "center", "background": [0.9, 0.9, 0.9]}),  # fmt: skip
        FORMAT_INPUT,
        format_cells,
        mutating=True,
    )
    registry.register(
        "spreadsheet.merge",
        _with_example(MERGE_DOC, {"sheet": "Spreadsheet", "range": "A1:C1"}),
        MERGE_INPUT,
        merge,
        mutating=True,
    )
    registry.register(
        "spreadsheet.split",
        _with_example(SPLIT_DOC, {"sheet": "Spreadsheet", "cell": "A1"}),
        SPLIT_INPUT,
        split,
        mutating=True,
    )
