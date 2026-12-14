# SPDX-License-Identifier: LGPL-3.0-only
"""Resolve documents, objects and sub-elements; errors list options or closest matches."""

import re

import FreeCAD as App

from .errors import BAD_REFERENCE, ToolError, closest

SKETCH = "Sketcher::SketchObject"
BODY = "PartDesign::Body"

# Options are listed in full only up to this many entries.
_MAX_OPTIONS = 50

_SUB_RE = re.compile(r"^(Face|Edge|Vertex)([1-9][0-9]*)$")
_SUB_LISTS = {"Face": "Faces", "Edge": "Edges", "Vertex": "Vertexes"}


def find_document(ref=None, path="params.document"):
    """The document named or labelled ``ref``, or the active document."""
    if ref is None:
        doc = App.ActiveDocument
        if doc is None:
            names = sorted(App.listDocuments())
            if names:  # headless, closing the active document leaves the others open with none active
                raise ToolError(BAD_REFERENCE, "no document is active; name one of: %s" % ", ".join(names),
                                {"path": path, "options": names})
            raise ToolError(BAD_REFERENCE, "no document is open; call document.create first", {"path": path, "options": []})
        return doc
    docs = App.listDocuments()
    if ref in docs:
        return docs[ref]
    for doc in docs.values():
        if doc.Label == ref:
            return doc
    names = sorted(docs)
    raise _not_found("document %r not found" % ref, ref, names + [d.Label for d in docs.values()], names, path)


def is_origin_member(obj):
    """Origin containers and their planes/axes, which inspection leaves out."""
    return obj.TypeId == "App::Origin" or any(parent.TypeId == "App::Origin" for parent in obj.InList)


def find_object(doc, ref, path="params.object", type_id=None, what="object"):
    """The object named or labelled ``ref``, optionally derived from ``type_id``."""
    candidates = [o for o in doc.Objects if type_id is None or o.isDerivedFrom(type_id)]
    for obj in candidates:
        if obj.Name == ref:
            return obj
    for obj in candidates:
        if obj.Label == ref:
            return obj
    listed = [o for o in candidates if not is_origin_member(o)]
    names = [o.Name for o in listed]
    by_label = {o.Label: o.Name for o in listed}
    near = []
    for match in closest(ref, names + list(by_label)):
        name = by_label.get(match, match)
        if name not in near:
            near.append(name)
    message = "%s %r not found in document %r" % (what, ref, doc.Name)
    raise _not_found(message, ref, None, names, path, near)


def body_of(obj, path):
    """The PartDesign Body that contains ``obj`` (or ``obj`` itself if it is a Body)."""
    if obj.isDerivedFrom(BODY):
        return obj
    parent = obj.getParentGeoFeatureGroup()
    if parent is not None and parent.isDerivedFrom(BODY):
        return parent
    raise ToolError(BAD_REFERENCE, "%s: %r is not inside a PartDesign Body" % (path, obj.Name), {"path": path})


def feature(obj):
    """The feature whose shape a dress-up or attachment uses: a Body maps to its Tip."""
    if obj.isDerivedFrom(BODY):
        if obj.Tip is None:
            raise ToolError(BAD_REFERENCE, "body %r has no solid feature yet" % obj.Name, {"path": "params.object"})
        return obj.Tip
    return obj


def subelement(obj, sub, path, kinds=("Face", "Edge", "Vertex")):
    """Check that ``sub`` (e.g. "Face6") names an element of ``obj.Shape``."""
    shape = obj.Shape
    match = _SUB_RE.match(sub)
    if match is None or match.group(1) not in kinds:
        valid = ["%s1..%s%d" % (k, k, len(getattr(shape, _SUB_LISTS[k]))) for k in kinds]
        raise ToolError(
            BAD_REFERENCE,
            "%s: %r is not a valid element of %s; valid: %s" % (path, sub, obj.Name, ", ".join(valid)),
            {"path": path, "valid": valid},
        )
    kind, index = match.group(1), int(match.group(2))
    count = len(getattr(shape, _SUB_LISTS[kind]))
    if index > count:
        valid = "%s1..%s%d" % (kind, kind, count) if count else "none"
        raise ToolError(
            BAD_REFERENCE,
            "%s: %s not found in %s; valid %ss: %s (use shape.topology to pick by geometry)"
            % (path, sub, obj.Name, kind.lower(), valid),
            {"path": path, "valid": valid},
        )
    return sub


def _not_found(message, ref, pool, options, path, near=None):
    if near is None:
        near = closest(ref, pool)
    parts = [message]
    if near:
        parts.append("closest: %s" % ", ".join(near))
    if options and len(options) <= _MAX_OPTIONS:
        parts.append("options: %s" % ", ".join(options))
    elif not options:
        parts.append("there are no candidates")
    return ToolError(
        BAD_REFERENCE,
        "; ".join(parts),
        {"path": path, "closest": near, "options": options[:_MAX_OPTIONS]},
    )
