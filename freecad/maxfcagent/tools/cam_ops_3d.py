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
- Custom drops a line it can not parse with only a warning, and re-reads its G-code file on every recompute;
  Array gives an empty path for bases with different tool controllers or any coolant, stacks copies on one spot
  for a zero offset or angle or for coincident Points vertices, and drops a Points repeat on its origin;
  PlanarSurface ignores its start point. All are refused.
"""

import math
import os

import FreeCAD as App
import Path

from .. import refs
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import cam_common as cam
from . import limits
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .part_compound import outside_containers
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
    if "sample_interval" in params:
        box = job.Stock.Shape.BoundBox
        samples = limits.ratio(max(box.XLength, box.YLength), params["sample_interval"])
        if op_type == "Waterline" or params.get("strategy") == "Waterline":
            limits.within("params.sample_interval", samples, limits.WATERLINE_SAMPLES, "samples along the stock",
                          "give a larger sample_interval")  # fmt: skip
        else:
            bit = cam.tool_controller(job, params.get("tool_controller"), "params.tool_controller").Tool
            line = bit.Diameter.Value * params.get("step_over", 100) / 100
            limits.within("params.sample_interval", samples * limits.ratio(min(box.XLength, box.YLength), line),
                          limits.SURFACE_POINTS, "samples", "give a larger sample_interval or step_over")  # fmt: skip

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


def _gcode_lines(lines, path, in_file=False):
    """``lines`` stripped; each must parse. Errors name ``path[index]`` and echo the line, or for a file ``path``
    and the line number only, with a fixed reason: neither the file's content nor the parser's message is echoed."""
    if not lines:
        raise invalid(path, "give at least one G-code line")
    for index, line in enumerate(lines):
        if in_file and not line.strip():  # 26.3 processLines does not skip it: Path.Command("") is an empty command
            raise invalid(path, "line %d is blank; give a file without blank lines" % (index + 1))
        try:
            if not line.strip():
                raise ValueError("empty line")
            Path.Command(line.strip(), {})
        except ValueError as exc:
            if in_file:
                raise invalid(path, "line %d does not parse as G-code; 26.3 would drop it silently"
                              % (index + 1)) from exc  # fmt: skip
            raise invalid("%s[%d]" % (path, index), "%r is not a G-code line 26.3 can parse (%s); 26.3 would drop "
                          "it silently" % (line, exc)) from exc  # fmt: skip
    return [line.strip() for line in lines]


# the text files 26.3's Custom file dialog (Path/Op/Gui/Custom.py) offers
_GCODE_EXTENSIONS = (".cnc", ".g", ".gc", ".gco", ".gcode", ".nc", ".ncc", ".ngc", ".tap", ".txt")
_GCODE_FILE_MAX = 16 * 1024 * 1024  # bytes; 16 MiB


def _gcode_file(path):
    """The lines of ``path``, read as 26.3 reads them."""
    field = "params.gcode_file"
    cam.input_file(path, field, "a G-code file", _GCODE_EXTENSIONS)
    try:
        size = os.path.getsize(path)
        if size > _GCODE_FILE_MAX:
            raise invalid(field, "%r is %d bytes; a G-code file is at most 16 MiB (%d bytes)"
                          % (path, size, _GCODE_FILE_MAX))  # fmt: skip
        with open(path) as fd:  # as Path/Op/Custom.py opExecute does
            lines = fd.readlines()
    except OSError as exc:
        raise invalid(field, "can not read %r: %s" % (path, exc.strerror)) from exc
    except UnicodeDecodeError as exc:
        raise invalid(field, "can not read %r: byte %d is not %s text" % (path, exc.start, exc.encoding)) from exc
    return _gcode_lines(lines, field, in_file=True)


def _custom(params, tool, lines, cutting=False, coolant=None, gcode_file=None):
    """A Custom op with ``lines`` (read from ``gcode_file`` when given); every line must reach its path (26.3
    drops failing ones with a warning)."""
    job = _job(params)

    def configure(op):
        if gcode_file:
            op.Source = "File"
            op.GcodeFile = gcode_file
        else:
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
    if ("gcode" in params) == ("gcode_file" in params):
        raise invalid("params.gcode_file" if "gcode" in params else "params.gcode",
                      "give exactly one of gcode (inline lines) or gcode_file (absolute path)")  # fmt: skip
    if "gcode_file" in params:
        op, job = _custom(params, "cam.custom", _gcode_file(params["gcode_file"]), gcode_file=params["gcode_file"])
        return _info(op, job)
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
                 "Polar": ("copies", "angle", "centre"), "Points": ("points", "origin", "sorting")}  # fmt: skip
_ARRAY_PROPS = {"copies": "Copies", "copies_x": "CopiesX", "copies_y": "CopiesY",
                "swap_direction": "SwapDirection", "reverse": "ReverseDirection"}  # fmt: skip


def _vertex_source(doc, ref, path):
    """``ref``'s object, outside any container (26.3 reads its Shape as global), with vertices."""
    obj = outside_containers(refs.find_object(doc, ref, path), path)
    if not getattr(getattr(obj, "Shape", None), "Vertexes", None):
        raise invalid(path, "%s has no vertices; give an object whose vertices mark the repeats" % obj.Name)
    return obj


def _vertex_point(obj, sub):
    return obj.Shape.getElement(sub).Vertexes[0].Point  # as 26.3 getPointsArray reads a vertex sub


_CELL = 1e-12  # far above the tolerance of 26.3's Vector == (about 2e-16), so equal points share or touch a cell


def _cell(point):
    return tuple(math.floor(c / _CELL) for c in point)


def _points(doc, params):
    """``(PointsSource, PointsOrigin)``: every source repeat is a vertex sub (26.3 makes a source without subs
    that has edges one rotated repeat). A vertex on the origin (26.3 drops its repeat) or on the point of an
    earlier vertex (both repeats cut one spot) is refused; both use 26.3's own Vector comparison."""
    source = params["points"]
    obj = _vertex_source(doc, source["object"], "params.points.object")
    if "vertices" in source:
        if not source["vertices"]:
            raise invalid("params.points.vertices", "give at least one vertex, or leave vertices out for all")
        paths = ["params.points.vertices[%d]" % index for index in range(len(source["vertices"]))]
        subs = [refs.subelement(obj, sub, path, ("Vertex",)) for sub, path in zip(source["vertices"], paths)]
    else:
        subs = ["Vertex%d" % i for i in range(1, len(obj.Shape.Vertexes) + 1)]
        paths = ["params.points.object"] * len(subs)
    origin, at = None, App.Vector()  # 26.3's origin when PointsOrigin is empty
    if "origin" in params:
        origin = _vertex_source(doc, params["origin"]["object"], "params.origin.object")
        vertex = refs.subelement(origin, params["origin"]["vertex"], "params.origin.vertex", ("Vertex",))
        origin, at = (origin, [vertex]), _vertex_point(origin, vertex)
    # Vertexes[k - 1] is getElement("Vertexk"), read once: getElement costs O(vertices) per call in 26.3.
    vertexes = obj.Shape.Vertexes
    seen = {}  # cell: [(sub, point)], so each point is compared only with the points in its 27 neighbour cells
    for sub, path in zip(subs, paths):
        point = vertexes[int(sub[len("Vertex") :]) - 1].Point
        if point - at == App.Vector():
            raise invalid(path, "%s of %s at %s is on the origin %s; 26.3 drops a repeat on the origin, so give "
                          "only vertices away from it" % (sub, obj.Name, _xyz(point), _xyz(at)))  # fmt: skip
        x, y, z = _cell(point)
        near = (seen.get((x + i, y + j, z + k), ()) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1))
        for other, where in (entry for cell in near for entry in cell):
            if point == where:
                raise invalid(path, "%s of %s is at the same point as %s, %s; both repeats would cut the same "
                              "place" % (sub, obj.Name, other, _xyz(point)))  # fmt: skip
        seen.setdefault((x, y, z), []).append((sub, point))
    return [(obj, tuple(subs))], origin


def _xyz(point):
    return "[%g, %g, %g]" % tuple(point)


def op_array(params):
    kind = params.get("type", "Linear1D")
    allowed = _ARRAY_FIELDS[kind]
    for field in sorted(set(f for fields in _ARRAY_FIELDS.values() for f in fields)):
        if field in params and field not in allowed:
            raise invalid("params." + field, "is not used by a %s array (its fields: %s)" % (kind, ", ".join(allowed)))
    if kind == "Points" and "points" not in params:
        raise invalid("params.points", "a Points array needs points: {object, vertices}, one repeat per vertex")
    if kind not in ("Linear2D", "Points") and params.get("copies", 0) < 1:
        raise invalid("params.copies", "must be >= 1, got %s" % params.get("copies"))
    if kind == "Linear2D" and params.get("copies_x", 0) + params.get("copies_y", 0) < 1:
        raise invalid("params.copies_x", "give copies_x or copies_y >= 1")
    if kind not in ("Polar", "Points") and not any(params.get("offset", [0, 0, 0])):
        raise invalid("params.offset", "must not be [0, 0, 0]: every copy would cut the same place")
    if kind == "Polar" and not params.get("angle", 360):
        raise invalid("params.angle", "must not be 0: every copy would cut the same place")
    if kind != "Points":
        copies = params["copies"] if kind != "Linear2D" else (params.get("copies_x", 0) + 1) * (
            params.get("copies_y", 0) + 1)  # fmt: skip
        limits.within("params.copies" if kind != "Linear2D" else "params.copies_x", copies, limits.COPIES, "copies",
                      "give fewer copies, or make another array")  # fmt: skip
    job = _job(params)
    ops = _same_tool(job, params["operations"], "params.operations")
    points = _points(job.Document, params) if kind == "Points" else None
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
    elif kind == "Points":
        obj.PointsSource, origin = points
        if origin is not None:
            obj.PointsOrigin = origin
        obj.PointsSorting = params.get("sorting", "Automatic")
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
        "CAM Custom operation: insert G-code lines into the program, given inline (gcode) or read from a file "
        "(gcode_file, re-read by 26.3 on every recompute); exactly one of the two; every line must parse.",
        {"gcode": ["M8", "G0 X0 Y0 Z15"]},
    ), _schema([], {"gcode": {"type": "array", "items": {"type": "string"}, "description": "G-code lines."},
       "gcode_file": {"type": "string", "description": "Absolute path of an existing %s file (also after "
                      "following symlinks), at most 16 MiB; every line must parse (no blank lines). These checks "
                      "apply when the op is made; 26.3 re-reads the file on every recompute without them."
                      % "/".join(_GCODE_EXTENSIONS)}})),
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
        "CAM toolpath Array: repeat operations at offsets (Linear1D, Linear2D grid), around a centre (Polar) or "
        "at the vertices of an object (Points, one repeat per vertex, offset from origin); the bases stay where "
        "they are.", {"operations": ["Profile"], "copies": 2, "offset": [60, 0, 0]},
    ), _schema(["operations"], {"operations": _OPS, "type": {"type": "string", "enum": list(_ARRAY_FIELDS)},
       "copies": {"type": "integer", "description": "Linear1D and Polar, >= 1."},
       "copies_x": {"type": "integer", "minimum": 0}, "copies_y": {"type": "integer", "minimum": 0},
       "offset": dict(_VECTOR, description="Linear: [x, y, z] spacing, not zero."),
       "angle": {"type": "number", "description": "Polar total angle, degrees; default 360."},
       "centre": dict(_VECTOR, description="Polar centre; default [0, 0, 0]."),
       "swap_direction": {"type": "boolean"}, "reverse": {"type": "boolean"},
       "points": {"type": "object", "additionalProperties": False, "required": ["object"], "description": "Points: "
                  "an object outside any Body or App::Part; one repeat per vertex (all, or the given ones).",
                  "properties": {"object": {"type": "string"},
                                 "vertices": {"type": "array", "items": {"type": "string"},
                                              "description": "Vertex subs, e.g. Vertex1."}}},
       "origin": {"type": "object", "additionalProperties": False, "required": ["object", "vertex"],
                  "description": "Points: the vertex the repeats are offset from; default [0, 0, 0].",
                  "properties": {"object": {"type": "string"}, "vertex": {"type": "string"}}},
       "sorting": {"type": "string", "enum": ["Automatic", "Manual"], "description": "Points repeat order: "
                   "Automatic (shortest travel, default) or Manual (vertex order)."}}, False)),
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
