# SPDX-License-Identifier: LGPL-3.0-only
"""sketch.create: a sketch on a body plane or a face, with geometry and constraints; sketch.diagnose: its state."""

import math

import FreeCAD as App
import Part
import Sketcher

from .. import executor, fmt, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .limits import SKETCH_SIDES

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
    "rectangle": ("width", "height"),
    "bspline": (),
    "ellipse": ("center", "major_radius", "minor_radius"),
    "ellipse_arc": ("center", "major_radius", "minor_radius", "start_angle", "end_angle"),
    "point": ("at",),
    "arc_3points": ("points",),
    "circle_3points": ("points",),
    "ellipse_3points": ("points",),
    "hyperbola_arc": ("center", "major_radius", "minor_radius", "start_angle", "end_angle"),
    "parabola_arc": ("focus", "vertex", "start_angle", "end_angle"),
    "polyline": ("points",),
    "rectangle_3points": ("points",),
    "rectangle_3points_center": ("points",),
    "regular_polygon": ("center", "sides"),
    "slot": ("start", "end", "radius"),
    "arc_slot": ("center", "radius", "start_angle", "end_angle", "width"),
}
OPTIONAL_FIELDS = {
    "rectangle": ("corner", "center", "rounded", "frame"),
    "bspline": ("poles", "through", "degree", "weights", "periodic"),
    "ellipse": ("angle",),
    "ellipse_arc": ("angle",),
    "hyperbola_arc": ("angle",),
    "polyline": ("closed", "segments"),
    "rectangle_3points": ("rounded", "frame"),
    "rectangle_3points_center": ("rounded", "frame"),
    "regular_polygon": ("corner", "radius", "angle"),
    "arc_slot": ("flat",),
}
_POINT_FIELDS = ("start", "end", "center", "corner", "at", "focus", "vertex")
_POSITIVE_FIELDS = ("radius", "width", "height", "major_radius", "minor_radius", "rounded")
_RECTANGLE_SIDES = ("bottom", "right", "top", "left")
_RECTANGLE_CORNERS = ("bottom_left", "bottom_right", "top_right", "top_left")
# Polyline segment kinds after the first: the constraint joining it to the segment before, and the turn of its
# start direction from that segment's end direction (+1 a quarter turn left, -1 right).
_SEGMENTS = {"line": ("Coincident", None), "tangent_arc": ("Tangent", 0), "left_arc": ("Perpendicular", 1),
             "right_arc": ("Perpendicular", -1)}
_CONFUSION = 1e-7  # Precision::Confusion, the GUI tools' tolerance
_Z = App.Vector(0, 0, 1)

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
# Constraint types built by extra_constraints, shared by sketch.create and sketch.edit: Angle (degrees) and
# SnellsLaw (n2/n1).
EXTRA_FORMS = {
    "angle": ("Angle", [("geo1", "value"), ("geo1", "geo2", "value")]),
    "snell": ("SnellsLaw", [("geo1", "pos1", "geo2", "pos2", "geo3", "value")]),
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


def _points(item, path, count=None, least=None):
    points = [_xy(p, "%s.points[%d]" % (path, i)) for i, p in enumerate(item["points"])]
    if count is not None and len(points) != count:
        raise _invalid("%s.points" % path, "needs exactly %d points, got %d" % (count, len(points)))
    if least is not None and len(points) < least:
        raise _invalid("%s.points" % path, "needs at least %d points, got %d" % (least, len(points)))
    return points


def _circle_through(points, path):
    """The circle through 3 points, with the sketch normal."""
    try:
        circle = Part.Circle(*points)
    except Part.OCCError:
        raise _invalid("%s.points" % path, "the 3 points are on one line (or two are the same); no circle passes through them")
    return Part.Circle(circle.Center, _Z, circle.Radius)


def _arc_3points(points, path):
    """Sketcher_Create3PointArc: through ``points`` [end, through, end], always counter-clockwise."""
    circle = _circle_through(points, path)
    first, through, last = (math.atan2(p.y - circle.Center.y, p.x - circle.Center.x) for p in points)
    if min(first, last) < through < max(first, last):
        start, end = min(first, last), max(first, last)
    else:
        start, end = max(first, last), min(first, last) + 2 * math.pi
    return Part.ArcOfCircle(circle, start, end)


def _ellipse_3points(points, path):
    """Sketcher_CreateEllipseBy3Points: the ends of one axis, then a point on the rim (de la Hire); equal radii
    give a circle, as in the GUI."""
    first, second, rim = points
    if (second - first).Length < _CONFUSION:
        raise _invalid("%s.points" % path, "the first 2 points, the ends of an axis, are the same point")
    center = (first + second) / 2
    radius = (second - center).Length
    axis = (second - center) / radius
    along = (rim - center).dot(axis)
    across = rim - center - axis * along
    if across.Length < _CONFUSION:
        raise _invalid("%s.points[2]" % path, "is on the line through the first 2 points; no ellipse with that axis "
                       "passes through it")
    if abs(along) >= radius - _CONFUSION:
        raise _invalid("%s.points[2]" % path, "must lie between the first 2 points, measured along their axis, or "
                       "no ellipse with that axis passes through it")
    other = across.Length / math.sqrt(1 - (along / radius) ** 2)
    if abs(other - radius) < _CONFUSION:
        return Part.Circle(center, _Z, radius)
    if other > radius:
        axis, radius, other = across / across.Length, other, radius
    return Part.Ellipse(center + axis * radius, center + App.Vector(-axis.y, axis.x, 0) * other, center)


def _hyperbola_arc(item, center, path):
    """Sketcher_CreateHyperbolic_Arc: the branch on the major axis, between polar angles from the centre."""
    major, minor = item["major_radius"], item["minor_radius"]
    limit = math.degrees(math.atan2(minor, major))
    polar = {}
    for field in ("start_angle", "end_angle"):
        polar[field] = (item[field] + 180) % 360 - 180
        if not -limit < polar[field] < limit:
            raise _invalid(
                "%s.%s" % (path, field),
                "must be between -%.6g and %.6g degrees from the major axis, inside the asymptotes of this "
                "hyperbola; for the other branch add 180 to angle" % (limit, limit),
            )
    if polar["end_angle"] <= polar["start_angle"]:
        raise _invalid("%s.end_angle" % path, "must be greater than start_angle; the arc runs counter-clockwise")
    angle = math.radians(item.get("angle", 0))
    axis = App.Vector(math.cos(angle), math.sin(angle), 0)
    normal = App.Vector(-axis.y, axis.x, 0)
    hyperbola = Part.Hyperbola(center + axis * major, center + normal * minor, center)
    span = [math.atanh(major * math.tan(math.radians(polar[f])) / minor) for f in ("start_angle", "end_angle")]
    return Part.ArcOfHyperbola(hyperbola, *span)


def _parabola_arc(item, focus, vertex, path):
    """Sketcher_CreateParabolic_Arc: between polar angles about the focus, from the axis (vertex to focus)."""
    focal = (focus - vertex).Length
    if focal < _CONFUSION:
        raise _invalid(path, "focus and vertex are the same point")
    polar = {}
    for field in ("start_angle", "end_angle"):
        polar[field] = item[field] % 360
        if min(polar[field], 360 - polar[field]) < 1e-9:
            raise _invalid(
                "%s.%s" % (path, field), "points along the axis, where the parabola is at infinity; use 0 < angle < 360"
            )
    if polar["end_angle"] <= polar["start_angle"]:
        raise _invalid(
            "%s.end_angle" % path,
            "must be greater than start_angle (both taken in 0..360); the arc runs counter-clockwise and cannot "
            "cross the axis at 0",
        )
    # A point at polar angle t about the focus has parameter u = 2 f cot(t / 2); u falls as t grows.
    span = [2 * focal / math.tan(math.radians(polar[f]) / 2) for f in ("end_angle", "start_angle")]
    return Part.ArcOfParabola(Part.Parabola(focus, vertex, _Z), *span)


def _polyline_arc(start, end, direction, path):
    """An arc from ``start`` leaving along ``direction`` to ``end`` (DrawSketchHandlerPolyLine.getArcCenter),
    stored counter-clockwise: the arc, its points at ``start`` and ``end``, and the direction it reaches ``end`` in."""
    chord = end - start
    side = direction.cross(chord).z
    if abs(side) < _CONFUSION * chord.Length:
        raise _invalid(path, "the end point is on the line of the arc's start direction, so no arc reaches it; "
                       "use a line")
    normal = App.Vector(-direction.y, direction.x, 0) * math.copysign(1, side)
    radius = chord.Length ** 2 / (2 * chord.dot(normal))
    center = start + normal * radius
    angles = [math.atan2(p.y - center.y, p.x - center.x) for p in (start, end)]
    radial = (end - center) / radius
    if side > 0:
        return _arc(center, radius, *angles), 1, 2, App.Vector(-radial.y, radial.x, 0)
    return _arc(center, radius, angles[1], angles[0]), 2, 1, App.Vector(radial.y, -radial.x, 0)


def _polyline(item, path, first):
    """DrawSketchHandlerPolyLine: segments joined end to start by a coincident constraint; an arc segment (Arc
    mode) leaves the end of the segment before it tangent or perpendicular to it, held by that constraint. A
    first arc has no segment before it: its directions are taken from +X, with no constraint."""
    closed = item.get("closed", False)
    points = _points(item, path, least=3 if closed else 2)
    ends = points + points[:1] if closed else points
    for i in range(1, len(ends)):
        if ends[i].isEqual(ends[i - 1], 1e-9):
            raise _invalid("%s.points[%d]" % (path, i % len(points)), "is the same as the point before it")
    count = len(ends) - 1
    kinds = item.get("segments", ["line"] * count)
    if len(kinds) != count:
        raise _invalid("%s.segments" % path, "needs one entry per segment: expected %d, got %d" % (count, len(kinds)))
    geos, cons = [], []
    direction, end_pos = App.Vector(1, 0, 0), None
    for k in range(count):
        start, end = ends[k], ends[k + 1]
        kind, turn = _SEGMENTS[kinds[k]]
        if turn is None:
            geometry, start_pos, next_pos, next_direction = Part.LineSegment(start, end), 1, 2, end - start
            next_direction = next_direction / next_direction.Length
        else:
            leave = direction if turn == 0 else App.Vector(-turn * direction.y, turn * direction.x, 0)
            geometry, start_pos, next_pos, next_direction = _polyline_arc(
                start, end, leave, "%s.segments[%d]" % (path, k)
            )
        if k:
            cons.append(Sketcher.Constraint(kind, first + k - 1, end_pos, first + k, start_pos))
        else:
            first_pos = start_pos
        geos.append((geometry, "segments[%d]" % k, False))
        direction, end_pos = next_direction, next_pos
    if closed:
        cons.append(Sketcher.Constraint("Coincident", first + count - 1, end_pos, first, first_pos))
    return geos, cons


def _rectangle_corners(item, points, path, kind):
    """Corners counter-clockwise, the angles at corners 2 and 1, the GUI construction method and the index
    of the corner given second (the 3-point tools swap corners 2 and 4 to keep them counter-clockwise)."""
    if kind in ("rectangle_3points", "rectangle_3points_center"):
        p1, p2, p3 = _points(item, path, count=3)
        turn = (p2 - p1).cross(p3 - p1).z
        if abs(turn) < _CONFUSION * max(1.0, (p2 - p1).Length * (p3 - p1).Length):
            what = "corners" if kind == "rectangle_3points" else "points"
            raise _invalid("%s.points" % path, "the 3 %s are on one line (or two are the same)" % what)
        if kind == "rectangle_3points_center":
            # CenterAnd3Points: the center, a corner, then a corner next to it; the others are mirrored.
            method = "center_three_points"
            if turn > 0:
                corners, second = [p2, p3, p1 * 2 - p2, p1 * 2 - p3], 1
            else:
                corners, second = [p2, p1 * 2 - p3, p1 * 2 - p2, p3], 3
        elif turn > 0:
            corners, second, method = [p1, p2, p3, p1 + p3 - p2], 1, "three_points"
        else:
            corners, second, method = [p1, p1 + p3 - p2, p3, p2], 3, "three_points"
        a, b = corners[0] - corners[1], corners[2] - corners[1]
        angle123 = math.acos(max(-1.0, min(1.0, a.dot(b) / (a.Length * b.Length))))
        return corners, angle123, math.pi - angle123, method, second
    if ("corner" in item) == ("center" in item):
        if "corner" not in item:
            fields = GEOMETRY_FIELDS[kind] + OPTIONAL_FIELDS[kind] + ("construction",)
            raise _invalid("%s.corner" % path, "is required for rectangle, or center (fields: %s)" % ", ".join(fields))
        raise _invalid(path, "give exactly one of corner or center")
    w, h = item["width"], item["height"]
    if "corner" in item:
        x, y, method = points["corner"].x, points["corner"].y, "diagonal"
    else:
        x, y, method = points["center"].x - w / 2, points["center"].y - h / 2, "center"
    corners = [App.Vector(x, y, 0), App.Vector(x + w, y, 0), App.Vector(x + w, y + h, 0), App.Vector(x, y + h, 0)]
    return corners, math.pi / 2, math.pi / 2, method, 1


def _arc(center, radius, start, end):
    while end <= start:
        end += 2 * math.pi
    return Part.ArcOfCircle(Part.Circle(center, _Z, radius), start, end)


def _rectangle(item, points, path, kind, first):
    """DrawSketchHandlerRectangle.createShape: outer lines, rounded corners, frame and helper geometry.

    Returns ``[(geometry, name, helper)]`` (helpers are always construction) and the constraints.
    """
    c, a123, a412, method, second = _rectangle_corners(item, points, path, kind)
    radius, thickness = item.get("rounded", 0), item.get("frame", 0)
    if "frame" in item and abs(thickness) < _CONFUSION:
        raise _invalid("%s.frame" % path, "must not be 0: > 0 frames outside the rectangle, < 0 inside")
    u, v = c[1] - c[0], c[3] - c[0]
    length, width = u.Length, v.Length
    u, v = u / length, v / width
    angle = math.atan2(u.y, u.x)
    # Rounded corner set-backs along the sides at corners 2/4 (k1) and 1/3 (k2).
    k1, k2 = radius / math.tan(a123 / 2), radius / math.tan(a412 / 2)
    if radius and k1 + k2 >= min(length, width) - _CONFUSION:
        raise _invalid(
            "%s.rounded" % path,
            "must be less than %.6g, or the shorter sides vanish" % (radius * min(length, width) / (k1 + k2)),
        )
    rounded_frame = 0.0
    frame = []
    if thickness:
        oblique = thickness / math.sin(a412)
        frame = [c[0] - (u + v) * oblique, c[1] + (u - v) * oblique, c[2] + (u + v) * oblique, c[3] - (u - v) * oblique]
        if radius:
            rounded_frame = max(radius + thickness, 0.0)
        scale = rounded_frame / radius if radius else 0.0
        if min(length, width) + 2 * oblique - (k1 + k2) * scale < _CONFUSION:
            raise _invalid("%s.frame" % path, "leaves no opening inside the rectangle; use a thinner frame")
    geos, cons = [], []

    def add(geometry, name, helper=False):
        geos.append((geometry, name, helper))
        return first + len(geos) - 1

    def constrain(kind_name, *args):
        cons.append(Sketcher.Constraint(kind_name, *args))

    def outline(corners, set_back1, set_back2, arc_radius, prefix):
        for side in range(4):
            a, b = corners[side], corners[(side + 1) % 4]
            direction = (b - a) / (b - a).Length
            back_a, back_b = (set_back2, set_back1) if side % 2 == 0 else (set_back1, set_back2)
            add(Part.LineSegment(a + direction * back_a, b - direction * back_b), prefix + _RECTANGLE_SIDES[side])
        if arc_radius:
            end = angle - math.pi / 2
            b1, b2 = (u + v) / (u + v).Length, (u - v) / (u - v).Length
            # The arc centres lie on the corner bisectors, L = radius / sin(half corner angle) from the corner.
            l1, l2 = arc_radius / math.sin(a123 / 2), arc_radius / math.sin(a412 / 2)
            centers = [corners[0] + b1 * l2, corners[1] - b2 * l1, corners[2] - b1 * l2, corners[3] + b2 * l1]
            spans = [
                (end - math.pi + a412, end),
                (end, end - math.pi - a123),
                (end + a412, end - math.pi),
                (end - math.pi, end - a123),
            ]
            for corner in range(4):
                add(_arc(centers[corner], arc_radius, *spans[corner]), "%s%s_arc" % (prefix, _RECTANGLE_CORNERS[corner]))
            return centers
        return None

    def coincidences(g):
        for side in range(4):
            constrain("Coincident", g + side, 2, g + (side + 1) % 4, 1)

    def tangencies(g):
        for side in range(4):
            constrain("Tangent", g + side, 1, g + 4 + side, 2)
            constrain("Tangent", g + side, 2, g + 4 + (side + 1) % 4, 1)

    square = abs(angle) < _CONFUSION and abs(a123 - math.pi / 2) < _CONFUSION

    def alignment(g, last=True):
        # The GUI also uses Horizontal/Vertical for a 3-point parallelogram whose first side is horizontal,
        # which would pull its slanted sides upright; such a parallelogram gets Parallel here.
        if square:
            constrain("Horizontal", g)
            constrain("Horizontal", g + 2)
            constrain("Vertical", g + 1)
            if last:
                constrain("Vertical", g + 3)
        else:
            constrain("Parallel", g, g + 2)
            constrain("Parallel", g + 1, g + 3)
            if g != first:
                constrain("Parallel", first, g)
                if last:
                    constrain("Parallel", first + 1, g + 1)
            elif abs(a123 - math.pi / 2) < _CONFUSION:
                constrain("Perpendicular", first, first + 1)

    def links(starts, start_pos, ends_at, names):
        """Construction lines from ``starts`` to the frame corners, joined and kept perpendicular."""
        g = first + len(geos)
        for corner in range(4):
            add(Part.LineSegment(starts[corner], frame[corner]), "%s_link" % _RECTANGLE_CORNERS[corner], True)
        for corner in range(4):
            constrain("Coincident", g + corner, 1, names[corner], start_pos)
            constrain("Coincident", g + corner, 2, ends_at + corner, 1)
        for corner in range(3):
            constrain("Perpendicular", g + corner, g + corner + 1)

    arc_centers = outline(c, k1, k2, radius, "")
    if thickness:
        outline(frame, k1 * scale, k2 * scale, rounded_frame, "frame_")

    def point(at, name):
        return add(Part.Point(at), name, True)

    if radius:
        tangencies(first)
        alignment(first)
        for corner in range(3):
            constrain("Equal", first + 4 + corner, first + 5 + corner)
        if thickness:
            inner = first + 8
            if rounded_frame < _CONFUSION:
                coincidences(inner)
                if abs(radius + thickness) < _CONFUSION:
                    for corner in range(4):
                        constrain("Coincident", inner + corner, 1, first + 4 + corner, 3)
                else:
                    alignment(inner)
                    links(arc_centers, 3, inner, [first + 4 + corner for corner in range(4)])
            else:
                tangencies(inner)
                for corner in range(4):
                    constrain("Coincident", first + 4 + corner, 3, inner + 4 + corner, 3)
                alignment(inner, last=False)
        # The GUI pins the rounded corners with construction points at the sharp corners.
        if method in ("three_points", "center_three_points"):
            one = point(c[0], "bottom_left_point")
            two = point(c[second], "%s_point" % _RECTANGLE_CORNERS[second])
            pins = [(two, second - 1), (two, second), (one, 0), (one, 3)]
            if method == "three_points":
                three = point(c[2], "top_right_point")
                pins += [(three, 1), (three, 2)]
            for p, side in pins[:2]:
                constrain("PointOnObject", p, 1, first + side)
            if method == "center_three_points":
                middle = point((c[0] + c[2]) / 2, "center")
                constrain("Symmetric", first + 2, 1, first, 1, middle, 1)
            for p, side in pins[2:]:
                constrain("PointOnObject", p, 1, first + side)
        elif method == "center":
            one = point(c[2], "top_right_point")
            middle = point((c[0] + c[2]) / 2, "center")
            constrain("Symmetric", first + 2, 1, first, 1, middle, 1)
            constrain("PointOnObject", one, 1, first + 1)
            constrain("PointOnObject", one, 1, first + 2)
        else:
            one = point(c[0], "bottom_left_point")
            two = point(c[2], "top_right_point")
            for p, side in ((one, 0), (one, 3), (two, 1), (two, 2)):
                constrain("PointOnObject", p, 1, first + side)
    else:
        coincidences(first)
        alignment(first)
        if thickness:
            coincidences(first + 4)
            alignment(first + 4)
            links(c, 1, first + 4, [first + corner for corner in range(4)])
        if method in ("center", "center_three_points"):
            middle = point((c[0] + c[2]) / 2, "center")
            constrain("Symmetric", first + 2, 1, first, 1, middle, 1)
    return geos, cons


def _regular_polygon(item, points, path, first):
    """ProfileLib.RegularPolygon.makeRegularPolygon, which Sketcher_CreateRegularPolygon runs."""
    if ("corner" in item) == ("radius" in item):
        raise _invalid(path, "give exactly one of corner or radius")
    if "angle" in item and "corner" in item:
        raise _invalid("%s.angle" % path, "is used only with radius; corner already sets the first corner")
    center, sides = points["center"], item["sides"]
    if "corner" in item:
        offset = points["corner"] - center
        if offset.Length < _CONFUSION:
            raise _invalid("%s.corner" % path, "is the center; the polygon has no size")
    else:
        angle = math.radians(item.get("angle", 0))
        offset = App.Vector(math.cos(angle), math.sin(angle), 0) * item["radius"]
    step = 2 * math.pi / sides
    corners = [
        center + App.Vector(
            math.cos(step * i) * offset.x - math.sin(step * i) * offset.y,
            math.cos(step * i) * offset.y + math.sin(step * i) * offset.x,
            0,
        )
        for i in range(sides)
    ]
    geos = [(Part.LineSegment(corners[i], corners[(i + 1) % sides]), "sides[%d]" % i, False) for i in range(sides)]
    geos.append((Part.Circle(center, _Z, offset.Length), "circumcircle", True))
    cons = [Sketcher.Constraint("Coincident", first + i, 2, first + (i + 1) % sides, 1) for i in range(sides)]
    cons += [Sketcher.Constraint("Equal", first, first + i) for i in range(1, sides)]
    cons += [Sketcher.Constraint("PointOnObject", first + i, 2, first + sides) for i in range(sides)]
    return geos, cons


def _slot(points, radius, path, first):
    """DrawSketchHandlerSlot: two end arcs and two lines, tangent, the arcs equal."""
    start, end = points["start"], points["end"]
    if (end - start).Length < _CONFUSION:
        raise _invalid(path, "start and end are the same point; a slot needs two different centers")
    angle = math.atan2(end.y - start.y, end.x - start.x)
    arc1 = _arc(start, radius, math.pi / 2 + angle, 1.5 * math.pi + angle)
    arc2 = _arc(end, radius, 1.5 * math.pi + angle, math.pi / 2 + angle)
    geos = [
        (arc1, "start_arc", False),
        (arc2, "end_arc", False),
        (Part.LineSegment(arc1.StartPoint, arc2.EndPoint), "left", False),
        (Part.LineSegment(arc1.EndPoint, arc2.StartPoint), "right", False),
    ]
    cons = [
        Sketcher.Constraint("Tangent", first, 1, first + 2, 1),
        Sketcher.Constraint("Tangent", first, 2, first + 3, 1),
        Sketcher.Constraint("Tangent", first + 1, 2, first + 2, 2),
        Sketcher.Constraint("Tangent", first + 1, 1, first + 3, 2),
        Sketcher.Constraint("Equal", first, first + 1),
    ]
    return geos, cons


def _arc_slot(item, center, path, first):
    """DrawSketchHandlerArcSlot: Sketcher_CreateArcSlot (round ends) or Sketcher_CreateRectangleSlot (flat)."""
    start, end = _span(item, path, "two circles")
    radius, half = item["radius"], item["width"] / 2
    if half >= radius - _CONFUSION:
        raise _invalid("%s.width" % path, "must be less than %.6g (twice radius), or the inner side vanishes" % (2 * radius))
    outer, inner = _arc(center, radius + half, start, end), _arc(center, radius - half, start, end)
    if item.get("flat", False):
        geos = [
            (outer, "outer", False),
            (Part.LineSegment(outer.StartPoint, inner.StartPoint), "start_side", False),
            (Part.LineSegment(outer.EndPoint, inner.EndPoint), "end_side", False),
            (inner, "inner", False),
        ]
        cons = [
            Sketcher.Constraint("Perpendicular", first, first + 1),
            Sketcher.Constraint("Perpendicular", first, first + 2),
            Sketcher.Constraint("Coincident", first, 1, first + 1, 1),
            Sketcher.Constraint("Coincident", first, 2, first + 2, 1),
            Sketcher.Constraint("Coincident", first, 3, first + 3, 3),
            Sketcher.Constraint("Coincident", first + 3, 1, first + 1, 2),
            Sketcher.Constraint("Coincident", first + 3, 2, first + 2, 2),
        ]
        return geos, cons
    ends = [center + App.Vector(math.cos(a), math.sin(a), 0) * radius for a in (start, end)]
    geos = [
        (outer, "outer", False),
        (_arc(ends[0], half, start + math.pi, start + 2 * math.pi), "start_cap", False),
        (_arc(ends[1], half, end, end + math.pi), "end_cap", False),
        (inner, "inner", False),
    ]
    cons = [
        Sketcher.Constraint("Coincident", first, 3, first + 3, 3),
        Sketcher.Constraint("Tangent", first + 3, 2, first + 2, 2),
        Sketcher.Constraint("Tangent", first + 3, 1, first + 1, 1),
        Sketcher.Constraint("Tangent", first, 2, first + 2, 1),
        Sketcher.Constraint("Tangent", first, 1, first + 1, 2),
    ]
    return geos, cons


def build_geometry(items):
    """Part geometry, its source map, its construction flags and the helper constraints of each shape."""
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
        helpers = set()
        shape = None
        if kind in ("rectangle", "rectangle_3points", "rectangle_3points_center"):
            shape = _rectangle(item, points, path, kind, first)
        elif kind == "regular_polygon":
            shape = _regular_polygon(item, points, path, first)
        elif kind == "slot":
            shape = _slot(points, item["radius"], path, first)
        elif kind == "arc_slot":
            shape = _arc_slot(item, points["center"], path, first)
        elif kind == "polyline":
            shape = _polyline(item, path, first)
        if shape is not None:
            for geo, name, helper in shape[0]:
                if helper:
                    helpers.add(len(geometry))
                geometry.append(geo)
                geometry_map.append("%s.%s" % (source, name))
            constraints += [(c, source) for c in shape[1]]
        elif kind == "arc_3points":
            geometry.append(_arc_3points(_points(item, path, count=3), path))
            geometry_map.append(source)
        elif kind == "circle_3points":
            geometry.append(_circle_through(_points(item, path, count=3), path))
            geometry_map.append(source)
        elif kind == "ellipse_3points":
            geometry.append(_ellipse_3points(_points(item, path, count=3), path))
            geometry_map.append(source)
        elif kind == "hyperbola_arc":
            geometry.append(_hyperbola_arc(item, points["center"], path))
            geometry_map.append(source)
        elif kind == "parabola_arc":
            geometry.append(_parabola_arc(item, points["focus"], points["vertex"], path))
            geometry_map.append(source)
        elif kind == "line":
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
        else:
            geometry.append(Part.Point(points["at"]))
            geometry_map.append(source)
        flag = item.get("construction", False)
        construction += [flag or g in helpers for g in range(first, len(geometry))]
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
        source = "constraints[%d]" % index
        if kind in EXTRA_FORMS:
            built += [(c, source) for c in extra_constraints(item, count, path)]
            continue
        sketcher_type, forms = CONSTRAINT_FORMS[kind]
        form = _matched_form(item, kind, forms, path)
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
        if kind == "lock":
            point = _point(geometry, args[0], args[1], path)
            built.append((Sketcher.Constraint("DistanceX", args[0], args[1], point.x), source))
            built.append((Sketcher.Constraint("DistanceY", args[0], args[1], point.y), source))
        else:
            built.append((Sketcher.Constraint(sketcher_type, *args), source))
    return built


def extra_constraints(item, count, path):
    """The Sketcher constraints of an angle or snell item; snell adds the GUI's coincident and point on boundary."""
    kind = item["type"]
    sketcher_type, forms = EXTRA_FORMS[kind]
    form = _matched_form(item, kind, forms, path)
    for field in form:
        if field.startswith("geo") and not -2 <= item[field] < count:
            raise _invalid(
                "%s.%s" % (path, field),
                "geometry index %d out of range (0..%d; -1 is the X axis, -2 the Y axis)" % (item[field], count - 1),
            )
    geos = [item[f] for f in form if f.startswith("geo")]
    if kind == "angle":
        return [Sketcher.Constraint(sketcher_type, *geos, math.radians(item["value"]))]
    if item["value"] <= 0:
        raise _invalid("%s.value" % path, "the ratio n2/n1 must be > 0")
    first, second, boundary = geos
    pos1, pos2 = POSITIONS[item["pos1"]], POSITIONS[item["pos2"]]
    return [
        Sketcher.Constraint("Coincident", first, pos1, second, pos2),
        Sketcher.Constraint("PointOnObject", first, pos1, boundary),
        Sketcher.Constraint(sketcher_type, first, pos1, second, pos2, boundary, float(item["value"])),
    ]


def _matched_form(item, kind, forms, path):
    """The form of ``forms`` whose fields are exactly those of ``item`` ("edge" positions left out)."""
    given = {f for f in item if f != "type" and item[f] != "edge"}
    form = next((f for f in forms if set(f) == given), None)
    if form is None:
        raise _form_error(path, kind, forms, item, given)
    return form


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
                    "focus": _POINT,
                    "vertex": _POINT,
                    "points": {
                        "type": "array",
                        "items": _POINT,
                        "description": "arc_3points [start, through, end]; circle_3points 3 points; ellipse_3points "
                        "[axis end, axis end, rim point]; polyline vertices; rectangle_3points 3 corners; "
                        "rectangle_3points_center [center, corner, next corner].",
                    },
                    "closed": {"type": "boolean", "description": "polyline: join the last point to the first."},
                    "segments": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(_SEGMENTS)},
                        "description": "polyline: one kind per segment (default all line); an arc leaves the "
                        "segment before it tangent, or perpendicular to its left or right.",
                    },
                    "radius": {"type": "number", "minimum": 0},
                    "width": {"type": "number", "minimum": 0},
                    "height": {"type": "number", "minimum": 0},
                    "rounded": {"type": "number", "minimum": 0, "description": "Rectangle corner radius, mm."},
                    "frame": {
                        "type": "number",
                        "description": "Rectangle frame thickness, mm: > 0 a second rectangle outside, < 0 inside.",
                    },
                    "sides": {"type": "integer", "minimum": 3, "maximum": SKETCH_SIDES, "description": "regular_polygon sides."},
                    "flat": {"type": "boolean", "description": "arc_slot with flat (radial) ends; default round."},
                    "start_angle": {
                        "type": "number",
                        "description": "Degrees, counter-clockwise from +X (ellipse_arc, hyperbola_arc: polar from the "
                        "major axis; parabola_arc: polar about the focus from the axis).",
                    },
                    "end_angle": {
                        "type": "number",
                        "description": "Degrees, counter-clockwise from +X (ellipse_arc, hyperbola_arc: polar from the "
                        "major axis; parabola_arc: polar about the focus from the axis).",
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
                    "angle": {
                        "type": "number",
                        "description": "Major axis direction (regular_polygon: first corner direction), degrees "
                        "from +X; default 0.",
                    },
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
                    "type": {"type": "string", "enum": list(CONSTRAINT_FORMS) + list(EXTRA_FORMS)},
                    "geo1": _GEO,
                    "pos1": _POS,
                    "geo2": _GEO,
                    "pos2": _POS,
                    "geo3": _GEO,
                    "pos3": _POS,
                    "value": {"type": "number", "description": "Length in mm; angle in degrees; snell n2/n1."},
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
    "{at}. The other Sketcher tools give what the GUI tool gives, with its helper constraints, mapped as "
    "geometry[i].<part>: arc_3points {points: [start, through, end]} and circle_3points {points: 3 points}, the "
    "curve only (arcs are kept counter-clockwise, so on a clockwise start-through-end the arc's start is the "
    "given end); ellipse_3points {points: [axis end, other axis end, rim point]}, the ellipse only (that axis "
    "is major or minor, whichever the rim point gives; equal radii give a circle; the rim point must lie "
    "between the axis ends, measured along the axis); hyperbola_arc {center, major_radius, minor_radius, angle, "
    "start_angle, end_angle} on the branch "
    "along the major axis, angles polar from the major axis as for ellipse_arc and inside the asymptotes "
    "(+-atan(minor/major)), start < end; parabola_arc {focus, vertex, start_angle, end_angle}, angles polar about "
    "the focus, counter-clockwise from the axis (vertex to focus direction), 0 < start < end < 360 (the vertex is "
    "at 180); Sketcher keeps a parabola arc clockwise about the focus, so its start is the end_angle point. The "
    "hyperbola and parabola foci and axes are not separate geometry (as for ellipses); center of a "
    "hyperbola_arc is its center, of a parabola_arc its vertex. polyline {points, closed, segments}: segments[k] "
    "joined end to start by coincident constraints; closed adds the segment back to the first point; segments "
    "gives one kind per segment (default all line): line, or an arc to the next point that leaves the end of the "
    "segment before it tangent (tangent_arc, held by a tangent constraint) or perpendicular to its left or right "
    "(left_arc, right_arc, held by a perpendicular constraint); a first arc takes its direction from +X (left: "
    "+Y) with no constraint; arcs are stored counter-clockwise, so a clockwise arc starts at its far point. "
    "rectangle also takes center instead of "
    "corner (adds a construction center point, symmetric), rounded: corner radius (an oblong: 4 lines and 4 "
    "arcs <corner>_arc tangent and equal, plus construction points at the sharp corners, e.g. "
    "bottom_left_point, top_right_point, that pin them; less than half the shorter side) and frame: thickness "
    "of a second rectangle (frame_bottom, ...; > 0 outside, < 0 inside) offset all round, held by construction "
    "<corner>_link lines (with rounded, the inner corners are rounded with radius rounded + frame, or sharp "
    "when that is 0 or less). rectangle_3points {points: 3 corners, rounded, frame}: the first side goes from "
    "corner 1 to 2, the third point sets the other side; a parallelogram when the angle at corner 2 is not 90 "
    "(sides parallel; perpendicular when it is 90, horizontal and vertical when the first side also points along "
    "+X). rectangle_3points_center {points: [center, corner, a corner next to it], rounded, frame}: the other "
    "corners mirrored through the center, a construction center point held symmetric, otherwise as "
    "rectangle_3points (with rounded, construction points at corners 1 and 2 and the center). "
    "regular_polygon {center, sides >= 3, corner (first corner) or radius (circumradius) with angle (first "
    "corner direction, default 0)}: sides[k] joined and equal, corners on a construction circumcircle. slot "
    "{start, end, radius}: arcs start_arc and end_arc centred on start and end, lines left and right, tangent, "
    "arcs equal. arc_slot {center, radius, start_angle, end_angle, width, flat}: a slot along the arc of radius "
    "radius, counter-clockwise from start to end; outer and inner arcs joined by start_cap and end_cap arcs, or "
    "with flat: true by radial start_side and end_side lines; width < 2 radius. Each shape leaves the degrees of "
    "freedom of its own sizes and position (e.g. slot 5: two centers and radius). "
    "Any geometry takes construction: true to be a helper that constraints use but the profile leaves out. "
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
    "fix (block a whole geometry), lock (hold a point where it is), angle {geo1, value} (a line from +X, or an "
    "arc's span) or {geo1, geo2, value} (from line geo1 to line geo2), value in degrees, and snell {geo1, pos1, "
    "geo2, pos2, geo3, value} (refraction of ray geo1 into ray geo2 at their joined ends pos1/pos2 on the boundary "
    "geo3, value the ratio n2/n1 > 0; it also adds the coincident and the point on the boundary, so the three "
    "constraints map to the same item). An arc needs different start and end "
    "angles less than 360 degrees apart. The result maps sketch geometry and constraint indices to the request "
    "and gives the sketch axes in body coordinates. With standalone: true the sketch is at document level, outside "
    "any body (e.g. a path for frame profiles), on the XY/XZ/YZ origin plane with the same axes as a body plane; "
    "it needs plane and takes no body or face; its axes are global and its body is null."
)


_POSITION_NAMES = {code: name for name, code in POSITIONS.items()}
_CONSTRAINT_NAMES = {kind: name for name, (kind, _) in CONSTRAINT_FORMS.items() if kind}
_GEO_UNDEF = -2000  # Sketcher's GeoEnum::GeoUndef, an unused constraint reference
_MISSING_TOLERANCE = 1e-4  # the Validate dialog's default: Precision::Confusion * 1000


def _constraint(sketch, index):
    constraint = sketch.Constraints[index]
    entry = {"index": index}
    if constraint.Name:
        entry["name"] = constraint.Name
    entry["type"] = _CONSTRAINT_NAMES.get(constraint.Type, constraint.Type)
    entry["geometry"] = [
        {"geo": geo, "pos": _POSITION_NAMES[pos]}
        for geo, pos in (
            (constraint.First, constraint.FirstPos),
            (constraint.Second, constraint.SecondPos),
            (constraint.Third, constraint.ThirdPos),
        )
        if geo != _GEO_UNDEF
    ]
    return entry


def _solver_status(info, sketch):
    """The SketchObject::solve() result of the last solve, in its priority order."""
    if info["dof"] < 0:
        return "over_constrained"
    for key in ("conflicting", "malformed", "redundant"):
        if info[key]:
            return key
    return "failed" if "Invalid" in sketch.State else "ok"


def diagnose(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    # The Sketcher keeps the last solve's diagnostics up to date on every geometry or constraint change;
    # sketch.solve() is not called, because it marks the sketch Touched.
    info = executor.sketch_info(sketch)
    status = _solver_status(info, sketch)
    result = {"name": sketch.Name, "label": sketch.Label, "dof": info["dof"]}
    result["fully_constrained"] = info["dof"] == 0 and status in ("ok", "redundant")
    result["solver"] = status
    # Open vertices and wires come from the sketch shape, which only a recompute rebuilds.
    result["needs_recompute"] = "Touched" in sketch.State
    for key in ("conflicting", "redundant", "partially_redundant", "malformed"):
        result[key] = [_constraint(sketch, i) for i in info[key]]
    # 26.3 reports end and mid points as start, so only the geometry index is reliable.
    result["under_constrained"] = sorted({geo for geo, _ in sketch.getGeometryWithDependentParameters()})
    geometry = sketch.Geometry
    result["geometry"] = {
        "count": len(geometry),
        "construction": [i for i in range(len(geometry)) if sketch.getConstruction(i)],
        "external": len(sketch.ExternalGeo) - 2,  # ExternalGeo always holds the H and V axes first
    }
    result["open_vertices"] = [[fmt.num(p[0]), fmt.num(p[1])] for p in sketch.OpenVertices]
    # The Validate dialog's defaults: its tolerance, construction geometry ignored.
    sketch.detectMissingPointOnPointConstraints(_MISSING_TOLERANCE, False)
    missing = []
    for geo1, pos1, geo2, pos2, _ in sketch.MissingPointOnPointConstraints:
        at = sketch.getPoint(geo1, pos1)
        missing.append(
            {
                "geo1": geo1,
                "pos1": _POSITION_NAMES[pos1],
                "geo2": geo2,
                "pos2": _POSITION_NAMES[pos2],
                "at": [fmt.num(at.x), fmt.num(at.y)],
            }
        )
    result["missing_coincidences"] = missing
    # SketchAnalysis::getDegeneratedGeometries, which Python only exposes as a count.
    result["degenerate"] = [
        i
        for i, geo in enumerate(geometry)
        if not sketch.getConstruction(i) and hasattr(geo, "length") and geo.length() < _CONFUSION
    ]
    wires = sketch.Shape.Wires
    closed = sum(1 for wire in wires if wire.isClosed())
    result["wires"] = {"count": len(wires), "closed": closed}
    result["closed_profile"] = bool(wires) and closed == len(wires)
    return result


DIAGNOSE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sketch"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "sketch": {"type": "string", "description": "Sketch name or label."},
    },
}

DIAGNOSE_DOC = (
    "Read-only diagnosis of a sketch, as the Sketcher solver and its Validate dialog see it; changes nothing. "
    "Returns dof (degrees of freedom), fully_constrained, and solver: ok, redundant, conflicting, malformed, "
    "over_constrained or failed (the solve did not converge). conflicting, redundant, partially_redundant and "
    "malformed list constraints as {index (0-based, as in constraint_map), name if set, type, geometry: [{geo, "
    "pos}]}: remove one of the conflicting ones, and the redundant ones. under_constrained lists the geometry "
    "indices that can still move (FreeCAD gives no per-geometry dof count). geometry: {count, construction "
    "(indices), external (count)}. open_vertices: [x, y] of curve ends that do not meet exactly one other curve "
    "(the profile is not closed there). missing_coincidences: {geo1, pos1, geo2, pos2, at} for ends that touch "
    "within 1e-4 mm but have no coincident constraint (construction geometry ignored); add a coincident "
    "constraint. degenerate: indices of non-construction curves shorter than 1e-7 mm. wires: {count, closed} of "
    "the non-construction geometry; closed_profile is true when there is a wire and every wire is closed, as "
    "pad, pocket and revolution need. needs_recompute is true when the sketch changed since its last recompute, "
    "so open_vertices and wires are out of date. "
    'Example: {"sketch": "Sketch"}'
)


def register(registry):
    registry.register("sketch.create", DOC, INPUT, create, mutating=True)
    registry.register("sketch.diagnose", DIAGNOSE_DOC, DIAGNOSE_INPUT, diagnose)
