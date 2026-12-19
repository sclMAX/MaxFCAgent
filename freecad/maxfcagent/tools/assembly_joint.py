# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 6 (odd/tasks/wave6-assembly.md): joints (T2, S3, S4).

Every 26.3 joint type through the bundled ``JointObject.Joint``, as the Assembly_CreateJoint* commands do headless.
Which property applies to which type comes from the bundled ``JointUsing*`` lists, so it follows FreeCAD."""

import FreeCAD as App
import JointObject
import UtilsAssembly

from .. import refs
from .assembly import _ASM, _joints, _SOLVED, _schema, _with_solve, component_reference, find_assembly
from .part_create import _invalid
from .partdesign import _with_example


def _set(prop):
    return lambda joint, value: setattr(joint, prop, value)


def _limit(prop):
    def apply(joint, value):
        setattr(joint, "Enable" + prop, True)
        setattr(joint, prop, value)

    return apply


def _offset(joint, value):  # the GUI's offset: along the joint's Z axis, on the second connector
    plc = joint.Offset2
    plc.Base = App.Vector(0, 0, value)
    joint.Offset2 = plc


def _rotation(joint, value):  # the GUI's rotation: the yaw of the second connector
    plc = joint.Offset2
    _, pitch, roll = plc.Rotation.getYawPitchRoll()
    plc.Rotation = App.Rotation(value, pitch, roll)
    joint.Offset2 = plc


# param: (types it applies to, setter, schema). "reverse" is applied after the references (it flips a part).
_PROPS = {
    "distance": (JointObject.JointUsingDistance, _set("Distance"), {"type": "number", "description": "mm: Distance "
                 "gap, RackPinion pitch radius, Screw thread pitch, Gears/Belt radius 1."}),
    "distance2": (JointObject.JointUsingDistance2, _set("Distance2"), {"type": "number", "description": "mm: "
                  "Gears/Belt radius 2."}),
    "angle": (JointObject.JointUsingAngle, _set("Angle"), {"type": "number", "description": "Degrees between the "
              "two connectors."}),
    "offset": (JointObject.JointUsingOffset, _offset, {"type": "number", "description": "mm along the joint axis."}),
    "rotation": (JointObject.JointUsingRotation, _rotation, {"type": "number", "description": "Degrees about the "
                 "joint axis."}),
    "length_min": (JointObject.JointUsingLimitLength, _limit("LengthMin"), {"type": "number", "description": "mm; "
                   "enables the limit."}),
    "length_max": (JointObject.JointUsingLimitLength, _limit("LengthMax"), {"type": "number", "description": "mm; "
                   "enables the limit."}),
    "angle_min": (JointObject.JointUsingLimitAngle, _limit("AngleMin"), {"type": "number", "description": "Degrees; "
                  "enables the limit."}),
    "angle_max": (JointObject.JointUsingLimitAngle, _limit("AngleMax"), {"type": "number", "description": "Degrees; "
                  "enables the limit."}),
    "reverse": (JointObject.JointUsingReverse, None, {"type": "boolean", "description": "true flips the moving "
                "part on the joint (the GUI's Reverse button); each call flips once."}),
}  # fmt: skip


def _check_props(kind, params):
    accepted = [p for p, (types, _, _) in _PROPS.items() if kind in types]
    for prop in _PROPS:
        if prop in params and prop not in accepted:
            raise _invalid("params." + prop, "%s does not apply to a %s joint; a %s joint accepts: %s"
                           % (prop, kind, kind, ", ".join(accepted) or "none"))  # fmt: skip


def _apply(joint, params, references):
    """Properties first (the references' solve uses them), then the references, then reverse."""
    for prop, (_, setter, _) in _PROPS.items():
        if prop in params and setter is not None:
            setter(joint, params[prop])
    if references is not None:
        joint.Proxy.setJointConnectors(joint, references)
    if params.get("reverse"):
        joint.Proxy.flipOnePart(joint)


def _reference(asm, params, key):
    ref = params[key]
    return list(component_reference(asm, ref["component"], ref["element"], ref.get("vertex"), "params." + key))


def _result(asm, joint, extra=None):
    refs_ = [[r[0].Name, list(r[1])] for r in (joint.Reference1, joint.Reference2) if r]
    return _with_solve(asm, dict({"name": joint.Name, "label": joint.Label, "type": joint.JointType,
                                  "references": refs_}, **(extra or {})))  # fmt: skip


def find_joint(asm, ref, rigid_ok=False):
    """The joint ``ref`` (name or label) of ``asm``; Grounded objects are refused, and RigidGroup ones unless
    ``rigid_ok``."""
    found = _joints(asm)
    for key in ("Name", "Label"):
        joint = next((j for j in found if getattr(j, key) == ref), None)
        if joint is None:
            continue
        if getattr(joint, "ObjectToGround", None) is not None:
            raise _invalid("params.joint", "%r grounds a part; use assembly.unground" % joint.Name)
        if hasattr(joint, "ObjectsToRigidGroup") and not rigid_ok:
            raise _invalid("params.joint", "%r is a rigid group (assembly.rigid_group), not a joint" % joint.Name)
        return joint
    names = [j.Name for j in found if hasattr(j, "JointType")]
    raise refs._not_found("joint %r not found in assembly %r" % (ref, asm.Name), ref, names, names, "params.joint")


def create_joint(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    kind = params["type"]
    _check_props(kind, params)
    references = [_reference(asm, params, "reference1"), _reference(asm, params, "reference2")]
    joint = UtilsAssembly.getJointGroup(asm).newObject("App::FeaturePython", kind)
    JointObject.Joint(joint, JointObject.JointTypes.index(kind))
    _apply(joint, params, references)
    return _result(asm, joint)


def edit_joint(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    joint = find_joint(asm, params["joint"])
    _check_props(joint.JointType, params)
    references = None
    if "reference1" in params or "reference2" in params:
        current = [joint.Reference1, joint.Reference2]
        references = [_reference(asm, params, key) if key in params else list(current[i])
                      for i, key in enumerate(("reference1", "reference2"))]  # fmt: skip
    _apply(joint, params, references)
    return _result(asm, joint)


def delete_joint(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    name = find_joint(asm, params["joint"], rigid_ok=True).Name
    doc.removeObject(name)
    return _with_solve(asm, {"removed": name})


_REF = {"type": "object", "additionalProperties": False, "required": ["component", "element"], "properties": {
    "component": {"type": "string", "description": "Dotted path from the assembly to the object that owns element; "
                  "each step a name or label: \"Box\", \"Link.Body\" (a Body in a linked App::Part), "
                  "\"SubAsm.Inner\"."},
    "element": {"type": "string", "description": "Face, edge or vertex of it, e.g. Face6."},
    "vertex": {"type": "string", "description": "Optional vertex for the joint origin; default the element's own."}}}
_JOINT = {"type": "string", "description": "Name or label of a joint (assembly.list)."}
_PROPS_DOC = (" Properties by type: distance (Distance, RackPinion, Screw, Gears, Belt), distance2 (Gears, Belt), "
              "angle (Angle), offset (Fixed, Revolute), rotation (Fixed, Slider), length_min/max (Cylindrical, "
              "Slider), angle_min/max (Revolute, Cylindrical), reverse (Fixed, Revolute, Cylindrical, Slider, "
              "Distance, Parallel); any other is refused.")  # fmt: skip
_PROP_SCHEMAS = {p: s for p, (_, _, s) in _PROPS.items()}

_TOOLS = (
    ("assembly.create_joint", create_joint, (
        "Create a joint between two components of an assembly: Fixed, Revolute, Cylindrical, Slider, Ball, "
        "Distance, Parallel, Perpendicular, Angle, RackPinion, Screw, Gears or Belt. Each reference names a "
        "component (also a Body inside an App::Part or a part of a sub-assembly) and its face, edge or vertex."
        + _PROPS_DOC + _SOLVED,
        {"assembly": "Assembly", "type": "Distance", "reference1": {"component": "Box", "element": "Face2"},
         "reference2": {"component": "Box001", "element": "Face1"}, "distance": 5},
    ), _schema(["assembly", "type", "reference1", "reference2"], dict({
        "assembly": _ASM, "type": {"type": "string", "enum": list(JointObject.JointTypes)}, "reference1": _REF,
        "reference2": _REF}, **_PROP_SCHEMAS))),
    ("assembly.edit_joint", edit_joint, (
        "Change the properties and/or references of a joint; its type stays." + _PROPS_DOC + _SOLVED,
        {"assembly": "Assembly", "joint": "Distance", "distance": 20},
    ), _schema(["assembly", "joint"], dict({"assembly": _ASM, "joint": _JOINT, "reference1": _REF,
                                            "reference2": _REF}, **_PROP_SCHEMAS))),
    ("assembly.delete_joint", delete_joint, (
        "Delete a joint, or dissolve a rigid group (assembly.rigid_group); a grounding is removed with "
        "assembly.unground." + _SOLVED,
        {"assembly": "Assembly", "joint": "Distance"},
    ), _schema(["assembly", "joint"], {"assembly": _ASM, "joint": _JOINT})),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
