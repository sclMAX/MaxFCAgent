# SPDX-License-Identifier: LGPL-3.0-only
"""object.set and object.delete."""

from .. import fmt, path_policy, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError, closest
from .document import DOCUMENT_PARAM

# Properties holding a file or folder FreeCAD reads or writes (a TechDraw template, a G-code file); a CurveNet's
# FileName, which it reads on recompute, is a plain string property, hence the names.
_FILE_PROPERTIES = ("App::PropertyFile", "App::PropertyFileIncluded", "App::PropertyPath")
_FILE_NAMES = ("File", "FileName")
# The inputs FreeCAD 26.3 only reads, so they may name a file in a folder marked read-only (S6,
# odd/tasks/agent-config.md): (the object's type, or the module of its Python proxy, and the property). Any other file
# property may be written later (NativeIFC's IfcFilePath, Mesh::Export's FileName, a working directory...), and so is
# refused there. An App::PropertyFileIncluded copies the file into the document.
_INPUTS = (
    ("Part::CurveNet", "FileName"), ("Part::ImportBrep", "FileName"), ("Part::ImportStep", "FileName"),
    ("Part::ImportIges", "FileName"), ("Mesh::Import", "FileName"),
    ("TechDraw::DrawSVGTemplate", "Template"), ("TechDraw::DrawHatch", "HatchPattern"),
    ("TechDraw::DrawGeomHatch", "FilePattern"), ("TechDraw::DrawViewSection", "FileHatchPattern"),
    ("TechDraw::DrawViewSection", "FileGeomPattern"), ("TechDraw::DrawViewImage", "ImageFile"),
    ("TechDraw::DrawTileWeld", "SymbolFile"),
    ("draftobjects.hatch", "File"), ("draftobjects.shapestring", "FontFile"), ("ArchReference", "File"),
    ("Path.Op.Custom", "GcodeFile"),
)  # fmt: skip


def _is_file_property(obj, name):
    kind = obj.getTypeIdOfProperty(name)
    return kind in _FILE_PROPERTIES or (kind == "App::PropertyString" and name.endswith(_FILE_NAMES))


def _only_read(obj, name):
    if obj.getTypeIdOfProperty(name) == "App::PropertyFileIncluded":
        return True
    proxy = type(getattr(obj, "Proxy", None)).__module__
    return any(name == prop and (owner == proxy or obj.isDerivedFrom(owner)) for owner, prop in _INPUTS)


def check_file_value(obj, name, value, field):
    """Check the path ``value`` for the file property ``name`` of ``obj``: in a folder the tools may read, and not in
    one marked read-only unless FreeCAD only reads the property's file."""
    path_policy.check(value, write=False, field=field)
    mark = None if _only_read(obj, name) else path_policy.write_mark(value)
    if mark:
        raise path_policy.read_only_error(value, mark, field)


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
        check_file_value(obj, name, params["value"], "params.value")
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
