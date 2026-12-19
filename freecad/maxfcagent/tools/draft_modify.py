# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 7 (odd/tasks/wave7-draft.md): modifications (T3, S4; S6 stretch is draft.move_subelements).

Each tool is one Draft function call. Many return objects of other types (mirror makes Part::Mirroring, offset with
bind a Part::Feature) or delete their inputs (join, heal, offset with bind or occ), so every result lists the
objects the call ``created``, the inputs it ``changed`` in place and the names it ``removed``. Global
coordinates."""

import Draft
import FreeCAD as App
from draftutils import utils

from .. import refs
from ..errors import EXECUTION_ERROR, ToolError
from . import draft_common as dc
from .document import DOCUMENT_PARAM
from .partdesign import _with_example


def _objects(doc, params, key="objects"):
    if not params[key]:
        raise dc.invalid("params." + key, "give at least one object")
    return [dc.shaped(doc, ref, "params.%s[%d]" % (key, i)) for i, ref in enumerate(params[key])]


def _wire(doc, ref, path):
    """A Draft Wire (line or polyline): join, split and the subelement moves edit its Points."""
    obj = dc.shaped(doc, ref, path)
    if utils.get_type(obj) != "Wire":
        raise dc.invalid(path, "%r is a %s; give a Draft line or wire" % (obj.Name, utils.get_type(obj)))
    return obj


def _run(tool, operate, hint):
    """Run ``operate(doc, params) -> objects changed in place`` and report what the call created, changed and
    removed; an invalid result shape is an execution error, so the transaction is rolled back."""

    def run(params):
        doc = refs.find_document(params.get("document"))
        with dc.active(doc):
            before = {o.Name for o in doc.Objects}
            changed = operate(doc, params)
            doc.recompute()
        now = {o.Name for o in doc.Objects}
        result = {"created": [dc.report(o) for o in doc.Objects if o.Name not in before and hasattr(o, "Shape")],
                  "changed": [dc.report(o) for o in changed if o.Name in now], "removed": sorted(before - now)}
        bad = [r["name"] for r in result["created"] + result["changed"] if not r["shape"]["valid"]]
        if bad:
            raise ToolError(EXECUTION_ERROR, "%s: %s got a null or invalid shape. %s" % (tool, ", ".join(bad), hint),
                            {"objects": bad})  # fmt: skip
        return result

    return run


def _copy(params, objs):
    """The objects an in-place call changes. Undo restores a Draft Wire's Start and End while its Placement is
    still the new one, and Wire.onChanged then shifts its Points (26.3, probed): recording Points in the
    transaction before the Placement changes makes undo restore them as well."""
    if params.get("copy", False):
        return []
    for obj in objs:
        if utils.get_type(obj) == "Wire":
            obj.Points = obj.Points
    return objs


def _move(doc, params):
    objs, vector = _objects(doc, params), dc.vector(params["vector"], "params.vector")
    changed = _copy(params, objs)
    Draft.move(objs, vector, copy=params.get("copy", False))
    return changed


def _rotate(doc, params):
    objs = _objects(doc, params)
    center = dc.vector(params.get("center", [0, 0, 0]), "params.center")
    axis = dc.vector(params.get("axis", [0, 0, 1]), "params.axis", nonzero=True)
    changed = _copy(params, objs)
    Draft.rotate(objs, float(params["angle"]), center, axis, copy=params.get("copy", False))
    return changed


def _scale(doc, params):
    objs = _objects(doc, params)
    factors = dc.vector(params["factors"], "params.factors")
    if factors.x * factors.y * factors.z == 0:
        raise dc.invalid("params.factors", "every factor must be non-zero")
    clone, center = params.get("clone", False), dc.vector(params.get("center", [0, 0, 0]), "params.center")
    changed = [] if clone else _copy(params, objs)
    Draft.scale(objs, factors, center, copy=params.get("copy", False), clone=clone)
    return changed


def _mirror(doc, params):
    """Draft.mirror takes its normal from the GUI working plane: set the plane ourselves (S8)."""
    objs = _objects(doc, params)
    if "across" in params:
        if "points" in params or "placement" in params or "plane" in params:
            raise dc.invalid("params.across", "give across alone, or points with an optional placement or plane")
        plane = dc.face_placement(doc, params["across"], "params.across")
        base, normal = plane.Base, plane.Rotation.multVec(App.Vector(0, 0, 1))
    elif "points" in params and len(params["points"]) == 2:
        plane = dc.placement(doc, params)
        first, second = (plane.multVec(dc.vector(p, "params.points[%d]" % i)) for i, p in enumerate(params["points"]))
        base, normal = first, (second - first).cross(plane.Rotation.multVec(App.Vector(0, 0, 1)))
        if normal.Length < 1e-9:
            raise dc.invalid("params.points", "give 2 different points along the plane, not along its normal")
    else:
        raise dc.invalid("params.points", "give 2 points or a face across")
    mirrors = Draft.mirror(objs, base, base + App.Vector(1, 1, 1))  # any second point: the normal is set below
    for mirror in mirrors if isinstance(mirrors, list) else [mirrors]:
        mirror.Base, mirror.Normal = base, normal.normalize()
    return []


def _offset(doc, params):
    """Draft.offset takes the new radius of a circle and, for other shapes, a vector applied at the first vertex
    whose side gives the offset's side."""
    obj = dc.shaped(doc, params["object"], "params.object")
    distance = params["distance"]
    if distance == 0:
        raise dc.invalid("params.distance", "must be non-zero")
    if utils.get_type(obj) in ("BSpline", "BezCurve"):
        raise dc.invalid("params.object", "Draft cannot offset a %s by a distance" % utils.get_type(obj))
    edge = obj.Shape.Edges[0]
    if utils.get_type(obj) == "Circle":
        delta = edge.Curve.Radius + distance
    else:
        normal = obj.getGlobalPlacement().Rotation.multVec(App.Vector(0, 0, 1))
        delta = normal.cross(edge.tangentAt(edge.FirstParameter)).normalize() * distance
    # Draft offsets a Part, PartDesign or Sketcher object as a copy whatever copy says
    copy = params.get("copy", False) or utils.get_type(obj).startswith(("Part::", "PartDesign::", "Sketcher::"))
    if Draft.offset(obj, delta, copy=copy, bind=params.get("bind", False)) is None:
        raise ToolError(EXECUTION_ERROR, "draft.offset: Draft made no offset of %s" % obj.Name, {})
    return [] if copy else [obj]


def _join(doc, params):
    if len(params["objects"]) < 2:
        raise dc.invalid("params.objects", "give at least 2 wires")
    wires = [_wire(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    if len(Draft.join_wires(wires)) == len(wires):
        raise ToolError(EXECUTION_ERROR, "draft.join: no 2 of the wires share an end point", {})
    return wires


def _split(doc, params):
    wire = _wire(doc, params["object"], "params.object")
    edges = len(wire.Shape.Edges)
    if not 1 <= params["edge"] <= edges:
        raise dc.invalid("params.edge", "must be 1..%d, got %d" % (edges, params["edge"]))
    if not wire.Closed and "point" not in params:
        raise dc.invalid("params.point", "give the point to split an open wire at")
    point = dc.vector(params.get("point", [0, 0, 0]), "params.point")
    if Draft.split(wire, point, params["edge"]) is None:
        raise ToolError(EXECUTION_ERROR, "draft.split: the point is an end of the wire; give a point inside the "
                        "edge", {})  # fmt: skip
    return [wire]


def _clone(doc, params):
    delta = dc.vector(params["vector"], "params.vector") if "vector" in params else None
    Draft.make_clone(_objects(doc, params), delta)
    return []


def _copy_objects(doc, params):
    for obj in _objects(doc, params):
        Draft.make_copy(obj)
    return []


def _extrude(doc, params):
    obj = dc.shaped(doc, params["object"], "params.object")
    Draft.extrude(obj, dc.vector(params["vector"], "params.vector", nonzero=True), solid=params.get("solid", False))
    return []


def _heal(doc, params):
    Draft.heal(_objects(doc, params) if "objects" in params else None)
    return []


def _move_subelements(doc, params):
    vector, changed = dc.vector(params["vector"], "params.vector"), []
    for i, ref in enumerate(params["elements"]):
        path = "params.elements[%d]" % i
        wire = _wire(doc, ref["object"], path + ".object")
        dc.element(wire, ref["sub"], path, ("Vertex", "Edge"))
        index = int("".join(c for c in ref["sub"] if c.isdigit())) - 1
        (Draft.move_vertex if ref["sub"].startswith("Vertex") else Draft.move_edge)(wire, index, vector)
        changed += [wire] if wire not in changed else []
    return changed


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


def _vec(description):
    return dict(dc.VECTOR, description=description)


def _flag(description):
    return {"type": "boolean", "description": description + " Default false."}


_REFS = {"type": "array", "items": {"type": "string"}, "description": "Names or labels of the objects."}
_REF = {"type": "string", "description": "Name or label of the object."}
_COPY = _flag("Leave the objects and change copies of them instead.")
_CENTER = _vec("[x, y, z] centre, mm; default [0, 0, 0].")
_RESULT = " Reports the created, changed and removed objects with their real types."

_TOOLS = (
    ("draft.move", _move, ("Move Draft or other objects by a vector, or copies of them." + _RESULT,
                           {"objects": ["Wire"], "vector": [10, 0, 0]}),
     _schema(["objects", "vector"], {"objects": _REFS, "vector": _vec("[x, y, z] displacement, mm."),
                                     "copy": _COPY})),
    ("draft.rotate", _rotate, ("Rotate objects, or copies of them, by angle degrees about an axis through centre."
                               + _RESULT, {"objects": ["Wire"], "angle": 90, "center": [0, 0, 0]}),
     _schema(["objects", "angle"], {"objects": _REFS, "angle": {"type": "number", "description": "Degrees, "
             "counter-clockwise about axis."}, "center": _CENTER, "axis": _vec("[x, y, z]; default [0, 0, 1]."),
             "copy": _COPY})),
    ("draft.scale", _scale, ("Scale objects about centre by x, y and z factors: in place, as copies, or as Draft "
                             "clones that keep following their source. A non-uniform scale of a non-Draft object "
                             "makes a copy of its shape." + _RESULT,
                             {"objects": ["Rectangle"], "factors": [2, 2, 1], "copy": True}),
     _schema(["objects", "factors"], {"objects": _REFS, "factors": _vec("[x, y, z] non-zero factors."),
             "center": _CENTER, "copy": _COPY, "clone": _flag("Make scaled clones instead (copy is ignored).")})),
    ("draft.mirror", _mirror, ("Mirror objects into new Part::Mirroring objects, across the plane through 2 points "
                               "(in the plane of placement or of a reference face plane, global XY without them; "
                               "the mirror plane is perpendicular to it) or across a planar face." + _RESULT,
                               {"objects": ["Wire"], "points": [[0, 0, 0], [0, 10, 0]]}),
     _schema(["objects"], dict(dc.PLANE_PARAMS, objects=_REFS, points={"type": "array", "items": dc.VECTOR,
             "description": "2 different [x, y, z] points on the mirror line. Not with across."},
             across=dict(dc.SUB_REF, description="A planar face {object, sub} to mirror across. Not with "
                         "points.")))),
    ("draft.offset", _offset, ("Offset a Draft wire, line, rectangle, polygon, circle or arc by distance, in place "
                               "or as a copy. Positive is to the left of the first edge looking down the object's z "
                               "(inside a counter-clockwise shape) and grows a circle's radius. bind joins an open "
                               "wire and its offset into a Part::Feature face and, without copy, removes the source."
                               + _RESULT, {"object": "Rectangle", "distance": 2, "copy": True}),
     _schema(["object", "distance"], {"object": _REF, "distance": {"type": "number", "description": "mm, "
             "non-zero."}, "copy": _COPY, "bind": _flag("Make a face between an open wire and its offset.")})),
    ("draft.join", _join, ("Join Draft lines and wires that share end points into the first one; the others are "
                           "removed." + _RESULT, {"objects": ["Line", "Line001"]}),
     _schema(["objects"], {"objects": dict(_REFS, description="Names or labels of >= 2 Draft lines or wires.")})),
    ("draft.split", _split, ("Split a Draft line or wire at a point of edge (open wire: two wires), or open a "
                             "closed wire by taking edge out as a new line." + _RESULT,
                             {"object": "Wire", "edge": 1, "point": [5, 0, 0]}),
     _schema(["object", "edge"], {"object": _REF, "edge": {"type": "integer", "description": "Edge number, 1 for "
             "Edge1."}, "point": _vec("[x, y, z] split point, projected on the edge; required for an open "
             "wire.")})),
    ("draft.clone", _clone, ("Draft clone of the objects (one clone of all of them), moved by vector; it keeps "
                             "following its sources." + _RESULT, {"objects": ["Circle"], "vector": [20, 0, 0]}),
     _schema(["objects"], {"objects": _REFS, "vector": _vec("[x, y, z] displacement, mm; default: in place.")})),
    ("draft.copy", _copy_objects, ("Independent copy of each object, of the same type, in place." + _RESULT,
                                   {"objects": ["Circle"]}),
     _schema(["objects"], {"objects": _REFS})),
    ("draft.extrude", _extrude, ("Extrude a Draft object along a vector into a Part::Extrusion; solid makes a "
                                 "solid of a closed profile." + _RESULT,
                                 {"object": "Rectangle", "vector": [0, 0, 10], "solid": True}),
     _schema(["object", "vector"], {"object": _REF, "vector": _vec("[x, y, z] direction and length, mm, "
             "non-zero."), "solid": _flag("Make a solid.")})),
    ("draft.heal", _heal, ("Heal Draft objects damaged or made by an old FreeCAD: each given one is remade as a "
                           "new object of its type and removed; without objects, every damaged one of the "
                           "document." + _RESULT, {"objects": ["Wire"]}),
     _schema([], {"objects": _REFS})),
    ("draft.move_subelements", _move_subelements, ("Move vertices and edges of Draft lines and wires by a vector; "
                                                   "the other points stay, so this is also Draft's stretch."
                                                   + _RESULT, {"elements": [{"object": "Wire", "sub": "Vertex2"}],
                                                               "vector": [0, 5, 0]}),
     _schema(["elements", "vector"], {"elements": {"type": "array", "items": dc.SUB_REF, "description": "Vertices "
             "or edges {object, sub: VertexN or EdgeN} of Draft lines or wires."},
             "vector": _vec("[x, y, z] displacement, mm.")})),
)  # fmt: skip

_HINT = "Check the objects and parameters in the tool doc."


def register(registry):
    for tool_id, operate, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, _run(tool_id, operate, _HINT), mutating=True)
