# SPDX-License-Identifier: LGPL-3.0-only
"""CAM 2D operations (wave 4, T4, odd/tasks/wave4-cam.md): cam.profile, cam.pocket, cam.pocket_shape,
cam.mill_face, cam.mill_facing, cam.adaptive, cam.slot and cam.helix. Lengths mm, angles degrees.

26.3 traps handled here (probed headless):
- Depths and the helix pitch carry expressions (``FinalDepth = OpFinalDepth``...): a plain value is silently
  overwritten on recompute, so the expression is cleared before a given value is set.
- 26.3 hides a setting in its editor when the other settings make the op ignore it (Profile ``Stepover``
  without ``NumPasses`` > 1, a pocket's ``Angle`` with the Offset pattern...); such a setting is an error.
- Helix recomputes ``Direction`` from ``CutMode`` (so only cut_mode is offered) and ignores ``StepDown``; on a
  face without a round hole it still makes a path (a "hole" from the face's tessellation).
- Slot only logs "operation collides with model" and keeps the path; here a collision is an error.
- Every setting is read back after the recompute; a value 26.3 changed back is an error.
"""

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import cam_common as cam
from . import limits
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_DEPTHS = (("start_depth", "StartDepth"), ("final_depth", "FinalDepth"), ("step_down", "StepDown"))
_POSITIVE = ("step_down", "max_pitch", "tolerance")
_SLOT_CHECKS = ("_lineCollisionCheck", "_arcCollisionCheck")


def _num(description, **bounds):
    return dict({"type": "number", "description": description}, **bounds)


def _int(description, minimum):
    return {"type": "integer", "minimum": minimum, "description": description}


def _bool(description):
    return {"type": "boolean", "description": description}


def _enum(choices, description):
    return {"type": "string", "enum": list(choices), "description": description}


def _percent(description):
    return _num(description + " Percent of the tool diameter, 1..100.", minimum=1, maximum=100)


_CUT_MODE = ("cut_mode", "CutMode", _enum(("Climb", "Conventional"), "Climb or conventional milling."), None)
_FINISH = (
    ("finishing_passes", "FinishingPasses", _int("Finishing passes at the final size; default 0.", 0), None),
    ("finishing_offset", "FinishingOffset", _num("Stock the rough passes leave for the finishing passes, mm.",
     minimum=0), "finishing_passes > 0"),
)  # fmt: skip
_POCKET = (
    _CUT_MODE,
    ("step_over", "StepOver", _percent("Step over between passes."), None),
    ("angle", "Angle", _num("Direction of the ZigZag, Line or Grid passes, degrees.", minimum=-360, maximum=360),
     "a ZigZag, Line or Grid clearing_pattern"),
    ("start_at", "StartAt", _enum(("Center", "Edge"), "Where Offset clearing starts."),
     "clearing_pattern Offset"),
    ("extra_offset", "ExtraOffset", _num("Extra offset of the boundary, mm; negative cuts closer to the walls."),
     None),
    ("finish_depth", "FinishDepth", _num("Depth of a last thin step, mm; 0 = none.", minimum=0), None),
) + _FINISH  # fmt: skip
_CLEARING = ("ZigZag", "Offset", "Line", "Grid")


def _clearing(choices):
    return ("clearing_pattern", "ClearingPattern", _enum(choices, "Clearing pattern."), None)


# tool id: (26.3 op, base kinds or None (no base), base required, depth params, settings, doc, example, hint)
_OPS = {
    "cam.profile": ("Profile", ("Face", "Edge"), False, ("start_depth", "final_depth", "step_down"), (
        ("side", "Side", _enum(("Outside", "Inside"), "Side of the base the tool runs on."),
         "base faces or edges and use_compensation true"),
        ("direction", "Direction", _enum(("CW", "CCW"), "Direction the tool goes around the contour."), None),
        ("use_compensation", "UseComp", _bool("Offset the path by the tool radius; default true."), None),
        ("offset_extra", "OffsetExtra", _num("Extra offset of the path, mm (stock to leave if > 0)."), None),
        ("num_passes", "NumPasses", _int("Rough passes; default 1.", 1), None),
        ("stepover", "Stepover", _num("Distance between rough passes, mm.", minimum=0),
         "num_passes > 1"),
        ("handle_multiple", "HandleMultipleFeatures", _enum(("Collectively", "Individually"),
         "Profile several base features together or one by one."), None),
        ("process_perimeter", "processPerimeter", _bool("Profile the outer edge of base faces."),
         "base faces"),
        ("process_holes", "processHoles", _bool("Profile the holes of base faces."), "base faces"),
        ("process_circles", "processCircles", _bool("Profile the circular holes of base faces."),
         "base faces"),
    ) + _FINISH,
        "CAM Profile operation (CAM_Profile, 2D contour): mill around the outline of the whole model (no base), "
        "of base faces (outer edge, holes) or along base edges, at the given depths, inside or outside, with "
        "rough and finishing passes.",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face3"}], "side": "Outside", "final_depth": 0,
         "step_down": 2, "finishing_passes": 1, "finishing_offset": 0.2},
        "Give base faces or edges of a Job model, or none for its outline."),
    "cam.pocket": ("Pocket", ("Face",), True, ("start_depth", "final_depth", "step_down"),
                   (_clearing(_CLEARING + ("No clearing",)),) + _POCKET,
        "CAM 3D Pocket operation (CAM_Pocket3D): clear the material above base faces of a Job model, also "
        "non-planar ones, down to them in steps. Pattern ZigZag, Offset, Line, Grid or No clearing (finishing "
        "passes only).",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face12"}], "clearing_pattern": "Offset", "step_over": 40,
         "step_down": 2},
        "Give the floor faces to clear down to."),
    "cam.pocket_shape": ("PocketShape", ("Face", "Edge"), True, ("start_depth", "final_depth", "step_down"),
                         (_clearing(_CLEARING + ("No clearing",)),) + _POCKET + (
        ("use_outline", "UseOutline", _bool("Clear the whole outline of each face, ignoring its holes."), None),),
        "CAM Pocket Shape operation (CAM_Pocket_Shape): clear a 2.5D pocket bounded by base faces or a closed "
        "loop of base edges, from the start depth down to the floor in steps.",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face12"}], "clearing_pattern": "ZigZag", "angle": 45,
         "finishing_passes": 1},
        "Give the pocket floor faces or a closed loop of edges."),
    "cam.mill_face": ("MillFace", ("Face",), True, ("start_depth", "final_depth", "step_down"),
                      (_clearing(_CLEARING),) + _POCKET + (
        ("boundary_shape", "BoundaryShape", _enum(("Boundbox", "Face Region", "Perimeter", "Stock"),
         "Area to face: the face's bounding box, the face region, its perimeter or the whole stock."), None),
        ("clear_edges", "ClearEdges", _bool("Run the tool past the edges of the boundary."), None),
        ("exclude_raised", "ExcludeRaisedAreas", _bool("Leave out areas raised above the base face."), None)),
        "CAM Face milling operation (CAM_MillFace): mill the top of base faces flat; boundary_shape picks the "
        "area (bounding box, face region, perimeter or the whole stock).",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face3"}], "boundary_shape": "Stock", "step_over": 50},
        "Give the planar faces to mill flat."),
    "cam.mill_facing": ("MillFacing", None, False, ("start_depth", "final_depth", "step_down"), (
        ("clearing_pattern", "ClearingPattern", _enum(("ZigZag", "Bidirectional", "Directional", "Spiral Circular",
         "Spiral Rectangular"), "Facing pattern."), None),
        _CUT_MODE,
        ("step_over", "StepOver", _percent("Step over between passes."), None),
        ("angle", "Angle", _num("Direction of the passes, degrees.", minimum=-360, maximum=360), None),
        ("pass_extension", "PassExtension", _num("Run each pass past the stock edge, mm.", minimum=0),
         "a clearing_pattern other than Spiral Circular and Spiral Rectangular"),
        ("stock_extension", "StockExtension", _num("Grow the faced area beyond the stock, mm.", minimum=0), None),
        ("axial_stock_to_leave", "AxialStockToLeave", _num("Material left above the final depth, mm.", minimum=0),
         None),
        ("reverse", "Reverse", _bool("Reverse the pass order."), None)),
        "CAM Mill Facing operation (CAM_MillFacing): face the top of the whole stock down to the model top (no "
        "base), with zigzag, directional or spiral passes.",
        {"job": "Job", "clearing_pattern": "ZigZag", "step_over": 25, "axial_stock_to_leave": 0.2},
        "Check the Job stock is above the model."),
    "cam.adaptive": ("Adaptive", ("Face", "Edge"), True, ("start_depth", "final_depth", "step_down"), (
        ("operation_type", "OperationType", _enum(("Clearing", "Profiling"), "Clear the area or only profile it."),
         None),
        ("side", "Side", _enum(("Outside", "Inside"), "Machine inside or outside the base boundary."), None),
        ("step_over", "StepOverPercent", _percent("Maximum engagement."), None),
        ("stock_to_leave", "StockToLeave", _num("Radial stock to leave, mm.", minimum=0), None),
        ("tolerance", "Tolerance", _num("Path accuracy, 0 < t <= 1 (lower is finer and slower).", maximum=1), None),
        ("force_inside_out", "ForceInsideOut", _bool("Always cut from the inside out."), None),
        ("use_outline", "UseOutline", _bool("Clear the outline of each face, ignoring its holes."), None),
        ("finish_depth", "FinishDepth", _num("Depth of a last thin step, mm; 0 = none.", minimum=0), None)),
        "CAM Adaptive clearing operation (CAM_Adaptive): high-speed roughing with constant tool engagement "
        "inside or outside base faces or edges, in steps down to them.",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face12"}], "step_over": 20, "stock_to_leave": 0.2},
        "Give the faces or edge loops to clear."),
    "cam.slot": ("Slot", ("Face", "Edge", "Vertex"), True, ("start_depth", "final_depth", "step_down"), (
        ("cut_pattern", "CutPattern", _enum(("Directional", "Bidirectional"), "Cut one way or back and forth."),
         None),
        ("path_orientation", "PathOrientation", _enum(("Start to End", "Perpendicular"),
         "Slot from the first reference to the second, or across them."), None),
        ("reference1", "Reference1", _enum(("Center of Mass", "Center of BoundBox", "Lowest Point", "Highest Point",
         "Long Edge", "Short Edge", "Vertex"), "Point taken from the first base element."), None),
        ("reference2", "Reference2", _enum(("Center of Mass", "Center of BoundBox", "Lowest Point", "Highest Point",
         "Vertex"), "Point taken from the second base element."), None),
        ("extend_start", "ExtendPathStart", _num("Lengthen (or shorten if < 0) the slot at its start, mm."), None),
        ("extend_end", "ExtendPathEnd", _num("Lengthen (or shorten if < 0) the slot at its end, mm."), None),
        ("extend_radius", "ExtendRadius", _num("Grow the radius of an arc slot, mm."), None),
        ("reverse_direction", "ReverseDirection", _bool("Cut the slot from its end to its start."), None)),
        "CAM Slot operation (CAM_Slot): mill a slot one tool wide along a base edge, across a base face, or "
        "between two base elements (faces, edges, vertices). A slot whose tool sweep cuts into the model is "
        "refused.",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face12"}], "extend_start": -2.5, "extend_end": -2.5},
        "Shorten it with negative extend_start / extend_end, or give other base elements."),
    "cam.helix": ("Helix", ("Face", "Edge"), True, ("start_depth", "final_depth"), (
        _CUT_MODE,
        ("side", "Side", _enum(("Inside", "Outside"), "Mill the hole (Inside) or a boss around it (Outside)."), None),
        ("start_at", "StartAt", _enum(("Inside", "Outside"), "Start at the centre or at the wall."), None),
        ("step_over", "StepOver", _percent("Radial step between helix rings."), None),
        ("max_pitch", "HelixMaxPitch", _num("Depth per helix turn, mm, > 0; default the tool diameter."), None),
        ("finish_circle", "FinishHelixCircle", _bool("End each ring with a full circle at the bottom."), None)),
        "CAM Helix operation (CAM_Helix): helical interpolation that mills round holes (or bosses) given by their "
        "cylindrical wall faces or circular edges, ring by ring with max_pitch per turn.",
        {"job": "Job", "base": [{"object": "Part", "sub": "Face7"}], "cut_mode": "Climb", "max_pitch": 1},
        "Give the cylindrical walls or circular edges of round holes."),
}  # fmt: skip


def _round_hole(element):
    return (type(getattr(element, "Surface", None)).__name__ == "Cylinder"
            or type(getattr(element, "Curve", None)).__name__ == "Circle")  # fmt: skip


def _bases(job, tool_id, kinds, required, given):
    """``[(clone, [subs])]`` from ``{object, sub}`` refs against the original models."""
    if not given:
        if required:
            raise invalid("params.base", "give at least one %s of a Job model" % " or ".join(kinds).lower())
        return []
    grouped = {}
    for index, ref in enumerate(given):
        path = "params.base[%d]" % index
        clone, sub = cam.clone_element(job, ref, path, kinds)
        if tool_id == "cam.helix" and not _round_hole(clone.Shape.getElement(sub)):
            raise invalid(path + ".sub", "%s is not a round hole: give a cylindrical hole wall face or a circular "
                          "edge" % sub)  # fmt: skip
        subs = grouped.setdefault(clone.Name, (clone, []))[1]
        if sub in subs:
            raise invalid(path, "%s of %s is given twice" % (sub, ref["object"]))
        subs.append(sub)
    return [(clone, tuple(subs)) for clone, subs in grouped.values()]


def _recording(check, hits):
    """Slot's own collision check, its answers kept in ``hits`` (26.3 only logs them)."""

    def recorded(*args):
        hits.append(check(*args))
        return hits[-1]

    return recorded


def _value(op, prop):
    value = getattr(op, prop)
    return value.Value if hasattr(value, "Value") else value


def _same(actual, expected):
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return abs(actual - expected) < 1e-6
    return actual == expected


def _set(op, prop, value):
    if any(entry[0] == prop for entry in op.ExpressionEngine):
        op.setExpression(prop, None)
    setattr(op, prop, value)


def _check_values(params):
    for name in _POSITIVE:
        if name in params and params[name] <= 0:
            raise invalid("params." + name, "must be > 0, got %s" % params[name])
    if "start_depth" in params and "final_depth" in params and params["final_depth"] >= params["start_depth"]:
        raise invalid("params.final_depth", "must be below start_depth (%s), got %s" % (params["start_depth"],
                      params["final_depth"]))  # fmt: skip


def _depth(op, prop, given):
    """The start or final depth ``op`` will have: the ``given`` one, or what the SetupSheet's expression makes of the
    one 26.3 finds in the base geometry (``updateDepths`` has run)."""
    if given is not None:
        return given
    formula = dict(op.ExpressionEngine).get(prop)
    value = op.evalExpression(formula) if formula else getattr(op, prop)
    return float(getattr(value, "Value", value))


def _check_passes(op, base, params):
    """Refuse a depth step, or a number of passes, that gives too many of them, before ``op`` makes its path."""
    if not any(name in params for name in ("max_pitch", "step_down", "num_passes", "finishing_passes")):
        return
    op.Proxy.updateDepths(op, True)
    span = _depth(op, "StartDepth", params.get("start_depth")) - _depth(op, "FinalDepth", params.get("final_depth"))
    depths = "" if "final_depth" in params else ", or give final_depth"
    if "max_pitch" in params:
        limits.within("params.max_pitch", limits.ratio(span, params["max_pitch"]) * sum(len(subs) for _, subs in base),
                      limits.CAM_TURNS, "turns", "give a larger max_pitch or fewer holes" + depths)  # fmt: skip
    steps = max(1, limits.ratio(span, params["step_down"])) if "step_down" in params else 1
    sides = params.get("num_passes", 1) + params.get("finishing_passes", 0)
    path = next(("params." + key for key in ("step_down", "num_passes") if key in params), "params.finishing_passes")
    limits.within(path, steps * sides, limits.CAM_PASSES, "passes (depth steps x side passes)", "give a larger "
                  "step_down or fewer passes" + depths)  # fmt: skip


def _operation(tool_id, params):
    op_type, kinds, required, depths, settings, _doc, _example, hint = _OPS[tool_id]
    _check_values(params)
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    base = _bases(job, tool_id, kinds, required, params.get("base")) if kinds else []
    given = [(name, prop) for name, prop in _DEPTHS if name in params and name in depths]
    given += [(name, prop) for name, prop, _schema, _hidden in settings if name in params]
    given += [("coolant_mode", "CoolantMode")] if "coolant_mode" in params else []
    hits = []

    def configure(op):
        if base:
            op.Base = base
        for name, prop in given:
            _set(op, prop, params[name])
        if hasattr(op, "ClearingPattern"):  # 26.3 updates which settings the pattern uses only on its change
            op.Proxy.onChanged(op, "ClearingPattern")
        _check_passes(op, base, params)
        for method in _SLOT_CHECKS if op_type == "Slot" else ():
            setattr(op.Proxy, method, _recording(getattr(op.Proxy, method), hits))

    depth_hint = " final_depth must be below start_depth." if "start_depth" in params or "final_depth" in params else ""
    op = cam.create_operation(job, op_type, tool_id, hint + depth_hint, label=params.get("label"),
                              controller=params.get("tool_controller"), configure=configure)  # fmt: skip
    for method in _SLOT_CHECKS if op_type == "Slot" else ():
        vars(op.Proxy).pop(method, None)
    if any(hits):
        raise ToolError(EXECUTION_ERROR, "%s: the slot's tool sweep cuts into the model (26.3: \"%s operation "
                        "collides with model\"). %s" % (tool_id, op.Label, hint), {"path": "params.base"})  # fmt: skip
    hidden = {name: why for name, _prop, _schema, why in settings if why}
    for name, prop in given:
        if name in hidden and "Hidden" in op.getEditorMode(prop):
            raise invalid("params." + name, "FreeCAD 26.3 ignores it with these settings; it needs %s" % hidden[name])
        if not _same(_value(op, prop), params[name]):
            raise ToolError(EXECUTION_ERROR, "%s: 26.3 did not keep params.%s = %r (it reads %r after the "
                            "recompute)" % (tool_id, name, params[name], _value(op, prop)),
                            {"path": "params." + name})  # fmt: skip
    return _result(job, op, op_type, depths, settings, given)


def _result(job, op, op_type, depths, settings, given):
    result = {"name": op.Name, "label": op.Label, "job": job.Name, "type": op_type,
              "tool_controller": op.ToolController.Name,
              "base": [{"object": cam.original(job, clone).Name, "sub": sub} for clone, subs in getattr(op, "Base", [])
                       for sub in subs]}  # fmt: skip
    for name, prop in _DEPTHS:
        if name in depths:
            result[name] = fmt.num(_value(op, prop))
    result["settings"] = {}
    for name, prop in given:
        if name not in depths:
            value = _value(op, prop)
            result["settings"][name] = fmt.num(value) if isinstance(value, float) else value
    result["path"] = cam.path_info(op)
    return result


_REF = {"type": "object", "additionalProperties": False, "required": ["object", "sub"],
        "properties": {"object": {"type": "string", "description": "A Job model (the original object or its clone)."},
                       "sub": {"type": "string",
                               "description": 'Element such as "Face12", "Edge3" or "Vertex1".'}}}  # fmt: skip
_DEPTH_SCHEMA = {
    "start_depth": _num("Z where cutting starts, mm; default the stock top."),
    "final_depth": _num("Z of the last cut, mm, below start_depth; default from the base (or the model bottom)."),
    "step_down": _num("Depth of each step, mm, > 0; default the tool diameter."),
}


def _schema(kinds, required, depths, settings):
    props = {"document": DOCUMENT_PARAM, "job": cam.JOB_PARAM, "tool_controller": cam.TOOL_CONTROLLER_PARAM,
             "label": {"type": "string", "description": "Operation label."},
             "coolant_mode": _enum(("None", "Flood", "Mist"), "Coolant; default from the SetupSheet.")}  # fmt: skip
    if kinds:
        props["base"] = {"type": "array", "items": _REF, "description": "%s of the Job models, against the original "
                         "model (the op uses the Job's clone)." % ", ".join(k + "s" for k in kinds)}  # fmt: skip
    props.update((name, _DEPTH_SCHEMA[name]) for name in depths)
    for name, _prop, schema, why in settings:
        props[name] = dict(schema, description=schema["description"] + (" Needs %s." % why if why else ""))
    return {"type": "object", "additionalProperties": False, "required": ["base"] if required else [],
            "properties": props}


def register(registry):
    for tool_id, (_op, kinds, required, depths, settings, doc, example, _hint) in _OPS.items():
        registry.register(tool_id, _with_example(doc, example), _schema(kinds, required, depths, settings),
                          lambda params, _id=tool_id: _operation(_id, params), mutating=True)  # fmt: skip
