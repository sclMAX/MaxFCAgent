# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.body, pad, pocket, revolution, groove, loft, pipe, fillet, chamfer, polar_pattern and linear_pattern."""

import json

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM


def body(params):
    doc = refs.find_document(params.get("document"))
    obj = doc.addObject("PartDesign::Body", "Body")
    return {"name": obj.Name, "label": obj.Label}


def _extrude(kind, params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    through_all = params.get("through_all", False)
    if not through_all and "length" not in params:
        raise ToolError(
            INVALID_PARAMS, "params.length: is required unless through_all is true", {"path": "params.length"}
        )
    if through_all and "length" in params:
        raise ToolError(
            INVALID_PARAMS, "params.length: give either length or through_all, not both", {"path": "params.length"}
        )
    if params.get("midplane", False) and params.get("reversed", False):
        raise ToolError(
            INVALID_PARAMS, "params.reversed: has no effect with midplane; give one of them", {"path": "params.reversed"}
        )
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Profile = sketch
    if through_all:
        # Pad has no ThroughAll type in FreeCAD 26.3; "to last face" is its equivalent.
        feature.Type = "ThroughAll" if kind == "Pocket" else "UpToLast"
    else:
        feature.Type = "Length"
        feature.Length = params["length"]
    feature.Reversed = params.get("reversed", False)
    if params.get("midplane", False):
        # Midplane is deprecated in 26.3 in favour of SideType.
        feature.SideType = "Symmetric"
    _checked_solid("partdesign." + kind.lower(), feature, _EXTRUDE_HINTS[kind])
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


_PROFILE_HINT = "The profile must be closed and not self-intersecting"
_EXTRUDE_HINTS = {
    "Pad": _PROFILE_HINT + ".",
    "Pocket": _PROFILE_HINT + ", or it removes all the material; make it smaller or shallower.",
}


def pad(params):
    return _extrude("Pad", params)


def pocket(params):
    return _extrude("Pocket", params)


# mm^3: a 0.01 mm cube, far below any real feature yet far above the volume noise of a degenerate shape
# (FreeCAD's confusion tolerance is 1e-7 mm). A self-intersecting profile can give a negative volume.
_MIN_VOLUME = 1e-6


def _checked_solid(tool, feature, hint):
    """Recompute ``feature`` now; a missing, invalid or empty solid raises, so the call's transaction rolls back."""
    feature.recompute()
    shape = feature.Shape
    status = feature.getStatusString()
    reasons = []
    if "Invalid" in feature.State or "Error" in feature.State or not feature.isValid():
        reasons.append(status)
    volume = 0 if shape.isNull() or not shape.Solids else shape.Volume
    if volume <= _MIN_VOLUME:
        reasons.append("leaves no material (volume %g mm³)" % volume)
    elif not shape.isValid():
        reasons.append("gives an invalid shape")
    if reasons:
        raise ToolError(
            EXECUTION_ERROR,
            "%s: gives no valid solid: %s. %s" % (tool, "; ".join(reasons), hint),
            {"status": status},
        )


_REVOLVE_HINT = (
    "The profile must be closed and lie on one side of the axis, in the same plane as the axis, without "
    "crossing it; move the profile or pick another axis."
)


def _revolve(kind, params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    angle = params.get("angle", 360)
    if not 0 < angle <= 360:
        raise ToolError(INVALID_PARAMS, "params.angle: must be > 0 and <= 360, got %s" % angle, {"path": "params.angle"})
    if params.get("symmetric", False) and params.get("reversed", False):
        raise ToolError(
            INVALID_PARAMS, "params.reversed: has no effect with symmetric; give one of them", {"path": "params.reversed"}
        )
    axis = _axis_link(doc, owner, params["axis"], "params.axis", sketch)
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Profile = sketch
    feature.ReferenceAxis = axis
    feature.Type = "Angle"
    feature.Angle = angle
    feature.Reversed = params.get("reversed", False)
    if params.get("symmetric", False):
        feature.SideType = "Symmetric"
    _checked_solid("partdesign." + kind.lower(), feature, _REVOLVE_HINT)
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def revolution(params):
    return _revolve("Revolution", params)


def groove(params):
    return _revolve("Groove", params)


def _add_or_subtract(params, kind):
    return ("Subtractive" if params.get("subtractive", False) else "Additive") + kind


def loft(params):
    doc = refs.find_document(params.get("document"))
    names = params["sketches"]
    if len(names) < 2:
        raise ToolError(
            INVALID_PARAMS,
            "params.sketches: a loft needs at least two sketches (the first profile and one more section), got %d"
            % len(names),
            {"path": "params.sketches"},
        )
    sketches = [
        refs.find_object(doc, name, "params.sketches[%d]" % i, refs.SKETCH, "sketch") for i, name in enumerate(names)
    ]
    owner = refs.body_of(sketches[0], "params.sketches[0]")
    feature = owner.newObject("PartDesign::" + _add_or_subtract(params, "Loft"), "Loft")
    feature.Profile = sketches[0]
    feature.Sections = sketches[1:]
    feature.Ruled = params.get("ruled", False)
    feature.Closed = params.get("closed", False)
    _checked_solid(
        "partdesign.loft",
        feature,
        "Each sketch must be one closed profile on its own plane (e.g. offset sketches), listed in order along "
        "the loft; a closed loft needs at least three sections that go around.",
    )
    for sketch in sketches:
        sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


_TRANSITIONS = {"transformed": "Transformed", "right_corner": "Right corner", "round_corner": "Round corner"}
_ORIENTATIONS = {"standard": "Standard", "fixed": "Fixed", "frenet": "Frenet"}


def pipe(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    path = params["path"]
    if isinstance(path, str):
        spine = (refs.find_object(doc, path, "params.path", refs.SKETCH, "sketch"), [])
    else:
        base = refs.feature(refs.find_object(doc, path["object"], "params.path.object"))
        edges = [
            refs.subelement(base, e, "params.path.edges[%d]" % i, ("Edge",)) for i, e in enumerate(path["edges"])
        ]
        spine = (base, edges)
    feature = owner.newObject("PartDesign::" + _add_or_subtract(params, "Pipe"), "Pipe")
    feature.Profile = sketch
    feature.Spine = spine
    feature.Transition = _TRANSITIONS[params.get("transition", "transformed")]
    feature.Mode = _ORIENTATIONS[params.get("orientation", "standard")]
    _checked_solid(
        "partdesign.pipe",
        feature,
        "The profile must be closed and cross the path (not lie in the path's plane); the path must be one "
        "connected chain of edges whose bends are wider than the profile.",
    )
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def _dress_up(kind, size_property, size, params):
    doc = refs.find_document(params.get("document"))
    base = refs.feature(refs.find_object(doc, params["object"]))
    owner = refs.body_of(base, "params.object")
    if owner.Tip != base:
        raise ToolError(
            BAD_REFERENCE,
            "params.object: %s applies to the tip of body %s, which is %s, not %s"
            % (kind.lower(), owner.Name, owner.Tip.Name if owner.Tip else None, base.Name),
            {"path": "params.object", "options": [owner.Name, owner.Tip.Name] if owner.Tip else [owner.Name]},
        )
    if not params["edges"]:
        raise ToolError(INVALID_PARAMS, "params.edges: give at least one edge", {"path": "params.edges"})
    edges = [refs.subelement(base, e, "params.edges[%d]" % i, ("Edge",)) for i, e in enumerate(params["edges"])]
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Base = (base, edges)
    setattr(feature, size_property, size)
    _checked_solid(
        "partdesign." + kind.lower(),
        feature,
        "The %s is too large for the edge or the edge is on a lofted/B-spline face; try a smaller %s or other "
        "edges." % (size_property.lower(), size_property.lower()),
    )
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def fillet(params):
    return _dress_up("Fillet", "Radius", params["radius"], params)


def chamfer(params):
    return _dress_up("Chamfer", "Size", params["size"], params)


_ORIGIN_AXES = {"X": "X_Axis", "Y": "Y_Axis", "Z": "Z_Axis"}
_ADD_SUB = "PartDesign::FeatureAddSub"  # pads, pockets and other features a pattern can repeat


def _originals(doc, names):
    """The features to repeat, all in one body; returns (body, features)."""
    if not names:
        raise ToolError(INVALID_PARAMS, "params.features: give at least one feature", {"path": "params.features"})
    owner, features = None, []
    for index, name in enumerate(names):
        path = "params.features[%d]" % index
        obj = refs.find_object(doc, name, path)
        body = refs.body_of(obj, path)
        if owner is None:
            owner = body
        if body != owner:
            raise ToolError(
                BAD_REFERENCE,
                "%s: %s is in body %s, but %s is in body %s; a pattern repeats features of one body"
                % (path, obj.Name, body.Name, features[0].Name, owner.Name),
                {"path": path, "options": _add_sub_names(owner)},
            )
        if not obj.isDerivedFrom(_ADD_SUB):
            options = _add_sub_names(owner)
            raise ToolError(
                BAD_REFERENCE,
                "%s: %s is a %s; a pattern repeats pads, pockets and other additive or subtractive features: %s"
                % (path, obj.Name, obj.TypeId, ", ".join(options) or "none yet"),
                {"path": path, "options": options},
            )
        features.append(obj)
    return owner, features


def _add_sub_names(body):
    return [o.Name for o in body.Group if o.isDerivedFrom(_ADD_SUB)]


_SKETCH_AXES = ("V_Axis", "H_Axis")


def _axis_link(doc, owner, ref, path, sketch=None):
    """A body origin axis "X"/"Y"/"Z", an axis of ``sketch`` "V_Axis"/"H_Axis" (when given), or an edge
    {object, sub}, as a link-sub value."""
    if isinstance(ref, str):
        if sketch is not None and ref in _SKETCH_AXES:
            return (sketch, [ref])
        if ref not in _ORIGIN_AXES:
            named = "X, Y, Z (the body's origin axes)"
            options = list(_ORIGIN_AXES)
            if sketch is not None:
                named = "V_Axis, H_Axis (the sketch's axes), " + named
                options = list(_SKETCH_AXES) + options
            raise ToolError(
                INVALID_PARAMS,
                "%s: must be %s or an edge {object, sub}, got %r" % (path, named, ref),
                {"path": path, "options": options},
            )
        role = _ORIGIN_AXES[ref]
        return ([f for f in owner.Origin.OriginFeatures if f.Role == role][0], [""])
    base = refs.feature(refs.find_object(doc, ref["object"], path + ".object"))
    return (base, [refs.subelement(base, ref["sub"], path + ".sub", ("Edge",))])


def _pattern(kind, axis_property, axis_field, params, configure):
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    axis = _axis_link(doc, owner, params[axis_field], "params." + axis_field)
    # Added with its Originals already set: a Transformed feature without Originals is not
    # a solid feature of the body, so Body.newObject would neither link it nor move the Tip.
    feature = doc.addObject("PartDesign::" + kind, kind)
    feature.Originals = features
    setattr(feature, axis_property, axis)
    feature.Occurrences = params["occurrences"]
    feature.Reversed = params.get("reversed", False)
    configure(feature)
    owner.addObject(feature)
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def polar_pattern(params):
    angle = params.get("angle", 360)
    if not 0 < angle <= 360:
        raise ToolError(INVALID_PARAMS, "params.angle: must be > 0 and <= 360, got %s" % angle, {"path": "params.angle"})

    def configure(feature):
        feature.Angle = angle  # the default "Extent" mode: angle is the total span

    return _pattern("PolarPattern", "Axis", "axis", params, configure)


def linear_pattern(params):
    spacing = params["spacing"]
    if spacing <= 0:
        raise ToolError(INVALID_PARAMS, "params.spacing: must be > 0, got %s" % spacing, {"path": "params.spacing"})

    def configure(feature):
        feature.Mode = "Spacing"
        feature.Offset = spacing

    return _pattern("LinearPattern", "Direction", "direction", params, configure)


def _extrude_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sketch"],
        "properties": {
            "document": DOCUMENT_PARAM,
            "sketch": {"type": "string", "description": "Sketch name or label (inside a body)."},
            "length": {"type": "number", "minimum": 0, "description": "mm; required unless through_all, and not allowed with it."},
            "through_all": {"type": "boolean", "description": "Go through the whole solid (pad: up to its last face)."},
            "reversed": {"type": "boolean", "description": "Go against the sketch normal. Not allowed with midplane."},
            "midplane": {"type": "boolean", "description": "Symmetric to the sketch plane."},
        },
    }


def _dress_up_schema(size_name, size_doc):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["object", "edges", size_name],
        "properties": {
            "document": DOCUMENT_PARAM,
            "object": {"type": "string", "description": "The body or its tip feature."},
            "edges": {"type": "array", "items": {"type": "string"}, "description": 'Edge names such as "Edge3".'},
            size_name: {"type": "number", "minimum": 0, "description": size_doc},
        },
    }


def _axis_schema(description):
    return {
        "type": ["string", "object"],
        "additionalProperties": False,
        "required": ["object", "sub"],
        "properties": {
            "object": {"type": "string", "description": "Feature (or body) that owns the edge."},
            "sub": {"type": "string", "description": 'Edge name such as "Edge3".'},
        },
        "description": description,
    }


_SKETCH_PARAM = {"type": "string", "description": "Profile sketch name or label (inside a body), a closed profile."}
_SUBTRACTIVE_PARAM = {"type": "boolean", "description": "Cut the shape out of the solid instead of adding it."}


def _revolve_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sketch", "axis"],
        "properties": {
            "document": DOCUMENT_PARAM,
            "sketch": _SKETCH_PARAM,
            "axis": _axis_schema(
                'Revolution axis: "V_Axis" or "H_Axis" (the sketch\'s vertical or horizontal axis), "X", "Y" or '
                '"Z" (the body\'s origin axes), or {object, sub} for a straight edge. The profile must stay on one '
                "side of it."
            ),
            "angle": {"type": "number", "minimum": 0, "maximum": 360, "description": "Degrees, > 0; default 360."},
            "symmetric": {"type": "boolean", "description": "Spread the angle evenly to both sides of the sketch."},
            "reversed": {"type": "boolean", "description": "Turn the other way. Not allowed with symmetric."},
        },
    }


def _with_example(doc, example):
    return "%s Example: %s" % (doc, json.dumps(example))


def _pattern_schema(axis_field, axis_doc, size_field, size_schema, required):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": {
            "document": DOCUMENT_PARAM,
            "features": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Pads, pockets or other additive/subtractive features of one body to repeat, "
                'e.g. ["Pocket"] for a hole. Not sketches.',
            },
            axis_field: _axis_schema(axis_doc),
            "occurrences": {"type": "integer", "minimum": 2, "description": "Total count, the original included."},
            size_field: size_schema,
            "reversed": {"type": "boolean", "description": "Go the other way (default false)."},
        },
    }


def register(registry):
    registry.register(
        "partdesign.body",
        "Create a PartDesign Body, the container for sketches and solid features.",
        {"type": "object", "additionalProperties": False, "properties": {"document": DOCUMENT_PARAM}},
        body,
        mutating=True,
    )
    registry.register(
        "partdesign.pad",
        "Extrude a sketch into a solid (pad): by length or through all, reversed or midplane.",
        _extrude_schema(),
        pad,
        mutating=True,
    )
    registry.register(
        "partdesign.pocket",
        "Cut a sketch profile into the solid (pocket, hole): by length or through all, reversed or midplane.",
        _extrude_schema(),
        pocket,
        mutating=True,
    )
    registry.register(
        "partdesign.revolution",
        _with_example(
            "Revolve a sketch profile about an axis into a solid (revolution, lathe, turned part, vase): full turn "
            "or a partial angle, symmetric or reversed.",
            {"sketch": "Sketch", "axis": "V_Axis", "angle": 360},
        ),
        _revolve_schema(),
        revolution,
        mutating=True,
    )
    registry.register(
        "partdesign.groove",
        _with_example(
            "Cut by revolving a sketch profile about an axis (groove, revolved cut, turned recess): full turn or a "
            "partial angle, symmetric or reversed.",
            {"sketch": "Sketch001", "axis": "Z", "angle": 360},
        ),
        _revolve_schema(),
        groove,
        mutating=True,
    )
    registry.register(
        "partdesign.loft",
        _with_example(
            "Loft a solid through two or more section sketches in order, e.g. a rectangle and a circle on offset "
            "sketches: smooth or ruled, open or closed; subtractive cuts it out of the solid.",
            {"sketches": ["Sketch", "Sketch001"], "ruled": False},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["sketches"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "sketches": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Two or more closed section sketches of one body, in loft order; the first is "
                    "the profile.",
                },
                "ruled": {"type": "boolean", "description": "Straight faces between sections (default smooth)."},
                "closed": {"type": "boolean", "description": "Loft back from the last section to the first."},
                "subtractive": _SUBTRACTIVE_PARAM,
            },
        },
        loft,
        mutating=True,
    )
    registry.register(
        "partdesign.pipe",
        _with_example(
            "Sweep a sketch profile along a path (pipe, sweep, tube, handle): the path is a sketch or edges; "
            "subtractive cuts it out of the solid.",
            {"sketch": "Sketch", "path": "Sketch001", "orientation": "standard"},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["sketch", "path"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "sketch": _SKETCH_PARAM,
                "path": {
                    "type": ["string", "object"],
                    "additionalProperties": False,
                    "required": ["object", "edges"],
                    "properties": {
                        "object": {"type": "string", "description": "Sketch or feature (or body) that owns the edges."},
                        "edges": {"type": "array", "items": {"type": "string"}, "description": 'Edge names such as "Edge3".'},
                    },
                    "description": "Path: a sketch name (all its edges), or {object, edges} for connected edges.",
                },
                "transition": {
                    "type": "string",
                    "enum": list(_TRANSITIONS),
                    "description": "How the sweep turns at sharp path corners; default transformed.",
                },
                "orientation": {
                    "type": "string",
                    "enum": list(_ORIENTATIONS),
                    "description": "How the profile turns along the path: standard (default), fixed (never turns) "
                    "or frenet (follows the path's curvature, for helices).",
                },
                "subtractive": _SUBTRACTIVE_PARAM,
            },
        },
        pipe,
        mutating=True,
    )
    registry.register(
        "partdesign.fillet",
        "Round edges of the body's tip feature with a fillet radius. Pick edges with shape.topology.",
        _dress_up_schema("radius", "Fillet radius in mm."),
        fillet,
        mutating=True,
    )
    registry.register(
        "partdesign.chamfer",
        "Bevel edges of the body's tip feature with an equal-distance chamfer. Pick edges with shape.topology.",
        _dress_up_schema("size", "Chamfer size in mm."),
        chamfer,
        mutating=True,
    )
    registry.register(
        "partdesign.polar_pattern",
        "Repeat features (e.g. a hole pocket) around an axis: polar or circular pattern, bolt circle. "
        "With angle 360 the occurrences are spread evenly (4 gives 90 degrees apart); with a smaller angle the "
        "first and last copies are angle apart. Counter-clockwise about the axis direction unless reversed. "
        "Model one hole, then pattern its pocket around the bore axis.",
        _pattern_schema(
            "axis",
            'Rotation axis: "X", "Y" or "Z" (the body\'s origin axes), or {object, sub} for a straight edge or '
            "a circular edge, whose center axis is used.",
            "angle",
            {"type": "number", "minimum": 0, "maximum": 360, "description": "Total angle in degrees, > 0; default 360."},
            ["features", "axis", "occurrences"],
        ),
        polar_pattern,
        mutating=True,
    )
    registry.register(
        "partdesign.linear_pattern",
        "Repeat features (e.g. a hole pocket) in a row along a direction: linear or rectangular pattern, "
        "with spacing between consecutive copies. The copies go along the direction from the original unless "
        "reversed.",
        _pattern_schema(
            "direction",
            'Direction: "X", "Y" or "Z" (the body\'s origin axes), or {object, sub} for a straight edge.',
            "spacing",
            {"type": "number", "minimum": 0, "description": "Distance between consecutive copies in mm, > 0."},
            ["features", "direction", "occurrences", "spacing"],
        ),
        linear_pattern,
        mutating=True,
    )
