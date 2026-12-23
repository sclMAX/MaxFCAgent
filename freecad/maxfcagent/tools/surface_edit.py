# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 8 (odd/tasks/wave8-surface.md): extend, blend curve and cut (T2, S5).

Probed on 26.3 (T2): an extension is a fraction of the face's length in that direction, clamped by FreeCAD to
-0.5..10; samples below 2 and blend parameters, continuities and sizes out of 0..1, 0..21 and -100..100 are
clamped too, so they are refused up front instead. A symmetric direction copies the value set last to the other
side. A blend whose two points coincide gives a null edge. Surface::Cut takes exactly two whole objects (it
ignores sub-elements) and the same object twice gives an empty compound."""

from .. import refs
from . import draft_common as dc
from . import limits
from . import surface_common as sc
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_SIDES = (("u_neg", "ExtendUNeg"), ("u_pos", "ExtendUPos"), ("v_neg", "ExtendVNeg"), ("v_pos", "ExtendVPos"))
_EXTEND = 0.05  # FreeCAD's default extension, a twentieth of the face's length


def _one(doc, ref, path, kind):
    """The single (object, sub) of ``kind`` a reference names."""
    found = sc.link(doc, ref, path, kind)
    if len(found) != 1:
        raise sc.invalid(path, "%r has %d %ss; give {object, sub: %s1}" % (found[0][0].Name, len(found),
                         kind.lower(), kind))  # fmt: skip
    return found[0]


def _extend(doc, params):
    if "tolerance" in params:
        dc.positive(params, "tolerance")
    face = _one(doc, params["face"], "params.face", "Face")
    amounts = {}
    for axis in ("u", "v"):
        neg, pos = params.get(axis + "_neg"), params.get(axis + "_pos")
        if params.get("symmetric_" + axis) and neg is not None and pos is not None and neg != pos:
            raise sc.invalid("params.%s_pos" % axis, "symmetric_%s uses one value on both sides; give %s_neg or "
                             "%s_pos, not %s and %s" % (axis, axis, axis, neg, pos))  # fmt: skip
        if params.get("symmetric_" + axis):
            neg = pos = neg if neg is not None else pos
        amounts[axis + "_neg"] = _EXTEND if neg is None else neg
        amounts[axis + "_pos"] = _EXTEND if pos is None else pos
    feature = doc.addObject("Surface::Extend", "Extend")
    feature.Face = face
    # Symmetric first: while it is on, setting one side also sets the other (FreeCAD's default is on).
    feature.ExtendUSymetric = params.get("symmetric_u", False)
    feature.ExtendVSymetric = params.get("symmetric_v", False)
    for key, prop in _SIDES:
        setattr(feature, prop, amounts[key])
    for key, prop in (("samples_u", "SampleU"), ("samples_v", "SampleV"), ("tolerance", "Tolerance")):
        if key in params:
            setattr(feature, prop, params[key])
    return sc.report("surface.extend", feature, "Give extensions above -0.5 (-0.5 trims half the face).")


def _blend_curve(doc, params):
    ends = {}
    for end in ("start", "end"):
        pair = _one(doc, params[end], "params." + end, "Edge")
        edge, parameter = sc.shape(pair), params.get(end + "_parameter", 0)
        ends[end] = pair, edge.valueAt(edge.FirstParameter + parameter * (edge.LastParameter - edge.FirstParameter))
    if (ends["start"][1] - ends["end"][1]).Length < sc.JOIN:
        raise sc.invalid("params.end", "the start and end points coincide at %s; move a parameter or pick another "
                         "edge" % ends["end"][1])  # fmt: skip
    feature = doc.addObject("Surface::FeatureBlendCurve", "BlendCurve")
    feature.StartEdge, feature.EndEdge = ends["start"][0], ends["end"][0]
    for end in ("start", "end"):
        for key, default in (("parameter", 0.0), ("continuity", 2), ("size", 1.0)):
            setattr(feature, end.capitalize() + key.capitalize(), params.get("%s_%s" % (end, key), default))
    return sc.report("surface.blend_curve", feature, "Give two distinct points.")


def _cut(doc, params):
    shape = dc.shaped(doc, params["shape"], "params.shape")
    tool = dc.shaped(doc, params["tool"], "params.tool")
    if shape == tool:
        raise sc.invalid("params.tool", "cut %r by another object, not by itself" % shape.Name)
    feature = doc.addObject("Surface::Cut", "Cut")
    feature.ShapeList = [shape, tool]
    return sc.report("surface.cut", feature, "The tool must cross the shape (a face cut by itself is empty).")


def _run(make):
    return lambda params: make(refs.find_document(params.get("document")), params)


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


def _number(description, least, most):
    return {"type": "number", "minimum": least, "maximum": most, "description": description}


def _fraction(axis, end):
    return _number("Extension past the face's %s %s, as a fraction of the face's length in that direction, -0.5 to 10 "
                   "(0.1 adds 1 mm to a 10 mm face, negative trims); default 0.05." % (axis, end), -0.5, 10)


def _end(name):
    return {
        name: sc.ref_schema("Edge", "The %s edge: an object with one edge, or {object, sub: EdgeN}." % name),
        name + "_parameter": _number("Where on the %s edge the blend starts, 0 (its first end, default) to 1 "
                                     "(its last end), linear in the edge's parameter." % name, 0, 1),
        name + "_continuity": {"type": "integer", "minimum": 0, "maximum": 21, "description": "Continuity with the "
                               "%s edge: 0 touches, 1 tangent, 2 curvature (default), up to 21." % name},
        name + "_size": _number("Length of the derivatives at the %s point, -100 to 100 (default 1; negative "
                                "flips the tangent)." % name, -100, 100),
    }  # fmt: skip


_TOOLS = (
    ("surface.extend", _extend, (
        "Surface extend face (Surface::Extend): a new face that grows a face beyond its edges. Each side's "
        "extension is a fraction of the face's length along its U or V direction (default 0.05 per side turns a "
        "10 mm square into 11 mm); symmetric_u/v uses one value on both sides.",
        {"face": {"object": "Box", "sub": "Face6"}, "u_pos": 0.5, "u_neg": 0, "symmetric_v": True, "v_neg": 0.2},
    ), _schema(["face"], {
        "face": sc.ref_schema("Face", "The face to extend: an object with one face, or {object, sub: FaceN}."),
        "symmetric_u": {"type": "boolean", "description": "Same extension on both U sides; default false."},
        "symmetric_v": {"type": "boolean", "description": "Same extension on both V sides; default false."},
        "samples_u": {"type": "integer", "minimum": 2, "maximum": limits.SURFACE_SAMPLES,
                      "description": "Sample points along U; default 32."},
        "samples_v": {"type": "integer", "minimum": 2, "maximum": limits.SURFACE_SAMPLES,
                      "description": "Sample points along V; default 32."},
        "tolerance": _number("Approximation tolerance in mm, > 0, default 0.1.", 0, 10),
        "u_neg": _fraction("U", "start"), "u_pos": _fraction("U", "end"),
        "v_neg": _fraction("V", "start"), "v_pos": _fraction("V", "end"),
    })),
    ("surface.blend_curve", _blend_curve, (
        "Surface blend curve (Surface::FeatureBlendCurve): a Bézier edge bridging a point on one edge to a point "
        "on another, matching each with a chosen continuity (degree = start + end continuity + 1).",
        {"start": "Curve1", "end": "Curve2", "start_parameter": 1, "end_parameter": 0, "start_continuity": 1},
    ), _schema(["start", "end"], dict(_end("start"), **_end("end")))),
    ("surface.cut", _cut, (
        "Surface cut (Surface::Cut): trim a surface or shell by another whole object; a freeform face cut by a "
        "cylinder gives a shell with a hole. For solids use part.boolean (operation cut).",
        {"shape": "Filling", "tool": "Cylinder"},
    ), _schema(["shape", "tool"], {
        "shape": {"type": "string", "description": "Name or label of the object to trim (its whole shape)."},
        "tool": {"type": "string", "description": "Name or label of the object that cuts it (its whole shape)."},
    })),
)  # fmt: skip


def register(registry):
    for tool_id, make, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, _run(make), mutating=True)
