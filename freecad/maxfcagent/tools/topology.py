# SPDX-License-Identifier: LGPL-3.0-only
"""shape.topology: faces and edges with their geometry, to pick sub-elements."""

from .. import fmt, refs
from ..errors import BAD_REFERENCE, ToolError
from .document import DOCUMENT_PARAM


def face_info(index, face):
    surface = face.Surface
    info = {
        "name": "Face%d" % index,
        "surface": type(surface).__name__,
        "area": fmt.num(face.Area),
        "center": fmt.vec(face.CenterOfMass),
    }
    if info["surface"] == "Plane":
        u0, u1, v0, v1 = face.ParameterRange
        info["normal"] = fmt.vec(face.normalAt((u0 + u1) / 2, (v0 + v1) / 2))
    elif hasattr(surface, "Axis"):
        info["axis"] = fmt.vec(surface.Axis)
    if hasattr(surface, "Radius"):
        info["radius"] = fmt.num(surface.Radius)
    return info


def edge_info(index, edge):
    curve = edge.Curve
    info = {
        "name": "Edge%d" % index,
        "curve": type(curve).__name__,
        "length": fmt.num(edge.Length),
        "start": fmt.vec(edge.Vertexes[0].Point),
        "end": fmt.vec(edge.Vertexes[-1].Point),
    }
    if info["curve"] == "Circle":
        info["radius"] = fmt.num(curve.Radius)
        info["center"] = fmt.vec(curve.Center)
        info["axis"] = fmt.vec(curve.Axis)
    return info


def topology(params):
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["object"])
    shape = getattr(obj, "Shape", None)
    if not hasattr(shape, "isNull") or shape.isNull():
        raise ToolError(BAD_REFERENCE, "params.object: %r has no shape" % obj.Name, {"path": "params.object"})
    return {
        "object": obj.Name,
        "volume": fmt.num(shape.Volume),
        "bbox": fmt.bbox(shape),
        "faces": [face_info(i + 1, f) for i, f in enumerate(shape.Faces)],
        "edges": [edge_info(i + 1, e) for i, e in enumerate(shape.Edges)],
    }


def register(registry):
    registry.register(
        "shape.topology",
        "List the faces (surface type, normal, center, area) and edges (curve type, length, endpoints, "
        "circle radius) of an object's shape, to pick faces and edges by geometry.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["object"],
            "properties": {"document": DOCUMENT_PARAM, "object": {"type": "string"}},
        },
        topology,
    )
