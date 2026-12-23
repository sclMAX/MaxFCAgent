# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.link_array (T10). Wave 3, odd/tasks/wave3-part.md."""

import FreeCAD as App
import Part

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, ToolError
from . import limits
from .document import DOCUMENT_PARAM
from .part_compound import outside_containers
from .part_create import _invalid
from .partdesign import _with_example

# Fields of each kind; 26.3 ignores a field of another kind, so it is an error.
KINDS = {
    "linear": ("count", "direction", "length", "spacing", "reversed", "count2", "direction2", "length2", "spacing2",
               "reversed2"),
    "polar": ("count", "axis", "angle", "spacing"),
    "circular": ("radial_distance", "tangential_distance", "rings", "axis", "binormal", "flip_binormal", "symmetry"),
    "path": ("path", "path_edges", "count", "spacing", "start_offset", "end_offset", "cyclic_offset", "reversed",
             "align", "tangent_axis", "flip_tangent", "start", "origin_index"),
    "point": ("points", "start", "origin_index"),
}  # fmt: skip
_REQUIRED = {"linear": ("count",), "polar": ("count",), "circular": ("radial_distance", "tangential_distance", "rings"),
             "path": ("path",), "point": ("points",)}  # fmt: skip
_AXES = ("X", "Y", "Z")


def _fields(params):
    kind = params["kind"]
    named = "fields of a %s array: %s" % (kind, ", ".join(KINDS[kind]))
    for field in sorted({f for fields in KINDS.values() for f in fields}):
        if field in params and field not in KINDS[kind]:
            raise _invalid("params." + field, "is not a field of a %s array (%s)" % (kind, named))
    for field in _REQUIRED[kind]:
        if field not in params:
            raise _invalid("params." + field, "is required for a %s array (%s)" % (kind, named))
    for field in ("count", "count2"):
        if params.get(field, 2) < 2:
            raise _invalid("params." + field, "must be >= 2 (one copy is the source itself), got %s" % params[field])
    for field in ("length", "spacing", "length2", "spacing2", "radial_distance", "tangential_distance"):
        if kind != "polar" and params.get(field, 1) <= 0:
            raise _invalid("params." + field, "must be > 0 mm (use reversed for the other way), got %s" % params[field])
    if kind == "linear":
        for n in ("", "2"):
            if "count" + n in params and ("length" + n in params) == ("spacing" + n in params):
                raise _invalid("params.%s%s" % ("spacing" if "length" + n in params else "length", n),
                               "give exactly one of length%s (total extent) or spacing%s (between copies)" % (n, n))
        for field in ("direction2", "length2", "spacing2", "reversed2"):
            if field in params and "count2" not in params:
                raise _invalid("params." + field, "has no effect without count2 (the second direction's copies)")
    if kind == "polar":
        if "angle" in params and "spacing" in params:
            raise _invalid("params.spacing", "give one of angle (total) or spacing (between copies)")
        angle = params.get("angle", 360)
        if angle == 0 or not -360 <= angle <= 360:
            raise _invalid("params.angle", "must be != 0 and -360..360 (26.3 clamps larger ones), got %s" % angle)
        spacing = params.get("spacing")
        if spacing is not None and not 0 < abs(spacing) * (params["count"] - 1) < 360:
            raise _invalid("params.spacing", "must be != 0 with |spacing| x (count - 1) < 360 so copies do not "
                           "overlap, got %s" % spacing)  # fmt: skip
    for field in ("rings", "symmetry"):
        if params.get(field, 1) < 1:
            raise _invalid("params." + field, "must be >= 1, got %s" % params[field])
    fewer = "give fewer copies, or make another array"
    if "count" in params:
        limits.within("params.count", params["count"] * params.get("count2", 1), limits.COPIES, "copies", fewer)
    if kind == "circular":
        limits.within("params.rings", limits.ring_copies(params["rings"], params["radial_distance"],
                      params["tangential_distance"]), limits.COPIES, "copies", fewer)  # fmt: skip
    if kind == "path":
        if "count" not in params and "spacing" not in params:
            raise _invalid("params.count", "give count, spacing, or both (count copies spacing apart)")
        for field in ("start_offset", "end_offset"):
            if params.get(field, 0) < 0:
                raise _invalid("params." + field, "must be >= 0 mm, got %s" % params[field])
        for field in ("tangent_axis", "flip_tangent"):
            if field in params and not params.get("align"):
                raise _invalid("params." + field, "has no effect without align: true")
    if params.get("start") == "on_points" and "origin_index" in params:
        raise _invalid("params.origin_index", 'picks the copy on the source; only with start "at_source"')
    if params.get("origin_index", 0) < 0:
        raise _invalid("params.origin_index", "must be >= 0, got %s" % params["origin_index"])


def _axis(doc, value, field, kinds=("Edge",), contained=False):
    """A LinkSub for a named axis of the source's own frame or an edge (or face, for a direction). Only
    ``contained`` fields may name an object inside a Body or App::Part: 26.3 drops the container placement of the
    others (probe in odd/tasks/minor-followups.md L2)."""
    if isinstance(value, str):
        if value not in _AXES:
            raise _invalid("params." + field, 'must be "X", "Y", "Z" or {object, sub}, got %r' % value)
        return (None, [value + "_Axis"])
    obj = refs.find_object(doc, value["object"], "params.%s.object" % field)
    if not contained:
        outside_containers(obj, "params.%s.object" % field)
    return (obj, [refs.subelement(obj, value["sub"], "params.%s.sub" % field, kinds)])


def _shape_of(doc, name, field):
    obj = refs.find_object(doc, name, "params." + field)
    shape = getattr(obj, "Shape", None)
    if not hasattr(shape, "isNull") or shape.isNull():
        raise ToolError(BAD_REFERENCE, "params.%s: %r has no shape" % (field, obj.Name), {"path": "params." + field})
    return obj


def _set(doc, feature, source, params):
    kind, at_source = params["kind"], params.get("start", "at_source") == "at_source"
    if kind in ("path", "point") and not source.Placement.Rotation.isIdentity():
        raise _invalid("params.source", "has a rotation; 26.3 path and point arrays apply their positions in the "
                       "source's rotated frame. Use a source without rotation and rotate the array afterwards")
    feature.Placement = source.Placement if at_source else App.Placement()
    if kind == "linear":
        for n in ("", "2"):
            if "count" + n in params:
                setattr(feature, "Occurrences" + n, params["count" + n])
                setattr(feature, "Mode" + n, "Extent" if "length" + n in params else "Spacing")
                setattr(feature, "Length" + n if "length" + n in params else "Offset" + n,
                        params.get("length" + n, params.get("spacing" + n)))
                setattr(feature, "Reversed" + n, params.get("reversed" + n, False))
                # 26.3 defaults Spacings2 to [0.0]: copy 1 of the second direction lands on copy 0. -1 = use spacing.
                setattr(feature, "Spacings" + n, [-1.0] * (params["count" + n] - 1))
                default = "X" if n == "" else "Y"
                setattr(feature, "Direction" + n,
                        _axis(doc, params.get("direction" + n, default), "direction" + n, ("Edge", "Face")))
    elif kind == "polar":
        feature.Occurrences, feature.Axis = params["count"], _axis(doc, params.get("axis", "Z"), "axis")
        if "spacing" in params:
            feature.Mode, feature.Offset = "Spacing", params["spacing"]
        else:
            feature.Angle = params.get("angle", 360)
    elif kind == "circular":
        feature.RadialDistance, feature.TangentialDistance = params["radial_distance"], params["tangential_distance"]
        feature.NumberCircles, feature.Symmetry = params["rings"], params.get("symmetry", 1)
        feature.Axis = _axis(doc, params.get("axis", "Z"), "axis")
        feature.BinormalAxis = _axis(doc, params.get("binormal", "X"), "binormal")
        feature.FlipBinormalAxis = params.get("flip_binormal", False)
    elif kind == "path":
        path = _shape_of(doc, params["path"], "path")
        edges = [refs.subelement(path, e, "params.path_edges[%d]" % i, ("Edge",))
                 for i, e in enumerate(params.get("path_edges", []))]  # fmt: skip
        if "cyclic_offset" in params:
            try:
                closed = Part.Wire(Part.__sortEdges__([path.Shape.getElement(e) for e in edges] or path.Shape.Edges))
                closed = closed.isClosed()
            except Part.OCCError:
                closed = False
            if not closed:
                raise _invalid("params.cyclic_offset", "only shifts copies on a closed path; 26.3 ignores it here")
            feature.CyclicOffset = params["cyclic_offset"]
        if "count" not in params:
            length = sum(e.Length for e in [path.Shape.getElement(e) for e in edges] or path.Shape.Edges)
            length -= params.get("start_offset", 0) + params.get("end_offset", 0)
            limits.within("params.spacing", limits.ratio(length, params["spacing"]) + 1, limits.COPIES, "copies",
                          "give a larger spacing, or make another array")  # fmt: skip
        feature.Path = (path, edges)
        feature.SpacingMode = "Fixed count and spacing" if "count" in params and "spacing" in params else (
            "Fixed count" if "count" in params else "Fixed spacing")  # fmt: skip
        feature.Count, feature.Spacing = params.get("count", 2), params.get("spacing", 1)
        feature.StartOffset, feature.EndOffset = params.get("start_offset", 0), params.get("end_offset", 0)
        feature.ReversePath, feature.Align = params.get("reversed", False), params.get("align", False)
        if "tangent_axis" in params:
            feature.TangentAxis = _axis(doc, params["tangent_axis"], "tangent_axis", contained=True)
        feature.FlipTangentAxis = params.get("flip_tangent", False)
        feature.RelativeToFirst = at_source  # True: the source is a copy
    else:
        feature.PointObject = outside_containers(_shape_of(doc, params["points"], "points"), "params.points")
        feature.RelativeToFirst = not at_source  # inverted against the path array in 26.3
    if kind in ("path", "point"):
        feature.OriginPointIndex = params.get("origin_index", 0)


def _checked(feature, params):
    """26.3 accepts one copy, coincident copies, a clamped origin index and too few copies without an error."""
    feature.recompute(True)
    hint = "Check the %s array fields; the tool doc lists their ranges." % params["kind"]
    count, places = feature.ElementCount, list(feature.PlacementList)
    expected = params.get("count", 0) * params.get("count2", 1) if params["kind"] != "path" or "count" in params else 0
    seen = {}
    for i, placement in enumerate(places):
        quat = [round(c, 6) for c in placement.Rotation.Q]
        quat = [-c for c in quat] if next(c for c in quat if c) < 0 else quat
        key = tuple([round(c, 6) for c in placement.Base] + quat)
        if key in seen and "Invalid" not in feature.State:
            raise ToolError(EXECUTION_ERROR, "part.link_array: copies %d and %d coincide (a direction repeats or a "
                            "closed path ends where it starts). %s" % (seen[key], i, hint), {"copies": count})
        seen[key] = i
    if "Invalid" in feature.State or "Error" in feature.State:
        reason = feature.getStatusString()
    elif count < 2 or expected and count != expected:
        wanted = ", not %d" % expected if expected else ""
        reason = "gives %d %s%s" % (count, "copy" if count == 1 else "copies", wanted)
        hint = "Shorten spacing or offsets so at least two copies fit (the path length bounds them)."
    elif params.get("origin_index", 0) >= count:
        reason = "origin_index %d is past the last copy (%d); 26.3 would clamp it" % (params["origin_index"], count - 1)
    elif feature.Shape.isNull() or not feature.Shape.isValid():
        reason = "gives an empty or invalid shape"
    else:
        return
    raise ToolError(EXECUTION_ERROR, "part.link_array: %s. %s" % (reason, hint), {"status": feature.getStatusString()})


def link_array(params):
    _fields(params)
    doc = refs.find_document(params.get("document"))
    source = outside_containers(_shape_of(doc, params["source"], "source"), "params.source")
    kind = params["kind"]
    feature = doc.addObject("Part::LinkArray" + kind.title(), "Array" + kind.title())
    feature.LinkedObject, feature.ShowElement = source, False
    _set(doc, feature, source, params)
    _checked(feature, params)
    source.Visibility = False
    shape = feature.Shape
    return {
        "name": feature.Name,
        "label": feature.Label,
        "type": feature.TypeId,
        "copies": feature.ElementCount,
        "solids": len(shape.Solids),
        "volume": fmt.num(shape.Volume if shape.Solids else 0),
        "bbox": fmt.bbox(shape),
    }


def _number(description, kind="number"):
    return {"type": kind, "description": description}


def _count(description):
    return {"type": "integer", "maximum": limits.COPIES, "description": description}


_REF = {
    "type": ["string", "object"],
    "additionalProperties": False,
    "required": ["object", "sub"],
    "properties": {"object": {"type": "string"}, "sub": {"type": "string", "description": 'Such as "Edge1".'}},
}
_BOOL = {"type": "boolean"}

INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["source", "kind"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "source": {"type": "string", "description": "Object to repeat (name or label); it is hidden, not moved. Not "
                   "inside a Body or App::Part: give the Body itself."},  # fmt: skip
        "kind": {"type": "string", "enum": list(KINDS), "description": "Which array; its fields are in the doc."},
        "count": _count("linear, polar, path: copies, >= 2, the source included."),
        "direction": dict(_REF, description='linear: "X" (default), "Y", "Z" (the source\'s own axes) or a straight '
                          "edge or planar face {object, sub}, not inside a Body or App::Part."),
        "length": _number("linear: mm > 0 from the first to the last copy. Not with spacing."),
        "spacing": _number("linear, path: mm > 0 between copies; polar: degrees between copies (negative turns the "
                           "other way). Not with length / angle."),
        "reversed": dict(_BOOL, description="linear: go the other way; path: start at the path end."),
        "count2": _count("linear: copies in the second direction, >= 2."),
        "direction2": dict(_REF, description='linear: second direction, default "Y".'),
        "length2": _number("linear: mm > 0 in the second direction. Not with spacing2."),
        "spacing2": _number("linear: mm > 0 between copies in the second direction."),
        "reversed2": dict(_BOOL, description="linear: flip the second direction."),
        "axis": dict(_REF, description='polar, circular: "Z" (default), "X", "Y" (the source\'s own axes through '
                     "its origin) or an edge {object, sub} (a circle edge gives its center axis), not inside a Body "
                     "or App::Part."),
        "angle": _number("polar: total degrees, != 0, -360..360; default 360 (evenly round)."),
        "radial_distance": _number("circular: mm > 0 between rings."),
        "tangential_distance": _number("circular: mm > 0 between copies on a ring."),
        "rings": _count("circular: rings around the center copy, >= 1."),
        "binormal": dict(_REF, description='circular: where each ring starts, default "X"; not parallel to axis; '
                         "an edge not inside a Body or App::Part."),
        "flip_binormal": dict(_BOOL, description="circular: start the rings on the other side."),
        "symmetry": _number("circular: copies per ring rounded to a multiple of this, >= 1; default 1.", "integer"),
        "path": {"type": "string", "description": "path: object whose edges are the path (wire, sketch, edge); it "
                 "may sit inside a Body or App::Part."},
        "path_edges": {"type": "array", "items": {"type": "string"}, "description": 'path: only these connected '
                       'edges, such as ["Edge1", "Edge2"]; default all.'},  # fmt: skip
        "start_offset": _number("path: mm >= 0 skipped at the start."),
        "end_offset": _number("path: mm >= 0 skipped at the end."),
        "cyclic_offset": _number("path: mm to shift the copies along a closed path."),
        "align": dict(_BOOL, description="path: turn each copy to follow the path tangent."),
        "tangent_axis": dict(_REF, description='path, with align: source axis kept on the tangent, default "X".'),
        "flip_tangent": dict(_BOOL, description="path, with align: point that axis the other way."),
        "points": {"type": "string", "description": "point: object whose vertices place the copies (all of them); "
                   "not inside a Body or App::Part."},
        "start": {"type": "string", "enum": ["at_source", "on_points"], "description": 'path, point: "at_source" '
                  '(default: one copy stays on the source, the others keep their offsets) or "on_points" (the '
                  "source origin goes onto each position; the source position is dropped)."},
        "origin_index": _number("path, point, at_source: which copy stays on the source, >= 0; default 0.",
                                "integer"),
    },
}

DOC = (
    "Part link array (26.3 Part::LinkArray*): lightweight linked copies of any shape object, not in a body (use "
    "the partdesign tools there). kind linear: count along direction with length or spacing, reversed; count2 "
    "adds a second direction (direction2, length2 or spacing2, reversed2). polar: count about axis over angle, or "
    "spacing degrees apart. circular: concentric rings (radial_distance, tangential_distance, rings, axis, "
    "binormal, flip_binormal, symmetry). path: copies along the edges of path (path_edges) by count, spacing or "
    "both, start_offset, end_offset, cyclic_offset on a closed path, reversed, align with tangent_axis and "
    "flip_tangent. point: a copy on every vertex of points. path and point take start and origin_index. The "
    "first copy sits on the source; X, Y, Z are the source's own axes. path and tangent_axis may sit inside a Body "
    "or App::Part; points and edge directions or axes may not (26.3 drops that placement). One copy, coincident "
    "copies, fewer copies than count or a field of another kind are errors. The result gives copies, solids, "
    "volume and the bounding box."
)


def register(registry):
    example = {"source": "Box", "kind": "polar", "count": 6, "axis": {"object": "Axis", "sub": "Edge1"}}
    registry.register("part.link_array", _with_example(DOC, example), INPUT, link_array, mutating=True)
