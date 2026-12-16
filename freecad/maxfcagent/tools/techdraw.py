# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.page, techdraw.view and techdraw.projection_group: drawings of the model on template pages."""

import glob
import math
import os

import FreeCAD as App

from .. import fmt, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM

PAGE = "TechDraw::DrawPage"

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
