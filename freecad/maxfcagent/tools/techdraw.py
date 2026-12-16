# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.page, techdraw.view, techdraw.projection_group and techdraw.dimension: drawings of the model on template pages."""

import glob
import math
import os

import FreeCAD as App
import Part

from .. import fmt, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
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
    relative = _TEMPLATES[standard].format(size=size, orientation=orientation)
    path = os.path.join(_templates_dir(), relative)
    if not os.path.isfile(path):
        options = _sizes(standard, orientation)
        raise ToolError(
            INVALID_PARAMS,
            "params.size: no %s %s template of size %r; sizes: %s" % (standard, orientation.lower(), size, ", ".join(options)),
            {"path": "params.size", "options": options},
        )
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


def view(params):
    doc = refs.find_document(params.get("document"))
    owner = find_page(doc, params["page"])
    sources = _sources(doc, params["objects"])
    direction = _direction(params.get("direction", "front"))
    new_view = doc.addObject("TechDraw::DrawViewPart", "View")
    owner.addView(new_view)
    new_view.Source = sources
    new_view.Direction = direction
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
        count, allowed = 2, ("vertex", "line", "circle")
    if len(given) != count:
        raise ToolError(
            INVALID_PARAMS, "params.refs: a %s dimension needs %s, got %d refs" % (kind, need, len(given)),
            {"path": "params.refs"},
        )
    resolved = []
    for index, ref in enumerate(given):
        path = "params.refs[%d]" % index
        obj = refs.find_object(doc, ref["object"], path + ".object")
        shape = _global_shape(obj)
        if shape is None:
            raise ToolError(BAD_REFERENCE, "%s: %s has no shape" % (path, obj.Name), {"path": path + ".object"})
        sub = refs.subelement(obj, ref["sub"], path + ".sub", ("Edge", "Vertex"))
        element = shape.getElement(sub)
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


class _Projection:
    """Maps 3D edges and vertices to a part view's visible 2D edges and vertices."""

    def __init__(self, part_view):
        part_view.recompute()
        self.view = part_view
        self.origin = part_view.projectPoint(part_view.getGeometricCenter())
        self.edges = _indexed(part_view.getEdgeByIndex)
        self.vertices = _indexed(part_view.getVertexByIndex)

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
                    return "Edge%d" % index
            return None
        if closed:
            return None
        middle = self.point(element.valueAt((element.FirstParameter + element.LastParameter) / 2))
        for index, edge in enumerate(self.edges):
            if self._ends_match(ends, self._ends(edge)) and edge.distToShape(Part.Vertex(middle))[0] < _TOLERANCE:
                return "Edge%d" % index
        return None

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


def dimension(params):
    doc = refs.find_document(params.get("document"))
    part_view = refs.find_object(doc, params["view"], "params.view", PART_VIEW, "part view")
    kind = params["type"]
    resolved = _dimension_refs(doc, kind, params["refs"])
    projection = _Projection(part_view)
    view_refs = []
    for index, (obj, sub, element) in enumerate(resolved):
        if _kind(element) == "vertex":
            sub2d = projection.vertex(element.Point)
        elif _kind(element) == "circle" and len(resolved) > 1 and kind != "angle":
            # paired with another ref, a circle is measured at its centre, which TechDraw adds as a vertex
            sub2d = projection.vertex(element.Curve.Center) if projection.edge(element) else None
        else:
            sub2d = projection.edge(element)
        if sub2d is None:
            path = "params.refs[%d]" % index
            options = projection.visible_edges(obj)
            raise ToolError(
                BAD_REFERENCE,
                "%s: %s.%s is not visible in view %s (hidden, or seen end-on); visible edges of %s: %s"
                % (path, obj.Name, sub, part_view.Name, obj.Name, ", ".join(options) or "none"),
                {"path": path, "options": options},
            )
        view_refs.append(sub2d)
    owner = part_view.findParentPage()
    dim = doc.addObject("TechDraw::DrawViewDimension", "Dimension")
    dim.Type = _DIMENSION_TYPES[kind]
    dim.MeasureType = "Projected"
    dim.References2D = [(part_view, sub2d) for sub2d in view_refs]
    owner.addView(dim)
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
        "paired with another ref is measured at its centre). radius/diameter: one circular edge. angle: two "
        "straight edges. value is the true size in mm (degrees for angle), whatever the view scale.",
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
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["object", "sub"],
                        "properties": {
                            "object": {"type": "string", "description": "Object with a shape, e.g. a Body."},
                            "sub": {"type": "string", "description": "3D element: EdgeN or VertexN."},
                        },
                    },
                    "description": "3D edges/vertices to dimension, e.g. [{\"object\": \"Body\", \"sub\": \"Edge7\"}].",
                },
            },
        },
        dimension,
        mutating=True,
    )
