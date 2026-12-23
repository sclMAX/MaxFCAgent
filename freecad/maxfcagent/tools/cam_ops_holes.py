# SPDX-License-Identifier: LGPL-3.0-only
"""CAM hole and engrave operations: cam.drilling, cam.tapping, cam.thread_milling, cam.engrave, cam.vcarve,
cam.deburr and cam.probe (wave 4, T5, odd/tasks/wave4-cam.md). Lengths are mm.

26.3 traps these tools refuse before creating anything (probed headless, odd/tasks/wave4-cam.md T5):
- Every op takes any bit (only Vcarve, ThreadMilling and Probe check, and they leave a 2-command path): a
  drilling G81 with a tap or a probe, a G84 with a drill. Each tool checks the bit's shape first.
- Tapping with a tap whose controller has SpindleSpeed 0 logs an error and leaves no G84 (0 moves).
- Drilling a planar face or a circular edge makes a G81 at the face centre or to the edge's own height (no
  depth); only cylindrical hole walls are taken.
- Engrave cuts at the height of the engraved geometry (depth 0) unless its FinalDepth is lowered: depth is
  required, and it cuts any depth, through the part: depth may not reach below the part's bottom under the
  geometry. Deburr likewise cuts width / tan(half the bit angle) + extra_depth below each edge, through the part
  if that is deeper than the part under it.
- ThreadMilling with a minor diameter below the bit diameter logs an error and still makes a path; a
  zero pitch leaves no moves.
- Vcarve's default FinalDepth is the stock bottom: on a pocket floor it carves through the part (Z -1 on a
  10 mm block). The V-bit stops only where it reaches its full diameter (CuttingEdgeHeight is not read), so
  final_depth is required and may not go below the part's bottom under the faces.
"""

import FreeCAD as App

from .. import fmt, refs
from ..errors import INVALID_PARAMS, ToolError
from . import cam_common as cam
from . import limits
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

# Bit shapes (ToolBit ShapeID) each operation accepts.
_BITS = {
    "cam.drilling": ("drill", "reamer", "endmill", "ballend", "bullnose", "chamfer", "v-bit"),
    "cam.tapping": ("tap",),
    "cam.thread_milling": ("thread-mill",),
    "cam.engrave": ("v-bit", "chamfer", "endmill", "ballend", "taperedballnose"),
    "cam.vcarve": ("v-bit",),
    "cam.deburr": ("chamfer", "v-bit", "endmill"),
    "cam.probe": ("probe",),
}
_ALSO = {"tap": " (taps go to cam.tapping)", "thread-mill": " (thread mills go to cam.thread_milling)",
         "probe": " (probes go to cam.probe)"}  # fmt: skip


def _controller(job, tool, params, spindle=False):
    """The tool controller of the call once its bit fits ``tool`` (and, with ``spindle``, it turns)."""
    path = "params.tool_controller"
    tc = cam.tool_controller(job, params.get("tool_controller"), path)
    bit = tc.Tool
    shape = getattr(bit, "ShapeID", "") if bit is not None else ""
    wanted = _BITS[tool]
    fits = [c.Name for c in job.Tools.Group if c.Tool is not None and getattr(c.Tool, "ShapeID", "") in wanted]
    if shape not in wanted:
        raise ToolError(INVALID_PARAMS, "%s: the bit of %s has shape %s%s; %s needs shape %s: give one of the "
                        "Job's controllers with one (%s) or add one with cam.tool_controller" % (path, tc.Label,
                        shape or "unknown", _ALSO.get(shape, ""), tool, " or ".join(wanted), ", ".join(fits)
                        or "none yet"), {"path": path, "options": fits})  # fmt: skip
    if tool == "cam.tapping" and getattr(bit, "Pitch", 0) <= 0:
        raise invalid(path, "the tap of %s has no pitch; give a tap bit with one" % tc.Label)
    if spindle and tc.SpindleSpeed <= 0:
        raise invalid(path, "%s has spindle speed 0 and 26.3 then writes no G84; set its spindle_speed with "
                      "cam.tool_controller" % tc.Label)  # fmt: skip
    return tc


def _base(job, items, field, kinds, check=None):
    """``[(clone, [subs])]`` from ``[{object, sub}]`` given against the original models."""
    path = "params." + field
    if not items:
        raise invalid(path, "give at least one element")
    base = []
    for index, item in enumerate(items):
        item_path = "%s[%d]" % (path, index)
        clone, sub = cam.clone_element(job, item, item_path, kinds)
        if check is not None:
            check(clone.Shape.getElement(sub), sub, item_path + ".sub")
        for entry in base:
            if entry[0] == clone:
                entry[1].append(sub)
                break
        else:
            base.append((clone, [sub]))
    return base


def _set(op, prop, value):
    """Set ``prop``, dropping the SetupSheet expression that would overwrite it on recompute (PeckDepth)."""
    op.setExpression(prop, None)
    setattr(op, prop, value)


def _hole_wall(element, sub, path):
    if getattr(element, "Surface", None).__class__.__name__ != "Cylinder":
        raise invalid(path, "%s is not a hole wall (a cylindrical face); 26.3 would drill at its centre or to "
                      "its own height: give the hole's cylindrical face" % sub)  # fmt: skip


def _positive(params, *names):
    for name in names:
        if name in params and params[name] <= 0:
            raise invalid("params." + name, "must be > 0, got %s" % params[name])


def _run(params, tool, op_type, hint, configure, spindle=False, base=None):
    """Create ``op_type`` for the call's Job once its controller and ``base(job)`` check out."""
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    elements = base(job) if base is not None else None
    tc = _controller(job, tool, params, spindle)

    def setup(op):
        if elements is not None:
            op.Base = elements
        configure(op)

    op = cam.create_operation(job, op_type, tool, hint, params.get("label"), tc.Name, setup)
    return {"name": op.Name, "label": op.Label, "job": job.Name, "type": op_type, "tool_controller": tc.Name,
            "path": cam.path_info(op)}  # fmt: skip


def _holes(params):
    return lambda job: _base(job, params["holes"], "holes", ("Face", "Edge"), _hole_wall)


def drilling(params):
    _positive(params, "peck_depth", "dwell_time")
    if params.get("chip_break") and "peck_depth" not in params:
        raise invalid("params.chip_break", "needs peck_depth (G73 breaks the chip between pecks)")

    def configure(op):
        op.Strategy = "Drilling"
        if "peck_depth" in params:
            op.PeckEnabled = True
            _set(op, "PeckDepth", params["peck_depth"])
            op.ChipBreakEnabled = bool(params.get("chip_break"))
        if "dwell_time" in params:
            op.DwellEnabled, op.DwellTime = True, params["dwell_time"]
        op.ExtraOffset = params.get("extra_offset", "None")

    return _run(params, "cam.drilling", "Drilling", "Give hole walls of the Job model.", configure, base=_holes(params))


def tapping(params):
    _positive(params, "dwell_time")

    def configure(op):
        if "dwell_time" in params:
            op.DwellEnabled, op.DwellTime = True, params["dwell_time"]
        op.ReturnLevel = params.get("return_level", "G98")

    return _run(params, "cam.tapping", "Tapping", "Give hole walls of the Job model.", configure, True, _holes(params))


def thread_milling(params):
    _positive(params, "pitch", "major_diameter", "minor_diameter")
    if params["minor_diameter"] >= params["major_diameter"]:
        raise invalid("params.minor_diameter", "must be < major_diameter (%s), got %s" % (params["major_diameter"],
                      params["minor_diameter"]))  # fmt: skip
    holes = _holes(params)

    def base(job):
        elements = holes(job)
        tc = _controller(job, "cam.thread_milling", params)
        if params["minor_diameter"] <= tc.Tool.Diameter.Value:
            raise invalid("params.minor_diameter", "%g mm leaves no room for the %g mm bit of %s; 26.3 would still "
                          "cut: give a larger thread or a smaller thread mill" % (params["minor_diameter"],
                          tc.Tool.Diameter.Value, tc.Label))  # fmt: skip
        depth = sum(clone.Shape.getElement(sub).BoundBox.ZLength for clone, subs in elements for sub in subs)
        limits.within("params.pitch", limits.ratio(depth, params["pitch"]) * params.get("passes", 1), limits.CAM_TURNS,
                      "turns (all the holes and passes)", "give a larger pitch or fewer passes or holes")  # fmt: skip
        return elements

    def configure(op):
        op.ThreadType = "CustomInternal"
        op.MajorDiameter, op.MinorDiameter = params["major_diameter"], params["minor_diameter"]
        op.Pitch, op.TPI, op.Passes = params["pitch"], 0, params.get("passes", 1)
        op.ThreadOrientation = params.get("orientation", "RightHand")
        op.Direction = params.get("direction", "Climb")

    return _run(params, "cam.thread_milling", "ThreadMilling", "Give hole walls of the Job model.", configure,
                base=base)  # fmt: skip


def engrave(params):
    _positive(params, "depth")
    if "depth" not in params:
        raise invalid("params.depth", "is required: 26.3 engraves at the height of the edges (no cut) otherwise")
    depth = params["depth"]

    def base(job):
        elements = _base(job, params["edges"], "edges", ("Edge", "Face"))
        # 26.3 cuts every wire down to one Z: OpFinalDepth (the highest of the elements) minus depth.
        top = max(c.Shape.getElement(s).BoundBox.ZMax for c, subs in elements for s in subs)
        bottom, clone, sub = _highest_bottom(elements)
        if top - depth < bottom - 1e-6:
            raise invalid("params.depth", "%g mm below Z %g reaches Z %g, below Z %g, the bottom of %s under %s: the "
                          "engraving would cut through the part; give depth <= %g" % (depth, fmt.num(top),
                          fmt.num(top - depth), fmt.num(bottom), cam.original(job, clone).Name, sub,
                          fmt.num(top - bottom)))  # fmt: skip
        return elements

    def configure(op):
        op.setExpression("FinalDepth", "OpFinalDepth - %r mm" % depth)

    return _run(params, "cam.engrave", "Engrave", "Give edges or faces whose outline to engrave.", configure,
                base=base)  # fmt: skip


def _bottom_under(clone, element):
    """Lowest Z of ``clone``'s solid under ``element`` (a face or an edge swept down through the model; an edge on
    a wall sweeps along that wall)."""
    drop = clone.Shape.BoundBox.ZMin - element.BoundBox.ZMax - 1
    under = clone.Shape.common(element.extrude(App.Vector(0, 0, drop)))
    return under.BoundBox.ZMin if under.Solids or under.Faces else element.BoundBox.ZMin


def _highest_bottom(elements):
    """``(bottom, clone, sub)``: of the elements ``[(clone, [subs])]``, the one with the highest part bottom under it."""
    return max(((_bottom_under(c, c.Shape.getElement(s)), c, s) for c, subs in elements for s in subs),
               key=lambda found: found[0])  # fmt: skip


def vcarve(params):
    path = "params.final_depth"
    if "final_depth" not in params:
        raise invalid(path, "is required: 26.3 otherwise carves down to the stock bottom, through the part; give "
                      "the lowest Z of the carve, at or above the part's bottom under the faces")  # fmt: skip
    final = params["final_depth"]

    def base(job):
        elements = _base(job, params["faces"], "faces", ("Face",))
        bottom, clone, sub = _highest_bottom(elements)
        if final < bottom - 1e-6:
            raise invalid(path, "%g is below Z %g, the bottom of %s under %s: the carve would cut through the part; "
                          "give final_depth >= %g" % (final, fmt.num(bottom), cam.original(job, clone).Name, sub,
                          fmt.num(bottom)))  # fmt: skip
        return elements

    def configure(op):
        _set(op, "FinalDepth", final)
        op.FinishingPass = bool(params.get("finishing_pass"))

    return _run(params, "cam.vcarve", "Vcarve", "Give planar faces facing the tool (+Z) to carve.", configure,
                base=base)  # fmt: skip


def deburr(params):
    _positive(params, "width")
    if params.get("extra_depth", 0) < 0:
        raise invalid("params.extra_depth", "must be >= 0, got %s" % params["extra_depth"])
    width, extra = params.get("width", 1), params.get("extra_depth", 0.5)

    def base(job):
        elements = _base(job, params["edges"], "edges", ("Edge", "Face"))
        bit = _controller(job, "cam.deburr", params).Tool
        depth_of = cam.cam_module("Path.Op.Deburr").toolDepthAndOffset  # 26.3's depth below each edge
        depth = depth_of(width, extra, bit, False)[0]
        for clone, subs in elements:
            for sub in subs:
                element = clone.Shape.getElement(sub)
                top, bottom = element.BoundBox.ZMax, _bottom_under(clone, element)
                if top - depth < bottom - 1e-6:
                    path = "params.width" if top - depth_of(width, 0, bit, False)[0] < bottom - 1e-6 else "params.extra_depth"
                    raise invalid(path, "width %g and extra_depth %g take %s %g mm below Z %g, to Z %g, below Z %g, "
                                  "the bottom of %s under %s: the deburr would cut through the part; give a smaller "
                                  "width or extra_depth (at most %g mm deep)" % (width, extra, bit.Label,
                                  fmt.num(depth), fmt.num(top), fmt.num(top - depth), fmt.num(bottom),
                                  cam.original(job, clone).Name, sub, fmt.num(top - bottom)))  # fmt: skip
        return elements

    def configure(op):
        op.Width = width
        op.ExtraDepth = extra
        op.Direction = params.get("direction", "CW")

    return _run(params, "cam.deburr", "Deburr", "Give edges or faces of the Job model to chamfer.", configure,
                base=base)  # fmt: skip


def probe(params):
    limits.within("params.point_count_x", params["point_count_x"] * params["point_count_y"], limits.GRID_CELLS,
                  "probe points", "give fewer points")  # fmt: skip

    def configure(op):
        op.PointCountX, op.PointCountY = params["point_count_x"], params["point_count_y"]
        op.Xoffset, op.Yoffset = params.get("x_offset", 0), params.get("y_offset", 0)

    return _run(params, "cam.probe", "Probe", "Give point counts of at least 1.", configure)


_REF = {"type": "object", "additionalProperties": False, "required": ["object", "sub"],
        "properties": {"object": {"type": "string", "description": "A Job model (original or clone)."},
                       "sub": {"type": "string", "description": 'Element name such as "Face7" or "Edge10".'}}}  # fmt: skip


def _refs(what):
    return {"type": "array", "items": _REF, "description": what}


_HOLES = _refs("Hole walls: cylindrical faces of the Job's models, one per hole ({object, sub}).")
_DWELL = {"type": "number", "description": "Seconds to pause at the bottom of each hole, > 0."}


def _schema(required, properties):
    base = {"document": DOCUMENT_PARAM, "job": cam.JOB_PARAM, "tool_controller": cam.TOOL_CONTROLLER_PARAM,
            "label": {"type": "string", "description": "Operation label."}}  # fmt: skip
    return {"type": "object", "additionalProperties": False, "required": required, "properties": dict(base, **properties)}


def _bits(tool):
    return " Bit: %s." % ", ".join(_BITS[tool])


_TOOLS = (
    ("cam.drilling", drilling, (
        "CAM drilling operation (CAM_Drilling): canned cycles G81, G83 with peck_depth, G73 with chip_break, "
        "G82 with dwell_time, at each hole down to its bottom. Nothing is sent to a machine." + _bits("cam.drilling"),
        {"holes": [{"object": "Part", "sub": "Face7"}], "tool_controller": "TC__5mm_Drill", "peck_depth": 2},
    ), _schema(["holes"], {
        "holes": _HOLES,
        "peck_depth": {"type": "number", "description": "mm per peck, > 0; turns pecking (G83) on."},
        "chip_break": {"type": "boolean", "description": "With peck_depth: short retracts (G73) instead of full."},
        "dwell_time": _DWELL,
        "extra_offset": {"type": "string", "enum": ["None", "Tool Tip", "2x Tool Tip"],
                         "description": "Extra depth to clear the bit's tip cone; default None."},
    })),
    ("cam.tapping", tapping, (
        "CAM tapping operation (CAM_Tapping): G84 tap cycle at each hole, feed from the tap's pitch and the tool "
        "controller's spindle speed, which must be set." + _bits("cam.tapping"),
        {"holes": [{"object": "Part", "sub": "Face7"}], "tool_controller": "TC__M8x1_25_Tap", "return_level": "G98"},
    ), _schema(["holes"], {
        "holes": _HOLES,
        "dwell_time": _DWELL,
        "return_level": {"type": "string", "enum": ["G98", "G99"], "description": "Retract to the initial "
                         "height (G98, default) or the R plane (G99)."},
    })),
    ("cam.thread_milling", thread_milling, (
        "CAM thread milling operation (CAM_ThreadMilling): helical internal thread in each hole from major and "
        "minor diameter and pitch, in passes." + _bits("cam.thread_milling"),
        {"holes": [{"object": "Part", "sub": "Face7"}], "tool_controller": "TC__5mm_thread_cutter",
         "major_diameter": 12, "minor_diameter": 10.2, "pitch": 1.5},
    ), _schema(["holes", "major_diameter", "minor_diameter", "pitch"], {
        "holes": _HOLES,
        "major_diameter": {"type": "number", "description": "Thread major diameter, mm."},
        "minor_diameter": {"type": "number", "description": "Thread minor diameter, mm, < major and > bit diameter."},
        "pitch": {"type": "number", "description": "mm per turn, > 0."},
        "passes": {"type": "integer", "minimum": 1, "description": "Radial passes; default 1."},
        "orientation": {"type": "string", "enum": ["RightHand", "LeftHand"], "description": "Default RightHand."},
        "direction": {"type": "string", "enum": ["Climb", "Conventional"], "description": "Default Climb."},
    })),
    ("cam.engrave", engrave, (
        "CAM engrave operation (CAM_Engrave): follow edges, or the outline of faces, at depth below them; depth "
        "may not reach below the part's bottom under them." + _bits("cam.engrave"),
        {"edges": [{"object": "Part", "sub": "Edge10"}], "depth": 0.5, "tool_controller": "TC__60degree_Vbit"},
    ), _schema(["edges"], {
        "edges": _refs("Edges or faces (their outline) of the Job's models ({object, sub})."),
        "depth": {"type": "number", "description": "mm below the highest engraved edge, > 0; required; not below "
                  "the part's bottom under the edges."},
    })),
    ("cam.vcarve", vcarve, (
        "CAM V-carve operation (CAM_Vcarve): carve faces along their medial axis, the V-bit going deeper where "
        "the face is wider (the bit stops where it reaches its full diameter), down to final_depth at most. "
        "final_depth is required (26.3's default, the stock bottom, cuts through the part) and may not be below "
        "the part's bottom under the faces." + _bits("cam.vcarve"),
        {"faces": [{"object": "Part", "sub": "Face12"}], "tool_controller": "TC__60degree_Vbit", "final_depth": 4},
    ), _schema(["faces"], {
        "faces": _refs("Planar faces of the Job's models ({object, sub})."),
        "final_depth": {"type": "number", "description": "Lowest Z of the carve, mm; required, >= the part's "
                        "bottom under the faces."},
        "finishing_pass": {"type": "boolean", "description": "Add a finishing pass; default false."},
    })),
    ("cam.deburr", deburr, (
        "CAM deburr operation (CAM_Deburr): chamfer edges, or the edges of faces, width wide; the cut (width / "
        "tan(half the bit angle) + extra_depth below each edge) may not reach below the part's bottom under it."
        + _bits("cam.deburr"),
        {"edges": [{"object": "Part", "sub": "Face3"}], "tool_controller": "TC__45degree_chamfer", "width": 1},
    ), _schema(["edges"], {
        "edges": _refs("Edges or faces of the Job's models ({object, sub})."),
        "width": {"type": "number", "description": "Chamfer width, mm, > 0; default 1."},
        "extra_depth": {"type": "number", "description": "Extra depth of the bit, mm, >= 0; default 0.5."},
        "direction": {"type": "string", "enum": ["CW", "CCW"], "description": "Default CW."},
    })),
    ("cam.probe", probe, (
        "CAM probe operation (CAM_Probe): a grid of G38.2 probing points over the stock, point_count_x by "
        "point_count_y; the post processor writes the probe file." + _bits("cam.probe"),
        {"tool_controller": "TC__probe", "point_count_x": 4, "point_count_y": 3},
    ), _schema(["point_count_x", "point_count_y"], {
        "point_count_x": {"type": "integer", "minimum": 1, "description": "Points along X."},
        "point_count_y": {"type": "integer", "minimum": 1, "description": "Points along Y."},
        "x_offset": {"type": "number", "minimum": 0, "description": "X offset between spindle and probe, mm."},
        "y_offset": {"type": "number", "minimum": 0, "description": "Y offset between spindle and probe, mm."},
    })),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
