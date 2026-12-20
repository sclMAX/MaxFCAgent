# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.page, view, projection_group, dimension, section, text and balloon: drawings of the model on template pages."""

import glob
import math
import os
import time

import FreeCAD as App
import Part

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .describe import _global_shape
from .document import DOCUMENT_PARAM

PAGE = "TechDraw::DrawPage"
PART_VIEW = "TechDraw::DrawViewPart"

# Template file names under Mod/TechDraw/Templates, by standard: {size} and {orientation} are filled in.
_TEMPLATES = {"iso": "ISO/{size}_{orientation}_ISO5457_minimal.svg", "asme": "ASME/{size}_{orientation}.svg"}
_DEFAULT_SIZE = {"iso": "A4", "asme": "ANSIA"}

# View directions as FreeCAD's standard views: the direction points from the model towards the viewer.
DIRECTIONS = {
    "front": (0, -1, 0),
    "rear": (0, 1, 0),
    "top": (0, 0, 1),
    "bottom": (0, 0, -1),
    "right": (1, 0, 0),
    "left": (-1, 0, 0),
    "iso": (1, -1, 1),
}
PROJECTIONS = (
    "Front", "Rear", "Top", "Bottom", "Left", "Right",
    "FrontTopLeft", "FrontTopRight", "FrontBottomLeft", "FrontBottomRight",
)
_PROJECTION_TYPES = {"first_angle": "First angle", "third_angle": "Third angle"}


def _templates_dir():
    return os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates")


def _sizes(standard, orientation):
    pattern = _TEMPLATES[standard].format(size="*", orientation=orientation)
    prefix, suffix = pattern.split("*")
    paths = glob.glob(os.path.join(_templates_dir(), pattern))
    return sorted(os.path.basename(p)[len(os.path.basename(prefix)):-len(suffix)] for p in paths)


def page(params):
    doc = refs.find_document(params.get("document"))
    standard = params.get("standard", "iso")
    orientation = params.get("orientation", "landscape").capitalize()
    size = params.get("size", _DEFAULT_SIZE[standard])
    options = _sizes(standard, orientation)
    if size not in options:  # only a template FreeCAD ships: a size naming a path would load any SVG (S3)
        raise ToolError(
            INVALID_PARAMS,
            "params.size: no %s %s template of size %r; sizes: %s" % (standard, orientation.lower(), size, ", ".join(options)),
            {"path": "params.size", "options": options},
        )
    relative = _TEMPLATES[standard].format(size=size, orientation=orientation)
    path = os.path.join(_templates_dir(), relative)
    new_page = doc.addObject(PAGE, "Page")
    template = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
    template.Template = path
    new_page.Template = template
    fields = params.get("fields", {})
    if fields:
        texts = dict(template.EditableTexts)
        for name in fields:
            if name not in texts:
                raise ToolError(
                    INVALID_PARAMS,
                    "params.fields.%s: the template has no field %r; fields: %s" % (name, name, ", ".join(sorted(texts))),
                    {"path": "params.fields." + name, "options": sorted(texts)},
                )
        texts.update(fields)
        template.EditableTexts = texts
    return {
        "name": new_page.Name,
        "label": new_page.Label,
        "template": relative,
        "width": fmt.num(template.Width.Value),
        "height": fmt.num(template.Height.Value),
        "fields": dict(template.EditableTexts),
    }


def find_page(doc, ref, path="params.page"):
    return refs.find_object(doc, ref, path, PAGE, "page")


def _sources(doc, names):
    if not names:
        raise ToolError(INVALID_PARAMS, "params.objects: give at least one object", {"path": "params.objects"})
    sources = []
    for index, name in enumerate(names):
        path = "params.objects[%d]" % index
        obj = refs.find_object(doc, name, path)
        shape = getattr(obj, "Shape", None)
        if not hasattr(shape, "isNull") or shape.isNull():
            raise ToolError(
                BAD_REFERENCE, "%s: %s has no shape to draw (a body, feature or part)" % (path, obj.Name), {"path": path}
            )
        sources.append(obj)
    return sources


def _direction(value, path="params.direction"):
    if isinstance(value, str):
        if value not in DIRECTIONS:
            raise ToolError(
                INVALID_PARAMS,
                "%s: %r is not a view direction; give one of %s or [x, y, z]" % (path, value, ", ".join(DIRECTIONS)),
                {"path": path, "options": list(DIRECTIONS)},
            )
        value = DIRECTIONS[value]
    if len(value) != 3:
        raise ToolError(INVALID_PARAMS, "%s: give [x, y, z], got %r" % (path, value), {"path": path})
    if math.sqrt(sum(c * c for c in value)) < 1e-9:
        raise ToolError(INVALID_PARAMS, "%s: must not be the zero vector" % path, {"path": path})
    return App.Vector(*value).normalize()


def _place(view, owner, params):
    """Scale and position: a given scale is fixed (Custom); the position defaults to the page centre."""
    if "scale" in params:
        view.ScaleType = "Custom"
        view.Scale = params["scale"]
    template = owner.Template
    view.X = params.get("x", template.Width.Value / 2 if template else 0)
    view.Y = params.get("y", template.Height.Value / 2 if template else 0)


def _placed(view, owner):
    return {
        "name": view.Name,
        "label": view.Label,
        "page": owner.Name,
        "scale": fmt.num(view.Scale),
        "x": fmt.num(view.X.Value),
        "y": fmt.num(view.Y.Value),
    }


def _x_direction(direction):
    """The view's horizontal axis that keeps global Z up (Z x direction); along Z, the global X."""
    x_axis = App.Vector(0, 0, 1).cross(direction)
    return App.Vector(1, 0, 0) if x_axis.Length < 1e-9 else x_axis.normalize()


def view(params):
    doc = refs.find_document(params.get("document"))
    owner = find_page(doc, params["page"])
    sources = _sources(doc, params["objects"])
    direction = _direction(params.get("direction", "front"))
    new_view = doc.addObject("TechDraw::DrawViewPart", "View")
    owner.addView(new_view)
    new_view.Source = sources
    new_view.Direction = direction
    new_view.XDirection = _x_direction(direction)
    _place(new_view, owner, params)
    return dict(_placed(new_view, owner), direction=fmt.vec(direction))


def projection_group(params):
    doc = refs.find_document(params.get("document"))
    owner = find_page(doc, params["page"])
    sources = _sources(doc, params["objects"])
    projections = params.get("projections", ["Front", "Top", "Right"])
    if "Front" not in projections:
        raise ToolError(
            INVALID_PARAMS,
            "params.projections: must include Front, the view the others are projected from",
            {"path": "params.projections", "options": list(PROJECTIONS)},
        )
    if len(set(projections)) != len(projections):
        raise ToolError(INVALID_PARAMS, "params.projections: has duplicates", {"path": "params.projections"})
    direction = _direction(params.get("direction", "front"))
    group = doc.addObject("TechDraw::DrawProjGroup", "ProjGroup")
    owner.addView(group)
    group.Source = sources
    if "projection_type" in params:
        group.ProjectionType = _PROJECTION_TYPES[params["projection_type"]]
    ordered = ["Front"] + [p for p in projections if p != "Front"]
    items = [(name, group.addProjection(name)) for name in ordered]
    group.Anchor.Direction = direction
    group.Anchor.XDirection = _x_direction(direction)
    _place(group, owner, params)
    result = _placed(group, owner)
    result["projection_type"] = group.ProjectionType
    result["views"] = [{"name": item.Name, "projection": name} for name, item in items]
    return result


_DIMENSION_TYPES = {
    "distance_x": "DistanceX",
    "distance_y": "DistanceY",
    "distance": "Distance",
    "radius": "Radius",
    "diameter": "Diameter",
    "angle": "Angle",
}
# Other distance types to suggest when a distance measures zero.
_ZERO_HINTS = {
    "distance_x": "nothing to measure along X in this view (e.g. a vertical edge); use distance_y or distance",
    "distance_y": "nothing to measure along Y in this view (e.g. a horizontal edge); use distance_x or distance",
    "distance": "the references coincide in this view; use distance_x or distance_y, or other references",
}
_TOLERANCE = 1e-4  # mm, between projected 3D points and the view's 2D geometry


def _kind(element):
    """vertex, line, circle (or arc) or other, for a 3D edge or vertex."""
    if not hasattr(element, "Curve"):
        return "vertex"
    return {"Part::GeomLine": "line", "Part::GeomCircle": "circle"}.get(element.Curve.TypeId, "other")


def _dimension_refs(doc, kind, given):
    """(object, sub, 3D element in global coordinates) per ref, checked against the dimension type."""
    need = "one edge, or two vertices, straight edges or circles"
    if kind in ("radius", "diameter"):
        count, allowed, need = 1, ("circle",), "one circular edge"
    elif kind == "angle":
        count, allowed, need = 2, ("line",), "two straight edges"
    elif len(given) == 1:
        count, allowed = 1, ("line", "circle", "other")
    else:
        count, allowed = 2, ("vertex", "line", "circle", "other")
    if len(given) != count:
        raise ToolError(
            INVALID_PARAMS, "params.refs: a %s dimension needs %s, got %d refs" % (kind, need, len(given)),
            {"path": "params.refs"},
        )
    resolved = []
    for index, ref in enumerate(given):
        path = "params.refs[%d]" % index
        obj, sub, element = _element(doc, ref, path)
        element_kind = _kind(element)
        if element_kind not in allowed:
            raise ToolError(
                INVALID_PARAMS,
                "%s: %s.%s is a %s; a %s dimension needs %s" % (path, obj.Name, sub, element_kind, kind, need),
                {"path": path},
            )
        resolved.append((obj, sub, element))
    return resolved


def _indexed(getter):
    """The view's visible 2D edges or vertices, by index, until the getter raises."""
    items = []
    while True:
        try:
            items.append(getter(len(items)))
        except Exception:
            return items


_HLR_TIMEOUT_MS = 60000  # one budget for every wait of a tool call


def _wait_for_hlr(deadline):
    """With the GUI up, a part view computes its hidden-line removal in a Qt worker thread and swaps its geometry in
    when the thread's QFutureWatcher delivers ``finished`` (DrawViewPart::onHlrFinished); until then the view has
    no edges, or the previous ones. Wait for the worker threads, then deliver only those future call-out events, so
    no other queued event (a user click, another tool call) runs inside this tool call. Headless, HLR runs inline.

    Python cannot reach the view's own future, so this waits for Qt's whole global pool, which other workbenches
    can use too; ``deadline`` (time.monotonic()) bounds all the waits of one call together."""
    if not App.GuiUp:
        return
    from PySide import QtCore

    remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
    if not QtCore.QThreadPool.globalInstance().waitForDone(remaining_ms):
        raise ToolError(
            EXECUTION_ERROR,
            "background work in FreeCAD (TechDraw hidden lines, or another workbench's task) is still running "
            "after %d s, so the view's edges are not ready; try again when FreeCAD is idle" % (_HLR_TIMEOUT_MS // 1000),
        )
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.FutureCallOut)


class _Projection:
    """Maps 3D edges and vertices to a part view's visible 2D edges and vertices."""

    def __init__(self, part_view):
        deadline = time.monotonic() + _HLR_TIMEOUT_MS / 1000
        _wait_for_hlr(deadline)  # DrawViewPart::execute skips a recompute while an earlier HLR result is pending
        part_view.recompute()
        _wait_for_hlr(deadline)
        self.view = part_view
        self.edges = _indexed(part_view.getEdgeByIndex)
        self.vertices = _indexed(part_view.getVertexByIndex)
        # The projection is orthographic: 2D = (p . x_axis, p . y_axis) + offset; read the axes off projectPoint.
        base = part_view.projectPoint(App.Vector())
        columns = [part_view.projectPoint(u) - base for u in (App.Vector(1, 0, 0), App.Vector(0, 1, 0), App.Vector(0, 0, 1))]
        self.x_axis = App.Vector(*[c.x for c in columns])
        self.y_axis = App.Vector(*[c.y for c in columns])
        self.origin = base + self._centre(part_view)
        self.offset = base - self.origin

    def _centre(self, part_view):
        """The view's centre in its own axes, as TechDraw centres the drawing (DrawViewPart::makeGeometryForShape):
        the middle of the sources' exact bounding box in the view's axes. TechDraw measures a copy without the mesh;
        getGeometricCenter measures the sources with the mesh the GUI makes to display them, so on a curved face
        (a fillet) its centre is off by thousandths to hundredths of a mm and nothing would map."""
        shapes = [_global_shape(o) for o in list(part_view.Source) + list(part_view.XSource)]
        shapes = [s for s in shapes if s is not None and not s.isNull()]
        if not shapes:
            return App.Vector()
        sight = self.x_axis.cross(self.y_axis)
        rows = [self.x_axis, self.y_axis, sight]
        to_view = App.Matrix(*[c for row in rows for c in (row.x, row.y, row.z, 0)], 0, 0, 0, 1)
        box = Part.Compound(shapes).transformed(to_view).optimalBoundingBox(False, False)
        return App.Vector(box.Center.x, box.Center.y, 0)

    def point(self, p):
        q = self.view.projectPoint(p) - self.origin
        return App.Vector(q.x, q.y, 0)

    @staticmethod
    def _same(a, b):
        return (a - b).Length < _TOLERANCE

    def vertex(self, p):
        target = self.point(p)
        for index, vertex in enumerate(self.vertices):
            if self._same(App.Vector(vertex.Point.x, vertex.Point.y, 0), target):
                return "Vertex%d" % index
        return None

    def _ends(self, edge):
        return [App.Vector(v.Point.x, v.Point.y, 0) for v in edge.Vertexes]

    def edge(self, element):
        """The view's 2D edge for a 3D edge (for one the view splits, the piece at its midpoint), or None."""
        pieces = self.pieces(element)
        if not pieces:
            return None
        middle = Part.Vertex(self.point(element.valueAt((element.FirstParameter + element.LastParameter) / 2)))
        return "Edge%d" % next((i for i in pieces if self.edges[i].distToShape(middle)[0] < _TOLERANCE), pieces[0])

    def pieces(self, element):
        """Indexes of the 2D edges that draw the whole 3D edge, or [] when it is hidden (even partly) or end-on."""
        ends = [self.point(v.Point) for v in element.Vertexes]
        closed = len(ends) < 2 or self._same(ends[0], ends[-1])
        if _kind(element) == "circle":
            centre = self.point(element.Curve.Center)
            for index, edge in enumerate(self.edges):
                curve = edge.Curve
                if curve.TypeId != "Part::GeomCircle" or abs(curve.Radius - element.Curve.Radius) > _TOLERANCE:
                    continue
                if not self._same(App.Vector(curve.Center.x, curve.Center.y, 0), centre):
                    continue
                if closed or self._ends_match(ends, self._ends(edge)):
                    return [index]
            return self._curve_pieces(element, ends, closed)  # not face-on: an ellipse, or a line seen edge-on
        if _kind(element) != "line":
            return self._curve_pieces(element, ends, closed)
        if closed:
            return []
        middle = self.point(element.valueAt((element.FirstParameter + element.LastParameter) / 2))
        for index, edge in enumerate(self.edges):
            if self._ends_match(ends, self._ends(edge)) and edge.distToShape(Part.Vertex(middle))[0] < _TOLERANCE:
                return [index]
        return []

    def _on_projection(self, element, point):
        """Whether a 2D point lies on the projection of a 3D edge: the 3D edge meets the line of sight through it."""
        sight = self.x_axis.cross(self.y_axis)
        lifted = self.x_axis * (point.x - self.offset.x) + self.y_axis * (point.y - self.offset.y)
        box = element.BoundBox
        lifted = lifted + sight * (box.Center - lifted).dot(sight)
        reach = sight * (box.DiagonalLength + 1)
        return element.distToShape(Part.LineSegment(lifted - reach, lifted + reach).toShape())[0] < _TOLERANCE

    def _curve_pieces(self, element, ends, closed, samples=7):
        """The 2D edges lying on the projection of a curved 3D edge, when together they draw all of it.

        HLR splits a projected curve where its visibility could change (a circle seen at an angle comes back as two
        or three arcs of an ellipse), so each piece must lie on the projection, every piece end must be an end of the
        projected edge or shared with another piece (no hidden gap), and every projected sample must be drawn.
        Projected geometry is exact here (spike: pieces lie within 1e-14 mm), so the tolerance stays _TOLERANCE."""
        span = element.LastParameter - element.FirstParameter
        projected = [self.point(element.valueAt(element.FirstParameter + span * i / (samples - 1))) for i in range(samples)]
        corners = [self.point(App.Vector(x, y, z)) for x in (element.BoundBox.XMin, element.BoundBox.XMax)
                   for y in (element.BoundBox.YMin, element.BoundBox.YMax) for z in (element.BoundBox.ZMin, element.BoundBox.ZMax)]
        reach = Part.Compound([Part.Vertex(c) for c in corners]).BoundBox
        reach.enlarge(_TOLERANCE)
        pieces = []
        for index, edge in enumerate(self.edges):
            if not reach.isInside(edge.BoundBox):
                continue
            step = (edge.LastParameter - edge.FirstParameter) / 4
            if all(self._on_projection(element, edge.valueAt(edge.FirstParameter + step * i)) for i in range(5)):
                pieces.append(index)
        if not pieces:
            return []
        loose = [] if closed else [ends[0], ends[-1]]
        piece_ends = [end for i in pieces for end in self._ends(self.edges[i])]
        for end in piece_ends:
            shared = sum(self._same(end, other) for other in piece_ends) > 1
            if not shared and not any(self._same(end, free) for free in loose):
                return []
        drawn = Part.Compound([self.edges[i] for i in pieces])
        if any(drawn.distToShape(Part.Vertex(p))[0] > _TOLERANCE for p in projected):
            return []
        return pieces

    def _ends_match(self, ends, other):
        if len(other) != 2:
            return False
        a, b = ends[0], ends[-1]
        return (self._same(a, other[0]) and self._same(b, other[1])) or (
            self._same(a, other[1]) and self._same(b, other[0])
        )

    def visible_edges(self, obj):
        """Names of the 3D edges of ``obj`` that map to a visible edge of the view."""
        shape = _global_shape(obj)
        return ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges) if self.edge(e) is not None]

    def not_visible(self, path, obj, sub):
        """The bad_reference error for ``obj.sub``, naming the view and the visible edges of ``obj``; an
        execution_error when the view draws no edges at all (not computed yet, or nothing to draw)."""
        if not self.edges:
            return ToolError(
                EXECUTION_ERROR,
                "params.view: view %s has no drawn geometry yet (0 edges); check that its objects (Source) have a "
                "shape, recompute the document and, with the GUI, let FreeCAD finish drawing the view, then try again"
                % self.view.Name,
                {"path": "params.view"},
            )
        options = self.visible_edges(obj)
        listed = ", ".join(options) or "none (view %s draws %d edges, none of them %s's)" % (
            self.view.Name, len(self.edges), obj.Name)
        return ToolError(
            BAD_REFERENCE,
            "%s: %s.%s is not visible in view %s (hidden, or seen end-on); visible edges of %s: %s"
            % (path, obj.Name, sub, self.view.Name, obj.Name, listed),
            {"path": path, "options": options},
        )


def _element(doc, ref, path):
    """(object, sub, 3D edge or vertex in global coordinates) for a {object, sub} reference."""
    obj = refs.find_object(doc, ref["object"], path + ".object")
    shape = _global_shape(obj)
    if shape is None:
        raise ToolError(BAD_REFERENCE, "%s: %s has no shape" % (path, obj.Name), {"path": path + ".object"})
    sub = refs.subelement(obj, ref["sub"], path + ".sub", ("Edge", "Vertex"))
    return obj, sub, shape.getElement(sub)


def dimension(params):
    doc = refs.find_document(params.get("document"))
    part_view = refs.find_object(doc, params["view"], "params.view", PART_VIEW, "part view")
    kind = params["type"]
    resolved = _dimension_refs(doc, kind, params["refs"])
    projection = _Projection(part_view)
    view_refs, curves = [], []
    for index, (obj, sub, element) in enumerate(resolved):
        path = "params.refs[%d]" % index
        if _kind(element) == "vertex":
            sub2d = projection.vertex(element.Point)
            if sub2d is None:
                raise projection.not_visible(path, obj, sub)
            view_refs.append(sub2d)
            continue
        pieces = projection.pieces(element)
        if not pieces:
            raise projection.not_visible(path, obj, sub)
        drawn = projection.edges[pieces[0]].Curve.TypeId
        if drawn == "Part::GeomCircle" and len(resolved) > 1 and kind != "angle":
            # paired with another ref, a circle is measured at its centre, which TechDraw adds as a vertex
            sub2d = projection.vertex(element.Curve.Center)
            if sub2d is None:
                raise projection.not_visible(path, obj, sub)
        elif drawn == "Part::GeomCircle" or (drawn == "Part::GeomLine" and kind not in ("radius", "diameter")):
            sub2d = projection.edge(element)
        else:
            _refuse_curve(path, obj, sub, kind, drawn, part_view.Name, len(resolved) - len(curves))
            sub2d = None  # paired: the piece nearest the other ref, once that one is mapped
            curves.append((index, pieces))
        view_refs.append(sub2d)
    for index, pieces in curves:
        # TechDraw measures a curve to its nearest point, so pick the piece of a split curve nearest the other ref
        other = view_refs[1 - index]
        target = projection.edges[int(other[4:])] if other.startswith("Edge") else Part.Vertex(
            projection.vertices[int(other[6:])].Point)
        view_refs[index] = "Edge%d" % min(pieces, key=lambda i: projection.edges[i].distToShape(target)[0])
    owner = part_view.findParentPage()
    dim = doc.addObject("TechDraw::DrawViewDimension", "Dimension")
    dim.Type = _DIMENSION_TYPES[kind]
    dim.MeasureType = "Projected"
    dim.References2D = [(part_view, sub2d) for sub2d in view_refs]
    owner.addView(dim)
    if "x" in params and "y" in params:
        dim.X, dim.Y = params["x"], params["y"]
    else:
        default_x, default_y = _text_position(kind, projection, view_refs, part_view.getScale())
        dim.X = params.get("x", default_x)
        dim.Y = params.get("y", default_y)
    dim.recompute()
    value = dim.getRawValue()
    if kind in _ZERO_HINTS and abs(value) < _TOLERANCE:
        raise ToolError(INVALID_PARAMS, "params.type: %s measures 0: %s" % (kind, _ZERO_HINTS[kind]), {"path": "params.type"})
    return {
        "name": dim.Name,
        "label": dim.Label,
        "view": part_view.Name,
        "type": kind,
        "value": fmt.num(value),
        "view_refs": view_refs,
        "x": fmt.num(dim.X.Value),
        "y": fmt.num(dim.Y.Value),
    }


def _refuse_curve(path, obj, sub, kind, drawn, view_name, count):
    """An edge not drawn as a line or circle (an ellipse, a B-spline), or not as a circle for radius and diameter.

    TechDraw measures such a curve only paired with a vertex, straight edge or circle, to its nearest point (the T7
    spike: alone it is invalid, and an ellipse's radius is not the circle's). ``count`` is the number of refs
    that are not such curves: 1 means it is alone or paired with another such curve, which was not checked."""
    shape = {"Part::GeomLine": "a straight line"}.get(drawn, "an ellipse" if "Ellipse" in drawn else "a curve")
    if kind in ("radius", "diameter"):
        reason = "TechDraw cannot measure its %s there; use a view that sees it face-on (along its axis)" % kind
    elif count == 1:
        reason = "TechDraw cannot measure a %s along it; pair it with another ref (a vertex, a straight edge or a " \
                 "circle) to measure to its nearest point" % kind
    else:
        return
    raise ToolError(
        INVALID_PARAMS, "%s: %s.%s is drawn as %s in view %s; %s" % (path, obj.Name, sub, shape, view_name, reason),
        {"path": path},
    )


_DIM_GAP = 8.0  # mm on the page between the drawing and a dimension's text


def _text_position(kind, projection, view_refs, scale):
    """Where a dimension's text goes, outside the drawing, so dimensions do not all sit on the view centre.

    Dimension X/Y are mm on the page from the view centre, +Y up: the view's unscaled 2D coordinates times the
    scale (QGIViewDimension draws them with no further scaling).
    """
    shapes = [
        projection.edges[int(s[4:])] if s.startswith("Edge") else Part.Vertex(projection.vertices[int(s[6:])].Point)
        for s in view_refs
    ]
    drawing = Part.Compound(projection.edges).BoundBox
    gap = _DIM_GAP / scale
    if kind in ("radius", "diameter"):
        circle = shapes[0].Curve
        reach = (circle.Radius + gap) * math.sqrt(0.5)
        return (circle.Center.x + reach) * scale, (circle.Center.y + reach) * scale
    measured = Part.Compound(shapes).BoundBox
    x, y = measured.Center.x, measured.Center.y
    if kind == "distance_x":
        y = drawing.YMin - gap if y <= drawing.Center.y else drawing.YMax + gap
    elif kind == "distance_y":
        x = drawing.XMin - gap if x <= drawing.Center.x else drawing.XMax + gap
    else:  # distance or angle: beside the measured geometry, away from the drawing's centre
        away = App.Vector(x - drawing.Center.x, y - drawing.Center.y, 0)
        away = away.normalize() if away.Length > _TOLERANCE else App.Vector(0, 1, 0)
        x, y = x + away.x * gap, y + away.y * gap
    return x * scale, y * scale


SECTION_DIRECTIONS = ("right", "left", "up", "down")


def section(params):
    doc = refs.find_document(params.get("document"))
    base = refs.find_object(doc, params["view"], "params.view", PART_VIEW, "part view")
    origin = params.get("origin")
    if origin is not None and len(origin) != 3:
        raise ToolError(INVALID_PARAMS, "params.origin: give [x, y, z], got %r" % (origin,), {"path": "params.origin"})
    base.recompute()
    origin = App.Vector(*origin) if origin is not None else base.getGeometricCenter()
    # The section's axes as TechDraw's DrawViewSection::getCSFromBase for a named SectionDirection, which the
    # section command applies with setCSFromBase (not exposed to Python): "right" looks towards the base view's
    # right, so the section's Direction (towards the viewer) is the base's left; up = Direction x XDirection.
    toward = App.Vector(base.Direction).normalize()
    right = App.Vector(base.XDirection).normalize()
    up = toward.cross(right)
    name = params["direction"].capitalize()
    normal, x_direction = {
        "Right": (-right, toward), "Left": (right, -toward), "Up": (-up, right), "Down": (up, right)
    }[name]
    owner = base.findParentPage()
    cut = doc.addObject("TechDraw::DrawViewSection", "Section")
    owner.addView(cut)
    cut.BaseView = base
    cut.Source = base.Source
    cut.SectionOrigin = origin
    cut.SectionDirection = name
    cut.Direction = normal
    cut.SectionNormal = normal
    cut.XDirection = x_direction
    cut.SectionSymbol = params.get("symbol", "A")
    if "scale" not in params:  # as the section command: the base view's scale
        cut.ScaleType = base.ScaleType
        cut.Scale = base.Scale
    _place(cut, owner, params)
    result = _placed(cut, owner)
    result.update(base=base.Name, symbol=cut.SectionSymbol, normal=fmt.vec(normal), origin=fmt.vec(origin))
    return result


def text(params):
    doc = refs.find_document(params.get("document"))
    owner = find_page(doc, params["page"])
    note = doc.addObject("TechDraw::DrawViewAnnotation", "Text")
    owner.addView(note)
    note.Text = params["text"].split("\n")
    if "size" in params:
        note.TextSize = params["size"]
    _place(note, owner, params)
    result = _placed(note, owner)
    del result["scale"]
    result["lines"] = list(note.Text)
    return result


_BALLOON_OFFSET = 20.0  # mm on the page between the anchor and the default bubble, as the balloon command


def balloon(params):
    doc = refs.find_document(params.get("document"))
    part_view = refs.find_object(doc, params["view"], "params.view", PART_VIEW, "part view")
    obj, sub, element = _element(doc, params["anchor"], "params.anchor")
    projection = _Projection(part_view)
    if _kind(element) == "vertex":
        point, visible = element.Point, projection.vertex(element.Point)
    else:  # a line at its midpoint, a circle at a point on it
        point = element.valueAt((element.FirstParameter + element.LastParameter) / 2)
        visible = projection.edge(element)
    if visible is None:
        raise projection.not_visible("params.anchor", obj, sub)
    # OriginX/OriginY and X/Y are view coordinates: mm from the view centre, unscaled, +Y up (QGSPage::createBalloon
    # maps the click to the view, divides by its scale and inverts Y), the same as _Projection.point.
    origin = projection.point(point)
    offset = _BALLOON_OFFSET / part_view.getScale()
    owner = part_view.findParentPage()
    bubble = doc.addObject("TechDraw::DrawViewBalloon", "Balloon")
    bubble.SourceView = part_view
    bubble.OriginX = origin.x
    bubble.OriginY = origin.y
    bubble.X = params.get("x", origin.x + offset)
    bubble.Y = params.get("y", origin.y + offset)
    if "text" in params:
        bubble.Text = params["text"]
    else:  # the page's next balloon number, as DrawPage::getNextBalloonIndex
        bubble.Text = str(owner.NextBalloonIndex)
        owner.NextBalloonIndex = owner.NextBalloonIndex + 1
    owner.addView(bubble)
    return {
        "name": bubble.Name,
        "label": bubble.Label,
        "page": owner.Name,
        "view": part_view.Name,
        "text": bubble.Text,
        "origin": [fmt.num(origin.x), fmt.num(origin.y)],
        "x": fmt.num(bubble.X.Value),
        "y": fmt.num(bubble.Y.Value),
    }


_REF_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["object", "sub"],
    "properties": {
        "object": {"type": "string", "description": "Object with a shape, e.g. a Body."},
        "sub": {"type": "string", "description": "3D element: EdgeN or VertexN."},
    },
}


def _placement_schema():
    return {
        "scale": {"type": "number", "minimum": 0, "description": "Drawing scale, > 0 (2 draws twice the size)."},
        "x": {"type": "number", "description": "Centre on the page, mm from the left; default: the page centre."},
        "y": {"type": "number", "description": "Centre on the page, mm from the bottom; default: the page centre."},
    }


_DIRECTION_SCHEMA = {
    "type": ["string", "array"],
    "items": {"type": "number"},
    "description": "Looking from: %s, or a vector [x, y, z] from the model towards the viewer. Default front."
    % ", ".join(DIRECTIONS),
}


def _view_schema(extra, required=("page", "objects")):
    properties = {
        "document": DOCUMENT_PARAM,
        "page": {"type": "string", "description": "Page name or label (techdraw.page)."},
        "objects": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Objects to draw: bodies, features or parts.",
        },
        "direction": _DIRECTION_SCHEMA,
    }
    properties.update(_placement_schema())
    properties.update(extra)
    return {"type": "object", "additionalProperties": False, "required": list(required), "properties": properties}


def register(registry):
    registry.register(
        "techdraw.page",
        "Create a TechDraw drawing page from a template: standard iso (A0-A4 landscape, A4 portrait) or asme "
        "(ANSIA-ANSIE, Arch_A-...), landscape or portrait, and title block fields (title, creator, scale, ...). The result lists the fields "
        "and the page size in mm.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "document": DOCUMENT_PARAM,
                "standard": {"type": "string", "enum": list(_TEMPLATES), "description": "Default iso."},
                "size": {"type": "string", "description": "Sheet size: A4, A3, ... (iso) or ANSIA, ANSIB, ... (asme)."},
                "orientation": {"type": "string", "enum": ["landscape", "portrait"], "description": "Default landscape."},
                "fields": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": 'Title block texts by field name, e.g. {"title": "Plate"}.',
                },
            },
        },
        page,
        mutating=True,
    )
    registry.register(
        "techdraw.view",
        "Draw objects on a TechDraw page as one 2D view from a direction (front, top, right, iso, ... or a "
        "vector), with a scale and a position on the page.",
        _view_schema({}),
        view,
        mutating=True,
    )
    registry.register(
        "techdraw.projection_group",
        "Draw objects on a TechDraw page as a projection group of orthographic views (Front, Top, Right, ...) "
        "in first or third angle projection. direction says where the Front view looks from.",
        _view_schema(
            {
                "projections": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(PROJECTIONS)},
                    "description": "Views of the group, Front included; default Front, Top, Right.",
                },
                "projection_type": {
                    "type": "string",
                    "enum": list(_PROJECTION_TYPES),
                    "description": "Default: the FreeCAD preference (first angle unless changed).",
                },
            }
        ),
        projection_group,
        mutating=True,
    )
    registry.register(
        "techdraw.dimension",
        "Dimension a TechDraw part view (techdraw.view, or a projection group view). refs are 3D edges/vertices "
        "of the model (names from shape.topology); the tool maps them to the view's visible 2D geometry. "
        "distance_x/distance_y/distance: one edge, or two refs (vertices, straight edges or circles; a circle "
        "paired with another ref is measured at its centre). An edge the view draws as an ellipse (a circle seen "
        "at an angle) or a B-spline is measured only paired with another ref, to its nearest point. "
        "radius/diameter: one circular edge. angle: two straight edges. value is the true size in mm (degrees for "
        "angle), whatever the view scale. The text goes outside the drawing; x and/or y move it.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["view", "type", "refs"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "view": {"type": "string", "description": "Part view name or label."},
                "type": {"type": "string", "enum": list(_DIMENSION_TYPES)},
                "refs": {
                    "type": "array",
                    "items": _REF_SCHEMA,
                    "description": "3D edges/vertices to dimension, e.g. [{\"object\": \"Body\", \"sub\": \"Edge7\"}].",
                },
                "x": {"type": "number", "description": "Text position, mm on the page right of the view centre."},
                "y": {"type": "number", "description": "Text position, mm on the page above the view centre."},
            },
        },
        dimension,
        mutating=True,
    )
    section_properties = {
        "document": DOCUMENT_PARAM,
        "view": {"type": "string", "description": "Part view to cut, name or label (a section can be cut again)."},
        "direction": {
            "type": "string",
            "enum": list(SECTION_DIRECTIONS),
            "description": "Which way the cut looks, relative to the base view: right looks towards the view's right "
            "(the cut plane is vertical in the view), up towards its top (horizontal plane).",
        },
        "origin": {
            "type": "array",
            "items": {"type": "number"},
            "description": "3D point [x, y, z] the cut plane passes through; default the centre of the view's objects.",
        },
        "symbol": {"type": "string", "description": "Section letter on the cut line and the view, default A."},
    }
    section_properties.update(_placement_schema())
    section_properties["scale"] = dict(section_properties["scale"], description="Drawing scale, > 0; default the base view's.")
    registry.register(
        "techdraw.section",
        "Cut a TechDraw part view with a plane and draw the section as a new view (A-A) on the same page. The plane "
        "passes through origin, square to direction; normal is the section view's direction (towards the viewer).",
        {"type": "object", "additionalProperties": False, "required": ["view", "direction"], "properties": section_properties},
        section,
        mutating=True,
    )
    registry.register(
        "techdraw.text",
        "Put free text (a note) on a TechDraw page; each line of text is a line of the note.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["page", "text"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "page": {"type": "string", "description": "Page name or label."},
                "text": {"type": "string", "description": "The text; newlines separate lines."},
                "x": _placement_schema()["x"],
                "y": _placement_schema()["y"],
                "size": {"type": "number", "minimum": 0, "description": "Font size in mm; default the preference."},
            },
        },
        text,
        mutating=True,
    )
    registry.register(
        "techdraw.balloon",
        "Add an item balloon to a TechDraw part view, its arrow on a 3D edge or vertex of the model (names from "
        "shape.topology) mapped to the view: a straight edge at its midpoint, a circle at a point on it. text "
        "defaults to the page's next balloon number (1, 2, ...). x, y and the result's origin are view "
        "coordinates: mm from the view centre, true size (not scaled), +y up.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["view", "anchor"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "view": {"type": "string", "description": "Part view name or label."},
                "anchor": dict(_REF_SCHEMA, description="3D edge/vertex the arrow points at, e.g. {\"object\": \"Body\", \"sub\": \"Edge7\"}."),
                "text": {"type": "string", "description": "Balloon text; default the next number."},
                "x": {"type": "number", "description": "Bubble centre, view x; default 20 mm on the page right of the anchor."},
                "y": {"type": "number", "description": "Bubble centre, view y; default 20 mm on the page above the anchor."},
            },
        },
        balloon,
        mutating=True,
    )
