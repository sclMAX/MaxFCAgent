# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.fillet, part.chamfer, part.offset, part.offset2d and part.thickness (T6). Wave 3, odd/tasks/wave3-part.md."""

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .part_compound import outside_containers
from .partdesign import _with_example
from .partdesign_reference import _checked_attached

# Tool names -> FreeCAD 26.3 enumerations of Part::Offset, Offset2D and Thickness.
_MODES = {"skin": "Skin", "pipe": "Pipe", "recto_verso": "RectoVerso"}
_MODES_2D = {"pipe": "Pipe", "skin": "Skin"}  # 26.3: "Mode 'Recto-Verso' is not supported for 2D offset."
_JOINS = {"arc": "Arc", "tangent": "Tangent", "intersection": "Intersection"}
_TOLERANCE = 1e-6

_FILLET_HINT = "The radius is too large for the edge or its neighbours; use a smaller radius or fewer edges."
_CHAMFER_HINT = "The size is too large for the edge or its neighbours; use a smaller size or fewer edges."
_OFFSET_HINT = (
    "An inward offset (value < 0) must stay under half the thinnest wall; fill needs an open face or shell, not a "
    "solid; join tangent fails on sharp corners, use arc or intersection."
)
_OFFSET2D_HINT = (
    "The source must be a face, wire, edge or sketch in one plane, not a solid; an inward offset must stay under "
    "half the narrowest width."
)
_THICKNESS_HINT = (
    "The wall is too thick (an inward wall must stay under half the thinnest part) or the faces leave nothing to "
    "hollow; use a smaller value or fewer faces."
)


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _source(doc, params):
    """The object named by params.object; it must have a non-null shape."""
    obj = refs.find_object(doc, params["object"])
    shape = getattr(obj, "Shape", None)
    if not hasattr(shape, "isNull") or shape.isNull():
        raise ToolError(BAD_REFERENCE, "params.object: %r has no shape" % obj.Name, {"path": "params.object"})
    return outside_containers(obj, "params.object")


def _value(params):
    """A signed offset distance; FreeCAD 26.3 returns the source unchanged for 0."""
    if params["value"] == 0:
        raise _invalid("params.value", "must not be 0; > 0 grows outward, < 0 inward")
    return params["value"]


def _same(shape, before):
    pairs = [(shape.Volume, before.Volume), (shape.Area, before.Area), (shape.Length, before.Length)]
    box, old = shape.BoundBox, before.BoundBox
    pairs += [(getattr(box, k), getattr(old, k)) for k in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax")]
    return all(abs(a - b) <= _TOLERANCE * max(1.0, abs(b)) for a, b in pairs)


def _checked(tool, feature, source, hint):
    """Recompute ``feature``; an error, an invalid shape or the source left as it was raises, so the call rolls back.

    FreeCAD 26.3 marks some broken results Valid (a fillet that turns the solid inside out) and returns the source
    unchanged when a thickness fails, so the shape itself is checked too.
    """
    _checked_attached(tool, feature, hint)
    shape = feature.Shape
    if not shape.isValid():
        raise ToolError(EXECUTION_ERROR, "%s: gives an invalid shape. %s" % (tool, hint), {"status": "invalid_shape"})
    if _same(shape, source.Shape):
        raise ToolError(EXECUTION_ERROR, "%s: leaves the shape unchanged. %s" % (tool, hint), {"status": "unchanged"})
    return {
        "name": feature.Name,
        "label": feature.Label,
        "source": source.Name,
        "shape_type": shape.ShapeType,
        "volume": fmt.num(shape.Volume),
        "area": fmt.num(shape.Area),
        "bbox": fmt.bbox(shape),
    }


def _sized(value, path):
    if value <= 0:
        raise _invalid(path, "must be > 0, got %s" % value)
    return float(value)


def _edges(params, source, first, second):
    """Part::Fillet/Chamfer Edges: (edge index, first size, second size), sizes defaulting to params[first]."""
    items = params["edges"]
    if not items:
        raise _invalid("params.edges", "give at least one edge")
    default = params.get(first)
    if default is not None:
        _sized(default, "params." + first)
    edges, seen = [], {}
    for index, item in enumerate(items):
        path = "params.edges[%d]" % index
        if isinstance(item, str):
            item, name_path = {"edge": item}, path
        else:
            name_path = path + ".edge"
        name = refs.subelement(source, item["edge"], name_path, ("Edge",))
        if name in seen:
            raise _invalid(path, "repeats %s of params.edges[%d]; give each edge once" % (name, seen[name]))
        seen[name] = index
        size = item.get(first, default)
        if size is None:
            raise _invalid("%s.%s" % (path, first), "is required; give it on the edge, or params.%s for all" % first)
        size = _sized(size, "%s.%s" % (path, first))
        edges.append((int(name[4:]), size, _sized(item.get(second, size), "%s.%s" % (path, second))))
    return edges


def _dress_up(kind, params, first, second, hint):
    doc = refs.find_document(params.get("document"))
    source = _source(doc, params)
    edges = _edges(params, source, first, second)
    feature = doc.addObject("Part::" + kind, kind)
    feature.Base = source
    feature.Edges = edges
    result = _checked("part." + kind.lower(), feature, source, hint)
    source.Visibility = False  # as the Part GUI fillet and chamfer dialog does
    return result


def fillet(params):
    return _dress_up("Fillet", params, "radius", "end_radius", _FILLET_HINT)


def chamfer(params):
    return _dress_up("Chamfer", params, "size", "size2", _CHAMFER_HINT)


def _offset_feature(type_id, params, modes, default_mode):
    doc = refs.find_document(params.get("document"))
    value = _value(params)
    source = _source(doc, params)
    feature = doc.addObject(type_id, type_id.split("::")[1])
    feature.Source = source
    feature.Value = value
    feature.Mode = modes[params.get("mode", default_mode)]
    feature.Join = _JOINS[params.get("join", "arc")]
    feature.Intersection = params.get("intersection", False)
    feature.Fill = params.get("fill", False)
    return source, feature


def offset(params):
    source, feature = _offset_feature("Part::Offset", params, _MODES, "skin")
    feature.SelfIntersection = params.get("self_intersection", False)
    return _checked("part.offset", feature, source, _OFFSET_HINT)


def offset2d(params):
    doc = refs.find_document(params.get("document"))
    shape = _source(doc, params).Shape
    if params.get("mode") == "skin" and not shape.Faces and shape.Wires and all(w.isClosed() for w in shape.Wires):
        # 26.3 offsets a closed wire in skin mode into a broken, partly open outline and reports it valid.
        raise _invalid("params.mode", "skin is for open wires; leave mode out (pipe) to offset a closed wire or sketch")
    source, feature = _offset_feature("Part::Offset2D", params, _MODES_2D, "pipe")
    return _checked("part.offset2d", feature, source, _OFFSET2D_HINT)


def thickness(params):
    doc = refs.find_document(params.get("document"))
    source = _source(doc, params)
    if not params["faces"]:
        raise _invalid("params.faces", "give at least one face to remove")
    faces = []
    for index, face in enumerate(params["faces"]):
        name = refs.subelement(source, face, "params.faces[%d]" % index, ("Face",))
        if name in faces:
            raise _invalid("params.faces[%d]" % index, "repeats %s; give each face once" % name)
        faces.append(name)
    value = _value(params)
    feature = doc.addObject("Part::Thickness", "Thickness")
    feature.Faces = (source, faces)
    feature.Value = value
    feature.Mode = _MODES[params.get("mode", "skin")]
    feature.Join = _JOINS[params.get("join", "arc")]
    feature.Intersection = params.get("intersection", False)
    feature.SelfIntersection = params.get("self_intersection", False)
    result = _checked("part.thickness", feature, source, _THICKNESS_HINT)
    source.Visibility = False  # as Part_Thickness does
    return result


_OBJECT = {"type": "string", "description": "Name or label of the object whose shape is used (any Part shape; "
           "not inside a Body or App::Part: give the Body itself)."}  # fmt: skip
_SIZE = {"type": "number", "description": "mm > 0."}
_JOIN = {
    "type": "string",
    "enum": list(_JOINS),
    "description": "How offset faces meet at corners: arc (default, rounded), intersection (sharp) or tangent.",
}
_FLAGS = {
    "intersection": {"type": "boolean", "description": "Offset all parts collectively (default false)."},
    "self_intersection": {"type": "boolean", "description": "Let the offset remove self-intersections."},
}


def _edges_schema(first, first_doc, second, second_doc):
    item = {
        "type": ["string", "object"],
        "additionalProperties": False,
        "required": ["edge"],
        "properties": {
            "edge": {"type": "string", "description": 'Edge name such as "Edge3"; pick with shape.topology.'},
            first: dict(_SIZE, description=first_doc + " Default: params.%s." % first),
            second: dict(_SIZE, description=second_doc),
        },
        "description": 'An edge name such as "Edge3", or {edge, %s, %s} for its own sizes.' % (first, second),
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["object", "edges"],
        "properties": {
            "document": DOCUMENT_PARAM,
            "object": _OBJECT,
            "edges": {"type": "array", "items": item, "description": "Edges of the object's shape, each once."},
            first: dict(_SIZE, description=first_doc + " Used by every edge that gives none."),
        },
    }


def _value_schema(modes, mode_doc, properties):
    props = {
        "document": DOCUMENT_PARAM,
        "object": _OBJECT,
        "value": {"type": "number", "description": "Distance in mm, not 0: > 0 grows outward, < 0 inward."},
        "mode": {"type": "string", "enum": list(modes), "description": mode_doc},
        "join": _JOIN,
    }
    props.update(properties)
    return {"type": "object", "additionalProperties": False, "required": ["object", "value"], "properties": props}


def register(registry):
    registry.register(
        "part.fillet",
        _with_example(
            "Round edges of any Part shape (Part::Fillet, not a PartDesign body feature): fillet, round, blend. "
            "Each edge takes params.radius or its own radius; end_radius makes the radius vary along the edge.",
            {"object": "Box", "edges": ["Edge1", {"edge": "Edge3", "radius": 2}], "radius": 1},
        ),
        _edges_schema("radius", "Radius in mm > 0.", "end_radius", "Radius at the edge's end, mm > 0; default radius."),
        fillet,
        mutating=True,
    )
    registry.register(
        "part.chamfer",
        _with_example(
            "Bevel edges of any Part shape (Part::Chamfer): chamfer, bevel. Each edge takes params.size or its own "
            "size; size2 makes an asymmetric chamfer.",
            {"object": "Box", "edges": ["Edge1", {"edge": "Edge3", "size": 1, "size2": 2}], "size": 1},
        ),
        _edges_schema("size", "Distance from the edge in mm > 0.", "size2", "Second distance, mm > 0; default size."),
        chamfer,
        mutating=True,
    )
    registry.register(
        "part.offset",
        _with_example(
            "3D offset of a Part shape (Part::Offset): grow or shrink a solid, or offset a face or shell; with fill "
            "an offset face or shell is closed into a solid.",
            {"object": "Box", "value": 1, "join": "intersection"},
        ),
        _value_schema(
            _MODES,
            "skin (default), pipe or recto_verso (both sides of a face or shell).",
            dict(_FLAGS, fill={"type": "boolean", "description": "Close the gap to the source into a solid; "
                               "for faces and shells only."}),  # fmt: skip
        ),
        offset,
        mutating=True,
    )
    registry.register(
        "part.offset2d",
        _with_example(
            "2D offset of a planar face, wire, edge or sketch (Part::Offset2D): grow or shrink an outline in its plane. "
            "With fill the result is the face between the source and the offset (a ring).",
            {"object": "Sketch", "value": 2, "join": "intersection"},
        ),
        _value_schema(
            _MODES_2D,
            "pipe (default): a face or closed wire grows or shrinks, an open wire gets an outline around it; skin: "
            "an open wire is offset to one side (an error on a closed wire).",
            {"intersection": _FLAGS["intersection"],
             "fill": {"type": "boolean", "description": "Make a face between the source and the offset."}},
        ),  # fmt: skip
        offset2d,
        mutating=True,
    )
    thickness_schema = _value_schema(
        _MODES, "skin (default), pipe or recto_verso.", dict(_FLAGS, faces={
            "type": "array", "items": {"type": "string"},
            "description": 'Faces to remove (open), such as "Face6"; pick with shape.topology.'}),
    )  # fmt: skip
    thickness_schema["required"] = ["object", "faces", "value"]
    registry.register(
        "part.thickness",
        _with_example(
            "Hollow a Part solid into a shell (Part::Thickness): thickness, hollow, shell. The given faces are removed "
            "to open it; value < 0 keeps the outer size and grows the wall inward, value > 0 grows it outward.",
            {"object": "Box", "faces": ["Face6"], "value": -1},
        ),
        thickness_schema,
        thickness,
        mutating=True,
    )
