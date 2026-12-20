# SPDX-License-Identifier: LGPL-3.0-only
"""expression.set, expression.clear and expression.list: bind any property to an expression (wave 2, T6, S5)."""

from .. import path_policy, refs
from ..errors import INVALID_PARAMS, ToolError, closest
from .document import DOCUMENT_PARAM
from .objects import _is_file_property, _json_value
from .partdesign import _with_example
from .sketch_edit import DIMENSIONS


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
    if obj.isDerivedFrom(refs.SKETCH) and parts[0].split("[")[0] == "Constraints":
        return obj, _constraint(obj, parts, path + ".property")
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


def _check_file_expression(obj, prop, expression, path):
    """A file property FreeCAD reads on recompute (object.set's rule) takes only a string literal <<path>> whose
    path is in an allowed folder (S3): any other expression could compute a path outside them."""
    if "." in prop or not _is_file_property(obj, prop):
        return
    text = expression.strip()
    if not (text.startswith("<<") and text.endswith(">>") and ">>" not in text[2:-2]):
        raise _invalid(
            path,
            "%s.%s is a file property: give a string literal <<absolute path>>, got %r; a computed expression "
            "could name a file outside the folders MaxFCAgent may use" % (obj.Name, prop, expression),
        )
    try:
        value = obj.evalExpression(text)
    except RuntimeError as exc:  # Base.ParserError, e.g. <<a>>>
        raise _invalid(path, "%s.%s = %r: %s; give a string literal <<absolute path>>" % (obj.Name, prop, expression, exc)) from exc
    if value != "":
        path_policy.check(value, write=False, field=path)


def _constraint(sketch, parts, path):
    """``Constraints.<name>`` once it names a driving dimension of ``sketch``; FreeCAD also takes an index or
    any named constraint, but an index shifts when constraints are added or deleted and only dimensions have
    a value the solver uses."""
    constraints = sketch.Constraints
    dimensions = sorted(c.Name for c in constraints if c.Name and c.Type in DIMENSIONS and c.Driving)
    listed = "named driving dimensions of %s: %s" % (sketch.Name, ", ".join(dimensions) or "none")
    if parts[0] != "Constraints" or len(parts) != 2:
        raise _invalid(
            path,
            "%s: bind a sketch dimension by name, as Constraints.<name>; name it first with sketch.edit "
            "rename_constraint {constraint: <index>, name}; %s" % (".".join(parts), listed),
            options=dimensions,
        )
    names = [c.Name for c in constraints]
    if parts[1] not in names:
        near = closest(parts[1], dimensions)
        raise _invalid(
            path,
            "%s has no constraint named %r; closest: %s; %s"
            % (sketch.Name, parts[1], ", ".join(near) or "none", listed),
            closest=near,
            options=dimensions,
        )
    constraint = constraints[names.index(parts[1])]
    if constraint.Type not in DIMENSIONS:
        raise _invalid(
            path,
            "constraint %r of %s is %s, which has no value; %s" % (parts[1], sketch.Name, constraint.Type, listed),
            options=dimensions,
        )
    if not constraint.Driving:
        raise _invalid(
            path,
            "constraint %r of %s is a reference (driving false): its value follows the geometry; sketch.edit "
            "set_driving it to true first" % (parts[1], sketch.Name),
            options=dimensions,
        )
    return ".".join(parts)


def set_expressions(params):
    doc = refs.find_document(params.get("document"))
    targets = [_target(doc, b, i) for i, b in enumerate(params["bindings"])]
    for index, ((obj, prop), binding) in enumerate(zip(targets, params["bindings"])):
        _check_file_expression(obj, prop, binding["expression"], "params.bindings[%d].expression" % index)
    # (object, property, expression before this call or None, constraint value or None), to undo a failed recompute
    previous = []
    for index, ((obj, prop), binding) in enumerate(zip(targets, params["bindings"])):
        path = "params.bindings[%d].expression" % index
        datum = None
        if obj.isDerivedFrom(refs.SKETCH) and prop.startswith("Constraints."):
            datum = obj.getDatum(prop.partition(".")[2])
        previous.append((obj, prop, _bindings(obj).get(prop), datum))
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
            # abortTransaction restores the expressions but leaves the objects marked Invalid until a recompute;
            # a sketch also needs its constraint value back, as clearing an expression keeps the value it set.
            for owner, name, expression, datum in reversed(previous):
                owner.setExpression(name, expression)
                if datum is not None:
                    owner.setDatum(name.partition(".")[2], datum)  # a Quantity: an angle keeps its unit
            doc.recompute()
            if obj.isDerivedFrom(refs.SKETCH) and prop.startswith("Constraints."):
                hint = "the sketch does not solve with that value; give one its geometry allows (sketch.diagnose)"
            else:
                hint = (
                    "reference an existing object (Name or <<Label>>) and one of its properties or aliases "
                    "(expression.list shows the bindings)"
                )
            raise _invalid(
                "params.bindings[%d].expression" % index,
                "%s.%s = %r does not evaluate: %s; %s"
                % (obj.Name, prop, params["bindings"][index]["expression"], status.replace("\n", " "), hint),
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


def _bound(doc, binding, index):
    """A binding that exists, as expression.list names it, needs no other check to be cleared: the GUI binds an
    unnamed sketch constraint as Constraints[i], a form expression.set refuses."""
    obj = refs.find_object(doc, binding["object"], "params.bindings[%d].object" % index)
    prop = binding["property"].lstrip(".")
    return (obj, prop) if prop in _bindings(obj) else _target(doc, binding, index)


def clear_expressions(params):
    doc = refs.find_document(params.get("document"))
    cleared = [_bound(doc, b, i) for i, b in enumerate(params["bindings"])]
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
        stored = {path.lstrip("."): path for path, _expression in obj.ExpressionEngine}
        obj.setExpression(stored[prop], None)  # as stored: an index path needs its leading dot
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
    "description": "Property, or a sub-path such as Placement.Base.x or Placement.Rotation.Angle (degrees); "
    "on a sketch, Constraints.<name> of a named driving dimension.",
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
            "(use <<Label>> for a sheet named like a unit, e.g. S); units are allowed (5 mm, 30 deg). A sketch "
            "dimension is bound as property Constraints.<name>: a named, driving distance, radius, diameter or angle "
            "(name it with sketch.edit rename_constraint; an index, an unnamed, reference or valueless constraint is "
            "refused). A value the sketch cannot solve is an error. Every binding "
            "is checked after the recompute: a syntax error, a cyclic reference, an unknown target property and a "
            "reference to something that does not exist are errors, and the whole call is rolled back. The result "
            "gives each binding with its value after the recompute (mm, degrees). object.set sets plain values.",
            {
                "bindings": [
                    {"object": "Box", "property": "Length", "expression": "Params.width * 2"},
                    {"object": "Box", "property": "Placement.Base.x", "expression": "VarSet.Offset"},
                    {"object": "Sketch", "property": "Constraints.width", "expression": "<<Params>>.Width"},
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
            "A property without an expression is an error that lists the object's bound properties. Any property "
            "as expression.list names it can be cleared, e.g. a sketch's Constraints[3] bound in the FreeCAD GUI.",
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
