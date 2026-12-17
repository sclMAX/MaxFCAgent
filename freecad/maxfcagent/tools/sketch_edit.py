# SPDX-License-Identifier: LGPL-3.0-only
"""sketch.edit: change an existing sketch with a list of operations, in one transaction (wave 1 T9)."""

import math

import FreeCAD as App
import Sketcher

from .. import fmt, refs, schema
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
from ..executor import sketch_info
from .document import DOCUMENT_PARAM
from .sketch import CONSTRAINT_FORMS, INPUT as CREATE_INPUT, PLANES, POSITIONS, _form_error, _support, build_constraints, build_geometry

# Constraint types sketch.edit adds to sketch.create's: Angle (degrees) and SnellsLaw (n2/n1).
EXTRA_FORMS = {
    "angle": ("Angle", [("geo1", "value"), ("geo1", "geo2", "value")]),
    "snell": ("SnellsLaw", [("geo1", "pos1", "geo2", "pos2", "geo3", "value")]),
}
# Dimensions set_value may change; True when the value must be > 0.
DIMENSIONS = {"Distance": True, "Radius": True, "Diameter": True, "SnellsLaw": True, "DistanceX": False, "DistanceY": False, "Angle": False}

_INDEXES = {"type": "array", "items": {"type": "integer", "minimum": 0}}
_REF = {"type": ["integer", "string"], "description": "Constraint index, or its name (see rename_constraint)."}
_CONSTRAINT_ITEM = dict(CREATE_INPUT["properties"]["constraints"]["items"])
_CONSTRAINT_ITEM["properties"] = dict(
    _CONSTRAINT_ITEM["properties"],
    type={"type": "string", "enum": list(CONSTRAINT_FORMS) + list(EXTRA_FORMS)},
    value={"type": "number", "description": "Length in mm; angle in degrees; snell n2/n1."},
)
_FACE = CREATE_INPUT["properties"]["face"]

# Fields of each operation: (required, optional), each field with the schema its value must match.
OPERATIONS = {
    "add_geometry": ({"geometry": CREATE_INPUT["properties"]["geometry"]}, {}),
    "delete_geometry": ({"geometry": _INDEXES}, {}),
    "add_constraints": ({"constraints": {"type": "array", "items": _CONSTRAINT_ITEM}}, {}),
    "delete_constraints": ({"constraints": _INDEXES}, {}),
    "set_value": ({"constraint": _REF, "value": {"type": "number"}}, {}),
    "set_construction": ({"geometry": _INDEXES, "construction": {"type": "boolean"}}, {}),
    "set_driving": ({"constraint": _REF, "driving": {"type": "boolean"}}, {}),
    "rename_constraint": ({"constraint": _REF, "name": {"type": "string"}}, {}),
    "reattach": ({}, {"plane": {"type": "string", "enum": list(PLANES)}, "face": _FACE, "offset": {"type": "number"}}),
}


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _moved(error, old, new):
    """``error`` with its path prefix ``old`` (a sketch.create path) replaced by ``new``."""
    error.message = error.message.replace(old, new, 1)
    error.args = (error.message,)
    if isinstance(error.details, dict) and str(error.details.get("path", "")).startswith(old):
        error.details["path"] = new + error.details["path"][len(old):]
    return error


def _fields(op, path):
    required, optional = OPERATIONS[op["op"]]
    allowed = ", ".join(list(required) + list(optional))
    for field in required:
        if field not in op:
            raise _invalid("%s.%s" % (path, field), "is required for %s (fields: %s)" % (op["op"], allowed))
    for field, value in op.items():
        if field == "op":
            continue
        if field not in required and field not in optional:
            raise _invalid("%s.%s" % (path, field), "is not used by %s (fields: %s)" % (op["op"], allowed))
        errors = schema.validate(required.get(field) or optional[field], value, "%s.%s" % (path, field))
        if errors:
            raise ToolError(INVALID_PARAMS, "; ".join(e["message"] for e in errors), {"errors": errors})


def _indexes(indexes, count, path, what="geometry"):
    for k, index in enumerate(indexes):
        if index >= count:
            raise _invalid("%s[%d]" % (path, k), "%s index %d out of range (0..%d)" % (what, index, count - 1))
        if index in indexes[:k]:
            raise _invalid("%s[%d]" % (path, k), "%s index %d is given twice" % (what, index))
    return indexes


def _constraint(sketch, ref, path):
    """The index of the constraint ``ref`` (an index or a name)."""
    constraints = sketch.Constraints
    if isinstance(ref, int):
        if not 0 <= ref < len(constraints):
            raise _invalid(path, "constraint index %d out of range (0..%d)" % (ref, len(constraints) - 1))
        return ref
    names = [c.Name for c in constraints if c.Name]
    if ref not in names:
        raise ToolError(
            INVALID_PARAMS,
            "%s: no constraint named %r; named constraints: %s" % (path, ref, ", ".join(names) or "none"),
            {"path": path, "options": names},
        )
    return [c.Name for c in constraints].index(ref)


def _extra_constraint(item, count, path):
    """The Sketcher constraints of an angle or snell item; snell adds the GUI's coincident and point on boundary."""
    kind = item["type"]
    sketcher_type, forms = EXTRA_FORMS[kind]
    given = {f for f in item if f != "type" and item[f] != "edge"}
    form = next((f for f in forms if set(f) == given), None)
    if form is None:
        raise _form_error(path, kind, forms, item, given)
    for field in form:
        if field.startswith("geo") and not -2 <= item[field] < count:
            raise _invalid(
                "%s.%s" % (path, field),
                "geometry index %d out of range (0..%d; -1 is the X axis, -2 the Y axis)" % (item[field], count - 1),
            )
    geos = [item[f] for f in form if f.startswith("geo")]
    if kind == "angle":
        return [Sketcher.Constraint("Angle", *geos, math.radians(item["value"]))]
    if item["value"] <= 0:
        raise _invalid("%s.value" % path, "the ratio n2/n1 must be > 0")
    first, second, boundary = geos
    pos1, pos2 = POSITIONS[item["pos1"]], POSITIONS[item["pos2"]]
    return [
        Sketcher.Constraint("Coincident", first, pos1, second, pos2),
        Sketcher.Constraint("PointOnObject", first, pos1, boundary),
        Sketcher.Constraint("SnellsLaw", first, pos1, second, pos2, boundary, float(item["value"])),
    ]


def _add_geometry(sketch, op, path, sources):
    try:
        geometry, geometry_map, construction, helpers = build_geometry(op["geometry"])
    except ToolError as error:
        raise _moved(error, "params.geometry", path + ".geometry") from None
    first = sketch.GeometryCount
    sketch.addGeometry(geometry, False)
    for index, flag in enumerate(construction):
        if flag:
            sketch.setConstruction(first + index, True)
    for constraint, _ in helpers:
        # build_geometry numbers the new geometry from 0.
        for attr in ("First", "Second", "Third"):
            if getattr(constraint, attr) >= 0:
                setattr(constraint, attr, getattr(constraint, attr) + first)
    start = len(sketch.Constraints)
    if helpers:
        sketch.addConstraint([c for c, _ in helpers])
    sources += ["%s.%s" % (path, source) for _, source in helpers]
    return {
        "geometry": list(range(first, first + len(geometry))),
        "geometry_map": geometry_map,
        "constraints": list(range(start, len(sketch.Constraints))),
    }


def _add_constraints(sketch, op, path, sources):
    built = []
    for index, item in enumerate(op["constraints"]):
        item_path = "%s.constraints[%d]" % (path, index)
        if item["type"] in EXTRA_FORMS:
            constraints = _extra_constraint(item, sketch.GeometryCount, item_path)
        else:
            try:
                constraints = [c for c, _ in build_constraints([item], sketch.Geometry)]
            except ToolError as error:
                raise _moved(error, "params.constraints[0]", item_path) from None
        built += [(c, "constraints[%d]" % index) for c in constraints]
    start = len(sketch.Constraints)
    if built:
        sketch.addConstraint([c for c, _ in built])
    sources += ["%s.%s" % (path, source) for _, source in built]
    return {"constraints": list(range(start, len(sketch.Constraints))), "constraint_map": [s for _, s in built]}


def _delete_geometry(sketch, op, path, sources):
    deleted = set(_indexes(op["geometry"], sketch.GeometryCount, path + ".geometry"))
    removed = [
        k for k, c in enumerate(sketch.Constraints) if deleted & {c.First, c.Second, c.Third}
    ]
    sketch.delGeometries(sorted(deleted))
    for k in reversed(removed):
        del sources[k]
    return {"removed_constraints": removed}


def _delete_constraints(sketch, op, path, sources):
    indexes = _indexes(op["constraints"], len(sketch.Constraints), path + ".constraints", "constraint")
    sketch.delConstraints(sorted(indexes))
    for k in sorted(indexes, reverse=True):
        del sources[k]
    return {}


def _set_value(sketch, op, path, sources):
    index = _constraint(sketch, op["constraint"], path + ".constraint")
    constraint = sketch.Constraints[index]
    if constraint.Type not in DIMENSIONS:
        raise _invalid(
            path + ".constraint",
            "constraint %d is %s, which has no value; set_value changes %s" % (index, constraint.Type, ", ".join(DIMENSIONS)),
        )
    if not constraint.Driving:
        raise _invalid(
            path + ".constraint",
            "constraint %d is a reference (driving false): its value follows the geometry; "
            "set_driving it to true first" % index,
        )
    value = op["value"]
    if DIMENSIONS[constraint.Type] and value <= 0:
        raise _invalid(path + ".value", "must be > 0 for %s" % constraint.Type)
    try:
        sketch.setDatum(index, math.radians(value) if constraint.Type == "Angle" else float(value))
    except ValueError as error:
        raise _invalid(path + ".value", "FreeCAD rejects %s for constraint %d: %s" % (value, index, error)) from None
    return {"constraint": index, "value": value}


def _set_construction(sketch, op, path, sources):
    for index in _indexes(op["geometry"], sketch.GeometryCount, path + ".geometry"):
        sketch.setConstruction(index, op["construction"])
    return {}


def _set_driving(sketch, op, path, sources):
    index = _constraint(sketch, op["constraint"], path + ".constraint")
    try:
        sketch.setDriving(index, op["driving"])
    except ValueError as error:
        raise _invalid(path + ".constraint", "constraint %d cannot change driving: %s" % (index, error)) from None
    return {"constraint": index}


def _rename_constraint(sketch, op, path, sources):
    index = _constraint(sketch, op["constraint"], path + ".constraint")
    name = op["name"]
    names = [c.Name for c in sketch.Constraints]
    if name and name in names and names.index(name) != index:
        raise _invalid(path + ".name", "constraint %d is already named %r" % (names.index(name), name))
    sketch.renameConstraint(index, name)
    return {"constraint": index, "name": name}


def _reattach(sketch, op, path, sources):
    body = sketch.getParentGeoFeatureGroup()
    if body is None or not body.isDerivedFrom(refs.BODY):
        raise _invalid(path, "%s is not in a body; reattach works on sketches in a PartDesign body" % sketch.Name)
    params = {k: op[k] for k in ("plane", "face") if k in op}
    if "plane" in params:
        params["body"] = body.Name
    try:
        owner, support, sub = _support(sketch.Document, params)
    except ToolError as error:
        raise _moved(error, "params", path) from None
    if owner != body:
        raise ToolError(
            BAD_REFERENCE,
            "%s.face.object: %s is in body %s, the sketch is in body %s; use a face of %s"
            % (path, support.Name, owner.Name, body.Name, body.Name),
            {"path": path + ".face.object", "options": [body.Name]},
        )
    if support == sketch or sketch in support.OutListRecursive:
        # FreeCAD accepts it, and the document is then left with a dependency cycle that never recomputes.
        raise _invalid(
            path + ".face.object",
            "%s depends on %s, so the sketch cannot be attached to it; use a face of a feature before the sketch"
            % (support.Name, sketch.Name),
        )
    sketch.AttachmentSupport = (support, [sub])
    sketch.MapMode = "FlatFace"
    sketch.AttachmentOffset = App.Placement(App.Vector(0, 0, op.get("offset", 0)), App.Rotation())
    sketch.recompute()
    rotation = sketch.Placement.Rotation
    return {
        "axes": {
            "origin": fmt.vec(sketch.Placement.Base),
            "x": fmt.vec(rotation.multVec(App.Vector(1, 0, 0))),
            "y": fmt.vec(rotation.multVec(App.Vector(0, 1, 0))),
            "normal": fmt.vec(rotation.multVec(App.Vector(0, 0, 1))),
        }
    }


_APPLY = {
    "add_geometry": _add_geometry,
    "delete_geometry": _delete_geometry,
    "add_constraints": _add_constraints,
    "delete_constraints": _delete_constraints,
    "set_value": _set_value,
    "set_construction": _set_construction,
    "set_driving": _set_driving,
    "rename_constraint": _rename_constraint,
    "reattach": _reattach,
}


def _check_solver(sketch, sources):
    """Reject conflicting, redundant or malformed constraints, named by index and by where they came from."""
    sketch.solve()
    info = sketch_info(sketch)
    problems = {kind: info[kind] for kind in ("conflicting", "redundant", "malformed") if info[kind]}
    if not problems:
        return info
    named = {kind: [{"index": i, "source": sources[i]} for i in indexes] for kind, indexes in problems.items()}
    described = "; ".join(
        "%s constraints %s" % (kind, ", ".join("%d (%s)" % (n["index"], n["source"]) for n in found))
        for kind, found in named.items()
    )
    raise ToolError(
        INVALID_PARAMS,
        "params.operations: after the operations the sketch has %s; nothing was changed. Delete or change one of "
        "them, or make a dimension a reference with set_driving false" % described,
        dict(named, path="params.operations"),
    )


def edit(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    # Where each constraint comes from, for the solver error: the sketch before the call, or an operation.
    sources = ["sketch constraint %d" % k for k in range(len(sketch.Constraints))]
    results = []
    for index, op in enumerate(params["operations"]):
        path = "params.operations[%d]" % index
        _fields(op, path)
        result = {"op": op["op"]}
        result.update(_APPLY[op["op"]](sketch, op, path, sources))
        results.append(result)
    solver = _check_solver(sketch, sources)
    return {
        "name": sketch.Name,
        "label": sketch.Label,
        "geometry_count": sketch.GeometryCount,
        "constraint_count": len(sketch.Constraints),
        "operations": results,
        "solver": solver,
    }


INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sketch", "operations"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sketch": {"type": "string", "description": "Sketch name or label."},
        "operations": {
            "type": "array",
            "description": "Applied in order; indexes refer to the sketch as the earlier operations left it.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["op"],
                "properties": {
                    "op": {"type": "string", "enum": list(OPERATIONS)},
                    "geometry": {
                        "type": "array",
                        "description": "add_geometry: items as in sketch.create; delete_geometry, set_construction: "
                        "geometry indexes.",
                    },
                    "constraints": {
                        "type": "array",
                        "description": "add_constraints: items as in sketch.create, plus angle and snell; "
                        "delete_constraints: constraint indexes.",
                    },
                    "constraint": _REF,
                    "value": {"type": "number", "description": "set_value: mm, degrees for an angle, n2/n1 for snell."},
                    "construction": {"type": "boolean"},
                    "driving": {"type": "boolean", "description": "false: a reference dimension that only measures."},
                    "name": {"type": "string", "description": "rename_constraint: new name; empty clears it."},
                    "plane": OPERATIONS["reattach"][1]["plane"],
                    "face": _FACE,
                    "offset": {"type": "number", "description": "reattach: offset along the new normal, mm."},
                },
            },
        },
    },
}

DOC = (
    "Change an existing sketch: operations applied in order in one transaction; if any fails, or the sketch then "
    "has conflicting, redundant or malformed constraints, nothing changes and the error names them with the "
    "operation or existing constraint each came from. Indexes refer to the sketch as the earlier operations left "
    "it (geometry added by an earlier operation can be constrained by a later one). Operations: add_geometry "
    "{geometry: items as in sketch.create, with their helper constraints}; delete_geometry {geometry: indexes} "
    "(later geometry is renumbered down, and the constraints on the deleted geometry are removed and reported); "
    "add_constraints {constraints: items as in sketch.create, plus angle {geo1, value} (a line from +X, or an "
    "arc's span) or {geo1, geo2, value} (from line geo1 to line geo2), in degrees, and snell {geo1, pos1, geo2, "
    "pos2, geo3, value}: a ray geo1 ending at pos1 refracts into ray geo2 from pos2 at boundary geo3, value = n2/n1; "
    "like the GUI it also joins the two points and puts them on the boundary}; delete_constraints {constraints: "
    "indexes}; set_value {constraint, value} changes a driving dimension (mm, degrees for angles, n2/n1 for snell); "
    "set_construction {geometry: indexes, construction}: construction geometry is left out of the profile; "
    "set_driving {constraint, driving}: false makes a dimension a reference that measures and frees its degree of "
    "freedom; rename_constraint {constraint, name}, so later operations and calls can give the name as constraint; "
    "reattach {plane XY/XZ/YZ | face {object, sub}, offset}: attach the sketch to another plane or face of its body, "
    "as in sketch.create (offset defaults to 0). The result has geometry_count, constraint_count, a result per "
    "operation (new geometry and constraint indexes with their maps, removed constraints, axes after reattach) and "
    'the solver state (dof, conflicting, redundant, partially_redundant, malformed). Example: {"sketch": "Sketch", '
    '"operations": [{"op": "rename_constraint", "constraint": 10, "name": "width"}, {"op": "set_value", '
    '"constraint": "width", "value": 30}, {"op": "add_geometry", "geometry": [{"type": "circle", "center": [10, 5], '
    '"radius": 2}]}, {"op": "add_constraints", "constraints": [{"type": "diameter", "geo1": 4, "value": 4}]}]}'
)


def register(registry):
    registry.register("sketch.edit", DOC, INPUT, edit, mutating=True)
