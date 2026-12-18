# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.datum and part.attachment (T9). Wave 3, odd/tasks/wave3-part.md."""

import FreeCAD as App

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .partdesign_primitives import _offset
from .partdesign_reference import _TOOL_MODES, DATUM_INPUT, KINDS, MODES, _checked_attached, _invalid, _mode

_TYPES = {"plane": "Part::DatumPlane", "line": "Part::DatumLine", "point": "Part::DatumPoint",
          "coordinate_system": "Part::LocalCoordinateSystem"}  # fmt: skip
_KIND_OF_ENGINE = {engine: kind for kind, (_type, engine) in KINDS.items()}


def _container_name(container):
    return "the document root" if container is None else container.Name


def _links(doc, items, container, path="params.references"):
    """(object, sub) pairs. A reference must share the attached object's container: 26.3 ignores the placement
    of an App::Part or Body between them, and silently places the object wrong."""
    if not 1 <= len(items) <= 4:
        raise _invalid(path, "give 1 to 4 references")
    links = []
    for i, ref in enumerate(items):
        where = "%s[%d]" % (path, i)
        obj = refs.find_object(doc, ref["object"], where + ".object")
        parent = obj.getParentGeoFeatureGroup()
        if parent != container:
            body = parent if parent is not None and parent.isDerivedFrom(refs.BODY) else None
            fix = ("give the body %s itself with the same sub" % body.Name if body is not None and container is None
                   else "move the attached object into %s, or reference an object of %s"
                   % (_container_name(parent), _container_name(container)))  # fmt: skip
            raise _invalid(where + ".object", "%s is in %s but the attached object is in %s; FreeCAD would ignore "
                           "the container's placement. %s" % (obj.Name, _container_name(parent),
                                                              _container_name(container), fix))  # fmt: skip
        links.append((obj, refs.subelement(obj, ref["sub"], where + ".sub") if "sub" in ref else ""))
    return links


def _checked(tool, obj, hint):
    if hasattr(obj, "Shape"):
        return _checked_attached(tool, obj, hint)
    obj.recompute()  # a coordinate system has no shape
    if "Invalid" in obj.State or "Error" in obj.State or not obj.isValid():
        raise ToolError(EXECUTION_ERROR, "%s: %s. %s" % (tool, obj.getStatusString(), hint))


def _attached(obj):
    """The object's current [(object, sub)] references, flattened; empty when it is not attached."""
    if obj.MapMode == "Deactivated":
        return []
    return [(o, s) for o, subs in obj.AttachmentSupport for s in subs]


def _result(obj):
    links = _attached(obj)
    return {
        "name": obj.Name,
        "label": obj.Label,
        "type": obj.TypeId,
        "container": getattr(obj.getParentGeoFeatureGroup(), "Name", None),
        "mode": _TOOL_MODES.get(obj.MapMode, obj.MapMode) if links else None,
        "references": [dict({"object": o.Name}, **({"sub": s} if s else {})) for o, s in links],
        "offset": fmt.placement(obj.AttachmentOffset),
        "placement": fmt.placement(obj.Placement),
    }


def datum(params):
    doc = refs.find_document(params.get("document"))
    items = params.get("references", [])
    if "mode" in params and not items:
        raise _invalid("params.mode", "needs references; without them position and rotation place the datum")
    if "container" in params:
        container = refs.find_object(doc, params["container"], "params.container")
        if not container.isDerivedFrom("App::Part"):
            raise _invalid("params.container", "%s is a %s, not an App::Part; for a datum in a PartDesign body use "
                           "partdesign.datum" % (container.Name, container.TypeId))  # fmt: skip
    elif items:
        container = refs.find_object(doc, items[0]["object"], "params.references[0].object").getParentGeoFeatureGroup()
        container = container if container is not None and container.isDerivedFrom("App::Part") else None
    else:
        container = None
    offset = _offset(params)
    links = _links(doc, items, container) if items else []
    mode = _mode(params, links) if links else None
    kind = params["kind"]
    feature = doc.addObject(_TYPES[kind], _TYPES[kind].split("::")[1])
    if container is not None:
        container.addObject(feature)
    if links:
        feature.AttachmentSupport, feature.MapMode, feature.AttachmentOffset = links, MODES[mode], offset
    else:
        feature.Placement = offset
    _checked("part.datum", feature, "Check the references and the mode.")
    return _result(feature)


def attachment(params):
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["object"], "params.object")
    if not obj.hasExtension("Part::AttachExtension"):
        raise _invalid("params.object", "%s (%s) cannot be attached; attachable are Part primitives, datums, "
                       "sketches and PartDesign features. Move it with its placement" % (obj.Name, obj.TypeId))  # fmt: skip
    current = _attached(obj)
    changes = [f for f in ("references", "mode", "position", "rotation") if f in params]
    if params.get("detach", False):
        if changes:
            raise _invalid("params." + changes[0], "cannot be given with detach")
        if not current:
            raise _invalid("params.detach", "%s is not attached; nothing to detach" % obj.Name)
        obj.AttachmentSupport, obj.MapMode = [], "Deactivated"  # 26.3 keeps the last computed placement
        _checked("part.attachment", obj, "Detach an attached object.")
        return _result(obj)
    if not changes:
        raise _invalid("params", "give references, mode, position or rotation to change, or detach: true")
    container = obj.getParentGeoFeatureGroup()
    links = _links(doc, params["references"], container) if "references" in params else current
    if not links:
        raise _invalid("params.references", "%s is not attached; give references (26.3 ignores a mode or offset "
                       "of a detached object)" % obj.Name)  # fmt: skip
    for i, (ref, _sub) in enumerate(links if "references" in params else []):
        if ref == obj or obj in ref.OutListRecursive:
            raise _invalid("params.references[%d].object" % i, "%s depends on %s; attaching to it makes a cycle"
                           % (ref.Name, obj.Name))  # fmt: skip
    kind = {"kind": _KIND_OF_ENGINE[obj.AttacherType]}
    if "mode" in params:
        kind["mode"] = params["mode"]
    elif "references" not in params:
        kind["mode"] = _TOOL_MODES.get(obj.MapMode)
    map_mode = MODES[_mode(kind, links)] if kind.get("mode", "") is not None else obj.MapMode
    old = obj.AttachmentOffset
    new = _offset(params)
    offset = App.Placement(new.Base if "position" in params else old.Base,
                           new.Rotation if "rotation" in params else old.Rotation)  # fmt: skip
    if links == current and map_mode == obj.MapMode and offset.isSame(old, 1e-9):
        raise _invalid("params", "changes nothing: %s already has these references, mode and offset" % obj.Name)
    obj.AttachmentSupport, obj.MapMode, obj.AttachmentOffset = links, map_mode, offset
    _checked("part.attachment", obj, "Check the references and the mode.")
    return _result(obj)


_REFERENCES = dict(DATUM_INPUT["properties"]["references"], items=dict(
    DATUM_INPUT["properties"]["references"]["items"], type="object"), description="1 to 4 {object, sub}, in the "
    "same container (document root or App::Part) as the attached object; a body is given as itself.")  # fmt: skip
_COMMON = {k: DATUM_INPUT["properties"][k] for k in ("document", "mode", "position", "rotation")}
_COMMON["references"] = _REFERENCES

DATUM_INPUT_PART = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind"],
    "properties": dict(_COMMON, **{
        "kind": {"type": "string", "enum": list(_TYPES), "description": "plane, line (an axis), point or "
                 "coordinate_system (a local coordinate system)."},
        "container": {"type": "string", "description": "App::Part to put the datum in; default: the references' "
                      "App::Part, else the document root."},
    }),  # fmt: skip
}

DATUM_DOC = (
    "Add a Part workbench datum plane, axis, point or local coordinate system at the document root or in an "
    "App::Part (not in a PartDesign body; use partdesign.datum there). With references {object, sub} it is "
    "attached and follows them: flat_face on a face, two_point on an edge, vertex or translate on a vertex, "
    "object_xy on a whole object; a mode that does not fit lists those that do. position and rotation offset it "
    "in the attached axes; without references they place it. A Part::Feature or primitive can be attached to it "
    "with part.attachment."
)

ATTACHMENT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["object"],
    "properties": dict(_COMMON, **{
        "object": {"type": "string", "description": "Attachable object: Part primitive, Part datum, sketch or "
                   "PartDesign feature."},
        "references": dict(_REFERENCES, description=_REFERENCES["description"] + " Replaces the old ones; mode "
                           "defaults to the best fit."),
        "mode": dict(DATUM_INPUT["properties"]["mode"], description="Default: the current mode, or the best fit "
                     "for new references."),
        "position": dict(DATUM_INPUT["properties"]["position"], description="Offset position in the attached "
                         "axes; default: the current one."),
        "detach": {"type": "boolean", "description": "Remove the attachment and keep the current placement; "
                   "alone."},
    }),  # fmt: skip
}

ATTACHMENT_DOC = (
    "Edit the attachment of an existing attachable object (Part primitive, Part datum, sketch, PartDesign "
    "feature): new references, another mode, the offset (position, rotation), or detach. Only the given fields "
    "change. Refused: an object that is not attachable, a reference that depends on the object, a mode that does "
    "not fit (the error lists those that do), an offset on a detached object, and a call that changes nothing. "
    "The result gives the mode, the references, the offset and the placement."
)


def register(registry):
    registry.register(
        "part.datum",
        _with_example(DATUM_DOC, {"kind": "plane", "position": [0, 0, 10], "rotation": {"axis": [1, 0, 0],
                                                                                         "angle": 30}}),  # fmt: skip
        DATUM_INPUT_PART,
        datum,
        mutating=True,
    )
    registry.register(
        "part.attachment",
        _with_example(ATTACHMENT_DOC, {"object": "Moved", "references": [{"object": "Base", "sub": "Face6"}],
                                       "position": [0, 0, 2]}),  # fmt: skip
        ATTACHMENT_INPUT,
        attachment,
        mutating=True,
    )
