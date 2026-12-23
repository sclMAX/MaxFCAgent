# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 7 (odd/tasks/wave7-draft.md): Draft 2D objects (T1, S2, S8).

Coordinates are in the plane of the optional ``placement`` or reference face ``plane`` (draft_common.placement), the
global XY plane without them; each tool is one ``Draft.make_*`` call."""

import Draft

from .. import refs
from ..errors import EXECUTION_ERROR, ToolError
from . import draft_common as dc
from . import limits
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_HINT = "Check the coordinates and sizes in the tool doc."


def _points(params, minimum, key="points"):
    points = [dc.vector(p, "params.%s[%d]" % (key, i)) for i, p in enumerate(params[key])]
    if len(points) < minimum:
        raise dc.invalid("params." + key, "give at least %d points, got %d" % (minimum, len(points)))
    return points


def _centred(doc, params):
    """The placement of an object whose origin is ``params["center"]`` (or ``corner``) in the call's plane."""
    plane = dc.placement(doc, params)
    key = "corner" if "corner" in params else "center"
    plane.Base = plane.multVec(dc.vector(params.get(key, [0, 0, 0]), "params." + key))
    return plane


def _make(tool, make, hint=_HINT):
    """Run ``make(doc)`` in the call's document (made active, as Draft needs) and report the object it returns."""

    def run(params):
        doc = refs.find_document(params.get("document"))
        with dc.active(doc):
            return dc.created(make(doc, params), tool, hint)

    return run


def _placed(obj, plane):
    """make_wire turns points given with a placement into its local coordinates; ours already are."""
    obj.Placement = plane
    return obj


def _line(doc, params):
    plane = dc.placement(doc, params)
    start, end = dc.vector(params["start"], "params.start"), dc.vector(params["end"], "params.end")
    if (end - start).Length == 0:
        raise dc.invalid("params.end", "must differ from start")
    return _placed(Draft.make_line(start, end), plane)


def _wire(doc, params):
    plane = dc.placement(doc, params)
    closed = params.get("closed", False)
    points = _points(params, 3 if closed else 2)
    return _placed(Draft.make_wire(points, closed=closed, face=params.get("fill")), plane)


def _arc(doc, params):
    radius = dc.positive(params, "radius")
    if params["start_angle"] == params["end_angle"]:
        raise dc.invalid("params.end_angle", "must differ from start_angle (use draft.circle for a full circle)")
    return Draft.make_circle(radius, _centred(doc, params), startangle=params["start_angle"],
                             endangle=params["end_angle"])  # fmt: skip


def _arc_3_points(doc, params):
    plane = dc.placement(doc, params)
    points = [plane.multVec(p) for p in _points(params, 3)]
    if len(points) != 3:
        raise dc.invalid("params.points", "give exactly 3 points, got %d" % len(points))
    return Draft.make_arc_3_points(points)


def _circle(doc, params):
    return Draft.make_circle(dc.positive(params, "radius"), _centred(doc, params))


def _ellipse(doc, params):
    major, minor = dc.positive(params, "major_radius"), dc.positive(params, "minor_radius")
    if minor > major:
        raise dc.invalid("params.minor_radius", "must be <= major_radius (turn the plane for a major axis along y)")
    return Draft.make_ellipse(major, minor, _centred(doc, params))


def _rectangle(doc, params):
    length, height = dc.positive(params, "length"), dc.positive(params, "height")
    return Draft.make_rectangle(length, height, _centred(doc, params))


def _polygon(doc, params):
    radius = dc.positive(params, "radius")
    return Draft.make_polygon(params["sides"], radius, params.get("inscribed", True), _centred(doc, params))


def _bspline(doc, params):
    plane = dc.placement(doc, params)
    return Draft.make_bspline(_points(params, 2), closed=params.get("closed", False), placement=plane)


def _bezier(doc, params):
    plane = dc.placement(doc, params)
    return Draft.make_bez_curve(_points(params, 2), closed=params.get("closed", False), placement=plane,
                                degree=params.get("degree"))  # fmt: skip


def _point(doc, params):
    return Draft.make_point(dc.placement(doc, params).multVec(dc.vector(params["point"], "params.point")))


def _edge(doc, ref, path):
    if isinstance(ref, str):
        obj = dc.shaped(doc, ref, path)
        if not obj.Shape.Edges:
            raise dc.invalid(path, "%r has no edge" % obj.Name)
        return obj.Shape.Edges[0]
    return dc.element(dc.shaped(doc, ref["object"], path + ".object"), ref["sub"], path, ("Edge",))


def _fillet(doc, params):
    if len(params["edges"]) != 2:
        raise dc.invalid("params.edges", "give exactly 2 edges, got %d" % len(params["edges"]))
    radius = dc.positive(params, "radius")
    edges = [_edge(doc, ref, "params.edges[%d]" % i) for i, ref in enumerate(params["edges"])]
    obj = Draft.make_fillet(edges, radius, chamfer=params.get("chamfer", False))
    if obj is None:
        raise ToolError(EXECUTION_ERROR, "draft.fillet: the edges do not meet or the radius is too large for them; "
                        "give 2 edges that share an end, and a smaller radius", {})  # fmt: skip
    return obj


def _schema(required, properties, plane=True):
    extra = dc.PLANE_PARAMS if plane else {}
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **dict(extra, **properties))}  # fmt: skip


def _number(description):
    return {"type": "number", "description": description}


def _vec(description):
    return dict(dc.VECTOR, description=description)


_POINTS = {"type": "array", "items": dc.VECTOR, "description": "[x, y, z] points in order, mm."}
_CLOSED = {"type": "boolean", "description": "Join the last point to the first; default false."}
_CENTER = _vec("[x, y, z] centre, mm; default [0, 0, 0].")
_RADIUS = _number("mm > 0.")
_PLANE = (" Coordinates are in the plane of placement or of a reference face given as plane (not both); "
          "without them, global XY.")  # fmt: skip
_EDGE = {"type": ["string", "object"], "additionalProperties": False, "required": ["object", "sub"],
         "properties": dc.SUB_REF["properties"],
         "description": "Name or label of a line or wire (its first edge), or {object, sub: EdgeN}."}  # fmt: skip

_TOOLS = (
    ("draft.line", _line, ("Draft line (Draft Wire of 2 points) from start to end." + _PLANE,
                           {"start": [0, 0, 0], "end": [50, 0, 0]}),
     _schema(["start", "end"], {"start": _vec("[x, y, z] mm."), "end": _vec("[x, y, z] mm, not start.")})),
    ("draft.wire", _wire, ("Draft wire (polyline) through points; closed joins the ends, fill fills a closed "
                           "wire." + _PLANE, {"points": [[0, 0, 0], [40, 0, 0], [40, 20, 0]], "closed": True}),
     _schema(["points"], {"points": dict(_POINTS, description="[x, y, z] points in order, >= 2 (>= 3 closed)."),
                          "closed": _CLOSED, "fill": {"type": "boolean", "description": "Fill a closed wire; "
                          "default: Draft's fill preference."}})),
    ("draft.arc", _arc, ("Draft arc (a Circle with angles) by centre, radius and start/end angles, degrees "
                         "counter-clockwise from the plane's x axis." + _PLANE,
                         {"center": [0, 0, 0], "radius": 10, "start_angle": 0, "end_angle": 90}),
     _schema(["radius", "start_angle", "end_angle"], {"center": _CENTER, "radius": _RADIUS,
             "start_angle": _number("Degrees."), "end_angle": _number("Degrees, not start_angle.")})),
    ("draft.arc_3_points", _arc_3_points, ("Draft arc through 3 points (start, a point on it, end), not "
                                           "collinear." + _PLANE, {"points": [[0, 0, 0], [5, 5, 0], [10, 0, 0]]}),
     _schema(["points"], {"points": dict(_POINTS, description="Exactly 3 [x, y, z] points, mm.")})),
    ("draft.circle", _circle, ("Draft circle by centre and radius." + _PLANE, {"center": [0, 0, 0], "radius": 10}),
     _schema(["radius"], {"center": _CENTER, "radius": _RADIUS})),
    ("draft.ellipse", _ellipse, ("Draft ellipse by centre, major radius along the plane's x and minor radius "
                                 "along y." + _PLANE, {"major_radius": 20, "minor_radius": 10}),
     _schema(["major_radius", "minor_radius"], {"center": _CENTER, "major_radius": _RADIUS,
             "minor_radius": _number("mm > 0, <= major_radius.")})),
    ("draft.rectangle", _rectangle, ("Draft rectangle from a corner: length along the plane's x, height along "
                                     "y." + _PLANE, {"corner": [0, 0, 0], "length": 40, "height": 20}),
     _schema(["length", "height"], {"corner": _vec("[x, y, z] first corner, mm; default [0, 0, 0]."),
             "length": _RADIUS, "height": _RADIUS})),
    ("draft.polygon", _polygon, ("Draft regular polygon by centre, number of sides and radius; inscribed puts the "
                                 "corners on the circle, false makes the sides tangent to it." + _PLANE,
                                 {"sides": 6, "radius": 10, "inscribed": True}),
     _schema(["sides", "radius"], {"center": _CENTER, "sides": {"type": "integer", "minimum": 3, "maximum":
             limits.SIDES, "description": ">= 3."}, "radius": _RADIUS, "inscribed": {"type": "boolean", "description": "Default true."}})),
    ("draft.bspline", _bspline, ("Draft B-spline interpolating the points (>= 2); equal first and last points "
                                 "close it." + _PLANE, {"points": [[0, 0, 0], [10, 10, 0], [20, 0, 0]]}),
     _schema(["points"], {"points": _POINTS, "closed": _CLOSED})),
    ("draft.bezier", _bezier, ("Draft Bézier curve (BezCurve) on control points (>= 2). Without degree, one "
                               "segment of degree points - 1; degree 3 makes a cubic Bézier of joined segments, "
                               "as Draft_CubicBezCurve." + _PLANE,
                               {"points": [[0, 0, 0], [5, 10, 0], [15, 10, 0], [20, 0, 0]], "degree": 3}),
     _schema(["points"], {"points": _POINTS, "closed": _CLOSED, "degree": {"type": "integer", "minimum": 1,
             "description": "Segment degree, >= 1; default points - 1."}})),
    ("draft.point", _point, ("Draft point." + _PLANE, {"point": [10, 5, 0]}),
     _schema(["point"], {"point": _vec("[x, y, z] mm.")})),
    ("draft.fillet", _fillet, ("Draft fillet: a new wire of 2 edges that share an end, joined by an arc of radius "
                               "(or a straight chamfer of that length); the source objects stay. Global "
                               "coordinates.", {"edges": ["Line", "Line001"], "radius": 5}),
     _schema(["edges", "radius"], {"edges": {"type": "array", "items": _EDGE, "description": "Exactly 2 edges."},
             "radius": _RADIUS, "chamfer": {"type": "boolean", "description": "Straight chamfer instead of an "
             "arc; default false."}}, plane=False)),
)  # fmt: skip


def register(registry):
    for tool_id, make, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, _make(tool_id, make), mutating=True)
