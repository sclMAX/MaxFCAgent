# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 7 (odd/tasks/wave7-draft.md): layers, groups, plane, styles and SVG export (T6, S8, S9, S10).

Layers and groups are document objects and work headless. The plane is never persistent (S8): draft.working_plane
computes one from geometry, in the shape of draft_common.PLACEMENT_PARAM, and draft.plane_proxy stores one as a
WorkingPlaneProxy. Styles and the annotation scale are view properties (S9): their parameters are checked first,
then they are refused without the GUI and nothing changes; user preferences are never written. The SVG export
(S10) uses Draft's get_svg and the shared safe-write rules (safe_write)."""

import re

import Draft
import FreeCAD as App
import WorkingPlane
from draftutils import groups, utils

from .. import fmt, refs
from ..errors import GUI_REQUIRED, ToolError
from . import draft_common as dc
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .safe_write import check_target, write_atomic

_Z = App.Vector(0, 0, 1)
_DRAW_STYLES = ["Solid", "Dashed", "Dotted", "Dashdot"]
_ANNOTATIONS = ("Text", "Label", "LinearDimension", "AngularDimension", "Dimension")
_VIEWS = {"top": "set_to_top", "front": "set_to_front", "side": "set_to_side"}
# Style parameter -> view property (Draft_ApplyStyle sets the same ones through the view providers).
_LAYER_STYLE = {"line_color": "LineColor", "shape_color": "ShapeColor", "line_width": "LineWidth",
                "draw_style": "DrawStyle", "transparency": "Transparency"}  # fmt: skip
_STYLE = dict(_LAYER_STYLE, text_color="TextColor", font_size="FontSize", font_name="FontName")


def _objects(doc, params, key="objects"):
    if not params[key]:
        raise dc.invalid("params." + key, "give at least one object")
    return [refs.find_object(doc, ref, "params.%s[%d]" % (key, i)) for i, ref in enumerate(params[key])]


def _typed(doc, params, key, draft_type):
    obj = refs.find_object(doc, params[key], "params." + key)
    if utils.get_type(obj) != draft_type:
        raise dc.invalid("params." + key, "%r is a %s, not a Draft %s" % (obj.Name, utils.get_type(obj), draft_type))
    return obj


def _members(obj):
    return {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, "draft_type": utils.get_type(obj),
            "members": [o.Name for o in obj.Group]}  # fmt: skip


def _to_layer(doc, layer, params):
    objects = _objects(doc, params)
    for i, obj in enumerate(objects):
        if utils.get_type(obj) in ("Layer", "LayerContainer"):
            raise dc.invalid("params.objects[%d]" % i, "%r is a layer; a layer cannot hold layers" % obj.Name)
    for obj in objects:
        layer.Proxy.addObject(layer, obj)  # also takes it out of its other layer (draftobjects/layer.py)
    return _members(layer)


def _layer(doc, params):
    # The view arguments stay None: make_layer ignores them headless, and with the GUI None keeps the preferences'.
    layer = Draft.make_layer(params.get("label"), None, None, None, None, None)
    if params.get("objects"):
        return _to_layer(doc, layer, params)
    return _members(layer)


def _layer_add(doc, params):
    return _to_layer(doc, _typed(doc, params, "layer", "Layer"), params)


def _layers(params):
    doc = refs.find_document(params.get("document"))
    return {"layers": [_members(o) for o in doc.Objects if utils.get_type(o) == "Layer"]}


def _to_group(doc, group, params):
    for obj in _objects(doc, params):
        group.addObject(obj)  # what Draft's moveToGroup does
    return _members(group)


def _group(doc, params):
    group = doc.addObject("App::DocumentObjectGroup", "Group")  # as Draft_AddNamedGroup
    if params.get("label"):
        group.Label = params["label"]
    return _to_group(doc, group, params) if params.get("objects") else _members(group)


def _group_add(doc, params):
    group = refs.find_object(doc, params["group"], "params.group")
    if not groups.is_group(group):
        raise dc.invalid("params.group", "%r is a %s, not a group (a layer takes draft.layer_add)"
                         % (group.Name, utils.get_type(group)))  # fmt: skip
    return _to_group(doc, group, params)


def _plane(doc, params):
    """The placement of the plane of ``params``: one of a face, 3 points, a point and normal, or a view."""
    sources = [k for k in ("plane", "points", "point", "view") if k in params]
    if len(sources) != 1:
        raise dc.invalid("params", "give one of plane, points, point with normal, or view; got %s"
                         % (", ".join(sources) or "none"))  # fmt: skip
    plane = WorkingPlane.PlaneBase()
    if "plane" in params:
        return dc.face_placement(doc, params["plane"])
    if "points" in params:
        if len(params["points"]) != 3:
            raise dc.invalid("params.points", "give 3 points, got %d" % len(params["points"]))
        p1, p2, p3 = (dc.vector(p, "params.points[%d]" % i) for i, p in enumerate(params["points"]))
        if (p2 - p1).cross(p3 - p1).Length < 1e-7:
            raise dc.invalid("params.points", "the 3 points are on one line; they must define a plane")
        plane.align_to_3_points(p1, p2, p3)
    elif "point" in params:
        if "normal" not in params:
            raise dc.invalid("params.normal", "give the normal of the plane through point")
        normal = dc.vector(params["normal"], "params.normal", nonzero=True)
        plane.align_to_point_and_axis(dc.vector(params["point"], "params.point"), normal)
    else:
        getattr(plane, _VIEWS[params["view"]])()
    return plane.get_placement()


def _working_plane(params):
    doc = refs.find_document(params.get("document"))
    placement = _plane(doc, params)
    normal = placement.Rotation.multVec(_Z)
    placement.Base += normal * params.get("offset", 0)
    rot = placement.Rotation
    return {"placement": fmt.placement(placement), "normal": fmt.vec(normal),
            "u": fmt.vec(rot.multVec(App.Vector(1, 0, 0))), "v": fmt.vec(rot.multVec(App.Vector(0, 1, 0)))}  # fmt: skip


def _plane_proxy(doc, params):
    return dc.created(Draft.make_working_plane_proxy(dc.placement(doc, params)), "draft.plane_proxy", "")


def _require_gui(tool):
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "%s needs the FreeCAD GUI: styles and annotation scales are view properties, "
                        "which headless FreeCADCmd does not have, so nothing was changed. Layers, groups, the plane "
                        "and the SVG export work without the GUI. Run it in FreeCAD with the GUI" % tool)  # fmt: skip


def _style_values(params, names):
    """{view property: value} of the style parameters given, checked."""
    values = {}
    for key, prop in names.items():
        if key not in params:
            continue
        value = params[key]
        if key.endswith("_color"):
            if len(value) != 3 or not all(0 <= c <= 1 for c in value):
                raise dc.invalid("params." + key, "give [red, green, blue], each from 0 to 1, got %s" % value)
            value = tuple(float(c) for c in value)
        elif key in ("line_width", "font_size"):
            dc.positive(params, key)
        values[prop] = value
    if not values:
        raise dc.invalid("params", "give at least one of %s" % ", ".join(names))
    return values


def _layer_style(doc, params):
    layer = _typed(doc, params, "layer", "Layer")
    values = _style_values(params, _LAYER_STYLE)
    _require_gui("draft.layer_style")
    for prop, value in values.items():
        setattr(layer.ViewObject, prop, value)  # the layer passes them to its objects (view_layer.py)
    return {"name": layer.Name, "style": {k: params[k] for k in _LAYER_STYLE if k in params}}


def _style(doc, params):
    objects = _objects(doc, params)
    values = _style_values(params, _STYLE)
    _require_gui("draft.style")
    applied = []
    for i, obj in enumerate(objects):
        view = getattr(obj, "ViewObject", None)
        props = [p for p in values if view is not None and p in view.PropertiesList]
        if not props:
            raise dc.invalid("params.objects[%d]" % i, "%s (%s) has none of the view properties %s"
                             % (obj.Name, obj.TypeId, ", ".join(values)))  # fmt: skip
        applied.append((obj, view, props))
    for _, view, props in applied:  # as Draft's apply_current_style: only the properties the view provider has
        for prop in props:
            setattr(view, prop, values[prop])
    return {"objects": [{"name": obj.Name, "set": props} for obj, _, props in applied]}


def _annotation_scale(doc, params):
    objects = _objects(doc, params)
    for i, obj in enumerate(objects):
        if utils.get_type(obj) not in _ANNOTATIONS:
            raise dc.invalid("params.objects[%d]" % i, "%r is a %s, not a Draft text, label or dimension"
                             % (obj.Name, utils.get_type(obj)))  # fmt: skip
    scale = dc.positive(params, "scale")
    _require_gui("draft.annotation_scale")
    for obj in objects:
        obj.ViewObject.ScaleMultiplier = scale
    return {"objects": [obj.Name for obj in objects], "scale": scale}


def _export_svg(params):
    path, overwrite = params["path"], params.get("overwrite", False)
    check_target(path, (".svg",), overwrite)
    direction = dc.vector(params.get("direction", [0, 0, 1]), "params.direction", nonzero=True)
    fill = params.get("fill", "shape color")
    if fill not in ("shape color", "none") and not re.fullmatch("#[0-9a-fA-F]{6}", fill):
        raise dc.invalid("params.fill", "give shape color, none or #rrggbb, got %r" % fill)
    for key in ("linewidth", "scale", "font_size"):
        if key in params:
            dc.positive(params, key)
    width, scale = params.get("linewidth", 0.35), params.get("scale", 1)
    objects = _objects(refs.find_document(params.get("document")), params)
    plane = WorkingPlane.PlaneBase()
    plane.align_to_point_and_axis_svg(App.Vector(), direction, 0)  # get_svg's own projection plane
    parts, box = [], App.BoundBox()
    for i, obj in enumerate(objects):
        shape = getattr(obj, "Shape", None)
        shaped = shape is not None and not shape.isNull() and not groups.is_group(obj)
        # Headless, get_svg fills the faces of an object grey whatever fill is; it honours fill for a bare shape.
        source = shape if shaped and not App.GuiUp else obj
        svg = Draft.get_svg(source, scale, width, params.get("font_size", 12), fill, direction)
        if not svg.strip():
            raise dc.invalid("params.objects[%d]" % i, "%s (%s) gives no SVG; without the GUI texts and "
                             "dimensions have none" % (obj.Name, utils.get_type(obj)))  # fmt: skip
        parts.append(svg)
        if shaped:
            box.add(shape.BoundBox)
    us, vs = [0.0], [0.0]
    if box.isValid():
        corners = [box.getPoint(k) for k in range(8)]
        us, vs = [c.dot(plane.u) for c in corners], [c.dot(plane.v) for c in corners]
    pad = width / scale  # the stroke of an edge on the border
    x, y = min(us) - pad, -max(vs) - pad  # SVG's y points down: the paths are drawn flipped by scale(1,-1)
    w, h = max(us) - min(us) + 2 * pad, max(vs) - min(vs) + 2 * pad
    text = ('<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
            'width="%smm" height="%smm" viewBox="%s %s %s %s">\n<g transform="scale(1,-1)">\n%s</g>\n</svg>\n'
            % (fmt.num(w), fmt.num(h), fmt.num(x), fmt.num(y), fmt.num(w), fmt.num(h), "".join(parts)))  # fmt: skip

    def write(temp):
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(text)

    size = write_atomic(path, write, overwrite, "draft.export_svg")
    return {"path": path, "bytes": size, "objects": [o.Name for o in objects], "direction": fmt.vec(direction),
            "size_mm": [fmt.num(w), fmt.num(h)]}  # fmt: skip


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


_NAMES = {"type": "array", "items": {"type": "string"}, "description": "Names or labels of objects, >= 1."}
_LABEL = {"type": "string", "description": "Optional label."}
_COLOR = {"type": "array", "items": {"type": "number"}, "description": "[red, green, blue], each 0 to 1."}
_POSITIVE = {"type": "number", "description": "> 0."}
_VIEW_STYLE = {"line_color": _COLOR, "shape_color": _COLOR, "line_width": dict(_POSITIVE, description="Pixels "
               "> 0."), "draw_style": {"type": "string", "enum": _DRAW_STYLES}, "transparency": {"type": "integer",
               "minimum": 0, "maximum": 100, "description": "Percent, 0 to 100."}}  # fmt: skip
_GUI = " Needs the FreeCAD GUI (a view property); without it the call is refused and nothing changes."
_POINT = dict(dc.VECTOR, description="[x, y, z] mm.")

_TOOLS = (
    ("draft.layer", _run(_layer), True, ("Create a Draft layer (in the document's LayerContainer), optionally with "
                                         "objects. Its line colour, width and style are set by draft.layer_style.",
                                         {"label": "Walls", "objects": ["Wire"]}),
     _schema([], {"label": _LABEL, "objects": dict(_NAMES, description="Optional names or labels to put in it.")})),
    ("draft.layer_add", _run(_layer_add), True, ("Move objects into a Draft layer; an object leaves its other layer.",
                                                 {"layer": "Layer", "objects": ["Wire", "Circle"]}),
     _schema(["layer", "objects"], {"layer": {"type": "string", "description": "Name or label of the layer."},
             "objects": _NAMES})),
    ("draft.layers", _layers, False, ("List the Draft layers of a document with their member objects.", {}),
     _schema([], {})),
    ("draft.group", _run(_group), True, ("Create a named group (App::DocumentObjectGroup, Draft_AddNamedGroup), "
                                         "optionally with objects.", {"label": "Profiles", "objects": ["Wire"]}),
     _schema([], {"label": _LABEL, "objects": dict(_NAMES, description="Optional names or labels to put in it.")})),
    ("draft.group_add", _run(_group_add), True, ("Move objects into a group (Draft_AddToGroup); an object leaves its "
                                                 "other group.", {"group": "Group", "objects": ["Wire"]}),
     _schema(["group", "objects"], {"group": {"type": "string", "description": "Name or label of the group."},
             "objects": _NAMES})),
    ("draft.working_plane", _working_plane, False, (
        "Compute a working plane from geometry without changing anything (S8: no persistent plane): from a planar "
        "face (plane), 3 points (the first is the origin, the second on +x), a point with a normal, or a view (top, "
        "front, side), moved offset mm along its normal. Pass the result placement as the placement of other "
        "draft.* tools to draw in it.", {"points": [[0, 0, 0], [10, 0, 0], [0, 0, 10]]}),
     _schema([], {"plane": dc.PLANE_PARAM, "points": {"type": "array", "items": dc.VECTOR, "description": "3 points "
             "[x, y, z] not on one line."}, "point": _POINT, "normal": dict(dc.VECTOR, description="[x, y, z] with "
             "point."), "view": {"type": "string", "enum": sorted(_VIEWS)}, "offset": {"type": "number",
             "description": "mm along the normal; default 0."}})),
    ("draft.plane_proxy", _run(_plane_proxy), True, ("Create a Draft WorkingPlaneProxy at a placement or on a "
                                                     "reference face given as plane (not both).",
                                                     {"placement": {"position": [0, 0, 50]}}),
     _schema([], dict(dc.PLANE_PARAMS))),
    ("draft.layer_style", _run(_layer_style), True, ("Set the view style of a Draft layer, which its objects "
                                                     "take." + _GUI, {"layer": "Layer", "line_color": [1, 0, 0],
                                                     "line_width": 2, "draw_style": "Dashed"}),
     _schema(["layer"], dict({"layer": {"type": "string", "description": "Name or label of the layer."}},
             **_VIEW_STYLE))),
    ("draft.style", _run(_style), True, ("Set view style properties of objects, as Draft_ApplyStyle does: each "
                                         "object gets the ones its view provider has (font_* and text_color for "
                                         "annotations)." + _GUI, {"objects": ["Wire"], "line_width": 3}),
     _schema(["objects"], dict(_VIEW_STYLE, objects=_NAMES, text_color=_COLOR, font_size=dict(_POSITIVE,
             description="Text size, mm > 0."), font_name={"type": "string", "description": "Font family."}))),
    ("draft.annotation_scale", _run(_annotation_scale), True, ("Set the annotation scale (ScaleMultiplier) of Draft "
                                                               "texts, labels and dimensions." + _GUI,
                                                               {"objects": ["Text"], "scale": 2}),
     _schema(["objects", "scale"], {"objects": _NAMES, "scale": dict(_POSITIVE, description="Multiplier > 0.")})),
    ("draft.export_svg", _export_svg, False, (
        "Export objects to an SVG file with Draft's get_svg, projected along direction (default [0, 0, 1], the top "
        "view). fill: shape color (default; grey without the GUI), none or #rrggbb. The path "
        "is absolute, ends in .svg, in an existing directory; an existing file needs overwrite. Texts and "
        "dimensions export only with the GUI. DXF goes through model.export.",
        {"objects": ["Wire"], "path": "/home/me/plan.svg", "linewidth": 0.5}),
     _schema(["objects", "path"], {"objects": _NAMES, "path": {"type": "string", "description": "Absolute .svg "
             "path."}, "overwrite": {"type": "boolean", "description": "Default false."}, "direction": dict(
             dc.VECTOR, description="[x, y, z] view direction, not zero."), "fill": {"type": "string"},
             "linewidth": dict(_POSITIVE, description="mm > 0; default 0.35."), "scale": dict(_POSITIVE,
             description="Divides line widths and font size; default 1."), "font_size": dict(_POSITIVE,
             description="Default 12.")})),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
