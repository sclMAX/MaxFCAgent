# SPDX-License-Identifier: LGPL-3.0-only
"""Shared helpers of the surface.* tools (wave 8 T1, odd/tasks/wave8-surface.md): references to link-sub lists,
chaining edges into consecutive order, and the result report.

A reference is an object name or label (every element of the asked kind, in order) or {object, sub}. Surface
features link (object, element) pairs and read the elements in the object's own coordinates."""

from .. import refs
from . import draft_common as dc
from .part_create import _result

invalid = dc.invalid
JOIN = 1e-4  # mm: two edge ends closer than this meet (FreeCAD's default Tolerance3d of a filling)
_LISTS = {"Edge": "Edges", "Face": "Faces", "Vertex": "Vertexes"}


def ref_schema(kind, description):
    """Schema of one reference to a ``kind`` element: a name or label, or {object, sub}."""
    return {"type": ["string", "object"], "additionalProperties": False, "required": ["object", "sub"],
            "properties": dc.SUB_REF["properties"],
            "description": "%s Name or label (all its %s), or {object, sub: %s1}." % (description,
                           _LISTS[kind].lower(), kind)}  # fmt: skip


def link(doc, ref, path, kind):
    """``[(object, sub), ...]`` for one reference: ``{object, sub}`` (sub checked to be a ``kind``) or a name or
    label for every ``kind`` of the object's shape. Errors point to ``path`` (``path + ".sub"``)."""
    if isinstance(ref, str):
        obj = dc.shaped(doc, ref, path)
        count = len(getattr(obj.Shape, _LISTS[kind]))
        if not count:
            raise invalid(path, "%r has no %s" % (obj.Name, kind.lower()))
        return [(obj, "%s%d" % (kind, i + 1)) for i in range(count)]
    obj = dc.shaped(doc, ref["object"], path + ".object")
    return [(obj, refs.subelement(obj, ref["sub"], path + ".sub", (kind,)))]


def links(doc, items, path, kind):
    """``link`` of each reference in ``items``, flattened."""
    return [pair for i, ref in enumerate(items) for pair in link(doc, ref, "%s[%d]" % (path, i), kind)]


def shape(pair):
    """The element (object, sub) as the Surface features read it."""
    return pair[0].Shape.getElement(pair[1])


def chain(edges):
    """``(order, closed)`` of Part edges put end to end, ``order`` being indices into ``edges``; ``None`` when
    they do not form one chain. Each edge may run either way."""
    ends = [(e.Vertexes[0].Point, e.Vertexes[-1].Point) for e in edges]
    order, head, tail = [0], ends[0][0], ends[0][1]
    left = list(range(1, len(edges)))
    while left:
        for i in left:
            start, end = ends[i]
            if (start - tail).Length < JOIN or (end - tail).Length < JOIN:
                order.append(i)
                tail = end if (start - tail).Length < JOIN else start
                break
            if (start - head).Length < JOIN or (end - head).Length < JOIN:
                order.insert(0, i)
                head = end if (start - head).Length < JOIN else start
                break
        else:
            return None
        left.remove(i)
    return order, (head - tail).Length < JOIN


def report(tool, feature, hint):
    """Recompute ``feature`` and report it; an error, a null, flat or invalid shape raises so the call rolls back
    (part_create._result)."""
    result = _result(tool, feature, None, None, hint, hide=False)
    result["type"] = feature.TypeId
    result["shape"]["valid"] = feature.Shape.isValid()
    return result
