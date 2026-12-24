# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): roofs, stairs, railings, coverings, spaces, equipment, generic components and
external references (T4, S8). Coordinates are global; ``level`` only parents the new object (N5)."""

import zipfile

from .. import refs
from . import bim_common as bc
from .cam_common import input_file
from .limits import BIM_PARTS
from .partdesign import _with_example

_HINT = "Check the parameters in the tool doc."
# Roof lists, one value per edge of the base wire: Arch's keyword, lowest and highest value allowed.
_ROOF = (("angles", "angles", 0, 90), ("runs", "run", 0, None), ("thickness", "thickness", None, None),
         ("overhang", "overhang", 0, None))  # fmt: skip
_EQUIPMENT = (("model", "Model"), ("product_url", "ProductURL"), ("standard_code", "StandardCode"),
              ("power", "EquipmentPower"))  # fmt: skip


def _tool(tool, make, extra, shape=True):
    """``bc.run`` plus ``extra(obj)`` merged into the result."""

    def call(params):
        result = bc.run(tool, make, _HINT, shape(params) if callable(shape) else shape)(params)
        # Audited: ``extra`` is this function's argument, not Django's QuerySet.extra; no SQL here (added nosec B610)
        return dict(result, **extra(refs.find_document(params.get("document")).getObject(result["name"])))  # nosec B610

    return call


def _ifc_type(obj, params):
    if "ifc_type" in params:
        types = obj.getEnumerationsOfProperty("IfcType")
        if params["ifc_type"] not in types:
            raise bc.invalid("params.ifc_type", "unknown IfcType %r; Arch has e.g. %s" % (params["ifc_type"],
                             ", ".join(types[:8])))  # fmt: skip
        obj.IfcType = params["ifc_type"]


def _per_edge(params, key, count, low, high):
    values = params[key]
    if not 1 <= len(values) <= count:
        raise bc.invalid("params." + key, "give 1 value (every edge) or up to %d, one per edge of the base; got %d"
                         % (count, len(values)))  # fmt: skip
    for value in values:
        if (low is None and value <= 0) or (low is not None and value < low) or (high is not None and value > high):
            raise bc.invalid("params." + key, "each value must be %s, got %s" % (
                "> 0" if low is None else ">= %s" % low + ("" if high is None else " and <= %s" % high), value))
    return [float(v) for v in values]


def _roof(doc, params):
    import Arch

    base = bc.shaped(doc, params["base"], "params.base")
    wires = base.Shape.Wires
    if not wires or not wires[0].isClosed():
        raise bc.invalid("params.base", "%r has no closed wire: give a closed wire, rectangle or sketch" % base.Name)
    count = len(wires[0].Edges)
    lists = {arg: _per_edge(params, key, count, low, high) for key, arg, low, high in _ROOF if key in params}
    return Arch.makeRoof(base, name=params.get("name"), **lists)


def _railings(tool):
    return lambda obj: {"railings": [bc.created(r, tool, _HINT) for r in (obj.RailingLeft, obj.RailingRight) if r]}


def _stairs(doc, params):
    import Arch

    base = None
    if "base" in params:
        for key in ("length", "placement"):
            if key in params:
                raise bc.invalid("params." + key, "the base line sets it: leave it out, or leave base out")
        base = bc.shaped(doc, params["base"], "params.base")
        if not base.Shape.Edges:
            raise bc.invalid("params.base", "%r has no edge: give a line" % base.Name)
    else:  # Arch's defaults are GUI preferences, 0 headless
        for key in ("length", "steps"):
            if key not in params:
                raise bc.invalid("params." + key, "give %s without a base line" % key)
    sizes = {key: bc.positive(params, key) for key in ("length", "width", "height") if key in params}
    if params.get("steps", 2) < 2:
        raise bc.invalid("params.steps", "must be >= 2, got %s" % params["steps"])
    stairs = Arch.makeStairs(baseobj=base, steps=params.get("steps"), name=params.get("name"), **sizes)
    if base is None:
        stairs.Placement = bc.placement(doc, params)
    return stairs


def _railing(params):
    """Arch_StairsRailing without a selection: Arch's railings for stairs that have none, and their height and
    offset on both sides."""
    import Arch

    doc = refs.find_document(params.get("document"))
    with bc.active(doc):
        stairs = bc.source(doc, params["stairs"], "params.stairs")
        if bc.bim_type(stairs) != "Stairs":
            raise bc.invalid("params.stairs", "%r is a %s, not stairs (bim.stairs)" % (stairs.Name,
                             bc.bim_type(stairs)))  # fmt: skip
        missing = not stairs.RailingLeft and not stairs.RailingRight
        if not missing and "height" not in params and "offset" not in params:
            raise bc.invalid("params.stairs", "%r already has its railings: give height or offset to change them"
                             % stairs.Name)  # fmt: skip
        height = bc.positive(params, "height") if "height" in params else None
        for side in ("Left", "Right"):
            if height is not None:
                setattr(stairs, "RailingHeight" + side, height)
            if "offset" in params:
                setattr(stairs, "RailingOffset" + side, params["offset"])
        if missing:
            Arch.makeRailing([stairs])
        doc.recompute()
        return dict(bc.created(stairs, "bim.railing", _HINT), **_railings("bim.railing")(stairs))


def _covering(doc, params):
    import Arch

    ref = params["base"]
    if isinstance(ref, str):
        base = bc.shaped(doc, ref, "params.base")
        if not base.Shape.Faces and not any(w.isClosed() for w in base.Shape.Wires):
            raise bc.invalid("params.base", "%r has no face or closed wire: give a face {object, sub} or a closed "
                             "profile" % base.Name)  # fmt: skip
    else:
        base = bc.link(doc, ref, "params.base", "Face")[0]
    covering = Arch.makeCovering(base, name=params.get("name"))
    if "predefined_type" in params:
        types = covering.getEnumerationsOfProperty("PredefinedType")
        if params["predefined_type"] not in types:
            raise bc.invalid("params.predefined_type", "give one of %s" % ", ".join(types))
        covering.PredefinedType = params["predefined_type"]
    if "thickness" in params:
        covering.TileThickness = bc.positive(params, "thickness")
    return covering


def _space(doc, params):
    import Arch

    if ("base" in params) == ("boundaries" in params):
        raise bc.invalid("params.boundaries" if "base" in params else "params.base",
                         "give base (a solid) or boundaries (faces), not both")  # fmt: skip
    if "base" in params:
        base = bc.shaped(doc, params["base"], "params.base")
        if not base.Shape.Solids:
            raise bc.invalid("params.base", "%r has no solid: give a solid, or boundaries" % base.Name)
        return Arch.makeSpace(base, name=params.get("name"))
    faces = bc.links(doc, params["boundaries"], "params.boundaries", "Face")
    if not faces:
        raise bc.invalid("params.boundaries", "give at least one face")
    space = Arch.makeSpace(name=params.get("name"))
    Arch.addSpaceBoundaries(space, faces)
    return space


def _boundaries(space):
    return {obj.Name: list(subs) for obj, subs in space.Boundaries}


def _space_boundaries(params):
    import Arch

    doc = refs.find_document(params.get("document"))
    with bc.active(doc):
        space = bc.source(doc, params["space"], "params.space")
        if bc.bim_type(space) != "Space":
            raise bc.invalid("params.space", "%r is a %s, not a space (bim.space)" % (space.Name, bc.bim_type(space)))
        if not params.get("add") and not params.get("remove"):
            raise bc.invalid("params.add", "give faces to add, objects to remove, or both")
        removed = []
        for i, ref in enumerate(params.get("remove", [])):
            obj = bc.source(doc, ref, "params.remove[%d]" % i)
            if obj.Name not in _boundaries(space):
                raise bc.invalid("params.remove[%d]" % i, "%r is not a boundary of %r" % (obj.Name, space.Name))
            removed.append(obj)
        added = bc.links(doc, params.get("add", []), "params.add", "Face")
        if removed:
            Arch.removeSpaceBoundaries(space, removed)
        if added:
            Arch.addSpaceBoundaries(space, added)
        doc.recompute()
        return dict(bc.created(space, "bim.space_boundaries", _HINT), boundaries=_boundaries(space))


def _equipment(doc, params):
    import Arch

    if "base" not in params and "mesh" not in params:
        raise bc.invalid("params.base", "give base (an object with a shape), mesh, or both")
    base = bc.shaped(doc, params["base"], "params.base") if "base" in params else None
    mesh = bc.source(doc, params["mesh"], "params.mesh") if "mesh" in params else None
    if mesh is not None and not mesh.isDerivedFrom("Mesh::Feature"):
        raise bc.invalid("params.mesh", "%r is a %s, not a mesh" % (mesh.Name, mesh.TypeId))
    equipment = Arch.makeEquipment(base, name=params.get("name"))
    if mesh is not None:
        equipment.HiRes = mesh
    _ifc_type(equipment, params)
    for key, prop in _EQUIPMENT:
        if key in params:
            setattr(equipment, prop, params[key])
    return equipment


def _component(doc, params):
    import Arch

    if ("base" in params) == ("clone_of" in params):
        raise bc.invalid("params.clone_of" if "base" in params else "params.base",
                         "give base (to convert) or clone_of (to clone), not both")  # fmt: skip
    if "base" in params:
        component = Arch.makeComponent(bc.shaped(doc, params["base"], "params.base"), name=params.get("name"))
    else:
        component = Arch.cloneComponent(bc.shaped(doc, params["clone_of"], "params.clone_of"))
        component.Label = params.get("name", component.Label)
    _ifc_type(component, params)
    return component


def _reference(doc, params):
    import Arch
    import ArchReference

    path = input_file(params["file"], "params.file", "a reference", (".fcstd",))
    try:  # Arch's own part list of the file (it reads Document.xml; self and obj are unused)
        parts = ArchReference.ArchReference.getPartsListFCSTD(None, None, path)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise bc.invalid("params.file", "%r is not a FreeCAD document: %s" % (path, exc))
    part = None
    if "part" in params:
        part = next((name for name, info in parts.items() if params["part"] in (name, info[0])), None)
        if part is None:
            raise bc.invalid("params.part", "no part %r in %s; it has %s" % (params["part"], path,
                             ", ".join(sorted(parts)) or "none"))  # fmt: skip
    reference = Arch.makeReference(path, part, name=params.get("name"))
    reference.Placement = bc.placement(doc, params)
    return reference


_NAMES = {"type": "array", "items": {"type": "string"}}
_PER_EDGE = {"type": "array", "items": {"type": "number"}}
_POSITIVE = {"type": "number", "description": "mm > 0."}
_IFC = {"type": "string", "description": "An IfcType of Arch."}
_COMMON = {"name": bc.NAME_PARAM, "level": bc.LEVEL_PARAM}
_FACES = {"type": "array", "items": bc.ref_schema("Face", "A boundary face.")}
_OBJECT = {"type": "string", "description": "Name or label of an object with a shape."}

_TOOLS = (
    ("bim.roof", _tool("bim.roof", _roof, lambda o: {"edges": len(o.Angles)}),
     ("BIM roof on a closed wire: slope angle, run, thickness and overhang per edge (one value applies to every "
      "edge; a shorter list is padded with its first value; angle 90 makes a gable).",
      {"base": "Rectangle", "angles": [30, 90, 30, 90], "thickness": [150], "overhang": [400]}),
     bc.schema(["base"], dict(_COMMON, base=dict(_OBJECT, description="Name or label of a closed wire, rectangle "
               "or sketch."), angles=dict(_PER_EDGE, description="Slope per edge, degrees 0..90; default 45."),
               runs=dict(_PER_EDGE, description="Horizontal run per edge, mm >= 0; default 250."),
               thickness=dict(_PER_EDGE, description="Thickness per edge, mm > 0; default 50."),
               overhang=dict(_PER_EDGE, description="Overhang per edge, mm >= 0; default 100.")))),  # fmt: skip
    ("bim.stairs", _tool("bim.stairs", _stairs, _railings("bim.stairs")),
     ("BIM stairs (one flight) with Arch's railings on both sides: without base, length along x from placement "
      "and steps; or along a base line (default 20 steps).", {"length": 4000, "width": 1000, "height": 3000,
                                                              "steps": 14}),
     bc.schema(["width", "height"], dict(_COMMON, base=dict(_OBJECT, description="Name or label of a line to run "
               "along; not with length or placement."), length=_POSITIVE, width=_POSITIVE, height=dict(_POSITIVE, description=
               "Total rise, mm > 0."), steps={"type": "integer", "maximum": BIM_PARTS, "description": "Number of steps, >= 2."},
               placement=bc.PLACEMENT_PARAM))),  # fmt: skip
    ("bim.railing", _railing,
     ("BIM stair railings (Arch_StairsRailing): adds Arch's railings to stairs that have none and sets the "
      "railing height and offset of both sides.", {"stairs": "Stairs", "height": 1000, "offset": 60}),
     bc.schema(["stairs"], {"stairs": {"type": "string", "description": "Name or label of bim.stairs."},
               "height": dict(_POSITIVE, description="Railing height, mm > 0."), "offset": {"type": "number",
               "description": "Inset of the railings from the stair edges, mm."}})),  # fmt: skip
    ("bim.covering", bc.run("bim.covering", _covering, _HINT),
     ("BIM covering (floor finish, cladding, ceiling) on a face or a closed profile, IfcType Covering.",
      {"base": {"object": "Slab", "sub": "Face6"}, "thickness": 20, "predefined_type": "FLOORING"}),
     bc.schema(["base"], dict(_COMMON, base=dict(bc.ref_schema("Face", ""), description="A face {object, sub: "
               "Face1}, or the name or label of a closed profile."), thickness=dict(_POSITIVE, description=
               "Tile thickness, mm > 0; default 10."), predefined_type={"type": "string", "description":
               "FLOORING (default), CLADDING, ROOFING, MOLDING, SKIRTINGBOARD, CEILING, WRAPPING, NOTDEFINED."}))),
    ("bim.space", _tool("bim.space", _space, lambda o: {"area": o.Area.Value}),
     ("BIM space (room, IfcType Space) from a solid, or bounded by faces (walls' inner faces, a floor's top); "
      "reports its floor area, mm^2.", {"boundaries": [{"object": "Wall", "sub": "Face5"},
                                                       {"object": "Wall", "sub": "Face6"}]}),
     bc.schema([], dict(_COMMON, base=dict(_OBJECT, description="Name or label of a solid; not with boundaries."),
               boundaries=dict(_FACES, description="Faces that bound the space, >= 1; not with base.")))),
    ("bim.space_boundaries", _space_boundaries,
     ("Add boundary faces to a BIM space, or remove every boundary face of objects from it.",
      {"space": "Space", "add": [{"object": "Floor", "sub": "Face6"}], "remove": ["Wall001"]}),
     bc.schema(["space"], {"space": {"type": "string", "description": "Name or label of bim.space."},
               "add": dict(_FACES, description="Faces to add."), "remove": dict(_NAMES, description="Names or "
               "labels of boundary objects to remove.")})),  # fmt: skip
    ("bim.equipment", _tool("bim.equipment", _equipment, lambda o: {}, lambda p: "base" in p),
     ("BIM equipment (furniture, appliance, sanitary...) from a shape and/or a mesh (shown as HiRes; a mesh "
      "alone gives an empty shape), with its IfcType, model, product URL, standard code and power.",
      {"base": "Box", "ifc_type": "Electric Appliance", "model": "WM-7", "power": 2200}),
     bc.schema([], dict(_COMMON, base=dict(_OBJECT, description="Name or label of the shape object."),
               mesh={"type": "string", "description": "Name or label of a Mesh::Feature."}, ifc_type=dict(
               _IFC, description="An IfcType of Arch; default Furniture."), model={"type": "string"},
               product_url={"type": "string"}, standard_code={"type": "string", "description": "e.g. a "
               "MasterFormat or OmniClass code."}, power={"type": "number", "description": "Watts."}))),
    ("bim.component", bc.run("bim.component", _component, _HINT),
     ("Generic BIM component: convert any shape object (BIM_Convert) or clone a component (Arch clone).",
      {"base": "Box", "ifc_type": "Furniture"}),
     bc.schema([], dict(_COMMON, base=dict(_OBJECT, description="Object to convert; not with clone_of."),
               clone_of=dict(_OBJECT, description="Component to clone; not with base."), ifc_type=_IFC))),
    ("bim.reference", bc.run("bim.reference", _reference, _HINT),
     ("BIM external reference: one part (or every part) of another .FCStd file, loaded as a shape.",
      {"file": "/home/user/parts/kitchen.FCStd", "part": "Sink", "placement": {"position": [1000, 0, 900]}}),
     bc.schema(["file"], dict(_COMMON, file={"type": "string", "description": "Absolute path of a .FCStd file."},
               part={"type": "string", "description": "Name or label of the object in that file; default every "
               "part."}, placement=bc.PLACEMENT_PARAM))),  # fmt: skip
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
