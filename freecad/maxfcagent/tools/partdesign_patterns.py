# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.path_pattern, point_pattern, circular_pattern and multi_transform (wave 1, T6P, S6)."""

from .. import refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
from . import limits
from .document import DOCUMENT_PARAM
from .partdesign import (
    _FEWER,
    _SUPPRESSED,
    _TRANSFORMS,
    _axis_link,
    _axis_schema,
    _checked_solid,
    _linear_pattern_schema,
    _linear_setup,
    _originals,
    _plane_link,
    _polar_setup,
    _suppressed,
    _suppressed_made,
    _with_example,
)

_HINT = "Each copy must touch the solid it adds to, or overlap the solid it cuts from."


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _positive(params, name, path=None):
    path = path or "params." + name
    if name in params and params[name] <= 0:
        raise _invalid(path, "must be > 0, got %s" % params[name])


def _bounded(path, count, features):
    limits.within(path, count * len(features), limits.FEATURE_COPIES, "copies of features", _FEWER)


def _add(kind, params, owner, features, values, count=None):
    """Create the pattern with its Originals, set ``values`` and the shared options, and link it to the body.
    With ``count`` occurrences known, suppressed is checked first; otherwise call _suppressed_made once it is made."""
    suppressed = _suppressed(params, count) if count is not None else params.get("suppressed", [])
    # Added with its Originals already set: a Transformed feature without Originals is not a solid feature of
    # the body, so Body.newObject would neither link it nor move the Tip.
    feature = owner.Document.addObject("PartDesign::" + kind, kind)
    feature.Originals = features
    for prop, value in values.items():
        setattr(feature, prop, value)
    feature.SuppressedIndices = suppressed
    feature.TransformMode = _TRANSFORMS[params.get("transform", "features")]
    owner.addObject(feature)
    return feature


def _result(feature, owner):
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


# Tool spacing_mode -> (FreeCAD 26.3 PathPattern.SpacingMode, the sizes the mode takes).
_SPACING_MODES = {
    "count": ("Fixed count", ("count",)),
    "spacing": ("Fixed spacing", ("spacing",)),
    "count_and_spacing": ("Fixed count and spacing", ("count", "spacing")),
}
_ALIGN_ONLY = ("tangent_axis", "vertical_axis", "flip_tangent", "flip_vertical")


def _path_link(doc, path):
    if isinstance(path, str):
        return (refs.find_object(doc, path, "params.path", refs.SKETCH, "sketch"), [])
    base = refs.feature(refs.find_object(doc, path["object"], "params.path.object"))
    return (base, [refs.subelement(base, e, "params.path.edges[%d]" % i, ("Edge",)) for i, e in enumerate(path["edges"])])


def path_pattern(params):
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    mode = params.get("spacing_mode", "count")
    value, sizes = _SPACING_MODES[mode]
    for name in ("count", "spacing"):
        if name in sizes and name not in params:
            raise _invalid("params." + name, "is required in spacing_mode %s" % mode)
        if name in params and name not in sizes:
            raise _invalid("params." + name, "is not used in spacing_mode %s, which takes %s" % (mode, ", ".join(sizes)))
    _positive(params, "spacing")
    if not params.get("align", False):
        for name in _ALIGN_ONLY:
            if name in params:
                raise _invalid("params." + name, "has no effect without align: true")
    path = _path_link(doc, params["path"])
    if "count" in params:
        _bounded("params.count", params["count"], features)
    else:
        edges = [path[0].Shape.getElement(sub) for sub in path[1]] or path[0].Shape.Edges
        _bounded("params.spacing", limits.ratio(sum(e.Length for e in edges), params["spacing"]), features)
    values = {
        "Path": path,
        "SpacingMode": value,
        "StartOffset": params.get("start_offset", 0),
        "EndOffset": params.get("end_offset", 0),
        "CyclicOffset": params.get("cyclic_offset", 0),
        "Align": params.get("align", False),
        "FlipTangentAxis": params.get("flip_tangent", False),
        "FlipVerticalAxis": params.get("flip_vertical", False),
        "ReversePath": params.get("reverse_path", False),
        "RelativeToFirst": params.get("relative_to_first", False),
    }
    for name, prop in (("count", "Count"), ("spacing", "Spacing")):
        if name in params:
            values[prop] = params[name]
    for name, prop in (("tangent_axis", "TangentAxis"), ("vertical_axis", "VerticalAxis")):
        if name in params:
            values[prop] = _axis_link(doc, owner, params[name], "params." + name)
    # In the spacing modes the number of occurrences depends on the path's length.
    count = params["count"] if mode == "count" else None
    feature = _add("PathPattern", params, owner, features, values, count)
    _checked_solid(
        "partdesign.path_pattern",
        feature,
        "The path must be one connected chain of edges, and start_offset plus end_offset shorter than it. " + _HINT,
    )
    if count is None:
        _suppressed_made(feature)
    return _result(feature, owner)


def point_pattern(params):
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    count = len(sketch.Shape.Vertexes)
    if not count:
        raise ToolError(
            BAD_REFERENCE,
            "params.sketch: %s has no points or vertices (construction geometry does not count); add points "
            "with sketch.create geometry type point" % sketch.Name,
            {"path": "params.sketch"},
        )
    _bounded("params.sketch", count, features)
    index = params.get("origin_point_index", 0)
    if "origin_point_index" in params and params.get("relative_to_first", False):
        raise _invalid("params.origin_point_index", "has no effect with relative_to_first: true; give one of them")
    if index >= count:
        raise _invalid(
            "params.origin_point_index", "must be < %d, the number of vertices of %s, got %d" % (count, sketch.Name, index)
        )
    values = {
        "PointObject": (sketch, []),
        "OriginPointIndex": index,
        "RelativeToFirst": params.get("relative_to_first", False),
    }
    feature = _add("PointPattern", params, owner, features, values, count)  # one occurrence per vertex
    _checked_solid("partdesign.point_pattern", feature, _HINT)
    sketch.Visibility = False
    return _result(feature, owner)


def circular_pattern(params):
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    for name in ("radial_distance", "tangential_distance"):
        _positive(params, name)
    _bounded("params.number_circles", limits.ring_copies(params["number_circles"], params["radial_distance"],
                                                         params["tangential_distance"]), features)  # fmt: skip
    values = {
        "Axis": _axis_link(doc, owner, params["axis"], "params.axis"),
        "NumberCircles": params["number_circles"],
        "RadialDistance": params["radial_distance"],
        "TangentialDistance": params["tangential_distance"],
        "Symmetry": params.get("symmetry", 1),
        "StartAtShape": params.get("start_at_shape", False),
        "FlipBinormalAxis": params.get("flip_binormal", False),
    }
    if "binormal_axis" in params:
        values["BinormalAxis"] = _axis_link(doc, owner, params["binormal_axis"], "params.binormal_axis")
    feature = _add("CircularPattern", params, owner, features, values)
    _checked_solid("partdesign.circular_pattern", feature, _HINT)
    _suppressed_made(feature)
    return _result(feature, owner)


_LINEAR_STEP = ("spacing", "length", "spacings", "reversed", "direction2", "occurrences2", "spacing2", "length2",
                "spacings2", "reversed2")  # fmt: skip
# Each transformation type: (FreeCAD 26.3 type, required fields, optional fields).
_STEPS = {
    "linear": ("LinearPattern", ("direction", "occurrences"), _LINEAR_STEP),
    "polar": ("PolarPattern", ("axis", "occurrences"), ("angle", "spacing", "spacings", "reversed")),
    "mirrored": ("Mirrored", ("plane",), ()),
    "scaled": ("Scaled", ("factor", "occurrences"), ()),
}


def _step_values(doc, owner, step, path):
    """The FreeCAD type, property values, configure(feature) (or None) and the copies it makes of each one before it
    (a scaled step only sizes those) of one transformation, checked before
    anything is created; linear and polar steps take the rules of linear_pattern and polar_pattern."""
    kind, required, optional = _STEPS[step["type"]]
    for name in step:
        if name != "type" and name not in required + optional:
            raise _invalid(
                "%s.%s" % (path, name),
                "is not a field of a %s step (fields: %s)" % (step["type"], ", ".join(required + optional)),
            )
    for name in required:
        if name not in step:
            raise _invalid("%s.%s" % (path, name), "is required for a %s step" % step["type"])
    configure, copies = None, step.get("occurrences", 2)
    if step["type"] == "linear":
        copies, configure = _linear_setup(step, path)
        values = {"Direction": _axis_link(doc, owner, step["direction"], path + ".direction")}
        if "direction2" in step:
            values["Direction2"] = _axis_link(doc, owner, step["direction2"], path + ".direction2")
    elif step["type"] == "polar":
        configure = _polar_setup(step, path)
        values = {"Axis": _axis_link(doc, owner, step["axis"], path + ".axis")}
    elif step["type"] == "mirrored":
        values = {"MirrorPlane": _plane_link(doc, owner, step["plane"], path + ".plane")}
    else:
        _positive(step, "factor", path + ".factor")
        values, copies = {"Factor": step["factor"]}, 1
    if "occurrences" in step:
        values["Occurrences"] = step["occurrences"]
    if "reversed" in step:
        values["Reversed"] = step["reversed"]
    return kind, values, configure, copies


def multi_transform(params):
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    if not params["transformations"]:
        raise _invalid("params.transformations", "give at least one transformation")
    steps = [
        _step_values(doc, owner, step, "params.transformations[%d]" % i)
        for i, step in enumerate(params["transformations"])
    ]
    total = 1
    for *_, copies in steps:
        total *= copies
    _bounded("params.transformations", total, features)
    feature = _add("MultiTransform", params, owner, features, {})
    # As the GUI does: each step is a body feature without Originals, so it stays out of the solid chain.
    transformations = []
    for kind, values, configure, _ in steps:
        step = owner.newObject("PartDesign::" + kind, kind)
        for prop, value in values.items():
            setattr(step, prop, value)
        if configure:
            configure(step)
        step.Visibility = False
        transformations.append(step)
    feature.Transformations = transformations
    _checked_solid(
        "partdesign.multi_transform",
        feature,
        "A scaled step's occurrences must divide the number of copies of the steps before it. " + _HINT,
    )
    _suppressed_made(feature)
    result = _result(feature, owner)
    result["transformations"] = [step.Name for step in transformations]
    return result


_FEATURES = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Pads, pockets or other additive/subtractive features of one body to repeat, e.g. "
    '["Pocket"] for a hole. Not sketches.',
}
_SHARED = {
    "document": DOCUMENT_PARAM,
    "features": _FEATURES,
    "suppressed": _SUPPRESSED,
    "transform": {
        "type": "string",
        "enum": list(_TRANSFORMS),
        "description": "features (default): repeat the features; shape: repeat the whole body shape so far.",
    },
}
_AXIS_DOC = '"X", "Y" or "Z" (the body\'s origin axes), or {object, sub} for a straight edge'


def _schema(required, **properties):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["features"] + required,
        "properties": dict(_SHARED, **properties),
    }


def _length(description):
    return {"type": "number", "minimum": 0, "description": description}


def _flag(description):
    return {"type": "boolean", "description": description}


PATH_INPUT = _schema(
    ["path"],
    path={
        "type": ["string", "object"],
        "additionalProperties": False,
        "required": ["object", "edges"],
        "properties": {
            "object": {"type": "string", "description": "Sketch or feature (or body) that owns the edges."},
            "edges": {"type": "array", "items": {"type": "string"}, "description": 'Edge names such as "Edge3".'},
        },
        "description": "Path: a sketch name (all its edges), or {object, edges} for connected edges.",
    },
    spacing_mode={
        "type": "string",
        "enum": list(_SPACING_MODES),
        "description": "count (default): count copies spread over the whole path; spacing: one copy every "
        "spacing mm as far as the path goes; count_and_spacing: count copies spacing mm apart, fewer if the path "
        "is too short.",
    },
    count={"type": "integer", "minimum": 2, "maximum": limits.FEATURE_COPIES, "description": "Copies, the first included; in modes count and "
           "count_and_spacing."},  # fmt: skip
    spacing=_length("mm between copies along the path, > 0; in modes spacing and count_and_spacing."),
    start_offset=_length("mm of the path left unused at its start; default 0."),
    end_offset=_length("mm of the path left unused at its end; default 0."),
    cyclic_offset={"type": "number", "description": "Closed paths only: shift every copy along the path, mm."},
    align=_flag("Turn each copy to follow the path's direction (default false: copies are only moved)."),
    tangent_axis=_axis_schema("With align: the original's direction that follows the path, " + _AXIS_DOC + "."),
    vertical_axis=_axis_schema("With align: the original's direction kept upright, " + _AXIS_DOC + "."),
    flip_tangent=_flag("With align: reverse the tangent axis."),
    flip_vertical=_flag("With align: reverse the vertical axis."),
    reverse_path=_flag(
        "Go along the path from its end: the copies sit at the same places, but the first one (for suppressed and "
        "relative_to_first) is at the path's end, and align turns them the other way."
    ),
    relative_to_first=_flag(
        "Keep the first copy at the original's place (default false: the copies sit where the path, after "
        "start_offset, would carry the original from the path's start)."
    ),
)
POINT_INPUT = _schema(
    ["sketch"],
    sketch={
        "type": "string",
        "description": "Sketch (inside a body) whose vertices place the copies: its points, and also the ends of "
        "its lines and arcs.",
    },
    origin_point_index={
        "type": "integer",
        "minimum": 0,
        "description": "Vertex whose copy stays at the original's place; the others keep their offset from it. "
        "Default 0.",
    },
    relative_to_first=_flag(
        "Move the original by each vertex's position from the body origin instead; not with origin_point_index."
    ),
)
CIRCULAR_INPUT = _schema(
    ["axis", "number_circles", "radial_distance", "tangential_distance"],
    axis=_axis_schema("Centre axis of the rings: " + _AXIS_DOC + "."),
    number_circles={
        "type": "integer",
        "minimum": 1,
        "maximum": limits.FEATURE_COPIES,
        "description": "Rings of copies around the original; with start_at_shape the original's own ring counts.",
    },
    radial_distance=_length("mm between consecutive rings, > 0."),
    tangential_distance=_length(
        "Approximate mm between neighbouring copies on a ring, > 0: a ring of radius r holds "
        "floor(2*pi*r / tangential_distance) copies."
    ),
    symmetry={
        "type": "integer",
        "minimum": 1,
        "description": "Round each ring's copy count down to a multiple of this (e.g. 4 or 6); default 1.",
    },
    start_at_shape=_flag(
        "The original lies on the first ring around the axis (default false: the original is the centre and the "
        "first ring is radial_distance from it)."
    ),
    binormal_axis=_axis_schema("Direction from the centre to the first copy of each ring: " + _AXIS_DOC + "."),
    flip_binormal=_flag("Start each ring on the opposite side."),
)
_LINEAR = _linear_pattern_schema()["properties"]
STEP = {
    "type": "object",
    "additionalProperties": False,
    "required": ["type"],
    "properties": {
        "type": {"type": "string", "enum": list(_STEPS), "description": "linear, polar, mirrored or scaled."},
        "direction": _axis_schema("linear: " + _AXIS_DOC + "."),
        "spacing": _length(
            "linear: mm between consecutive copies; polar: degrees between consecutive copies, instead of angle. > 0."
        ),
        "spacings": {
            "type": "array",
            "items": {"type": "number"},
            "description": "linear (mm), polar (degrees): custom gaps, one per pair of consecutive copies "
            "(occurrences - 1 values, each > 0), instead of spacing.",
        },
        "axis": _axis_schema("polar: rotation axis, " + _AXIS_DOC + " or circular edge."),
        "angle": {"type": "number", "minimum": 0, "maximum": 360, "description": "polar: total degrees; default 360."},
        "occurrences": {"type": "integer", "minimum": 2, "maximum": limits.FEATURE_COPIES,
                        "description": "linear, polar, scaled: copies, the original included."},  # fmt: skip
        "reversed": _flag("linear, polar: go the other way."),
        "plane": {
            "type": ["string", "object"],
            "additionalProperties": False,
            "required": ["object", "sub"],
            "properties": {
                "object": {"type": "string", "description": "Feature (or body) that owns the face."},
                "sub": {"type": "string", "description": 'Planar face name such as "Face6".'},
            },
            "description": 'mirrored: "XY", "XZ" or "YZ" (the body\'s origin planes), {object, sub} for a planar '
            'face, or {object: a sketch, sub: "V_Axis" or "H_Axis"}.',
        },
        "factor": {"type": "number", "minimum": 0, "description": "scaled: size of the last copy, > 0 (2 doubles)."},
    },
}
for _name in ("length", "direction2", "occurrences2", "spacing2", "length2", "spacings2", "reversed2"):
    STEP["properties"][_name] = dict(_LINEAR[_name], description="linear: " + _LINEAR[_name]["description"])
MULTI_INPUT = _schema(
    ["transformations"],
    transformations={
        "type": "array",
        "items": STEP,
        "description": "Steps in order; each repeats all copies made so far. Fields per type, as in "
        "linear_pattern and polar_pattern: linear direction, occurrences, one of spacing, length or spacings, "
        "reversed, and for a grid direction2, occurrences2, one of spacing2, length2 or spacings2, reversed2; polar "
        "axis, occurrences, one of angle, spacing or spacings, reversed; mirrored plane; scaled factor, occurrences.",
    },
)


def register(registry):
    registry.register(
        "partdesign.path_pattern",
        _with_example(
            "Repeat features (pads, pockets) along a path: pattern along a sketch or edges, by count, spacing or "
            "both, with start and end offsets; align turns each copy to follow the path.",
            {"features": ["Pad001"], "path": "Sketch002", "count": 5, "align": True},
        ),
        PATH_INPUT,
        path_pattern,
        mutating=True,
    )
    registry.register(
        "partdesign.point_pattern",
        _with_example(
            "Repeat features (pads, pockets) on the points of a sketch: point pattern, one copy per vertex.",
            {"features": ["Pocket"], "sketch": "Sketch002"},
        ),
        POINT_INPUT,
        point_pattern,
        mutating=True,
    )
    registry.register(
        "partdesign.circular_pattern",
        _with_example(
            "Repeat features (pads, pockets) in concentric rings about an axis: circular pattern with a number of "
            "circles, the radial distance between rings and the tangential distance between copies on a ring, "
            "e.g. holes in a round grille.",
            {"features": ["Pocket"], "axis": "Z", "number_circles": 3, "radial_distance": 10, "tangential_distance": 8},
        ),
        CIRCULAR_INPUT,
        circular_pattern,
        mutating=True,
    )
    registry.register(
        "partdesign.multi_transform",
        _with_example(
            "Repeat features (pads, pockets) through chained transformations, multi transform: linear, polar, "
            "mirrored and scaled steps in order, each repeating all copies so far (3 linear then 4 polar gives "
            "12). The result lists the step features it made.",
            {
                "features": ["Pocket"],
                "transformations": [
                    {"type": "linear", "direction": "X", "occurrences": 3, "spacing": 10},
                    {"type": "polar", "axis": "Z", "occurrences": 4},
                ],
            },
        ),
        MULTI_INPUT,
        multi_transform,
        mutating=True,
    )
