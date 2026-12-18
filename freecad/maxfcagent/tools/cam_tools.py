# SPDX-License-Identifier: LGPL-3.0-only
"""CAM tool bits and tool controllers: cam.toolbit, cam.tool_controller and cam.library_list (wave 4, T3,
odd/tasks/wave4-cam.md). Bits come only from the bundled ``Mod/CAM/Tools`` (a ``.fctb`` bit or a shape id);
no ``.fctb``/``.fctl`` file is ever written. Feeds are mm/min, lengths mm, angles degrees.

26.3 traps this module turns into errors (probed headless):
- ``ToolBit.from_dict`` adds an unknown parameter as a new, unused property, clamps a negative length to 0,
  accepts a 0 degree angle, and turns an unknown shape id into an "Unknown custom shape".
- ``ToolNumber`` silently clamps to 0..10000; a negative ``SpindleSpeed`` makes the controller Invalid.
- The controller's own path (``M6`` and ``M3``/``M4``) takes the direction from the bit's
  ``SpindleDirection``, not from its ``SpindleDir`` (Helix and the post's tool-change substitution read
  ``SpindleDir``); a bit set to ``None`` with a speed gives ``M4``; a speed of 0 drops the spindle command;
  a probe never gets one. So spindle_dir is written to both and must agree with every controller of the bit.
"""

import json

import FreeCAD as App

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, ToolError, closest
from . import cam_common as cam
from .cam_common import invalid
from .cam_job import _tc_info
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_KINDS = {"App::PropertyLength": "length", "App::PropertyAngle": "angle", "App::PropertyInteger": "integer"}
_POSITIVE = ("Diameter", "Length")  # lengths that must be > 0; other lengths may be 0
_MAX_TOOL_NUMBER = 10000


def _kinds(shape_class):
    return {name: _KINDS.get(spec[1], spec[1]) for name, spec in shape_class.schema().items()}


def _shape_class(shape_id, shape_type=None):
    return cam.cam_module("Path.Tool.shape").ToolBitShape.get_shape_class_from_id(shape_id, shape_type)


def _bundled_shapes():
    return sorted(p.stem for p in (cam.bundled_assets_dir() / "Shape").glob("*.fcstd"))


def _toolbit_class():
    return cam.cam_module("Path.Tool.toolbit").ToolBit


def _check_parameters(values, kinds):
    for name, value in values.items():
        path = "params.parameters." + name
        if name not in kinds:
            raise invalid(path, "is not a parameter of this shape; its parameters: %s" % ", ".join(sorted(kinds)))
        kind = kinds[name]
        if kind == "integer" and (value != int(value) or value < 1):
            raise invalid(path, "must be a whole number >= 1, got %s" % value)
        if kind == "angle" and not 0 < value < 180:
            raise invalid(path, "must be > 0 and < 180 degrees, got %s" % value)
        if kind == "length" and (value <= 0 if name in _POSITIVE else value < 0):
            raise invalid(path, "must be %s mm, got %s" % ("> 0" if name in _POSITIVE else ">= 0", value))


def _parameter_value(obj, name):
    value = getattr(obj, name)
    return fmt.num(value.Value) if hasattr(value, "Value") else value


def _users(bit):
    return [o for o in bit.InList if hasattr(o, "ToolNumber") and getattr(o, "Tool", None) == bit]


def toolbit_info(bit):
    proxy = bit.Proxy
    kinds = _kinds(type(proxy._tool_bit_shape))
    return {"name": bit.Name, "label": bit.Label, "shape": bit.ShapeID, "shape_type": bit.ShapeType,
            "parameters": {n: _parameter_value(bit, n) for n in sorted(kinds) if hasattr(bit, n)},
            "spindle_direction": bit.SpindleDirection, "rotates": proxy.can_rotate(),
            "bbox": fmt.bbox(bit.Shape), "used_by": [o.Name for o in _users(bit)]}  # fmt: skip


def toolbit(params):
    doc = refs.find_document(params.get("document"))
    if ("bit" in params) == ("shape" in params):
        raise invalid("params.shape" if "bit" in params else "params.bit", "give either bit (a bundled .fctb bit) or "
                      "shape (a bundled shape id), not both; cam.library_list lists them")  # fmt: skip
    if "bit" in params:
        tool = cam.load_bundled_bit(params["bit"], "params.bit")
    else:
        shape = params["shape"][:-6] if params["shape"].lower().endswith(".fcstd") else params["shape"]
        shapes = _bundled_shapes()
        if shape not in shapes:
            near = closest(shape, shapes)
            raise ToolError(BAD_REFERENCE, "params.shape: no bundled shape %r%s; options: %s (cam.library_list "
                            "gives their parameters)" % (shape, "; closest: %s" % ", ".join(near) if near else "",
                            ", ".join(shapes)), {"path": "params.shape", "options": shapes})  # fmt: skip
        tool = cam.bundled_toolbit({"shape": shape + ".fcstd"})
    values = params.get("parameters", {})
    _check_parameters(values, _kinds(type(tool._tool_bit_shape)))
    with cam.active(doc):
        bit = tool.attach_to_doc(doc=doc, label=params.get("label"))
    for name, value in values.items():
        setattr(bit, name, value)
    doc.recompute()
    if "Invalid" in bit.State or bit.Shape.isNull() or not bit.Shape.isValid():
        raise ToolError(EXECUTION_ERROR, "cam.toolbit: %s has no valid shape (%s); check the parameters %s"
                        % (bit.Name, bit.getStatusString(), json.dumps(values)))  # fmt: skip
    for name, value in values.items():
        if abs(_parameter_value(bit, name) - value) > 1e-6:
            raise ToolError(EXECUTION_ERROR, "cam.toolbit: %s reads back as %s, not %s" % (name, getattr(bit, name),
                            value))  # fmt: skip
    return toolbit_info(bit)


def _find_bit(doc, ref):
    obj = refs.find_object(doc, ref, "params.toolbit", what="tool bit")
    if not isinstance(getattr(obj, "Proxy", None), _toolbit_class()):
        raise invalid("params.toolbit", "%s is not a CAM tool bit; cam.toolbit makes one" % obj.Name)
    return obj


def _spindle(bit, speed, direction, tc, path_speed="params.spindle_speed"):
    """Refuse a spindle state 26.3 would not emit as given (see the module doc)."""
    if not bit.Proxy.can_rotate():
        if speed or direction != "None":
            raise invalid(path_speed if speed else "params.spindle_dir", "%s is a %s: 26.3 never turns the spindle "
                          "on for it; leave spindle_speed and spindle_dir out" % (bit.Label, bit.ShapeType.lower()))  # fmt: skip
        return
    if direction == "None" and speed:
        raise invalid("params.spindle_dir", "None with a spindle speed makes 26.3 emit M4 (reverse); give Forward or "
                      "Reverse, or leave the spindle off with spindle_speed 0")  # fmt: skip
    if direction != "None" and not speed:
        raise invalid(path_speed, "the spindle would stay off (26.3 drops %s with speed 0); give spindle_speed > 0 "
                      "rpm, or spindle_dir None for a tool that does not turn" % direction)  # fmt: skip
    for other in _users(bit):
        if other != tc and other.SpindleDir != direction:
            raise invalid("params.spindle_dir", "%s is shared with %s, which turns %s; 26.3 reads the direction from "
                          "the bit, so use another bit (cam.toolbit)" % (bit.Name, other.Name, other.SpindleDir))  # fmt: skip


def _check_tool_number(job, number, bit, tc):
    if not 1 <= number <= _MAX_TOOL_NUMBER:
        raise invalid("params.tool_number", "must be 1..%d, got %s" % (_MAX_TOOL_NUMBER, number))
    for other in job.Tools.Group:
        if other != tc and other.ToolNumber == number and other.Tool != bit:
            raise invalid("params.tool_number", "T%d is already %s with another bit (%s); give a free number"
                          % (number, other.Name, other.Tool.Label))  # fmt: skip


_FIELDS = ("toolbit", "tool_number", "horiz_feed", "vert_feed", "spindle_speed", "spindle_dir", "label")


def _current(tc):
    return {"toolbit": tc.Tool, "tool_number": tc.ToolNumber, "horiz_feed": tc.HorizFeed.getValueAs("mm/min").Value,
            "vert_feed": tc.VertFeed.getValueAs("mm/min").Value, "spindle_speed": tc.SpindleSpeed,
            "spindle_dir": tc.SpindleDir, "label": tc.Label}  # fmt: skip


def tool_controller(params):
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    given = {f: params[f] for f in _FIELDS if f in params}
    if "toolbit" in given:
        given["toolbit"] = _find_bit(doc, given["toolbit"])
    tc = None
    if "controller" in params:
        tc = cam.tool_controller(job, params["controller"], "params.controller")
        if not given:
            raise invalid("params", "give at least one setting to change (%s)" % ", ".join(_FIELDS))
        old = _current(tc)
        if all(old[f] == v or f.endswith("feed") and abs(old[f] - v) < 1e-6 for f, v in given.items()):
            raise invalid("params", "nothing would change: %s already set" % ", ".join("%s is %s" % (f, params[f])
                          for f in given))  # fmt: skip
        state = dict(old, **given)
    else:
        if "toolbit" not in given:
            raise invalid("params.toolbit", "give toolbit to create a tool controller, or controller to edit one")
        for field in ("tool_number", "horiz_feed", "vert_feed"):
            if field not in given:
                raise invalid("params." + field, "is needed to create a tool controller")
        rotates = given["toolbit"].Proxy.can_rotate()
        state = dict({"spindle_speed": 0, "spindle_dir": "Forward" if rotates else "None",
                      "label": "TC: " + given["toolbit"].Label}, **given)  # fmt: skip
    for field in ("horiz_feed", "vert_feed"):
        if state[field] <= 0:
            raise invalid("params." + field, "must be > 0 mm/min, got %s" % state[field])
    _check_tool_number(job, state["tool_number"], state["toolbit"], tc)
    _spindle(state["toolbit"], state["spindle_speed"], state["spindle_dir"], tc)
    if tc is None:
        with cam.active(doc):
            tc = cam.cam_module("Path.Tool.Controller").Create(state["label"], tool=state["toolbit"],
                                                                toolNumber=state["tool_number"])  # fmt: skip
        job.Proxy.addToolController(tc)
    tc.Label, tc.Tool, tc.ToolNumber = state["label"], state["toolbit"], state["tool_number"]
    tc.HorizFeed, tc.VertFeed = "%r mm/min" % state["horiz_feed"], "%r mm/min" % state["vert_feed"]
    tc.SpindleSpeed, tc.SpindleDir = state["spindle_speed"], state["spindle_dir"]
    if state["toolbit"].Proxy.can_rotate():
        state["toolbit"].SpindleDirection = state["spindle_dir"]
    return _checked(job, tc, state)


def _checked(job, tc, state):
    job.Document.recompute()
    users = [o for o in tc.InList if getattr(o, "ToolController", None) == tc]
    broken = [o.Name for o in [tc] + users if "Invalid" in o.State or "Error" in o.State]
    if broken:
        raise ToolError(EXECUTION_ERROR, "cam.tool_controller: %s failed to recompute: %s" % (", ".join(broken),
                        tc.getStatusString()))  # fmt: skip
    commands = [(c.Name, c.Parameters) for c in tc.Path.Commands if not c.Name.startswith("(")]
    expected = [("M6", {"T": state["tool_number"]})]
    if state["spindle_speed"]:
        expected.append(("M3" if state["spindle_dir"] == "Forward" else "M4", {"S": state["spindle_speed"]}))
    if commands != expected:
        raise ToolError(EXECUTION_ERROR, "cam.tool_controller: %s emits %s, expected %s" % (tc.Name, commands, expected))
    return dict(_tc_info(tc), job=job.Name, gcode=[c.toGCode() for c in tc.Path.Commands],
                used_by=[o.Name for o in users])  # fmt: skip


def _bundled_number(value, kind):
    if isinstance(value, str):
        value = App.Units.Quantity(value).Value
    return int(value) if kind == "integer" else fmt.num(value)


def library_list(params):
    folder = cam.bundled_assets_dir()
    libraries = []
    numbers = {}
    for path in sorted((folder / "Library").glob("*.fctl")):
        with open(path, encoding="utf-8") as handle:
            tools = [{"number": t["nr"], "bit": t["path"][:-5]} for t in json.load(handle)["tools"]]
        libraries.append({"name": path.stem, "tools": tools})
        for tool in tools:
            numbers.setdefault(tool["bit"], tool["number"])
    bits = []
    for name, path in cam.bundled_bits().items():
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        shape = data["shape"][:-6]
        shape_class = _shape_class(shape, data.get("shape-type"))
        kinds = _kinds(shape_class)
        bits.append({"name": name, "label": data["name"], "shape": shape, "shape_type": shape_class.name,
                     "library_number": numbers.get(name), "parameters": {k: _bundled_number(v, kinds[k]) for k, v in
                                                                        data["parameter"].items() if k in kinds}})  # fmt: skip
    shapes = [{"id": s, "type": _shape_class(s).name, "parameters": _kinds(_shape_class(s))} for s in _bundled_shapes()]
    return {"bits": bits, "libraries": libraries, "shapes": shapes}


_TOOLS = (
    ("cam.toolbit", toolbit, True, (
        "CAM tool bit (ToolBit document object) from a bundled .fctb bit, or from a bundled shape id (endmill, "
        "ballend, bullnose, drill, ...) with its parameters in mm, degrees or counts. cam.library_list lists the "
        "bits, shapes and parameter names; nothing is saved to a tool library. Use the result's name as toolbit "
        "in cam.tool_controller.",
        {"shape": "endmill", "parameters": {"Diameter": 6, "Flutes": 3, "CuttingEdgeHeight": 20}, "label": "6mm Endmill"},
    ), {"type": "object", "additionalProperties": False, "properties": {
        "document": DOCUMENT_PARAM,
        "bit": {"type": "string", "description": "Bundled bit name such as 5mm_Endmill; not with shape."},
        "shape": {"type": "string", "description": "Bundled shape id such as endmill; not with bit."},
        "parameters": {"type": "object", "additionalProperties": {"type": "number"}, "description": "Shape "
                       "parameter: value, e.g. Diameter (mm), CuttingEdgeAngle (degrees), Flutes."},
        "label": {"type": "string", "description": "Bit label; default the bundled bit's or shape's name."},
    }}),
    ("cam.tool_controller", tool_controller, True, (
        "CAM tool controller (CAM_ToolController) of a Job: create one for a tool bit (toolbit, tool_number, "
        "horiz_feed, vert_feed, spindle_speed) or edit one named by controller (any of those fields; toolbit "
        "swaps the bit). Feeds mm/min, spindle rpm and direction; operations using it are recomputed. The result "
        "gives the controller's tool change G-code (M6 T, M3/M4 S).",
        {"toolbit": "Endmill", "tool_number": 2, "horiz_feed": 1200, "vert_feed": 300, "spindle_speed": 12000},
    ), {"type": "object", "additionalProperties": False, "properties": {
        "document": DOCUMENT_PARAM, "job": cam.JOB_PARAM,
        "controller": {"type": "string", "description": "Tool controller to edit (name or label); leave out to create."},
        "toolbit": {"type": "string", "description": "Tool bit object (cam.toolbit result name or label)."},
        "tool_number": {"type": "integer", "minimum": 1, "maximum": _MAX_TOOL_NUMBER,
                        "description": "T number of the machine's tool table; unique per bit in the Job."},
        "horiz_feed": {"type": "number", "description": "Horizontal feed, mm/min, > 0."},
        "vert_feed": {"type": "number", "description": "Vertical (plunge) feed, mm/min, > 0."},
        "spindle_speed": {"type": "number", "minimum": 0, "description": "rpm; > 0 unless spindle_dir is None."},
        "spindle_dir": {"type": "string", "enum": ["Forward", "Reverse", "None"],
                        "description": "Spindle direction; default Forward (None for a bit that does not turn)."},
        "label": {"type": "string", "description": "Controller label; default TC: <bit label>."},
    }}),
    ("cam.library_list", library_list, False, (
        "List the bundled CAM tool bits (shape, parameters, number in the bundled library), the bundled tool "
        "library and the bit shapes with their parameter names and kinds. Read-only; use the names with "
        "cam.toolbit.",
        {},
    ), {"type": "object", "additionalProperties": False, "properties": {}}),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
