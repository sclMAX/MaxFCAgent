# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): walls, windows and doors (T2, S4, S5).

Windows and doors come from an ArchWindowPresets preset, whose part sizes default to the BIM window dialog's (N4),
or from a closed sketch or wire with window parts. Hosted in walls, they must cut each host: a host that loses no
volume is refused. Coordinates are global; ``level`` only parents (N5)."""

import FreeCAD as App

from .. import refs
from . import bim_common as bc
from . import limits
from .partdesign import _with_example

_HINT = "Check the parameters in the tool doc."
_ALIGN = ("Center", "Left", "Right")
_HOSTS = ("Wall", "Structure", "Roof")  # BimWindow's ALLOWEDHOSTS
_DOORS = ("Simple door", "Sliding door", "Glass door")
# The BIM window dialog's defaults (draftutils.params Window*/Door*), and what each size is.
_SIZES = (
    ("width", 1000, 1000, "Overall width, mm > 0."),
    ("height", 1000, 2100, "Overall height, mm > 0."),
    ("h1", 50, 50, "Width of the outer frame in the window plane, mm > 0."),
    ("h2", 50, 50, "Width of the inner (sash) frame, mm > 0."),
    ("h3", 50, 50, "Height of the lower rail where a preset has one (Glass door), mm > 0."),
    ("w1", 100, 100, "Depth of the outer frame, mm > 0."),
    ("w2", 50, 50, "Depth of the inner frame and panels, mm > 0."),
    ("o1", 0, 0, "Offset of the outer frame along the window normal, mm."),
    ("o2", 50, 50, "Offset of the inner frame along the window normal, mm."),
)  # fmt: skip
_UPRIGHT = App.Rotation(App.Vector(1, 0, 0), 90)  # the preset sketch stands in the XZ plane, as BimWindow puts it


def _presets():
    from ArchWindowPresets import WindowPresets

    return WindowPresets


def _ifc_type(preset):
    return "Door" if preset in _DOORS else "Opening Element" if preset == "Opening only" else "Window"


def _wall(doc, params):
    import Arch

    if "base" in params:
        base = bc.shaped(doc, params["base"], "params.base")
        for key in ("length", "placement"):
            if key in params:
                raise bc.invalid("params." + key, "only for a wall without base: the base sets it")
    elif "length" not in params:
        raise bc.invalid("params.length", "give a base (line, wire, sketch, face) or the length of a wall without "
                         "base")  # fmt: skip
    sizes = {key: bc.positive(params, key) for key in ("length", "width", "height") if key in params}
    wall = Arch.makeWall(base if "base" in params else None, align=params.get("align"), offset=params.get("offset"),
                         name=params.get("name"), **sizes)  # fmt: skip
    if "base" not in params:
        wall.Placement = bc.placement(doc, params)
    return wall


def _walls(doc, params):
    """bim.join_walls: Arch.joinWalls with delete, as Arch_MergeWalls; the first wall is kept."""
    import Arch
    import ArchWall

    walls = []
    for i, ref in enumerate(params["walls"]):
        path = "params.walls[%d]" % i
        wall = bc.source(doc, ref, path)
        base = getattr(wall, "Base", None)
        if bc.bim_type(wall) != "Wall" or base is None or base.Shape.isNull() or base.Shape.Faces:
            raise bc.invalid(path, "%r is not a wall on a line, wire or sketch (bim.wall with a base): only those "
                             "join" % wall.Name)  # fmt: skip
        walls.append(wall)
    if len(walls) < 2 or len(set(walls)) < len(walls):
        raise bc.invalid("params.walls", "give two or more different walls")
    if not ArchWall.areSameWallTypes(walls):
        raise bc.invalid("params.walls", "the walls must have the same width, height and align")
    removed = [w.Name for w in walls[1:]]
    joined = Arch.joinWalls(walls[1:] + walls[:1], delete=True)  # joinWalls keeps the last wall of its list
    return joined, removed


def _join(params):
    doc = refs.find_document(params.get("document"))
    with bc.active(doc):
        joined, removed = _walls(doc, params)
        return dict(bc.created(joined, "bim.join_walls", _HINT), removed=removed)


def _curtain_wall(doc, params):
    import Arch

    base = bc.shaped(doc, params["base"], "params.base")
    limits.within("params.vertical_sections", params.get("vertical_sections", 1) * params.get("horizontal_sections", 1),
                  limits.PANELS, "panels", "give fewer sections, or split the wall")  # fmt: skip
    wall = Arch.makeCurtainWall(base, name=params.get("name"))
    if "height" in params:
        wall.Height = bc.positive(params, "height")
    for key in ("vertical_sections", "horizontal_sections"):
        if key in params:
            if params[key] < 1:
                raise bc.invalid("params." + key, "must be >= 1, got %s" % params[key])
            setattr(wall, key.title().replace("_", ""), params[key])
    return wall


def _cut_plane(params):
    """ArchCutPlane.cutComponentwithPlane with the reference face as a Part.Face (L2)."""
    import ArchCutPlane

    doc = refs.find_document(params.get("document"))
    with bc.active(doc):
        obj = bc.shaped(doc, params["object"], "params.object")
        if not hasattr(obj, "Subtractions"):
            raise bc.invalid("params.object", "%r is a %s, not a BIM component (wall, structure, ...)"
                             % (obj.Name, bc.bim_type(obj)))  # fmt: skip
        plane = bc.shaped(doc, params["plane"]["object"], "params.plane.object")
        face = bc.element(plane, params["plane"]["sub"], "params.plane", ("Face",))
        before, subtractions = obj.Shape.Volume, list(obj.Subtractions)
        ArchCutPlane.cutComponentwithPlane(obj, face, 1 if params.get("remove") == "front" else 0)
        doc.recompute()
        added = [o for o in obj.Subtractions if o not in subtractions]
        if not added or obj.Shape.isNull() or obj.Shape.Volume >= before - 1e-6:
            raise bc.invalid("params.plane", "%s of %s does not cut %r" % (params["plane"]["sub"], plane.Name,
                             obj.Name))  # fmt: skip
        result = bc.created(obj, "bim.cut_plane", _HINT)
        return dict(result, cut_volume=added[0].Name, removed_volume=before - obj.Shape.Volume)


def _debase(params):
    import Arch

    doc = refs.find_document(params.get("document"))
    with bc.active(doc):
        wall = bc.source(doc, params["wall"], "params.wall")
        if not Arch.is_debasable(wall):
            raise bc.invalid("params.wall", "%r is not a wall on a single straight line: only those debase"
                             % wall.Name)  # fmt: skip
        if not Arch.debaseWall(wall):
            raise bc.ToolError(bc.EXECUTION_ERROR, "bim.debase: Arch could not debase %r" % wall.Name, {})
        return bc.created(wall, "bim.debase", _HINT)


def _parts(params):
    """WindowParts, five strings per part, from the ``parts`` objects."""
    flat = []
    for i, part in enumerate(params["parts"]):
        if part.get("thickness", 1) <= 0:
            raise bc.invalid("params.parts[%d].thickness" % i, "must be > 0, got %s" % part["thickness"])
        flat += [part["name"], part["type"], part["wires"], str(part.get("thickness", 1)), str(part.get("offset", 0))]
    return flat


def _hosts(doc, params):
    found = []
    for i, ref in enumerate(params.get("hosts", [])):
        host = bc.shaped(doc, ref, "params.hosts[%d]" % i)
        if bc.bim_type(host) not in _HOSTS:
            raise bc.invalid("params.hosts[%d]" % i, "%r is a %s; a window or door goes in a %s"
                             % (host.Name, bc.bim_type(host), ", ".join(_HOSTS)))  # fmt: skip
        found.append(host)
    return found


def _opening(door, removed):
    def make(doc, params):
        """A window or door from a preset or a closed base; hosted, each host must lose volume."""
        import Arch
        import ArchWindowPresets

        hosts = _hosts(doc, params)
        sizes = [key for key, *_ in _SIZES if key in params]
        if "base" in params:
            if "preset" in params or "placement" in params:
                raise bc.invalid("params.base", "give a base or a preset with its placement, not both")
            if sizes:
                raise bc.invalid("params." + sizes[0], "sizes are for a preset; a base keeps its own")
            base = bc.shaped(doc, params["base"], "params.base")
            if not any(wire.isClosed() for wire in base.Shape.Wires):
                raise bc.invalid("params.base", "%r has no closed wire: a window needs one" % base.Name)
            obj = Arch.makeWindow(base, parts=_parts(params) if "parts" in params else None, name=params.get("name"))
            if door:
                obj.IfcType = "Door"
        else:
            if "preset" not in params:
                raise bc.invalid("params.preset", "give a preset or a closed base: a window without one has no shape")
            if "parts" in params:
                raise bc.invalid("params.parts", "parts are for a base; a preset makes its own")
            if (params["preset"] in _DOORS) != door:
                raise bc.invalid("params.preset", "%r is a %s preset: use %s" % (params["preset"], "door" if door
                                 else "window", "bim.window" if door else "bim.door"))  # fmt: skip
            if params["preset"] == "Opening only" and not hosts:
                raise bc.invalid("params.hosts", "an opening only has no shape of its own: give the walls it cuts")
            values = {key: params.get(key, door_default if door else default)
                      for key, default, door_default, _ in _SIZES}  # fmt: skip
            for key, *_ in _SIZES[:7]:
                if values[key] <= 0:  # makeWindowPreset aborts on a zero size (L2)
                    raise bc.invalid("params." + key, "must be > 0, got %s" % values[key])
            where = bc.placement(doc, params)
            obj = ArchWindowPresets.makeWindowPreset(params["preset"], placement=App.Placement(where.Base,
                                                     where.Rotation * _UPRIGHT), **values)  # fmt: skip
            if obj is not None and "name" in params:
                obj.Label = params["name"]
        if obj is None or not hosts:
            return obj
        doc.recompute()
        before = [host.Shape.Volume for host in hosts]
        obj.Hosts = hosts
        doc.recompute()
        for i, (host, volume) in enumerate(zip(hosts, before)):
            if host.Shape.isNull() or host.Shape.Volume >= volume - 1e-6:
                raise bc.invalid("params.hosts[%d]" % i, "the opening does not cross %r: place it in the wall"
                                 % host.Name)  # fmt: skip
            removed.append({"name": host.Name, "removed_volume": volume - host.Shape.Volume})
        return obj

    return make


def _window_tool(door):
    """bim.window or bim.door; an Opening only preset has no shape of its own, so it is not refused for it."""
    tool = "bim.door" if door else "bim.window"

    def call(params):
        removed = []
        result = bc.run(tool, _opening(door, removed), _HINT, shape=params.get("preset") != "Opening only")(params)
        return dict(result, hosts=removed) if removed else result

    return call


def _window_presets(params):
    return {"presets": [{"name": name, "tool": "bim.door" if name in _DOORS else "bim.window",
                         "ifc_type": _ifc_type(name)} for name in _presets()],
            "parameters": {key: {"default": default, "door_default": door_default, "description": text}
                           for key, default, door_default, text in _SIZES}}  # fmt: skip


def _ref(description):
    return {"type": "string", "description": description}


_POSITIVE = {"type": "number", "description": "mm > 0; default Arch's preference."}
_SECTIONS = {"type": "integer", "description": ">= 1; default 1."}
_PART = {"type": "object", "additionalProperties": False, "required": ["name", "type", "wires"], "properties": {
    "name": {"type": "string"}, "type": {"type": "string", "enum": ["Frame", "Solid panel", "Glass panel", "Louvre"]},
    "wires": {"type": "string", "description": "Wires of the base, e.g. Wire0 or Wire0,Wire1 (Wire1 cut out)."},
    "thickness": {"type": "number", "description": "mm > 0; default 1."},
    "offset": {"type": "number", "description": "Along the normal, mm; default 0."}}}  # fmt: skip


def _opening_schema(presets):
    sizes = {key: {"type": "number", "description": "%s Default %s." % (text, door if presets == _DOORS else default)}
             for key, default, door, text in _SIZES}  # fmt: skip
    return bc.schema([], dict(sizes, name=bc.NAME_PARAM, level=bc.LEVEL_PARAM, preset={"type": "string", "enum": list(
        presets), "description": "A preset (bim.window_presets). Not with base."}, base=_ref(
        "Name or label of a closed sketch or wire to build it on, in its own placement. Not with preset."),
        parts={"type": "array", "items": _PART, "description": "Window parts of a base; default one 1 mm panel."},
        hosts={"type": "array", "items": {"type": "string"}, "description": "Walls, structures or roofs it cuts."},
        placement=dict(bc.PLACEMENT_PARAM, description="Of a preset: position is its lower left corner, global; "
                       "unturned it stands in the XZ plane, width along x, height along z. Put it in the wall.")))


_WINDOWS = ("Fixed", "Open 1-pane", "Open 2-pane", "Sash 2-pane", "Sliding 2-pane", "Sliding 4-pane", "Awning",
            "Opening only")  # fmt: skip

_TOOLS = (
    ("bim.wall", bc.run("bim.wall", _wall, _HINT),
     ("BIM wall (Arch.makeWall) on a base line, wire, sketch or face, or without base along x from its placement "
      "with a length; width, height, alignment and offset.", {"base": "Line", "width": 200, "height": 3000,
                                                               "align": "Left"}),
     bc.schema([], {"base": _ref("Name or label of a line, wire, sketch or face. Not with length."),
                    "length": dict(_POSITIVE, description="Of a wall without base, mm > 0."), "width": _POSITIVE,
                    "height": _POSITIVE, "align": {"type": "string", "enum": list(_ALIGN),
                    "description": "Side of the base the wall grows to; default Arch's (Center)."},
                    "offset": {"type": "number", "description": "From the base, mm; default 0."},
                    "placement": dict(bc.PLACEMENT_PARAM, description="Of a wall without base: the middle of its "
                                      "bottom centre line."), "name": bc.NAME_PARAM, "level": bc.LEVEL_PARAM})),
    ("bim.join_walls", _join,
     ("Join (merge) BIM walls on lines into the first one, as Arch_MergeWalls: the others are deleted, their hosted "
      "windows move to it. Same width, height and align.", {"walls": ["Wall", "Wall001"]}),
     bc.schema(["walls"], {"walls": {"type": "array", "items": {"type": "string"}, "description": "Names, >= 2."}})),
    ("bim.curtain_wall", bc.run("bim.curtain_wall", _curtain_wall, _HINT),
     ("BIM curtain wall of mullions and glass panels on a line, wire or face.",
      {"base": "Line", "height": 3000, "vertical_sections": 4}),
     bc.schema(["base"], {"base": _ref("Name or label of a line, wire or face."), "height": _POSITIVE,
                          "vertical_sections": _SECTIONS, "horizontal_sections": _SECTIONS, "name": bc.NAME_PARAM,
                          "level": bc.LEVEL_PARAM})),  # fmt: skip
    ("bim.cut_plane", _cut_plane,
     ("Cut a BIM wall or structure with a plane (Arch_CutPlane): the side of a reference face is subtracted.",
      {"object": "Wall", "plane": {"object": "Plane", "sub": "Face1"}, "remove": "front"}),
     bc.schema(["object", "plane"], {"object": _ref("Name or label of the wall or structure."),
               "plane": dict(bc.SUB_REF, description="A planar reference face {object, sub}."),
               "remove": {"type": "string", "enum": ["behind", "front"], "description": "Side of the face normal "
                          "cut away; default behind."}})),  # fmt: skip
    ("bim.debase", _debase,
     ("Debase a BIM wall on one straight line: it keeps its shape and placement, driven by its own length.",
      {"wall": "Wall"}), bc.schema(["wall"], {"wall": _ref("Name or label of the wall.")})),
    ("bim.window", _window_tool(False),
     ("BIM window from a preset (sizes default to the BIM dialog's) or a closed sketch with window parts, hosted in "
      "walls it cuts.", {"preset": "Open 1-pane", "width": 1000, "height": 1200, "hosts": ["Wall"],
                         "placement": {"position": [500, 0, 900]}}),
     _opening_schema(_WINDOWS)),
    ("bim.door", _window_tool(True),
     ("BIM door from a preset (sizes default to the BIM dialog's, 1000 x 2100) or a closed sketch, hosted in walls "
      "it cuts.", {"preset": "Simple door", "hosts": ["Wall"], "placement": {"position": [500, 0, 0]}}),
     _opening_schema(_DOORS)),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
    registry.register("bim.window_presets", _with_example(
        "List the BIM window and door presets, their tool and IfcType, and the size parameters with defaults.", {}),
        {"type": "object", "additionalProperties": False, "properties": {}}, _window_presets)
