# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 2: spreadsheet_structure tools (odd/tasks/wave2-spreadsheet.md).

T3: spreadsheet.alias and spreadsheet.structure. 26.3 rewrites references when an alias is cleared or rows and
columns move, so both tools return the formulas and bindings it rewrote. A remove that would leave a reference
pointing at another cell (26.3 does that without an error) or at nothing is refused. Moved cells cannot be put
back by hand like ``check_recompute`` does, so a refusal aborts the transaction itself and recomputes (an abort
alone leaves the sheet Touched, or Invalid), then checks the sheet and the bindings are as before the call, and
reopens the transaction for the registry to abort.

26.3 rewrites only the references of the sheet's own document; a reference from another open document keeps its
address (or alias name). So the scans cover every open document, and a change that would move or remove a cell
another document uses by address, or clear or rename an alias it uses, is refused. Closed documents cannot be seen.
"""

import re

import FreeCAD as App

from .. import refs
from ..errors import EXECUTION_ERROR, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .spreadsheet import (
    MAX_COLUMN,
    MAX_ROW,
    SHEET,
    _invalid,
    cell_name,
    check_recompute,
    column_letters,
    error_cells,
    find_sheet,
    parse_cell,
    parse_range,
    snapshot,
)

_ALIAS_RULE = (
    "an alias starts with a letter, then letters, digits or _, and cannot be a cell address such as B2, a unit such "
    "as mm or a constant such as pi"
)
_ROWS = ("insert_rows", "remove_rows", "row_height")
_DEFAULT_SIZE = {"column_width": 100, "row_height": 30}  # FreeCAD 26.3 defaults, in pixels
_ADDRESS = r"\$?([A-Z]{1,2})\$?([0-9]+)"
_LOCAL_RE = re.compile(r"(?<![\w.$])" + _ADDRESS + r"(?![\w(.])")
_CELL = r"\$?[A-Z]{1,2}\$?[0-9]+"


def _rollback(doc, title):
    doc.abortTransaction()
    doc.recompute()
    doc.openTransaction(title)


def _formulas():
    """``{(document, object, "cell" or "property", key): text}`` of every sheet formula and expression binding of
    every open document."""
    found = {}
    for doc in App.listDocuments().values():
        for obj in doc.Objects:
            if obj.isDerivedFrom(SHEET):
                for cell in obj.getUsedCells():
                    text = obj.getContents(cell)
                    if text.startswith("="):
                        found[(doc.Name, obj.Name, "cell", cell)] = text
            for prop, text in obj.ExpressionEngine:
                found[(doc.Name, obj.Name, "property", prop)] = text
    return found


def _object(sheet, document, name):
    """``name``, or ``Document#name`` when it is not in the sheet's document."""
    return name if document == sheet.Document.Name else "%s#%s" % (document, name)


def _references(sheet, document, text):
    """``(cell or alias, end of a range or None)`` of each reference to ``sheet`` in a formula of ``document``:
    Spreadsheet.A1, <<Label>>.w, and from other documents Doc#Spreadsheet.A1 (26.3 stores those forms)."""
    names = "|".join(re.escape(n) for n in {sheet.Name, sheet.Label})
    pattern = r"(?<![\w.#<>])(?:(\w+|<<[^<>]*>>)#)?(?:%s|<<(?:%s)>>)\.(\$?[A-Za-z_]\w*(?:\$[0-9]+)?)(?::(%s))?" % (
        names, names, _CELL)  # fmt: skip
    found = []
    for prefix, ref, end in re.findall(pattern, text):
        target = prefix.strip("<>") if prefix else document
        if target in (sheet.Document.Name, sheet.Document.Label):
            found.append((ref, end or None))
    return found


def _position(ref):
    return ref and parse_cell(ref.replace("$", ""))


def _eval_error(key, text):
    """Why the formula or binding ``key`` cannot be evaluated now, or None; it changes nothing."""
    document, name, kind, _ = key
    try:
        App.getDocument(document).getObject(name).evalExpression(text[1:] if kind == "cell" else text)
    except Exception as exc:  # 26.3 raises several types for a reference it cannot resolve
        return str(exc).replace("\n", " ")
    return None


def _content(sheet):
    """The sheet's saved cells, widths and heights, without what an abort of 26.3 changes and nothing reads: the
    default colors it writes onto moved cells, and property status bits (touched)."""
    return re.sub(r' (?:foregroundColor="#000000ff"|backgroundColor="#ffffffff"|status="[0-9]+")', "", sheet.Content)


def _cells(sheet):
    return {c: (sheet.getContents(c), sheet.getAlias(c)) for c in sheet.getUsedCells()}


def _rewritten(before, after, sheet, moved=None):
    """The formulas and bindings whose text 26.3 changed; ``moved`` maps a cell of ``sheet`` to where it went."""
    changed = []
    local = (sheet.Document.Name, sheet.Name, "cell")
    for (document, name, kind, key), text in before.items():
        new_key = (moved or {}).get(key, key) if (document, name, kind) == local else key
        now = after.get((document, name, kind, new_key)) if new_key else None
        if now is None or now == text:
            continue
        entry = {"object": _object(sheet, document, name), kind: new_key}
        if new_key != key:
            entry["was"] = key
        entry.update(before=text, after=now)
        changed.append(entry)
    return changed


def _check_alias(doc, alias, path):
    if alias == "":
        raise _invalid(path, "an empty alias; give null to clear the alias")
    for obj in doc.Objects:
        if alias in (obj.Name, obj.Label):
            raise _invalid(path, "%r is the name or label of object %s; formulas such as %s.Length would read the "
                           "cell instead, so give another alias" % (alias, obj.Name, alias))  # fmt: skip


def set_aliases(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    if not params["aliases"]:
        raise _invalid("params.aliases", "give at least one cell")
    items = []
    for key, alias in params["aliases"].items():
        path = "params.aliases." + key
        c1, r1, c2, r2 = parse_range(sheet, key, path)
        if (c1, r1) != (c2, r2):
            raise _invalid(path, "%r is a range; an alias names one cell" % key)
        cell = cell_name(c1, r1)
        if alias is None and not sheet.getAlias(cell):
            raise _invalid(path, "%s has no alias to clear" % cell)
        if alias is not None:
            _check_alias(doc, alias, path)
        items.append((path, cell, alias))
    clears = [i for i in items if i[2] is None]
    moved = {sheet.getAlias(cell) for _, cell, _ in clears} & {alias for _, _, alias in items}
    formulas = _formulas()
    for path, cell, alias in items:
        old = sheet.getAlias(cell)
        if alias in moved and old:
            raise _invalid(path, "%s already has the alias %r; a moved alias needs a cell without one, so move it to "
                           "another cell or clear %r in an earlier call" % (cell, old, old))  # fmt: skip
        if old and old != alias and old not in moved:
            _check_other_documents(sheet, formulas, old, path)
    before = snapshot(sheet, [cell for _, cell, _ in items])
    cleared, aliases = [], []
    for _, cell, alias in clears:  # clears first, so an alias can move in one call
        cleared.append({"cell": cell, "alias": sheet.getAlias(cell)})
    for _, cell, _ in clears:
        if sheet.getAlias(cell) not in moved:
            sheet.setAlias(cell, "")
    kept = _formulas()  # 26.3 rewrites the references of a cleared alias to its cell; a moved one keeps them
    for _, cell, _ in clears:
        if sheet.getAlias(cell):
            sheet.setAlias(cell, "")
    repoint = {key: kept[key] for key, text in _formulas().items() if kept.get(key, text) != text}

    def put(path, cell, alias):
        try:
            sheet.setAlias(cell, alias)
        except ValueError as exc:
            holder = sheet.getCellFromAlias(alias)
            _rollback(doc, "spreadsheet.alias")
            if "already defined" in str(exc):
                raise _invalid(path, "%r is already the alias of %s; give another alias, or clear %s in the same call "
                               "to move it (formulas keep using the alias)" % (alias, holder, holder)) from exc  # fmt: skip
            raise _invalid(path, "%r is not a valid alias (FreeCAD: %s); %s" % (alias, exc, _ALIAS_RULE)) from exc
        aliases.append({"cell": cell, "alias": alias})

    for item in items:
        if item[2] in moved:
            put(*item)
    for (document, name, kind, key), text in repoint.items():  # back to the alias, now on its new cell
        obj = App.getDocument(document).getObject(name)
        if kind == "cell":
            obj.set(key, text)
        else:
            obj.setExpression(key, text)
    for item in items:
        if item[2] is not None and item[2] not in moved:
            put(*item)
    check_recompute(sheet, before, "params.aliases")
    return {"sheet": sheet.Name, "aliases": aliases, "cleared": cleared,
            "rewritten": _rewritten(formulas, _formulas(), sheet)}  # fmt: skip


def _check_other_documents(sheet, formulas, alias, path):
    """Refuse clearing or renaming ``alias`` when another open document uses it: 26.3 does not rewrite those."""
    users = ["%s.%s (%s)" % (_object(sheet, document, name), key, text)
             for (document, name, _, key), text in sorted(formulas.items())
             if document != sheet.Document.Name and any(ref == alias for ref, _ in _references(sheet, document, text))]  # fmt: skip
    if users:
        raise _invalid(path, "the alias %r is used from other documents, which FreeCAD does not rewrite: %s. Point "
                       "them at another cell or alias first (expression.set)" % (alias, "; ".join(users)), users=users)  # fmt: skip


def _operation(op, path):
    """``(echo, first index)`` of one operation; the index is a row or a column number."""
    action, at, count = op["action"], op["at"], op.get("count", 1)
    if action in _ROWS:
        if isinstance(at, bool) or not isinstance(at, int) or not 1 <= at <= MAX_ROW:
            raise _invalid(path + ".at", "%s takes a row number from 1 to %d, got %r" % (action, MAX_ROW, at))
        index, limit, what = at, MAX_ROW, "row %d" % MAX_ROW
    else:
        letters = isinstance(at, str) and re.fullmatch("[A-Za-z]{1,2}", at)
        cell = parse_cell(at + "1") if letters else None
        if cell is None:
            hint = "; column letters are upper case: %r" % at.upper() if letters else ""
            raise _invalid(path + ".at", "%s takes column letters from A to ZZ, got %r%s" % (action, at, hint))
        index, limit, what = cell[0], MAX_COLUMN, "column ZZ"
        at = column_letters(index)
    if index + count - 1 > limit:
        raise _invalid(path + ".count", "%d from %s goes past %s" % (count, at, what))
    echo = {"action": action, "at": at, "count": count}
    if action in _DEFAULT_SIZE:
        echo["size"] = op.get("size", _DEFAULT_SIZE[action])
    elif "size" in op:
        raise _invalid(path + ".size", "only column_width and row_height take a size")
    return echo, index


def _move(action, index, count, position):
    """Where an insert or remove puts the cell at ``position`` (column, row); None once removed."""
    column, row = position
    axis = 1 if action.endswith("rows") else 0
    line = position[axis]
    if line < index:
        return position
    if action.startswith("insert"):
        line += count
    elif line < index + count:
        return None
    else:
        line -= count
    return (line, row) if axis == 0 else (column, line)


def _band(action, index, count):
    """``(axis, in_band)``: the axis of a (column, row) position that ``action`` changes (0 columns, 1 rows), and a
    test of whether a position lies in the ``count`` lines from ``index``."""
    axis = 1 if action.endswith("rows") else 0
    return axis, lambda position: position is not None and index <= position[axis] < index + count


def _users(sheet, action, index, count):
    """``[(key, text, other document)]`` of formulas and bindings that refer to a cell of the band ``action``
    removes; from another document, also those that refer by address to a cell the action moves."""
    axis, in_band = _band(action, index, count)
    remove = action.startswith("remove")
    local_key = (sheet.Document.Name, sheet.Name, "cell")
    found = []
    for key, text in _formulas().items():
        document, name, kind, cell = key
        other, local = document != sheet.Document.Name, key[:3] == local_key
        if local and remove and in_band(parse_cell(cell)):
            continue  # removed with the band
        hits = _hits(sheet, key, text)
        if other:
            hit = any(p and p[axis] >= index for p in hits)
        else:
            hit = remove and any(in_band(p) for p in hits)
        if hit:
            found.append((key, text, other))
    return found


def _hits(sheet, key, text):
    """Positions of the cells of ``sheet`` that the formula or binding ``key`` refers to."""
    document, name, kind, _ = key
    hits = [_position(ref) for pair in _references(sheet, document, text) for ref in pair]
    if (document, name, kind) == (sheet.Document.Name, sheet.Name, "cell"):
        plain = re.sub(r"<<[^>]*>>(?!\.)", "", text)  # string literals
        hits += [parse_cell(letters + row) for letters, row in _LOCAL_RE.findall(plain)]
    return hits


def _held(sheet, action, index, count):
    """``[(key, text)]`` of the formulas in the band ``action`` removes that refer to cells of that band: 26.3 can
    fail to rewrite them ("Invalid cell address 'A0'") although they go with the band."""
    _, in_band = _band(action, index, count)
    local_key = (sheet.Document.Name, sheet.Name, "cell")
    return [(key, text) for key, text in sorted(_formulas().items())
            if key[:3] == local_key and in_band(parse_cell(key[3])) and any(map(in_band, _hits(sheet, key, text)))]  # fmt: skip


def _invalid_objects(doc):
    return {o.Name for o in doc.Objects if "Invalid" in o.State}


def _check_restored(sheet, content, cells, formulas, message):
    """After a rollback, raise execution_error naming what the abort did not put back."""
    if _content(sheet) == content and _formulas() == formulas:
        return
    now = _cells(sheet)
    changed = sorted(c for c in set(cells) | set(now) if cells.get(c) != now.get(c))
    after = _formulas()
    bindings = sorted({"%s.%s" % (_object(sheet, k[0], k[1]), k[3]) for k in set(formulas) | set(after)
                       if k[2] == "property" and formulas.get(k) != after.get(k)})  # fmt: skip
    cell_formulas = sorted({"%s.%s" % (_object(sheet, k[0], k[1]), k[3]) for k in set(formulas) | set(after)
                            if k[2] == "cell" and k[:2] != (sheet.Document.Name, sheet.Name)
                            and formulas.get(k) != after.get(k)})  # fmt: skip
    what = ["cells " + ", ".join(changed)] if changed else []
    what += ["bindings " + ", ".join(bindings)] if bindings else []
    what += ["formulas of other sheets " + ", ".join(cell_formulas)] if cell_formulas else []
    raise ToolError(EXECUTION_ERROR, "%s. FreeCAD could not undo everything: %s of %s still differ from before "
                    "the call; check them with spreadsheet.get and expression.list before going on" % (
                        message, "; ".join(what or ["column widths, row heights or styles"]), sheet.Name),
                    {"cells": changed, "bindings": bindings, "formulas": cell_formulas})  # fmt: skip


def _apply(sheet, echo, index):
    action, count = echo["action"], echo["count"]
    if action == "insert_rows":
        sheet.insertRows(str(index), count)
    elif action == "remove_rows":
        sheet.removeRows(str(index), count)
    elif action == "insert_columns":
        sheet.insertColumns(echo["at"], count)
    elif action == "remove_columns":
        sheet.removeColumns(echo["at"], count)
    elif action == "column_width":
        for column in range(index, index + count):
            sheet.setColumnWidth(column_letters(column), echo["size"])
    else:
        for row in range(index, index + count):
            sheet.setRowHeight(str(row), echo["size"])


def restructure(params):
    doc = refs.find_document(params.get("document"))
    sheet = find_sheet(doc, params["sheet"])
    if not params["operations"]:
        raise _invalid("params.operations", "give at least one operation")
    ops = [_operation(op, "params.operations[%d]" % i) for i, op in enumerate(params["operations"])]
    formulas, content, cells = _formulas(), _content(sheet), _cells(sheet)
    places = {c: parse_cell(c) for c in sheet.getUsedCells()}  # original cell -> where it is now
    errors, invalid = set(error_cells(sheet)), _invalid_objects(doc)
    # Other documents are not recomputed by this call: their formulas that use the sheet are evaluated instead.
    elsewhere = {key: text for key, text in formulas.items()
                 if key[0] != doc.Name and _references(sheet, key[0], text) and _eval_error(key, text) is None}  # fmt: skip

    def refuse(path, message, **details):
        _rollback(doc, "spreadsheet.structure")
        _check_restored(sheet, content, cells, formulas, "%s: %s" % (path, message))
        return _invalid(path, message + "; nothing was changed", **details)

    def original(position):
        return next((c for c, p in places.items() if p == position), cell_name(*position))

    def label(key, text):
        document, name, kind, cell = key
        if (document, name, kind) == (doc.Name, sheet.Name, "cell"):
            return "%s (%s)" % (original(parse_cell(cell)), text)
        return "%s.%s (%s)" % (_object(sheet, document, name), cell, text)

    for number, (echo, index) in enumerate(ops):
        path = "params.operations[%d]" % number
        action, count = echo["action"], echo["count"]
        if action in _DEFAULT_SIZE:
            _apply(sheet, echo, index)
            continue
        axis = 1 if action.endswith("rows") else 0
        last = index + count - 1
        if count == 1:
            lines = "%s %s" % ("row" if axis else "column", echo["at"])
        else:
            lines = "%s %s-%s" % ("rows" if axis else "columns", echo["at"], last if axis else column_letters(last))
        if action.startswith("insert"):
            limit = MAX_ROW if axis else MAX_COLUMN
            pushed = [original(p) for p in places.values() if p and p[axis] >= index and p[axis] + count > limit]
            if pushed:
                raise refuse(path, "inserting %s would push %s off the sheet; clear them first"
                             % (lines, ", ".join(sorted(pushed))), cells=sorted(pushed))  # fmt: skip
        users = _users(sheet, action, index, count)
        other = [label(key, text) for key, text, other_document in users if other_document]
        if other:
            raise refuse(path, "changing %s would leave these references from other documents, which FreeCAD does "
                         "not rewrite, pointing at other cells or at nothing: %s. Give the cell an alias "
                         "(spreadsheet.alias) and point them at it (expression.set), or change other lines"
                         % (lines, "; ".join(other)), users=other)  # fmt: skip
        if users:
            listed = [label(key, text) for key, text, _ in users]
            raise refuse(path, "removing %s would leave these formulas pointing at other cells or at "
                         "nothing: %s. Change them first (spreadsheet.set, expression.set), or remove other "
                         "lines" % (lines, "; ".join(listed)), users=listed)  # fmt: skip
        held = _held(sheet, action, index, count) if action.startswith("remove") else []
        try:
            _apply(sheet, echo, index)
        except (RuntimeError, ValueError) as exc:
            reason = str(exc).replace("\n", " ")
            if held and "Invalid cell address" in reason:  # what 26.3 raises for them ("... 'A0'")
                listed = [label(key, text) for key, text in held]
                raise refuse(path, "FreeCAD 26.3 cannot remove %s while these cells in them hold formulas that use "
                             "cells of the removed lines: %s. Clear those cells first (spreadsheet.clear), then remove "
                             "the lines" % (lines, "; ".join(listed)), users=listed, freecad_error=reason)  # fmt: skip
            raise refuse(path, "FreeCAD 26.3 could not change %s: %s" % (lines, reason), freecad_error=reason)
        places = {c: p and _move(action, index, count, p) for c, p in places.items()}
        doc.recompute()
        moved_errors = {cell_name(*p) for c, p in places.items() if c in errors and p}
        now = error_cells(sheet)
        new = {c: m for c, m in now.items() if c not in moved_errors}
        broken = sorted(_invalid_objects(doc) - invalid - {sheet.Name})
        lost = sorted((key, text, _eval_error(key, text)) for key, text in elsewhere.items())
        lost = [(key, text, error) for key, text, error in lost if error]
        if new or broken or lost:
            listed = ["%s (%s): %s" % (original(parse_cell(c)), sheet.getContents(c), m) for c, m in sorted(new.items())]
            listed += ["%s: %s" % (n, doc.getObject(n).getStatusString()) for n in broken]
            listed += ["%s: %s" % (label(key, text), error) for key, text, error in lost]
            raise refuse(path, "changing %s breaks these formulas: %s" % (lines, "; ".join(listed)), users=listed)
        errors = {original(parse_cell(c)) for c in now}
    moved = {c: p and cell_name(*p) for c, p in places.items()}
    return {"sheet": sheet.Name, "operations": [echo for echo, _ in ops],
            "rewritten": _rewritten(formulas, _formulas(), sheet, moved)}  # fmt: skip


_SHEET_PARAM = {"type": "string", "description": "Spreadsheet name or label."}

ALIAS_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "aliases"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "aliases": {
            "type": "object",
            "description": 'Map of a cell ("B3", or its current alias) to its new alias, or null to clear it.',
            "additionalProperties": {"type": ["string", "null"]},
        },
    },
}

STRUCTURE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sheet", "operations"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sheet": _SHEET_PARAM,
        "operations": {
            "type": "array",
            "description": "Run in order, all as one undo step.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["action", "at"],
                "properties": {
                    "action": {"enum": ["insert_rows", "remove_rows", "insert_columns", "remove_columns",
                                        "column_width", "row_height"]},  # fmt: skip
                    "at": {"type": ["integer", "string"],
                           "description": 'First row (a number, 1 to 16384) or column (upper-case letters, "A" to '
                           '"ZZ"). Inserted lines go before it.'},  # fmt: skip
                    "count": {"type": "integer", "minimum": 1, "description": "How many rows or columns; default 1."},
                    "size": {"type": "integer", "minimum": 1, "description": "Pixels, for column_width (default "
                             "100) and row_height (default 30); leave it out to reset to the default."},  # fmt: skip
                },
            },
        },
    },
}

ALIAS_DOC = (
    "Set or clear aliases of spreadsheet cells, several in one call, one undo step. An alias names a cell for "
    "formulas (=width * 2) and other objects (Spreadsheet.width, <<Label>>.width). It starts with a letter, then "
    "letters, digits or _; a cell address (B2), a unit (mm), a constant (pi), an alias another cell has, or the "
    "name or label of an object is refused, and nothing changes. null clears an alias (the cell must have one). "
    "To move an alias, clear it and give it to a cell without an alias in the same call ({\"A1\": null, \"A2\": "
    "\"w\"}): formulas and bindings keep using w and read the new cell. Giving a cell a new alias renames it, and "
    "FreeCAD rewrites the formulas that used the old name. Returns the aliases set and cleared, and rewritten: the "
    "formulas and bindings FreeCAD rewrote (clearing w turns =w * 2 into =A1 * 2). FreeCAD does not rewrite other "
    "documents, so clearing or renaming an alias another open document uses is refused and names them; closed "
    "documents cannot be checked."
)

STRUCTURE_DOC = (
    "Insert or remove spreadsheet rows and columns, and set column widths and row heights, one undo step. "
    "operations run in order; each has action, at (a row number or column letters), count (default 1) and, for "
    "column_width and row_height, size in pixels (default 100 and 30). Inserted lines go before at. FreeCAD "
    "moves the cells and rewrites formulas and bindings in every object of the sheet's document to follow them; "
    "rewritten lists each one "
    "(cell, was: its address before the call, before and after). A remove that a formula or binding elsewhere "
    "uses (it would point at another cell or at nothing), or an insert that pushes a cell past ZZ16384, changes "
    "nothing and names the cells; change those formulas first. Removing lines inside a range a formula uses (not "
    "its first or last cell) shrinks the range, as in any spreadsheet: removing row 3 turns =sum(A1:A5) into "
    "=sum(A1:A4), listed in rewritten. A remove that FreeCAD cannot do because formulas in the removed lines use "
    "cells of those lines (=sum(A1:A5) in B1 when removing rows 1 to 5) names them; clear them first. "
    "FreeCAD does not rewrite references from other documents (Doc#Spreadsheet.A5), so a change that moves or "
    "removes a cell another open document uses by address is refused and names them; point them at an alias, "
    "which follows its cell. Closed documents cannot be checked, and their references are not rewritten."
)


def register(registry):
    registry.register(
        "spreadsheet.alias",
        _with_example(ALIAS_DOC, {"sheet": "Spreadsheet", "aliases": {"B1": "width", "B2": "height", "B3": None}}),
        ALIAS_INPUT,
        set_aliases,
        mutating=True,
    )
    registry.register(
        "spreadsheet.structure",
        _with_example(
            STRUCTURE_DOC,
            {"sheet": "Spreadsheet", "operations": [{"action": "insert_rows", "at": 2, "count": 3},
                                                    {"action": "column_width", "at": "A", "size": 160}]},
        ),  # fmt: skip
        STRUCTURE_INPUT,
        restructure,
        mutating=True,
    )
