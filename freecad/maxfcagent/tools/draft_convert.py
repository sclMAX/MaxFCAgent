# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 7 (odd/tasks/wave7-draft.md): conversions (T4, S5), and trim and extend without the GUI (S6).

Draft's conversions add objects to ``App.ActiveDocument`` and read their sources' shapes, which exist only after a
recompute (L2: downgrade failed on a null shape, draftify returned [] and make_sketch None on unrecomputed
sources). Upgrade and downgrade return opaque lists, so a result names what the call created, removed and changed
in place, from the document itself. Trim and extend redo what ``gui_trimex.Trimex`` does to the object's Points or
FirstAngle/LastAngle, from a length, an angle or a target edge instead of the mouse."""

import math

import Draft
import FreeCAD as App
import Part
from draftgeoutils import intersections, wires
from draftmake import make_bspline, make_wire
from draftutils import utils

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import draft_common as dc
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_TOL = 1e-7


def _objects(doc, params):
    objs = [refs.find_object(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    doc.recompute()
    return objs


def _names(doc):
    """Name, label and types of every object, to report the ones a call removes (a deleted object has none)."""
    return {o.Name: {"name": o.Name, "label": o.Label, "type": o.TypeId, "draft_type": utils.get_type(o)}
            for o in doc.Objects}  # fmt: skip


def _removed(doc, before):
    return [info for name, info in before.items() if doc.getObject(name) is None]


def _changes(tool, convert):
    """Run ``convert(objects, params)`` and report the objects it created, removed and changed in place (a
    source recomputed beforehand that is touched again, as upgrade closing a Draft wire)."""

    def run(doc, params):
        objs = _objects(doc, params)
        before, sources = _names(doc), [o.Name for o in objs]
        convert(objs, params)
        changed = [doc.getObject(n) for n in sources if doc.getObject(n) and "Touched" in doc.getObject(n).State]
        doc.recompute()
        created = [dc.created(o, tool, "") for o in doc.Objects if o.Name not in before]
        removed = _removed(doc, before)
        if not (created or removed or changed):
            raise ToolError(EXECUTION_ERROR, "%s: Draft found nothing to do with these objects; see the tool doc for "
                            "what it converts" % tool, {})  # fmt: skip
        return {"created": created, "removed": removed, "changed": [dc.report(o) for o in changed]}

    return run


def _one(tool, make, hint=""):
    """Report the one object ``make(doc, params)`` returns (dc.created), with the sources it removed."""

    def run(doc, params):
        before = _names(doc)
        result = dc.created(make(doc, params), tool, hint)
        result["removed"] = _removed(doc, before)
        return result

    return run


def _upgrade(objs, params):
    Draft.upgrade(objs, delete=params.get("delete", False), force=params.get("force"))


def _downgrade(objs, params):
    Draft.downgrade(objs, delete=params.get("delete", False), force=params.get("force"))


def _draftify(objs, params):
    Draft.draftify(objs, delete=params.get("delete", False))


def _wire_to_bspline(doc, params):
    obj = dc.shaped(doc, params["object"], "params.object")
    kind = utils.get_type(obj)
    if kind == "Wire":
        return make_bspline.make_bspline(obj.Points, closed=obj.Closed, placement=obj.Placement)
    if kind == "BSpline":
        return make_wire.make_wire(obj.Points, closed=obj.Closed, placement=obj.Placement, bs2wire=True)
    raise dc.invalid("params.object", "%s is a %s; give a Draft wire or B-spline" % (obj.Name, kind))


def _to_sketch(doc, params):
    objs = _objects(doc, params)
    return Draft.make_sketch(objs, autoconstraints=params.get("autoconstraints", False),
                             delete=params.get("delete", False))  # fmt: skip


def _shape2dview(doc, params):
    base = dc.shaped(doc, params["object"], "params.object")
    projection = dc.vector(params.get("projection", [0, 0, 1]), "params.projection", nonzero=True)
    faces = [int(refs.subelement(base, sub, "params.faces[%d]" % i, ("Face",))[4:]) - 1
             for i, sub in enumerate(params.get("faces", []))]  # fmt: skip
    obj = Draft.make_shape_2d_view(base, projection, faces)
    if faces:
        obj.ProjectionMode = "Individual Faces"
    return obj


def _global_edges(doc, ref):
    if isinstance(ref, str):
        obj = dc.shaped(doc, ref, "params.to")
        shape = obj.Shape.copy()
        shape.transformShape((obj.getGlobalPlacement() * obj.Placement.inverse()).toMatrix())
        return shape.Edges
    return [dc.element(dc.shaped(doc, ref["object"], "params.to.object"), ref["sub"], "params.to", ("Edge",))]


def _hits(doc, params, edge, keep):
    """Intersections of ``edge``, extended to its whole line or circle, with the target edges, that ``keep``."""
    points = [p for target in _global_edges(doc, params["to"])
              for p in intersections.findIntersection(edge, target, True, False) if keep(p)]  # fmt: skip
    if not points:
        raise dc.invalid("params.to", "the target does not meet the extension of that end; give an edge that "
                         "crosses its line or circle")  # fmt: skip
    return points


def _wire_end(doc, params, obj, place):
    """New global points of a line or wire: get_extended_wire for a length, the end edge's line for a target."""
    points = [place.multVec(p) for p in obj.Points]
    if params["end"] == "start":
        points.reverse()
    if "angle" in params:
        raise dc.invalid("params.angle", "an angle trims or extends an arc; give length or to for a line or wire")
    if "length" in params:
        length, wire = params["length"], Part.makePolygon(points)
        if length == 0 or -length >= wire.Length:
            raise dc.invalid("params.length", "must be non-zero, and a trim shorter than the %s mm wire, got %s"
                             % (fmt.num(wire.Length), length))  # fmt: skip
        points = [v.Point for v in wires.get_extended_wire(wire, 0, length).OrderedVertexes]
    else:
        last, ray = points[-2], points[-1] - points[-2]
        hits = _hits(doc, params, Part.LineSegment(last, points[-1]).toShape(), lambda p: (p - last).dot(ray) > _TOL)
        points[-1] = min(hits, key=lambda p: (p - points[-1]).Length)
    if params["end"] == "start":
        points.reverse()
    obj.Points = [place.inverse().multVec(p) for p in points]
    return points[0 if params["end"] == "start" else -1]


def _arc_end(doc, params, obj, place):
    """New FirstAngle (start) or LastAngle (end) of an arc, degrees in its placement, by an angle or a target."""
    first, last, radius = obj.FirstAngle.Value, obj.LastAngle.Value, obj.Radius.Value
    start = params["end"] == "start"
    span = (last - first) % 360

    def point(degrees):
        return place.multVec(App.Vector(radius * math.cos(math.radians(degrees)),
                                        radius * math.sin(math.radians(degrees)), 0))  # fmt: skip

    if "length" in params:
        raise dc.invalid("params.length", "a length trims or extends a line or wire; give angle or to for an arc")
    if "angle" in params:
        key, new_span = "params.angle", span + params["angle"]
        new = (first - params["angle"]) if start else (last + params["angle"])
    else:
        edge = obj.Shape.Edges[0].copy()
        edge.transformShape((place * obj.Placement.inverse()).toMatrix())
        end = point(first if start else last)
        local = place.inverse().multVec(min(_hits(doc, params, edge, lambda p: True), key=lambda p: (p - end).Length))
        new = math.degrees(math.atan2(local.y, local.x))
        key, new_span = "params.to", ((last - new) if start else (new - first)) % 360
    if not _TOL < new_span < 360 - _TOL:
        raise dc.invalid(key, "would leave an arc of %s degrees (now %s); it must stay between 0 and 360"
                         % (fmt.num(new_span), fmt.num(span)))  # fmt: skip
    new %= 360
    setattr(obj, "FirstAngle" if start else "LastAngle", new)
    return point(new)


def _trim_extend(doc, params):
    obj = dc.shaped(doc, params["object"], "params.object")
    kind = utils.get_type(obj)
    edges = obj.Shape.Edges
    arc = kind == "Circle" and len(edges) == 1 and not edges[0].isClosed()
    if utils.get_trimex_unsupported_reason(obj) or not (arc or kind == "Wire" and not obj.Closed):
        raise dc.invalid("params.object", "%s is a %s (%s); trim and extend take an open Draft line or wire, or a "
                         "Draft arc" % (obj.Name, kind, obj.TypeId))  # fmt: skip
    if sum(k in params for k in ("length", "angle", "to")) != 1:
        raise dc.invalid("params", "give one of length, angle or to")
    place = obj.getGlobalPlacement()
    end = (_arc_end if arc else _wire_end)(doc, params, obj, place)
    return dict(dc.created(obj, "draft.trim_extend", ""), end=fmt.vec(end))
def _run(make):
    """Run ``make(doc, params)`` in the call's document, made active as Draft needs."""

    def run(params):
        doc = refs.find_document(params.get("document"))
        with dc.active(doc):
            return make(doc, params)

    return run


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


def _bool(description):
    return {"type": "boolean", "description": description}


_OBJECTS = {"type": "array", "items": {"type": "string"}, "description": "Names or labels of the objects."}
_OBJECT = {"type": "string", "description": "Name or label of the object."}
_DELETE = _bool("Delete the sources (Draft hides one it cannot delete, e.g. used by another object); default false.")
_CHANGES = (" Returns created and removed objects with their real types, and changed: sources Draft edited in "
            "place.")  # fmt: skip
_UPGRADES = ["makeCompound", "closeGroupWires", "makeSolid", "closeWire", "turnToParts", "makeFusion", "makeShell",
             "makeFaces", "draftify", "joinFaces", "makeSketchFace", "makeWires"]  # fmt: skip
_DOWNGRADES = ["explode", "shapify", "subtr", "splitFaces", "cut2", "getWire", "splitWires", "splitCompounds"]
_TARGET = {"type": ["string", "object"], "additionalProperties": False, "required": ["object", "sub"],
           "properties": dc.SUB_REF["properties"],
           "description": "Name or label of an object (all its edges), or {object, sub: EdgeN}: the end moves to "
                          "the crossing of its extended edge or circle with the target nearest to it."}  # fmt: skip

_TOOLS = (
    ("draft.upgrade", _run(_changes("draft.upgrade", _upgrade)),
     ("Draft upgrade, one step up as Draft_Upgrade: touching edges to a wire, a closed wire to a face, faces to a "
      "shell or solid, several objects to a compound; force picks the step." + _CHANGES,
      {"objects": ["Line", "Line001"], "delete": True}),
     _schema(["objects"], {"objects": _OBJECTS, "delete": _DELETE,
                           "force": {"enum": _UPGRADES, "description": "Upgrade step to apply; default: Draft's "
                                     "choice."}})),  # fmt: skip
    ("draft.downgrade", _run(_changes("draft.downgrade", _downgrade)),
     ("Draft downgrade, one step down as Draft_Downgrade: a face to its wire, a wire to edges, a solid to faces, "
      "a compound or block to its parts; force picks the step." + _CHANGES,
      {"objects": ["Rectangle"], "delete": True}),
     _schema(["objects"], {"objects": _OBJECTS, "delete": _DELETE,
                           "force": {"enum": _DOWNGRADES, "description": "Downgrade step to apply; default: "
                                     "Draft's choice."}})),  # fmt: skip
    ("draft.draftify", _run(_changes("draft.draftify", _draftify)),
     ("Draftify: each chain of edges of the objects (Part features, sketches) becomes a Draft wire, circle or arc "
      "(other curves a Part feature)." + _CHANGES, {"objects": ["Sketch"], "delete": False}),
     _schema(["objects"], {"objects": _OBJECTS, "delete": _DELETE})),
    ("draft.wire_to_bspline", _run(_one("draft.wire_to_bspline", _wire_to_bspline)),
     ("New Draft B-spline through the points of a Draft wire, or a new Draft wire through the points of a Draft "
      "B-spline, with its placement; the source stays.", {"object": "Wire"}),
     _schema(["object"], {"object": _OBJECT})),
    ("draft.to_sketch", _run(_one("draft.to_sketch", _to_sketch, "The objects must be planar and coplanar.")),
     ("New Sketcher sketch with the edges of coplanar Draft or Part objects (Draft_Draft2Sketch); the reverse is "
      "draft.draftify.", {"objects": ["Wire"], "autoconstraints": True}),
     _schema(["objects"], {"objects": _OBJECTS, "delete": _DELETE, "autoconstraints": _bool(
         "Add coincident, horizontal and vertical constraints; default false.")})),
    ("draft.shape2dview", _run(_one("draft.shape2dview", _shape2dview)),
     ("Draft Shape2DView: the 2D projection of an object along a direction, flat on the global XY plane, or of "
      "some of its faces only.", {"object": "Box", "projection": [1, 1, 1]}),
     _schema(["object"], {"object": _OBJECT,
                          "projection": dict(dc.VECTOR, description="[x, y, z] view direction; default [0, 0, 1]."),
                          "faces": {"type": "array", "items": {"type": "string"}, "description": "FaceN of the "
                                    "object to project alone (Individual Faces mode)."}})),  # fmt: skip
    ("draft.trim_extend", _run(_trim_extend),
     ("Trim or extend one end of an open Draft line or wire by a length along its end edge (negative trims, "
      "across corners), or of a Draft arc by an angle in degrees, or either to a target edge (Draft_Trimex "
      "without the GUI). Returns the object and its new end, global mm.",
      {"object": "Line", "end": "end", "to": "Line001"}),
     _schema(["object", "end"], {"object": _OBJECT,
                                 "end": {"enum": ["start", "end"], "description": "The end to move."},
                                 "length": {"type": "number", "description": "Line or wire: mm, > 0 extends, < 0 "
                                            "trims. One of length, angle or to."},
                                 "angle": {"type": "number", "description": "Arc: degrees, > 0 extends, < 0 trims."},
                                 "to": _TARGET})),  # fmt: skip
)


def register(registry):
    for tool_id, run, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, run, mutating=True)
