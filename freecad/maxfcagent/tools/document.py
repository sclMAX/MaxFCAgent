# SPDX-License-Identifier: LGPL-3.0-only
"""document.create, document.inspect, document.save, document.undo."""

import os

import FreeCAD as App

from .. import context, executor, fmt, refs
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError

DOCUMENT_PARAM = {"type": "string", "description": "Document name or label; default: the active document."}


def create(params):
    doc = App.newDocument(params.get("name", "Unnamed"))
    doc.UndoMode = 1
    App.setActiveDocument(doc.Name)
    return {"document": doc.Name, "label": doc.Label}


def inspect(params):
    if params.get("document") is None and App.ActiveDocument is None:
        # An agent's first look at FreeCAD: not an error, and it says how to start.
        return {"document": None, "objects": [], "message": "no document is open; create one with document.create"}
    doc = refs.find_document(params.get("document"))
    grouped = {child.Name for obj in doc.Objects for child in getattr(obj, "Group", [])}
    roots = [o for o in doc.Objects if o.Name not in grouped and not refs.is_origin_member(o)]
    return {
        "document": doc.Name,
        "label": doc.Label,
        "file": doc.FileName,
        "objects": [_node(o) for o in roots],
        **context.report(doc),
    }


def validity(obj):
    """``{valid, state}``, plus ``status`` when the object is invalid or in error."""
    state = list(obj.State)
    valid = obj.isValid() and "Invalid" not in state and "Error" not in state
    info = {"valid": valid, "state": state}
    if not valid:
        info["status"] = obj.getStatusString()
    return info


def _node(obj):
    node = {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, **validity(obj)}
    if hasattr(obj, "Placement"):
        node["placement"] = fmt.placement(obj.Placement)
    shape = getattr(obj, "Shape", None)
    if hasattr(shape, "isNull") and not shape.isNull():
        node["bbox"] = fmt.bbox(shape)
        if shape.Solids:
            node["solids"] = len(shape.Solids)
            node["volume"] = fmt.num(shape.Volume)
    if obj.isDerivedFrom(refs.SKETCH):
        node["sketch"] = executor.sketch_info(obj)
    if obj.isDerivedFrom(refs.BODY):
        node["tip"] = obj.Tip.Name if obj.Tip else None
    children = [c for c in getattr(obj, "Group", []) if not refs.is_origin_member(c)]
    if children:
        node["children"] = [_node(c) for c in children]
    return node


def save(params):
    doc = refs.find_document(params.get("document"))
    path = params.get("path")
    if path:
        target = os.path.abspath(os.path.expanduser(path))
        if not target.lower().endswith(".fcstd"):
            raise ToolError(
                INVALID_PARAMS,
                "params.path: must be a .FCStd file, got %r; document.save writes FreeCAD documents only" % path,
                {"path": "params.path"},
            )
        if os.path.exists(target) and not params.get("overwrite", False):
            raise ToolError(
                INVALID_PARAMS,
                "params.path: %s already exists; pass overwrite: true to replace it, or choose another path" % target,
                {"path": "params.path"},
            )
        doc.saveAs(target)
    elif doc.FileName:
        doc.save()
    else:
        raise ToolError(INVALID_PARAMS, "params.path: is required, the document has never been saved", {"path": "params.path"})
    return {"document": doc.Name, "file": doc.FileName}


def undo(params):
    doc = refs.find_document(params.get("document"))
    if doc.UndoCount == 0:
        raise ToolError(EXECUTION_ERROR, "nothing to undo in document %r" % doc.Name)
    step = doc.UndoNames[0]
    doc.undo()
    doc.recompute()
    return {
        "document": doc.Name,
        "undone": step,
        "undo_count": doc.UndoCount,
        "redo_count": doc.RedoCount,
        "verification": executor.verify(doc),
        **context.report(doc),
    }


def register(registry):
    doc_only = {"type": "object", "additionalProperties": False, "properties": {"document": DOCUMENT_PARAM}}
    registry.register(
        "document.create",
        "Create a new empty document with undo enabled and make it the active document.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"name": {"type": "string", "description": "Document name; FreeCAD makes it unique."}},
        },
        create,
    )
    registry.register(
        "document.inspect",
        "Inspect the document tree: every object with type, label, placement, bounding box, volume and "
        "validity; sketches with degrees of freedom (DoF) and problem constraints. With no document open and "
        "none named, it says so and how to create one.",
        doc_only,
        inspect,
    )
    registry.register(
        "document.save",
        "Save the document to its file, or to a new .FCStd path. An existing file at path is replaced only "
        "with overwrite: true.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "document": DOCUMENT_PARAM,
                "path": {"type": "string", "description": "Target file; must end in .FCStd."},
                "overwrite": {"type": "boolean", "description": "Replace an existing file at path (default false)."},
            },
        },
        save,
    )
    registry.register(
        "document.undo",
        "Undo the last step. Every mutating tool call is exactly one undo step.",
        doc_only,
        undo,
    )
