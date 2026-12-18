# SPDX-License-Identifier: LGPL-3.0-only
"""CAM 3D and supplemental operations (wave 4, T6, odd/tasks/wave4-cam.md): cam.surface, cam.waterline,
cam.planar_surface, cam.rotary_surface (always refused), cam.custom, cam.comment, cam.stop, cam.fixture,
cam.copy, cam.simple_copy, cam.op_array, cam.op_active and cam.start_point. Lengths mm.

26.3 traps handled here (probed headless):
- Waterline on faces without walls (the top face alone) makes 10 commands and no move: check_path rejects it.
- RotarySurface without a Job Machine makes 2 commands; reading a Machine creates ``CamAssets/Machines`` in the
  profile, so the tool is refused without touching it.
- CAM_Fixture (``Path.Main.Gui.Fixture``) sets ``obj.ViewObject.Visibility`` in execute (Invalid headless) and
  writes ``"G0" + str(z)``, the malformed word ``G011.0``: cam.fixture is a Custom op with the checked word.
- Custom drops a line it can not parse with only a warning; Array gives an empty path for bases with different
  tool controllers or any coolant, and stacks copies on one spot for a zero offset or angle; PlanarSurface
  ignores its start point. All are refused.
"""

import FreeCAD as App
import Path

from .. import refs
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import cam_common as cam
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

def _info(op, job, **extra):
    return dict({"name": op.Name, "label": op.Label, "job": job.Name, "path": cam.path_info(op)}, **extra)


def _job(params):
    return cam.find_job(refs.find_document(params.get("document")), params.get("job"))


def _faces(job, faces):
    """``op.Base`` for ``faces`` given against the original models: [(clone, (subs...))]."""
    base = {}
    for index, face in enumerate(faces):
        clone, sub = cam.clone_element(job, face, "params.faces[%d]" % index, ("Face",))
        base.setdefault(clone, []).append(sub)
    return [(clone, tuple(subs)) for clone, subs in base.items()]


# param: op property
_OPTIONS = {"cut_pattern": "CutPattern", "step_over": "StepOver", "sample_interval": "SampleInterval",
            "boundary": "BoundBox", "algorithm": "Algorithm", "strategy": "Strategy"}  # fmt: skip


def _op3d(op_type, tool, params):
    if params.get("sample_interval", 1) <= 0:
        raise invalid("params.sample_interval", "must be > 0 mm, got %s" % params["sample_interval"])
    if "cut_pattern" in params and params.get("strategy", "SurfaceScan") != "SurfaceScan":
        raise invalid("params.cut_pattern", "is only used by strategy SurfaceScan (26.3 ignores it with %s); leave "
                      "it out" % params["strategy"])  # fmt: skip
    job = _job(params)
    base = _faces(job, params.get("faces", []))

    def configure(op):
        op.Base = base
        for param, prop in _OPTIONS.items():
            if param in params:
                setattr(op, prop, params[param])

    hint = ("Leave faces out to machine the whole model, or give faces with walls" if base else
            "Check that the tool controller's bit reaches the model")  # fmt: skip
    op = cam.create_operation(job, op_type, tool, hint, params.get("label"), params.get("tool_controller"), configure)
    return _info(op, job)


def surface(params):
    return _op3d("Surface", "cam.surface", params)


def waterline(params):
    return _op3d("Waterline", "cam.waterline", params)


def planar_surface(params):
    return _op3d("PlanarSurface", "cam.planar_surface", params)


def rotary_surface(params):
    job = _job(params)
    raise ToolError(INVALID_PARAMS, "params.job: cam.rotary_surface needs a Machine with a rotary axis on Job %s; "
                    "26.3 reads machines from the FreeCAD profile and these tools never set or read one, so a "
                    "rotary surface would be an empty path. Use cam.surface (3-axis) instead" % job.Name,
                    {"path": "params.job"})  # fmt: skip


def _gcode_lines(lines, path):
    if not lines:
        raise invalid(path, "give at least one G-code line")
    for index, line in enumerate(lines):
        try:
            if not line.strip():
                raise ValueError("empty line")
            Path.Command(line.strip(), {})
        except ValueError as exc:
            raise invalid("%s[%d]" % (path, index), "%r is not a G-code line 26.3 can parse (%s); 26.3 would drop it "
                          "silently" % (line, exc)) from exc  # fmt: skip
    return [line.strip() for line in lines]


def _custom(params, tool, lines, cutting=False, coolant=None):
    """A Custom op with ``lines``; every line must reach its path (26.3 drops failing ones with a warning)."""
    job = _job(params)

    def configure(op):
        op.Gcode = lines
        if coolant is not None:
            op.CoolantMode = coolant

    op = cam.create_operation(job, "Custom", tool, "Check the G-code lines", params.get("label"),
                              params.get("tool_controller"), configure, cutting)  # fmt: skip
    if len(op.Path.Commands) != len(lines) + 3:  # the op comment, (Begin Custom) and (End Custom)
        raise ToolError(EXECUTION_ERROR, "%s: %s kept %d of %d G-code lines" % (tool, op.Name,
                        len(op.Path.Commands) - 3, len(lines)))  # fmt: skip
    return op, job


def custom(params):
    op, job = _custom(params, "cam.custom", _gcode_lines(params["gcode"], "params.gcode"))
    return _info(op, job)


def fixture(params):
    word = cam.check_fixture(params["fixture"], "params.fixture")
    op, job = _custom(dict(params, label=params.get("label", "Fixture " + word)), "cam.fixture", [word])
    return _info(op, job, fixture=word)


def _supplemental(params, module, cls, name, setup):
    """A Path::FeaturePython built from a 26.3 Gui-module class (its command only works through the GUI)."""
    job = _job(params)
    doc = job.Document
    obj = doc.addObject("Path::FeaturePython", name)
    getattr(cam.cam_module(module), cls)(obj)
    setup(obj)
    if params.get("label"):
        obj.Label = params["label"]
    job.Proxy.addOperation(obj)
    cam.check_path(obj, "cam." + name.lower(), "", cutting=False)
    return obj, job


def comment(params):
    text = params["text"]
    if not text.strip():
        raise invalid("params.text", "must not be empty")
    if any(c in text for c in "()\n\r"):
        raise invalid("params.text", "must not contain parentheses or line breaks: they would end the G-code "
                      "comment and turn the rest into commands")  # fmt: skip
    obj, job = _supplemental(params, "Path.Op.Gui.Comment", "Comment", "Comment", lambda o: setattr(o, "Comment", text))
    return _info(obj, job)


def stop(params):
    kind = "Mandatory" if params.get("mandatory") else "Optional"
    obj, job = _supplemental(params, "Path.Op.Gui.Stop", "Stop", "Stop", lambda o: setattr(o, "Stop", kind))
    return _info(obj, job, stop=kind)


def _cutting_op(job, ref, path):
    op = cam.operation(job, ref, path)
    if not cam.path_info(op)["moves"]:
        raise invalid(path, "%s makes no cutting moves (inactive, or not a cutting operation): nothing to copy" % op.Name)
    return op


def _same_tool(job, refs_list, path):
    """The ops named in ``refs_list``, all cutting and sharing one tool controller and coolant mode."""
    util = cam.cam_module("Path.Base.Util")
    ops = [_cutting_op(job, ref, "%s[%d]" % (path, i)) for i, ref in enumerate(refs_list)]
    if not ops:
        raise invalid(path, "give at least one operation")
    for index, op in enumerate(ops[1:], 1):
        for what, get in (("tool controller", util.toolControllerForOp), ("coolant mode", util.coolantModeForOp)):
            if get(op) != get(ops[0]):
                raise invalid("%s[%d]" % (path, index), "%s uses another %s than %s; all must share one" % (op.Name,
                              what, ops[0].Name))  # fmt: skip
    return ops


def copy(params):
    job = _job(params)
    base = _cutting_op(job, params["operation"], "params.operation")
    obj = job.Document.addObject("Path::FeaturePython", base.Name + "_Copy")
    cam.cam_module("Path.Op.Gui.Copy").ObjectPathCopy(obj)
    obj.Base = base
    obj.ToolController = getattr(base, "ToolController", None)
    if params.get("label"):
        obj.Label = params["label"]
    job.Proxy.addOperation(obj)
    cam.check_path(obj, "cam.copy", "")
    return _info(obj, job, base=base.Name)


def simple_copy(params):
    job = _job(params)
    ops = _same_tool(job, params["operations"], "params.operations")
    util, utils = cam.cam_module("Path.Base.Util"), cam.cam_module("PathScripts.PathUtils")
    lines = [c.toGCode() for op in ops for c in utils.getPathWithPlacement(op).Commands]
    tc = util.toolControllerForOp(ops[0])
    op, job = _custom(dict(params, tool_controller=tc.Name, label=params.get("label", ops[0].Name + "_SimpleCopy")),
                      "cam.simple_copy", lines, True, util.coolantModeForOp(ops[0]))  # fmt: skip
    return _info(op, job, sources=[o.Name for o in ops])


_ARRAY_FIELDS = {"Linear1D": ("copies", "offset"), "Linear2D": ("copies_x", "copies_y", "offset", "swap_direction"),
                 "Polar": ("copies", "angle", "centre")}  # fmt: skip
_ARRAY_PROPS = {"copies": "Copies", "copies_x": "CopiesX", "copies_y": "CopiesY",
                "swap_direction": "SwapDirection", "reverse": "ReverseDirection"}  # fmt: skip


def op_array(params):
    kind = params.get("type", "Linear1D")
    allowed = _ARRAY_FIELDS[kind]
    for field in sorted(set(f for fields in _ARRAY_FIELDS.values() for f in fields)):
        if field in params and field not in allowed:
            raise invalid("params." + field, "is not used by a %s array (its fields: %s)" % (kind, ", ".join(allowed)))
    if kind != "Linear2D" and params.get("copies", 0) < 1:
        raise invalid("params.copies", "must be >= 1, got %s" % params.get("copies"))
    if kind == "Linear2D" and params.get("copies_x", 0) + params.get("copies_y", 0) < 1:
        raise invalid("params.copies_x", "give copies_x or copies_y >= 1")
    if kind != "Polar" and not any(params.get("offset", [0, 0, 0])):
        raise invalid("params.offset", "must not be [0, 0, 0]: every copy would cut the same place")
    if kind == "Polar" and not params.get("angle", 360):
        raise invalid("params.angle", "must not be 0: every copy would cut the same place")
    job = _job(params)
    ops = _same_tool(job, params["operations"], "params.operations")
    for index, op in enumerate(ops):
        if cam.cam_module("Path.Base.Util").coolantModeForOp(op) != "None":
            raise invalid("params.operations[%d]" % index, "%s uses coolant; 26.3 arrays only ops with coolant "
                          "None (else an empty path)" % op.Name)  # fmt: skip
    obj = job.Document.addObject("Path::FeaturePython", "Array")
    cam.cam_module("Path.Op.Gui.Array").ObjectArray(obj)
    obj.Base = ops
    obj.Type = kind
    for param, prop in _ARRAY_PROPS.items():
        if param in params:
            setattr(obj, prop, params[param])
    if kind == "Polar":
        obj.Angle = params.get("angle", 360)
        obj.Centre = App.Vector(*params.get("centre", [0, 0, 0]))
    else:
        obj.Offset = App.Vector(*params["offset"])
    if params.get("label"):
        obj.Label = params["label"]
    job.Proxy.addOperation(obj)
    cam.check_path(obj, "cam.op_array", "Check the base operations")
    return _info(obj, job, type=kind, sources=[o.Name for o in ops])


def op_active(params):
    job = _job(params)
    op = cam.operation(job, params["operation"], "params.operation")
    if not hasattr(op, "Active"):
        raise invalid("params.operation", "%s has no Active switch in 26.3 (comments, stops and copies are always "
                      "output)" % op.Name)  # fmt: skip
    if op.Active == params["active"]:
        raise invalid("params.active", "%s is already %s" % (op.Name, "active" if op.Active else "inactive"))
    before = op.Path.toGCode()
    op.Active = params["active"]
    cam.check_path(op, "cam.op_active", "", cutting=False)
    if op.Path.toGCode() == before:
        raise ToolError(EXECUTION_ERROR, "cam.op_active: the path of %s did not change" % op.Name)
    return _info(op, job, active=op.Active)


def start_point(params):
    job = _job(params)
    op = cam.operation(job, params["operation"], "params.operation")
    if not hasattr(op, "UseStartPoint"):
        raise invalid("params.operation", "%s has no start point in 26.3" % op.Name)
    point = params.get("point")
    if point is None and not op.UseStartPoint:
        raise invalid("params.point", "%s has no start point to clear; give point [x, y, z]" % op.Name)
    before = op.Path.toGCode()
    op.UseStartPoint = point is not None
    if point is not None:
        op.StartPoint = App.Vector(*point)
    cam.check_path(op, "cam.start_point", "")
    if op.Path.toGCode() == before:
        raise ToolError(EXECUTION_ERROR, "cam.start_point: 26.3 ignores the start point of %s (its path did not "
                        "change)" % op.Name)  # fmt: skip
    return _info(op, job, start_point=[op.StartPoint.x, op.StartPoint.y, op.StartPoint.z] if op.UseStartPoint else None)


_VECTOR = {"type": "array", "items": {"type": "number"}}
_FACES = {"type": "array", "description": "{object, sub} faces of Job models (original or clone) to machine; "
          "default the whole model.", "items": {"type": "object", "additionalProperties": False,
          "required": ["object", "sub"], "properties": {"object": {"type": "string"}, "sub": {"type": "string"}}}}  # fmt: skip
_STEP_OVER = {"type": "number", "minimum": 1, "maximum": 100, "description": "Percent of the tool diameter."}
_SAMPLE = {"type": "number", "description": "Sample interval, mm, > 0."}
_BOUNDARY = {"type": "string", "enum": ["BaseBoundBox", "Stock"], "description": "Area limit; default BaseBoundBox."}
_OP = {"type": "string", "description": "Operation name or label in the Job."}
_OPS = {"type": "array", "items": {"type": "string"}, "description": "Operations (name or label) with cutting moves, "
        "one tool controller and coolant mode."}  # fmt: skip


def _schema(required, properties, tc=True):
    base = {"document": DOCUMENT_PARAM, "job": cam.JOB_PARAM, "label": {"type": "string", "description": "Label."}}
    if tc:
        base["tool_controller"] = cam.TOOL_CONTROLLER_PARAM
    return {"type": "object", "additionalProperties": False, "required": required, "properties": dict(base, **properties)}


_TOOLS = (
    ("cam.surface", surface, (
        "CAM 3D Surface operation (OpenCAMLib drop cutter): finish or rough the 3D surface of the Job model, or of "
        "the given faces, with a scan pattern.", {"cut_pattern": "ZigZag", "step_over": 40, "sample_interval": 0.5},
    ), _schema([], {"faces": _FACES, "step_over": _STEP_OVER, "sample_interval": _SAMPLE, "boundary": _BOUNDARY,
       "cut_pattern": {"type": "string", "enum": ["Circular", "CircularZigZag", "Line", "Offset", "Spiral", "ZigZag"]}})),
    ("cam.waterline", waterline, (
        "CAM 3D Waterline operation: constant-Z contour passes around the walls of the Job model or given faces. "
        "Faces without walls (a flat top alone) give no moves and are an error.", {"algorithm": "OCL Adaptive"},
    ), _schema([], {"faces": _FACES, "sample_interval": _SAMPLE, "boundary": _BOUNDARY,
       "algorithm": {"type": "string", "enum": ["OCL Dropcutter", "OCL Adaptive", "Experimental"]}})),
    ("cam.planar_surface", planar_surface, (
        "CAM 3D PlanarSurface operation: surface scan, waterline or Z-level hybrid strategy over the Job model or "
        "given faces.", {"strategy": "SurfaceScan", "cut_pattern": "ZigZag", "step_over": 30},
    ), _schema([], {"faces": _FACES, "step_over": _STEP_OVER, "sample_interval": _SAMPLE, "boundary": _BOUNDARY,
       "strategy": {"type": "string", "enum": ["SurfaceScan", "Waterline", "ZLevelHybrid"]},
       "cut_pattern": {"type": "string", "enum": ["Line", "ZigZag", "Circular", "CircularZigZag", "Spiral", "Offset"],
                       "description": "Only with strategy SurfaceScan."}})),
    ("cam.rotary_surface", rotary_surface, (
        "CAM RotarySurface (4th axis) operation: always refused, since it needs a Job Machine with a rotary axis "
        "and these tools never set one; use cam.surface.", {"job": "Job"},
    ), _schema([], {})),
    ("cam.custom", custom, (
        "CAM Custom operation: insert G-code lines into the program; every line must parse.",
        {"gcode": ["M8", "G0 X0 Y0 Z15"]},
    ), _schema(["gcode"], {"gcode": {"type": "array", "items": {"type": "string"}, "description": "G-code lines."}})),
    ("cam.comment", comment, (
        "CAM Comment: a (text) note line in the CNC program.", {"text": "clamp the part"},
    ), _schema(["text"], {"text": {"type": "string", "description": "Note, no parentheses."}}, False)),
    ("cam.stop", stop, (
        "CAM Stop: an optional (M1) or mandatory (M0) program stop.", {"mandatory": True},
    ), _schema([], {"mandatory": {"type": "boolean", "description": "M0 when true, else M1."}}, False)),
    ("cam.fixture", fixture, (
        "CAM Fixture: switch the work coordinate system (fixture offset G54..G59.9, G54.1 P<n>) at this point "
        "of the program.", {"fixture": "G55"},
    ), _schema(["fixture"], {"fixture": {"type": "string", "description": "G54..G59, G59.1..G59.9 or G54.1 P<n>."}})),
    ("cam.copy", copy, (
        "CAM Copy: a linked duplicate of an operation's toolpath that follows its changes.", {"operation": "Profile"},
    ), _schema(["operation"], {"operation": _OP}, False)),
    ("cam.simple_copy", simple_copy, (
        "CAM SimpleCopy: a non-parametric Custom operation holding the G-code of one or more operations.",
        {"operations": ["Profile"]},
    ), _schema(["operations"], {"operations": _OPS}, False)),
    ("cam.op_array", op_array, (
        "CAM toolpath Array: repeat operations at offsets (Linear1D, Linear2D grid) or around a centre (Polar); "
        "the bases stay where they are.", {"operations": ["Profile"], "copies": 2, "offset": [60, 0, 0]},
    ), _schema(["operations"], {"operations": _OPS, "type": {"type": "string", "enum": list(_ARRAY_FIELDS)},
       "copies": {"type": "integer", "description": "Linear1D and Polar, >= 1."},
       "copies_x": {"type": "integer", "minimum": 0}, "copies_y": {"type": "integer", "minimum": 0},
       "offset": dict(_VECTOR, description="Linear: [x, y, z] spacing, not zero."),
       "angle": {"type": "number", "description": "Polar total angle, degrees; default 360."},
       "centre": dict(_VECTOR, description="Polar centre; default [0, 0, 0]."),
       "swap_direction": {"type": "boolean"}, "reverse": {"type": "boolean"}}, False)),
    ("cam.op_active", op_active, (
        "CAM operation active toggle: enable or disable an operation's output.", {"operation": "Profile", "active": False},
    ), _schema(["operation", "active"], {"operation": _OP, "active": {"type": "boolean"}}, False)),
    ("cam.start_point", start_point, (
        "CAM operation start point: where the tool starts, or leave point out to clear it. An operation whose "
        "path ignores it is an error.", {"operation": "Profile", "point": [-10, -10, 20]},
    ), _schema(["operation"], {"operation": _OP, "point": dict(_VECTOR, description="[x, y, z].")}, False)),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
