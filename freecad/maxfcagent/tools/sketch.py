# SPDX-License-Identifier: LGPL-3.0-only
"""sketch.create: a sketch on a body plane or a face, with geometry and constraints."""

import math

import FreeCAD as App
import Part
import Sketcher

from .. import fmt, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM

PLANES = {"XY": "XY_Plane", "XZ": "XZ_Plane", "YZ": "YZ_Plane"}
# Rotations of the body origin planes on FreeCAD 26.3, so a standalone sketch has the same axes (XZ normal: -Y).
PLANE_ROTATIONS = {
    "XY": App.Rotation(),
    "XZ": App.Rotation(App.Vector(1, 0, 0), 90),
    "YZ": App.Rotation(App.Vector(1, 1, 1), 120),
}
POSITIONS = {"edge": 0, "start": 1, "end": 2, "center": 3}

# Required fields of each geometry type; OPTIONAL_FIELDS adds the optional ones, and every type takes construction.
GEOMETRY_FIELDS = {
    "line": ("start", "end"),
    "circle": ("center", "radius"),
    "arc": ("center", "radius", "start_angle", "end_angle"),
    "rectangle": ("corner", "width", "height"),
    "bspline": (),
    "ellipse": ("center", "major_radius", "minor_radius"),
    "ellipse_arc": ("center", "major_radius", "minor_radius", "start_angle", "end_angle"),
    "point": ("at",),
}
OPTIONAL_FIELDS = {
    "bspline": ("poles", "through", "degree", "weights", "periodic"),
    "ellipse": ("angle",),
    "ellipse_arc": ("angle",),
}
_POINT_FIELDS = ("start", "end", "center", "corner", "at")
_POSITIVE_FIELDS = ("radius", "width", "height", "major_radius", "minor_radius")
_RECTANGLE_SIDES = ("bottom", "right", "top", "left")

# Accepted field sets of each constraint type, and the Sketcher constraint it becomes.
CONSTRAINT_FORMS = {
    "coincident": ("Coincident", [("geo1", "pos1", "geo2", "pos2")]),
    "horizontal": ("Horizontal", [("geo1",), ("geo1", "pos1", "geo2", "pos2")]),
    "vertical": ("Vertical", [("geo1",), ("geo1", "pos1", "geo2", "pos2")]),
    "distance": (
        "Distance",
        [("geo1", "value"), ("geo1", "pos1", "geo2", "value"), ("geo1", "pos1", "geo2", "pos2", "value")],
    ),
    "distance_x": ("DistanceX", [("geo1", "value"), ("geo1", "pos1", "value"), ("geo1", "pos1", "geo2", "pos2", "value")]),
    "distance_y": ("DistanceY", [("geo1", "value"), ("geo1", "pos1", "value"), ("geo1", "pos1", "geo2", "pos2", "value")]),
    "radius": ("Radius", [("geo1", "value")]),
    "diameter": ("Diameter", [("geo1", "value")]),
    "equal": ("Equal", [("geo1", "geo2")]),
    "parallel": ("Parallel", [("geo1", "geo2")]),
    "perpendicular": ("Perpendicular", [("geo1", "geo2")]),
    "tangent": ("Tangent", [("geo1", "geo2"), ("geo1", "pos1", "geo2", "pos2")]),
    "point_on_object": ("PointOnObject", [("geo1", "pos1", "geo2")]),
    "symmetric": ("Symmetric", [("geo1", "pos1", "geo2", "pos2", "geo3"), ("geo1", "pos1", "geo2", "pos2", "geo3", "pos3")]),
    "fix": ("Block", [("geo1",)]),
    "lock": (None, [("geo1", "pos1")]),
}
_ARG_ORDER = ("geo1", "pos1", "geo2", "pos2", "geo3", "pos3", "value")


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _vector(item, field, path):
    return _xy(item[field], "%s.%s" % (path, field))


def _xy(point, path):
    if len(point) != 2:
        raise _invalid(path, "expected [x, y], got %d numbers" % len(point))
    return App.Vector(point[0], point[1], 0)


def _span(item, path, whole):
    """Start and end angles in radians, counter-clockwise; ``whole`` names the closed curve to use instead."""
    start, end = item["start_angle"], item["end_angle"]
    if start == end:
        raise _invalid("%s.end_angle" % path, "equals start_angle, so the arc is empty; for a full turn use %s" % whole)
    if abs(end - start) >= 360:
        raise _invalid("%s.end_angle" % path, "the arc spans 360 degrees or more; for a full turn use %s" % whole)
    if end <= start:
        end += 360
    return math.radians(start), math.radians(end)


def _ellipse(item, center, path):
    major, minor = item["major_radius"], item["minor_radius"]
    if minor >= major:
        raise _invalid("%s.minor_radius" % path, "must be less than major_radius; for equal radii use a circle")
    angle = math.radians(item.get("angle", 0))
    axis = App.Vector(math.cos(angle), math.sin(angle), 0)
    normal = App.Vector(-axis.y, axis.x, 0)
    return Part.Ellipse(center + axis * major, center + normal * minor, center)


def _parameter(polar, major, minor):
    """The ellipse parameter of the point at polar angle ``polar`` (radians from the major axis), on the same turn."""
    turn = 2 * math.pi * round(polar / (2 * math.pi))
    rest = polar - turn
    return turn + math.atan2(major * math.sin(rest), minor * math.cos(rest))


def _bspline(item, path):
    if ("poles" in item) == ("through" in item):
        raise _invalid(path, "give exactly one of poles or through")
    periodic = item.get("periodic", False)
    curve = Part.BSplineCurve()
    if "through" in item:
        for field in ("degree", "weights"):
            if field in item:
                raise _invalid("%s.%s" % (path, field), "is used only with poles; through always gives a cubic curve")
        points = [_xy(p, "%s.through[%d]" % (path, i)) for i, p in enumerate(item["through"])]
        if len(points) < 2:
            raise _invalid("%s.through" % path, "needs at least 2 points, got %d" % len(points))
        try:
            curve.interpolate(Points=points, PeriodicFlag=periodic)
        except Part.OCCError:
            raise _invalid("%s.through" % path, "cannot interpolate these points; consecutive points must differ")
        return curve
    degree = item.get("degree", 3)
    poles = [_xy(p, "%s.poles[%d]" % (path, i)) for i, p in enumerate(item["poles"])]
    if len(poles) < degree + 1:
        raise _invalid(
            "%s.poles" % path,
            "a degree %d curve needs at least %d poles, got %d; add poles or lower degree"
            % (degree, degree + 1, len(poles)),
        )
    weights = item.get("weights", [1] * len(poles))
    if len(weights) != len(poles):
        raise _invalid("%s.weights" % path, "needs one weight per pole: expected %d, got %d" % (len(poles), len(weights)))
    if min(weights) <= 0:
        raise _invalid("%s.weights" % path, "must all be > 0")
    curve.buildFromPolesMultsKnots(poles=poles, weights=[float(w) for w in weights], periodic=periodic, degree=degree)
    return curve


def build_geometry(items):
    """Part geometry, its source map, its construction flags and the rectangle helper constraints."""
    geometry, geometry_map, construction, constraints = [], [], [], []
    for index, item in enumerate(items):
        path = "params.geometry[%d]" % index
        kind = item["type"]
        fields = GEOMETRY_FIELDS[kind] + OPTIONAL_FIELDS.get(kind, ()) + ("construction",)
        for field in GEOMETRY_FIELDS[kind]:
            if field not in item:
                raise _invalid("%s.%s" % (path, field), "is required for %s (fields: %s)" % (kind, ", ".join(fields)))
        for field in item:
            if field != "type" and field not in fields:
                raise _invalid("%s.%s" % (path, field), "is not used by %s (fields: %s)" % (kind, ", ".join(fields)))
        for field in _POSITIVE_FIELDS:
            if field in item and item[field] <= 0:
                raise _invalid("%s.%s" % (path, field), "must be > 0")
        points = {f: _vector(item, f, path) for f in _POINT_FIELDS if f in item}
        source = "geometry[%d]" % index
        first = len(geometry)
        if kind == "line":
            if points["start"].isEqual(points["end"], 1e-9):
                raise _invalid(path, "start and end are the same point")
            geometry.append(Part.LineSegment(points["start"], points["end"]))
            geometry_map.append(source)
        elif kind == "circle":
            geometry.append(Part.Circle(points["center"], App.Vector(0, 0, 1), item["radius"]))
            geometry_map.append(source)
        elif kind == "arc":
            start, end = _span(item, path, "a circle")
            circle = Part.Circle(points["center"], App.Vector(0, 0, 1), item["radius"])
            geometry.append(Part.ArcOfCircle(circle, start, end))
            geometry_map.append(source)
        elif kind == "bspline":
            geometry.append(_bspline(item, path))
            geometry_map.append(source)
        elif kind == "ellipse":
            geometry.append(_ellipse(item, points["center"], path))
            geometry_map.append(source)
        elif kind == "ellipse_arc":
            ellipse = _ellipse(item, points["center"], path)
            span = [_parameter(a, item["major_radius"], item["minor_radius"]) for a in _span(item, path, "an ellipse")]
            geometry.append(Part.ArcOfEllipse(ellipse, *span))
            geometry_map.append(source)
        elif kind == "point":
            geometry.append(Part.Point(points["at"]))
            geometry_map.append(source)
        else:
            x, y = points["corner"].x, points["corner"].y
            w, h = item["width"], item["height"]
            corners = [App.Vector(x, y, 0), App.Vector(x + w, y, 0), App.Vector(x + w, y + h, 0), App.Vector(x, y + h, 0)]
            for side in range(4):
                geometry.append(Part.LineSegment(corners[side], corners[(side + 1) % 4]))
                geometry_map.append("%s.%s" % (source, _RECTANGLE_SIDES[side]))
            for side in range(4):
                constraints.append((Sketcher.Constraint("Coincident", first + side, 2, first + (side + 1) % 4, 1), source))
            for side, kind_name in ((0, "Horizontal"), (2, "Horizontal"), (1, "Vertical"), (3, "Vertical")):
                constraints.append((Sketcher.Constraint(kind_name, first + side), source))
        construction += [item.get("construction", False)] * (len(geometry) - first)
    return geometry, geometry_map, construction, constraints


def _point(geometry, geo, pos, path):
    if geo < 0:
        if pos == 1:
            return App.Vector(0, 0, 0)
    elif isinstance(geometry[geo], Part.Point):
        if pos == 1:
            return App.Vector(geometry[geo].X, geometry[geo].Y, 0)
    else:
        attr = {1: "StartPoint", 2: "EndPoint", 3: "Center"}.get(pos)
        if attr and hasattr(geometry[geo], attr):
            return getattr(geometry[geo], attr)
    raise _invalid(path, "geometry %d has no such point to lock" % geo)


def build_constraints(items, geometry):
    """Sketcher constraints with their sources, validated against ``geometry``."""
    count = len(geometry)
    built = []
    for index, item in enumerate(items):
        path = "params.constraints[%d]" % index
        kind = item["type"]
        sketcher_type, forms = CONSTRAINT_FORMS[kind]
        given = {f for f in item if f != "type" and item[f] != "edge"}
        form = next((f for f in forms if set(f) == given), None)
        if form is None:
            raise _form_error(path, kind, forms, item, given)
        args = []
        for field in _ARG_ORDER:
            if field not in form:
                continue
            value = item[field]
            if field.startswith("geo"):
                if not -2 <= value < count:
                    raise _invalid(
                        "%s.%s" % (path, field),
                        "geometry index %d out of range (0..%d; -1 is the X axis, -2 the Y axis)" % (value, count - 1),
                    )
            elif field.startswith("pos"):
                value = POSITIONS[value]
            else:
                value = float(value)
            args.append(value)
        source = "constraints[%d]" % index
        if kind == "lock":
            point = _point(geometry, args[0], args[1], path)
            built.append((Sketcher.Constraint("DistanceX", args[0], args[1], point.x), source))
            built.append((Sketcher.Constraint("DistanceY", args[0], args[1], point.y), source))
        else:
            built.append((Sketcher.Constraint(sketcher_type, *args), source))
    return built


def _form_error(path, kind, forms, item, given):
    """The most specific reason why ``given`` ("edge" positions left out) matches no form."""
    described = " | ".join("+".join(f) for f in forms)
    form_sets = [set(f) for f in forms]
    positions = [f for f in _ARG_ORDER if f.startswith("pos") and f in item]
    for field in positions:
        # "edge" where the form needs a point.
        if item[field] == "edge" and given | {field} in form_sets:
            hint = ". To put a point on an edge, curve or axis, use point_on_object" if kind == "coincident" else ""
            return _invalid(
                "%s.%s" % (path, field),
                '"edge" is not a valid position for %s here; valid positions: start, end, center (forms: %s)%s'
                % (kind, described, hint),
            )
    supersets = sorted((f for f in forms if given <= set(f)), key=len)
    if supersets:
        missing = [f for f in supersets[0] if f not in given][0]
        return _invalid("%s.%s" % (path, missing), "is required for %s (forms: %s)" % (kind, described))
    for field in positions:
        # A point where the form takes the whole curve.
        if item[field] != "edge" and given - {field} in form_sets:
            return _invalid(
                "%s.%s" % (path, field),
                '"%s" is not a valid position for %s here; this geometry is used as a whole curve: give "edge" '
                "or leave %s out (forms: %s)" % (item[field], kind, field, described),
            )
    return _invalid(path, "fields %s do not match %s (forms: %s)" % (", ".join(sorted(given)), kind, described))


def _support(doc, params):
    has_plane, has_face = "plane" in params, "face" in params
    if has_plane == has_face:
        raise _invalid("params", "give exactly one of plane or face")
    owner = None
    if "body" in params:
        owner = refs.find_object(doc, params["body"], "params.body", refs.BODY, "body")
    if has_face:
        face = params["face"]
        base = refs.feature(refs.find_object(doc, face["object"], "params.face.object"))
        parent = base.getParentGeoFeatureGroup()
        if owner is not None and parent is not None and parent.isDerivedFrom(refs.BODY) and parent != owner:
            raise ToolError(
                BAD_REFERENCE,
                "params.face.object: %s is in body %s, not in params.body %s; use a face of %s, or leave body out "
                "to sketch in %s" % (base.Name, parent.Name, owner.Name, owner.Name, parent.Name),
                {"path": "params.face.object", "options": [parent.Name]},
            )
        sub = refs.subelement(base, face["sub"], "params.face.sub", ("Face",))
        return owner or refs.body_of(base, "params.face.object"), base, sub
    if owner is None:
        bodies = [o.Name for o in doc.Objects if o.isDerivedFrom(refs.BODY)]
        if not bodies:
            raise ToolError(
                BAD_REFERENCE,
                "params.body: the document has no PartDesign Body; create one with partdesign.body",
                {"path": "params.body", "options": []},
            )
        if len(bodies) > 1:
            raise ToolError(
                INVALID_PARAMS,
                "params.body: is required, the document has several bodies: %s" % ", ".join(bodies),
                {"path": "params.body", "options": bodies},
            )
        owner = doc.getObject(bodies[0])
    role = PLANES[params["plane"]]
    plane = [f for f in owner.Origin.OriginFeatures if f.Role == role][0]
    return owner, plane, ""


def _check_standalone(params):
    if "body" in params:
        raise _invalid("params.body", "a standalone sketch is not in a body; leave body out, or standalone")
    if "face" in params:
        raise _invalid(
            "params.face", "a standalone sketch goes on an origin plane, not a face; leave face out, or standalone"
        )
    if "plane" not in params:
        raise _invalid("params.plane", "is required with standalone: XY, XZ or YZ")


def create(params):
    doc = refs.find_document(params.get("document"))
    standalone = params.get("standalone", False)
    if standalone:
        _check_standalone(params)
        owner = None
    else:
        owner, support, sub = _support(doc, params)
    geometry, geometry_map, construction, constraints = build_geometry(params["geometry"])
    constraints += build_constraints(params.get("constraints", []), geometry)

    if standalone:
        sketch = doc.addObject("Sketcher::SketchObject", "Sketch")
        rotation = PLANE_ROTATIONS[params["plane"]]
        sketch.Placement = App.Placement(rotation.multVec(App.Vector(0, 0, params.get("offset", 0))), rotation)
    else:
        sketch = owner.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = (support, [sub])
        sketch.MapMode = "FlatFace"
        if "offset" in params:
            sketch.AttachmentOffset = App.Placement(App.Vector(0, 0, params["offset"]), App.Rotation())
    if geometry:
        sketch.addGeometry(geometry, False)
        for index, flag in enumerate(construction):
            if flag:
                sketch.setConstruction(index, True)
    if constraints:
        sketch.addConstraint([c for c, _ in constraints])
    rotation = sketch.Placement.Rotation
    return {
        "name": sketch.Name,
        "label": sketch.Label,
        "body": None if owner is None else owner.Name,
        "geometry_map": geometry_map,
        "constraint_map": [source for _, source in constraints],
        "axes": {
            "origin": fmt.vec(sketch.Placement.Base),
            "x": fmt.vec(rotation.multVec(App.Vector(1, 0, 0))),
            "y": fmt.vec(rotation.multVec(App.Vector(0, 1, 0))),
            "normal": fmt.vec(rotation.multVec(App.Vector(0, 0, 1))),
        },
    }


_POINT = {"type": "array", "items": {"type": "number"}, "description": "[x, y] in sketch coordinates, mm."}
_GEO = {"type": "integer", "minimum": -2, "description": "Geometry index; -1 is the X axis, -2 the Y axis."}
_POS = {"type": "string", "enum": list(POSITIONS), "description": "Point of the geometry; edge means the whole curve."}

INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["geometry"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "body": {"type": "string", "description": "Body name or label; default: the only body, or the face's body."},
        "plane": {
            "type": "string",
            "enum": list(PLANES),
            "description": "Body origin plane; with standalone, the document origin plane.",
        },
        "standalone": {
            "type": "boolean",
            "description": "Create the sketch at document level, outside any body, on plane (e.g. a frame path); "
            "not with body or face.",
        },
        "face": {
            "type": "object",
            "additionalProperties": False,
            "required": ["object", "sub"],
            "properties": {
                "object": {"type": "string", "description": "Feature (or body) that owns the face."},
                "sub": {"type": "string", "description": 'Planar face name such as "Face6".'},
            },
        },
        "offset": {"type": "number", "description": "Offset along the sketch normal, mm."},
        "geometry": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["type"],
                "properties": {
                    "type": {"type": "string", "enum": list(GEOMETRY_FIELDS)},
                    "start": _POINT,
                    "end": _POINT,
                    "center": _POINT,
                    "corner": _POINT,
                    "at": _POINT,
                    "radius": {"type": "number", "minimum": 0},
                    "width": {"type": "number", "minimum": 0},
                    "height": {"type": "number", "minimum": 0},
                    "start_angle": {
                        "type": "number",
                        "description": "Degrees, counter-clockwise from +X (ellipse_arc: polar, from the major axis).",
                    },
                    "end_angle": {
                        "type": "number",
                        "description": "Degrees, counter-clockwise from +X (ellipse_arc: polar, from the major axis).",
                    },
                    "poles": {"type": "array", "items": _POINT, "description": "bspline control points."},
                    "through": {"type": "array", "items": _POINT, "description": "Points a cubic bspline passes through."},
                    "degree": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 25,
                        "description": "bspline degree with poles; default 3.",
                    },
                    "weights": {
                        "type": "array",
                        "items": {"type": "number"},
                        "description": "One weight per pole; default all 1.",
                    },
                    "periodic": {"type": "boolean", "description": "Closed smooth bspline; default false."},
                    "major_radius": {"type": "number", "minimum": 0},
                    "minor_radius": {"type": "number", "minimum": 0, "description": "Less than major_radius."},
                    "angle": {"type": "number", "description": "Major axis direction, degrees from +X; default 0."},
                    "construction": {
                        "type": "boolean",
                        "description": "Construction (helper) geometry: constrainable, not part of the profile.",
                    },
                },
            },
        },
        "constraints": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["type"],
                "properties": {
                    "type": {"type": "string", "enum": list(CONSTRAINT_FORMS)},
                    "geo1": _GEO,
                    "pos1": _POS,
                    "geo2": _GEO,
                    "pos2": _POS,
                    "geo3": _GEO,
                    "pos3": _POS,
                    "value": {"type": "number", "description": "Length in mm."},
                },
            },
        },
    },
}

DOC = (
    "Create a sketch in a PartDesign body, on the body's XY/XZ/YZ plane or attached to a planar face "
    "{object, sub}, optionally offset along its normal. Geometry: line {start, end}; circle {center, radius}; "
    "arc {center, radius, start_angle, end_angle} in degrees counter-clockwise; rectangle {corner, width, height}, "
    "which becomes 4 lines (bottom, right, top, left) already joined, horizontal and vertical; bspline with "
    "poles [[x, y], ...] (control points, at least degree + 1; optional degree, default 3, and weights) or through "
    "[[x, y], ...] (a smooth cubic curve through the points), both optionally periodic (closed); ellipse {center, "
    "major_radius, minor_radius, angle} (angle: major axis from +X, degrees, default 0); ellipse_arc {center, "
    "major_radius, minor_radius, angle, start_angle, end_angle} (start and end angles are polar: degrees "
    "counter-clockwise from the major axis, the direction of the arc's end points seen from the center); point "
    "{at}. Any geometry takes construction: true to be a helper that constraints use but the profile leaves out. "
    "Example of a smooth closed profile: {type: bspline, through: [[0, 0], [20, 5], [30, 20], [10, 25]], periodic: "
    "true}. Positions: start and end of a line, arc, ellipse_arc or bspline (on a periodic bspline both are the "
    "same point, where the curve starts); center of a circle, arc, ellipse "
    "or ellipse_arc; a point is start. The bspline control points are not separate geometry (show them with "
    "Sketcher's internal geometry command to drag them). Geometry indices "
    "count those lines in order; -1 is the X axis, -2 the Y axis, and geo -1 pos start is the origin. "
    "Constraints use geo1/pos1, geo2/pos2, geo3/pos3 (pos: start, end, center, edge) and value in mm: coincident, "
    "horizontal, vertical, distance, distance_x, distance_y, radius, diameter, equal, parallel, perpendicular, "
    "tangent, symmetric (about line geo3 or point geo3/pos3), point_on_object (point geo1/pos1 on the line, curve "
    "or axis geo2; pos2 is edge or left out, e.g. a circle center on the X axis: geo1 0, pos1 center, geo2 -1), "
    "fix (block a whole geometry) and lock (hold a point where it is). An arc needs different start and end "
    "angles less than 360 degrees apart. The result maps sketch geometry and constraint indices to the request "
    "and gives the sketch axes in body coordinates. With standalone: true the sketch is at document level, outside "
    "any body (e.g. a path for frame profiles), on the XY/XZ/YZ origin plane with the same axes as a body plane; "
    "it needs plane and takes no body or face; its axes are global and its body is null."
)


def register(registry):
    registry.register("sketch.create", DOC, INPUT, create, mutating=True)
