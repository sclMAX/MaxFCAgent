# SPDX-License-Identifier: LGPL-3.0-only
"""expression.set, expression.clear and expression.list: bind any property to an expression (wave 2, T6, S5)."""

from .. import refs
from ..errors import INVALID_PARAMS, ToolError, closest
from .document import DOCUMENT_PARAM
from .objects import _json_value
from .partdesign import _with_example


def _invalid(path, message, **details):
    details["path"] = path
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), details)


def _bindings(obj):
    """``{property path: expression}`` of ``obj``; FreeCAD prefixes sub-paths with a dot."""
    return {path.lstrip("."): expression for path, expression in obj.ExpressionEngine}


def _value(obj, prop):
    return _json_value(obj.evalExpression(prop))  # in the expression's units: an angle in degrees


def _target(doc, binding, index):
    """``(object, property path)`` once the path names a property, or sub-attribute, of the object."""
    path = "params.bindings[%d]" % index
    obj = refs.find_object(doc, binding["object"], path + ".object")
    prop = binding["property"].lstrip(".")
    parts = prop.split(".")
    if parts[0] not in obj.PropertiesList:
        near = closest(parts[0], obj.PropertiesList)
        raise _invalid(
            path + ".property",
            "%s has no property %r; closest: %s" % (obj.Name, parts[0], ", ".join(near) or "none"),
            closest=near,
            options=sorted(obj.PropertiesList),
        )
    value = getattr(obj, parts[0])
    for depth, part in enumerate(parts[1:], 1):
        if not hasattr(value, part):
            names = [a for a in dir(value) if not a.startswith("_") and not callable(getattr(value, a))]
            near = closest(part, names)
            raise _invalid(
                path + ".property",
                "%s.%s has no %r; closest: %s; options: %s"
                % (obj.Name, ".".join(parts[:depth]), part, ", ".join(near) or "none", ", ".join(sorted(names))),
                closest=near,
                options=sorted(names),
            )
        value = getattr(value, part)
    return obj, prop


def set_expressions(params):
    doc = refs.find_document(params.get("document"))
    targets = [_target(doc, b, i) for i, b in enumerate(params["bindings"])]
    previous = []  # (object, property, expression before this call or None), to undo a failed recompute
    for index, ((obj, prop), binding) in enumerate(zip(targets, params["bindings"])):
        path = "params.bindings[%d].expression" % index
        previous.append((obj, prop, _bindings(obj).get(prop)))
        try:
            obj.setExpression(prop, binding["expression"])
        except RuntimeError as exc:  # Base.ParserError derives from RuntimeError
            if type(exc).__name__ == "ParserError":
                hint = "fix the syntax, e.g. Sheet.width * 2 or <<Label>>.alias + 5 mm"
            elif "cyclic" in str(exc):
                hint = "the expression depends on %s itself; bind it to values that do not" % obj.Name
            else:
                raise
            raise _invalid(path, "%s.%s = %r: %s; %s" % (obj.Name, prop, binding["expression"], exc, hint)) from exc
    doc.recompute()
    for index, (obj, prop) in enumerate(targets):
        state = obj.State
        if "Invalid" in state or "Error" in state or not obj.isValid():
            status = obj.getStatusString()
            index = _failing(obj, targets, params["bindings"], index)
            prop = targets[index][1]
            # abortTransaction restores the expressions but leaves the objects marked Invalid until a recompute.
            for owner, name, expression in reversed(previous):
                owner.setExpression(name, expression)
            doc.recompute()
            raise _invalid(
                "params.bindings[%d].expression" % index,
                "%s.%s = %r does not evaluate: %s; reference an existing object (Name or <<Label>>) and one of "
                "its properties or aliases (expression.list shows the bindings)"
                % (obj.Name, prop, params["bindings"][index]["expression"], status.replace("\n", " ")),
                status=status,
            )
    return {
        "bindings": [
            {"object": obj.Name, "property": prop, "expression": _bindings(obj)[prop], "value": _value(obj, prop)}
            for obj, prop in targets
        ]
    }


def _failing(obj, targets, bindings, first):
    """The index of the first binding of ``obj`` whose expression does not evaluate; else ``first``."""
    for index, (owner, _prop) in enumerate(targets):
        if owner is obj:
            try:
                obj.evalExpression(bindings[index]["expression"])
            except Exception:
                return index
    return first


def clear_expressions(params):
    doc = refs.find_document(params.get("document"))
    cleared = [_target(doc, b, i) for i, b in enumerate(params["bindings"])]
    for index, (obj, prop) in enumerate(cleared):
        bound = _bindings(obj)
        if prop not in bound:
            raise _invalid(
                "params.bindings[%d].property" % index,
                "%s.%s has no expression; bound properties of %s: %s"
                % (obj.Name, prop, obj.Name, ", ".join(sorted(bound)) or "none"),
                options=sorted(bound),
            )
    for obj, prop in cleared:
        obj.setExpression(prop, None)
    doc.recompute()
    return {"cleared": [{"object": obj.Name, "property": prop, "value": _value(obj, prop)} for obj, prop in cleared]}


def list_expressions(params):
    doc = refs.find_document(params.get("document"))
    objects = [refs.find_object(doc, params["object"])] if "object" in params else doc.Objects
    bindings = []
    for obj in objects:
        for prop, expression in sorted(_bindings(obj).items()):
            entry = {"object": obj.Name, "property": prop, "expression": expression}
            try:
                entry["value"] = _value(obj, prop)
            except Exception as exc:  # a stored binding can point at something removed since
                entry["value"] = None
                entry["error"] = str(exc)
            bindings.append(entry)
    return {"bindings": bindings}


_OBJECT = {"type": "string", "description": "Object name or label."}
_PROPERTY = {
    "type": "string",
    "description": "Property, or a sub-path such as Placement.Base.x or Placement.Rotation.Angle (degrees).",
}


def _input(item_properties, description):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["bindings"],
        "properties": {
            "document": DOCUMENT_PARAM,
            "bindings": {
                "type": "array",
                "minItems": 1,
                "description": description,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": list(item_properties),
                    "properties": item_properties,
                },
            },
        },
    }


def register(registry):
    registry.register(
        "expression.set",
        _with_example(
            "Bind properties of any objects to expressions (parametric model: a dimension driven by a Spreadsheet "
            "alias or a VarSet property). An expression references Name.Property, Sheet.alias, or <<Label>>.alias "
            "(use <<Label>> for a sheet named like a unit, e.g. S); units are allowed (5 mm, 30 deg). Every binding "
            "is checked after the recompute: a syntax error, a cyclic reference, an unknown target property and a "
            "reference to something that does not exist are errors, and the whole call is rolled back. The result "
            "gives each binding with its value after the recompute (mm, degrees). object.set sets plain values.",
            {
                "bindings": [
                    {"object": "Box", "property": "Length", "expression": "Params.width * 2"},
                    {"object": "Box", "property": "Placement.Base.x", "expression": "VarSet.Offset"},
                ]
            },
        ),
        _input(
            {"object": _OBJECT, "property": _PROPERTY, "expression": {"type": "string", "description": "e.g. Sheet.width + 5 mm"}},
            "The bindings to set, applied in order as one transaction.",
        ),
        set_expressions,
        mutating=True,
    )
    registry.register(
        "expression.clear",
        _with_example(
            "Remove expression bindings; each property keeps its last value and can be set again with object.set. "
            "A property without an expression is an error that lists the object's bound properties.",
            {"bindings": [{"object": "Box", "property": "Placement.Base.x"}]},
        ),
        _input({"object": _OBJECT, "property": _PROPERTY}, "The bindings to remove."),
        clear_expressions,
        mutating=True,
    )
    registry.register(
        "expression.list",
        _with_example(
            "List expression bindings (object, property, expression, current value) of one object, or of every "
            "object in the document when object is not given. Read-only. A binding that no longer evaluates has "
            "value null and an error.",
            {"object": "Box"},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"document": DOCUMENT_PARAM, "object": _OBJECT},
        },
        list_expressions,
    )
