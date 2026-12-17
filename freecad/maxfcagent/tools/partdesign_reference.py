# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.datum, shape_binder and clone: reference geometry, and shapes of other bodies (wave 1, T7)."""

import Part

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _checked_solid, _with_example
from .partdesign_primitives import _offset
from .sketch import _support

# kind -> (FreeCAD 26.3 type, attacher engine)
KINDS = {
    "plane": ("PartDesign::Plane", "Attacher::AttachEnginePlane"),
    "line": ("PartDesign::Line", "Attacher::AttachEngineLine"),
    "point": ("PartDesign::Point", "Attacher::AttachEnginePoint"),
    "coordinate_system": ("PartDesign::CoordinateSystem", "Attacher::AttachEngine3D"),
}
# The common 26.3 MapModes; FreeCAD's attacher decides which of them fit the given references.
MODES = {
    "flat_face": "FlatFace",
    "object_xy": "ObjectXY",
    "object_xz": "ObjectXZ",
    "object_yz": "ObjectYZ",
    "normal_to_edge": "NormalToEdge",
    "three_points": "ThreePointsPlane",
    "mid_plane": "MidPlane",
    "translate": "Translate",
    "object_x": "ObjectX",
    "object_y": "ObjectY",
    "object_z": "ObjectZ",
    "two_point": "TwoPointLine",
    "tangent": "Tangent",
    "intersection": "IntersectionLine",
    "object_origin": "ObjectOrigin",
    "vertex": "Vertex",
    "on_edge": "OnEdge",
    "center_of_mass": "CenterOfMass",
}
_TOOL_MODES = {v: k for k, v in MODES.items()}
_ORIGIN = {"XY": "XY_Plane", "XZ": "XZ_Plane", "YZ": "YZ_Plane", "X": "X_Axis", "Y": "Y_Axis", "Z": "Z_Axis", "O": "Origin"}


def _invalid(path, message, options=None):
    details = {"path": path}
    if options is not None:
        details["options"] = options
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), details)


def _owner(doc, params, objects):
    """params' body, else the body of the first referenced object, else the document's only body."""
    if "body" not in params:
        for obj in objects:
            parent = obj if obj.isDerivedFrom(refs.BODY) else obj.getParentGeoFeatureGroup()
            if parent is not None and parent.isDerivedFrom(refs.BODY):
                return parent
    where = {"plane": "XY"}
    if "body" in params:
        where["body"] = params["body"]
    return _support(doc, where)[0]


def _references(doc, params):
    """The datum's references as (object, sub) pairs, and its body."""
    items = params["references"]
    objects = [refs.find_object(doc, r["object"], "params.references[%d].object" % i) for i, r in enumerate(items)
               if isinstance(r, dict)]  # fmt: skip
    owner = _owner(doc, params, objects)
    links = []
    for i, ref in enumerate(items):
        path = "params.references[%d]" % i
        if isinstance(ref, str):
            if ref not in _ORIGIN:
                raise _invalid(path, "must be an origin element %s or {object, sub}, got %r" % (", ".join(_ORIGIN), ref),
                               list(_ORIGIN))  # fmt: skip
            links.append(([f for f in owner.Origin.OriginFeatures if f.Role == _ORIGIN[ref]][0], ""))
            continue
        obj = refs.find_object(doc, ref["object"], path + ".object")
        if "sub" not in ref:
            links.append((obj, ""))
            continue
        base = refs.feature(obj)
        links.append((base, refs.subelement(base, ref["sub"], path + ".sub")))
    return owner, links


def _mode(params, links):
    """The tool name and MapMode of the attachment: params' mode, else FreeCAD's best fit for the references."""
    engine = Part.AttachEngine(KINDS[params["kind"]][1])
    engine.References = links
    suggested = engine.suggestModes()
    options = [_TOOL_MODES[m] for m in suggested["allApplicableModes"] if m in _TOOL_MODES]
    kind = params["kind"].replace("_", " ")
    if not options:
        raise _invalid(
            "params.references",
            "these references do not place a %s with any mode; for a plane give a plane or face, an edge, or 3 "
            "vertices; for a line an edge, 2 vertices or 2 planes; for a point a vertex, an edge or a plane" % kind,
        )
    mode = params.get("mode")
    if mode is None:
        best = _TOOL_MODES.get(suggested["bestFitMode"])
        mode = best if best is not None else options[0]
    elif mode not in options:
        raise _invalid("params.mode", "%r does not place a %s on these references; options: %s"
                       % (mode, kind, ", ".join(options)), options)  # fmt: skip
    return mode


def _checked_attached(tool, feature, hint):
    """Recompute ``feature``; an attachment or binding error raises, so the call rolls back."""
    feature.recompute()
    if "Invalid" in feature.State or "Error" in feature.State or not feature.isValid() or feature.Shape.isNull():
        status = feature.getStatusString()
        raise ToolError(EXECUTION_ERROR, "%s: %s. %s" % (tool, status, hint), {"status": status})


def datum(params):
    doc = refs.find_document(params.get("document"))
    if not 1 <= len(params["references"]) <= 4:
        raise _invalid("params.references", "give 1 to 4 references")
    offset = _offset(params)
    owner, links = _references(doc, params)
    mode = _mode(params, links)
    type_id = KINDS[params["kind"]][0]
    feature = owner.newObject(type_id, type_id.split("::")[1])
    feature.AttachmentSupport = links
    feature.MapMode = MODES[mode]
    feature.AttachmentOffset = offset
    _checked_attached("partdesign.datum", feature, "Check the references and the mode.")
    return {
        "name": feature.Name,
        "label": feature.Label,
        "body": owner.Name,
        "mode": mode,
        "placement": fmt.placement(feature.Placement),
    }


def shape_binder(params):
    doc = refs.find_document(params.get("document"))
    sub_shape = params.get("sub_shape", False)
    sources = params["sources"]
    if not sources:
        raise _invalid("params.sources", "give at least one source")
    if len(sources) > 1 and not sub_shape:
        raise _invalid("params.sources", "a shape binder binds one object; set sub_shape to bind several")
    support = []
    for i, source in enumerate(sources):
        path = "params.sources[%d]" % i
        obj = refs.find_object(doc, source["object"], path + ".object")
        subs = source.get("subs", [])
        if subs:
            obj = refs.feature(obj)
            subs = [refs.subelement(obj, s, "%s.subs[%d]" % (path, j)) for j, s in enumerate(subs)]
        support.append((obj, subs or [""]))
    owner = _owner(doc, params, [])
    kind = "SubShapeBinder" if sub_shape else "ShapeBinder"
    binder = owner.newObject("PartDesign::" + kind, "Binder" if sub_shape else kind)
    binder.Support = support
    _checked_attached("partdesign.shape_binder", binder, "Bind faces, edges or vertices that exist on the source.")
    shape = binder.Shape
    return {
        "name": binder.Name,
        "label": binder.Label,
        "body": owner.Name,
        "solids": len(shape.Solids),
        "faces": len(shape.Faces),
        "edges": len(shape.Edges),
    }


def clone(params):
    doc = refs.find_document(params.get("document"))
    source = refs.find_object(doc, params["source"], "params.source")
    shape = source.Shape if hasattr(source, "Shape") else None
    if shape is None or shape.isNull() or not shape.Solids:
        raise ToolError(
            BAD_REFERENCE,
            "params.source: %s has no solid to clone; give a body with a solid feature, or a solid Part object"
            % source.Name,
            {"path": "params.source"},
        )
    copy = doc.addObject("PartDesign::Body", "Body")
    copy.BaseFeature = source  # what PartDesign_Clone does: the new body starts from the source's shape
    _checked_solid("partdesign.clone", copy.Tip, "Clone a body or Part object with a valid solid.")
    return {"name": copy.Name, "label": copy.Label, "body": copy.Name, "base_feature": copy.Tip.Name}


_VECTOR = {"type": "array", "items": {"type": "number"}}
_BODY = {"type": "string", "description": "Body name or label; default: the references' body, or the only body."}

DATUM_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "references"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "kind": {"type": "string", "enum": list(KINDS)},
        "body": _BODY,
        "references": {
            "type": "array",
            "items": {
                "type": ["string", "object"],
                "additionalProperties": False,
                "required": ["object"],
                "properties": {
                    "object": {"type": "string", "description": "Feature, body or datum."},
                    "sub": {"type": "string", "description": 'Element such as "Face6", "Edge1" or "Vertex3"; '
                            "leave out for the whole object (a datum)."},
                },
            },
            "description": 'Body origin elements "XY", "XZ", "YZ", "X", "Y", "Z", "O", or {object, sub}; 1 to 4.',
        },
        "mode": {"type": "string", "enum": list(MODES), "description": "How the datum sits on the references; "
                 "default: FreeCAD's best fit. A mode that does not fit is an error listing those that do."},
        "position": dict(_VECTOR, description="[x, y, z] offset in mm in the attached axes; z is along the normal."),
        "rotation": {
            "type": "object",
            "additionalProperties": False,
            "required": ["axis", "angle"],
            "properties": {"axis": _VECTOR, "angle": {"type": "number", "description": "Degrees."}},
            "description": "Turn about axis (in the attached axes), after position.",
        },
    },
}

DATUM_DOC = (
    "Add a datum plane, line, point or coordinate system to a PartDesign body, attached to references: origin "
    "planes, axes and point, faces, edges, vertices or other datums of the same body. Modes by kind: plane and "
    "coordinate_system flat_face (on a plane or face), object_xy/xz/yz, normal_to_edge (at the edge start), "
    "three_points, mid_plane (between 2 planes), translate (at a vertex); line object_x/y/z, two_point (an edge or "
    "2 vertices), tangent, intersection (of 2 planes); point object_origin, vertex, on_edge, center_of_mass. "
    "position and rotation offset it in the attached axes. Sketch on a datum plane with sketch.create face "
    '{object: <datum>, sub: "Face1"}; use it as a pattern or revolution axis like any face or edge.'
)

BINDER_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sources"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "body": {"type": "string", "description": "Body that receives the binder; default: the only body."},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["object"],
                "properties": {
                    "object": {"type": "string", "description": "Body, feature or Part object to bind."},
                    "subs": {"type": "array", "items": {"type": "string"},
                             "description": 'Faces, edges or vertices such as "Face6"; leave out for the whole shape.'},
                },
            },
            "description": "What to bind; several only with sub_shape.",
        },
        "sub_shape": {"type": "boolean", "description": "Use a SubShapeBinder (several sources, follows the "
                      "source's placement) instead of a ShapeBinder."},
    },
}

BINDER_DOC = (
    "Bring faces, edges or a whole shape of another body or Part object into a body, as a binder that follows the "
    "source. Features of the body can then use it: sketch.create face {object: <binder>, sub: \"Face1\"}, a datum "
    "on it, or a pocket up to it. The result counts the binder's solids, faces and edges."
)

CLONE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["source"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "source": {"type": "string", "description": "Body or solid Part object to clone."},
    },
}

CLONE_DOC = (
    "Clone a body: a new PartDesign body whose base feature is the source's shape, as PartDesign Clone does. It "
    "follows later changes of the source; add pads, pockets and other features on top of it."
)


def register(registry):
    registry.register(
        "partdesign.datum",
        _with_example(DATUM_DOC, {"kind": "plane", "references": ["XY"], "position": [0, 0, 10],
                                  "rotation": {"axis": [1, 0, 0], "angle": 30}}),  # fmt: skip
        DATUM_INPUT,
        datum,
        mutating=True,
    )
    registry.register(
        "partdesign.shape_binder",
        _with_example(BINDER_DOC, {"body": "Body001", "sources": [{"object": "Pad", "subs": ["Face6"]}]}),
        BINDER_INPUT,
        shape_binder,
        mutating=True,
    )
    registry.register("partdesign.clone", _with_example(CLONE_DOC, {"source": "Body"}), CLONE_INPUT, clone, mutating=True)
