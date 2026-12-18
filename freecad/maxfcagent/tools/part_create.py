# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.extrude, part.revolve, part.mirror and part.scale (T4). Wave 3, odd/tasks/wave3-part.md."""

import FreeCAD as App

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _MIN_VOLUME, _with_example

_PLANE_NORMALS = {"XY": (0, 0, 1), "XZ": (0, 1, 0), "YZ": (1, 0, 0)}


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _vector(value, path, nonzero=False):
    if not isinstance(value, list) or len(value) != 3:
        raise _invalid(path, "give [x, y, z], got %r" % (value,))
    vector = App.Vector(*value)
    if nonzero and vector.Length == 0:
        raise _invalid(path, "must not be [0, 0, 0]")
    return vector


def _edge(doc, ref, path):
    obj = refs.find_object(doc, ref["object"], path + ".object")
    return (obj, [refs.subelement(obj, ref["sub"], path + ".sub", ("Edge",))])


def _source(doc, params):
    """(object to link, binder name or None). Faces, edges and objects inside a body or part go through a
    SubShapeBinder: Part features link whole objects and ignore the container placement (26.3)."""
    ref = params["source"]
    path = "params.source" if isinstance(ref, str) else "params.source.object"
    obj = refs.find_object(doc, ref if isinstance(ref, str) else ref["object"], path)
    shape = getattr(obj, "Shape", None)
    if not hasattr(shape, "isNull") or shape.isNull():
        raise ToolError(BAD_REFERENCE, "%s: %r has no shape" % (path, obj.Name), {"path": path})
    sub = None if isinstance(ref, str) else refs.subelement(obj, ref["sub"], "params.source.sub", ("Face", "Edge"))
    top, element = obj, sub or ""
    while top.getParentGeoFeatureGroup() is not None:  # the binder needs the path from the top container
        element, top = top.Name + "." + element, top.getParentGeoFeatureGroup()
    if not element:
        return obj, None
    binder = doc.addObject("PartDesign::SubShapeBinder", "Binder")
    binder.Support = [(top, (element,))]
    binder.MakeFace = False  # keep a sketch's wires as wires; solid decides
    binder.Visibility = False
    return binder, binder.Name


def _checked(tool, feature, hint, solid=False):
    """Recompute ``feature`` and its inputs; an error, a null, empty, flat or invalid shape raises so the call
    rolls back."""
    feature.recompute(True)
    shape = feature.Shape
    status = feature.getStatusString()
    if "Invalid" in feature.State or "Error" in feature.State or shape.isNull():
        reason = status if "Invalid" in feature.State or "Error" in feature.State else "gives an empty shape"
    elif shape.Solids and shape.Volume <= _MIN_VOLUME or solid and not shape.Solids:
        reason = "gives no volume (%s with volume %g mm³)" % (shape.ShapeType, shape.Volume if shape.Solids else 0)
    elif not shape.Solids and shape.Faces and shape.Area <= _MIN_VOLUME:
        reason = "gives no area (flat faces)"
    elif not shape.Solids and not shape.Faces and shape.Length <= _MIN_VOLUME:
        reason = "gives zero-length edges"
    elif not shape.isValid():
        reason = "gives an invalid shape"
    else:
        return
    raise ToolError(EXECUTION_ERROR, "%s: %s. %s" % (tool, reason, hint), {"status": status})


def _result(tool, feature, source, binder, hint, solid=False, hide=True):
    """Check ``feature``; a whole-object source is hidden when ``hide``, as the Part GUI command does."""
    _checked(tool, feature, hint, solid)
    if hide and binder is None:
        source.Visibility = False
    shape = feature.Shape
    result = {
        "name": feature.Name,
        "label": feature.Label,
        "shape": {
            "type": shape.ShapeType,
            "solids": len(shape.Solids),
            "faces": len(shape.Faces),
            "volume": fmt.num(shape.Volume if shape.Solids else 0),  # an open shell's volume is meaningless
            "area": fmt.num(shape.Area),
            "bbox": fmt.bbox(shape),
        },
    }
    if binder is not None:
        result["binder"] = binder
    return result


def extrude(params):
    length, back, symmetric = params["length"], params.get("length_back", 0), params.get("symmetric", False)
    if symmetric and "length_back" in params:
        raise _invalid("params.length_back", "has no effect with symmetric (length is split evenly); give one of them")
    if length + back <= 0:
        raise _invalid("params.length", "length plus length_back must be > 0 (FreeCAD would use the direction's size)")
    for field in ("taper", "taper_back"):
        if not -90 < params.get(field, 0) < 90:
            raise _invalid("params." + field, "must be > -90 and < 90, got %s" % params[field])
    doc = refs.find_document(params.get("document"))
    direction = params.get("direction", "normal")
    if isinstance(direction, list):
        vector = _vector(direction, "params.direction", nonzero=True)
    elif isinstance(direction, dict):
        link = _edge(doc, direction, "params.direction")
    elif direction != "normal":
        raise _invalid("params.direction", 'must be "normal", [x, y, z] or a straight edge {object, sub}')
    source, binder = _source(doc, params)
    feature = doc.addObject("Part::Extrusion", "Extrude")
    feature.Base = source
    if isinstance(direction, list):
        feature.Dir = vector.normalize()  # with lengths set, FreeCAD uses only the direction
    elif isinstance(direction, dict):
        feature.DirMode, feature.DirLink = "Edge", link
    else:
        feature.DirMode = "Normal"
    feature.LengthFwd, feature.LengthRev, feature.Symmetric = length, back, symmetric
    feature.Reversed = params.get("reversed", False)
    feature.TaperAngle, feature.TaperAngleRev = params.get("taper", 0), params.get("taper_back", 0)
    feature.Solid = params.get("solid", False)
    hint = (
        "Extrude a sketch, wire or face (not a solid) along a direction out of its plane (a straight edge gives its "
        "own direction; normal needs a planar profile); solid needs a closed profile; a taper must not close the "
        "profile before the length ends."
    )
    return _result("part.extrude", feature, source, binder, hint, feature.Solid)


def revolve(params):
    angle = params.get("angle", 360)
    if angle == 0 or not -360 <= angle <= 360:
        raise _invalid("params.angle", "must be != 0 and -360..360 (negative turns the other way), got %s" % angle)
    doc = refs.find_document(params.get("document"))
    axis = params["axis"]
    if isinstance(axis, dict):
        if "center" in params:
            raise _invalid("params.center", "has no effect with an edge axis (the edge sets the point); leave it out")
        link = _edge(doc, axis, "params.axis")
    else:
        vector = _vector(axis, "params.axis", nonzero=True)
        center = _vector(params.get("center", [0, 0, 0]), "params.center")
    source, binder = _source(doc, params)
    feature = doc.addObject("Part::Revolution", "Revolve")
    feature.Source = source
    if isinstance(axis, dict):
        feature.AxisLink = link
    else:
        feature.Axis, feature.Base = vector, center
    feature.Angle, feature.Symmetric = angle, params.get("symmetric", False)
    feature.Solid = params.get("solid", False)
    hint = (
        "The profile must stay on one side of the axis, in a plane through it (an axis normal to the profile gives "
        "a flat result); the axis edge must be straight; solid needs a closed profile."
    )
    return _result("part.revolve", feature, source, binder, hint, feature.Solid)


def mirror(params):
    doc = refs.find_document(params.get("document"))
    plane = params["plane"]
    if isinstance(plane, dict):
        if "point" in params:
            raise _invalid("params.point", "has no effect with a face plane (the face sets the point); leave it out")
        face_owner = refs.find_object(doc, plane["object"], "params.plane.object")
        link = (face_owner, [refs.subelement(face_owner, plane["sub"], "params.plane.sub", ("Face",))])
    elif isinstance(plane, list):
        normal = _vector(plane, "params.plane", nonzero=True)
    elif plane in _PLANE_NORMALS:
        normal = App.Vector(*_PLANE_NORMALS[plane])
    else:
        raise ToolError(
            INVALID_PARAMS,
            "params.plane: must be XY, XZ, YZ, a normal [x, y, z] or a planar face {object, sub}, got %r" % plane,
            {"path": "params.plane", "options": list(_PLANE_NORMALS)},
        )
    point = _vector(params.get("point", [0, 0, 0]), "params.point")
    source, binder = _source(doc, params)
    feature = doc.addObject("Part::Mirroring", "Mirror")
    feature.Source = source
    if isinstance(plane, dict):
        feature.MirrorPlane = link
    else:
        feature.Normal, feature.Base = normal, point
    hint = "The mirror plane face must be planar."
    return _result("part.mirror", feature, source, binder, hint, hide=False)  # Part_Mirror leaves it shown


def scale(params):
    if ("factor" in params) == ("factors" in params):
        path = "params.factors" if "factor" in params else "params.factor"
        raise _invalid(path, "give exactly one of factor (uniform) or factors [x, y, z]")
    if "factor" in params:
        values, path = [params["factor"]] * 3, "params.factor"
        if values[0] <= 0:
            raise _invalid(path, "must be > 0, got %s" % values[0])
    else:
        values, path = list(_vector(params["factors"], "params.factors")), "params.factors"
        for i, value in enumerate(values):
            if value <= 0:
                raise _invalid("%s[%d]" % (path, i), "must be > 0, got %s (use part.mirror to flip)" % value)
    if values == [1, 1, 1]:
        raise _invalid(path, "a scale of 1 changes nothing; give another factor")
    doc = refs.find_document(params.get("document"))
    source, binder = _source(doc, params)
    feature = doc.addObject("Part::Scale", "Scale")
    feature.Base = source
    feature.Uniform = "factor" in params
    feature.UniformScale = values[0]
    feature.XScale, feature.YScale, feature.ZScale = values
    return _result("part.scale", feature, source, binder, "Scale a shape with a valid geometry.")


def _number(description, **bounds):
    return dict({"type": "number", "description": description}, **bounds)


_VECTOR = {"type": "array", "items": {"type": "number"}}
_EDGE = {
    "object": {"type": "string", "description": "Object that owns the element."},
    "sub": {"type": "string", "description": 'Element name such as "Edge1" or "Face6"; pick with shape.topology.'},
}


def _ref(types, description, array=False):
    return {"type": types, "additionalProperties": False, "required": ["object", "sub"], "properties": _EDGE,
            "description": description, **({"items": {"type": "number"}} if array else {})}  # fmt: skip


def _schema(required, properties):
    source = _ref(["string", "object"], "Sketch, wire, face or shape object (name or label), or {object, sub} for "
                  "one face or edge of it (a parametric SubShapeBinder is made and returned as binder).")
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["source"] + required,
        "properties": dict({"document": DOCUMENT_PARAM, "source": source}, **properties),
    }


_SOLID = {"type": "boolean", "description": "Close a closed profile into a solid; default false (a shell)."}

_TOOLS = (
    ("part.extrude", extrude, (
        "Part extrusion (Part::Extrusion, not in a body): sweep a 2D profile (wire, face or edge) along a "
        "straight direction into a solid, shell or face. length goes forward, length_back backward (or "
        "symmetric splits length to both sides); reversed flips the direction; taper / taper_back tilt the walls (negative "
        "shrinks); solid closes a closed profile. Profiles inside a body keep the body placement. The result "
        "gives the shape type, solids, volume and bounding box.",
        {"source": "Profile", "length": 10, "solid": True, "taper": -5},
    ), _schema(["length"], {
        "length": _number("mm forward, >= 0.", minimum=0),
        "length_back": _number("mm backward, >= 0; default 0. Not with symmetric.", minimum=0),
        "symmetric": {"type": "boolean", "description": "Split length evenly to both sides."},
        "reversed": {"type": "boolean", "description": "Flip the direction."},
        "direction": _ref(["string", "array", "object"], '"normal" (default: the profile plane normal), '
                          "[x, y, z] (its size is ignored), or {object, sub} for a straight edge.", array=True),
        "taper": _number("Forward taper, degrees, > -90 and < 90; negative shrinks the profile."),
        "taper_back": _number("Backward taper, degrees, > -90 and < 90."),
        "solid": _SOLID,
    })),
    ("part.revolve", revolve, (
        "Part revolution (Part::Revolution, not in a body): turn a 2D profile (wire, face or edge) about an axis "
        "into a solid of revolution, shell or face. axis is [x, y, z] through center, or a straight edge; angle in "
        "degrees (negative turns the other way); symmetric spreads it to both sides.",
        {"source": "Profile", "axis": [0, 1, 0], "center": [0, 0, 0], "angle": 360, "solid": True},
    ), _schema(["axis"], {
        "axis": _ref(["array", "object"], "[x, y, z] direction, or {object, sub} for a straight edge.", array=True),
        "center": dict(_VECTOR, description="[x, y, z] point on a vector axis; default [0, 0, 0]."),
        "angle": _number("Degrees, != 0, -360..360; default 360."),
        "symmetric": {"type": "boolean", "description": "Spread the angle evenly to both sides of the profile."},
        "solid": _SOLID,
    })),
    ("part.mirror", mirror, (
        "Part mirroring (Part::Mirroring): a mirrored copy of a shape, profile or face across a plane: XY, XZ or "
        "YZ (global planes) or a normal [x, y, z], both through point, or a planar face {object, sub}.",
        {"source": "Box", "plane": "YZ", "point": [20, 0, 0]},
    ), _schema(["plane"], {
        "plane": _ref(["string", "array", "object"], 'XY, XZ, YZ, a normal [x, y, z], or {object, sub} for a '
                      "planar face.", array=True),
        "point": dict(_VECTOR, description="[x, y, z] on the plane; default [0, 0, 0]. Not with a face."),
    })),
    ("part.scale", scale, (
        "Part scale (Part::Scale): a scaled copy of a shape, profile or face, about the source's own placement "
        "origin. factor scales uniformly; factors [x, y, z] per axis (curves become B-splines).",
        {"source": "Box", "factor": 2},
    ), _schema([], {
        "factor": _number("Uniform factor, > 0 and != 1."),
        "factors": dict(_VECTOR, description="[x, y, z] factors, each > 0, not all 1."),
    })),
)


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
