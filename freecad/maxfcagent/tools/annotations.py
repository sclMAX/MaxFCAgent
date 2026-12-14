# SPDX-License-Identifier: LGPL-3.0-only
"""annotation.list, annotation.create, annotation.resolve and annotation.delete: notes in the document (S6)."""

from .. import annotations, fmt, refs
from ..errors import BAD_REFERENCE, INVALID_PARAMS, ToolError
from .describe import _global_shape
from .document import DOCUMENT_PARAM

NOTE_PARAM = {"type": "string", "description": "Note name or label, from annotation.list."}


def _position(obj, subs):
    """``(position, missing)``: the global center of the first sub-element (a vertex's point), or of the object's
    bounding box, None if unknown (no shape, or one without elements); ``missing`` when a sub-element no longer
    exists, e.g. after a remodel, and then position is None."""
    shape = _global_shape(obj)
    if not subs:
        if shape is None or not shape.BoundBox.isValid():
            return None, False
        return fmt.vec(shape.BoundBox.Center), False
    if shape is None:
        return None, True
    elements = []
    for sub in subs:
        try:
            elements.append(shape.getElement(sub))
        except Exception:  # the element no longer exists
            return None, True
    return fmt.vec(elements[0].Point if subs[0].startswith("Vertex") else elements[0].CenterOfMass), False


def note_info(note):
    anchor = None
    if note.Anchor is not None:
        obj, subs = note.Anchor
        subs = [s for s in subs if s]
        anchor = {"object": obj.Name, "label": obj.Label, "subs": subs}
        position, missing = _position(obj, subs)
        if missing:
            anchor["missing"] = True
        elif position is not None:
            anchor["position"] = position
    return {
        "name": note.Name,
        "label": note.Label,
        "text": note.Text,
        "anchor": anchor,
        "author": note.Author,
        "resolved": note.Resolved,
    }


def _find_note(doc, ref):
    note = refs.find_object(doc, ref, "params.note", type_id="App::FeaturePython", what="note")
    if not annotations.is_note(note):
        options = [o.Name for o in doc.Objects if annotations.is_note(o)]
        raise ToolError(
            BAD_REFERENCE,
            "params.note: %r is not a note; options: %s" % (ref, ", ".join(options) or "none"),
            {"path": "params.note", "options": options},
        )
    return note


def _restore_notes(doc):
    """Inside a mutating call's transaction: give every note its marker and proxy back (annotations.restore)."""
    for obj in doc.Objects:
        if annotations.is_note(obj):
            annotations.restore(obj)


def list_notes(params):
    doc = refs.find_document(params.get("document"))
    return {"document": doc.Name, "notes": [note_info(o) for o in doc.Objects if annotations.is_note(o)]}


def create(params):
    doc = refs.find_document(params.get("document"))
    subs = params.get("subs", [])
    anchor = None
    if "object" in params:
        anchor = refs.find_object(doc, params["object"])
        if subs and not hasattr(getattr(anchor, "Shape", None), "isNull"):
            raise ToolError(BAD_REFERENCE, "params.subs: %r has no shape" % anchor.Name, {"path": "params.subs"})
        for index, sub in enumerate(subs):
            refs.subelement(anchor, sub, "params.subs[%d]" % index)
    try:
        note = annotations.make_note(doc, params["text"], anchor, subs, author="agent")
    except ValueError as exc:
        field = str(exc).split(":", 1)[0]
        raise ToolError(INVALID_PARAMS, "params.%s" % exc, {"path": "params.%s" % field}) from exc
    _restore_notes(doc)
    return note_info(note)


def resolve(params):
    doc = refs.find_document(params.get("document"))
    note = _find_note(doc, params["note"])
    _restore_notes(doc)
    note.Resolved = params.get("resolved", True)
    return note_info(note)


def delete(params):
    doc = refs.find_document(params.get("document"))
    name = _find_note(doc, params["note"]).Name
    _restore_notes(doc)
    doc.removeObject(name)
    return {"deleted": name}


def register(registry):
    registry.register(
        "annotation.list",
        "List the notes in the document: notes the user or the agent left on objects or faces, saved in the "
        "FCStd. Each has name, label, text, author (user or agent), resolved, and anchor: null or {object, "
        "label, subs, position}, where position is the global center of the first sub-element (or of the "
        "object's bounding box), omitted when unknown. An anchor whose sub-element no longer exists (the model "
        "changed) has missing: true and no position. Read the notes when you start working on a document.",
        {"type": "object", "additionalProperties": False, "properties": {"document": DOCUMENT_PARAM}},
        list_notes,
    )
    registry.register(
        "annotation.create",
        "Add an agent note to the document, optionally anchored to an object and its faces, edges or vertices "
        '(subs, e.g. ["Face6"]); e.g. to explain a modelling decision. Saved in the FCStd.',
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["text"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "text": {"type": "string", "description": "The note's text."},
                "object": {"type": "string", "description": "Anchor object name or label; omit for a loose note."},
                "subs": {"type": "array", "items": {"type": "string"},
                         "description": 'Sub-elements of object, e.g. ["Face6"].'},
            },
        },
        create,
        mutating=True,
    )
    registry.register(
        "annotation.resolve",
        "Mark a note resolved once you have acted on it (resolved: false reopens it).",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["note"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "note": NOTE_PARAM,
                "resolved": {"type": "boolean", "description": "Default true."},
            },
        },
        resolve,
        mutating=True,
    )
    registry.register(
        "annotation.delete",
        "Delete a note.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["note"],
            "properties": {"document": DOCUMENT_PARAM, "note": NOTE_PARAM},
        },
        delete,
        mutating=True,
    )
