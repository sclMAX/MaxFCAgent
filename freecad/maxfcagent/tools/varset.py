# SPDX-License-Identifier: LGPL-3.0-only
"""varset.create, varset.property and varset.get: App::VarSet parameters (wave 2, T7: S4).

Every operation list is first replayed on a copy of the VarSet in a hidden temporary document, and only then
applied to the real one. 26.3 cannot roll some property changes back: aborting a transaction that renamed a
property and then renamed, set or removed it, or added and then renamed one, leaves the wrong names and values,
and a second rename of the same property raises TypeError when a spreadsheet uses it. So a failing call never
touches the real VarSet, and one call renames a property at most once.

The copy carries the property status (LockDynamic, ReadOnly, Immutable, ...), so a locked property fails on the
copy as on the real VarSet; a property of a type the tools do not add (constraints, vectors, links, ...) cannot be
set, because the copy has no way to reproduce its constraints.

Expressions that use a property are found by scanning the expressions of every open document (ExpressionEngine
entries and spreadsheet cells) for references to this VarSet. The dependency graph only says which objects use the
VarSet, not which of its properties, and it leaves out other documents. Closed documents cannot be scanned.
"""

import re

import FreeCAD as App

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError, closest
from .document import DOCUMENT_PARAM
from .objects import _json_value
from .partdesign import _with_example

VARSET = "App::VarSet"
SHEET = "Spreadsheet::Sheet"
STATIC = frozenset(("ExpressionEngine", "Label", "Label2", "Visibility"))  # every App::VarSet has these in 26.3

# Friendly type -> 26.3 property type. Quantities take a number in the unit FreeCAD stores, or a string with a unit.
TYPES = {
    "length": "App::PropertyLength",
    "distance": "App::PropertyDistance",
    "angle": "App::PropertyAngle",
    "area": "App::PropertyArea",
    "volume": "App::PropertyVolume",
    "mass": "App::PropertyMass",
    "force": "App::PropertyForce",
    "pressure": "App::PropertyPressure",
    "time": "App::PropertyTime",
    "float": "App::PropertyFloat",
    "integer": "App::PropertyInteger",
    "percent": "App::PropertyPercent",
    "bool": "App::PropertyBool",
    "string": "App::PropertyString",
    "enumeration": "App::PropertyEnumeration",
}
_FRIENDLY = {type_id: name for name, type_id in TYPES.items()}
_QUANTITIES = ("length", "distance", "angle", "area", "volume", "mass", "force", "pressure", "time")
_ENUMERATION = TYPES["enumeration"]

# Fields of each operation: required, then optional.
_FIELDS = {
    "add": (("name", "type"), ("value", "group", "tooltip", "options")),
    "set": (("name", "value"), ()),
    "rename": (("name", "to"), ()),
    "remove": (("name",), ()),
}
_NAME_RULE = "a property name starts with a letter and has only letters, digits and _"


def _invalid(path, message, **details):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), dict(details, path=path))


def create(params):
    doc = refs.find_document(params.get("document"))
    operations = [dict(item, op="add") for item in params.get("properties", [])]
    _dry_run(doc, None, operations, "params.properties")
    varset = doc.addObject(VARSET, "VarSet")
    if "label" in params:
        varset.Label = params["label"]
    _apply(varset, operations, "params.properties", {}, {})
    return _result(varset)


def change(params):
    doc = refs.find_document(params.get("document"))
    varset = refs.find_object(doc, params["varset"], "params.varset", VARSET, "VarSet")
    operations = params["operations"]
    scanned = sorted(App.listDocuments())
    references, bound = _dry_run(doc, varset, operations, "params.operations")
    warnings = _apply(varset, operations, "params.operations", references, bound)
    result = _result(varset)
    result["scanned_documents"] = scanned
    if warnings:
        result["warnings"] = warnings
    return result


def get(params):
    doc = refs.find_document(params.get("document"))
    return _result(refs.find_object(doc, params["varset"], "params.varset", VARSET, "VarSet"))


def _dry_run(doc, varset, operations, path):
    """Check the fields, then apply ``operations`` to a copy of ``varset``; returns (references, bound)."""
    for index, operation in enumerate(operations):
        _check_fields(operation, "%s[%d]" % (path, index))
    references = _references(varset) if varset is not None else {}
    bound = {p.lstrip("."): e for p, e in varset.ExpressionEngine} if varset is not None else {}
    active = App.ActiveDocument.Name if App.ActiveDocument else None
    scratch_doc = App.newDocument("MaxFCAgentVarSetCheck", hidden=True, temp=True)
    try:
        scratch = scratch_doc.addObject(VARSET, "VarSet")
        if varset is not None:
            _copy(varset, scratch)
        _apply(scratch, operations, path, references, bound)
    finally:
        App.closeDocument(scratch_doc.Name)
        if active is not None and (App.ActiveDocument is None or App.ActiveDocument.Name != active):
            App.setActiveDocument(active)  # the GUI may activate the new document
    return references, bound


def _copy(source, target):
    """The label and dynamic properties of ``source`` on ``target``, with their status; values only for the friendly
    types (the others cannot be set, see _set)."""
    target.Label = source.Label  # error messages name the real VarSet
    for name in source.PropertiesList:
        if name in STATIC:
            continue
        type_id = source.getTypeIdOfProperty(name)
        target.addProperty(type_id, name, source.getGroupOfProperty(name), source.getDocumentationOfProperty(name))
        if type_id == _ENUMERATION:
            setattr(target, name, source.getEnumerationsOfProperty(name))
        if type_id in _FRIENDLY and getattr(source, name) is not None:
            setattr(target, name, getattr(source, name))
        target.setPropertyStatus(name, [s for s in source.getPropertyStatus(name) if isinstance(s, str)])


def _check_fields(operation, path):
    kind = operation["op"]
    required, optional = _FIELDS[kind]
    for field in operation:
        if field != "op" and field not in required + optional:
            raise _invalid(
                "%s.%s" % (path, field),
                "is not a field of %s (fields: %s)" % (kind, ", ".join(required + optional)),
            )
    for field in required:
        if field not in operation:
            raise _invalid("%s.%s" % (path, field), "is required for %s" % kind)
    if kind == "add":
        _type_id(operation["type"], path + ".type")
        is_enumeration = operation["type"] == "enumeration"
        if is_enumeration and not operation.get("options"):
            raise _invalid(path + ".options", "an enumeration needs its options, e.g. [\"Steel\", \"Aluminium\"]")
        if not is_enumeration and "options" in operation:
            raise _invalid(path + ".options", "only an enumeration has options; type is %r" % operation["type"])


def _type_id(kind, path):
    if kind in TYPES:
        return TYPES[kind]
    near = closest(kind, TYPES)
    raise _invalid(
        path,
        "unknown type %r%s; types: %s" % (kind, "; closest: %s" % ", ".join(near) if near else "", ", ".join(TYPES)),
        options=list(TYPES),
    )


def _apply(varset, operations, path, references, bound):
    """Apply ``operations`` in order. ``references`` and ``bound`` use the names from before the call. Returns the
    warnings of renames that FreeCAD completed despite an error."""
    warnings = []
    original = {}  # current name -> name before the call (None for a property this call added)
    touched = set()  # names this call added or renamed to
    for index, operation in enumerate(operations):
        at = "%s[%d]" % (path, index)
        kind = operation["op"]
        name = operation["name"]
        if kind == "add":
            _add(varset, operation, at)
            original[name] = None
            touched.add(name)
            continue
        _existing(varset, name, at + ".name")
        _check_status(varset, name, kind, at + ".name")
        before = original.get(name, name)
        if kind == "set":
            if before in bound:
                raise _invalid(
                    at + ".name",
                    "%s is computed by the expression %r, which would overwrite the value; clear the expression "
                    "first or set the properties it uses" % (name, bound[before]),
                )
            _set(varset, name, operation["value"], at + ".value")
        elif kind == "rename":
            if name in touched:
                raise _invalid(
                    at + ".name",
                    "%s was added or renamed earlier in this call; give it its final name in one operation" % name,
                )
            _check_rename(name, operation["to"], references.get(before, []) if before is not None else [], at + ".to")
            warning = _rename(varset, name, operation["to"], at + ".to")
            if warning:
                warnings.append(warning)
            original.pop(name, None)
            original[operation["to"]] = before
            touched.add(operation["to"])
        else:
            users = [where for where, _ in references.get(before, [])] if before is not None else []
            if users:
                raise _invalid(
                    at + ".name",
                    "%s is used by the expressions of %s; removing it would leave them pointing at nothing (26.3 "
                    "reports no error). Change or clear those expressions first, or rename the property instead"
                    % (name, ", ".join(users)),
                    referenced_by=users,
                )
            if not varset.removeProperty(name):
                raise _invalid(at + ".name", "FreeCAD did not remove %s" % name)
            original.pop(name, None)
    return warnings


def _check_status(varset, name, kind, path):
    """Refuse what the property status forbids: rename or remove a locked property, set a read-only one."""
    status = varset.getPropertyStatus(name)
    if kind in ("rename", "remove") and "LockDynamic" in status:
        raise _invalid(path, "%s is locked (LockDynamic) and cannot be renamed or removed" % name)
    if kind == "set" and ("ReadOnly" in status or "Immutable" in status):
        flags = ", ".join(s for s in status if s in ("ReadOnly", "Immutable"))
        raise _invalid(path, "%s is read-only (%s) and cannot be set" % (name, flags))


def _existing(varset, name, path):
    if name in STATIC:
        raise _invalid(
            path,
            "%s is a built-in property of every VarSet (%s); only properties added with add can be set, renamed "
            "or removed. Use object.set for Label" % (name, ", ".join(sorted(STATIC))),
        )
    names = [p for p in varset.PropertiesList if p not in STATIC]
    if name not in names:
        near = closest(name, names)
        raise ToolError(
            BAD_REFERENCE,
            "%s: %s has no property %r; closest: %s; properties: %s"
            % (path, varset.Label, name, ", ".join(near) or "none", ", ".join(names) or "none"),
            {"path": path, "closest": near, "options": names},
        )


def _check_name(varset, name, path):
    if name in varset.PropertiesList:
        raise _invalid(path, "a property %r already exists; pick another name, or set the existing one" % name)


def _add(varset, operation, path):
    name = operation["name"]
    _check_name(varset, name, path + ".name")
    try:
        varset.addProperty(
            _type_id(operation["type"], path + ".type"), name, operation.get("group", ""), operation.get("tooltip", "")
        )
    except NameError as exc:
        raise _invalid(path + ".name", "%r is not a valid name (%s): %s" % (name, _NAME_RULE, exc)) from exc
    if "options" in operation:
        setattr(varset, name, list(operation["options"]))
    if "value" in operation:
        _set(varset, name, operation["value"], path + ".value")


def _check_rename(name, to, users, path):
    """Refuse the case where 26.3 renameProperty can fail half-way: a transaction (always, here), a spreadsheet
    cell and another expression using the property. It then raises TypeError with the property and the sheet
    renamed but not the other expressions, and abortTransaction does not undo it (about 1 in 200 calls; no failure
    in 3000 calls with only one of the two kinds of use)."""
    cells = [where for where, in_sheet in users if in_sheet]
    others = [where for where, in_sheet in users if not in_sheet]
    if cells and others:
        raise _invalid(
            path,
            "%s is used by spreadsheet cells (%s) and by other expressions (%s); FreeCAD 26.3 can break the document "
            "when it renames such a property, so this rename is refused. Do it by hand instead: varset.property add "
            "%s with the same type and value, repoint each expression with expression.set and each cell with "
            "spreadsheet.set, then varset.property remove %s" % (name, ", ".join(cells), ", ".join(others), to, name),
            referenced_by=cells + others,
        )


def _rename_property(varset, name, to):
    varset.renameProperty(name, to)  # a function of its own so tests can stand in for the 26.3 TypeError


def _rename(varset, name, to, path):
    """Rename ``name`` to ``to``; returns a warning when FreeCAD raised TypeError but completed the rename."""
    _check_name(varset, to, path)
    try:
        _rename_property(varset, name, to)
    except NameError as exc:
        raise _invalid(path, "%r is not a valid name (%s): %s" % (to, _NAME_RULE, exc)) from exc
    except TypeError as exc:
        # 26.3 can stop half-way (see _check_rename); never report that as a success.
        stale = [where for where, _ in _references(varset).get(name, [])]
        if stale or name in varset.PropertiesList or to not in varset.PropertiesList:
            raise ToolError(
                EXECUTION_ERROR,
                "FreeCAD failed to rename %s to %s (%s); %s. Check those expressions and the VarSet with varset.get "
                "and expression.list" % (name, to, exc, "these expressions still use %s: %s" % (name, ", ".join(stale))
                                         if stale else "the rename did not complete"),
                {"path": path, "referenced_by": stale},
            ) from exc
        warning = "FreeCAD raised TypeError (%s) while renaming %s to %s, but the rename completed: no expression " \
            "uses %s any more" % (exc, name, to, name)
        App.Console.PrintWarning("MaxFCAgent varset.property: %s\n" % warning)
        return warning
    return None


def _set(varset, name, value, path):
    type_id = varset.getTypeIdOfProperty(name)
    kind = _FRIENDLY.get(type_id)
    if kind is None:
        raise _invalid(
            path,
            "%s is %s, which varset.property cannot set (types it sets: %s); change it in the property editor"
            % (name, type_id, ", ".join(TYPES)),
        )
    current = getattr(varset, name)
    unit = _unit(current)
    accepted = {
        "float": (float, int),
        "integer": (int,),
        "percent": (int,),
        "bool": (bool,),
        "string": (str,),
        "enumeration": (str,),
    }.get(kind, (float, int, str))
    if isinstance(value, bool) != (kind == "bool") or not isinstance(value, accepted):
        raise _invalid(path, "%s is %s; %s" % (name, kind or type_id, _value_hint(kind, unit, varset, name)))
    try:
        setattr(varset, name, value)
    except Exception as exc:
        raise _invalid(
            path, "cannot set %s (%s) to %r: %s; %s" % (name, kind or type_id, value, exc, _value_hint(kind, unit, varset, name))
        ) from exc
    stored = getattr(varset, name)
    stored = getattr(stored, "Value", stored)
    wanted = App.Units.Quantity(value).Value if kind in _QUANTITIES and isinstance(value, str) else value
    if kind in _QUANTITIES + ("float", "integer", "percent") and abs(stored - wanted) > 1e-9 * max(1.0, abs(wanted)):
        raise _invalid(
            path,
            "FreeCAD stores %s%s instead of %r for %s (%s): the value is out of range%s"
            % (_json_value(stored), " " + unit if unit else "", value, name, kind,
               "; use distance for a signed length" if kind == "length" else ""),
        )  # fmt: skip


def _value_hint(kind, unit, varset, name):
    if kind in _QUANTITIES:
        return 'give a number in %s or a string with a unit such as "20 %s"' % (unit, unit)
    if kind == "enumeration":
        return "give one of: %s" % ", ".join(varset.getEnumerationsOfProperty(name))
    if kind == "percent":
        return "give an integer from 0 to 100"
    return {
        "float": "give a number",
        "integer": "give an integer",
        "bool": "give true or false",
        "string": "give a string",
    }.get(kind, "give a number, boolean or string")


def _unit(value):
    """The unit FreeCAD stores a quantity in ("mm", "deg", "kg"), None for other values."""
    if not hasattr(value, "Unit"):
        return None
    text = str(App.Units.Quantity(1, value.Unit))
    return text.split(" ", 1)[1] if " " in text else None


def _result(varset):
    bound = {p.lstrip("."): e for p, e in varset.ExpressionEngine}
    properties = []
    for name in varset.PropertiesList:
        if name in STATIC:
            continue
        type_id = varset.getTypeIdOfProperty(name)
        value = getattr(varset, name)
        entry = {
            "name": name,
            "type": _FRIENDLY.get(type_id, type_id),
            "value": _json_value(value),
            "unit": _unit(value),
            "group": varset.getGroupOfProperty(name),
            "tooltip": varset.getDocumentationOfProperty(name),
        }
        if type_id == _ENUMERATION:
            entry["options"] = varset.getEnumerationsOfProperty(name)
        if name in bound:
            entry["expression"] = bound[name]
        properties.append(entry)
    return {"name": varset.Name, "label": varset.Label, "properties": properties}


def _references(varset):
    """{property name: [("Object.path", in a spreadsheet cell), ...]}: the expressions of every open document that use a property of
    ``varset``. Paths in other documents start with "Document#"."""
    doc = varset.Document
    qualifiers = [re.escape(varset.Name), re.escape("<<%s>>" % varset.Name), re.escape("<<%s>>" % varset.Label)]
    if re.match(r"^[A-Za-z_]\w*$", varset.Label):
        qualifiers.append(re.escape(varset.Label))
    # 26.3 stores Doc#Object.Prop, <<Label>>.Prop and, inside the VarSet itself, a bare Prop or .Prop.
    external = re.compile(
        r"(?<![\w.#<>])(?:(?P<doc>\w+|<<[^<>]*>>)#)?(?:%s)\.(?P<prop>[A-Za-z_]\w*)" % "|".join(qualifiers)
    )
    own = re.compile(r"(?<![\w.#<>])\.?(?P<prop>[A-Za-z_]\w*)(?![\w(])")
    found = {}
    for other in App.listDocuments().values():
        for obj in other.Objects:
            for path, expression, in_sheet in _expressions(obj):
                props = set()
                for match in external.finditer(expression):
                    prefix = match.group("doc")
                    if (prefix is None and other is doc) or (prefix is not None and prefix.strip("<>") in (doc.Name, doc.Label)):
                        props.add(match.group("prop"))
                if obj is varset:
                    props.update(m.group("prop") for m in own.finditer(expression))
                where = "%s.%s" % (obj.Name, path) if other is doc else "%s#%s.%s" % (other.Name, obj.Name, path)
                for prop in props:
                    found.setdefault(prop, []).append((where, in_sheet))
    return found


def _expressions(obj):
    """(path, expression, in a sheet cell) of ``obj``: its ExpressionEngine, and the formula cells of a sheet."""
    pairs = [(path.lstrip("."), expression, False) for path, expression in obj.ExpressionEngine]
    if obj.isDerivedFrom(SHEET):
        for cell in obj.getUsedCells():
            content = obj.getContents(cell)
            if content.startswith("="):
                pairs.append((cell, content[1:], True))
    return pairs


_VALUE = {
    "type": ["number", "boolean", "string"],
    "description": 'Quantities: a number in the stored unit (mm, deg, mm^2, mm^3, kg, ...) or a string with a unit '
    'such as "2 cm"; enumeration: one of its options.',
}
_FIELD_SCHEMAS = {
    "name": {"type": "string", "description": "Property name: a letter, then letters, digits or _."},
    "type": {"type": "string", "description": "One of: %s." % ", ".join(TYPES)},
    "value": _VALUE,
    "group": {"type": "string", "description": "Group shown in the property editor."},
    "tooltip": {"type": "string", "description": "Tooltip shown in the property editor."},
    "options": {"type": "array", "items": {"type": "string"}, "description": "enumeration: its values, in order."},
}
_PROPERTY_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "type"],
    "properties": _FIELD_SCHEMAS,
}
_OPERATION_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["op", "name"],
    "properties": dict(
        _FIELD_SCHEMAS,
        op={"type": "string", "enum": list(_FIELDS)},
        to={"type": "string", "description": "rename: the new name."},
    ),
}
_VARSET_PARAM = {"type": "string", "description": "VarSet name or label."}

_LISTING = (
    "The result lists the VarSet's properties: name, type, value, unit (null when the type has none), group, "
    "tooltip, options (enumeration) and expression (when an expression computes it)."
)
CREATE_DOC = (
    "Create a VarSet (App::VarSet): a named set of typed model parameters, the default place for dimensions that "
    "expressions use, e.g. Box.Length = Params.Width * 2. Optional label and initial properties, each as in "
    "varset.property add. Types: %s; length, distance, angle, area, volume, mass, force, pressure and time carry a "
    "unit, length cannot be negative (distance can), percent is an integer 0..100. %s" % (", ".join(TYPES), _LISTING)
)
PROPERTY_DOC = (
    "Change the properties of a VarSet with an ordered list of operations, all in one undo step; if one fails, "
    "none is applied. add {name, type, value?, group?, tooltip?, options?} (options: the values of an "
    "enumeration); set {name, value}; rename {name, to}; remove {name}. Types as in varset.create. A rename "
    "rewrites every expression that uses the property (FreeCAD does this); a property is renamed at most once per "
    "call. Limitation: a rename of a property used both by a spreadsheet cell and by another expression is refused, "
    "because FreeCAD 26.3 can leave the document half-renamed; do it by hand: add the new property with the same "
    "type and value, repoint the references with expression.set and spreadsheet.set, then remove the old one. A remove of a property that an expression uses (another object, a spreadsheet cell or the VarSet itself) "
    "is refused with the list of those expressions, because FreeCAD would leave them pointing at nothing without an "
    "error. Expressions are looked for in the open documents only: a closed document that uses the property "
    "(Doc#VarSet.Prop) is not seen, so open it first; scanned_documents in the result lists the documents searched. A property "
    "computed by an expression cannot be set. A locked property (LockDynamic) cannot be renamed or removed, a "
    "read-only one (ReadOnly, Immutable) cannot be set, and only the types of varset.create can be set. Built-in properties "
    "(Label, ...) are not changed here. If FreeCAD raises an error during a rename that still completed, the "
    "result has warnings. %s" % _LISTING
)
GET_DOC = "Read the properties of a VarSet without changing anything. %s" % _LISTING


def register(registry):
    registry.register(
        "varset.create",
        _with_example(
            CREATE_DOC,
            {"label": "Params", "properties": [{"name": "Width", "type": "length", "value": "50 mm", "group": "Plate"}]},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "document": DOCUMENT_PARAM,
                "label": {"type": "string", "description": "Label to refer to it in expressions, e.g. Params."},
                "properties": {"type": "array", "items": _PROPERTY_ITEM, "description": "Properties to add."},
            },
        },
        create,
        mutating=True,
    )
    registry.register(
        "varset.property",
        _with_example(
            PROPERTY_DOC,
            {
                "varset": "Params",
                "operations": [
                    {"op": "add", "name": "Material", "type": "enumeration", "options": ["Steel", "Aluminium"]},
                    {"op": "set", "name": "Width", "value": 60},
                    {"op": "rename", "name": "Height", "to": "Thickness"},
                ],
            },
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["varset", "operations"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "varset": _VARSET_PARAM,
                "operations": {"type": "array", "items": _OPERATION_ITEM, "description": "Applied in order."},
            },
        },
        change,
        mutating=True,
    )
    registry.register(
        "varset.get",
        _with_example(GET_DOC, {"varset": "Params"}),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["varset"],
            "properties": {"document": DOCUMENT_PARAM, "varset": _VARSET_PARAM},
        },
        get,
    )
