# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 2: spreadsheet tools (odd/tasks/wave2-spreadsheet.md).

T2: spreadsheet.create, spreadsheet.set, spreadsheet.get and spreadsheet.clear. The module-level helpers
(``find_sheet``, ``parse_range``, ``expand``, ``read_cell``, ``error_cells``, ``check_recompute``) are shared by
the later spreadsheet tasks.
"""

import re
# Audited: only parses XML that FreeCAD itself writes (added nosec B405)
import xml.etree.ElementTree as ET  # nosec B405

from .. import refs
from ..errors import INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

SHEET = "Spreadsheet::Sheet"
MAX_ROW = 16384  # FreeCAD 26.3 cell limits: columns A..ZZ, rows 1..16384
MAX_COLUMN = 26 + 26 * 26
MAX_CELLS = 10000  # cells one call may expand a range to; A1:ZZ16384 alone is 11.5 million
_CELL_RE = re.compile(r"^([A-Z]{1,2})([1-9][0-9]*)$")
_NO_VALUE = "no value after the recompute: a cyclic reference, or the sheet needs a recompute"


def _invalid(path, message, **details):
    details["path"] = path
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), details)


def find_sheet(doc, ref, path="params.sheet"):
    """The Spreadsheet::Sheet named or labelled ``ref``."""
    return refs.find_object(doc, ref, path, type_id=SHEET, what="spreadsheet")


def column_letters(column):
    """1 -> "A", 27 -> "AA"."""
    letters = ""
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def cell_name(column, row):
    return "%s%d" % (column_letters(column), row)


def parse_cell(text):
    """``(column, row)``, both 1-based, of an upper-case address such as "B3"; None if it is not one."""
    match = _CELL_RE.match(text)
    if match is None:
        return None
    column = 0
    for letter in match.group(1):
        column = column * 26 + ord(letter) - ord("A") + 1
    row = int(match.group(2))
    return (column, row) if row <= MAX_ROW else None


def _aliases(sheet):
    return sorted(a for a in (sheet.getAlias(c) for c in sheet.getUsedCells()) if a)


def _address_error(sheet, text, path):
    message = "%r is not a cell (A1 to ZZ%d), a range (A1:B3) or an alias of %s" % (text, MAX_ROW, sheet.Label)
    if parse_cell(text.upper()) is not None:
        message += "; cell addresses are upper case: %r" % text.upper()
    aliases = _aliases(sheet)
    message += "; aliases: %s" % (", ".join(aliases[:50]) if aliases else "none")
    return _invalid(path, message)


def _end(sheet, text, path, whole):
    cell = parse_cell(text)
    if cell is None and text:
        target = sheet.getCellFromAlias(text)
        cell = parse_cell(target) if target else None
    if cell is None:
        raise _address_error(sheet, whole, path)
    return cell


def parse_range(sheet, text, path):
    """``(first column, first row, last column, last row)`` of a cell, a range "A1:B3" or an alias."""
    parts = text.split(":")
    if len(parts) > 2:
        raise _address_error(sheet, text, path)
    first = _end(sheet, parts[0], path, text)
    last = _end(sheet, parts[-1], path, text)
    return (min(first[0], last[0]), min(first[1], last[1]), max(first[0], last[0]), max(first[1], last[1]))


def range_rows(bounds):
    """The cell names of ``bounds``, as a list of rows."""
    c1, r1, c2, r2 = bounds
    return [[cell_name(c, r) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]


def sized_rows(sheet, text, path):
    """``range_rows`` of a cell, range or alias of at most MAX_CELLS cells."""
    c1, r1, c2, r2 = bounds = parse_range(sheet, text, path)
    count = (c2 - c1 + 1) * (r2 - r1 + 1)
    if count > MAX_CELLS:
        raise _invalid(path, "%r has %d cells; give at most %d per call" % (text, count, MAX_CELLS))
    return range_rows(bounds)


def expand(sheet, text, path):
    """Every cell of a cell, range or alias, row by row; at most MAX_CELLS."""
    return [cell for row in sized_rows(sheet, text, path) for cell in row]


def range_text(bounds):
    """(1, 1, 2, 2) -> "A1:B2"."""
    return "%s:%s" % (cell_name(bounds[0], bounds[1]), cell_name(bounds[2], bounds[3]))


def merged_ranges(sheet):
    """``{anchor: (first column, first row, last column, last row)}`` of every merged range of ``sheet``.

    26.3 has no Python call that reads a merge (the hidden cells read as empty, with no style); the sheet's
    Content XML stores it as rowSpan and colSpan on the anchor cell of the ``cells`` property.
    """
    found = {}
    # Audited: FreeCAD writes this XML from the open sheet, it is not a file's text (added nosec B314)
    for prop in ET.fromstring(sheet.Content.strip()).iter("Property"):  # nosec B314
        if prop.get("name") != "cells":
            continue
        for node in prop.iter("Cell"):
            rows, columns = int(node.get("rowSpan", 1)), int(node.get("colSpan", 1))
            cell = parse_cell(node.get("address", ""))
            if cell is not None and (rows > 1 or columns > 1):
                found[node.get("address")] = (cell[0], cell[1], cell[0] + columns - 1, cell[1] + rows - 1)
    return found


def _json_value(value):
    """Numbers as numbers, a quantity as {value, unit} in FreeCAD's internal units, anything else as text."""
    if isinstance(value, (int, float)):
        return value
    if hasattr(value, "Unit") and hasattr(value, "Value"):
        parts = str(value).split(" ", 1)  # "6.0 mm^2"; a dimensionless quantity has no unit part
        return {"value": value.Value, "unit": parts[1]} if len(parts) == 2 else value.Value
    return value if isinstance(value, str) else str(value)


def read_cell(sheet, cell):
    """``{cell, value, contents}``, plus ``alias`` and ``error`` when there are any."""
    contents = sheet.getContents(cell)
    entry = {"cell": cell, "value": None, "contents": contents}
    alias = sheet.getAlias(cell)
    if alias:
        entry["alias"] = alias
    if contents:
        try:
            value = sheet.get(cell)
        except ValueError:  # a cell that has not been computed (a cycle, or a pending recompute)
            entry["error"] = _NO_VALUE
        else:
            if contents.startswith("=") and isinstance(value, str) and value.startswith("ERR: "):
                entry["error"] = value[len("ERR: "):]
            else:
                entry["value"] = _json_value(value)
    return entry


def error_cells(sheet):
    """``{cell: message}`` of every non-empty cell whose value is an error."""
    found = {}
    for cell in sheet.getNonEmptyCells():
        error = read_cell(sheet, cell).get("error")
        if error is not None:
            found[cell] = error
    return found


def snapshot(sheet, cells):
    """What ``check_recompute`` needs to put ``cells`` back: the sheet's errors and each cell's contents and alias."""
    return {
        "invalid": "Invalid" in sheet.State,
        "errors": error_cells(sheet),
        "cells": {c: (sheet.getContents(c), sheet.getAlias(c)) for c in cells},
    }


def check_recompute(sheet, before, path="params.cells"):
    """Recompute; a cell newly in error, or a sheet newly invalid, rejects the call.

    The transaction is aborted by the caller's raise; the cells are put back and recomputed first, because
    an abort restores the contents but leaves the sheet marked Invalid.
    """
    doc = sheet.Document
    doc.recompute()
    written = before["cells"]
    errors = {c: m for c, m in error_cells(sheet).items() if c in written or c not in before["errors"]}
    if not errors and ("Invalid" not in sheet.State or before["invalid"]):
        return
    if errors:
        listed = [{"cell": c, "error": m} for c, m in sorted(errors.items(), key=lambda i: parse_cell(i[0])[::-1])]
        message = "these cells evaluate to an error, so nothing was changed: %s. Fix the formulas or the cells " \
            "they refer to (units must match in + and -)" % "; ".join("%s: %s" % (e["cell"], e["error"]) for e in listed)
    else:
        listed = [{"cell": c, "error": "possible cyclic reference"} for c in written]
        message = "the sheet is invalid after the recompute, most likely a cyclic reference among %s, so nothing " \
            "was changed; make sure no formula refers back to itself" % ", ".join(written)
    for cell, (contents, alias) in written.items():
        if contents:
            sheet.set(cell, contents)
        else:
            sheet.clear(cell)
        if alias and sheet.getAlias(cell) != alias:
            sheet.setAlias(cell, alias)
    doc.recompute()
    raise _invalid(path, message, cells=listed)


def _text(value, path):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise _invalid(path, "give a number or a string, got %r" % (value,))
    if isinstance(value, str):
        if value == "":
            raise _invalid(path, "an empty string would delete the cell; use spreadsheet.clear")
        return value
    return repr(value) if isinstance(value, float) else str(value)


def _writes(sheet, cells):
    """``[(cell, text, path)]`` of a ``cells`` map, checked before anything is written."""
    writes = []
    for key, value in cells.items():
        path = "params.cells." + key
        rows = sized_rows(sheet, key, path)
        if isinstance(value, list):
            shape = (len(rows), len(rows[0]))
            if len(value) != shape[0] or any(not isinstance(r, list) or len(r) != shape[1] for r in value):
                raise _invalid(path, "give %d rows of %d values (or one value for every cell), got %s"
                               % (shape[0], shape[1], value))  # fmt: skip
            for cell_row, value_row in zip(rows, value):
                writes.extend((c, _text(v, path), path) for c, v in zip(cell_row, value_row))
        else:
            text = _text(value, path)
            writes.extend((c, text, path) for row in rows for c in row)
    return writes


def create(params):
    doc = refs.find_document(params.get("document"))
    sheet = doc.addObject(SHEET, "Spreadsheet")
    if "label" in params:
        sheet.Label = params["label"]
    return {"name": sheet.Name, "label": sheet.Label}


def set_cells(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    if not params["cells"]:
        raise _invalid("params.cells", "give at least one cell")
    writes = _writes(sheet, params["cells"])
    written = list(dict.fromkeys(c for c, _, _ in writes))
    before = snapshot(sheet, written)
    for cell, text, _ in writes:
        sheet.set(cell, text)
    for cell, text, path in writes:
        if text.startswith("=") and sheet.getContents(cell).startswith("'"):
            raise _invalid(path, "%s: %r has a syntax error (FreeCAD would store it as text). Fix the formula, "
                           "e.g. \"=A1 * 2\"; to store text that starts with =, begin it with ': \"'%s\""
                           % (cell, text, text))  # fmt: skip
    check_recompute(sheet, before)
    return {"sheet": sheet.Name, "cells": [read_cell(sheet, c) for c in written]}


def _requested(sheet, addresses):
    cells = []
    for index, text in enumerate(addresses):
        cells.extend(expand(sheet, text, "params.cells[%d]" % index))
    return list(dict.fromkeys(cells))


def get_cells(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    if "cells" in params:
        cells = _requested(sheet, params["cells"])
        used = None
    else:
        cells = sheet.getNonEmptyCells()
        first, last = sheet.getNonEmptyRange()
        used = None if not cells else "%s:%s" % (first, last)
    return {"sheet": sheet.Name, "range": used, "cells": [read_cell(sheet, c) for c in cells]}


def _attributes(sheet, cell):
    """The setters and values that put back what a contents-only clear keeps."""
    kept = [
        (sheet.setAlias, sheet.getAlias(cell)),
        (sheet.setStyle, "|".join(sorted(sheet.getStyle(cell) or ()))),
        (sheet.setAlignment, "|".join(sorted(sheet.getAlignment(cell) or ()))),
        (sheet.setDisplayUnit, sheet.getDisplayUnit(cell)),
        (sheet.setForeground, sheet.getForeground(cell)),
        (sheet.setBackground, sheet.getBackground(cell)),
    ]
    return [(setter, value) for setter, value in kept if value]


def clear_cells(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    everything = params.get("all", False)
    bounds = [parse_range(sheet, t, "params.cells[%d]" % i) for i, t in enumerate(params["cells"])]
    used = sheet.getUsedCells()
    cleared = []
    for c1, r1, c2, r2 in bounds:  # only cells that hold something, so a huge range costs nothing
        inside = [c for c in used if c1 <= parse_cell(c)[0] <= c2 and r1 <= parse_cell(c)[1] <= r2]
        cleared.extend(sorted(inside, key=lambda c: parse_cell(c)[::-1]))
    cleared = [c for c in dict.fromkeys(cleared) if everything or sheet.getContents(c)]
    before = snapshot(sheet, cleared)
    merges = {} if everything else merged_ranges(sheet)
    for cell in cleared:
        kept = [] if everything else _attributes(sheet, cell)
        sheet.clear(cell, True)  # 26.3 deletes the whole cell, merge included; a contents-only clear puts the rest back
        for setter, value in kept:
            setter(cell, value)
        if cell in merges:
            sheet.mergeCells(range_text(merges[cell]))
    check_recompute(sheet, before)
    return {"sheet": sheet.Name, "cleared": cleared}


_SHEET_PARAM = {"type": "string", "description": "Spreadsheet name or label."}
_VALUE = {"type": ["number", "string"]}
_ADDRESSES = {
    "type": "array",
    "items": {"type": "string"},
    "description": 'Cells ("B3"), ranges ("A1:C4") or aliases ("width"). Addresses are upper case, A1 to ZZ16384.',
}

CREATE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "document": DOCUMENT_PARAM,
        "label": {"type": "string", "description": "Label of the sheet; default: Spreadsheet."},
    },
}

SET_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "cells"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "cells": {
            "type": "object",
            "description": 'Map of address to value. The address is a cell ("B3"), a range ("A1:C4") or an alias. '
            "The value is a number, a string, or for a range an array of rows of values.",
            "additionalProperties": {"type": ["number", "string", "array"], "items": {"type": "array", "items": _VALUE}},
        },
    },
}

GET_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "cells": dict(_ADDRESSES, description=_ADDRESSES["description"] + " Default: every non-empty cell."),
    },
}

CLEAR_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "cells"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "cells": _ADDRESSES,
        "all": {"type": "boolean", "description": "Also remove alias, style, alignment, display unit and colors, "
                "and split a merged cell; default false (only the contents)."},
    },
}

CREATE_DOC = (
    "Create a spreadsheet (Spreadsheet::Sheet) for tables of values and formulas; returns its name and label. Fill "
    "it with spreadsheet.set. Other objects refer to a cell by alias, e.g. Sheet.width or <<Label>>.width."
)

SET_DOC = (
    "Set spreadsheet cells, one call, one undo step. cells maps an address to a value: a cell (\"B3\"), a range "
    "(\"A1:C4\") or an existing alias. A number is stored as a number; a string is read like the spreadsheet "
    "editor: \"10 mm\" is a quantity with a unit, \"=A1 * 2\" a formula (cells, aliases, units and functions such "
    "as sin(30)), anything else text; start a string with ' to keep it as text. A range takes one value for every "
    "cell, or an array of rows of values (the formula is copied as written). A formula with a syntax error, an "
    "invalid address, an empty string (use spreadsheet.clear) or a result in error after the recompute (a cell "
    "the call set, or a cell that depends on it: division by zero, mismatched units, an unknown reference, a "
    "cycle) changes nothing and names the cells. Returns every cell set, read back like spreadsheet.get."
)

GET_DOC = (
    "Read spreadsheet cells (read-only): cells, ranges or aliases, or every non-empty cell when cells is left "
    "out (range then gives the used range). Each cell has value, contents (as typed, e.g. \"=A1 * 2\"), and "
    "alias and error when there are any. value is a number, text, null for an empty or failed cell, or a quantity "
    "as {\"value\", \"unit\"} in FreeCAD's internal units: \"1 m\" reads {\"value\": 1000, \"unit\": \"mm\"}, "
    "\"1 N\" reads {\"value\": 1000, \"unit\": \"mm*kg/s^2\"}."
)

CLEAR_DOC = (
    "Clear spreadsheet cells, ranges or aliases, one call, one undo step. By default only the contents go; alias, "
    "style, alignment, display unit, colors and a merge stay. all: true removes them too and splits a merged cell. "
    "Clearing a cell that other cells use (their formulas would fail) changes nothing and names those cells; "
    "clear or change them in the same call. Returns the cells that held something."
)


def register(registry):
    registry.register(
        "spreadsheet.create", _with_example(CREATE_DOC, {"label": "Params"}), CREATE_INPUT, create, mutating=True
    )
    registry.register(
        "spreadsheet.set",
        _with_example(
            SET_DOC,
            {"sheet": "Spreadsheet", "cells": {"A1": "Width", "B1": "40 mm", "A2:B2": [["Height", "=B1 / 2"]]}},
        ),
        SET_INPUT,
        set_cells,
        mutating=True,
    )
    registry.register(
        "spreadsheet.get",
        _with_example(GET_DOC, {"sheet": "Spreadsheet", "cells": ["A1:B2", "width"]}),
        GET_INPUT,
        get_cells,
    )
    registry.register(
        "spreadsheet.clear",
        _with_example(CLEAR_DOC, {"sheet": "Spreadsheet", "cells": ["A1:B2"]}),
        CLEAR_INPUT,
        clear_cells,
        mutating=True,
    )
