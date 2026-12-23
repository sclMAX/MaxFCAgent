# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): spatial structure, components, axes and grids (T1, S3).

Spatial objects (project, site, building, level, building part, axis system) may have an empty shape: they are
reported, not refused. ``parent`` only puts the new object in a container; coordinates stay global (N5)."""

import FreeCAD as App

from .. import refs
from . import bim_common as bc
from . import limits
from .partdesign import _with_example

_HINT = "Check the parameters in the tool doc."
_OVERHANG = 1000  # mm each axis of a project_setup grid runs past the outer axes of the other direction


def _spatial(tool, make):
    """A spatial tool: ``make(doc, params)``, put in ``params["parent"]`` if given; an empty shape is reported."""

    def run(doc, params):
        obj = make(doc, params)
        if "parent" in params:
            bc.parent(doc, obj, params["parent"], "params.parent")
        return obj

    return bc.run(tool, run, _HINT, shape=False)


def _project(doc, params):
    import Arch

    return Arch.makeProject(name=params.get("name"))


def _site(doc, params):
    import Arch

    site = Arch.makeSite(name=params.get("name"))
    site.Placement = bc.placement(doc, params)
    return site


def _building(doc, params):
    import Arch

    building = Arch.makeBuilding(name=params.get("name"))
    building.Placement = bc.placement(doc, params)
    return building


def _level(doc, params):
    import Arch

    level = Arch.makeFloor(name=params.get("name"))
    level.Placement = App.Placement(App.Vector(0, 0, params.get("elevation", 0)), App.Rotation())
    if "height" in params:
        level.Height = bc.positive(params, "height")
    return level


def _building_part(doc, params):
    import Arch

    part = Arch.makeBuildingPart(name=params.get("name"))
    if "ifc_type" in params:
        types = part.getEnumerationsOfProperty("IfcType")
        if params["ifc_type"] not in types:
            raise bc.invalid("params.ifc_type", "unknown IfcType %r; e.g. %s" % (params["ifc_type"],
                             ", ".join(t for t in types if "Element" in t or "Building" in t)))  # fmt: skip
        part.IfcType = params["ifc_type"]
    part.Placement = bc.placement(doc, params)
    if "height" in params:
        part.Height = bc.positive(params, "height")
    return part


def _axis(doc, params):
    import Arch

    if params["count"] < 1:
        raise bc.invalid("params.count", "must be >= 1, got %s" % params["count"])
    axis = Arch.makeAxis(params["count"], bc.positive(params, "spacing"), name=params.get("name"))
    if "length" in params:
        axis.Length = bc.positive(params, "length")
    axis.Placement = bc.placement(doc, params)
    return axis


def _axes(doc, refs_, path, limit=None):
    """The axes; their crossings are at most ``limit``, AXIS_POINTS unless given."""
    found, crossings = [], 1
    for i, ref in enumerate(refs_):
        obj = bc.source(doc, ref, "%s[%d]" % (path, i))
        if bc.bim_type(obj) != "Axis":
            raise bc.invalid("%s[%d]" % (path, i), "%r is a %s, not an axis (bim.axis)" % (obj.Name, bc.bim_type(obj)))
        found.append(obj)
        crossings *= max(1, len(obj.Distances))
    if not found:
        raise bc.invalid(path, "give at least one axis")
    limits.within(path, crossings, limit or limits.AXIS_POINTS, "crossings", "give axes with fewer lines")
    return found


def _axis_system(doc, params):
    import Arch

    return Arch.makeAxisSystem(_axes(doc, params["axes"], "params.axes"), name=params.get("name"))


def _grid(doc, params):
    import Arch

    for key in ("rows", "columns"):
        if params[key] < 1:
            raise bc.invalid("params." + key, "must be >= 1, got %s" % params[key])
    limits.within("params.rows", params["rows"] * params["columns"], limits.GRID_CELLS, "cells", "give fewer rows or "
                  "columns")  # fmt: skip
    width, height = bc.positive(params, "width"), bc.positive(params, "height")
    grid = Arch.makeGrid(name=params.get("name"))
    grid.Rows, grid.Columns, grid.Width, grid.Height = params["rows"], params["columns"], width, height
    grid.Placement = bc.placement(doc, params)
    return grid


def _with_points(tool, make):
    run = bc.run(tool, make, _HINT, shape=False)

    def call(params):
        result = run(params)
        obj = refs.find_document(params.get("document")).getObject(result["name"])
        result["points"] = len(obj.Proxy.getPoints(obj))
        return result

    return call


def _grid_axes(doc, axes):
    """Axes x (along y, spaced along x) and y (along x, spaced along y) that overhang each other by _OVERHANG, so
    every pair crosses; an axis system when both are given."""
    import Arch

    spans = {}
    for key in (k for k in "xy" if "count_" + k in axes):
        if axes["count_" + key] < 1:
            raise bc.invalid("params.axes.count_" + key, "must be >= 1, got %s" % axes["count_" + key])
        if axes.get("spacing_" + key, 0) <= 0:
            raise bc.invalid("params.axes.spacing_" + key, "give the spacing of the %s axes, mm > 0" % key)
        spans[key] = (axes["count_" + key] - 1) * axes["spacing_" + key]
    if not spans:
        raise bc.invalid("params.axes", "give count_x and spacing_x, count_y and spacing_y, or both")
    made = []
    for key, other, angle in (("x", "y", 0), ("y", "x", 90)):
        if key in spans:
            params = {"count": axes["count_" + key], "spacing": axes.get("spacing_" + key, 0), "name": "Axes " + key}
            if other in spans:
                params["length"] = spans[other] + 2 * _OVERHANG
                start = [0, -_OVERHANG, 0] if key == "x" else [spans["x"] + _OVERHANG, 0, 0]
                params["placement"] = {"position": start, "angle": angle}
            made.append(_axis(doc, params))
    return Arch.makeAxisSystem(made, name="Axes") if len(made) == 2 else made[0]


def _project_setup(params):
    """BIM_ProjectManager without its dialog (N7): project, site, building, levels and an optional axis grid."""
    import Arch

    doc = refs.find_document(params.get("document"))
    count = params.get("levels", 0)
    if count < 0:
        raise bc.invalid("params.levels", "must be >= 0, got %s" % count)
    if count and "level_height" not in params:
        raise bc.invalid("params.level_height", "give the height of each level, mm > 0")
    height = bc.positive(params, "level_height") if count else 0
    axes = params.get("axes", {})
    with bc.active(doc):
        project = Arch.makeProject(name=params.get("project", "Project"))
        site = Arch.makeSite(name=params.get("site", "Site"))
        building = Arch.makeBuilding(name=params.get("building", "Building"))
        Arch.addComponents([site], project)
        Arch.addComponents([building], site)
        levels = []
        for i in range(count):
            level = _level(doc, {"name": "Level %d" % i, "height": height, "elevation": i * height})
            Arch.addComponents([level], building)
            levels.append(level)
        grid = _grid_axes(doc, axes) if axes else None
        if grid is not None:
            Arch.addComponents([grid], building)
        result = {key: bc.created(obj, "bim.project_setup", _HINT, shape=False)
                  for key, obj in (("project", project), ("site", site), ("building", building), ("axes", grid))
                  if obj is not None}  # fmt: skip
        result["levels"] = [bc.report(level) for level in levels]
    return result


def _components(host):
    """The children and components of ``host`` that bim.add and bim.remove change, by name."""
    names = {key: [o.Name for o in getattr(host, prop)] for key, prop in (("group", "Group"), ("additions",
             "Additions"), ("subtractions", "Subtractions"), ("axes", "Axes")) if hasattr(host, prop)}  # fmt: skip
    if hasattr(host, "Tool"):
        names["tool"] = host.Tool.Name if host.Tool else None
    return names


def _members(doc, params, host):
    if not params["objects"]:
        raise bc.invalid("params.objects", "give at least one object")
    found = [bc.source(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    for i, obj in enumerate(found):
        if obj == host or obj in host.InListRecursive:
            raise bc.invalid("params.objects[%d]" % i, "%r is %r or contains it" % (obj.Name, host.Name))
    return found


def _edit(tool, change):
    def call(params):
        doc = refs.find_document(params.get("document"))
        with bc.active(doc):
            host = bc.source(doc, params["host"], "params.host")
            change(doc, host, params)
            doc.recompute()
            return dict(bc.created(host, tool, _HINT, shape=False), components=_components(host))

    return call


def _add(doc, host, params):
    import Arch

    if not (bc.is_container(host) or bc.bim_type(host) in bc.COMPONENTS + ("SectionPlane",)):
        raise bc.invalid("params.host", "%r is a %s: give a container (level, building part, building, site, "
                         "project, group) or a BIM component (wall, structure, ...)" % (host.Name, bc.bim_type(host)))
    objects = _members(doc, params, host)
    before = [_components(host)] + [list(getattr(o, "Hosts", [])) for o in objects]
    Arch.addComponents(objects, host)
    if [_components(host)] + [list(getattr(o, "Hosts", [])) for o in objects] == before:
        raise bc.invalid("params.objects", "nothing changed: the objects are already in %r or referenced by it"
                         % host.Name)  # fmt: skip


def _remove(doc, host, params):
    """Subtract (Arch.removeComponents with a host), or take the objects out of the host. Arch's own take-out
    path (no host) calls the view provider, which headless FreeCAD has not, so it is done here per list."""
    import Arch

    if params.get("subtract"):
        if bc.bim_type(host) not in bc.COMPONENTS:
            raise bc.invalid("params.host", "%r is a %s: only a BIM component (wall, structure, ...) can subtract"
                             % (host.Name, bc.bim_type(host)))  # fmt: skip
        Arch.removeComponents(_members(doc, params, host), host)
        return
    for i, obj in enumerate(_members(doc, params, host)):
        for prop in ("Group", "Additions", "Subtractions", "Axes"):
            if obj in getattr(host, prop, []):
                setattr(host, prop, [o for o in getattr(host, prop) if o != obj])
                break
        else:
            if getattr(host, "Tool", None) == obj:
                host.Tool = None
            elif host in getattr(obj, "Hosts", []):
                obj.Hosts = [o for o in obj.Hosts if o != host]
            else:
                raise bc.invalid("params.objects[%d]" % i, "%r is not a child or component of %r; set subtract to "
                                 "cut it from a component" % (obj.Name, host.Name))  # fmt: skip


def _object(description):
    return {"type": "string", "description": description}


_PARENT = dict(bc.LEVEL_PARAM, description="Name or label of the container to put it in (%s).")
_PLACED = {"name": bc.NAME_PARAM, "placement": bc.PLACEMENT_PARAM}
_OBJECTS = {"type": "array", "items": {"type": "string"}, "description": "Names or labels, >= 1."}
_POSITIVE = {"type": "number", "description": "mm > 0."}
_COUNT = {"type": "integer", "maximum": limits.BIM_PARTS, "description": ">= 1."}

_TOOLS = (
    ("bim.project", _spatial("bim.project", _project),
     ("BIM project (IfcType Project), the root of site, building and levels.", {"name": "Tower"}),
     bc.schema([], {"name": bc.NAME_PARAM})),
    ("bim.site", _spatial("bim.site", _site), ("BIM site (IfcType Site); empty without terrain.",
                                              {"parent": "Project"}),
     bc.schema([], dict(_PLACED, parent=dict(_PARENT, description=_PARENT["description"] % "a project")))),
    ("bim.building", _spatial("bim.building", _building), ("BIM building (BuildingPart, IfcType Building).",
                                                          {"parent": "Site"}),
     bc.schema([], dict(_PLACED, parent=dict(_PARENT, description=_PARENT["description"] % "a site")))),
    ("bim.level", _spatial("bim.level", _level),
     ("BIM level / storey (BuildingPart, IfcType Building Storey) at an elevation, with a height. Its contents "
      "keep global coordinates: place them at the elevation.",
      {"name": "Ground floor", "elevation": 0, "height": 3000, "parent": "Building"}),
     bc.schema([], {"name": bc.NAME_PARAM, "elevation": {"type": "number", "description": "z, mm; default 0."},
                    "height": _POSITIVE, "parent": dict(_PARENT, description=_PARENT["description"] %
                    "a building")})),
    ("bim.building_part", _spatial("bim.building_part", _building_part),
     ("Generic BIM building part (BuildingPart) of any IfcType, default Building Element Part, e.g. "
      "Element Assembly.", {"ifc_type": "Element Assembly", "parent": "Level"}),
     bc.schema([], dict(_PLACED, ifc_type={"type": "string", "description": "An IfcType of Arch."},
                        height=_POSITIVE, parent=dict(_PARENT, description=_PARENT["description"] % "any")))),
    ("bim.project_setup", _project_setup,
     ("BIM project setup (BIM_ProjectManager without its dialog): a project, site and building, levels of "
      "level_height from z 0, and an optional axis grid (count_x axes along x, count_y along y) in the building.",
      {"levels": 3, "level_height": 3000, "axes": {"count_x": 4, "spacing_x": 5000, "count_y": 3,
                                                   "spacing_y": 4000}}),
     bc.schema([], {"project": bc.NAME_PARAM, "site": bc.NAME_PARAM, "building": bc.NAME_PARAM,
                    "levels": {"type": "integer", "maximum": limits.BIM_PARTS, "description": "Number of levels, >= 0; default 0."},
                    "level_height": _POSITIVE, "axes": {"type": "object", "additionalProperties": False,
                    "properties": {k: _COUNT if k.startswith("count") else _POSITIVE for k in
                                   ("count_x", "spacing_x", "count_y", "spacing_y")}}})),
    ("bim.add", _edit("bim.add", _add),
     ("Add objects to a BIM host (Arch.addComponents): children of a level, building, site, project or group, or "
      "additions fused to a wall or structure (a window gets the wall as host, an axis becomes a structure's axis).",
      {"objects": ["Wall"], "host": "Level"}),
     bc.schema(["objects", "host"], {"objects": _OBJECTS, "host": _object("Name or label of the host.")})),
    ("bim.remove", _edit("bim.remove", _remove),
     ("Remove objects from a BIM host: out of its children or additions, or with subtract cut from a wall or "
      "structure (Arch.removeComponents).", {"objects": ["Box"], "host": "Wall", "subtract": True}),
     bc.schema(["objects", "host"], {"objects": _OBJECTS, "host": _object("Name or label of the host."),
               "subtract": {"type": "boolean", "description": "Cut them from the component host; default false: "
                            "take them out of it."}})),  # fmt: skip
    ("bim.axis", bc.run("bim.axis", _axis, _HINT, shape=False),
     ("BIM axes: count parallel lines along y, spaced along x; turn them with placement.",
      {"count": 4, "spacing": 3000, "length": 9000}),
     bc.schema(["count", "spacing"], dict(_PLACED, count=_COUNT, spacing=_POSITIVE, length=dict(
               _POSITIVE, description="Line length, mm > 0; default Arch's.")))),  # fmt: skip
    ("bim.axis_system", _with_points("bim.axis_system", _axis_system),
     ("BIM axis system of axes; reports its intersection points.", {"axes": ["Axis", "Axis001"]}),
     bc.schema(["axes"], {"name": bc.NAME_PARAM, "axes": dict(_OBJECTS, description="bim.axis names, >= 1.")})),
    ("bim.grid", bc.run("bim.grid", _grid, _HINT),
     ("Arch grid of rows x columns equal cells over width (x) by height (-y from the origin).",
      {"rows": 2, "columns": 3, "width": 3000, "height": 2000}),
     bc.schema(["rows", "columns", "width", "height"], dict(_PLACED, rows=_COUNT, columns=_COUNT, width=_POSITIVE,
                                                            height=_POSITIVE))),  # fmt: skip
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
