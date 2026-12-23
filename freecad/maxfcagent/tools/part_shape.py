# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.check, part.make_solid, part.build, part.defeaturing, part.cross_sections and part.tolerance_set (T8). Wave 3, odd/tasks/wave3-part.md."""

import FreeCAD as App
import Part
from BOPTools import ToleranceFeatures

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, ToolError
from .document import DOCUMENT_PARAM
from .part_create import _PLANE_NORMALS, _invalid
from .part_dressup import _same
from .partdesign import _MIN_VOLUME, _with_example

_LISTS = (("Solid", "Solids"), ("Shell", "Shells"), ("Face", "Faces"), ("Wire", "Wires"), ("Edge", "Edges"),
          ("Vertex", "Vertexes"))  # fmt: skip
_FIXED = (
    "A fixed shape (Part::Feature, as the Part command makes it): it will not follow later edits of its inputs; "
    "call the tool again after changing them."
)
# kind: (element types it is built from, hint)
_BUILD = {
    "edge": (("Vertex",), "Pick 2 different vertices."),
    "wire": (("Edge",), "Pick edges that connect end to end (any order) into one wire."),
    "face": (("Edge", "Vertex"), "Pick edges that close one planar loop, or 3 or more vertices of a planar "
             "polygon in order around its outline."),
    "shell": (("Face",), "Pick faces that share edges with each other."),
    "solid": (("Face",), "Pick faces that share edges and close a volume with no gaps."),
}  # fmt: skip


def _fail(tool, reason, hint):
    return ToolError(EXECUTION_ERROR, "%s: %s. %s" % (tool, reason, hint))


def _shaped(doc, ref, path="params.object"):
    obj = refs.find_object(doc, ref, path)
    shape = getattr(obj, "Shape", None)
    if not isinstance(shape, Part.Shape) or shape.isNull():
        raise ToolError(BAD_REFERENCE, "%s: %r has no shape; give a Part or PartDesign object (a mesh needs "
                        "part.from_mesh first)" % (path, obj.Name), {"path": path})  # fmt: skip
    return obj


def _global(obj):
    """``obj.Shape`` in document coordinates: it is local to the Body or App::Part that holds the object, while the
    results of these tools are created at the document root."""
    parent = obj.getParentGeoFeatureGroup()
    return obj.Shape if parent is None else obj.Shape.transformed(parent.getGlobalPlacement().toMatrix())


def _info(shape):
    info = {"type": shape.ShapeType}
    info.update((attr.lower(), len(getattr(shape, attr))) for _, attr in _LISTS)
    info.update(volume=fmt.num(shape.Volume if shape.Solids else 0), area=fmt.num(shape.Area),
                length=fmt.num(shape.Length), bbox=fmt.bbox(shape), valid=shape.isValid())  # fmt: skip
    return info


def _problem(shape):
    try:
        shape.check()
    except Exception as exc:  # 26.3 raises "No error" for a solid made of an open shell
        text = "; ".join(line for line in str(exc).splitlines() if line.strip() and line != "No error")
        if text:
            return text
    if shape.ShapeType in ("Shell", "Solid") and not all(s.isClosed() for s in shape.Shells):
        return "not closed (open shell)"
    return "invalid"


def check(params):
    doc = refs.find_document(params.get("document"))
    obj = _shaped(doc, params["object"])
    shape = _global(obj)
    if params.get("bop") and any(edge.isInfinite() for edge in shape.Edges):  # 26.3 crashes on an infinite line
        raise _invalid("params.bop", "the boolean check does not take %r: its shape is or has an infinite line (an "
                       "origin or datum axis, for example); leave bop out" % obj.Name)  # fmt: skip
    problems = [{"sub": "%s%d" % (kind, i + 1), "type": kind, "problem": _problem(sub)}
                for kind, attr in _LISTS for i, sub in enumerate(getattr(shape, attr)) if not sub.isValid()]  # fmt: skip
    if not shape.isValid() and not problems:
        problems.append({"sub": None, "type": shape.ShapeType, "problem": _problem(shape)})
    if params.get("bop") and not problems:
        try:
            shape.check(True)
        except Exception as exc:
            problems.append({"sub": None, "type": shape.ShapeType, "problem": "boolean check: " + str(exc).strip()})
    return {"name": obj.Name, "label": obj.Label, "valid": not problems, "problems": problems, "shape": _info(shape)}


def _fixed(doc, name, shape, tool, hint, sources):
    if shape.isNull() or not shape.isValid():
        raise _fail(tool, "gives an invalid shape (see part.check)", hint)
    feature = doc.addObject("Part::Feature", name)
    feature.Shape = shape
    return {"name": feature.Name, "label": feature.Label, "sources": sources, "parametric": False, "note": _FIXED,
            "shape": _info(shape)}  # fmt: skip


def _shell(faces, tool, hint):
    """One shell from ``faces``, sewn so faces of different objects that touch along an edge connect."""
    sewn = Part.Compound(faces)
    sewn.sewShape()
    if sewn.ShapeType == "Face":
        return Part.Shell([sewn])
    if sewn.ShapeType != "Shell":
        raise _fail(tool, "the faces do not share edges, so they make no single connected shell", hint)
    return sewn


def _solid(faces, tool, hint):
    shell = _shell(faces, tool, hint)
    if not shell.isClosed():
        raise _fail(tool, "the faces are not closed (the shell has gaps)", hint)
    solid = Part.Solid(shell)
    if solid.Volume <= _MIN_VOLUME:
        raise _fail(tool, "gives no volume", hint)
    return solid


def make_solid(params):
    doc = refs.find_document(params.get("document"))
    obj = _shaped(doc, params["object"])
    shape = _global(obj)
    if shape.Solids:
        raise _invalid("params.object", "%r is already a solid (%s); part.check tells why a solid is broken"
                       % (obj.Name, shape.ShapeType))  # fmt: skip
    hint = "The faces must close a volume with no gaps (see part.check); part.build solid makes one from picked faces."
    if not shape.Faces:
        raise _fail("part.make_solid", "%s has no faces" % obj.Name, hint)
    solid = _solid(shape.Faces, "part.make_solid", hint)
    return _fixed(doc, obj.Name + "_solid", solid, "part.make_solid", hint, [obj.Name])


def build(params):
    doc = refs.find_document(params.get("document"))
    kind = params["kind"]
    types, hint = _BUILD[kind]
    tool = "part.build"
    if not params["elements"]:
        raise _invalid("params.elements", "give the sub-elements to build the %s from" % kind)
    elements, sources = [], []
    for i, ref in enumerate(params["elements"]):
        path = "params.elements[%d]" % i
        obj = _shaped(doc, ref["object"], path + ".object")
        elements.append(_global(obj).getElement(refs.subelement(obj, ref["sub"], path + ".sub", types)))
        sources += [obj.Name] if obj.Name not in sources else []
    if len({e.ShapeType for e in elements}) > 1:
        raise _invalid("params.elements", "a face takes only edges or only vertices, not both")
    if kind == "edge" and len(elements) != 2:
        raise _invalid("params.elements", "an edge takes exactly 2 vertices, got %d" % len(elements))
    try:
        if kind == "edge":
            shape = Part.makeLine(elements[0].Point, elements[1].Point)
        elif elements[0].ShapeType == "Vertex":
            points = [v.Point for v in elements]
            shape = Part.Face(Part.makePolygon(points + points[:1]))
        elif kind in ("wire", "face"):
            groups = Part.sortEdges(elements)
            if len(groups) != 1:
                raise _fail(tool, "the edges do not connect into one wire (%d pieces)" % len(groups), hint)
            shape = Part.Wire(groups[0])
            if kind == "face":
                if not shape.isClosed():
                    raise _fail(tool, "the edges do not close a loop", hint)
                shape = Part.Face(shape)
        else:
            shape = _shell(elements, tool, hint) if kind == "shell" else _solid(elements, tool, hint)
    except Part.OCCError as exc:
        raise _fail(tool, str(exc), hint) from exc
    if kind == "face" and (shape.Area <= _MIN_VOLUME or not shape.isValid()):
        raise _fail(tool, "gives a flat or self-crossing face; give the vertices in order around the outline", hint)
    return _fixed(doc, kind.capitalize(), shape, tool, hint, sources)


def defeaturing(params):
    doc = refs.find_document(params.get("document"))
    obj = _shaped(doc, params["object"])
    if not params["faces"]:
        raise _invalid("params.faces", "give the faces of the feature to take out")
    names = []
    for i, face in enumerate(params["faces"]):
        name = refs.subelement(obj, face, "params.faces[%d]" % i, ("Face",))
        if name in names:
            raise _invalid("params.faces[%d]" % i, "repeats %s; give each face once" % name)
        names.append(name)
    hint = (
        "Give all the faces of one feature (a hole's wall, a fillet, a boss) whose neighbours can grow to close "
        "the gap; an outer face of the base shape stays."
    )
    source = _global(obj)
    try:
        shape = source.defeaturing([source.getElement(n) for n in names])
    except Part.OCCError as exc:
        raise _fail("part.defeaturing", str(exc), hint) from exc
    if _same(shape, source):  # 26.3 returns the shape as it was when it cannot take the faces out
        raise _fail("part.defeaturing", "leaves the shape unchanged", hint)
    result = _fixed(doc, obj.Name + "_defeatured", shape, "part.defeaturing", hint, [obj.Name])
    obj.Visibility = False  # as the Part command does
    return result


def cross_sections(params):
    doc = refs.find_document(params.get("document"))
    if not params["positions"]:
        raise _invalid("params.positions", "give at least one position")
    obj = _shaped(doc, params["object"])
    plane = params["plane"]
    normal = App.Vector(*_PLANE_NORMALS[plane])
    shape = _global(obj)
    box = shape.BoundBox
    axis = {"XY": "Z", "XZ": "Y", "YZ": "X"}[plane]
    low, high = getattr(box, axis + "Min"), getattr(box, axis + "Max")
    wires, sections = [], []
    for i, position in enumerate(params["positions"]):
        found = shape.slice(normal, position)
        if not found:
            raise _invalid("params.positions[%d]" % i, "a %s plane at %s = %g cuts nothing; the shape spans %g..%g"
                           % (plane, axis.lower(), position, low, high))  # fmt: skip
        wires += found
        sections.append({"position": position, "wires": len(found)})
    hint = "Section a solid or shell."
    result = _fixed(doc, obj.Name + "_cs", Part.Compound(wires), "part.cross_sections", hint, [obj.Name])
    result["sections"] = sections
    return result


def tolerance_set(params):
    doc = refs.find_document(params.get("document"))
    low, high = params["min_tolerance"], params.get("max_tolerance", 0)
    if low <= 0:
        raise _invalid("params.min_tolerance", "must be > 0 (26.3 ignores 0), got %s" % low)
    if high and high < low:
        raise _invalid("params.max_tolerance", "must be 0 (no upper limit) or >= min_tolerance; 26.3 would set "
                       "every tolerance to min_tolerance")  # fmt: skip
    objects = []
    for i, ref in enumerate(params["objects"]):
        obj = _shaped(doc, ref, "params.objects[%d]" % i)
        if obj in objects:
            raise _invalid("params.objects[%d]" % i, "%r is given twice; give each object once" % obj.Name)
        objects.append(obj)
    if not objects:
        raise _invalid("params.objects", "give at least one object")
    ranges = [(o.Shape.getTolerance(-1), o.Shape.getTolerance(1)) for o in objects]
    if all(low <= a and (not high or b <= high) for a, b in ranges):
        raise _fail("part.tolerance_set", "every tolerance is already within the limits (%s), so nothing changes"
                    % ", ".join("%g..%g" % r for r in ranges), "Give a larger min_tolerance or a smaller max_tolerance.")  # fmt: skip
    feature = doc.addObject("Part::FeaturePython", "Tolerance")
    ToleranceFeatures.FeatureToleranceSet(feature)
    if App.GuiUp:
        ToleranceFeatures.ViewProviderToleranceSet(feature.ViewObject)
    feature.Objects = objects
    feature.minTolerance, feature.maxTolerance = low, high
    feature.Refine = params.get("refine", False)
    feature.recompute()
    shape = feature.Shape
    if "Invalid" in feature.State or "Error" in feature.State or shape.isNull() or not shape.isValid():
        raise _fail("part.tolerance_set", "failed: %s" % feature.getStatusString(), "Check the objects with part.check.")
    for obj in objects:
        obj.Visibility = False  # the Part command hides them
    return {"name": feature.Name, "label": feature.Label, "sources": [o.Name for o in objects], "parametric": True,
            "tolerance": [fmt.num(shape.getTolerance(-1)), fmt.num(shape.getTolerance(1))], "shape": _info(shape)}  # fmt: skip


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


_OBJECT = {"type": "string", "description": "Name or label of an object with a shape."}
_NAMES = {"type": "array", "items": {"type": "string"}}
_ELEMENT = {
    "type": "object", "additionalProperties": False, "required": ["object", "sub"],
    "properties": {"object": _OBJECT, "sub": {"type": "string", "description": 'Element such as "Vertex1", "Edge3" '
                   'or "Face6"; pick with shape.topology.'}},
}  # fmt: skip

_TOOLS = (
    ("part.check", check, False, (
        "Check geometry and shape info of an object, read-only: validity, each problem with its sub-element "
        '(e.g. Face3 "Self-intersecting wire"), and the shape type, counts of solids, shells, faces, wires, edges '
        "and vertexes, volume, area, length and global bounding box. bop adds the stricter boolean check, "
        "which takes no infinite shape (an origin axis or plane).",
        {"object": "Box", "bop": True},
    ), _schema(["object"], {"object": _OBJECT, "bop": {"type": "boolean", "description": "Also run the boolean "
                                                       "operation check (slower); default false."}})),
    ("part.make_solid", make_solid, True, (
        "Convert to solid: close the faces, shell or compound of faces of an object into a solid. " + _FIXED,
        {"object": "Shell"},
    ), _schema(["object"], {"object": _OBJECT})),
    ("part.build", build, True, (
        "Shape builder: build an edge from 2 vertices, a wire from edges, a face from edges or vertices, a shell "
        "from faces, or a solid from faces that close, picking sub-elements of any objects. " + _FIXED,
        {"kind": "face", "elements": [{"object": "Box", "sub": "Edge1"}, {"object": "Box", "sub": "Edge2"},
                                      {"object": "Box", "sub": "Edge3"}, {"object": "Box", "sub": "Edge4"}]},
    ), _schema(["kind", "elements"], {
        "kind": {"type": "string", "enum": list(_BUILD), "description": "What to build."},
        "elements": {"type": "array", "items": _ELEMENT, "description": "edge: 2 vertices; wire: edges; face: edges "
                     "or vertices in outline order; shell and solid: faces."},
    })),  # fmt: skip
    ("part.defeaturing", defeaturing, True, (
        "Part defeaturing of any shape: take out features such as holes, fillets or bosses by giving their faces; "
        "the neighbouring faces grow to close the gap. The source is hidden. " + _FIXED,
        {"object": "Holed", "faces": ["Face7"]},
    ), _schema(["object", "faces"], {"object": _OBJECT, "faces": dict(_NAMES, description='Faces of the features '
                                     'such as "Face7"; pick with shape.topology.')})),  # fmt: skip
    ("part.cross_sections", cross_sections, True, (
        "Cross sections of a shape: the wires where planes parallel to XY, XZ or YZ cut it, at each position "
        "along the plane normal in document (global) coordinates, also for an object inside a moved Body or "
        "App::Part, as one compound. " + _FIXED,
        {"object": "Box", "plane": "XY", "positions": [2, 5, 8]},
    ), _schema(["object", "plane", "positions"], {
        "object": _OBJECT,
        "plane": {"type": "string", "enum": list(_PLANE_NORMALS), "description": "Plane orientation."},
        "positions": {"type": "array", "items": {"type": "number"}, "description": "Global mm along the normal (z "
                      "for XY, y for XZ, x for YZ); each must cut the shape."},
    })),  # fmt: skip
    ("part.tolerance_set", tolerance_set, True, (
        "Part set tolerance (parametric BOPTools ToleranceSet): a copy of the objects with every tolerance raised "
        "to at least min_tolerance and, if max_tolerance is given, at most it; it follows edits of the objects, "
        "which are hidden. Helps booleans of shapes that almost touch.",
        {"objects": ["Box"], "min_tolerance": 0.001},
    ), _schema(["objects", "min_tolerance"], {
        "objects": dict(_NAMES, description="Names or labels, each once."),
        "min_tolerance": {"type": "number", "description": "mm > 0."},
        "max_tolerance": {"type": "number", "description": "mm, 0 (default: no limit) or >= min_tolerance."},
        "refine": {"type": "boolean", "description": "Fix and refine the copy; default false."},
    })),
)


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
