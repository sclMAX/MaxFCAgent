# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 2: spreadsheet_io tools (odd/tasks/wave2-spreadsheet.md).

T5: spreadsheet.import (CSV, TSV, XLSX) and spreadsheet.export (CSV, TSV).

The CSV files are read and written with Python's csv module, not with the sheet's importFile/exportFile: in 26.3
importFile clears the whole sheet (aliases too), drops the quotes of a doubled "" and reports success for a
directory, and exportFile writes computed values with the unit dropped and 6 significant digits, so a round trip
loses formulas and quantities. Each field goes through ``sheet.set`` like a spreadsheet.set value, which is also
what importFile does with it.
"""

import csv
import os

import FreeCAD as App

from .. import path_policy, refs
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .spreadsheet import (
    MAX_CELLS,
    MAX_COLUMN,
    MAX_ROW,
    _invalid,
    check_recompute,
    create,
    cell_name,
    error_cells,
    find_sheet,
    parse_cell,
    snapshot,
)
from .safe_write import check_target, write_atomic
from .techdraw_export import _invalid_path
from .units import quantity

IMPORT_FORMATS = ("csv", "tsv", "xlsx")
EXPORT_FORMATS = ("csv", "tsv")
_CSV_ONLY = ("sheet", "label", "delimiter", "quote", "escape")


def _characters(params, fmt):
    """``(delimiter, quote, escape)``: one character each, escape optional, all different."""
    delimiter = params.get("delimiter", "\t" if fmt == "tsv" else ",")
    quote = params.get("quote", '"')
    escape = params.get("escape")
    for key, value in (("delimiter", delimiter), ("quote", quote), ("escape", escape)):
        if value is not None and (len(value) != 1 or value in "\r\n"):
            raise _invalid("params." + key, "give one character that is not a line break, got %r" % value)
    if delimiter == quote:
        raise _invalid("params.delimiter", "the delimiter %r is also the quote character" % delimiter)
    if escape in (delimiter, quote):
        raise _invalid("params.escape", "the escape %r is also the delimiter or the quote character" % escape)
    return delimiter, quote, escape


def _source_format(path):
    if not os.path.isabs(path):
        raise _invalid_path("give an absolute file path, got %r" % path)
    fmt = os.path.splitext(path)[1].lower()[1:]
    if fmt not in IMPORT_FORMATS:
        raise _invalid_path("import reads .csv, .tsv or .xlsx files, got %r" % path)
    path_policy.check(path, write=False)
    if not os.path.exists(path):
        raise _invalid_path("%r does not exist" % path)
    if not os.path.isfile(path):
        raise _invalid_path("%r is not a file" % path)
    return fmt


def _read_rows(path, delimiter, quote, escape):
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            return list(csv.reader(handle, delimiter=delimiter, quotechar=quote, escapechar=escape))
    except UnicodeDecodeError:
        raise _invalid_path("%r is not UTF-8 text; save it as UTF-8 CSV" % path) from None
    except csv.Error as error:
        raise _invalid_path("%r is not readable CSV: %s" % (path, error)) from None
    except OSError as error:
        raise _invalid_path("cannot read %r: %s" % (path, error.strerror)) from None


def _fields(rows, path):
    """``[(cell, text, (row, field))]`` of every non-empty field, checked against the sheet limits."""
    writes = []
    for r, row in enumerate(rows, 1):
        for c, text in enumerate(row, 1):
            if text == "":
                continue
            if r > MAX_ROW or c > MAX_COLUMN:
                raise _invalid_path("%r has a value at row %d, field %d; a sheet ends at row %d, column ZZ"
                                    % (path, r, c, MAX_ROW))  # fmt: skip
            writes.append((cell_name(c, r), text, (r, c)))
    if not writes:
        raise _invalid_path("%r has no values to import" % path)
    if len(writes) > MAX_CELLS:
        raise _invalid_path("%r has %d values; import at most %d per call" % (path, len(writes), MAX_CELLS))
    return writes


def _bounds(cells):
    places = [parse_cell(c) for c in cells]
    first = cell_name(min(p[0] for p in places), min(p[1] for p in places))
    return "%s:%s" % (first, cell_name(max(p[0] for p in places), max(p[1] for p in places)))


def _import_csv(doc, params, fmt):
    path = params["path"]
    if "sheet" in params:
        if "label" in params:
            raise _invalid("params.label", "label names a new sheet; leave it out when importing into %r"
                           % params["sheet"])  # fmt: skip
        sheet = find_sheet(doc, params["sheet"])
    delimiter, quote, escape = _characters(params, fmt)
    writes = _fields(_read_rows(path, delimiter, quote, escape), path)
    created = "sheet" not in params
    if created:
        made = {"document": doc.Name}
        if "label" in params:
            made["label"] = params["label"]
        sheet = doc.getObject(create(made)["name"])
    cells = [c for c, _, _ in writes]
    before = snapshot(sheet, cells)
    for cell, text, _ in writes:
        sheet.set(cell, text)
    for cell, text, (row, field) in writes:
        if text.startswith("=") and sheet.getContents(cell).startswith("'"):
            raise _invalid_path("%s (row %d, field %d of the file): %r has a syntax error (FreeCAD would store it as "
                                "text), so nothing was imported. Fix the formula in the file; to import text that "
                                "starts with =, begin it with '" % (cell, row, field, text))  # fmt: skip
    check_recompute(sheet, before, "params.path")
    return {"sheet": sheet.Name, "label": sheet.Label, "created": created, "range": _bounds(cells),
            "cells": len(cells)}  # fmt: skip


def _import_xlsx(doc, params):
    for key in _CSV_ONLY:
        if key in params:
            raise _invalid("params." + key, "an .xlsx import creates one new sheet per worksheet, named after it; "
                           "leave %s out" % key)  # fmt: skip
    import xml.parsers.expat
    import zipfile

    import importXLSX  # Mod/Spreadsheet; works headless

    path = params["path"]
    names = {o.Name for o in doc.Objects}
    active = App.ActiveDocument
    try:
        importXLSX.insert(path, doc.Name)  # also makes doc the active document
    except (zipfile.BadZipFile, KeyError, xml.parsers.expat.ExpatError) as error:
        raise _invalid_path("%r is not a readable .xlsx workbook: %s" % (path, error)) from None
    finally:
        if active is not None and active.Name in App.listDocuments():
            App.setActiveDocument(active.Name)
    sheets = [o for o in doc.Objects if o.Name not in names and o.TypeId == "Spreadsheet::Sheet"]
    doc.recompute()
    failed = []
    for sheet in sheets:
        errors = error_cells(sheet)
        if not errors and "Invalid" in sheet.State:
            errors = {c: "possible cyclic reference" for c in sheet.getNonEmptyCells()}
        failed.extend({"cell": "%s.%s" % (sheet.Name, c), "error": m} for c, m in sorted(errors.items()))
    if failed:
        raise _invalid("params.path", "these cells of the workbook evaluate to an error, so nothing was imported: %s. Fix "
                            "them in the workbook (units, formulas FreeCAD cannot translate)"
                            % "; ".join("%s: %s" % (f["cell"], f["error"]) for f in failed), cells=failed)  # fmt: skip
    return {"sheets": [{"sheet": s.Name, "label": s.Label, "created": True,
                        "range": _bounds(s.getNonEmptyCells()) if s.getNonEmptyCells() else None,
                        "cells": len(s.getNonEmptyCells())} for s in sheets]}  # fmt: skip


def import_file(params):
    doc = refs.find_document(params.get("document"))
    fmt = _source_format(params["path"])
    if fmt == "xlsx":
        return _import_xlsx(doc, params)
    return _import_csv(doc, params, fmt)


def _reads_as_value(text):
    """True when ``sheet.set(text)`` would not keep ``text`` as text (a number, quantity or formula)."""
    if text.startswith(("=", "'")):
        return True
    for parse in (float, lambda t: int(t, 0), quantity):
        try:
            parse(text)
        # Each parser has its own error type; any of them means "not this kind of value".
        # Audited: the failure is the answer and the next parser is tried (added nosec B112)
        except Exception:  # nosec B112
            continue
        return True
    return False


def _field(contents):
    """The contents as typed, text without its leading ' unless it would then import as a value."""
    if contents.startswith("'") and not _reads_as_value(contents[1:]):
        return contents[1:]
    return contents


def export_file(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    fmt, path = params.get("format", "csv"), params["path"]
    delimiter, quote, escape = _characters(params, fmt)
    overwrite = params.get("overwrite", False)
    check_target(path, ("." + fmt,), overwrite)
    cells = sheet.getNonEmptyCells()
    table = []
    used = None
    if cells:
        last = sheet.getNonEmptyRange()[1]
        columns, rows = parse_cell(last)
        used = "A1:" + last  # from A1, so the cells keep their addresses on import
        table = [[""] * columns for _ in range(rows)]
        for cell in cells:
            column, row = parse_cell(cell)
            table[row - 1][column - 1] = _field(sheet.getContents(cell))

    def write(temp):
        with open(temp, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter, quotechar=quote, escapechar=escape,
                                doublequote=escape is None, lineterminator="\n")  # fmt: skip
            writer.writerows(table)

    size = write_atomic(path, write, overwrite, "spreadsheet.export", allow_empty=True)  # an empty sheet: empty file
    return {"sheet": sheet.Name, "path": path, "format": fmt, "range": used, "cells": len(cells), "bytes": size}


_SHEET_PARAM = {"type": "string", "description": "Spreadsheet name or label."}
_CHARACTERS = {
    "delimiter": {"type": "string", "description": 'Field separator, one character; default "," (a tab for tsv).'},
    "quote": {"type": "string", "description": "Quote character around fields that hold the delimiter; default \"."},
    "escape": {"type": "string", "description": "Escape character (e.g. \\\\) put before a quote inside a field; "
               "default none: a quote inside a quoted field is doubled (\"\"), as in standard CSV."},
}  # fmt: skip

IMPORT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["path"],
    "properties": dict(
        {
            "document": DOCUMENT_PARAM,
            "path": {"type": "string", "description": "Absolute path of a .csv, .tsv or .xlsx file (UTF-8 text)."},
            "sheet": dict(_SHEET_PARAM, description="Existing spreadsheet to import into; default: a new one."),
            "label": {"type": "string", "description": "Label of the new sheet; default: Spreadsheet."},
        },
        **_CHARACTERS,
    ),
}

EXPORT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "path"],
    "properties": dict(
        {
            "document": DOCUMENT_PARAM,
            "sheet": _SHEET_PARAM,
            "path": {"type": "string", "description": "Absolute file path ending in .csv or .tsv, matching format."},
            "format": {"type": "string", "enum": list(EXPORT_FORMATS), "description": "Default csv."},
            "overwrite": {"type": "boolean", "description": "Replace an existing file; default false."},
        },
        **_CHARACTERS,
    ),
}

IMPORT_DOC = (
    "Import a .csv, .tsv or .xlsx file into spreadsheets, one call, one undo step. CSV/TSV: each non-empty field "
    "goes to its cell from A1 (row 1, field 1 = A1) and is read like a spreadsheet.set value: 10 mm is a quantity, "
    "=B2*2 a formula, 1.5 or 1,5 a number, anything else text. Into sheet (existing) only those cells change; "
    "the other cells, aliases and styles stay; without sheet a new sheet is made (label). The delimiter is \",\" "
    "unless given (a tab for .tsv). .xlsx: one new sheet per worksheet, named after it, with its aliases (defined "
    "names) and formulas translated by FreeCAD; units are not imported. A missing or unreadable file, a formula "
    "with a syntax error, or a cell in error after the recompute changes nothing and names the cells. Returns the "
    "sheet, whether it was created, the range written and the number of cells (xlsx: a list of sheets)."
)

EXPORT_DOC = (
    "Export a spreadsheet to a .csv or .tsv file (UTF-8, read-only on the document). Every cell is written from "
    "A1 as its contents, so spreadsheet.import rebuilds the sheet: formulas (=B2 * 2) and quantities (=10 mm) as "
    "typed, numbers, and text without its leading ' (kept only when the text would otherwise import as a number "
    "or formula). Fields holding the delimiter or the quote are quoted. An existing file is replaced only with "
    "overwrite true. Returns the range written, the number of cells and the file size in bytes."
)


def register(registry):
    registry.register(
        "spreadsheet.import",
        _with_example(IMPORT_DOC, {"path": "/home/me/parts.csv", "label": "Parts", "delimiter": ";"}),
        IMPORT_INPUT,
        import_file,
        mutating=True,
    )
    registry.register(
        "spreadsheet.export",
        _with_example(EXPORT_DOC, {"sheet": "Spreadsheet", "path": "/home/me/parts.csv"}),
        EXPORT_INPUT,
        export_file,
        mutating=False,
    )
