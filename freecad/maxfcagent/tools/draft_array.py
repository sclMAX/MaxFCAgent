# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 7 (odd/tasks/wave7-draft.md): Draft arrays (T5, S7).

Each tool is one ``Draft.make_*_array`` call; ``use_link`` (Draft's default, true) makes the link variant, whose
copies are App::Link elements of a lighter Part::FeaturePython. ``draft.edit_array`` changes the counts and
intervals of an existing one. part.link_array makes the Part::LinkArray* objects of 26.3 instead."""

import Draft
from draftutils import utils

from .. import refs
from . import draft_common as dc
from . import limits
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_HINT = "Check the base object, the path or points object and the counts in the tool doc."
# Fields draft.edit_array may change per kind of array, and the Draft property behind each.
_FIELDS = {
    "ortho": {"number_x": "NumberX", "number_y": "NumberY", "number_z": "NumberZ", "interval_x": "IntervalX",
              "interval_y": "IntervalY", "interval_z": "IntervalZ"},
    "polar": {"number": "NumberPolar", "angle": "Angle"},
    "circular": {"radial_distance": "RadialDistance", "tangential_distance": "TangentialDistance",
                 "number": "NumberCircles", "symmetry": "Symmetry"},
    "path": {"count": "Count"},
    "twisted": {"count": "Count", "rot_factor": "RotationFactor"},
}  # fmt: skip
_MINIMUM = {"ortho": {"number_x": 1, "number_y": 1, "number_z": 1}, "polar": {"number": 2},
            "circular": {"number": 1, "symmetry": 1}, "path": {"count": 2}, "twisted": {"count": 2}}  # fmt: skip
_AXES = ("x", "y", "z")
_FEWER = "give fewer copies, or make another array"


def _checked(kind, params):
    """The values of ``params`` that are a field of ``kind``, checked; shared by the creations and the edit."""
    for key, minimum in _MINIMUM[kind].items():
        if params.get(key, minimum) < minimum:
            raise dc.invalid("params." + key, "must be >= %d, got %s" % (minimum, params[key]))
    for key in ("radial_distance", "tangential_distance"):
        if kind == "circular" and key in params:
            dc.positive(params, key)
    angle = params.get("angle", 360)
    if angle == 0 or abs(angle) > 360:
        raise dc.invalid("params.angle", "must be != 0 and -360..360, got %s" % angle)


def _ortho(numbers, intervals):
    """Copies along an axis need a non-zero interval, and the array at least 2 copies."""
    for axis in _AXES:
        if numbers[axis] > 1 and intervals[axis].Length < 1e-9:
            raise dc.invalid("params.interval_" + axis, "must be non-zero with number_%s > 1" % axis)
    if numbers["x"] * numbers["y"] * numbers["z"] < 2:
        raise dc.invalid("params.number_x", "the array needs at least 2 copies: raise number_x, y or z")


    limits.within("params.number_x", numbers["x"] * numbers["y"] * numbers["z"], limits.COPIES, "copies", _FEWER)


def _rings(number, radial, tangential):
    """``number`` counts the centre copy as a ring."""
    limits.within("params.number", limits.ring_copies(number - 1, radial, tangential), limits.COPIES, "copies", _FEWER)


def _path(doc, params, base):
    path = dc.shaped(doc, params["path"], "params.path")
    if path == base:
        raise dc.invalid("params.path", "is the arrayed object; give another path object")
    if not path.Shape.Edges:
        raise dc.invalid("params.path", "%r is a %s without edges; give a line, wire, arc, sketch or other object "
                         "with edges" % (path.Name, utils.get_type(path)))  # fmt: skip
    return path


def _make_ortho(doc, params, base):
    _checked("ortho", params)
    if "interval_z" in params and "number_z" not in params:
        raise dc.invalid("params.interval_z", "has no effect without number_z (a 2D array)")
    numbers = {a: params.get("number_" + a, 1) for a in _AXES}
    intervals = {a: dc.vector(params.get("interval_" + a, [10 * (a == "x"), 10 * (a == "y"), 10 * (a == "z")]),
                              "params.interval_" + a) for a in _AXES}  # fmt: skip
    _ortho(numbers, intervals)
    if "number_z" in params:
        return Draft.make_ortho_array(base, intervals["x"], intervals["y"], intervals["z"], numbers["x"],
                                      numbers["y"], numbers["z"], use_link=params.get("use_link", True))  # fmt: skip
    return Draft.make_ortho_array_2d(base, intervals["x"], intervals["y"], numbers["x"], numbers["y"],
                                     use_link=params.get("use_link", True))  # fmt: skip


def _make_polar(doc, params, base):
    _checked("polar", params)
    center = dc.vector(params.get("center", [0, 0, 0]), "params.center")
    axis = dc.vector(params.get("axis", [0, 0, 1]), "params.axis", nonzero=True)
    return Draft.make_polar_array(base, params["number"], params.get("angle", 360), center, axis,
                                  use_link=params.get("use_link", True))  # fmt: skip


def _make_circular(doc, params, base):
    _checked("circular", params)
    _rings(params["number"], params["radial_distance"], params["tangential_distance"])
    center = dc.vector(params.get("center", [0, 0, 0]), "params.center")
    axis = dc.vector(params.get("axis", [0, 0, 1]), "params.axis", nonzero=True)
    return Draft.make_circular_array(base, params["radial_distance"], params["tangential_distance"],
                                     params["number"], params.get("symmetry", 1), axis, center,
                                     use_link=params.get("use_link", True))  # fmt: skip


def _make_path(doc, params, base):
    _checked("path", params)
    path = _path(doc, params, base)
    edges = [refs.subelement(path, e, "params.edges[%d]" % i, ("Edge",)) for i, e in enumerate(params.get("edges", []))]
    for key in ("align_mode", "tangent_vector", "vertical_vector"):
        if key in params and not params.get("align"):
            raise dc.invalid("params." + key, "has no effect without align: true")
    for key in ("start_offset", "end_offset"):
        if params.get(key, 0) < 0:
            raise dc.invalid("params." + key, "must be >= 0 mm, got %s" % params[key])
    return Draft.make_path_array(
        base, path, params.get("count", 4), dc.vector(params.get("extra", [0, 0, 0]), "params.extra"), edges or None,
        params.get("align", False), params.get("align_mode", "Original"),
        dc.vector(params.get("tangent_vector", [1, 0, 0]), "params.tangent_vector", nonzero=True),
        "vertical_vector" in params, dc.vector(params.get("vertical_vector", [0, 0, 1]), "params.vertical_vector",
                                               nonzero=True),
        params.get("start_offset", 0.0), params.get("end_offset", 0.0), use_link=params.get("use_link", True))


def _make_twisted(doc, params, base):
    _checked("twisted", params)
    path = _path(doc, params, base)
    return Draft.make_path_twisted_array(base, path, params.get("count", 15), params.get("rot_factor", 0.25),
                                         use_link=params.get("use_link", True))  # fmt: skip


def _make_point(doc, params, base):
    points = dc.shaped(doc, params["points"], "params.points")
    extra = dc.vector(params.get("extra", [0, 0, 0]), "params.extra")
    return Draft.make_point_array(base, points, extra, use_link=params.get("use_link", True))


def _result(obj, tool):
    """The array's report after a recompute, with its copies, solids and whether it is the link variant."""
    result = dc.created(obj, tool, _HINT)
    return dict(result, count=obj.Count, solids=len(obj.Shape.Solids), link=obj.hasExtension("App::LinkBaseExtension"))


def _creator(tool, make):
    def run(params):
        doc = refs.find_document(params.get("document"))
        with dc.active(doc):
            return _result(make(doc, params, dc.shaped(doc, params["object"], "params.object")), tool)

    return run


def _kind(obj):
    draft_type = utils.get_type(obj)
    return obj.ArrayType if draft_type == "Array" else {"PathArray": "path", "PathTwistedArray": "twisted"}.get(
        draft_type)  # fmt: skip


def edit_array(params):
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["array"], "params.array")
    kind = _kind(obj)
    if kind not in _FIELDS:
        raise dc.invalid("params.array", "%r is a %s; give a Draft ortho, polar, circular, path or twisted path "
                         "array" % (obj.Name, utils.get_type(obj)))  # fmt: skip
    given = [k for k in params if k not in ("document", "array")]
    for key in given:
        if key not in _FIELDS[kind]:
            raise dc.invalid("params." + key, "is not a field of a %s array (%s)" % (kind, ", ".join(_FIELDS[kind])))
    if not given:
        raise dc.invalid("params.array", "give a field to change: %s" % ", ".join(_FIELDS[kind]))
    _checked(kind, params)
    values = {k: dc.vector(params[k], "params." + k) if k.startswith("interval") else params[k] for k in given}
    if kind == "ortho":
        current = {k: values.get(k, getattr(obj, p)) for k, p in _FIELDS["ortho"].items()}
        _ortho({a: current["number_" + a] for a in _AXES}, {a: current["interval_" + a] for a in _AXES})
    if kind == "circular":
        _rings(*(values.get(k, getattr(getattr(obj, _FIELDS[kind][k]), "Value", getattr(obj, _FIELDS[kind][k])))
                 for k in ("number", "radial_distance", "tangential_distance")))  # fmt: skip
    for key, value in values.items():
        setattr(obj, _FIELDS[kind][key], value)
    return _result(obj, "draft.edit_array")


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


def _vec(description):
    return dict(dc.VECTOR, description=description)


def _int(description):
    return {"type": "integer", "maximum": limits.COPIES, "description": description}


def _num(description):
    return {"type": "number", "description": description}


_BASE = {"object": {"type": "string", "description": "Name or label of the object to repeat (any shape)."},
         "use_link": {"type": "boolean", "description": "Copies as App::Link elements (lighter, no fuse); false "
                      "copies the shape. Default true."}}  # fmt: skip
_PATH = {"type": "string", "description": "Name or label of the path object: a line, wire, arc, sketch or other "
         "object with edges."}  # fmt: skip
_ORTHO = dict(**{"number_" + a: _int("Copies along %s, >= 1; default 1." % a) for a in _AXES},
              **{"interval_" + a: _vec("[x, y, z] offset between copies along %s, mm; default 10 mm on %s." % (a, a))
                 for a in _AXES})  # fmt: skip
_POLAR = {"number": _int("Copies, >= 2."), "angle": _num("Total degrees, != 0, -360..360; default 360 (evenly round)."),
          "center": _vec("[x, y, z] centre, mm; default [0, 0, 0]."), "axis": _vec("[x, y, z]; default [0, 0, 1].")}
_CIRCULAR = {"radial_distance": _num("mm > 0 between rings."), "tangential_distance": _num("mm > 0 between copies on "
             "a ring."), "number": _int("Rings, >= 1, counting the centre copy."), "symmetry": _int("Copies per ring "
             "rounded to a multiple of this, >= 1; default 1."), "center": _POLAR["center"], "axis": _POLAR["axis"]}
_EXTRA = _vec("[x, y, z] translation added to every copy, mm; default [0, 0, 0].")
_COUNT = _int("Copies, >= 2.")
_RESULT = (" Draft array (Part::FeaturePython), editable with draft.edit_array; for a Part::LinkArray use "
           "part.link_array, inside a PartDesign body its patterns. Reports the array, its count of copies and "
           "solids and link.")  # fmt: skip

_TOOLS = (
    ("draft.ortho_array", _make_ortho, ("Ortho (rectangular) array of an object: number_x, y, z copies interval_x, "
                                        "y, z apart; without number_z, Draft's 2D ortho array." + _RESULT,
                                        {"object": "Box", "number_x": 3, "number_y": 2, "interval_x": [20, 0, 0]}),
     _schema(["object"], dict(_BASE, **_ORTHO))),
    ("draft.polar_array", _make_polar, ("Polar array: number copies of an object rotated over angle about an axis "
                                        "through center." + _RESULT, {"object": "Box", "number": 6, "angle": 360}),
     _schema(["object", "number"], dict(_BASE, **_POLAR))),
    ("draft.circular_array", _make_circular, ("Circular array: concentric rings of copies of an object around "
                                              "center, radial_distance apart, copies tangential_distance apart on "
                                              "each ring." + _RESULT, {"object": "Box", "radial_distance": 30,
                                                                       "tangential_distance": 20, "number": 3}),
     _schema(["object", "radial_distance", "tangential_distance", "number"], dict(_BASE, **_CIRCULAR))),
    ("draft.path_array", _make_path, ("Path array: count copies of an object along the edges of a path object, or "
                                      "some of its edges; align turns them along the path." + _RESULT,
                                      {"object": "Box", "path": "Wire", "count": 5, "align": True}),
     _schema(["object", "path"], dict(_BASE, path=_PATH, count=dict(_COUNT, description="Copies, >= 2; default 4."),
             edges={"type": "array", "items": {"type": "string"}, "description": 'Only these connected edges of '
                    'path, such as ["Edge1", "Edge2"]; default all.'}, extra=_EXTRA,
             align={"type": "boolean", "description": "Turn each copy along the path. Default false."},
             align_mode={"type": "string", "enum": ["Original", "Frenet", "Tangent"], "description": "With align: "
                         "how copies turn; default Original."},
             tangent_vector=_vec("With align: [x, y, z] axis of the object kept on the tangent; default [1, 0, 0]."),
             vertical_vector=_vec("With align: [x, y, z] kept vertical (Draft's force vertical); default unset."),
             start_offset=_num("mm >= 0 skipped at the start of the path."),
             end_offset=_num("mm >= 0 skipped at the end of the path.")))),
    ("draft.twisted_path_array", _make_twisted, ("Twisted path array: count copies along a path, each turned a "
                                                 "little more about the path by rot_factor." + _RESULT,
                                                 {"object": "Rectangle", "path": "Wire", "count": 15}),
     _schema(["object", "path"], dict(_BASE, path=_PATH, count=dict(_COUNT, description="Copies, >= 2; default 15."),
             rot_factor=_num("Twist per copy; default 0.25.")))),
    ("draft.point_array", _make_point, ("Point array: a copy of an object at every vertex of a points object (Draft "
                                        "points, a compound of them, a wire or sketch)." + _RESULT,
                                        {"object": "Box", "points": "Compound"}),
     _schema(["object", "points"], dict(_BASE, points={"type": "string", "description": "Name or label of the "
             "object whose vertices place the copies."}, extra=_EXTRA))),
)  # fmt: skip

_EDIT_DOC = ("Change the counts and intervals of a Draft array made by draft.*_array: ortho number_x, y, z and "
             "interval_x, y, z; polar number and angle; circular radial_distance, tangential_distance, number and "
             "symmetry; path count; twisted path count and rot_factor. A field of another kind is refused. Reports "
             "the array as the draft.*_array tools do.")  # fmt: skip
_EDIT = _schema(["array"], dict({"array": {"type": "string", "description": "Name or label of the Draft array."},
                                 "count": _COUNT, "rot_factor": _num("Twist per copy.")},
                                **_ORTHO, **{k: v for k, v in _CIRCULAR.items() if k not in ("center", "axis", "number")},
                                angle=_POLAR["angle"], number=_int("polar: copies, >= 2; circular: rings, >= 1.")))
# fmt: skip


def register(registry):
    for tool_id, make, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, _creator(tool_id, make), mutating=True)
    registry.register("draft.edit_array", _with_example(_EDIT_DOC, {"array": "Array", "number_x": 4}), _EDIT,
                      edit_array, mutating=True)  # fmt: skip
