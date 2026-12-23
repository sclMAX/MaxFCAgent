# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): columns, beams, slabs, structures, profiles, precast elements, structural
systems and rebar (T3, S6, S7).

Coordinates are global (N5). A beam goes between two points as BIM_Beam places it (N3); a structure or slab refuses
an open line base, on which Arch makes a null shape. Rebar is Arch's own (S7, no Reinforcement addon)."""

from .. import refs
from . import bim_common as bc
from . import limits
from .bim_spatial import _axes
from .partdesign import _with_example

_HINT = "Check the parameters in the tool doc."
_HOSTS = ("Structure", "Precast")  # Draft types a rebar can be hosted in
_PRECAST = ("Beam", "I-Beam", "Pillar", "Panel", "Slab", "Stairs")
_PRECAST_SIZES = ("chamfer", "dent_length", "dent_width", "dent_height", "base", "hole_major", "hole_minor",
                  "hole_spacing", "groove_depth", "groove_height", "groove_spacing", "down_length", "riser", "tread")
_PRECAST_COUNTS = {"hole_number": limits.PRECAST_HOLES, "groove_number": limits.GROOVES,
                   "riser_number": limits.BIM_PARTS}  # fmt: skip


def _presets():
    """The bundled profile presets (Arch's profiles.csv) by name: [id, category, name, class, dimensions...]."""
    import ArchProfile

    return {p[2]: p for p in ArchProfile.readPresets()}


def _make_profile(params, key, path):
    import Arch

    preset = _presets().get(params[key])
    if preset is None:
        raise bc.invalid(path, "unknown profile preset %r: list them with bim.profile (e.g. HEA200, IPE300)"
                         % params[key])  # fmt: skip
    return Arch.makeProfile(preset)


def _section(params, keys):
    """True for a profile preset, False for a section given by ``keys``; refuses both or neither."""
    given = [k for k in keys if k in params]
    if "profile" in params and given:
        raise bc.invalid("params.profile", "give profile or %s, not both" % " and ".join(given))
    for key in keys if "profile" not in params else ():
        if key not in params:
            raise bc.invalid("params." + key, "give %s, or a profile preset" % " and ".join(keys))
    return "profile" in params


def _column(doc, params):
    import Arch

    height = bc.positive(params, "height")
    if _section(params, ("length", "width")):
        column = Arch.makeStructure(_make_profile(params, "profile", "params.profile"), height=height,
                                    name=params.get("name"))  # fmt: skip
        column.Profile = params["profile"]
    else:
        column = Arch.makeStructure(length=bc.positive(params, "length"), width=bc.positive(params, "width"),
                                    height=height, name=params.get("name"))  # fmt: skip
    column.Placement = bc.placement(doc, params)
    return column


def _beam(doc, params):
    """BIM_Beam without its clicks (N3): a structure along start -> end, section upright (z up)."""
    import Arch
    import FreeCAD as App

    start, end = bc.vector(params["start"], "params.start"), bc.vector(params["end"], "params.end")
    span = end - start
    if span.Length < 1e-6:
        raise bc.invalid("params.end", "must differ from start")
    if span.cross(App.Vector(0, 0, 1)).Length < 1e-9 * span.Length:
        raise bc.invalid("params.end", "the beam would be vertical: use bim.column with a height")
    if _section(params, ("width", "height")):
        beam = Arch.makeStructure(_make_profile(params, "profile", "params.profile"), length=span.Length,
                                  name=params.get("name"))  # fmt: skip
        beam.Profile = params["profile"]
        beam.Placement = Arch.placeAlongEdge(start, end, False)  # as BIM_Beam does with a profile
        return beam
    beam = Arch.makeStructure(length=span.Length, width=bc.positive(params, "width"),
                              height=bc.positive(params, "height"), name=params.get("name"))  # fmt: skip
    beam.Placement = Arch.placeAlongEdge(start, end, True)
    return beam


def _base(doc, ref, path):
    """A closed planar base: an object (closed wire, rectangle, sketch, face) or a face {object, sub}, copied into
    a Part::Feature as BIM_Reextrude does. An open line or a solid is refused: Arch makes nothing of it."""
    if isinstance(ref, dict):
        obj = bc.shaped(doc, ref["object"], path + ".object")
        face = bc.element(obj, ref["sub"], path, ("Face",))
        base = doc.addObject("Part::Feature", "Face")
        base.Shape = face
        return base
    obj = bc.shaped(doc, ref, path)
    shape = obj.Shape
    if shape.Solids:
        raise bc.invalid(path, "%r is a solid: give a closed profile, or one of its faces as {object, sub}"
                         % obj.Name)  # fmt: skip
    if not shape.Faces and not (shape.Wires and all(w.isClosed() for w in shape.Wires)):
        raise bc.invalid(path, "%r is an open line or wire: Arch makes a null structure on it. Use bim.beam for "
                         "two points, or give a closed profile" % obj.Name)  # fmt: skip
    return obj


def _slab(doc, params):
    """BIM_Slab: the profile extruded down by thickness (IfcType Slab)."""
    import Arch
    import FreeCAD as App

    thickness = bc.positive(params, "thickness")
    slab = Arch.makeStructure(_base(doc, params["base"], "params.base"), height=thickness, name=params.get("name"))
    slab.IfcType = "Slab"
    slab.Normal = App.Vector(0, 0, -1)
    return slab


def _structure(doc, params):
    import Arch

    if "base" in params and "profile" in params:
        raise bc.invalid("params.profile", "give a base (closed profile or face) or a profile preset, not both")
    if "base" not in params and "profile" not in params:
        raise bc.invalid("params.base", "give a base (closed profile or face) or a profile preset")
    if "placement" in params and ("base" in params or "path" in params):
        raise bc.invalid("params.placement", "the base or the path places the structure: leave placement out")
    if "path" in params:
        if "height" in params:
            raise bc.invalid("params.height", "the path gives the length: leave height out")
        if "base" in params:
            raise bc.invalid("params.path", "a path takes a profile preset, not a base")
        tool = bc.link(doc, params["path"], "params.path", "Edge")
        structure = Arch.makeStructure(_make_profile(params, "profile", "params.profile"), name=params.get("name"))
        structure.Profile = params["profile"]
        structure.Tool = tool
        structure.BasePerpendicularToTool = True  # without it the profile is extruded in its own plane: flat
        return structure
    if "height" not in params:
        raise bc.invalid("params.height", "give the extrusion height, mm > 0, or a path")
    height = bc.positive(params, "height")
    if "profile" in params:
        structure = Arch.makeStructure(_make_profile(params, "profile", "params.profile"), height=height,
                                       name=params.get("name"))  # fmt: skip
        structure.Profile = params["profile"]
        structure.Placement = bc.placement(doc, params)
        return structure
    return Arch.makeStructure(_base(doc, params["base"], "params.base"), height=height, name=params.get("name"))


def _with_base(tool, make):
    """A structure tool whose result also names its base object."""
    run = bc.run(tool, make, _HINT)

    def call(params):
        result = run(params)
        base = refs.find_document(params.get("document")).getObject(result["name"]).Base
        return dict(result, base=base.Name if base else None)

    return call


def _make_placed_profile(doc, params):
    profile = _make_profile(params, "preset", "params.preset")
    profile.Placement = bc.placement(doc, params)
    return profile


def _profile(params):
    """List the presets (no change), or make a profile from one."""
    from .. import executor

    presets = _presets()
    if "preset" in params:
        return executor.run_mutating("bim.profile", bc.run("bim.profile", _make_placed_profile, _HINT), params)
    categories = {}
    for preset in presets.values():
        categories[preset[1]] = categories.get(preset[1], 0) + 1
    if "category" not in params:
        return {"categories": categories}
    if params["category"] not in categories:
        raise bc.invalid("params.category", "unknown category %r; one of %s" % (params["category"],
                         ", ".join(sorted(categories))))  # fmt: skip
    return {"presets": [{"name": p[2], "category": p[1], "class": p[3], "dimensions": p[4:]}
                        for p in presets.values() if p[1] == params["category"]]}  # fmt: skip


def _precast(doc, params):
    import ArchPrecast

    sizes = {k: bc.positive(params, k) for k in ("length", "width", "height")}
    for key in (*_PRECAST_SIZES, *_PRECAST_COUNTS):
        if params.get(key, 0) < 0:
            raise bc.invalid("params." + key, "must be >= 0, got %s" % params[key])
    extra = {k.replace("_", ""): params[k] for k in (*_PRECAST_SIZES, *_PRECAST_COUNTS) if k in params}
    if params["type"] == "Slab":
        extra["slabtype"] = params.get("slab_type", "Champagne")
    precast = ArchPrecast.makePrecast(params["type"], **dict(sizes, **extra))
    if "name" in params:
        precast.Label = params["name"]
    precast.Placement = bc.placement(doc, params)
    return precast


def _structural_system(doc, params):
    import Arch

    structure = bc.shaped(doc, params["structure"], "params.structure")
    if bc.bim_type(structure) not in _HOSTS:
        raise bc.invalid("params.structure", "%r is a %s: give a structure (bim.column, bim.beam, bim.structure)"
                         % (structure.Name, bc.bim_type(structure)))  # fmt: skip
    return Arch.makeStructuralSystem([structure], _axes(doc, params["axes"], "params.axes", limits.COPIES), name=params.get("name"))


def _rebar_base(doc, params, host):
    """The bar's path: a wire or sketch object, or a sketch of ``points`` attached to ``face`` of the host."""
    import FreeCAD as App
    import Part

    if "path" in params:
        if "face" in params or "points" in params:
            raise bc.invalid("params.path", "give path, or face and points, not both")
        path = bc.shaped(doc, params["path"], "params.path")
        if path.Shape.Faces or not path.Shape.Edges:
            raise bc.invalid("params.path", "%r has faces or no edges: give an open wire or a sketch (a closed "
                             "Draft wire makes a face)" % path.Name)  # fmt: skip
        return path
    if "face" not in params:
        raise bc.invalid("params.path", "give path, or face and points")
    if len(params.get("points", [])) < 2:
        raise bc.invalid("params.points", "give at least two points on the face, global coordinates")
    refs.subelement(host, params["face"], "params.face", ("Face",))
    sketch = doc.addObject("Sketcher::SketchObject", "RebarSketch")
    sketch.AttachmentSupport = [(host, params["face"])]
    sketch.MapMode = "FlatFace"
    doc.recompute()
    inverse = sketch.Placement.inverse()
    local = []
    for i, point in enumerate(params["points"]):
        local.append(inverse.multVec(bc.vector(point, "params.points[%d]" % i)))
        if abs(local[-1].z) > 1e-6:
            raise bc.invalid("params.points[%d]" % i, "%s is %.6g mm off the plane of %s" % (point, local[-1].z,
                             params["face"]))  # fmt: skip
    for a, b in zip(local, local[1:]):
        sketch.addGeometry(Part.LineSegment(App.Vector(a.x, a.y, 0), App.Vector(b.x, b.y, 0)), False)
    return sketch


def _rebar(doc, params):
    import Arch

    host = bc.shaped(doc, params["host"], "params.host")
    if bc.bim_type(host) not in _HOSTS:
        raise bc.invalid("params.host", "%r is a %s: give a structure or precast element to host the rebar"
                         % (host.Name, bc.bim_type(host)))  # fmt: skip
    diameter = bc.positive(params, "diameter")
    if ("amount" in params) == ("spacing" in params):
        raise bc.invalid("params.spacing" if "amount" in params else "params.amount",
                         "give amount or spacing, not both" if "amount" in params else "give amount or spacing")
    if "amount" in params and params["amount"] < 1:
        raise bc.invalid("params.amount", "must be >= 1, got %s" % params["amount"])
    spacing = bc.positive(params, "spacing") if "spacing" in params else None
    base = _rebar_base(doc, params, host)
    rebar = Arch.makeRebar(host, base, diameter=diameter, amount=params.get("amount", 2), offset=params.get("offset"),
                           name=params.get("name"))  # fmt: skip
    if "offset_end" in params:
        rebar.OffsetEnd = params["offset_end"]
    if spacing:  # Arch spreads two bars over the whole span: fit as many as the spacing allows
        doc.recompute()
        gaps = limits.ratio(rebar.Spacing.Value, spacing) + 1e-9
        limits.within("params.spacing", gaps + 1, limits.REBARS, "bars", "give a larger spacing")
        rebar.Amount = int(gaps) + 1
    return rebar


def _rebar_report(params):
    result = bc.run("bim.rebar", _rebar, "A rebar needs a path inside its host. " + _HINT)(params)
    rebar = refs.find_document(params.get("document")).getObject(result["name"])
    return dict(result, bars=rebar.Amount, spacing=round(rebar.Spacing.Value, 6), host=rebar.Host.Name)


def _number(description):
    return {"type": "number", "description": description}


_POSITIVE = _number("mm > 0.")
_PLACED = {"name": bc.NAME_PARAM, "placement": bc.PLACEMENT_PARAM, "level": bc.LEVEL_PARAM}
_PRESET = {"type": "string", "description": "Profile preset name from bim.profile, e.g. HEA200."}
_POINT = {"type": "array", "items": {"type": "number"}, "description": "[x, y, z] global, mm."}
_BASE = dict(bc.ref_schema("Face", "Closed base: a closed wire, rectangle, sketch or face object, or one face."),
             description="Closed base: a closed wire, rectangle, sketch or face object by name or label, or one "
             "face {object, sub: Face6}. An open line is refused (use bim.beam).")  # fmt: skip

_TOOLS = (
    ("bim.column", bc.run("bim.column", _column, _HINT),
     ("BIM column (Arch structure, IfcType Column): a length x width section centred on its placement, or a "
      "profile preset, extruded up by height.", {"length": 300, "width": 300, "height": 3000,
                                                 "placement": {"position": [0, 0, 0]}}),
     bc.schema(["height"], dict(_PLACED, length=_number("Section along x, mm > 0."), width=_number(
               "Section along y, mm > 0."), height=_POSITIVE, profile=_PRESET))),  # fmt: skip
    ("bim.beam", bc.run("bim.beam", _beam, _HINT),
     ("BIM beam (IfcType Beam) between two points, as BIM_Beam: a width x height section, or a profile preset, "
      "upright; not vertical.", {"start": [0, 0, 3000], "end": [5000, 0, 3000], "width": 200, "height": 400}),
     bc.schema(["start", "end"], {"name": bc.NAME_PARAM, "level": bc.LEVEL_PARAM, "start": _POINT, "end": _POINT,
               "width": _number("Section width, mm > 0."), "height": _number("Section depth, mm > 0."),
               "profile": _PRESET})),  # fmt: skip
    ("bim.slab", _with_base("bim.slab", _slab),
     ("BIM slab (IfcType Slab) from a closed base, as BIM_Slab: extruded down by thickness, so its top is the "
      "base.", {"base": "Rectangle", "thickness": 200}),
     bc.schema(["base", "thickness"], {"name": bc.NAME_PARAM, "level": bc.LEVEL_PARAM, "base": _BASE,
                                       "thickness": _POSITIVE})),  # fmt: skip
    ("bim.structure", _with_base("bim.structure", _structure),
     ("Generic BIM structure: a closed base (or a face) extruded by height along its normal, or a profile preset "
      "extruded up by height or swept along a path (line or wire edges).", {"profile": "HEA200", "path": "Line"}),
     bc.schema([], dict(_PLACED, base=_BASE, profile=_PRESET, height=_number("Extrusion, mm > 0."),
               path=bc.ref_schema("Edge", "Path of a profile, its edges in order.")))),  # fmt: skip
    ("bim.profile", _profile,
     ("Steel and timber section presets of Arch (HEA, IPE, RHS, CHS...): no preset lists the categories, a "
      "category lists its presets and dimensions, a preset makes the 2D profile.",
      {"preset": "HEA200", "placement": {"position": [0, 0, 0]}}),
     bc.schema([], {"category": {"type": "string", "description": "e.g. HEA: list its presets."},
                    "preset": _PRESET, "placement": bc.PLACEMENT_PARAM})),
    ("bim.precast", bc.run("bim.precast", _precast, "A Slab needs width > 2 (height - base) / 3; Stairs need "
                           "riser_number, riser and tread. " + _HINT),
     ("BIM precast concrete element (ArchPrecast) of a type, length x width x height from its lower-left corner, "
      "with that type's optional details (mm or counts, >= 0).", {"type": "Beam", "length": 4000, "width": 300,
                                                                   "height": 500, "chamfer": 20}),
     bc.schema(["type", "length", "width", "height"], dict(
         _PLACED, type={"type": "string", "enum": list(_PRECAST)}, length=_POSITIVE, width=_POSITIVE,
         height=_POSITIVE, slab_type={"type": "string", "enum": ["Champagne", "Hat"], "description":
                                      "Slab section; default Champagne."},
         **{k: _number("mm >= 0.") for k in _PRECAST_SIZES},
         **{k: {"type": "integer", "maximum": most, "description": ">= 0."} for k, most in _PRECAST_COUNTS.items()}))),  # fmt: skip
    ("bim.structural_system", bc.run("bim.structural_system", _structural_system, _HINT),
     ("BIM structural system: a structure repeated at the intersections of axes (at the axis starts with one).",
      {"structure": "Column", "axes": ["Axis", "Axis001"]}),
     bc.schema(["structure", "axes"], {"name": bc.NAME_PARAM, "level": bc.LEVEL_PARAM, "structure": {"type":
               "string", "description": "Name or label of the structure."}, "axes": {"type": "array", "items":
               {"type": "string"}, "description": "bim.axis names, >= 1."}})),  # fmt: skip
    ("bim.rebar", _rebar_report,
     ("Arch rebar in a host structure: a bar along path (open wire or sketch) or along points on a face of the "
      "host, repeated amount times, or every spacing mm, across the host, with offset cover at both ends. Reports "
      "bars and spacing.", {"host": "Column", "face": "Face6", "points": [[-150, -150, 3000], [150, -150, 3000]],
                            "diameter": 12, "amount": 5, "offset": 50}),
     bc.schema(["host", "diameter"], {"name": bc.NAME_PARAM, "host": {"type": "string", "description": "Name or "
               "label of the structure."}, "path": {"type": "string", "description": "Open wire or sketch."},
               "face": {"type": "string", "description": "Face of the host, e.g. Face6."}, "points": {"type":
               "array", "items": _POINT, "description": "On face, global, >= 2."}, "diameter": _POSITIVE,
               "amount": {"type": "integer", "maximum": limits.REBARS, "description": "Bars, >= 1."}, "spacing": _POSITIVE, "offset":
               _number("Cover at both ends, mm; default Arch's."), "offset_end": _number("End cover, mm.")})),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=tool_id != "bim.profile")
