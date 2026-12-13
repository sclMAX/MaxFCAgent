# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.body, partdesign.pad, partdesign.pocket, partdesign.fillet, partdesign.chamfer."""

from .. import refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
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
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def pad(params):
    return _extrude("Pad", params)


def pocket(params):
    return _extrude("Pocket", params)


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
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def fillet(params):
    return _dress_up("Fillet", "Radius", params["radius"], params)


def chamfer(params):
    return _dress_up("Chamfer", "Size", params["size"], params)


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
