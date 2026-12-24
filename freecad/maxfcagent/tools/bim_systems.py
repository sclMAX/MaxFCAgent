# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): pipes and their connectors, panels, panel cuts and sheets, nesting, frames,
trusses and fences (T5, S9).

Coordinates are global (N5). Panel cuts and sheets are made as faces, so ``bim.nest`` (ArchNesting, headless) can
place the cuts in a sheet."""

from .. import refs
from ..errors import EXECUTION_ERROR, ToolError
from . import bim_common as bc
from .bim_structure import _presets
from .limits import BIM_PARTS
from .partdesign import _with_example

_HINT = "Check the parameters in the tool doc."
_TRUSS_SIZES = ("height_start", "height_end", "strut_width", "strut_height", "rod_size")


def _camel(key):
    return "".join(part.capitalize() for part in key.split("_"))


def _flat(doc, ref, path, what):
    """An object without solids: a 2D outline, a line or wire."""
    obj = bc.shaped(doc, ref, path)
    if obj.Shape.Solids:
        raise bc.invalid(path, "%r is a solid: give %s" % (obj.Name, what))
    return obj


def _closed(doc, ref, path, what):
    """A closed flat profile: faces, or closed wires only."""
    obj = _flat(doc, ref, path, what)
    shape = obj.Shape
    if not shape.Faces and not (shape.Wires and all(w.isClosed() for w in shape.Wires)):
        raise bc.invalid(path, "%r is open: give %s" % (obj.Name, what))
    return obj


def _section(doc, ref, path):
    """A pipe or frame section: a profile preset (made here) or a closed 2D object (rectangle, sketch, profile)."""
    import Arch

    preset = _presets().get(ref)
    if preset is not None:
        return Arch.makeProfile(preset)
    obj = _closed(doc, ref, path, "a closed 2D profile (rectangle, sketch, bim.profile) or a profile preset")
    if not obj.getLinkedObject().isDerivedFrom("Part::Part2DObject"):
        raise bc.invalid(path, "%r is a %s: Arch takes a 2D object (rectangle, circle, sketch, bim.profile)"
                         % (obj.Name, obj.TypeId))  # fmt: skip
    return obj


def _pipe(doc, params):
    import Arch

    if ("base" in params) == ("length" in params):
        raise bc.invalid("params.base", "give base (an open line or wire) or length, not both"
                         if "base" in params else "give base (an open line or wire) or length")  # fmt: skip
    if ("diameter" in params) == ("profile" in params):
        raise bc.invalid("params.diameter", "give diameter or profile, not both" if "profile" in params
                         else "give diameter, mm > 0, or a closed profile")  # fmt: skip
    if "base" in params and "placement" in params:
        raise bc.invalid("params.placement", "the base places the pipe: leave placement out")
    base = None
    if "base" in params:
        base = bc.shaped(doc, params["base"], "params.base")
        wires = base.Shape.Wires
        if base.Shape.Faces or len(wires) != 1 or wires[0].isClosed():
            raise bc.invalid("params.base", "%r is not one open line or wire" % base.Name)
    diameter = bc.positive(params, "diameter") if "diameter" in params else 0
    if "wall_thickness" in params:
        if not diameter:
            raise bc.invalid("params.wall_thickness", "a profile gives the section: leave wall_thickness out")
        if not 0 < params["wall_thickness"] < diameter / 2:
            raise bc.invalid("params.wall_thickness", "must be > 0 and < diameter / 2, got %s"
                             % params["wall_thickness"])  # fmt: skip
    pipe = Arch.makePipe(base, diameter=diameter, length=bc.positive(params, "length") if base is None else 0,
                         placement=None if base else bc.placement(doc, params), name=params.get("name"))  # fmt: skip
    if "profile" in params:
        pipe.Profile = _section(doc, params["profile"], "params.profile")
    pipe.WallThickness = params.get("wall_thickness", 0)
    return pipe


def _connector(doc, params):
    import Arch

    if not 2 <= len(params["pipes"]) <= 3:
        raise bc.invalid("params.pipes", "give 2 pipes (a corner) or 3 (a tee)")
    pipes = []
    for i, ref in enumerate(params["pipes"]):
        pipes.append(bc.shaped(doc, ref, "params.pipes[%d]" % i))
        if bc.bim_type(pipes[-1]) != "Pipe":
            raise bc.invalid("params.pipes[%d]" % i, "%r is a %s, not a bim.pipe" % (ref, bc.bim_type(pipes[-1])))
    radius = bc.positive(params, "radius") if "radius" in params else 0
    return Arch.makePipeConnector(pipes, radius=radius, name=params.get("name"))


def _panel(doc, params):
    import Arch

    thickness = bc.positive(params, "thickness")
    if "base" in params:
        if "length" in params or "width" in params or "placement" in params:
            raise bc.invalid("params.base", "give base, or length and width (and placement), not both")
        base = _closed(doc, params["base"], "params.base", "a closed profile (rectangle, closed wire, sketch)")
        return Arch.makePanel(base, thickness=thickness, name=params.get("name"))
    for key in ("length", "width"):
        if key not in params:
            raise bc.invalid("params." + key, "give length and width, or a closed base")
    panel = Arch.makePanel(length=bc.positive(params, "length"), width=bc.positive(params, "width"),
                           thickness=thickness, name=params.get("name"))  # fmt: skip
    panel.Placement = bc.placement(doc, params)  # makePanel ignores its placement argument (26.3)
    return panel


def _panel_cut(doc, params):
    import Arch

    panel = bc.shaped(doc, params["panel"], "params.panel")
    if bc.bim_type(panel) != "Panel":
        raise bc.invalid("params.panel", "%r is a %s, not a bim.panel" % (panel.Name, bc.bim_type(panel)))
    cut = Arch.makePanelCut(panel, name=params.get("name"))
    cut.MakeFace = params.get("make_face", True)
    return cut


def _panel_sheet(doc, params):
    import Arch

    size = (bc.positive(params, "width"), bc.positive(params, "height"))
    cuts = [_flat(doc, ref, "params.cuts[%d]" % i, "a panel cut or a 2D outline")
            for i, ref in enumerate(params["cuts"])]  # fmt: skip
    sheet = Arch.makePanelSheet(cuts, name=params.get("name"))
    sheet.Width, sheet.Height = size
    sheet.MakeFace = True  # a face, so bim.nest takes the sheet as its container
    sheet.Placement = bc.placement(doc, params)
    return sheet


def _nest(params):
    """ArchNesting.Nester as Arch_Nest's dialog runs it, without the GUI: it moves the objects into the container."""
    import ArchNesting

    doc = refs.find_document(params.get("document"))
    container = bc.shaped(doc, params["container"], "params.container")
    if len(container.Shape.Faces) != 1:
        raise bc.invalid("params.container", "%r has %d faces: give one face (a bim.panel_sheet, a filled "
                         "rectangle)" % (container.Name, len(container.Shape.Faces)))  # fmt: skip
    if not params["objects"]:
        raise bc.invalid("params.objects", "give at least one object to nest")
    objects = []
    for i, ref in enumerate(params["objects"]):
        objects.append(bc.shaped(doc, ref, "params.objects[%d]" % i))
        if len(objects[-1].Shape.Faces) != 1:
            raise bc.invalid("params.objects[%d]" % i, "%r has %d faces: nest one-face objects (a bim.panel_cut "
                             "of a panel with a base)" % (ref, len(objects[-1].Shape.Faces)))  # fmt: skip
    nester = ArchNesting.Nester(container.Shape.Faces[0])
    nester.addObjects(objects)
    sheets = nester.run()
    if not sheets:
        raise ToolError(EXECUTION_ERROR, "bim.nest: ArchNesting placed nothing: a piece is larger than the "
                        "container or not in its plane, so nothing was moved", {})  # fmt: skip
    nester.apply()
    return {"sheets": len(sheets), "placed": [nester.objects[face[0]].Name for sheet in sheets for face in sheet]}


def _frame(doc, params):
    import Arch

    base = _flat(doc, params["base"], "params.base", "a line, wire or sketch whose edges carry the profile")
    if not base.Shape.Edges:
        raise bc.invalid("params.base", "%r has no edges" % base.Name)
    return Arch.makeFrame(base, _section(doc, params["profile"], "params.profile"), name=params.get("name"))


def _truss(doc, params):
    import Arch

    base = bc.shaped(doc, params["base"], "params.base")
    if len(base.Shape.Edges) != 1 or len(base.Shape.Vertexes) != 2:
        raise bc.invalid("params.base", "%r is not one straight line" % base.Name)
    sizes = {key: bc.positive(params, key) for key in _TRUSS_SIZES if key in params}
    if params.get("rod_sections", 1) < 1:
        raise bc.invalid("params.rod_sections", "must be >= 1, got %s" % params["rod_sections"])
    truss = Arch.makeTruss(base, name=params.get("name"))
    for key in _TRUSS_SIZES + ("rod_sections", "rod_type", "rod_mode"):
        if key in params:
            setattr(truss, _camel(key), sizes.get(key, params[key]))
    return truss


def _fence(doc, params):
    import Arch

    parts = []
    for key in ("section", "post"):
        parts.append(bc.shaped(doc, params[key], "params." + key))
        if not parts[-1].Shape.Solids:
            raise bc.invalid("params." + key, "%r is not a solid" % parts[-1].Name)
    path = _flat(doc, params["path"], "params.path", "a line or wire")
    if path.Shape.Faces or not path.Shape.Edges:
        raise bc.invalid("params.path", "%r is not a line or wire" % path.Name)
    fence = Arch.makeFence(parts[0], parts[1], path)
    if "name" in params:
        fence.Label = params["name"]
    return fence


def _reported(tool, make, hint, extra):
    """``bc.run`` plus ``extra(obj)`` in the result."""
    run = bc.run(tool, make, hint)

    def call(params):
        result = run(params)
        # Audited: ``extra`` is this function's argument, not Django's QuerySet.extra; no SQL here (added nosec B610)
        return dict(result, **extra(refs.find_document(params.get("document")).getObject(result["name"])))  # nosec B610

    return call


def _number(description):
    return {"type": "number", "description": description}


def _names(description):
    return {"type": "array", "items": {"type": "string"}, "description": description}


_OBJECT = {"type": "string", "description": "Name or label."}
_POSITIVE = _number("mm > 0.")
_NAMED = {"name": bc.NAME_PARAM, "level": bc.LEVEL_PARAM}
_SECTION = {"type": "string", "description": "Profile preset from bim.profile (e.g. HEA100), or the name or label "
            "of a closed 2D object (rectangle, circle, sketch)."}  # fmt: skip

_TOOLS = (
    ("bim.pipe", _reported("bim.pipe", _pipe, _HINT, lambda o: {"length": o.Length.Value}),
     ("BIM pipe segment (Arch pipe, IfcType Pipe Segment, plumbing or duct run): a round tube of diameter, hollow "
      "with wall_thickness, or a closed profile, along an open line or wire, or by length up z from its placement.",
      {"base": "Wire", "diameter": 100, "wall_thickness": 5}),
     bc.schema([], dict(_NAMED, base=_OBJECT, length=_POSITIVE, diameter=_POSITIVE, wall_thickness=_number(
         "Hollow tube wall, 0 < mm < diameter / 2."), profile=_SECTION, placement=bc.PLACEMENT_PARAM))),
    ("bim.pipe_connector", _reported("bim.pipe_connector", _connector, "The pipes must share an end point; two "
                                     "must not be aligned, of three two must be. " + _HINT,
                                     lambda o: {"connector_type": o.ConnectorType, "radius": o.Radius.Value}),
     ("BIM pipe fitting joining pipes at their shared end: 2 pipes give a bent Corner elbow, 3 a Tee; each pipe is "
      "shortened by the radius.", {"pipes": ["Pipe", "Pipe001"], "radius": 100}),
     bc.schema(["pipes"], dict(_NAMED, pipes=_names("2 or 3 bim.pipe names."), radius=_number(
         "Bend radius, mm > 0; default the largest pipe size.")))),
    ("bim.panel", bc.run("bim.panel", _panel, _HINT),
     ("BIM panel (Arch panel, IfcType Plate: plywood, sheet, board): a closed profile, or length x width centred "
      "on its placement, extruded by thickness.", {"length": 2440, "width": 1220, "thickness": 18}),
     bc.schema(["thickness"], dict(_NAMED, base=_OBJECT, length=_POSITIVE, width=_POSITIVE, thickness=_POSITIVE,
                                   placement=bc.PLACEMENT_PARAM))),
    ("bim.panel_cut", bc.run("bim.panel_cut", _panel_cut, _HINT),
     ("Flat 2D cut outline of a BIM panel, centred on the origin, for a panel sheet and nesting; a filled face "
      "unless make_face is false (a panel by size gives only its outline).", {"panel": "Panel"}),
     bc.schema(["panel"], {"name": bc.NAME_PARAM, "panel": _OBJECT, "make_face": {"type": "boolean"}})),
    ("bim.panel_sheet", _reported("bim.panel_sheet", _panel_sheet, _HINT, lambda o: {"fill_ratio": o.FillRatio}),
     ("BIM panel sheet: a width x height stock board centred on its placement, filled, grouping panel cuts; "
      "reports the fill ratio in %.", {"cuts": ["PanelCut", "PanelCut001"], "width": 2440, "height": 1220}),
     bc.schema(["cuts", "width", "height"], {"name": bc.NAME_PARAM, "cuts": _names("Panel cuts or 2D outlines."),
               "width": _POSITIVE, "height": _POSITIVE, "placement": bc.PLACEMENT_PARAM})),  # fmt: skip
    ("bim.nest", _nest,
     ("Nest one-face pieces (panel cuts) into a one-face container (a panel sheet) with ArchNesting, turning them "
      "0/90/180/270; moves the pieces, overflow sheets to the right.", {"container": "PanelSheet", "objects":
                                                                        ["PanelCut", "PanelCut001"]}),
     bc.schema(["container", "objects"], {"container": _OBJECT, "objects": _names("One-face pieces, >= 1.")})),
    ("bim.frame", bc.run("bim.frame", _frame, _HINT),
     ("BIM frame (Arch frame): a profile swept along every edge of a base line, wire or sketch, as for "
      "window frames, railings or trusses of members.", {"base": "Wire", "profile": "HEA100"}),
     bc.schema(["base", "profile"], dict(_NAMED, base=_OBJECT, profile=_SECTION))),
    ("bim.truss", bc.run("bim.truss", _truss, _HINT),
     ("BIM truss (Arch truss, a lattice girder) on a straight line: top and bottom struts with rods between, "
      "rising from height_start to height_end; Arch's defaults are tiny (100/200 mm).",
      {"base": "Line", "height_start": 500, "height_end": 1000, "strut_width": 60, "strut_height": 80,
       "rod_size": 20, "rod_sections": 4}),
     bc.schema(["base"], dict(_NAMED, base=_OBJECT, rod_sections={"type": "integer", "maximum": BIM_PARTS, "description": "Rod bays, >= "
               "1."}, rod_type={"type": "string", "enum": ["Round", "Square"]}, rod_mode={"type": "string", "enum": [
               "/|/|/|", "/\\/\\/\\", "/|\\|/|\\"]}, **{k: _POSITIVE for k in _TRUSS_SIZES}))),  # fmt: skip
    ("bim.fence", _reported("bim.fence", _fence, _HINT, lambda o: {"sections": o.NumberOfSections,
                                                                    "posts": o.NumberOfPosts}),
     ("BIM fence (Arch fence): solid section and post objects, both drawn from x = 0 along x, repeated along a path "
      "line or wire; reports the sections and posts.", {"section": "Section", "post": "Post", "path": "Wire"}),
     bc.schema(["section", "post", "path"], dict(_NAMED, section=_OBJECT, post=_OBJECT, path=_OBJECT))),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
