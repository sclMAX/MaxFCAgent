# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 6 (odd/tasks/wave6-assembly.md): assembly, components, grounding and solve (T1, S2, S3, S5).

They drive the bundled Assembly module headless, as its GUI commands do, with the assembly passed explicitly
(``UtilsAssembly.activeAssembly`` needs the GUI). ``component_reference`` is the joint reference helper (S3)."""

import types

import JointObject
import Part
import UtilsAssembly

from .. import refs
from ..errors import BAD_REFERENCE, ToolError
from .document import DOCUMENT_PARAM
from .part_create import _invalid
from .partdesign import _with_example

ASSEMBLY = "Assembly::AssemblyObject"
# AssemblyObject.solve() codes (S5).
SOLVE_CODES = {0: "solved", -1: "solver error", -2: "redundant constraints", -3: "conflicting constraints",
               -4: "over-constrained", -5: "malformed constraints", -6: "no part is grounded"}  # fmt: skip


def find_assembly(doc, params):
    return refs.find_object(doc, params["assembly"], "params.assembly", ASSEMBLY, "assembly")


def _joints(asm):
    """The joints of ``asm``; read-only, unlike UtilsAssembly.getJointGroup, which adds a missing group."""
    group = next((o for o in asm.OutList if o.TypeId == "Assembly::JointGroup"), None)
    return list(group.Group) if group is not None else []


def _is_component(obj):
    return obj.isDerivedFrom("App::GeoFeature") or obj.isDerivedFrom("App::Link")


def components(asm):
    return [o for o in asm.Group if _is_component(o)]


def find_component(asm, ref, path="params.component"):
    """The top-level component ``ref`` (name or label) of ``asm``."""
    found = components(asm)
    for key in ("Name", "Label"):
        for obj in found:
            if getattr(obj, key) == ref:
                return obj
    names = [o.Name for o in found]
    raise refs._not_found("component %r not found in assembly %r" % (ref, asm.Name), ref,
                          names + [o.Label for o in found], names, path)  # fmt: skip


def _grounded(asm):
    """{component name: GroundedJoint} of ``asm``."""
    return {j.ObjectToGround.Name: j for j in _joints(asm) if getattr(j, "ObjectToGround", None) is not None}


UNGROUNDED_WARNING = ("no part is grounded: only joints to the assembly origin hold parts in place; ground one with "
                      "assembly.ground")  # fmt: skip


def solve_report(asm):
    """Solve ``asm`` and report the code with its meaning. 26.3's solver always fixes the assembly origin, so it
    never returns -6 itself; with no GroundedJoint the report adds a warning instead."""
    code = asm.solve()
    report = {"code": code, "meaning": SOLVE_CODES.get(code, "unknown solver code")}
    if not _grounded(asm):
        report["warning"] = UNGROUNDED_WARNING
    return report


def _segment(owner, ref, path):
    """The sub-object name of ``ref`` among the children of ``owner``: by name, label or linked object."""
    names = [s.rstrip(".") for s in owner.getSubObjects()]
    children = [(n, owner.getSubObject(n + ".", retType=1)) for n in names]
    for match in (lambda n, o: n == ref, lambda n, o: o.Label == ref,
                  lambda n, o: o.getLinkedObject().Name == ref or o.getLinkedObject().Label == ref):  # fmt: skip
        for name, obj in children:
            if obj is not None and match(name, obj):
                return name, obj
    raise refs._not_found("%r not found in %r" % (ref, owner.Name), ref, names, names, path)


def component_reference(assembly, component, element, vertex=None, path="params"):
    """The joint ``Reference`` value ``(component object, [element sub, vertex sub])`` (S3).

    ``component`` is a dotted path from the assembly to the object that owns ``element`` ("Face6", "Edge2" or
    "Vertex1"); each step is a name, a label or the linked object's name or label: "Box", "Link.Body" (a Body
    inside the linked App::Part) or "SubAsm.Inner" (a part of a sub-assembly). ``vertex`` picks the joint origin
    on the same object; without it the element's own. The bundled ``UtilsAssembly.getComponentReference`` turns
    the full sub-name into the moving component and the sub-name under it. Errors name ``path`` + ".component",
    ".element" or ".vertex"."""
    owner, names = assembly, []
    for step in component.split("."):
        name, owner = _segment(owner, step, path + ".component")
        names.append(name)
        owner = owner.getLinkedObject()
    prefix = ".".join(names) + "."
    shape = types.SimpleNamespace(Name=component, Shape=Part.getShape(assembly, prefix))
    refs.subelement(shape, element, path + ".element")
    if vertex is not None:
        refs.subelement(shape, vertex, path + ".vertex", ("Vertex",))
    obj, sub = UtilsAssembly.getComponentReference(assembly, assembly, prefix + element)
    if obj is None:
        raise ToolError(BAD_REFERENCE, "%s.component: %r is not a movable component of %r" % (path, component,
                        assembly.Name), {"path": path + ".component"})  # fmt: skip
    vertex_sub = UtilsAssembly.getComponentReference(assembly, assembly, prefix + vertex)[1] if vertex else sub
    return obj, [sub, vertex_sub]


def _with_solve(asm, result):
    asm.Document.recompute()  # the new objects first; the transaction recomputes again after the call
    result["solve"] = solve_report(asm)
    return result


def create(params):
    doc = refs.find_document(params.get("document"))
    asm = doc.addObject(ASSEMBLY, "Assembly")
    asm.Type = "Assembly"
    if params.get("label"):
        asm.Label = params["label"]
    group = asm.newObject("Assembly::JointGroup", "Joints")
    return _with_solve(asm, {"name": asm.Name, "label": asm.Label, "joints_group": group.Name})


def _link(asm, source, type_id="App::Link"):
    link = asm.newObject(type_id, source.Name)
    link.LinkedObject = source
    link.Label = source.Label  # as Assembly_InsertLink: non-ASCII labels fail in newObject
    return link


def insert_link(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    source_doc = refs.find_document(params.get("source_document", doc.Name), "params.source_document")
    source = refs.find_object(source_doc, params["object"], "params.object")
    if source == asm or asm in source.OutListRecursive:
        raise _invalid("params.object", "%r contains the assembly %r; a link to it would be cyclic"
                       % (source.Name, asm.Name))  # fmt: skip
    if not _is_component(source):
        raise _invalid("params.object", "%r is a %s, not a placeable part; give a Body, App::Part, Part feature, "
                       "link or assembly" % (source.Name, source.TypeId))  # fmt: skip
    unsaved = [d.Name for d in (doc, source_doc) if source_doc != doc and not d.FileName]
    if unsaved:
        raise _invalid("params.source_document", "a link to another document needs both documents saved; save %s "
                       "first (document.save with a path)" % ", ".join(unsaved))  # fmt: skip
    type_id = "Assembly::AssemblyLink" if source.isDerivedFrom(ASSEMBLY) else "App::Link"
    link = _link(asm, source, type_id)
    return _with_solve(asm, {"name": link.Name, "label": link.Label, "type": link.TypeId,
                             "linked_object": source.Name, "linked_document": source_doc.Name})  # fmt: skip


def new_part(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    part, body = UtilsAssembly.createPart(params.get("name", "Part"), doc)
    link = _link(asm, part)
    return _with_solve(asm, {"name": link.Name, "label": link.Label, "part": part.Name, "body": body.Name})


def list_assembly(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    grounded = _grounded(asm)
    items = []
    for obj in components(asm):
        linked = obj.getLinkedObject()
        items.append({"name": obj.Name, "label": obj.Label, "type": obj.TypeId,
                      "linked_object": linked.Name if linked != obj else None, "linked_document": linked.Document.Name,
                      "grounded": obj.Name in grounded, "connected": asm.isPartConnected(obj)})  # fmt: skip
    return {"assembly": asm.Name, "components": items, "joints": [_joint_info(j) for j in _joints(asm)],
            "grounded": sorted(grounded)}  # fmt: skip


def _joint_info(joint):
    if getattr(joint, "ObjectToGround", None) is not None:
        kind, parts = "Grounded", [joint.ObjectToGround]
    elif hasattr(joint, "ObjectsToRigidGroup"):
        kind, parts = "RigidGroup", list(joint.ObjectsToRigidGroup)
    else:
        kind = getattr(joint, "JointType", joint.TypeId)
        parts = [r[0] for r in (getattr(joint, "Reference1", None), getattr(joint, "Reference2", None)) if r]
    return {"name": joint.Name, "label": joint.Label, "type": kind, "components": [p.Name for p in parts]}


def remove_component(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    obj = find_component(asm, params["component"])
    joints = [j["name"] for j in map(_joint_info, _joints(asm)) if obj.Name in j["components"]]
    for name in joints:
        doc.removeObject(name)
    name = obj.Name
    if not obj.isDerivedFrom("App::Link") and hasattr(obj, "removeObjectsFromDocument"):
        obj.removeObjectsFromDocument()  # an App::Part or Body made in the assembly: its own children too
    doc.removeObject(name)  # a link's source stays
    return _with_solve(asm, {"removed": name, "removed_joints": joints})


def _new_joint(asm, name, make, value):
    joint = UtilsAssembly.getJointGroup(asm).newObject("App::FeaturePython", name)
    make(joint, value)
    return joint


def ground(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    obj = find_component(asm, params["component"])
    if obj.Name in _grounded(asm):
        raise _invalid("params.component", "%r is already grounded" % obj.Name)
    joint = _new_joint(asm, "GroundedJoint", JointObject.GroundedJoint, obj)
    return _with_solve(asm, {"name": joint.Name, "component": obj.Name})


def unground(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    obj = find_component(asm, params["component"])
    joint = _grounded(asm).get(obj.Name)
    if joint is None:
        raise _invalid("params.component", "%r is not grounded; grounded: %s"
                       % (obj.Name, ", ".join(sorted(_grounded(asm))) or "none"))  # fmt: skip
    name = joint.Name
    doc.removeObject(name)
    return _with_solve(asm, {"removed": name, "component": obj.Name})


def rigid_group(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    parts = [find_component(asm, ref, "params.components[%d]" % i) for i, ref in enumerate(params["components"])]
    if len(set(p.Name for p in parts)) != len(parts) or len(parts) < 2:
        raise _invalid("params.components", "give at least 2 different components")
    joint = _new_joint(asm, "RigidGroupJoint", JointObject.RigidGroupJoint, parts)
    return _with_solve(asm, {"name": joint.Name, "components": [p.Name for p in parts]})


def solve(params):
    doc = refs.find_document(params.get("document"))
    return _with_solve(find_assembly(doc, params), {"assembly": params["assembly"]})


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


_ASM = {"type": "string", "description": "Name or label of the assembly (assembly.create)."}
_COMPONENT = {"type": "string", "description": "Name or label of a component of the assembly (assembly.list)."}
_SOLVED = (" The result's solve reports the solver code and meaning: 0 solved, -1 solver error, -2 redundant, "
           "-3 conflicting, -4 over-constrained, -5 malformed, -6 no part is grounded; plus a warning when no part is "
           "grounded.")  # fmt: skip

_TOOLS = (
    ("assembly.create", create, (
        "Create an assembly (Assembly::AssemblyObject) with its Joints group, at the document root.",
        {"label": "Robot"},
    ), _schema([], {"label": {"type": "string", "description": "Optional label."}})),
    ("assembly.insert_link", insert_link, (
        "Insert a component: a link to a Body, App::Part, Part feature or link of this or another open document "
        "(both documents must be saved for a cross-document link). An assembly becomes a rigid sub-assembly "
        "(Assembly::AssemblyLink)." + _SOLVED,
        {"assembly": "Assembly", "object": "Body"},
    ), _schema(["assembly", "object"], {"assembly": _ASM, "object": {"type": "string", "description": "Name or "
               "label of the object to link."}, "source_document": {"type": "string", "description": "Document "
               "of object; default: the assembly's."}})),  # fmt: skip
    ("assembly.new_part", new_part, (
        "Create a new empty part (an App::Part with a Body and a sketch) at the document root and link it into "
        "the assembly, as Assembly_InsertNewPart." + _SOLVED,
        {"assembly": "Assembly", "name": "Bracket"},
    ), _schema(["assembly"], {"assembly": _ASM, "name": {"type": "string", "description": "Part name; default "
               "Part."}})),  # fmt: skip
    ("assembly.list", list_assembly, (
        "List an assembly: its components (linked object, grounded, connected to ground through joints), its "
        "joints (type and components, including Grounded and RigidGroup) and the grounded components.",
        {"assembly": "Assembly"},
    ), _schema(["assembly"], {"assembly": _ASM})),
    ("assembly.remove_component", remove_component, (
        "Remove a component and every joint that references it; the object a link points to stays." + _SOLVED,
        {"assembly": "Assembly", "component": "Body001"},
    ), _schema(["assembly", "component"], {"assembly": _ASM, "component": _COMPONENT})),
    ("assembly.ground", ground, (
        "Ground (fix in place) a component with a GroundedJoint; the solver moves the others." + _SOLVED,
        {"assembly": "Assembly", "component": "Body"},
    ), _schema(["assembly", "component"], {"assembly": _ASM, "component": _COMPONENT})),
    ("assembly.unground", unground, (
        "Remove the GroundedJoint of a grounded component." + _SOLVED,
        {"assembly": "Assembly", "component": "Body"},
    ), _schema(["assembly", "component"], {"assembly": _ASM, "component": _COMPONENT})),
    ("assembly.rigid_group", rigid_group, (
        "Lock 2 or more components together as one rigid group (RigidGroupJoint)." + _SOLVED,
        {"assembly": "Assembly", "components": ["Body", "Body001"]},
    ), _schema(["assembly", "components"], {"assembly": _ASM, "components": {"type": "array", "items": {
               "type": "string"}, "description": "Names or labels of 2 or more components."}})),  # fmt: skip
    ("assembly.solve", solve, (
        "Solve the assembly, moving the components to satisfy the joints." + _SOLVED,
        {"assembly": "Assembly"},
    ), _schema(["assembly"], {"assembly": _ASM})),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        if tool_id == "assembly.list":
            registry.register(tool_id, _with_example(doc, example), schema, func)
        else:
            registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
