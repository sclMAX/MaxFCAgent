# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.primitive (T2). Wave 3, odd/tasks/wave3-part.md."""

import Part

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import limits
from . import partdesign_primitives as pd
from .document import DOCUMENT_PARAM
from .part_attach import _links
from .partdesign import _with_example
from .partdesign_reference import _TOOL_MODES, MODES, _checked_attached

# Required and optional fields of each shape: the PartDesign solids, plus the Part-only shapes.
SHAPES = dict(pd.SHAPES)
SHAPES.update({
    "tube": (("outer_radius", "inner_radius", "height"), ()),
    "plane": (("length", "width"), ()),
    "circle": (("radius",), ("angle1", "angle2")),
    "ellipse": (("major_radius", "minor_radius"), ("angle1", "angle2")),
    "regular_polygon": (("polygon", "circumradius"), ()),
    "point": ((), ("x", "y", "z")),
    "line": (("start", "end"), ()),
    "polyline": (("points",), ("closed",)),
    "helix": (("pitch", "height", "radius"), ("angle", "left_handed")),
    "spiral": (("growth", "rotations", "radius"), ()),
})  # fmt: skip
_TYPES = {"regular_polygon": "Part::RegularPolygon", "point": "Part::Vertex", "polyline": "Part::Polygon"}
_POSITIVE = ("outer_radius", "inner_radius", "height", "length", "width", "radius", "major_radius", "minor_radius",
             "circumradius", "pitch", "growth", "rotations")  # fmt: skip
_ARCS = ("circle", "ellipse")
_invalid = pd._invalid


def _fields(params):
    """The shape's field values. FreeCAD 26.3 clamps or ignores many bad values, so they are checked here."""
    shape = params["shape"]
    required, optional = SHAPES[shape]
    named = "fields of a %s: %s" % (shape, ", ".join(required + optional) or "none")
    for field in sorted({f for s in SHAPES.values() for f in s[0] + s[1]}):
        if field in params and field not in required + optional:
            raise _invalid(field, "is not a field of a %s (%s)" % (shape, named))
    for field in required:
        if field not in params:
            raise _invalid(field, "is required for a %s (%s)" % (shape, named))
    if shape in pd.SHAPES:
        values = pd._fields(params)
        if shape == "torus" and values["radius2"] >= values["radius1"]:
            raise _invalid("radius2", "the tube radius must be less than radius1")
        return values
    values = {f: params[f] for f in required + optional if f in params}
    for field, value in values.items():
        zero_ok = (shape, field) == ("spiral", "radius")
        if field in _POSITIVE and not (value >= 0 if zero_ok else value > 0):
            raise _invalid(field, "must be %s 0, got %s" % (">=" if zero_ok else ">", value))
    if shape == "tube" and values["inner_radius"] >= values["outer_radius"]:
        raise _invalid("inner_radius", "must be less than outer_radius (use a cylinder for a solid rod)")
    if shape in _ARCS:
        first, last = values.get("angle1", 0), values.get("angle2", 360)
        if not 0 <= first < 360:
            raise _invalid("angle1", "must be >= 0 and < 360, got %s" % first)
        if not first < last <= 360:
            raise _invalid("angle2", "must be greater than angle1 (default 0) and <= 360, got %s" % last)
    if shape == "ellipse" and values["minor_radius"] > values["major_radius"]:
        raise _invalid("minor_radius", "must be <= major_radius; swap them and rotate the ellipse 90 degrees")
    if shape == "regular_polygon" and values["polygon"] < 3:
        raise _invalid("polygon", "must be >= 3 sides, got %s" % values["polygon"])
    if shape == "helix" and not -90 < values.get("angle", 0) < 90:
        raise _invalid("angle", "must be > -90 and < 90 (the cone half-angle), got %s" % values["angle"])
    if shape == "helix":
        limits.within("params.pitch", limits.ratio(values["height"], values["pitch"]), limits.WIRE_TURNS, "turns",
                      "give a larger pitch or a smaller height")  # fmt: skip
    if shape == "line":
        for field in ("start", "end"):
            values[field] = pd._vector(values[field], "params." + field)
        if values["start"].isEqual(values["end"], 1e-7):
            raise _invalid("end", "must differ from start")
    if shape == "polyline":
        points = [pd._vector(p, "params.points[%d]" % i) for i, p in enumerate(values["points"])]
        closed = values.get("closed", False)
        if len(points) < (3 if closed else 2):
            raise _invalid("points", "give at least %d points, got %d" % (3 if closed else 2, len(points)))
        for i in range(1, len(points) + closed):
            if points[i % len(points)].isEqual(points[i - 1], 1e-7):
                raise _invalid("points[%d]" % (i % len(points)), "repeats the point before it; FreeCAD drops it")
        values["points"] = points
    return values


def _set(feature, shape, values):
    for field, value in values.items():
        if field == "start" or field == "end":
            n = "1" if field == "start" else "2"
            for axis, coordinate in zip("XYZ", value):
                setattr(feature, axis + n, coordinate)
        elif field == "points":
            feature.Nodes = value
        elif field == "closed":
            feature.Close = value
        elif field == "left_handed":
            feature.LocalCoord = "Left-handed" if value else "Right-handed"
        else:
            name = pd._PROPERTIES.get(field, "".join(w[:1].upper() + w[1:] for w in field.split("_")))
            setattr(feature, name, value)


def _attachment(doc, params):
    """The attachment's (object, sub) links and its tool mode: the given one, else FreeCAD's best fit."""
    attachment = params["attachment"]
    if params["shape"] == "polyline":
        raise _invalid("attachment", "a polyline cannot be attached; give its points in place, or use position "
                       "and rotation")  # fmt: skip
    # The primitive is at the document root; 26.3 would ignore a Body or App::Part placement between it and a
    # reference (a body's Tip included), so such a reference is refused and a body is given as itself.
    links = _links(doc, attachment["references"], None, "params.attachment.references")
    engine = Part.AttachEngine("Attacher::AttachEngine3D")
    engine.References = links
    suggested = engine.suggestModes()
    options = [_TOOL_MODES[m] for m in suggested["allApplicableModes"] if m in _TOOL_MODES]
    if not options:
        raise _invalid("attachment.references", "these references place nothing; give a face or plane, an edge, "
                       "vertices or an object")  # fmt: skip
    mode = attachment.get("mode") or _TOOL_MODES.get(suggested["bestFitMode"], options[0])
    if mode not in options:
        err = _invalid("attachment.mode", "%r does not fit these references; options: %s" % (mode, ", ".join(options)))
        err.details["options"] = options
        raise err
    return links, mode


def _measure(shape):
    if shape in pd.SHAPES or shape == "tube":
        return "volume"
    return "area" if shape == "plane" else "length"


def primitive(params):
    doc = refs.find_document(params.get("document"))
    shape = params["shape"]
    values = _fields(params)
    offset = pd._offset(params)
    links, mode = _attachment(doc, params) if "attachment" in params else (None, None)
    if shape == "tube":
        from BasicShapes import Shapes  # Part_Tube is this Python feature, not a C++ type

        feature = Shapes.addTube(doc, "Tube")
    else:
        feature = doc.addObject(_TYPES.get(shape, "Part::" + shape.title().replace("_", "")), shape.title())
    _set(feature, shape, values)
    if links is None:
        feature.Placement = offset
    else:
        feature.AttachmentSupport = links
        feature.MapMode = MODES[mode]
        feature.AttachmentOffset = offset
    hint = "Check the fields of the %s and the attachment; the tool doc lists their ranges." % shape
    _checked_attached("part.primitive", feature, hint)
    measure = _measure(shape)
    result_shape = feature.Shape
    size = getattr(result_shape, measure.title())
    empty = len(result_shape.Vertexes) != 1 if shape == "point" else size <= 1e-9
    if empty or (measure == "volume" and (len(result_shape.Solids) != 1 or not result_shape.isValid())):
        raise ToolError(EXECUTION_ERROR, "part.primitive: the %s gives an empty or invalid shape. %s" % (shape, hint),
                        {"status": feature.getStatusString()})  # fmt: skip
    result = {
        "name": feature.Name,
        "label": feature.Label,
        "type": feature.TypeId,
        "placement": fmt.placement(feature.Placement),
        "bbox": fmt.bbox(result_shape),
        measure: fmt.num(size),
    }
    if links is not None:
        result["attachment"] = {"mode": mode, "references": [{"object": o.Name, "sub": s} for o, s in links]}
    return result


def _number(description):
    return {"type": "number", "description": description}


_VECTOR = {"type": "array", "items": {"type": "number"}}
_FIELDS = {k: v for k, v in pd.INPUT["properties"].items() if k not in ("document", "shape", "subtractive", "body",
                                                                        "plane", "face", "position", "rotation")}  # fmt: skip
_FIELDS.update({
    "length": _number("box: along x; plane: along x; mm > 0."),
    "width": _number("box: along y; plane: along y; mm > 0."),
    "height": _number("box, cylinder, cone, prism, tube, helix: along z, mm > 0."),
    "radius": _number("cylinder, sphere, circle, helix: mm > 0; spiral: start radius, mm >= 0."),
    "angle": _number("cylinder, cone: sweep about z, degrees > 0 and <= 360 (default 360); helix: cone half-angle, "
                     "> -90 and < 90 (default 0, a cylinder)."),
    "angle1": _number("sphere, ellipsoid: start latitude, >= -90 (default -90); torus: tube section start, >= -180 "
                      "(default -180); circle, ellipse: arc start, >= 0 and < 360 (default 0); degrees."),
    "angle2": _number("sphere, ellipsoid: end latitude, <= 90 (default 90); torus: tube section end, <= 180 "
                      "(default 180); circle, ellipse: arc end, <= 360 (default 360); degrees, greater than angle1."),
    "polygon": {"type": "integer", "maximum": limits.SIDES, "description": "prism, regular_polygon: number of sides, >= 3."},
    "circumradius": _number("prism, regular_polygon: center to corner, mm > 0."),
    "outer_radius": _number("tube: mm > 0."),
    "inner_radius": _number("tube: mm > 0, less than outer_radius."),
    "major_radius": _number("ellipse: along x, mm > 0."),
    "minor_radius": _number("ellipse: along y, mm > 0, <= major_radius."),
    "x": _number("point: mm, default 0."),
    "y": _number("point: mm, default 0."),
    "z": _number("point: mm, default 0."),
    "start": dict(_VECTOR, description="line: [x, y, z] start, mm."),
    "end": dict(_VECTOR, description="line: [x, y, z] end, mm; not equal to start."),
    "points": {"type": "array", "items": _VECTOR, "description": "polyline: [x, y, z] points in order, >= 2 (>= 3 "
               "closed), no point equal to the one before it."},
    "closed": {"type": "boolean", "description": "polyline: join the last point to the first; default false."},
    "pitch": _number("helix: rise per turn, mm > 0."),
    "left_handed": {"type": "boolean", "description": "helix: turn clockwise going up; default false."},
    "growth": _number("spiral: radius gained per turn, mm > 0."),
    "rotations": dict(_number("spiral: number of turns, > 0."), maximum=limits.TURNS),
})  # fmt: skip

INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["shape"],
    "properties": dict(_FIELDS, **{
        "document": DOCUMENT_PARAM,
        "shape": {"type": "string", "enum": list(SHAPES), "description": "Which primitive; fields are in the doc."},
        "position": dict(_VECTOR, description="[x, y, z] in mm: the placement, or the offset in the attached axes."),
        "rotation": pd.INPUT["properties"]["rotation"],
        "attachment": {
            "type": "object",
            "additionalProperties": False,
            "required": ["references"],
            "properties": {
                "references": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["object"],
                        "properties": {
                            "object": {"type": "string", "description": "Object, body or datum."},
                            "sub": {"type": "string", "description": 'Element such as "Face6"; leave out for the '
                                    "whole object."},
                        },
                    },
                    "description": "1 to 4 references at the document root, like the primitive; a body is "
                                   "given as itself, not its features.",
                },
                "mode": {"type": "string", "enum": list(MODES), "description": "Default: FreeCAD's best fit; a "
                         "mode that does not fit is an error listing those that do."},
            },
            "description": "Attach the primitive so it follows the references; position and rotation offset it.",
        },
    }),  # fmt: skip
}

DOC = (
    "Add a Part workbench primitive at the document root (not in a PartDesign body; use partdesign.primitive "
    "there). Solids: box length, width, height; cylinder radius, height, then angle, first_angle, second_angle; "
    "sphere radius, then angle1, angle2, angle3; cone radius1, radius2, height, then angle; torus radius1, radius2, "
    "then angle1, angle2, angle3; ellipsoid radius1, radius2, then radius3, angle1, angle2, angle3; prism polygon, "
    "circumradius, height, then first_angle, second_angle; wedge xmin, xmax, ymin, ymax, zmin, zmax, x2min, x2max, "
    "z2min, z2max; tube outer_radius, inner_radius, height. Face: plane length, width. Curves: circle radius, then "
    "angle1, angle2 (an arc); ellipse major_radius, minor_radius, then angle1, angle2; regular_polygon polygon, "
    "circumradius; point, then x, y, z; line start, end; polyline points, then closed; helix pitch, height, radius, "
    "then angle, left_handed; spiral growth, rotations, radius. A field of another shape is an error. position "
    "and rotation set the placement; with attachment {references, mode} they offset it from the references "
    "(flat_face on a face, translate on a vertex, ...). The result gives the volume, area or length, the "
    "placement and the bounding box."
)


def register(registry):
    registry.register(
        "part.primitive",
        _with_example(DOC, {"shape": "tube", "outer_radius": 10, "inner_radius": 8, "height": 30,
                            "position": [0, 0, 5]}),  # fmt: skip
        INPUT,
        primitive,
        mutating=True,
    )
