# SPDX-License-Identifier: LGPL-3.0-only
"""object.set and object.delete."""

from .. import fmt, path_policy, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError, closest
from .document import DOCUMENT_PARAM

# Properties holding a file or folder FreeCAD reads or writes (a TechDraw template, a G-code file); a CurveNet's
# FileName, which it reads on recompute, is a plain string property, hence the names.
_FILE_PROPERTIES = ("App::PropertyFile", "App::PropertyFileIncluded", "App::PropertyPath")
_FILE_NAMES = ("File", "FileName")


def _is_file_property(obj, name):
    kind = obj.getTypeIdOfProperty(name)
    return kind in _FILE_PROPERTIES or (kind == "App::PropertyString" and name.endswith(_FILE_NAMES))


def set_property(params):
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["object"])
    name = params["property"]
    if name not in obj.PropertiesList:
        near = closest(name, obj.PropertiesList)
        raise ToolError(
            BAD_REFERENCE,
            "params.property: %s has no property %r; closest: %s" % (obj.Name, name, ", ".join(near) or "none"),
            {"path": "params.property", "closest": near, "options": sorted(obj.PropertiesList)},
        )
    if _is_file_property(obj, name) and params["value"] != "":
        path_policy.check(params["value"], write=False, field="params.value")
    try:
        setattr(obj, name, params["value"])
    except Exception as exc:
        raise ToolError(
            INVALID_PARAMS,
            "params.value: cannot set %s.%s (%s) to %r: %s" % (obj.Name, name, obj.getTypeIdOfProperty(name), params["value"], exc),
            {"path": "params.value"},
        ) from exc
    return {"name": obj.Name, "property": name, "value": _json_value(getattr(obj, name))}


def _json_value(value):
    """A property value as JSON: quantities in mm or degrees, other types as text."""
    if hasattr(value, "Value") and hasattr(value, "Unit"):
        return fmt.num(value.Value)
    if isinstance(value, float):
        return fmt.num(value)
    if isinstance(value, (bool, int, str)):
        return value
    return str(value)


def delete(params):
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["object"])
    if obj.isDerivedFrom(refs.BODY):
        removed = [obj.Name] + [o.Name for o in obj.Group]
        obj.removeObjectsFromDocument()
    else:
        removed = [obj.Name]
        owner = obj.getParentGeoFeatureGroup()
        if owner is not None and owner.isDerivedFrom(refs.BODY):
            owner.removeObject(obj)  # relinks the next feature and moves the tip
    doc.removeObject(obj.Name)
    return {"deleted": removed}


def register(registry):
    registry.register(
        "object.set",
        "Set a numeric, boolean or string property of an object (e.g. Length, Reversed, Label). The result's "
        "value is what took effect, which can differ from the request (e.g. a unique Label, or an enum name).",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["object", "property", "value"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "object": {"type": "string"},
                "property": {"type": "string"},
                "value": {"type": ["number", "boolean", "string"]},
            },
        },
        set_property,
        mutating=True,
    )
    registry.register(
        "object.delete",
        "Delete an object. Deleting a body deletes its features; broken dependents show in verification.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["object"],
            "properties": {"document": DOCUMENT_PARAM, "object": {"type": "string"}},
        },
        delete,
        mutating=True,
    )
