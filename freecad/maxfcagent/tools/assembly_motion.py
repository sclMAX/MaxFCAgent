# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 6 (odd/tasks/wave6-assembly.md): exploded views and simulation, GUI-only (T4, S7, S8).

They build FreeCAD's own ``CommandCreateView`` and ``CommandCreateSimulation`` objects and view providers, as the
Assembly_CreateView and Assembly_CreateSimulation task panels do. Those modules load only with the GUI (headless
they fail on ``QtCore``), so without it every call is refused after its parameters are checked and nothing is
changed (S7). Video export is out of scope (S8)."""

import FreeCAD as App
import UtilsAssembly

from .. import refs
from ..errors import GUI_REQUIRED, ToolError
from .assembly import _ASM, _COMPONENT, _SOLVED, _schema, _with_solve, find_assembly, find_component
from .assembly_joint import _JOINT, find_joint
from .part_create import _invalid, _vector
from . import limits
from .partdesign import _with_example

VIEW_GROUP, SIMULATION_GROUP = "Assembly::ViewGroup", "Assembly::SimulationGroup"
# Joint types a motion drives, with the motion types each takes: the bundled MotionEditDialog's lists.
MOTION_TYPES = {"Revolute": ["Angular"], "Slider": ["Linear"], "Cylindrical": ["Angular", "Linear"]}


def _require_gui(tool):
    if not App.GuiUp:
        raise ToolError(
            GUI_REQUIRED,
            "%s needs the FreeCAD GUI: exploded views and simulations are FreeCAD's own Assembly objects, whose "
            "classes load only with the GUI, so nothing was changed. Run it in FreeCAD with the GUI" % tool,
        )


def _member(asm, group_type, ref, path, what):
    """The object ``ref`` (name or label) of the assembly's ``group_type`` group; the group is not created."""
    group = next((o for o in asm.OutList if o.TypeId == group_type), None)
    found = list(group.Group) if group is not None else []
    for key in ("Name", "Label"):
        obj = next((o for o in found if getattr(o, key) == ref), None)
        if obj is not None:
            return obj
    names = [o.Name for o in found]
    raise refs._not_found("%s %r not found in assembly %r" % (what, ref, asm.Name), ref,
                          names + [o.Label for o in found], names, path)  # fmt: skip


def exploded_view_create(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    _require_gui("assembly.exploded_view_create")
    import CommandCreateView

    view = UtilsAssembly.getViewGroup(asm).newObject("App::FeaturePython", "Exploded View")
    CommandCreateView.ExplodedView(view)
    CommandCreateView.ViewProviderExplodedView(view.ViewObject)
    if params.get("label"):
        view.Label = params["label"]
    return {"name": view.Name, "label": view.Label}


def _movement(params):
    """The step's MovementTransform: rotate about the centre, then translate (Normal); or a distance (Radial)."""
    kind = params.get("type", "Normal")
    if kind == "Radial":
        for key in ("translation", "rotation"):
            if key in params:
                raise _invalid("params." + key, "applies to a Normal step; a Radial step takes only a distance")
        if "distance" not in params:
            raise _invalid("params.distance", "a Radial step needs a distance (mm)")
        if params["distance"] <= 0:
            raise _invalid("params.distance", "must be greater than 0")
        return App.Placement(App.Vector(params["distance"], 0, 0), App.Rotation())  # Radial uses the length only
    if "distance" in params:
        raise _invalid("params.distance", "applies to a Radial step; a Normal step takes a translation and/or a "
                       "rotation")  # fmt: skip
    if "translation" not in params and "rotation" not in params:
        raise _invalid("params.translation", "a Normal step needs a translation or a rotation")
    move = App.Placement(_vector(params.get("translation", [0, 0, 0]), "params.translation"), App.Rotation())
    if "rotation" in params:
        rot = params["rotation"]
        axis = _vector(rot["axis"], "params.rotation.axis", nonzero=True)
        center = _vector(rot.get("center", [0, 0, 0]), "params.rotation.center")
        turn = App.Rotation(axis, rot["angle"])
        move = move * App.Placement(center - turn.multVec(center), turn)
    return move


def exploded_view_step(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    view = _member(asm, VIEW_GROUP, params["view"], "params.view", "exploded view")
    parts = [find_component(asm, ref, "params.components[%d]" % i) for i, ref in enumerate(params["components"])]
    if not parts or len(set(p.Name for p in parts)) != len(parts):
        raise _invalid("params.components", "give one or more components, none twice")
    movement = _movement(params)
    _require_gui("assembly.exploded_view_step")
    import CommandCreateView

    kind = params.get("type", "Normal")
    step = asm.newObject("App::FeaturePython", "Move")
    CommandCreateView.ExplodedViewStep(step, CommandCreateView.ExplodedViewStepTypes.index(kind))
    CommandCreateView.ViewProviderExplodedViewStep(step.ViewObject)
    step.MovementTransform = movement
    step.References = [asm, [p.Name + "." for p in parts]]  # one root, one sub per part, as the task panel
    view.Group = view.Group + [step]
    step.Visibility = False  # as the panel leaves it: the lines show while the view is exploded
    return {"name": step.Name, "view": view.Name, "type": kind, "components": [p.Name for p in parts]}


_TIMES = (("start", "aTimeStart", 0.0), ("end", "bTimeEnd", 1.0), ("step", "cTimeStepOutput", 0.01),
          ("tolerance", "fGlobalErrorTolerance", 1e-6), ("fps", "jFramesPerSecond", 30))  # fmt: skip


def simulation_create(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    values = {key: params.get(key, default) for key, _, default in _TIMES}
    if values["end"] <= values["start"]:
        raise _invalid("params.end", "must be after start (%s s)" % values["start"])
    if not 0 < values["step"] <= values["end"] - values["start"]:
        raise _invalid("params.step", "must be greater than 0 and at most end - start")
    limits.within("params.step", limits.ratio(values["end"] - values["start"], values["step"]), limits.FRAMES,
                  "frames", "give a larger step or a shorter time")  # fmt: skip
    if values["tolerance"] <= 0:
        raise _invalid("params.tolerance", "must be greater than 0")
    _require_gui("assembly.simulation_create")
    import CommandCreateSimulation

    sim = UtilsAssembly.getSimulationGroup(asm).newObject("App::FeaturePython", "Simulation")
    CommandCreateSimulation.Simulation(sim)
    CommandCreateSimulation.ViewProviderSimulation(sim.ViewObject)
    for key, prop, _ in _TIMES:
        setattr(sim, prop, values[key])
    if params.get("label"):
        sim.Label = params["label"]
    return dict({"name": sim.Name, "label": sim.Label}, **values)


def simulation_motion(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    sim = _member(asm, SIMULATION_GROUP, params["simulation"], "params.simulation", "simulation")
    joint = find_joint(asm, params["joint"])
    kinds = MOTION_TYPES.get(joint.JointType)
    if kinds is None:
        raise _invalid("params.joint", "%r is a %s joint; a motion drives %s joints" % (joint.Name, joint.JointType,
                       ", ".join("%s (%s)" % (t, ", ".join(m)) for t, m in MOTION_TYPES.items())))  # fmt: skip
    kind = params.get("type", kinds[0])
    if kind not in kinds:
        raise _invalid("params.type", "a %s joint takes: %s" % (joint.JointType, ", ".join(kinds)))
    if not params["formula"].strip():
        raise _invalid("params.formula", "give a formula of time, e.g. \"2*time\"")
    _require_gui("assembly.simulation_motion")
    import CommandCreateSimulation

    motion = asm.newObject("App::FeaturePython", "Motion")  # in the assembly, listed by the simulation, as the panel
    CommandCreateSimulation.Motion(motion, kind, joint, params["formula"])
    CommandCreateSimulation.ViewProviderMotion(motion.ViewObject)
    sim.Group = sim.Group + [motion]
    return {"name": motion.Name, "simulation": sim.Name, "joint": joint.Name, "type": kind,
            "formula": motion.Formula}  # fmt: skip


def simulation_generate(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    sim = _member(asm, SIMULATION_GROUP, params["simulation"], "params.simulation", "simulation")
    _require_gui("assembly.simulation_generate")
    code = asm.generateSimulation(sim)
    frames = asm.numberOfFrames()
    return {"simulation": sim.Name, "code": code, "frames": frames, "last_frame": frames - 1}


def simulation_frame(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    sim = _member(asm, SIMULATION_GROUP, params["simulation"], "params.simulation", "simulation")
    _require_gui("assembly.simulation_frame")
    asm.generateSimulation(sim)  # 26.3 keeps no frames from an earlier call (seen in the GUI)
    frames, frame = asm.numberOfFrames(), params["frame"]
    if frame >= frames:
        raise _invalid("params.frame", "out of range: the simulation has frames 0 to %d" % (frames - 1))
    asm.updateForFrame(frame)  # 26.3 does not check the index
    return _with_solve(asm, {"simulation": sim.Name, "frame": frame, "frames": frames})


_GUI = " Needs the FreeCAD GUI; headless it is refused and nothing changes."
_VIEW = {"type": "string", "description": "Name or label of an exploded view (assembly.exploded_view_create)."}
_SIM = {"type": "string", "description": "Name or label of a simulation (assembly.simulation_create)."}
_VEC = {"type": "array", "items": {"type": "number"}, "description": "[x, y, z]"}
_LABEL = {"type": "string", "description": "Optional label."}
_TIME = {"type": "number", "description": "Seconds."}

_TOOLS = (
    ("assembly.exploded_view_create", exploded_view_create, (
        "Create an exploded view of an assembly (in its Exploded Views group); add moves with "
        "assembly.exploded_view_step." + _GUI,
        {"assembly": "Assembly", "label": "Explode"},
    ), _schema(["assembly"], {"assembly": _ASM, "label": _LABEL})),
    ("assembly.exploded_view_step", exploded_view_step, (
        "Add a move step to an exploded view. Normal (default): the components rotate about rotation.center "
        "(default the origin), then translate. Radial: the components move away from the assembly's centre, "
        "farther for a larger distance. The parts stay in place: the view applies the steps when it is shown."
        + _GUI,
        {"assembly": "Assembly", "view": "Exploded_View", "components": ["Box001"], "translation": [0, 0, 30]},
    ), _schema(["assembly", "view", "components"], {
        "assembly": _ASM, "view": _VIEW, "type": {"type": "string", "enum": ["Normal", "Radial"]},
        "components": {"type": "array", "items": _COMPONENT, "description": "Names or labels of "
                       "components of the assembly (assembly.list); each moves as a whole."},
        "translation": dict(_VEC, description="mm, Normal step."),
        "rotation": {"type": "object", "additionalProperties": False, "required": ["axis", "angle"], "properties": {
            "axis": _VEC, "angle": {"type": "number", "description": "Degrees."},
            "center": dict(_VEC, description="Point on the axis, mm; default [0, 0, 0].")}},
        "distance": {"type": "number", "description": "mm, Radial step."}})),
    ("assembly.simulation_create", simulation_create, (
        "Create a kinematic simulation of an assembly with its times; add motions with assembly.simulation_motion."
        + _GUI,
        {"assembly": "Assembly", "start": 0, "end": 2, "step": 0.02, "fps": 30},
    ), _schema(["assembly"], {"assembly": _ASM, "label": _LABEL, "start": dict(_TIME, description="Seconds; "
               "default 0."), "end": dict(_TIME, description="Seconds; default 1."), "step": dict(_TIME,
               description="Output time step, seconds; default 0.01."), "tolerance": {"type": "number",
               "description": "Integration global error tolerance; default 1e-6."}, "fps": {"type": "integer",
               "minimum": 1, "description": "Playback frames per second; default 30."}})),  # fmt: skip
    ("assembly.simulation_motion", simulation_motion, (
        "Drive a joint in a simulation with a formula of time: Angular (radians) for Revolute and Cylindrical, "
        "Linear (mm) for Slider and Cylindrical. Formulas as in FreeCAD's motion dialog, e.g. \"2*time\", "
        "\"0.5*sin(3*time)\"." + _GUI,
        {"assembly": "Assembly", "simulation": "Simulation", "joint": "Revolute", "formula": "2*time"},
    ), _schema(["assembly", "simulation", "joint", "formula"], {
        "assembly": _ASM, "simulation": _SIM, "joint": _JOINT, "type": {"type": "string", "enum": ["Angular",
        "Linear"], "description": "Default: the joint's first applicable type."}, "formula": {"type": "string"}})),
    ("assembly.simulation_generate", simulation_generate, (
        "Run a simulation; reports the number of frames (0 to last_frame) for assembly.simulation_frame. The parts "
        "stay in place." + _GUI,
        {"assembly": "Assembly", "simulation": "Simulation"},
    ), _schema(["assembly", "simulation"], {"assembly": _ASM, "simulation": _SIM})),
    ("assembly.simulation_frame", simulation_frame, (
        "Run a simulation and move the assembly's parts to one of its frames (then view.screenshot to see it). "
        "Video export is not offered." + _SOLVED + _GUI,
        {"assembly": "Assembly", "simulation": "Simulation", "frame": 50},
    ), _schema(["assembly", "simulation", "frame"], {"assembly": _ASM, "simulation": _SIM, "frame": {
        "type": "integer", "minimum": 0}})),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
