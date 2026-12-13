# SPDX-License-Identifier: LGPL-3.0-only
"""describe: what an object (or one of its faces, edges or vertices) is, from its workbench or generically (S11)."""

from .. import fmt, refs
from ..errors import BAD_REFERENCE, ToolError
from .document import DOCUMENT_PARAM, validity
from .topology import edge_info, face_info

_ELEMENT_LISTS = {"Face": "Faces", "Edge": "Edges", "Vertex": "Vertexes"}


def make_describe(adapters):
    def describe(params):
        doc = refs.find_document(params.get("document"))
        obj = refs.find_object(doc, params["object"])
        sub = params.get("sub")
        for adapter in adapters:
            if adapter.describe is not None and adapter.owns(obj):
                return dict(adapter.describe_object(obj, sub, doc), describer=adapter.name)
        return generic(obj, sub)

    return describe


def generic(obj, sub=None):
    """Name, type, validity, containers, global placement and bbox; ``sub`` adds its ``element`` geometry."""
    body, part = _containers(obj)
    info = {
        "describer": "core",
        "name": obj.Name,
        "label": obj.Label,
        "type": obj.TypeId,
        **validity(obj),
        "body": body,
        "part": part,
    }
    if hasattr(obj, "Placement") and hasattr(obj, "getGlobalPlacement"):
        info["placement"] = fmt.placement(obj.getGlobalPlacement())
    shape = _global_shape(obj)
    info["bbox"] = None if shape is None else fmt.bbox(shape)
    if sub is not None:
        if shape is None:
            raise ToolError(BAD_REFERENCE, "params.sub: %r has no shape" % obj.Name, {"path": "params.sub"})
        refs.subelement(obj, sub, "params.sub")
        kind = sub.rstrip("0123456789")
        index = int(sub[len(kind):])
        element = getattr(shape, _ELEMENT_LISTS[kind])[index - 1]
        if kind == "Face":
            info["element"] = face_info(index, element)
        elif kind == "Edge":
            info["element"] = edge_info(index, element)
        else:
            info["element"] = {"name": sub, "point": fmt.vec(element.Point)}
    return info


def _containers(obj):
    """Names of the PartDesign Body and the App::Part that hold ``obj`` (None when there is none)."""
    body = part = None
    parent = obj.getParentGeoFeatureGroup()
    while parent is not None:
        if body is None and parent.isDerivedFrom(refs.BODY):
            body = parent.Name
        if part is None and parent.isDerivedFrom("App::Part"):
            part = parent.Name
        parent = parent.getParentGeoFeatureGroup()
    return body, part


def _global_shape(obj):
    """A copy of ``obj.Shape`` placed in global coordinates (the placements of its containers applied)."""
    shape = getattr(obj, "Shape", None)
    if not hasattr(shape, "isNull") or shape.isNull():
        return None
    shape = shape.copy()
    if hasattr(obj, "Placement") and hasattr(obj, "getGlobalPlacement"):
        containers = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
        shape.Placement = containers.multiply(shape.Placement)
    return shape


def register(registry, adapters):
    registry.register(
        "describe",
        "Describe an object, or one face, edge or vertex of it (sub), in global coordinates. A workbench object "
        "is described by its workbench (describer: the workbench name). Otherwise: name, label, type, validity, "
        "global placement and bounding box, and the containing body and part; a face gives surface type, normal, "
        "center and area, an edge its curve type, length, endpoints and radius. Every name in the result can be "
        "passed to the other tools.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["object"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "object": {"type": "string", "description": "Object name or label."},
                "sub": {"type": "string", "description": 'Sub-element such as "Face6", "Edge3" or "Vertex1".'},
            },
        },
        make_describe(adapters),
    )
