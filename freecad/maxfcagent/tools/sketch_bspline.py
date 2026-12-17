# SPDX-License-Identifier: LGPL-3.0-only
"""sketch.bspline: the Sketcher B-spline tools on a sketch's B-spline, in one transaction (wave 1 T11)."""

import re

import Part
import Sketcher

from .. import executor, fmt, refs, schema
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .sketch import _solver_status, _xy

MAX_DEGREE = 25  # Geom_BSplineCurve::MaxDegree
SAME = 1e-6  # mm: a shape-preserving operation keeps every sampled point within this
_SAMPLES = 41
# Constraint.Content holds what Python does not expose: 9 is BSplineControlPoint, 10 BSplineKnotPoint.
_ALIGNMENT = re.compile(r'InternalAlignmentType="(9|10)" InternalAlignmentIndex="(\d+)"')
_POLE = "9"

_POINT = {"type": "array", "items": {"type": "number"}, "description": "[x, y] in sketch coordinates, mm."}
FIELDS = {
    "to": {"type": "integer", "minimum": 1, "maximum": MAX_DEGREE, "description": "degree: the new degree."},
    "knot": {"type": "integer", "minimum": 0, "description": "knot_multiplicity: knot index, 0-based."},
    "delta": {"type": "integer", "description": "knot_multiplicity: change of the multiplicity."},
    "multiplicity": {
        "type": "integer",
        "minimum": 0,
        "description": "knot_multiplicity: the new multiplicity (0 removes the knot); insert_knot: default 1.",
    },
    "parameter": {"type": "number", "description": "insert_knot: curve parameter of the new knot."},
    "at": dict(_POINT, description="insert_knot: the knot goes at the closest point of the curve."),
    "pole": {"type": "integer", "minimum": 0, "description": "weight: pole index, 0-based."},
    "weight": {"type": "number", "description": "weight: the new pole weight, > 0."},
    "geometry": {
        "type": "array",
        "items": {"type": "integer", "minimum": 0},
        "description": "convert: indexes of lines, arcs, circles and conics to turn into B-splines.",
    },
}
# Fields of each operation: (required, optional).
OPERATIONS = {
    "degree": (("to",), ()),
    "increase_degree": ((), ()),
    "decrease_degree": ((), ()),
    "knot_multiplicity": (("knot",), ("delta", "multiplicity")),
    "insert_knot": ((), ("parameter", "at", "multiplicity")),
    "weight": (("pole", "weight"), ()),
    "show_poles": ((), ()),
    "hide_poles": ((), ()),
    "convert": (("geometry",), ()),
}


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _fields(op, path):
    required, optional = OPERATIONS[op["op"]]
    allowed = ", ".join(required + optional) or "none"
    for field in required:
        if field not in op:
            raise _invalid("%s.%s" % (path, field), "is required for %s (fields: %s)" % (op["op"], allowed))
    for field in op:
        if field != "op" and field not in required + optional:
            raise _invalid("%s.%s" % (path, field), "is not used by %s (fields: %s)" % (op["op"], allowed))


def _one_of(op, fields, path):
    given = [f for f in fields if f in op]
    if len(given) != 1:
        raise _invalid(path, "give exactly one of %s for %s" % (" or ".join(fields), op["op"]))
    return given[0]


def _freecad(path, method, *args):
    """``method(*args)``; a refusal by FreeCAD becomes INVALID_PARAMS at ``path``."""
    try:
        done = method(*args)
    except Exception as error:  # FreeCAD raises ValueError, TypeError or Base exceptions for refused input
        raise _invalid(path, "FreeCAD refused it: %s" % error) from None
    if done is False:
        raise _invalid(path, "FreeCAD could not do it")


def _samples(curve):
    first, last = curve.FirstParameter, curve.LastParameter
    return [curve.value(first + (last - first) * k / (_SAMPLES - 1)) for k in range(_SAMPLES)]


def _deviation(old, new):
    """The largest distance of sampled points of either curve from the other, mm."""
    new_shape, old_shape = new.toShape(), old.toShape()
    return max(
        max(new_shape.distToShape(Part.Vertex(p))[0] for p in _samples(old)),
        max(old_shape.distToShape(Part.Vertex(p))[0] for p in _samples(new)),
    )


def _ids(sketch):
    return [sketch.getGeometryId(i) for i in range(sketch.GeometryCount)]


def _internal(sketch, index):
    """{pole index: circle geometry} of the shown poles of B-spline ``index``, and whether anything is shown."""
    poles, shown = {}, False
    for constraint in sketch.Constraints:
        if constraint.Type == "InternalAlignment" and constraint.Second == index:
            shown = True
            kind, at = _ALIGNMENT.search(constraint.Content).groups()
            if kind == _POLE:
                poles[int(at)] = constraint.First
    return poles, shown


def _bspline(sketch, index, path):
    if not 0 <= index < sketch.GeometryCount:
        raise _invalid(path, "geometry index %d out of range (0..%d)" % (index, sketch.GeometryCount - 1))
    curve = sketch.Geometry[index]
    if not isinstance(curve, Part.BSplineCurve):
        raise _invalid(path, "geometry %d is a %s, not a B-spline" % (index, type(curve).__name__))
    return curve


def _set_degree(sketch, index, op, path, to):
    curve = sketch.Geometry[index]
    if to == curve.Degree:
        raise _invalid(path + ".to", "the B-spline is already degree %d" % to)
    if to > curve.Degree:
        _freecad(path, sketch.increaseBSplineDegree, index, to - curve.Degree)
        return index
    # FreeCAD deletes the B-spline, adds its approximation at the end and shows its poles.
    before = _ids(sketch)
    _freecad(path, sketch.decreaseBSplineDegree, index, curve.Degree - to)
    # The new B-spline may get the old id back, or a new one.
    return next(
        i
        for i, gid in enumerate(_ids(sketch))
        if (gid == before[index] or gid not in before) and isinstance(sketch.Geometry[i], Part.BSplineCurve)
    )


def _degree(sketch, index, op, path):
    return _set_degree(sketch, index, op, path, op["to"])


def _increase_degree(sketch, index, op, path):
    degree = sketch.Geometry[index].Degree
    if degree == MAX_DEGREE:
        raise _invalid(path, "the B-spline is already degree %d, the highest" % MAX_DEGREE)
    return _set_degree(sketch, index, op, path, degree + 1)


def _decrease_degree(sketch, index, op, path):
    degree = sketch.Geometry[index].Degree
    if degree == 1:
        raise _invalid(path, "the B-spline is already degree 1, the lowest")
    return _set_degree(sketch, index, op, path, degree - 1)


def _knot_multiplicity(sketch, index, op, path):
    curve = sketch.Geometry[index]
    knot = op["knot"]
    if knot >= curve.NbKnots:
        raise _invalid(path + ".knot", "knot index %d out of range (0..%d)" % (knot, curve.NbKnots - 1))
    if not curve.isPeriodic() and knot in (0, curve.NbKnots - 1):
        raise _invalid(path + ".knot", "the end knots of an open B-spline cannot change; give a knot 1..%d" % (curve.NbKnots - 2))
    field = _one_of(op, ("delta", "multiplicity"), path)
    current = curve.getMultiplicity(knot + 1)
    new = op["multiplicity"] if field == "multiplicity" else current + op["delta"]
    if new == current:
        raise _invalid("%s.%s" % (path, field), "knot %d already has multiplicity %d" % (knot, current))
    if not 0 <= new <= curve.Degree:
        raise _invalid(
            "%s.%s" % (path, field),
            "the multiplicity must end 0..%d (the degree; 0 removes the knot), got %d" % (curve.Degree, new),
        )
    _freecad(path, sketch.modifyBSplineKnotMultiplicity, index, knot + 1, new - current)
    return index


def _insert_knot(sketch, index, op, path):
    curve = sketch.Geometry[index]
    field = _one_of(op, ("parameter", "at"), path)
    if field == "at":
        parameter = curve.parameter(_xy(op["at"], path + ".at"))
    else:
        parameter = op["parameter"]
        if not curve.FirstParameter <= parameter <= curve.LastParameter:
            raise _invalid(
                path + ".parameter",
                "%g is outside the B-spline's parameter range %g..%g" % (parameter, curve.FirstParameter, curve.LastParameter),
            )
    multiplicity = op.get("multiplicity", 1)
    if not 1 <= multiplicity <= curve.Degree:
        raise _invalid(path + ".multiplicity", "must be 1..%d (the degree), got %d" % (curve.Degree, multiplicity))
    _freecad(path, sketch.insertBSplineKnot, index, float(parameter), multiplicity)
    return index


def _weight(sketch, index, op, path):
    curve = sketch.Geometry[index]
    pole, weight = op["pole"], float(op["weight"])
    if pole >= curve.NbPoles:
        raise _invalid(path + ".pole", "pole index %d out of range (0..%d)" % (pole, curve.NbPoles - 1))
    if weight <= 0:
        raise _invalid(path + ".weight", "must be > 0")
    circles, _ = _internal(sketch, index)
    circle = circles.get(pole)
    if circle is None:
        # Poles hidden: the weight is part of the curve; replace the curve, keeping its id and constraints.
        curve.setWeight(pole + 1, weight)
        geometry = sketch.Geometry
        geometry[index] = curve
        sketch.Geometry = geometry
        return index
    # Poles shown: as in the GUI, the weight is a Weight constraint on the pole circle.
    # Exposing ties every pole of equal weight to the first by Equal; untie this one so only it changes.
    poles = set(circles.values())
    ties = [
        k
        for k, c in enumerate(sketch.Constraints)
        if c.Type == "Equal" and circle in (c.First, c.Second) and {c.First, c.Second} <= poles
    ]
    partners = [({c.First, c.Second} - {circle}).pop() for c in (sketch.Constraints[k] for k in ties)]
    weighted = [k for k, c in enumerate(sketch.Constraints) if c.Type == "Weight" and c.First == circle]
    kept = sketch.Constraints[weighted[0]].Value if weighted else None
    if ties:
        sketch.delConstraints(ties)
    weighted = [k for k, c in enumerate(sketch.Constraints) if c.Type == "Weight" and c.First == circle]
    if weighted:
        _freecad(path, sketch.setDatum, weighted[0], weight)
    else:
        sketch.addConstraint(Sketcher.Constraint("Weight", circle, weight))
    if partners and kept is not None:
        # The untied poles took their weight from this one: keep it on the first, the rest Equal to it.
        anchor = partners[0]
        sketch.addConstraint(
            [Sketcher.Constraint("Weight", anchor, kept)] + [Sketcher.Constraint("Equal", p, anchor) for p in partners[1:]]
        )
    sketch.solve()  # the curve takes the new weight from the solver
    return index


def _show_poles(sketch, index, op, path):
    _freecad(path, sketch.exposeInternalGeometry, index)
    return index


def _hide_poles(sketch, index, op, path):
    _freecad(path, sketch.deleteUnusedInternalGeometry, index)
    return index


_APPLY = {
    "degree": _degree,
    "increase_degree": _increase_degree,
    "decrease_degree": _decrease_degree,
    "knot_multiplicity": _knot_multiplicity,
    "insert_knot": _insert_knot,
    "weight": _weight,
    "show_poles": _show_poles,
    "hide_poles": _hide_poles,
}
_POLE_CHANGES = ("degree", "increase_degree", "knot_multiplicity", "insert_knot")  # the GUI shows new poles after these


def _convert(sketch, op, path):
    indexes = op["geometry"]
    old = []
    for k, index in enumerate(indexes):
        item = "%s.geometry[%d]" % (path, k)
        if index >= sketch.GeometryCount:
            raise _invalid(item, "geometry index %d out of range (0..%d)" % (index, sketch.GeometryCount - 1))
        if index in indexes[:k]:
            raise _invalid(item, "geometry index %d is given twice" % index)
        geometry = sketch.Geometry[index]
        if isinstance(geometry, Part.BSplineCurve):
            raise _invalid(item, "geometry %d is already a B-spline" % index)
        if isinstance(geometry, Part.Point):
            raise _invalid(item, "geometry %d is a point, which has no curve to convert" % index)
        old.append(geometry)
    for index in indexes:
        _freecad(path, sketch.convertToNURBS, index)
    return {"geometry": indexes, "deviation": fmt.num(max(_deviation(o, sketch.Geometry[i]) for o, i in zip(old, indexes)))}


def _changes(before, after, kept):
    """Geometry index changes: [old, new] of geometry that moved, new indexes added, old indexes removed.

    ``kept`` maps an id FreeCAD replaced (the B-spline after decrease_degree) to its old id."""
    after = [kept.get(gid, gid) for gid in after]
    changes = {
        "moved": [[i, after.index(gid)] for i, gid in enumerate(before) if gid in after and after.index(gid) != i],
        "added": [i for i, gid in enumerate(after) if gid not in before],
        "removed": [i for i, gid in enumerate(before) if gid not in after],
    }
    return {key: value for key, value in changes.items() if value}


def _apply(sketch, index, op, path):
    """Run one B-spline operation; returns (its result, the B-spline's index after it)."""
    old = sketch.Geometry[index]
    _, shown = _internal(sketch, index)
    before = _ids(sketch)
    new_index = _APPLY[op["op"]](sketch, index, op, path)
    new = sketch.Geometry[new_index]
    lowered = new.Degree < old.Degree
    if lowered and not shown:
        # decreaseBSplineDegree always shows the poles; keep them hidden as they were.
        sketch.deleteUnusedInternalGeometry(new_index)
    elif shown and op["op"] in _POLE_CHANGES:
        # Like the GUI: show the poles and knots the operation added.
        sketch.exposeInternalGeometry(new_index)
    result = {"op": op["op"], "geometry": new_index}
    if op["op"] not in ("show_poles", "hide_poles"):
        deviation = _deviation(old, new)
        # Raising the degree, a multiplicity or inserting a knot keeps the curve in the GUI.
        keeps = new.NbPoles > old.NbPoles and not lowered and op["op"] != "weight"
        if keeps and deviation > SAME:
            raise ToolError(
                EXECUTION_ERROR,
                "%s: %s should keep the curve, but it moved %s mm; nothing was changed" % (path, op["op"], fmt.num(deviation)),
                {"path": path},
            )
        result["deviation"] = fmt.num(deviation)
    kept = {sketch.getGeometryId(new_index): before[index]}
    result.update(_changes(before, _ids(sketch), kept))
    return result, new_index


def _describe(curve):
    return {
        "degree": curve.Degree,
        "pole_count": curve.NbPoles,
        "poles": [[fmt.num(p.x), fmt.num(p.y)] for p in curve.getPoles()],
        "knots": [fmt.num(k) for k in curve.getKnots()],
        "multiplicities": list(curve.getMultiplicities()),
        "weights": [fmt.num(w) for w in curve.getWeights()],
        "periodic": curve.isPeriodic(),
    }


def bspline(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    operations = params["operations"]
    index = params.get("geometry")
    if index is None:
        needs = next((op["op"] for op in operations if op["op"] != "convert"), None)
        if needs:
            raise _invalid("params.geometry", "is required for %s: the index of the B-spline to change" % needs)
    else:
        _bspline(sketch, index, "params.geometry")
    results = []
    for k, op in enumerate(operations):
        path = "params.operations[%d]" % k
        _fields(op, path)
        if op["op"] == "convert":
            result = {"op": "convert"}
            result.update(_convert(sketch, op, path))
        else:
            result, index = _apply(sketch, index, op, path)
        results.append(result)
    sketch.solve()
    info = executor.sketch_info(sketch)
    status = _solver_status(info, sketch)
    if status in ("conflicting", "redundant", "malformed", "over_constrained"):
        raise ToolError(
            INVALID_PARAMS,
            "params.operations: after the operations the sketch is %s (constraints %s); nothing was changed. Hide "
            "the poles first, or remove the constraints on them"
            % (status, ", ".join(map(str, info["conflicting"] + info["redundant"] + info["malformed"]))),
            {"path": "params.operations", "solver": info},
        )
    result = {"name": sketch.Name, "label": sketch.Label}
    if index is not None:
        result["geometry"] = index
        result["bspline"] = _describe(sketch.Geometry[index])
    result.update(
        {
            "geometry_count": sketch.GeometryCount,
            "constraint_count": len(sketch.Constraints),
            "operations": results,
            "solver": {
                "status": status,
                "dof": info["dof"],
                **{key: info[key] for key in ("conflicting", "redundant", "partially_redundant", "malformed")},
            },
        }
    )
    return result


INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sketch", "operations"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sketch": {"type": "string", "description": "Sketch name or label."},
        "geometry": {
            "type": "integer",
            "minimum": 0,
            "description": "Index of the B-spline the operations change; not needed when every operation is convert.",
        },
        "operations": {
            "type": "array",
            "description": "Applied in order, in one transaction.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["op"],
                "properties": dict({"op": {"type": "string", "enum": list(OPERATIONS)}}, **FIELDS),
            },
        },
    },
}

DOC = (
    "The Sketcher B-spline tools on an existing sketch: operations applied in order in one transaction; if any "
    "fails, or the sketch then has conflicting, redundant or malformed constraints, nothing changes. geometry is "
    "the B-spline's index (as in sketch.create's geometry_map). Operations: degree {to: 1..25}, increase_degree, "
    "decrease_degree: raising keeps the curve exactly and adds poles; lowering approximates it (FreeCAD deletes the "
    "B-spline and adds the new one last, so indexes move); knot_multiplicity {knot: 0-based index of an inner knot "
    "of an open curve, delta or multiplicity 0..degree}: raising keeps the curve and adds a pole, lowering or 0 "
    "(removes the knot) approximates; insert_knot {parameter or at [x, y] (the closest point of the curve), "
    "multiplicity 1..degree, default 1}: keeps the curve and adds poles; weight {pole: 0-based, weight > 0}: a "
    "larger weight pulls the curve toward that pole. With the poles hidden the curve's weight changes; with them "
    "shown it is a Weight constraint on the pole circle, as in the GUI, untied from the other poles so only its "
    "weight changes, and the solver may move free poles (constrain them to keep them). show_poles adds the pole circles and knot points with their internal "
    "alignment so they can be dragged and constrained in the GUI; hide_poles removes those not otherwise "
    "constrained. While the poles are shown, the operations add the new ones as the GUI does. convert {geometry: "
    "indexes of lines, arcs, circles, ellipses and conics} turns them into exact B-splines in place (FreeCAD keeps "
    "only their coincident constraints; the poles stay hidden; a pad of them may report a volume up to ~0.2% off, "
    "OCC's integration of rational curves, while the profile is unchanged). The result has geometry (the "
    "B-spline's index after the operations), bspline {degree, pole_count, poles, knots, multiplicities, weights, "
    "periodic}, geometry_count, constraint_count, a result per operation (geometry, deviation: the largest distance "
    "in mm between the old and new curve, and the index changes moved [[old, new]], added, removed) and solver "
    "{status, dof, conflicting, redundant, partially_redundant, malformed}. "
    'Example: {"sketch": "Sketch", "geometry": 0, "operations": [{"op": "degree", "to": 4}, {"op": "insert_knot", '
    '"parameter": 0.25}, {"op": "weight", "pole": 2, "weight": 3}]}'
)


def register(registry):
    registry.register("sketch.bspline", DOC, INPUT, bspline, mutating=True)
