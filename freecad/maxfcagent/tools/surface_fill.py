# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 8 (odd/tasks/wave8-surface.md): filling, geom fill and sections (T1, S3, S4).

Failures the probe confirmed are refused before FreeCAD runs (L2, L3): a filling boundary must be 2 or more edges
closing one loop (one closed edge always fails), a G1 or G2 edge needs a support face holding it, Coons from 3 or
4 edges needs Bézier curves, and curved from 2 edges needs them to meet."""

from .. import refs
from . import draft_common as dc
from . import limits
from . import surface_common as sc
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_CONTINUITY = {"C0": 0, "G1": 1, "G2": 2}
_FILL_TYPES = {"stretched": "Stretched", "coons": "Coons", "curved": "Curved"}
_SETTINGS = (("degree", "Degree"), ("points_on_curve", "PointsOnCurve"), ("iterations", "Iterations"),
             ("anisotropy", "Anisotropy"), ("tolerance_2d", "Tolerance2d"), ("tolerance_3d", "Tolerance3d"),
             ("tolerance_angular", "TolAngular"), ("tolerance_curvature", "TolCurvature"),
             ("maximum_degree", "MaximumDegree"), ("maximum_segments", "MaximumSegments"))  # fmt: skip


def _constrained(doc, items, path):
    """``[(object, sub, support face or "", order)]`` of edge items carrying a continuity and a support face."""
    found = []
    for i, item in enumerate(items):
        here, given = "%s[%d]" % (path, i), item if isinstance(item, dict) else {}
        for obj, sub in sc.link(doc, item, here, "Edge"):
            order, support = _CONTINUITY[given.get("continuity", "C0")], given.get("support", "")
            if order and not support:
                raise sc.invalid(here + ".support", "continuity %s needs a support face of %s holding %s"
                                 % (given["continuity"], obj.Name, sub))  # fmt: skip
            if support:
                refs.subelement(obj, support, here + ".support", ("Face",))
                if not any(e.isSame(obj.Shape.getElement(sub)) for e in obj.Shape.getElement(support).Edges):
                    raise sc.invalid(here + ".support", "%s of %s does not hold %s" % (support, obj.Name, sub))
            found.append((obj, sub, support, order))
    return found


def _filling(doc, params):
    for key in ("tolerance_2d", "tolerance_3d", "tolerance_angular", "tolerance_curvature"):
        if key in params:
            dc.positive(params, key)
    boundary = _constrained(doc, params["boundary"], "params.boundary")
    chained = len(boundary) > 1 and sc.chain([sc.shape(b) for b in boundary])
    if not chained or not chained[1]:
        raise sc.invalid("params.boundary", "give 2 edges or more that close one loop end to end, got %d edge(s)%s; "
                         "split one closed curve into 2 arcs" % (len(boundary), "" if len(boundary) < 2 else
                         " that do not"))  # fmt: skip
    boundary = [boundary[i] for i in chained[0]]
    unbound = _constrained(doc, params.get("unbound", []), "params.unbound")
    feature = doc.addObject("Surface::Filling", "Filling")
    feature.BoundaryEdges = [(obj, sub) for obj, sub, _, _ in boundary]
    feature.BoundaryFaces, feature.BoundaryOrder = [b[2] for b in boundary], [b[3] for b in boundary]
    if unbound:
        feature.UnboundEdges = [(obj, sub) for obj, sub, _, _ in unbound]
        feature.UnboundFaces, feature.UnboundOrder = [u[2] for u in unbound], [u[3] for u in unbound]
    feature.Points = sc.links(doc, params.get("points", []), "params.points", "Vertex")
    if "initial" in params:
        feature.InitialFace = sc.link(doc, params["initial"], "params.initial", "Face")[0]
    for key, prop in _SETTINGS:
        if key in params:
            setattr(feature, prop, params[key])
    hint = ("G1 or G2 to support faces must allow one tangent surface (two perpendicular faces at a corner do "
            "not); points must lie within reach of the boundary.")  # fmt: skip
    result = sc.report("surface.filling", feature, hint)
    result["boundary_order"] = chained[0]
    return result


def _geom_fill(doc, params):
    edges = sc.links(doc, params["edges"], "params.edges", "Edge")
    if not 2 <= len(edges) <= 4:
        raise sc.invalid("params.edges", "give 2, 3 or 4 edges, got %d" % len(edges))
    reversed_list = params.get("reversed", [False] * len(edges))
    if len(reversed_list) != len(edges):
        raise sc.invalid("params.reversed", "give one flag per edge (%d), got %d" % (len(edges), len(reversed_list)))
    shapes = [sc.shape(e) for e in edges]
    chained = sc.chain(shapes)
    fill_type = params.get("fill_type", "stretched")
    if len(edges) > 2 and not chained:
        raise sc.invalid("params.edges", "3 or 4 edges must meet end to end")
    if fill_type == "coons" and len(edges) > 2 and any(type(s.Curve).__name__ != "BezierCurve" for s in shapes):
        raise sc.invalid("params.fill_type", "coons from 3 or 4 edges needs Bézier curves (FreeCAD fails with "
                         "'Curves are disjoint'); use stretched or curved")  # fmt: skip
    if fill_type == "curved" and len(edges) == 2 and not chained:
        raise sc.invalid("params.fill_type", "curved from 2 edges needs them to share an end; use stretched or coons")
    feature = doc.addObject("Surface::GeomFillSurface", "GeomFill")
    feature.BoundaryList = edges
    feature.FillType = _FILL_TYPES[fill_type]
    feature.ReversedList = reversed_list
    return sc.report("surface.geom_fill", feature, "Give curves that meet end to end, or 2 apart.")


def _sections(doc, params):
    sections = sc.links(doc, params["sections"], "params.sections", "Edge")
    if len(sections) < 2:
        raise sc.invalid("params.sections", "give 2 section curves or more, got %d" % len(sections))
    feature = doc.addObject("Surface::Sections", "Sections")
    feature.NSections = sections
    return sc.report("surface.sections", feature, "Give the section curves in order, apart from each other.")


def _run(make):
    return lambda params: make(refs.find_document(params.get("document")), params)


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


def _int(description, least=1):
    return {"type": "integer", "minimum": least, "description": description}


def _num(description):
    return {"type": "number", "description": description + " > 0."}


def _edges(description):
    return {"type": "array", "items": sc.ref_schema("Edge", "An edge."), "description": description}


def _constrained_schema(description):
    return {"type": "array", "items": {
        "type": ["string", "object"], "additionalProperties": False, "required": ["object", "sub"],
        "properties": dict(dc.SUB_REF["properties"], continuity={"type": "string", "enum": list(_CONTINUITY),
                           "description": "C0 (default, passes through), G1 (tangent) or G2 (curvature) to "
                           "support."}, support={"type": "string", "description": "FaceN of the same object "
                           "holding the edge; needed by G1 and G2."})},
        "description": description + " Name or label (all its edges, C0), or {object, sub: EdgeN, continuity, "
                       "support}."}  # fmt: skip

_TOOLS = (
    ("surface.filling", _filling, (
        "Surface filling (Surface::Filling, N-sided patch): a freeform face bounded by edges that close one loop, "
        "in any order (the order used is returned as boundary_order, indices into boundary), each C0 or G1/G2 "
        "to a support face; it also follows unbound edges and passes through free points. The settings are "
        "FreeCAD's (defaults: degree 3, points_on_curve 15, iterations 2, tolerance_3d 1e-4).",
        {"boundary": [{"object": "Box", "sub": "Edge2"}, {"object": "Box", "sub": "Edge6"},
                      {"object": "Box", "sub": "Edge10"}, {"object": "Box", "sub": "Edge12"}], "points": ["Point"]},
    ), _schema(["boundary"], {
        "boundary": _constrained_schema("Boundary edges, 2 or more closing one loop."),
        "unbound": _constrained_schema("Edges inside the loop the surface follows."),
        "points": {"type": "array", "items": sc.ref_schema("Vertex", "A point the surface passes through."),
                   "description": "Free points, e.g. part.primitive point or draft.point objects."},
        "initial": dict(dc.SUB_REF, description="{object, sub: FaceN}: initial surface to start from."),
        "degree": _int("Starting degree, default 3."),
        "points_on_curve": dict(_int("Points per edge for the constraints, default 15."), maximum=limits.CURVE_POINTS),
        "iterations": _int("Default 2."),
        "anisotropy": {"type": "boolean", "description": "Default false."},
        "tolerance_2d": _num("Default 1e-5."),
        "tolerance_3d": _num("mm, default 1e-4."),
        "tolerance_angular": _num("G1 tolerance, radians, default 0.01."),
        "tolerance_curvature": _num("G2 tolerance, default 0.1."),
        "maximum_degree": _int("Default 8."),
        "maximum_segments": _int("Default 9."),
    })),
    ("surface.geom_fill", _geom_fill, (
        "Surface geom fill (Surface::GeomFillSurface, boundary surface): a freeform face from 2, 3 or 4 boundary "
        "curves meeting end to end (2 may be apart, as a ruled-like skin). fill_type stretched (default), coons "
        "(3-4 curves must be Bézier) or curved (2 curves must meet); reversed flips an edge's direction.",
        {"edges": ["Curve1", "Curve2", "Curve3", "Curve4"], "fill_type": "curved"},
    ), _schema(["edges"], {
        "edges": _edges("2, 3 or 4 boundary curves."),
        "fill_type": {"type": "string", "enum": list(_FILL_TYPES), "description": "Default stretched."},
        "reversed": {"type": "array", "items": {"type": "boolean"}, "description": "One flag per edge; default "
                     "all false."},
    })),
    ("surface.sections", _sections, (
        "Surface sections (Surface::Sections, skinning): a freeform face through 2 or more section curves, in "
        "order. For closed profiles into a solid use part.loft.",
        {"sections": ["Section1", "Section2", "Section3"]},
    ), _schema(["sections"], {"sections": _edges("Section curves in order, 2 or more.")})),
)  # fmt: skip


def register(registry):
    for tool_id, make, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, _run(make), mutating=True)
