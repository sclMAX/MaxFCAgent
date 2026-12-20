# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 8 (odd/tasks/wave8-surface.md): sewing into a shell (T3, S6).

``surface.sew`` makes a parametric Surface::Sewing over faces (N2) and reports whether the result is one closed
shell; part.make_solid closes it into a solid (N1). A whole object is linked face by face, since a whole object
in ShapeList gives a compound (L2). SewingOption off always fails in 26.3 ("Resulting shape is null"), so it is
not offered."""

from .. import refs
from . import draft_common as dc
from . import surface_common as sc
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_OPTIONS = (("degenerate_shape", "DegenerateShape"), ("cut_free_edges", "CutFreeEdges"),
            ("nonmanifold", "Nonmanifold"))  # fmt: skip


def _free_edges(shape):
    """Names of ``shape``'s edges bounding one face only: the free edges of its shells and the edges of faces
    left out of any shell."""
    shelled = [f for s in shape.Shells for f in s.Faces]
    free = [e for s in shape.Shells for e in s.getFreeEdges().Edges]
    free += [e for f in shape.Faces if not any(f.isSame(g) for g in shelled) for e in f.Edges]
    return ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges) if any(e.isSame(f) for f in free)]


def _sew(params):
    doc = refs.find_document(params.get("document"))
    if "tolerance" in params:
        dc.positive(params, "tolerance")
    faces = sc.links(doc, params["shapes"], "params.shapes", "Face")
    if len(faces) < 2:
        raise sc.invalid("params.shapes", "give 2 faces or more to sew, got %d" % len(faces))
    feature = doc.addObject("Surface::Sewing", "Sewing")
    feature.ShapeList = faces
    feature.Tolerance = params.get("tolerance", feature.Tolerance)
    for key, prop in _OPTIONS:
        if key in params:
            setattr(feature, prop, params[key])
    result = sc.report("surface.sew", feature, "Give faces that meet along their edges; raise tolerance for gaps.")
    shape = feature.Shape
    result["shells"] = len(shape.Shells)
    result["free_edges"] = _free_edges(shape)
    result["closed"] = len(shape.Shells) == 1 and not result["free_edges"]
    return result


_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["shapes"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "shapes": {"type": "array", "items": sc.ref_schema("Face", "Faces to sew."), "description": "2 faces or "
                   "more, from any objects: a name or label takes all of an object's faces (a shell, a surface)."},
        "tolerance": {"type": "number", "description": "mm, > 0; edges closer than this are joined. Default 1e-7; "
                      "raise it to close small gaps."},
        "degenerate_shape": {"type": "boolean", "description": "Analyse degenerate shapes; default true."},
        "cut_free_edges": {"type": "boolean", "description": "Cut free edges; default true."},
        "nonmanifold": {"type": "boolean", "description": "Allow non-manifold sewing (3+ faces on an edge); default "
                        "false."},
    },
}  # fmt: skip


def register(registry):
    doc = _with_example(
        "Surface sew (Surface::Sewing, parametric, follows its inputs): join faces that meet along their edges "
        "into a shell. Returns closed (one shell, no free_edges), shells and free_edges (EdgeN of the result "
        "bounding one face, where the gaps are). Next step for a closed shell: part.make_solid on the result "
        "gives the solid, e.g. from freeform surface.filling faces.",
        {"shapes": [{"object": "Box", "sub": "Face1"}, {"object": "Box", "sub": "Face2"}, "Filling"],
         "tolerance": 0.01},
    )  # fmt: skip
    registry.register("surface.sew", doc, _SCHEMA, _sew, mutating=True)
