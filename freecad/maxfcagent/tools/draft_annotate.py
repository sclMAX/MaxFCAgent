# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 7 (odd/tasks/wave7-draft.md): annotations (T2, S3, S8).

Text, labels and dimensions have no shape and, headless, no view provider: they are reported without the shape
check of draft_common.created, with their measured value. ShapeString, hatch and facebinder have shapes. Points
are in the plane of the optional ``placement`` or reference face ``plane`` (draft_common.placement)."""

import os

import Draft
import FreeCAD as App
from draftobjects.hatch import Hatch
from draftobjects.label import get_label_types
from draftutils import utils

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import draft_common as dc
from . import limits
from .cam_common import input_file
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_HINT = "Check the references and sizes in the tool doc."
_FONTS = (".ttc", ".ttf", ".otf", ".pfb")  # what Draft's ShapeString reads (draftobjects/shapestring.py)
_SYSTEM_FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts", "~/.local/share/fonts", "~/.fonts")
_DIMENSIONS = ("LinearDimension", "AngularDimension", "Dimension")
_Z = App.Vector(0, 0, 1)


def _annotation(obj, tool, **measured):
    """Recompute and report a shapeless annotation: its real type and name (S4) and what it measures."""
    if obj is None:
        raise ToolError(EXECUTION_ERROR, "%s: Draft made no object. %s" % (tool, _HINT), {})
    obj.Document.recompute()
    result = {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, "draft_type": utils.get_type(obj)}
    if hasattr(obj, "Placement"):
        result["placement"] = fmt.placement(obj.Placement)
    for key, read in measured.items():
        result[key] = read(obj)
    return result


def _at(plane, params, key="position"):
    """``plane`` moved to the local point ``params[key]``: the placement of a text, label or ShapeString."""
    at = App.Placement(plane)
    at.Base = plane.multVec(dc.vector(params.get(key, [0, 0, 0]), "params." + key))
    return at


def _lines(params, key):
    if not params[key]:
        raise dc.invalid("params." + key, "give at least one line")
    return params[key]


def _ref(doc, ref, path, kinds):
    """(object, sub or None) of a name or {object, sub} reference."""
    if isinstance(ref, str):
        return dc.shaped(doc, ref, path), None
    obj = dc.shaped(doc, ref["object"], path + ".object")
    dc.element(obj, ref["sub"], path, kinds)
    return obj, ref["sub"]


def _text(doc, params):
    height = dc.positive(params, "height") if "height" in params else None
    obj = Draft.make_text(_lines(params, "text"), _at(dc.placement(doc, params), params), height=height)
    return _annotation(obj, "draft.text", text=lambda o: list(o.Text))


def _label(doc, params):
    plane = dc.placement(doc, params)
    kind = params.get("label_type", "Custom")
    target, sub = None, None
    if "target" in params:
        target, sub = _ref(doc, params["target"], "params.target", ("Face", "Edge", "Vertex"))
    elif kind != "Custom":
        raise dc.invalid("params.target", "label_type %s needs a target" % kind)
    if "target_point" in params:
        point = plane.multVec(dc.vector(params["target_point"], "params.target_point"))
    elif target is not None:
        point = (dc.element(target, sub, "params.target") if sub else target.Shape).BoundBox.Center
    else:
        point = plane.Base
    obj = Draft.make_label(point, _at(plane, params), target, sub, kind, params.get("text") or "Label")
    return _annotation(obj, "draft.label", text=lambda o: list(o.Text),
                       target=lambda o: {"object": o.Target[0].Name, "sub": list(o.Target[1])} if o.Target else None)


def _dimension(obj, tool, normal):
    if obj is not None:
        obj.Normal = normal
    return _annotation(obj, tool, distance=lambda o: fmt.num(o.Distance.Value), start=lambda o: fmt.vec(o.Start),
                       end=lambda o: fmt.vec(o.End))  # fmt: skip


def _vertex_index(shape, vertex):
    return next(i for i, v in enumerate(shape.Vertexes, 1) if v.isSame(vertex))


def _linear_dimension(doc, params):
    plane = dc.placement(doc, params)
    line = plane.multVec(dc.vector(params["dim_line"], "params.dim_line")) if "dim_line" in params else None
    if "edge" in params:
        if "start" in params or "end" in params:
            raise dc.invalid("params.edge", "give start and end, or edge, not both")
        obj, sub = _ref(doc, params["edge"], "params.edge", ("Edge",))
        vertexes = obj.Shape.getElement(sub).Vertexes
        if len(vertexes) != 2:
            raise dc.invalid("params.edge.sub", "%s of %s is closed; dimension it with draft.radial_dimension"
                             % (sub, obj.Name))  # fmt: skip
        first, last = (_vertex_index(obj.Shape, v) for v in vertexes)
        made = Draft.make_linear_dimension_obj(obj, first, last, line)
    else:
        for key in ("start", "end"):
            if key not in params:
                raise dc.invalid("params." + key, "give start and end, or edge")
        start, end = (plane.multVec(dc.vector(params[k], "params." + k)) for k in ("start", "end"))
        if (end - start).Length == 0:
            raise dc.invalid("params.end", "must differ from start")
        made = Draft.make_linear_dimension(start, end, line)
    return _dimension(made, "draft.linear_dimension", plane.Rotation.multVec(_Z))


def _radial_dimension(doc, params):
    obj, sub = _ref(doc, params["edge"], "params.edge", ("Edge",))
    curve = dc.element(obj, sub, "params.edge").Curve
    if curve.TypeId != "Part::GeomCircle":
        raise dc.invalid("params.edge.sub", "%s of %s is not a circle or arc" % (sub, obj.Name))
    line = dc.vector(params["dim_line"], "params.dim_line") if "dim_line" in params else None
    made = Draft.make_radial_dimension_obj(obj, int(sub[4:]), params.get("mode", "radius"), line)
    return _dimension(made, "draft.radial_dimension", curve.Axis)


def _angle(obj):
    """The angle the view provider draws (view_dimension.py): counter-clockwise from FirstAngle to LastAngle."""
    first, last = obj.FirstAngle.Value, obj.LastAngle.Value
    return fmt.num(last - first if last > first else 360 - first + last)


def _angular_dimension(doc, params):
    if params["start_angle"] % 360 == params["end_angle"] % 360:
        raise dc.invalid("params.end_angle", "must differ from start_angle")
    plane = dc.placement(doc, params)
    center = dc.vector(params.get("center", [0, 0, 0]), "params.center")
    line = plane.multVec(center + App.Vector(dc.positive(params, "radius"), 0, 0))
    obj = Draft.make_angular_dimension(plane.multVec(center), [params["start_angle"], params["end_angle"]], line,
                                       plane.Rotation.multVec(_Z))  # fmt: skip
    return _annotation(obj, "draft.angular_dimension", angle=_angle)


def _flip_dimension(doc, params):
    obj = refs.find_object(doc, params["dimension"], "params.dimension")
    if utils.get_type(obj) not in _DIMENSIONS:
        raise dc.invalid("params.dimension", "%r is a %s, not a Draft dimension" % (obj.Name, utils.get_type(obj)))
    obj.Normal = obj.Normal.negative()  # what Draft_FlipDimension does
    return _annotation(obj, "draft.flip_dimension", normal=lambda o: fmt.vec(o.Normal))


def _shape_string(doc, params):
    if not params["string"]:
        raise dc.invalid("params.string", "give at least one character")
    font = input_file(params["font"], "params.font", "a font", _FONTS, also=_font_dirs())
    size = dc.positive(params, "size") if "size" in params else 10
    obj = Draft.make_shape_string(params["string"], font, size, params.get("tracking", 0))
    if obj is not None:
        obj.Placement = _at(dc.placement(doc, params), params)
    return dc.created(obj, "draft.shape_string", "Check that the font has the characters of string.")


def _hatch(doc, params):
    default = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "PAT", "FCPAT.pat")
    path = input_file(params.get("file", default), "params.file", "a PAT file", (".pat",), also=(os.path.dirname(default),))
    patterns = Hatch.getPatterns(None, path)  # Draft's own reader; it uses no state
    if params["pattern"] not in patterns:
        raise dc.invalid("params.pattern", "%r is not in %s; patterns: %s" % (params["pattern"], path,
                         ", ".join(patterns)))  # fmt: skip
    scale = dc.positive(params, "scale") if "scale" in params else 1
    links = _links(doc, params)
    size = max(obj.Shape.getElement(sub).BoundBox.DiagonalLength if sub else obj.Shape.BoundBox.DiagonalLength
               for obj, (sub,) in links)  # fmt: skip
    limits.within("params.scale", limits.ratio(size, scale), limits.HATCH_LINES, "lines across the largest face",
                  "give a larger scale")  # fmt: skip
    obj = Draft.make_hatch(links, path, params["pattern"], scale, params.get("rotation", 0))
    return dc.created(obj, "draft.hatch", "The objects need planar faces.")


def _links(doc, params):
    """[(object, (FaceN,))] of ``params["objects"]``; a name stands for all of its faces."""
    if not params["objects"]:
        raise dc.invalid("params.objects", "give at least one object or face")
    links = []
    for i, ref in enumerate(params["objects"]):
        obj, sub = _ref(doc, ref, "params.objects[%d]" % i, ("Face",))
        links.append((obj, (sub,) if sub else ("",)))
    return links


def _facebinder(doc, params):
    return dc.created(Draft.make_facebinder(_links(doc, params)), "draft.facebinder", _HINT)


def _fonts_dir():
    """FreeCAD's bundled fonts, which draft.fonts lists: readable besides the allowed folders (path_policy)."""
    return os.path.join(App.getHomePath(), "fonts")


def _font_dirs():
    """The folders draft.shape_string may read a font from besides the allowed ones (path_policy): FreeCAD's bundled
    fonts, then the system's standard font folders that exist."""
    system = [os.path.expanduser(folder) for folder in _SYSTEM_FONT_DIRS]
    return (_fonts_dir(), *[folder for folder in system if os.path.isdir(folder)])


def _fonts(params):
    directory = _fonts_dir()
    names = sorted(n for n in os.listdir(directory) if os.path.splitext(n)[1].lower() in _FONTS)
    return {"directory": os.path.normpath(directory),
            "fonts": [{"name": n, "path": os.path.normpath(os.path.join(directory, n))} for n in names]}  # fmt: skip


def _run(make):
    """Run ``make(doc, params)`` in the call's document, made active as Draft needs."""

    def run(params):
        doc = refs.find_document(params.get("document"))
        with dc.active(doc):
            return make(doc, params)

    return run


def _schema(required, properties, plane=True):
    extra = dc.PLANE_PARAMS if plane else {}
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **dict(extra, **properties))}  # fmt: skip


def _vec(description):
    return dict(dc.VECTOR, description=description)


def _ref_schema(kinds, description):
    return {"type": ["string", "object"], "additionalProperties": False, "required": ["object", "sub"],
            "properties": dc.SUB_REF["properties"], "description": "Name or label of an object, or {object, sub: "
            "%s}. %s" % (kinds, description)}  # fmt: skip


_EDGE = dict(dc.SUB_REF, description="{object, sub: EdgeN}.")
_LINES = {"type": "array", "items": {"type": "string"}, "description": "Lines of text, >= 1."}
_POSITION = _vec("[x, y, z] in the plane, mm; default [0, 0, 0].")
_DIM_LINE = " dim_line is a point the dimension line passes through; default on the measured points."
_PLANE = (" Points are in the plane of placement or of a reference face given as plane (not both); without "
          "them, global XY.")  # fmt: skip
_POSITIVE = {"type": "number", "description": "> 0."}

_TOOLS = (
    ("draft.text", _text, ("Draft text: lines of text at position. height is the font size in mm, a view property "
                           "applied only with the FreeCAD GUI." + _PLANE, {"text": ["Part 12", "Steel"],
                           "position": [0, 20, 0], "height": 5}),
     _schema(["text"], {"text": _LINES, "position": _POSITION, "height": _POSITIVE})),
    ("draft.label", _label, ("Draft label: text at position with a leader to target_point. label_type other than "
                             "Custom shows a property of target (an object or its FaceN, EdgeN or VertexN), e.g. "
                             "Length or Area; target_point defaults to the target's centre. Result text is what it "
                             "shows." + _PLANE, {"position": [30, 30, 0], "target": {"object": "Box", "sub":
                             "Edge1"}, "label_type": "Length"}),
     _schema(["position"], {"position": _vec("[x, y, z] of the text, mm."), "target": _ref_schema(
             "FaceN, EdgeN or VertexN", "Not needed with Custom."), "target_point": _POSITION,
             "label_type": {"type": "string", "enum": get_label_types(), "description": "Default Custom."},
             "text": dict(_LINES, description="Lines of a Custom label; default Label.")})),
    ("draft.linear_dimension", _linear_dimension, ("Draft linear dimension from start to end, or of an edge of an "
                                                   "object (it follows the object)." + _DIM_LINE + " The result "
                                                   "gives the measured distance, mm." + _PLANE,
                                                   {"start": [0, 0, 0], "end": [50, 0, 0], "dim_line": [0, 10, 0]}),
     _schema([], {"start": _vec("[x, y, z] mm."), "end": _vec("[x, y, z] mm."), "edge": dict(_EDGE, description=
             "{object, sub: EdgeN} with two ends, instead of start and end."), "dim_line": _POSITION})),
    ("draft.radial_dimension", _radial_dimension, ("Draft radius or diameter dimension of a circle or arc edge; it "
                                                   "follows the object. dim_line is a global point the line passes "
                                                   "through. The result gives the measured distance, mm.",
                                                   {"edge": {"object": "Circle", "sub": "Edge1"}, "mode": "diameter"}),
     _schema(["edge"], {"edge": _EDGE, "mode": {"type": "string", "enum": ["radius", "diameter"],
             "description": "Default radius."}, "dim_line": _vec("[x, y, z] mm, global.")}, plane=False)),
    ("draft.angular_dimension", _angular_dimension, ("Draft angular dimension: an arc of radius about center from "
                                                     "start_angle to end_angle, degrees counter-clockwise about the "
                                                     "plane's normal. The result gives the angle." + _PLANE,
                                                     {"center": [0, 0, 0], "start_angle": 0, "end_angle": 45,
                                                      "radius": 20}),
     _schema(["start_angle", "end_angle", "radius"], {"center": _POSITION, "start_angle": {"type": "number"},
             "end_angle": {"type": "number", "description": "Not start_angle."}, "radius": _POSITIVE})),
    ("draft.flip_dimension", _flip_dimension, ("Flip a Draft dimension (Draft_FlipDimension): reverse its normal, "
                                               "so its text reads from the other side.", {"dimension": "Dimension"}),
     _schema(["dimension"], {"dimension": {"type": "string", "description": "Name or label of the dimension."}},
             plane=False)),
    ("draft.shape_string", _shape_string, ("Draft ShapeString: the outline of string in a font file, size mm "
                                           "high, at position. draft.fonts lists the bundled fonts." + _PLANE,
                                           {"string": "MAX", "font": "/usr/share/fonts/DejaVuSans.ttf", "size": 10}),
     _schema(["string", "font"], {"string": {"type": "string"}, "font": {"type": "string", "description":
             "Absolute path of a .ttf, .ttc, .otf or .pfb file: a bundled font (draft.fonts) or one in a "
             "folder MaxFCAgent may use."}, "size": dict(_POSITIVE, description="mm > 0; "
             "default 10."), "tracking": {"type": "number", "description": "Extra spacing between characters; "
             "default 0."}, "position": _POSITION})),
    ("draft.hatch", _hatch, ("Draft hatch: a PAT pattern on planar faces of objects. file defaults to FreeCAD's "
                             "FCPAT.pat (Diamond, Diagonal4, Square, Horizontal5...); an unknown pattern is refused.",
                             {"objects": [{"object": "Box", "sub": "Face6"}], "pattern": "Diagonal4", "scale": 2}),
     _schema(["objects", "pattern"], {"objects": {"type": "array", "items": _ref_schema("FaceN", "A name takes "
             "all its faces.")}, "pattern": {"type": "string", "description": "Pattern name in file."},
             "file": {"type": "string", "description": "Absolute path of a .pat file."}, "scale": dict(_POSITIVE,
             description="> 0; default 1."), "rotation": {"type": "number", "description": "Degrees; default 0."}},
             plane=False)),
    ("draft.facebinder", _facebinder, ("Draft facebinder: a shape of selected faces of objects that follows them.",
                                       {"objects": [{"object": "Box", "sub": "Face1"}]}),
     _schema(["objects"], {"objects": {"type": "array", "items": dc.SUB_REF, "description": "{object, sub: FaceN}"
             " faces, >= 1."}}, plane=False)),
)  # fmt: skip


def register(registry):
    for tool_id, make, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, _run(make), mutating=True)
    registry.register("draft.fonts", _with_example("The fonts bundled with FreeCAD for draft.shape_string: name and "
                      "absolute path.", {}), {"type": "object", "additionalProperties": False, "properties": {}},
                      _fonts)  # fmt: skip
