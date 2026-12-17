# SPDX-License-Identifier: LGPL-3.0-only
"""sketch.edit: change an existing sketch with a list of operations, in one transaction (wave 1 T9)."""

import math

import FreeCAD as App
import Part
import Sketcher

from .. import fmt, refs, schema
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from ..executor import sketch_info
from .document import DOCUMENT_PARAM
from .sketch import CONSTRAINT_FORMS, INPUT as CREATE_INPUT, PLANES, POSITIONS, _form_error, _support, _xy, build_constraints, build_geometry

# Constraint types sketch.edit adds to sketch.create's: Angle (degrees) and SnellsLaw (n2/n1).
EXTRA_FORMS = {
    "angle": ("Angle", [("geo1", "value"), ("geo1", "geo2", "value")]),
    "snell": ("SnellsLaw", [("geo1", "pos1", "geo2", "pos2", "geo3", "value")]),
}
# Dimensions set_value may change; True when the value must be > 0.
DIMENSIONS = {"Distance": True, "Radius": True, "Diameter": True, "SnellsLaw": True, "DistanceX": False, "DistanceY": False, "Angle": False}

_INDEXES = {"type": "array", "items": {"type": "integer", "minimum": 0}}
_GEO_ATTRS = {"geo1": "First", "geo2": "Second", "geo3": "Third"}
_REF = {"type": ["integer", "string"], "description": "Constraint index, or its name (see rename_constraint)."}
_CONSTRAINT_ITEM = dict(CREATE_INPUT["properties"]["constraints"]["items"])
_CONSTRAINT_ITEM["properties"] = dict(
    _CONSTRAINT_ITEM["properties"],
    type={"type": "string", "enum": list(CONSTRAINT_FORMS) + list(EXTRA_FORMS)},
    value={"type": "number", "description": "Length in mm; angle in degrees; snell n2/n1."},
    **{
        field: {"type": "integer", "description": "Geometry index; -1 X axis, -2 Y axis, -3, -4, ... external geometry."}
        for field in _GEO_ATTRS
    },
)
_FACE = CREATE_INPUT["properties"]["face"]
_GEO = {"type": "integer", "minimum": 0}
_XY = {"type": "array", "items": {"type": "number"}, "description": "[x, y] in sketch coordinates, mm."}
_END = {"type": "string", "enum": ["start", "end"]}
_BOOL = {"type": "boolean"}
_NUMBER = {"type": "number"}
_POINT_REF = {
    "type": "object",
    "additionalProperties": False,
    "required": ["geometry", "pos"],
    "properties": {"geometry": _GEO, "pos": {"type": "string", "enum": ["start", "end", "center"]}},
}
_FILLET = (
    {"radius": _NUMBER},
    {
        "vertex": dict(_POINT_REF, properties={"geometry": _GEO, "pos": _END}),
        "geo1": _GEO,
        "at1": _XY,
        "geo2": _GEO,
        "at2": _XY,
        "trim": _BOOL,
    },
)
_COPY = {"geometry": _INDEXES, "vector": _XY}
_CENTER = {"type": ["array", "object"], "description": "[x, y], or a point of the sketch {geometry, pos}."}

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
    # Wave 1 T10: the Sketcher editing tools.
    "trim": ({"geometry": _GEO, "at": _XY}, {}),
    "extend": ({"geometry": _GEO}, {"end": _END, "length": _NUMBER, "to": _XY}),
    "split": ({"geometry": _GEO, "at": _XY}, {}),
    "fillet": _FILLET,
    "chamfer": _FILLET,
    "offset": ({"geometry": _INDEXES, "distance": _NUMBER}, {"join": {"type": "string", "enum": ["arc", "intersection"]}}),
    "symmetric": ({"geometry": _INDEXES, "about": {"type": ["integer", "string", "object"]}}, {"keep_original": _BOOL}),
    "copy": (_COPY, {"clone": _BOOL}),
    "move": (_COPY, {}),
    "array": (
        dict(_COPY, cols={"type": "integer", "minimum": 1}, rows={"type": "integer", "minimum": 1}),
        {"clone": _BOOL, "constrain": _BOOL, "equal_spacing": _BOOL},
    ),
    "external": ({"object": {"type": "string"}, "sub": {"type": "string"}}, {"defining": _BOOL, "intersection": _BOOL}),
    "carbon_copy": ({"sketch": {"type": "string"}}, {"construction": _BOOL}),
    "join": ({"geo1": _GEO, "pos1": _END, "geo2": _GEO, "pos2": _END}, {}),
    # Wave 1 T10b: Sketcher_Rotate and Sketcher_Scale, which have no Python API in 26.3.
    "rotate": ({"geometry": _INDEXES, "center": _CENTER, "angle": _NUMBER}, {"copies": {"type": "integer", "minimum": 0}}),
    "scale": ({"geometry": _INDEXES, "center": _CENTER, "factor": _NUMBER}, {}),
}
# Operations whose result reports the geometry they add, remove and renumber.
TOOL_OPERATIONS = (
    "trim", "extend", "split", "fillet", "chamfer", "offset", "symmetric", "copy", "move", "array", "carbon_copy", "join",
    "rotate", "scale",
)
_AXES = {"H_Axis": (-1, 0), "V_Axis": (-2, 0), "origin": (-1, 1)}
_OCC_JOINS = {"arc": 0, "intersection": 2}  # GeomAbs_JoinType, as the GUI offset passes it
_CONFUSION = 1e-7  # Precision::Confusion, the GUI tools' tolerance
ARRAY_LIMIT = 1000  # geometries an array or rotate may add (cols x rows x geometry); far more can hang FreeCAD
_UNDEF = -2000  # Sketcher::GeoEnum::GeoUndef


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


def _positions(curve):
    """The point positions of a sketch curve: a Point has only start; a curve its start, end and center if it has them."""
    if isinstance(curve, Part.Point):
        return ["start"]
    return [pos for pos, attr in (("start", "StartPoint"), ("end", "EndPoint"), ("center", "Center")) if hasattr(curve, attr)]


def _external_refs(item, externals, path):
    """``item`` with its external geometry indexes (-3 and below) as -1 for build_constraints' checks, and the
    (constraint attribute, index) pairs to put back. Positions and radius/diameter are checked against the real
    external curve, which build_constraints cannot see. ``externals`` is sketch.ExternalGeo (the axes first)."""
    item, linked = dict(item), []
    for field, attr in _GEO_ATTRS.items():
        value = item.get(field)
        if isinstance(value, int) and value < -2:
            if item["type"] == "lock":
                raise _invalid("%s.%s" % (path, field), "lock takes no external geometry")
            if value < -len(externals):
                raise _invalid(
                    "%s.%s" % (path, field),
                    "external geometry index %d out of range (the sketch has %d external geometries, from -3)"
                    % (value, len(externals) - 2),
                )
            curve, pos_field = externals[-value - 1], "pos" + field[3:]
            pos = item.get(pos_field, "edge")
            if pos != "edge" and pos not in _positions(curve):
                raise _invalid(
                    "%s.%s" % (path, pos_field),
                    "external geometry %d is a %s; its points are: %s"
                    % (value, type(curve).__name__, ", ".join(_positions(curve))),
                )
            if item["type"] in ("radius", "diameter") and not hasattr(curve, "Radius"):
                raise _invalid(
                    "%s.%s" % (path, field),
                    "external geometry %d is a %s; %s needs a circle or arc" % (value, type(curve).__name__, item["type"]),
                )
            item[field] = -1
            linked.append((attr, value))
    return item, linked


def _add_constraints(sketch, op, path, sources):
    built = []
    for index, item in enumerate(op["constraints"]):
        item_path = "%s.constraints[%d]" % (path, index)
        if item["type"] in EXTRA_FORMS:
            constraints = _extra_constraint(item, sketch.GeometryCount, item_path)
        else:
            item, linked = _external_refs(item, sketch.ExternalGeo, item_path)
            try:
                constraints = [c for c, _ in build_constraints([item], sketch.Geometry)]
            except ToolError as error:
                raise _moved(error, "params.constraints[0]", item_path) from None
            for constraint in constraints:
                for attr, value in linked:
                    # geo1, geo2 and geo3 are the constraint's First, Second and Third; the slot holds the stand-in -1.
                    if getattr(constraint, attr) != -1:
                        raise ToolError(
                            EXECUTION_ERROR,
                            "%s: internal error: external geometry %d has no slot in the %s constraint"
                            % (item_path, value, constraint.Type),
                            {"path": item_path},
                        )
                    setattr(constraint, attr, value)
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


def _selection(sketch, op, path):
    """The geometry indexes ``op`` works on: at least one (FreeCAD adds stray geometry for an empty copy or array)."""
    if not op["geometry"]:
        raise _invalid(path + ".geometry", "give at least one geometry index")
    return _indexes(op["geometry"], sketch.GeometryCount, path + ".geometry")


def _index(sketch, index, path):
    if index >= sketch.GeometryCount:
        raise _invalid(path, "geometry index %d out of range (0..%d)" % (index, sketch.GeometryCount - 1))
    return index


def _freecad(path, action, call, *args):
    """``call(*args)``. FreeCAD's own refusals (ValueError, and Base.FreeCADError and Part.OCCError, which are
    RuntimeErrors) become INVALID_PARAMS at ``path``. A TypeError or AttributeError means this tool called FreeCAD
    wrongly: an internal execution_error naming the exception type."""
    try:
        return call(*args)
    except (RuntimeError, ValueError) as error:
        raise _invalid(path, "FreeCAD cannot %s: %s" % (action, error)) from None
    except (TypeError, AttributeError) as error:
        kind = type(error).__name__
        raise ToolError(
            EXECUTION_ERROR,
            "%s: internal error while asking FreeCAD to %s: %s: %s" % (path, action, kind, error),
            {"path": path, "exception": kind},
        ) from error


def _trim(sketch, op, path, sources):
    geo = _index(sketch, op["geometry"], path + ".geometry")
    _freecad(path, "trim geometry %d at %s" % (geo, op["at"]), sketch.trim, geo, _xy(op["at"], path + ".at"))
    return {}


def _split(sketch, op, path, sources):
    geo = _index(sketch, op["geometry"], path + ".geometry")
    _freecad(path, "split geometry %d at %s" % (geo, op["at"]), sketch.split, geo, _xy(op["at"], path + ".at"))
    return {}


def _extend(sketch, op, path, sources):
    """SketchObject.extend takes mm for a line and radians for an arc, from the end the GUI picks."""
    geo = _index(sketch, op["geometry"], path + ".geometry")
    curve = sketch.Geometry[geo]
    if not isinstance(curve, (Part.LineSegment, Part.ArcOfCircle)):
        raise _invalid(
            path + ".geometry", "geometry %d is a %s; extend works on lines and circular arcs" % (geo, type(curve).__name__)
        )
    if ("length" in op) == ("to" in op):
        raise _invalid(path, "give exactly one of length or to")
    end = op.get("end", "end")
    if "to" in op:
        point = _xy(op["to"], path + ".to")
        if "end" not in op:  # the nearer end, as the GUI does
            end = "start" if (point - curve.StartPoint).Length < (point - curve.EndPoint).Length else "end"
    if isinstance(curve, Part.LineSegment):
        increment = op.get("length")
        if "to" in op:
            direction = curve.EndPoint - curve.StartPoint
            along = (point - curve.StartPoint).dot(direction) / direction.Length
            increment = along - direction.Length if end == "end" else -along
    else:
        start, stop = (math.atan2(p.y - curve.Location.y, p.x - curve.Location.x) for p in (curve.StartPoint, curve.EndPoint))
        if "to" in op:
            angle = math.atan2(point.y - curve.Location.y, point.x - curve.Location.x)
            # The angles wrap modulo a turn, so a point inside the arc would extend it by almost a full turn.
            if (angle - start) % (2 * math.pi) <= (stop - start) % (2 * math.pi) + _CONFUSION:
                raise _invalid(
                    path + ".to",
                    "the point is inside the arc (from %g to %g degrees); give a point beyond the end to extend, or "
                    "a negative length to shorten the arc" % (round(math.degrees(start), 6), round(math.degrees(stop), 6)),
                )
            increment = ((angle - stop) if end == "end" else (start - angle)) % (2 * math.pi)
        else:
            increment = op["length"] / curve.Radius
    _freecad(path, "extend geometry %d" % geo, sketch.extend, geo, increment, POSITIONS[end])
    return {}


def _fillet(sketch, op, path, sources, chamfer=False):
    if op["radius"] <= 0:
        raise _invalid(path + ".radius", "must be > 0")
    pair = [f for f in ("geo1", "at1", "geo2", "at2") if f in op]
    if ("vertex" in op) == bool(pair) or len(pair) not in (0, 4):
        raise _invalid(path, "give vertex, or geo1, at1, geo2 and at2")
    if "vertex" in op:
        args = (_index(sketch, op["vertex"]["geometry"], path + ".vertex.geometry"), POSITIONS[op["vertex"]["pos"]])
    else:
        args = tuple(_index(sketch, op[g], "%s.%s" % (path, g)) for g in ("geo1", "geo2"))
        args += tuple(_xy(op[a], "%s.%s" % (path, a)) for a in ("at1", "at2"))
    action = "chamfer" if chamfer else "fillet"
    _freecad(path, action, sketch.fillet, *args, float(op["radius"]), op.get("trim", True), False, chamfer)
    return {}


def _chamfer(sketch, op, path, sources):
    return _fillet(sketch, op, path, sources, chamfer=True)


def _sketch_curve(edge, path):
    """A sketch line, circle or arc (normal +Z) of an offset edge, as the GUI offset converts it."""
    curve = edge.Curve
    if isinstance(curve, Part.Line):
        return Part.LineSegment(edge.Vertexes[0].Point, edge.Vertexes[-1].Point)
    if isinstance(curve, Part.Circle):
        if edge.isClosed():
            return Part.Circle(curve.Location, App.Vector(0, 0, 1), curve.Radius)
        first, last = edge.FirstParameter, edge.LastParameter
        points = [edge.valueAt(first), edge.valueAt((first + last) / 2), edge.valueAt(last)]
        arc = Part.ArcOfCircle(*points)
        return arc if arc.Axis.z > 0 else Part.ArcOfCircle(*reversed(points))
    raise _invalid(path, "the offset gives a %s; offset works on lines, circles and arcs" % type(curve).__name__)


def _tangent_at(curve, pos):
    """The direction, up to sign, of a line or arc at its end ``pos`` (1 start, 2 end)."""
    if isinstance(curve, Part.ArcOfCircle):
        radial = (curve.StartPoint if pos == 1 else curve.EndPoint) - curve.Location
        return App.Vector(-radial.y, radial.x, 0)
    return curve.StartPoint - curve.EndPoint


def _offset(sketch, op, path, sources):
    """Sketcher_Offset has no Python API: offset the chains like the GUI (one OCC offset of all wires, closed wires
    counter-clockwise), add the result, and join touching ends with Coincident, or Tangent at an arc."""
    indexes = _indexes(op["geometry"], sketch.GeometryCount, path + ".geometry")
    if op["distance"] == 0:
        raise _invalid(path + ".distance", "must not be 0")
    geometry = [sketch.Geometry[i] for i in indexes]
    for index, curve in zip(indexes, geometry):
        if isinstance(curve, Part.Point):
            raise _invalid(path + ".geometry", "geometry %d is a Point; offset works on curves, not points" % index)
    wires = []
    for group in _freecad(path, "chain the curves", Part.sortEdges, [g.toShape() for g in geometry]):
        wire = _freecad(path, "make a wire of the curves", Part.Wire, group)
        if wire.isClosed() and _freecad(path, "make a face of a closed chain", Part.Face, wire).normalAt(0, 0).z < 0:
            wire.reverse()
        wires.append(wire)
    if all(len(w.Edges) == 1 and isinstance(w.Edges[0].Curve, Part.Line) for w in wires):
        raise _invalid(
            path + ".geometry",
            "offset needs connected curves or a circle or arc; FreeCAD 26.3 cannot offset lone lines from Python, "
            "so copy a line instead",
        )
    join = _OCC_JOINS[op.get("join", "arc")]
    shape = _freecad(path, "offset", Part.Compound(wires).makeOffset2D, float(op["distance"]), join, False, False, True)
    curves = [_sketch_curve(edge, path) for edge in shape.Edges]
    first = sketch.GeometryCount
    _freecad(path, "add the offset curves", sketch.addGeometry, curves, False)
    # Only lines and arcs have ends to join; a full circle has none.
    ended = [(first + k, c) for k, c in enumerate(curves) if hasattr(c, "StartPoint")]
    joints = []
    for k, (one, a_curve) in enumerate(ended):
        for other, b_curve in ended[k + 1 :]:
            a_ends, b_ends = (a_curve.StartPoint, a_curve.EndPoint), (b_curve.StartPoint, b_curve.EndPoint)
            ends = [(p, q) for p in (1, 2) for q in (1, 2) if (a_ends[p - 1] - b_ends[q - 1]).Length < _CONFUSION]
            if not ends:
                continue
            p, q = ends[0]
            arc = any(isinstance(c, Part.ArcOfCircle) for c in (a_curve, b_curve))
            a, b = _tangent_at(a_curve, p), _tangent_at(b_curve, q)
            tangent = arc and a.cross(b).Length < _CONFUSION * a.Length * b.Length
            joints.append(Sketcher.Constraint("Tangent" if tangent else "Coincident", one, p, other, q))
    if joints:
        _freecad(path, "join the offset curves", sketch.addConstraint, joints)
    return {}


def _symmetric(sketch, op, path, sources):
    indexes = _indexes(op["geometry"], sketch.GeometryCount, path + ".geometry")
    about, about_path = op["about"], path + ".about"
    if isinstance(about, str):
        if about not in _AXES:
            raise _invalid(about_path, "must be a line index, a point {geometry, pos}, or one of %s" % ", ".join(_AXES))
        reference = _AXES[about]
    elif isinstance(about, dict):
        reference = _point_ref(sketch, about, about_path)
    else:
        if about < 0:
            raise _invalid(about_path, "for the sketch axes give H_Axis, V_Axis or origin")
        geo = _index(sketch, about, about_path)
        if geo in indexes or not isinstance(sketch.Geometry[geo], Part.LineSegment):
            what = "one of the geometry to mirror" if geo in indexes else "a %s" % type(sketch.Geometry[geo]).__name__
            raise _invalid(
                about_path,
                "geometry %d is %s; mirror about another line, a point {geometry, pos}, or H_Axis, V_Axis, origin"
                % (geo, what),
            )
        reference = (geo, 0)
    _freecad(path, "mirror", sketch.addSymmetric, indexes, *reference)
    if not op.get("keep_original", True):
        sketch.delGeometries(sorted(indexes))
    return {}


def _point_ref(sketch, ref, path):
    """(geometry, Sketcher position) of a point {geometry, pos} that the geometry has."""
    errors = schema.validate(_POINT_REF, ref, path)
    if errors:
        raise ToolError(INVALID_PARAMS, "; ".join(e["message"] for e in errors), {"errors": errors})
    geo = _index(sketch, ref["geometry"], path + ".geometry")
    curve = sketch.Geometry[geo]
    # getPoint returns (0, 0, 0) for a position the curve lacks, and mirroring about a Point's end crashes FreeCAD.
    if ref["pos"] not in _positions(curve):
        raise _invalid(
            path + ".pos", "geometry %d is a %s; its points are: %s" % (geo, type(curve).__name__, ", ".join(_positions(curve)))
        )
    return geo, POSITIONS[ref["pos"]]


def _center(sketch, center, path):
    """The point [x, y] or {geometry, pos} as a vector."""
    if isinstance(center, dict):
        return sketch.getPoint(*_point_ref(sketch, center, path))
    errors = schema.validate(_XY, center, path)
    if errors:
        raise ToolError(INVALID_PARAMS, "; ".join(e["message"] for e in errors), {"errors": errors})
    return _xy(center, path)


_CONICS = (Part.Ellipse, Part.ArcOfEllipse, Part.ArcOfHyperbola, Part.ArcOfParabola, Part.BSplineCurve)


def _with_internal(sketch, indexes):
    """``indexes`` plus the internal geometry (axes, foci, poles, knots) of its conics and B-splines, appended as the
    GUI's getListOfSelectedGeoIds(forceInternalSelection) does."""
    indexes = list(indexes)
    constraints = sketch.Constraints
    for geo in list(indexes):
        if isinstance(sketch.Geometry[geo], _CONICS):
            for c in constraints:
                if c.Type == "InternalAlignment" and c.Second == geo and c.First not in indexes:
                    indexes.append(c.First)
    return indexes


_SAME_SECOND_THIRD = ("Symmetric", "Tangent", "Perpendicular", "Angle")
_SAME_SECOND = ("Coincident", "Tangent", "Symmetric", "Perpendicular", "Parallel", "Equal", "Angle", "PointOnObject")


def _rotate(sketch, op, path, sources):
    """DrawSketchHandlerRotate: copy i of the geometry turns by angle * i / copies about the center; copies 0 turns
    the geometry itself (one copy, then the original is deleted). The constraints within the geometry are copied
    with each copy; horizontal, vertical, DistanceX/Y and ties to the sketch axes, external or other geometry are
    dropped, as the GUI does."""
    selected = _selection(sketch, op, path)
    copies = op.get("copies", 0)
    if copies > ARRAY_LIMIT:
        raise _invalid(
            path + ".copies", "at most %d copies; make fewer, or pad the sketch and use partdesign.polar_pattern" % ARRAY_LIMIT
        )
    indexes = _with_internal(sketch, selected)
    center = _center(sketch, op["center"], path + ".center")
    angle = math.radians(op["angle"])
    if math.fmod(abs(angle), 2 * math.pi) < _CONFUSION:
        raise _invalid(path + ".angle", "must not be a multiple of 360, which leaves the geometry where it is")
    make = copies or 1
    if make * len(indexes) > ARRAY_LIMIT:
        raise _invalid(
            path + ".copies",
            "%d copies of %d geometries (with their internal geometry) is %d, more than %d; make fewer copies, or pad "
            "the sketch and use partdesign.polar_pattern" % (make, len(indexes), make * len(indexes), ARRAY_LIMIT),
        )
    geometry, first, size = sketch.Geometry, sketch.GeometryCount, len(indexes)
    added = []
    for i in range(1, make + 1):
        turn = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), math.degrees(angle * i / make)), center)
        for geo in indexes:
            curve = geometry[geo].copy()
            curve.transform(turn.toMatrix())
            added.append(curve)

    def slot(geo):
        return _UNDEF if geo == _UNDEF else (indexes.index(geo) if geo in indexes else -1)

    constraints = []
    for c in sketch.Constraints:
        slots = (slot(c.First), slot(c.Second), slot(c.Third))
        if slots[0] < 0 or -1 in slots[1:]:
            continue  # on other geometry, or tied to the sketch axes, external or unselected geometry
        if c.Type in _SAME_SECOND_THIRD and min(slots) >= 0:
            pass
        elif c.Type in _SAME_SECOND + ("InternalAlignment",) and slots[1] >= 0 and slots[2] == _UNDEF:
            pass
        elif c.Type not in ("Radius", "Diameter", "Weight", "Block", "Distance"):
            continue  # DistanceX/Y (the GUI notes they flip or crash), Horizontal, Vertical, and the rest
        c.Name = ""  # the GUI re-creates constraints without their names
        content = c.dumpContent()
        for i in range(make):
            new = Sketcher.Constraint()
            new.restoreContent(content)
            for attr, at in zip(("First", "Second", "Third"), slots):
                if at >= 0:
                    setattr(new, attr, first + at + size * i)
            constraints.append(new)
    _freecad(path, "add the rotated geometry", sketch.addGeometry, added, False)
    if constraints:
        _freecad(path, "add the constraints of the rotated geometry", sketch.addConstraint, constraints)
    if copies == 0:
        _freecad(path, "delete the original geometry", sketch.delGeometries, indexes)
    return {}


def _scaled_dimension(c, factor, path):
    """A copy of the dimension ``c`` with its value times ``factor``, in PythonConverter's constructor forms."""
    full = [c.First, c.FirstPos, c.Second, c.SecondPos]
    if c.Type == "Distance":
        if c.Second == _UNDEF:
            geo_args = [c.First]
        elif c.FirstPos == 0:
            geo_args = [c.First, c.Second]
        elif c.SecondPos == 0:
            geo_args = [c.First, c.FirstPos, c.Second]
        else:
            geo_args = full
    elif c.Type in ("DistanceX", "DistanceY"):
        if c.FirstPos == 0 and c.Second == _UNDEF:
            geo_args = [c.First]
        elif c.SecondPos == 0:
            geo_args = [c.First, c.FirstPos]
        else:
            geo_args = full
    else:  # Radius, Diameter
        geo_args = [c.First]
    flags = [] if c.IsActive and c.Driving else [c.IsActive, c.Driving]
    return _freecad(path, "scale the %s dimension" % c.Type, Sketcher.Constraint, c.Type, *geo_args, c.Value * factor, *flags)


def _scale(sketch, op, path, sources):
    """DrawSketchHandlerScale: the geometry scaled about the center replaces the original and keeps its geometry ids;
    the constraints within it are kept, with lengths and radii times the factor. Constraints to the sketch axes,
    to external geometry or to other geometry are dropped, as the GUI does."""
    factor = op["factor"]
    if not (factor > _CONFUSION and math.isfinite(factor)):
        raise _invalid(path + ".factor", "must be a positive number (got %g)" % factor)
    indexes = _with_internal(sketch, _selection(sketch, op, path))
    center = _center(sketch, op["center"], path + ".center")
    scaled = []
    for geo in indexes:
        curve = sketch.Geometry[geo].copy()
        curve.scale(center, factor)
        scaled.append(curve)
    ids = [sketch.getGeometryId(geo) for geo in indexes]
    first = sketch.GeometryCount - len(indexes)  # after the originals are deleted

    def moved(geo):
        return first + indexes.index(geo) if geo in indexes else _UNDEF

    constraints = []
    for c in sketch.Constraints:
        geos = (c.First, c.Second, c.Third)
        if c.First == _UNDEF or any(g in (-1, -2) or (g != _UNDEF and g <= -3) for g in geos):
            continue
        one, two, three = (moved(g) for g in geos)
        if one == _UNDEF:
            continue
        if c.Type in _SAME_SECOND_THIRD and _UNDEF not in (two, three):
            c.Second, c.Third = two, three
        elif c.Type in _SAME_SECOND + ("InternalAlignment",) and two != _UNDEF and three == _UNDEF:
            c.Second = two
        elif c.Type == "Angle" and c.Second == _UNDEF and c.Third == _UNDEF:  # a line's own angle, not one to other geometry
            pass
        elif c.Type in ("Radius", "Diameter") or (
            c.Type in ("Distance", "DistanceX", "DistanceY") and (two != _UNDEF or c.Second == _UNDEF)
        ):
            c.First, c.Second = one, two
            c = _scaled_dimension(c, factor, path)
        elif c.Type in ("Block", "Weight"):
            pass
        elif c.Type in ("Horizontal", "Vertical") and (c.Second == _UNDEF or two != _UNDEF):
            c.Second = two
        else:
            continue
        c.First, c.Name = one, ""
        constraints.append(c)
    _freecad(path, "delete the original geometry", sketch.delGeometries, indexes, True)
    _freecad(path, "add the scaled geometry", sketch.addGeometry, scaled, False)
    _freecad(path, "keep the geometry ids", sketch.setGeometryIds, [(first + k, gid) for k, gid in enumerate(ids)])
    if constraints:
        _freecad(path, "add the constraints of the scaled geometry", sketch.addConstraint, constraints)
    return {}


def _copy(sketch, op, path, sources):
    indexes = _selection(sketch, op, path)
    _freecad(path, "copy", sketch.addCopy, indexes, _xy(op["vector"], path + ".vector"), op.get("clone", False))
    return {}


def _move(sketch, op, path, sources):
    indexes = _selection(sketch, op, path)
    _freecad(path, "move", sketch.addMove, indexes, _xy(op["vector"], path + ".vector"))
    return {}


def _array(sketch, op, path, sources):
    indexes = _selection(sketch, op, path)
    if op["cols"] * op["rows"] < 2:
        raise _invalid(path, "cols x rows must be at least 2, got %d x %d" % (op["cols"], op["rows"]))
    total = op["cols"] * op["rows"] * len(indexes)
    if total > ARRAY_LIMIT:
        raise _invalid(
            path,
            "the array would hold %d geometries (%d cols x %d rows x %d), more than %d; make a smaller array, or pad "
            "the sketch and use partdesign.linear_pattern" % (total, op["cols"], op["rows"], len(indexes), ARRAY_LIMIT),
        )
    vector = _xy(op["vector"], path + ".vector")
    # As Sketcher_RectangularArray: its Python "rows" argument is the count along the vector; rows are 0.5 x apart.
    spacing = 1.0 if op.get("equal_spacing", True) else 0.5
    args = (indexes, vector, op.get("clone", False), op["cols"], op["rows"], op.get("constrain", False), spacing)
    _freecad(path, "make the array", sketch.addRectangularArray, *args)
    return {}


def _external(sketch, op, path, sources):
    obj = refs.find_object(sketch.Document, op["object"], path + ".object")
    try:
        obj.Shape.getElement(op["sub"])
    except Exception:  # noqa: BLE001 - no shape, or no such element
        raise _invalid(path + ".sub", "%s has no %s" % (obj.Name, op["sub"])) from None
    before = len(sketch.ExternalGeo)
    args = (obj.Name, op["sub"], op.get("defining", False), op.get("intersection", False))
    _freecad(path, "use %s.%s as external geometry" % (obj.Name, op["sub"]), sketch.addExternal, *args)
    if len(sketch.ExternalGeo) == before:
        raise _invalid(path, "FreeCAD projects nothing of %s.%s onto the sketch" % (obj.Name, op["sub"]))
    return {"external": [-(k + 1) for k in range(before, len(sketch.ExternalGeo))]}


def _carbon_copy(sketch, op, path, sources):
    source = refs.find_object(sketch.Document, op["sketch"], path + ".sketch", refs.SKETCH, "sketch")
    try:
        sketch.carbonCopy(source.Name, op.get("construction", False))
    except Exception as error:  # noqa: BLE001
        raise _invalid(
            path + ".sketch", "FreeCAD does not allow a carbon copy of %s into %s: %s" % (source.Name, sketch.Name, error)
        ) from None
    return {}


def _join(sketch, op, path, sources):
    geo1, geo2 = (_index(sketch, op[g], "%s.%s" % (path, g)) for g in ("geo1", "geo2"))
    if geo1 == geo2:
        raise _invalid(path + ".geo2", "join needs two different curves; geo1 and geo2 are both %d" % geo1)
    ends = {(geo1, POSITIONS[op["pos1"]]), (geo2, POSITIONS[op["pos2"]])}
    # Like Sketcher_JoinCurves: a tangent constraint at the joined ends asks for a smooth (C1) join.
    tangent = any(c.Type == "Tangent" and {(c.First, c.FirstPos), (c.Second, c.SecondPos)} == ends for c in sketch.Constraints)
    args = (geo1, POSITIONS[op["pos1"]], geo2, POSITIONS[op["pos2"]], 1 if tangent else 0)
    _freecad(path, "join", sketch.join, *args)
    return {}


def _ids(sketch):
    return [sketch.getGeometryId(i) for i in range(sketch.GeometryCount)]


def _changes(before, after):
    """New, removed and renumbered geometry indexes, from FreeCAD's persistent geometry ids."""
    old, kept = {gid: i for i, gid in enumerate(before)}, set(after)
    return {
        "geometry": [i for i, gid in enumerate(after) if gid not in old],
        "removed_geometry": [i for i, gid in enumerate(before) if gid not in kept],
        "renumbered": [[old[gid], i] for i, gid in enumerate(after) if gid in old and old[gid] != i],
    }


def _signatures(sketch):
    ids = _ids(sketch)

    def geo(index):
        return ids[index] if 0 <= index < len(ids) else index

    return [
        (c.Type, geo(c.First), c.FirstPos, geo(c.Second), c.SecondPos, geo(c.Third), c.ThirdPos, c.Value)
        for c in sketch.Constraints
    ]


def _resource(sources, before, after, source):
    """Sources of the constraints after an operation: a constraint it kept keeps its source; new ones get ``source``."""
    unused = list(range(len(before)))
    new = []
    for signature in after:
        match = next((k for k in unused if before[k] == signature), None)
        if match is None:
            new.append(source)
        else:
            unused.remove(match)
            new.append(sources[match])
    sources[:] = new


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
    "trim": _trim,
    "extend": _extend,
    "split": _split,
    "fillet": _fillet,
    "chamfer": _chamfer,
    "offset": _offset,
    "symmetric": _symmetric,
    "copy": _copy,
    "move": _move,
    "array": _array,
    "external": _external,
    "carbon_copy": _carbon_copy,
    "join": _join,
    "rotate": _rotate,
    "scale": _scale,
}


def _check_solver(sketch, sources, path="params.operations", state="after the operations the sketch has"):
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
        "%s: %s %s; nothing was changed. Delete or change one of them, or make a dimension a reference with "
        "set_driving false" % (path, state, described),
        dict(named, path=path),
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
        tool = op["op"] in TOOL_OPERATIONS
        if tool:
            ids, signatures = _ids(sketch), _signatures(sketch)
        result.update(_APPLY[op["op"]](sketch, op, path, sources))
        if tool:
            _resource(sources, signatures, _signatures(sketch), "%s (%s)" % (path, op["op"]))
            result.update(_changes(ids, _ids(sketch)))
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
                        "type": ["array", "integer"],
                        "description": "add_geometry: items as in sketch.create; delete_geometry, set_construction, "
                        "offset, symmetric, copy, move, array, rotate, scale: geometry indexes (copy, move, array, "
                        "rotate and scale need at least one); trim, extend, split: one index.",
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

_ITEM = INPUT["properties"]["operations"]["items"]["properties"]
for _required, _optional in OPERATIONS.values():
    for _field, _field_schema in list(_required.items()) + list(_optional.items()):
        _ITEM.setdefault(_field, _field_schema)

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
    "as in sketch.create (offset defaults to 0). The Sketcher tools, each as its GUI command does it (positions "
    "are start or end; points [x, y] pick the part of a curve): trim {geometry, at}: remove the part of the curve at "
    "the point, up to its intersections; split {geometry, at}; extend {geometry, length | to [x, y], end} a line or "
    "arc by length mm along it (negative shortens) or up to the point, from end (default: the end nearer to `to`, "
    "else end; on an arc `to` must lie outside the arc); fillet and chamfer {vertex {geometry, pos} | geo1, at1, geo2, at2, radius, trim (default true)}: a "
    "chamfer cuts where a fillet of that radius would touch and keeps that arc as construction; offset {geometry: "
    "indexes, distance (> 0 outward of closed shapes), join arc (default) | intersection}: new curves joined by "
    "coincident or tangent constraints (lines, circles and arcs; not a lone line); symmetric {geometry, about: a line "
    "index | point {geometry, pos: a point the geometry has (a point: start; a circle: center)} | H_Axis | V_Axis | "
    "origin, keep_original (default true)}; copy {geometry, vector "
    "[dx, dy], clone: the copies' dimensions become equal constraints to the original}; move {geometry, vector}; "
    "array {geometry, vector, cols (along the vector), rows (to its right), clone, constrain (the GUI's constrain "
    "separation), equal_spacing (default true; false: rows half as far apart); at most %d geometries, cols x rows x "
    "geometry}; copy and array also add "
    "construction lines dimensioned to hold the displacement; external "
    "{object, sub (edge, vertex or face), defining (default false: construction), intersection (default false: "
    "projection)}: external geometry is -3, -4, ... in constraints; carbon_copy {sketch, construction}: copy another "
    "sketch's geometry and constraints; join {geo1, pos1, geo2, pos2}: one B-spline (smooth if a tangent constraint "
    "joins the ends); rotate {geometry, center [x, y] | {geometry, pos}, angle (degrees, counter-clockwise, not a "
    "multiple of 360), copies (default 0: turn the geometry itself; n: n copies, copy i turned by angle x i / n, so "
    "angle 270 with copies 3 makes a 4-fold pattern with the original)}: each copy keeps the constraints within the "
    "geometry, except horizontal, vertical and DistanceX/Y; at most %d geometries, copies x geometry; scale "
    "{geometry, center, factor > 0}: the geometry is scaled in place and keeps its constraints, lengths and radii "
    "times the factor; constraints to the sketch axes, external or other geometry are dropped. Rotate and scale "
    "take the internal geometry (shown B-spline poles, ellipse axes) along. Merging sketches is sketch.merge. The "
    "result has geometry_count, constraint_count, a result "
    "per operation (new geometry and constraint indexes with their maps, removed constraints, axes after reattach, "
    "new external indexes; the tools report geometry (new indexes), removed_geometry (indexes before) and "
    "renumbered [[before, after]]) and "
    'the solver state (dof, conflicting, redundant, partially_redundant, malformed). Example: {"sketch": "Sketch", '
    '"operations": [{"op": "rename_constraint", "constraint": 10, "name": "width"}, {"op": "set_value", '
    '"constraint": "width", "value": 30}, {"op": "add_geometry", "geometry": [{"type": "circle", "center": [10, 5], '
    '"radius": 2}]}, {"op": "add_constraints", "constraints": [{"type": "diameter", "geo1": 4, "value": 4}]}]}'
) % (ARRAY_LIMIT, ARRAY_LIMIT)


def _body(obj):
    """The PartDesign Body holding ``obj``, or None (Part::BodyBase::findBodyOf)."""
    parent = obj.getParentGeoFeatureGroup()
    return parent if parent is not None and parent.isDerivedFrom(refs.BODY) else None


def _externals(source, merged):
    """Import the external geometry of ``source`` into ``merged`` as Sketcher_MergeSketches does: references outside
    the merged sketch's document and body are left out, references it already has are reused, and each keeps its
    defining and intersection flags. Returns the map of the source's external indexes (-3, -4, ...) to the merged
    sketch's."""
    have = {(obj, sub) for obj, subs in merged.ExternalGeometry for sub in subs}
    defining = set()  # (object, sub) of the defining references; a curve's Ref is "Object.<mapped element name>"
    for curve in source.ExternalGeo[2:]:
        extension = curve.getExtensionOfType("Sketcher::ExternalGeometryExtension")
        name, _, element = extension.Ref.partition(".")
        obj = source.Document.getObject(name)
        if extension.testFlag("Defining") and obj is not None:
            defining.add((obj, obj.Shape.getElementName(element)))
    links = [(obj, sub) for obj, subs in source.ExternalGeometry for sub in subs]
    for (obj, sub), kind in zip(links, source.ExternalTypes):  # ExternalTypes: 0 projection, 1 intersection
        if obj.Document != merged.Document or _body(obj) != _body(merged) or (obj, sub) in have:
            continue
        try:
            merged.addExternal(obj.Name, sub, (obj, sub) in defining, kind == 1)
        except (RuntimeError, ValueError):
            continue  # the GUI skips a reference addExternal refuses
        have.add((obj, sub))

    def by_ref(sketch):
        found = {}
        for k, curve in enumerate(sketch.ExternalGeo[2:]):
            ref = curve.getExtensionOfType("Sketcher::ExternalGeometryExtension").Ref
            found.setdefault(ref, []).append(-3 - k)
        return found

    targets = by_ref(merged)
    mapping = {}
    for ref, indexes in by_ref(source).items():
        mapping.update(zip(indexes, targets.get(ref, [])))
    return mapping


def merge(params):
    """Sketcher_MergeSketches: a new sketch with the geometry and constraints of the given sketches."""
    doc = refs.find_document(params.get("document"))
    names = params["sketches"]
    if len(names) < 2:
        raise _invalid("params.sketches", "give at least 2 sketches to merge")
    sketches = []
    for k, name in enumerate(names):
        path = "params.sketches[%d]" % k
        sketch = refs.find_object(doc, name, path, refs.SKETCH, "sketch")
        if sketch in sketches:
            raise _invalid(path, "%s is given twice" % sketch.Name)
        sketches.append(sketch)
    first = sketches[0]
    # Global placements, so sketches in different bodies (or a body and the document) compare where they really are.
    placements = [s.getGlobalPlacement() for s in sketches]
    rotation, base = placements[0].Rotation, placements[0].Base
    normal = rotation.multVec(App.Vector(0, 0, 1))
    for k, placement in enumerate(placements[1:], 1):
        # The GUI copies each sketch's own coordinates into the first one's plane, so a sketch on another plane, or
        # turned or shifted within it, would land somewhere else. Only the same axes, offset along the normal, keep it.
        sketch = sketches[k]
        shift = placement.Base - base
        in_plane = shift - normal * shift.dot(normal)
        if (rotation.inverted() * placement.Rotation).Angle > _CONFUSION or in_plane.Length > _CONFUSION:
            raise _invalid(
                "params.sketches[%d]" % k,
                "%s is not on the plane of %s, or on a parallel plane with the same axes; the merged sketch keeps "
                "each sketch's own coordinates, so its geometry would move. Merge sketches that share a plane"
                % (sketch.Name, first.Name),
            )
    bodies = {_body(s) for s in sketches}
    body = bodies.pop() if len(bodies) == 1 else None
    merged = body.newObject("Sketcher::SketchObject", "Sketch") if body else doc.addObject("Sketcher::SketchObject", "Sketch")
    # The placement of the first sketch (#0002434), as the GUI sets it: within the body, or global outside one. It is
    # set first, so external geometry is projected onto the merged sketch's own plane.
    merged.Placement = first.Placement if body else placements[0]
    geometry_map, constraint_map, skipped = [], [], []
    for k, sketch in enumerate(sketches):
        base_geometry = merged.GeometryCount
        if sketch.GeometryCount:
            merged.addGeometry([g.copy() for g in sketch.Geometry], False)
        geometry_map += ["params.sketches[%d] geometry %d" % (k, i) for i in range(sketch.GeometryCount)]
        external = _externals(sketch, merged)
        constraints = []
        for j, c in enumerate(sketch.Constraints):
            ok = True
            for attr in ("First", "Second", "Third"):
                geo = getattr(c, attr)
                if geo <= -3 and geo != _UNDEF:
                    ok = ok and geo in external
                    setattr(c, attr, external.get(geo, geo))
                elif geo >= 0:
                    setattr(c, attr, geo + base_geometry)
            source = "params.sketches[%d] constraint %d" % (k, j)
            if ok:
                constraints.append(c)
                constraint_map.append(source)
            else:
                skipped.append(source)  # it references external geometry that was not merged
        if constraints:
            merged.addConstraint(constraints)
    merged.recompute()
    solver = _check_solver(merged, constraint_map, "params.sketches", "the merged sketch has")
    return {
        "name": merged.Name,
        "label": merged.Label,
        "body": None if body is None else body.Name,
        "geometry_count": merged.GeometryCount,
        "constraint_count": len(merged.Constraints),
        "geometry_map": geometry_map,
        "constraint_map": constraint_map,
        "skipped_constraints": skipped,
        "solver": solver,
    }


MERGE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sketches"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sketches": {"type": "array", "items": {"type": "string"}, "description": "Sketch names or labels, 2 or more."},
    },
}

MERGE_DOC = (
    "Merge sketches into a new sketch, as Sketcher_MergeSketches does; the given sketches are left as they are. The "
    "new sketch has the geometry of each sketch in order, then its constraints with their geometry indexes shifted; "
    "it goes into the body when all the sketches are in one body, else into the document, and takes the placement of "
    "the first sketch (its global placement in the document). The sketches must share the first one's plane and axes "
    "where they really are, with their bodies' placements (a parallel plane along the normal is allowed, its geometry "
    "is moved onto the first plane), since each sketch's own coordinates are copied. External geometry from the same "
    "body is imported (reused if already there), keeping its defining and intersection flags; constraints on external "
    "geometry from "
    "elsewhere are left out and listed in skipped_constraints. The result has name, label, body, geometry_count, "
    "constraint_count, geometry_map and constraint_map (where each new index came from: \"params.sketches[k] "
    "geometry i\" or \"... constraint j\"), skipped_constraints and the solver state. A merge with conflicting or "
    'redundant constraints is rejected. Example: {"sketches": ["Sketch", "Sketch001"]}'
)


def register(registry):
    registry.register("sketch.edit", DOC, INPUT, edit, mutating=True)
    registry.register("sketch.merge", MERGE_DOC, MERGE_INPUT, merge, mutating=True)
