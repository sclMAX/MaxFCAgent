# SPDX-License-Identifier: LGPL-3.0-only
"""CAM dressups, cam.dressup_* (wave 4, T7, odd/tasks/wave4-cam.md): a dressup takes an operation's (or another
dressup's) path and rewrites it; it replaces its base in the Job's operation list, so the base is posted once,
inside it. Lengths mm, angles degrees.

26.3 traps (probed headless):
- Only Dogbone, Tag, Boundary and Array have a headless ``Create``. The other eight are built as their GUI
  commands build them (``Path::FeaturePython`` plus the Gui module's ``ObjectDressup``, ``setup`` when present,
  the command's own defaults); their ``Create`` fails on ``obj.ViewObject`` headless.
- The GUI commands insert the dressup before its base and leave the base in ``Operations.Group`` (the view
  provider only nests it in the tree), and the post processors walk that group: here the base always leaves it.
- AxisMap reads the Job's cylinders in its constructor, so it joins the Job first.
- LeadInOut (RadiusIn/Out), RampEntry (DressupStartDepth) and PlungeMilling (StepOver, PeckRetract) bind
  defaults with expressions that overwrite a plain value on recompute: a given value clears its expression.
- Silent results: Dogbone on a path without inner corners, Boundary2 with no solid, Array with no copies and
  Z-correct without 3 probe points return the base path unchanged or an empty one; RampEntry is Invalid with a
  zero feed. A dressup that leaves no move or changes nothing is an error here, and every value given must
  read back after the recompute (RampEntry clamps an angle >= 90 to 89.9).
"""


import FreeCAD as App

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import cam_common as cam
from . import limits
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_PROBE_EXTENSIONS = (".txt", ".xyz")
_LEAD_STYLES = ("Arc", "Line", "Perpendicular", "Tangent", "Arc3d", "ArcZ", "ArcZFollow", "Helix", "Line3d", "LineZ",
                "LineZFollow", "No Retract", "Vertical")  # fmt: skip


def _number(description, minimum=None, maximum=None):
    spec = {"type": "number", "description": description}
    spec.update({k: v for k, v in (("minimum", minimum), ("maximum", maximum)) if v is not None})
    return spec


def _length(description):
    return _number(description + " mm, >= 0.", 0)


def _vector(description):
    return {"type": "array", "items": {"type": "number"}, "description": description}


def _enum(values, description):
    return {"type": "string", "enum": list(values), "description": description}


def _bool(description):
    return {"type": "boolean", "description": description}


# kind: (module, how it is built, GUI-command defaults, hint when it changes nothing, {param: (property, schema)}).
# how: "api" Create(base); "base" ObjectDressup(obj, base); "plain" ObjectDressup(obj) then obj.Base.
_DRESSUPS = {
    "dogbone": ("Path.Dressup.DogboneII", "api", {}, "Give the side the inner corners are on (side Left or Right; "
                "the default follows the profile's side and direction) or a path with inner corners.", {
        "side": ("Side", _enum(("Left", "Right"), "Side of the path the bones go on.")),
        "style": ("Style", _enum(("Dogbone", "T-bone horizontal", "T-bone vertical", "T-bone long edge",
                                  "T-bone short edge"), "Bone shape; default Dogbone.")),
        "incision": ("Incision", _enum(("adaptive", "fixed", "custom"), "Bone length rule; default adaptive.")),
        "custom": ("Custom", _length("Bone length with incision custom,")),
        "only_closed_profiles": ("OnlyClosedProfiles", _bool("Bones only on outer closed profiles.")),
    }),
    "tag": ("Path.Dressup.Tags", "api", {}, "Make the tags lower than the cut depth.", {
        "width": ("Width", _length("Tag width,")),
        "height": ("Height", _length("Tag height,")),
        "angle": ("Angle", _number("Tag ramp angle, degrees.", 1, 90)),
        "radius": ("Radius", _length("Tag fillet radius,")),
    }),
    "boundary": ("Path.Dressup.Boundary", "api", {}, "Keep the inside (inside true) of a boundary the path crosses.", {
        "inside": ("Inside", _bool("Keep the path inside the boundary (default) or outside it.")),
        "offset": ("Offset", _length("Shrink (inside) or grow (outside) the boundary by")),
        "retract_threshold": ("RetractThreshold", _length("Join cuts closer than this without a retract,")),
    }),
    "boundary_shape": ("Path.Dressup.Gui.Boundary2", "base", {}, "Give a solid the path crosses.", {
        "side": ("Side", _enum(("Inside", "Outside"), "Keep the path inside (default) or outside the solid.")),
        "offset": ("Offset", _length("Shrink (inside) or grow (outside) the solid by")),
        "retract_threshold": ("RetractThreshold", _length("Join cuts closer than this without a retract,")),
    }),
    "array": ("Path.Dressup.Array", "api", {}, "Give copies (Linear1D, Polar) or copies_x and copies_y "
              "(Linear2D) and an offset or angle.", {
        "type": ("Type", _enum(("Linear1D", "Linear2D", "Polar"), "Arrangement; default Linear1D.")),
        "copies": ("Copies", {"type": "integer", "minimum": 0, "description": "Copies besides the original "
                              "(Linear1D, Polar)."}),
        "copies_x": ("CopiesX", {"type": "integer", "minimum": 0, "description": "Linear2D copies along X."}),
        "copies_y": ("CopiesY", {"type": "integer", "minimum": 0, "description": "Linear2D copies along Y."}),
        "offset": ("Offset", _vector("[x, y, z] mm between linear copies.")),
        "angle": ("Angle", _number("Polar: total angle, degrees.")),
        "centre": ("Centre", _vector("Polar: [x, y, z] centre of rotation.")),
    }),
    "mirror": ("Path.Dressup.Gui.Mirror", "base", {}, "Give a mirror_axis other than None.", {
        "mirror_axis": ("MirrorAxis", _enum(("X", "Y", "XY", "None"), "Axis to mirror across; default X.")),
        "offset": ("Offset", _vector("[x, y, z] mm of the mirror axis.")),
        "center_model": ("CenterModel", _bool("Mirror at the centre of the model.")),
        "keep_base_path": ("KeepBasePath", _bool("Keep the original path as well.")),
    }),
    "lead_in_out": ("Path.Dressup.Gui.LeadInOut", "base", {}, "Turn lead_in or lead_out on.", {
        "lead_in": ("LeadIn", _bool("Add a lead-in (default true).")),
        "lead_out": ("LeadOut", _bool("Add a lead-out (default true).")),
        "style_in": ("StyleIn", _enum(_LEAD_STYLES, "Lead-in style; default Arc.")),
        "style_out": ("StyleOut", _enum(_LEAD_STYLES, "Lead-out style; default Arc.")),
        "radius_in": ("RadiusIn", _length("Lead-in radius or length (default 1.5 x tool radius),")),
        "radius_out": ("RadiusOut", _length("Lead-out radius or length (default 1.5 x tool radius),")),
        "angle_in": ("AngleIn", _number("Lead-in angle, degrees; default 45.", 1, 90)),
        "angle_out": ("AngleOut", _number("Lead-out angle, degrees; default 45.", 1, 90)),
        "rapid_plunge": ("RapidPlunge", _bool("Plunge with G0.")),
    }),
    "ramp_entry": ("Path.Dressup.Gui.RampEntry", "base", {}, "Give the tool controller non-zero feeds "
                   "(cam.tool_controller) and a path with plunges.", {
        "method": ("Method", _enum(("Helix", "RampMethod1", "RampMethod2", "RampMethod3", "RampMethod4"),
                                   "Ramp method; default RampMethod3.")),
        "angle": ("Angle", _number("Ramp angle, degrees; default 60.", 1, 89)),
        "ramp_vertical": ("RampVertical", _bool("Measure the angle from the vertical.")),
        "start_depth": ("DressupStartDepth", _number("Ramp only below this Z, mm; with use_start_depth.")),
        "use_start_depth": ("UseStartDepth", _bool("Leave moves above start_depth unramped.")),
    }),
    "plunge_milling": ("Path.Dressup.Gui.PlungeMilling", "base", {}, "Give a step_over shorter than the path.", {
        "step_over": ("StepOver", _number("Distance between plunges, mm, > 0 (default 0.2 x tool diameter).", 0.01)),
        "use_drilling_cycle": ("UseDrillingCycle", _bool("Plunge with drilling cycles instead of G1.")),
        "peck_depth": ("PeckDepth", _length("Peck depth (0: no pecking),")),
        "chip_break": ("ChipBreak", _bool("Chip breaking; needs peck_depth.")),
        "dwell_time": ("DwellTime", _number("Dwell between pecks, s, without peck_depth.", 0)),
    }),
    "axis_map": ("Path.Dressup.Gui.AxisMap", "plain", {}, "Give an axis_map whose input axis the path moves on.", {
        "axis_map": ("AxisMap", _enum(("X->A", "Y->A", "X->B", "Y->B", "X->C", "Y->C"), "Linear axis wrapped "
                                      "onto a rotary one; default Y->A.")),
        "radius": ("Radius", _number("Radius of the wrapped stock, mm, > 0 (default the largest cylinder of the "
                                     "Job).", 0.01)),
        "reverse": ("Reverse", _bool("Reverse the rotary direction.")),
    }),
    "drag_knife": ("Path.Dressup.Gui.Dragknife", "plain", {"filter_angle": 20, "offset": 2, "pivot_height": 4},
                   "Give a path with corners sharper than filter_angle.", {
        "filter_angle": ("filterAngle", _number("Corners below this angle get no corner action; default 20.", 0, 180)),
        "offset": ("offset", _length("Distance the knife point trails the spindle (default 2),")),
        "pivot_height": ("pivotheight", _length("Lift during a corner action (default 4),")),
    }),
    "z_correct": ("Path.Dressup.Gui.ZCorrect", "plain", {}, "Give a probe file of at least 3 points (x y z per "
                  "line) on a grid that covers the path.", {
        "arc_interpolate": ("ArcInterpolate", _number("Arc deflection, mm, > 0; default 0.1.", 0.001)),
        "segment_length": ("SegInterpolate", _number("Split lines into segments of this length, mm, > 0; "
                                                     "default 1.", 0.01)),
    }),
}  # fmt: skip


def _boundary_solid(doc, ref):
    obj = refs.find_object(doc, ref, "params.boundary")
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or not shape.Solids:
        raise invalid("params.boundary", "%s has no solid; give a solid the path should stay in or out of" % obj.Name)
    return obj


def _build(job, base, module, how):
    """The dressup of ``base`` in the Job, in its base's slot of ``Operations.Group``."""
    mod = cam.cam_module(module)
    doc = job.Document
    with cam.active(doc):
        if how == "api":
            obj = mod.Create(base)
            if obj is None:  # 26.3 logs why (a compound such as an operation array is not dressed)
                raise invalid("params.base", "%s can not take this dressup; give a single operation" % base.Name)
        else:
            obj = doc.addObject("Path::FeaturePython", "Dressup")
            job.Proxy.addOperation(obj, base, True)  # before the proxy: AxisMap looks up its Job
            proxy = mod.ObjectDressup(obj, base) if how == "base" else mod.ObjectDressup(obj)
            obj.Base = base
            if hasattr(proxy, "setup"):
                proxy.setup(obj)
    group = job.Operations.Group
    if obj not in group:
        job.Proxy.addOperation(obj, base, True)
    elif base in group:
        group.remove(base)
        job.Operations.Group = group
    base.Visibility = False  # the 26.3 dressup commands hide the dressed base, Boundary also its own stock
    if getattr(obj, "Stock", None) is not None and obj.Stock is not job.Stock:
        obj.Stock.Visibility = False
    return obj


def _read(obj, prop):
    value = getattr(obj, prop)
    if hasattr(value, "Value"):
        return fmt.num(value.Value)
    if isinstance(value, App.Vector):
        return fmt.vec(value)
    if isinstance(value, App.DocumentObject):
        return value.Name
    return fmt.num(value) if isinstance(value, float) else value


def _normal(value):
    if isinstance(value, list):
        return [fmt.num(v) for v in value]
    return fmt.num(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _set(obj, prop, value):
    if any(path == prop for path, _ in obj.ExpressionEngine):
        obj.setExpression(prop, None)
    setattr(obj, prop, App.Vector(*value) if isinstance(value, list) else value)


def _check_size(base, params):
    fewer = "give fewer copies, or cam.op_array, which takes %d" % limits.COPIES
    if params.get("type") == "Linear2D":
        copies = (params.get("copies_x", 0) + 1) * (params.get("copies_y", 0) + 1)
        limits.within("params.copies_x", copies, limits.DRESSUP_COPIES, "copies", fewer)
    else:
        limits.within("params.copies", params.get("copies", 0), limits.DRESSUP_COPIES, "copies", fewer)
    for name in ("segment_length", "step_over"):
        if name in params:
            limits.within("params." + name, limits.ratio(base.Path.Length, params[name]), limits.PATH_PIECES,
                          "pieces of the path", "give a larger " + name)  # fmt: skip


def dressup(kind):
    module, how, defaults, hint, props = _DRESSUPS[kind]
    tool = "cam.dressup_" + kind

    def run(params):
        doc = refs.find_document(params.get("document"))
        job = cam.find_job(doc, params.get("job"))
        base = cam.operation(job, params["base"], "params.base")
        extra = {}
        if kind == "boundary_shape":
            extra["Boundary"] = _boundary_solid(doc, params["boundary"])
        if kind == "z_correct":
            extra["probefile"] = cam.input_file(params["probe_file"], "params.probe_file", "a probe point file",
                                                _PROBE_EXTENSIONS)  # fmt: skip
        cam.check_path(base, tool, "Dress an operation that has a path.")
        _check_size(base, params)
        before = base.Path.toGCode()
        obj = _build(job, base, module, how)
        if "label" in params:
            obj.Label = params["label"]
        given = dict(defaults, **{p: params[p] for p in props if p in params})
        for param, value in given.items():
            if isinstance(value, list) and len(value) != 3:
                raise invalid("params." + param, "give [x, y, z], got %r" % (value,))
        for param, value in given.items():
            _set(obj, props[param][0], value)
        for prop, value in extra.items():
            setattr(obj, prop, value)
        info = cam.check_path(obj, tool, hint)
        if obj.Path.toGCode() == before:
            raise ToolError(EXECUTION_ERROR, "%s: the dressup changed nothing in %s's path. %s"
                            % (tool, base.Name, hint))  # fmt: skip
        settings = {param: _read(obj, prop) for param, (prop, _) in props.items()}
        for param, value in given.items():
            if _normal(settings[param]) != _normal(value):
                raise ToolError(EXECUTION_ERROR, "%s: 26.3 changed %s from %r to %r; give a value in its range"
                                % (tool, param, value, settings[param]), {"path": "params." + param})  # fmt: skip
        if kind == "boundary_shape":
            settings["boundary"] = obj.Boundary.Name
        return {"name": obj.Name, "label": obj.Label, "job": job.Name, "base": base.Name, "path": info,
                "base_path": cam.path_info(base), "settings": settings}  # fmt: skip

    return run


_DOCS = {
    "dogbone": ("Dogbone dressup (CAM_DressupDogbone): cut bones into the inner corners of a profile or pocket "
                "path so square parts fit.", {"base": "Profile", "style": "T-bone horizontal"}),
    "tag": ("Holding tag dressup (CAM_DressupTag): leave tabs on a through profile so the part stays in the "
            "stock; tags are spread along the path.", {"base": "Profile", "width": 6, "height": 2}),
    "boundary": ("Boundary dressup (CAM_DressupPathBoundary): keep only the moves inside (or outside) a copy of "
                 "the Job's stock box.", {"base": "Pocket", "inside": True, "offset": 1}),
    "boundary_shape": ("Shape boundary dressup (CAM_DressupPathBoundary2): keep only the moves inside (or outside) "
                       "a solid of the document.", {"base": "Profile", "boundary": "Box", "side": "Outside"}),
    "array": ("Array dressup (CAM_DressupArray): repeat a toolpath in a Linear1D, Linear2D or Polar arrangement "
              "of copies.", {"base": "Profile", "type": "Linear1D", "copies": 3, "offset": [60, 0, 0]}),
    "mirror": ("Mirror dressup (CAM_DressupMirror): mirror a toolpath across the X, Y or both axes, optionally "
               "keeping the original.", {"base": "Profile", "mirror_axis": "X", "keep_base_path": True}),
    "lead_in_out": ("Lead-in/lead-out dressup (CAM_DressupLeadInOut): add entry and exit moves (arc, line, "
                    "helix...) to a profile path.", {"base": "Profile", "style_in": "Arc", "radius_in": 4}),
    "ramp_entry": ("Ramp entry dressup (CAM_DressupRampEntry): replace straight plunges with ramps or helices; "
                   "needs feeds on the tool controller.", {"base": "Profile", "method": "Helix", "angle": 30}),
    "plunge_milling": ("Plunge milling dressup (CAM_DressupPlungeMilling): turn a path into a row of vertical "
                       "plunges, optionally as drilling cycles.", {"base": "Profile", "step_over": 1.5}),
    "axis_map": ("Axis map dressup (CAM_DressupAxisMap): wrap a linear axis onto a rotary one (Y->A...) for a "
                 "4th-axis machine.", {"base": "Profile", "axis_map": "Y->A", "radius": 20}),
    "drag_knife": ("Drag knife dressup (CAM_DressupDragKnife): add swivel moves at corners for a drag knife "
                   "cutter.", {"base": "Profile", "offset": 1.5, "pivot_height": 3}),
    "z_correct": ("Z-correct dressup (CAM_DressupZCorrect): adjust Z to a probed surface read from a point file "
                  "(x y z per line, as the probe operation records).",
                  {"base": "Profile", "probe_file": "/home/me/probe.txt", "segment_length": 2}),
}  # fmt: skip


def _schema(kind):
    props = {"document": DOCUMENT_PARAM, "job": cam.JOB_PARAM,
             "base": {"type": "string", "description": "Operation or dressup to dress (name or label), at the top "
                      "of the Job's operation list; the new dressup takes its place there."},
             "label": {"type": "string", "description": "Label of the dressup."}}  # fmt: skip
    required = ["base"]
    if kind == "boundary_shape":
        props["boundary"] = {"type": "string", "description": "Solid (name or label) that limits the path."}
        required.append("boundary")
    if kind == "z_correct":
        props["probe_file"] = {"type": "string", "description": "Absolute path of the probe points file (.txt "
                               "or .xyz, also after following symlinks; read only)."}  # fmt: skip
        required.append("probe_file")
    props.update({param: spec for param, (_, spec) in _DRESSUPS[kind][4].items()})
    return {"type": "object", "additionalProperties": False, "required": required, "properties": props}


def register(registry):
    for kind, (doc, example) in _DOCS.items():
        doc += (" The dressup replaces its base in the Job (the base is posted inside it); the result gives the "
                "path's command and move counts before and after and every setting.")  # fmt: skip
        registry.register("cam.dressup_" + kind, _with_example(doc, example), _schema(kind), dressup(kind),
                          mutating=True)
