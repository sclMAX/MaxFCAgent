# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.primitive: the 8 additive and 8 subtractive PartDesign primitives (wave 1, T5)."""

import FreeCAD as App

from .. import fmt, refs
from ..errors import INVALID_PARAMS, ToolError
from . import limits
from .document import DOCUMENT_PARAM
from .partdesign import _checked_solid, _miss_hint, _with_example
from .sketch import PLANES, _support

# Required and optional fields of each shape; every field is the snake_case name of its FreeCAD 26.3 property.
SHAPES = {
    "box": (("length", "width", "height"), ()),
    "cylinder": (("radius", "height"), ("angle", "first_angle", "second_angle")),
    "sphere": (("radius",), ("angle1", "angle2", "angle3")),
    "cone": (("radius1", "radius2", "height"), ("angle",)),
    "ellipsoid": (("radius1", "radius2"), ("radius3", "angle1", "angle2", "angle3")),
    "torus": (("radius1", "radius2"), ("angle1", "angle2", "angle3")),
    "prism": (("polygon", "circumradius", "height"), ("first_angle", "second_angle")),
    "wedge": (("xmin", "xmax", "ymin", "ymax", "zmin", "zmax", "x2min", "x2max", "z2min", "z2max"), ()),
}
_PROPERTIES = {
    "first_angle": "FirstAngle",
    "second_angle": "SecondAngle",
    "x2min": "X2min",
    "x2max": "X2max",
    "z2min": "Z2min",
    "z2max": "Z2max",
}
_SIZES = ("length", "width", "height", "radius", "radius1", "radius2", "radius3", "circumradius")
_SWEEPS = ("angle", "angle3")  # FreeCAD hangs on a sphere with Angle3 0 and clamps values above 360
_LATITUDE = {"sphere": 90, "ellipsoid": 90, "torus": 180}  # range of angle1/angle2, and FreeCAD's defaults
_WEDGE_SPANS = (("xmin", "xmax", False), ("ymin", "ymax", False), ("zmin", "zmax", False),
                ("x2min", "x2max", True), ("z2min", "z2max", True))  # fmt: skip


def _invalid(field, message):
    path = "params." + field
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _fields(params):
    """The shape's field values; FreeCAD silently clamps bad sizes and angles, so they are checked here."""
    shape = params["shape"]
    required, optional = SHAPES[shape]
    named = "fields of a %s: %s" % (shape, ", ".join(required + optional))
    for field in [f for s in SHAPES.values() for f in s[0] + s[1]]:
        if field in params and field not in required + optional:
            raise _invalid(field, "is not a field of a %s (%s)" % (shape, named))
    for field in required:
        if field not in params:
            raise _invalid(field, "is required for a %s (%s)" % (shape, named))
    values = {f: params[f] for f in required + optional if f in params}
    for field, value in values.items():
        if field in _SIZES and shape == "cone" and field != "height":
            if value < 0:
                raise _invalid(field, "must be >= 0, got %s" % value)
        elif field in _SIZES and value <= 0:
            raise _invalid(field, "must be > 0, got %s" % value)
        elif field in _SWEEPS and not 0 < value <= 360:
            raise _invalid(field, "must be > 0 and <= 360, got %s" % value)
        elif field in ("first_angle", "second_angle") and not -90 < value < 90:
            raise _invalid(field, "must be > -90 and < 90, got %s" % value)
        elif field == "polygon" and value < 3:
            raise _invalid(field, "must be >= 3 sides, got %s" % value)
    if shape == "cone" and values["radius1"] == values["radius2"] == 0:
        raise _invalid("radius2", "radius1 and radius2 are both 0; give one > 0")
    if shape in _LATITUDE:
        limit = _LATITUDE[shape]
        for field in ("angle1", "angle2"):
            if field in values and not -limit <= values[field] <= limit:
                raise _invalid(field, "must be >= %d and <= %d, got %s" % (-limit, limit, values[field]))
        if values.get("angle1", -limit) >= values.get("angle2", limit):
            raise _invalid("angle2", "must be greater than angle1 (default %d)" % -limit)
    for low, high, may_be_equal in _WEDGE_SPANS if shape == "wedge" else ():
        if values[high] < values[low] or (values[high] == values[low] and not may_be_equal):
            raise _invalid(high, "must be %s %s" % (">=" if may_be_equal else ">", low))
    return values


def _vector(value, path):
    if len(value) != 3:
        raise ToolError(INVALID_PARAMS, "%s: give [x, y, z], got %r" % (path, value), {"path": path})
    return App.Vector(*value)


def _offset(params):
    position = _vector(params.get("position", [0, 0, 0]), "params.position")
    rotation = App.Rotation()
    if "rotation" in params:
        axis = _vector(params["rotation"]["axis"], "params.rotation.axis")
        if axis.Length == 0:
            raise ToolError(
                INVALID_PARAMS, "params.rotation.axis: must not be [0, 0, 0]", {"path": "params.rotation.axis"}
            )
        rotation = App.Rotation(axis, params["rotation"]["angle"])
    return App.Placement(position, rotation)


def _hint(params):
    if params.get("subtractive", False):
        return (
            "A subtractive primitive cuts the solid before it in the body: create an additive feature first, and "
            "place the primitive (plane or face, position, rotation) so it overlaps the solid without covering all "
            "of it."
        )
    return "Check the sizes and angles of the %s; a torus needs radius2 < radius1." % params["shape"]


def primitive(params):
    doc = refs.find_document(params.get("document"))
    values = _fields(params)
    offset = _offset(params)
    where = dict(params)
    if "plane" not in where and "face" not in where:
        where["plane"] = "XY"
    owner, support, sub = _support(doc, where)
    kind = params["shape"].title()
    feature = owner.newObject(
        "PartDesign::%s%s" % ("Subtractive" if params.get("subtractive", False) else "Additive", kind), kind
    )
    for field, value in values.items():
        setattr(feature, _PROPERTIES.get(field, field.title()), value)
    feature.AttachmentSupport = [(support, [sub])]
    feature.MapMode = "FlatFace"
    feature.AttachmentOffset = offset
    _checked_solid(
        "partdesign.primitive",
        feature,
        _hint(params),
        _miss_hint(params.get("subtractive", False), "the plane or face, position and rotation"),
    )
    return {
        "name": feature.Name,
        "label": feature.Label,
        "body": owner.Name,
        "placement": fmt.placement(feature.Placement),
    }


def _number(description):
    return {"type": "number", "description": description}


_VECTOR = {"type": "array", "items": {"type": "number"}}

INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["shape"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "shape": {"type": "string", "enum": list(SHAPES), "description": "Which primitive; its fields are in the doc."},
        "subtractive": {"type": "boolean", "description": "Cut the shape out of the solid instead of adding it."},
        "body": {"type": "string", "description": "Body name or label; default: the only body, or the face's body."},
        "plane": {"type": "string", "enum": list(PLANES), "description": "Body origin plane; default XY."},
        "face": {
            "type": "object",
            "additionalProperties": False,
            "required": ["object", "sub"],
            "properties": {
                "object": {"type": "string", "description": "Feature (or body) that owns the face."},
                "sub": {"type": "string", "description": 'Planar face name such as "Face6".'},
            },
            "description": "Planar face to place the primitive on, instead of plane.",
        },
        "position": dict(_VECTOR, description="[x, y, z] offset in mm in the plane's or face's axes; z is along "
                         "its normal. Default [0, 0, 0]."),
        "rotation": {
            "type": "object",
            "additionalProperties": False,
            "required": ["axis", "angle"],
            "properties": {
                "axis": dict(_VECTOR, description="[x, y, z] in the plane's or face's axes."),
                "angle": _number("Degrees, counter-clockwise about axis."),
            },
            "description": "Turn the primitive about its own origin, after position.",
        },
        "length": _number("box: along x, mm > 0."),
        "width": _number("box: along y, mm > 0."),
        "height": _number("box: along z; cylinder, cone, prism: along z, mm > 0."),
        "radius": _number("cylinder, sphere: mm > 0."),
        "radius1": _number("cone: bottom (>= 0); ellipsoid: along z; torus: ring, center to tube center; mm."),
        "radius2": _number("cone: top (>= 0); ellipsoid: along x; torus: tube, less than radius1; mm."),
        "radius3": _number("ellipsoid: along y, mm > 0; default radius2."),
        "angle": _number("cylinder, cone: sweep about z, degrees > 0 and <= 360; default 360."),
        "angle1": _number("sphere, ellipsoid: start latitude, >= -90 (default -90); torus: tube section start, "
                          ">= -180 (default -180); degrees."),
        "angle2": _number("sphere, ellipsoid: end latitude, <= 90 (default 90); torus: tube section end, <= 180 "
                          "(default 180); degrees, greater than angle1."),
        "angle3": _number("sphere, ellipsoid, torus: sweep about z, degrees > 0 and <= 360; default 360."),
        "first_angle": _number("cylinder, prism: lean the axis toward x, degrees, > -90 and < 90; default 0."),
        "second_angle": _number("cylinder, prism: lean the axis toward y, degrees, > -90 and < 90; default 0."),
        "polygon": {"type": "integer", "maximum": limits.SIDES, "description": "prism: number of sides, >= 3."},
        "circumradius": _number("prism: center to corner, mm > 0."),
        "xmin": _number("wedge: base x start, mm."),
        "xmax": _number("wedge: base x end, > xmin."),
        "ymin": _number("wedge: base level (y), mm."),
        "ymax": _number("wedge: top level (y), > ymin."),
        "zmin": _number("wedge: base z start, mm."),
        "zmax": _number("wedge: base z end, > zmin."),
        "x2min": _number("wedge: top x start, mm."),
        "x2max": _number("wedge: top x end, >= x2min (equal: the top is an edge)."),
        "z2min": _number("wedge: top z start, mm."),
        "z2max": _number("wedge: top z end, >= z2min."),
    },
}

DOC = (
    "Add a primitive solid to a PartDesign body, or cut it out with subtractive: box, cylinder, sphere, cone, "
    "ellipsoid, torus, prism (regular polygon extrusion) or wedge (a tapered block, ramp or pyramid). Fields per "
    "shape (required, then optional): box length, width, height; cylinder radius, height, then angle, first_angle, "
    "second_angle; sphere radius, then angle1, angle2, angle3; cone radius1, radius2, height, then angle; "
    "ellipsoid radius1, radius2, then radius3, angle1, angle2, angle3; torus radius1, radius2, then angle1, angle2, "
    "angle3; prism polygon, circumradius, height, then first_angle, second_angle; wedge xmin, xmax, ymin, ymax, "
    "zmin, zmax, x2min, x2max, z2min, z2max (the base at ymin spans x and z min..max, the top at ymax spans x2 and "
    "z2). A field of another shape is an error. The primitive sits on the body's XY plane, or plane XZ/YZ (same "
    "axes as sketch.create), or a planar face {object, sub}; its origin is the box and wedge corner, the base "
    "center of a cylinder, cone or prism and the center of a sphere, ellipsoid or torus; z is its normal. "
    "position moves it and rotation turns it, in those axes. The result gives the placement in body coordinates."
)


def register(registry):
    registry.register(
        "partdesign.primitive",
        _with_example(DOC, {"shape": "cylinder", "radius": 5, "height": 20, "plane": "XY", "position": [10, 0, 0]}),
        INPUT,
        primitive,
        mutating=True,
    )
