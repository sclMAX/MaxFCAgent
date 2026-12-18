# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.loft, part.sweep, part.ruled_surface, part.make_face and part.project_on_surface (T5). Wave 3, odd/tasks/wave3-part.md."""

from .. import refs
from ..errors import INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .part_create import _SOLID, _ref, _result, _source, _vector
from .partdesign import _TRANSITIONS, _with_example

_MAKERS = {"bullseye": "Part::FaceMakerBullseye", "cheese": "Part::FaceMakerCheese",
           "simple": "Part::FaceMakerSimple", "unified": "Part::FaceMakerUnified"}  # fmt: skip
_ORIENTATIONS = {"auto": "Automatic", "forward": "Forward", "reversed": "Reversed"}
_PROJECT_MODES = {"all": "All", "faces": "Faces", "edges": "Edges"}


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _link(doc, ref, path):
    """part_create._source for a field other than params.source: (object to link, binder name or None)."""
    try:
        return _source(doc, {"source": ref})
    except ToolError as err:
        message, details = err.message.replace("params.source", path), dict(err.details or {})
        if "path" in details:
            details["path"] = details["path"].replace("params.source", path)
        raise ToolError(err.code, message, details) from None


def _links(doc, params, field, least):
    if len(params[field]) < least:  # the schema validator does not check minItems
        raise _invalid("params." + field, "give at least %d, got %d" % (least, len(params[field])))
    return [_link(doc, ref, "params.%s[%d]" % (field, i)) for i, ref in enumerate(params[field])]


def _finish(tool, feature, links, hint, solid=False, hide=True):
    """part_create._result for several inputs: check the result, hide the consumed objects, list the binders."""
    result = _result(tool, feature, None, [], hint, solid)  # [] tells _result there is nothing for it to hide
    del result["binder"]
    binders = [binder for _, binder in links if binder is not None]
    if binders:
        result["binders"] = binders
    for obj, binder in links:
        if hide and binder is None:
            obj.Visibility = False
    return result


def loft(params):
    degree = params.get("max_degree", 5)
    if not 2 <= degree <= 25:
        raise _invalid("params.max_degree", "must be 2..25 (FreeCAD would clamp it), got %s" % degree)
    doc = refs.find_document(params.get("document"))
    links = _links(doc, params, "profiles", 2)
    if params.get("closed", False) and len(links) < 3:
        raise _invalid("params.closed", "a closed loft needs at least 3 profiles (2 give a flat result)")
    feature = doc.addObject("Part::Loft", "Loft")
    feature.Sections = [obj for obj, _ in links]
    feature.Solid, feature.Ruled = params.get("solid", False), params.get("ruled", False)
    feature.Closed, feature.MaxDegree = params.get("closed", False), degree
    hint = ("Give the profiles in order, each on its own plane apart from the next (two at the same place have no "
            "separation); solid needs closed profiles; a point (part.primitive point) may only start or end it.")
    return _finish("part.loft", feature, links, hint, feature.Solid)


def sweep(params):
    doc = refs.find_document(params.get("document"))
    links = _links(doc, params, "profiles", 1)
    spine, spine_binder = _link(doc, params["spine"], "params.spine")
    feature = doc.addObject("Part::Sweep", "Sweep")
    feature.Sections = [obj for obj, _ in links]
    feature.Spine = (spine, [])  # the whole spine object or its binder (one edge)
    feature.Solid, feature.Frenet = params.get("solid", False), params.get("frenet", False)
    feature.Transition = _TRANSITIONS[params.get("transition", "transformed")]
    hint = ("Each profile must cross the spine (not lie in its plane) near its start; solid needs closed profiles; "
            "the spine must be one connected chain of edges with bends wider than the profile.")
    result = _finish("part.sweep", feature, links, hint, feature.Solid)
    if spine_binder is not None:
        result.setdefault("binders", []).append(spine_binder)
    return result


def ruled_surface(params):
    doc = refs.find_document(params.get("document"))
    links = [_link(doc, params[field], "params." + field) for field in ("curve1", "curve2")]
    feature = doc.addObject("Part::RuledSurface", "RuledSurface")
    feature.Curve1, feature.Curve2 = [(obj, []) for obj, _ in links]
    feature.Orientation = _ORIENTATIONS[params.get("orientation", "auto")]
    hint = "Give two different edges or wires apart from each other (both open or both closed)."
    return _finish("part.ruled_surface", feature, links, hint, hide=False)


def make_face(params):
    doc = refs.find_document(params.get("document"))
    maker = params.get("maker", "bullseye")
    if maker not in _MAKERS:
        raise ToolError(INVALID_PARAMS, "params.maker: must be one of %s, got %r" % (", ".join(_MAKERS), maker),
                        {"path": "params.maker", "options": list(_MAKERS)})
    links = _links(doc, params, "profiles", 1)
    feature = doc.addObject("Part::Face", "Face")
    feature.Sources = [obj for obj, _ in links]
    feature.FaceMakerClass = _MAKERS[maker]
    hint = "Give closed, planar wires (an inner wire in the same plane makes a hole with bullseye or cheese)."
    return _finish("part.make_face", feature, links, hint)


def project_on_surface(params):
    mode, height = params.get("mode", "all"), params.get("height", 0)
    if height < 0 or height and mode != "all":
        raise _invalid("params.height", "must be >= 0 and needs mode all (FreeCAD ignores it otherwise), got %s" % height)
    direction = _vector(params.get("direction", [0, 0, 1]), "params.direction", nonzero=True)
    doc = refs.find_document(params.get("document"))
    support = params["support"]
    owner = refs.find_object(doc, support["object"], "params.support.object")
    refs.subelement(owner, support["sub"], "params.support.sub", ("Face",))
    face, binder = _link(doc, support, "params.support")
    links = _links(doc, params, "sources", 1)
    feature = doc.addObject("Part::ProjectOnSurface", "ProjectOnSurface")
    feature.SupportFace = (face, ["Face1"])
    projection = []  # 26.3 projects only listed faces and edges: a whole object gives an empty shape
    for obj, _ in links:
        kind = "Face" if obj.Shape.Faces else "Edge"
        projection.append((obj, ["%s%d" % (kind, i + 1) for i in range(len(getattr(obj.Shape, kind + "s")))]))
    feature.Projection = projection
    feature.Mode, feature.Direction = _PROJECT_MODES[mode], direction.normalize()
    feature.Height, feature.Offset = height, params.get("offset", 0)
    hint = ("The sources must land on the support face along direction (a direction parallel to the face, or "
            "sources beside it, give an empty shape); mode faces needs faces, not wires.")
    return _finish("part.project_on_surface", feature, links + [(face, binder)], hint, height > 0, hide=False)


def _refs(description, least=1):
    return {"type": "array", "items": _ref(["string", "object"], "Object (name or label) or {object, sub}."),
            "description": description + " At least %d." % least}  # fmt: skip


def _enum(options, description):
    return {"type": "string", "enum": list(options), "description": description}


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


_PROFILES = ("Closed or open 2D profiles: sketches, wires, Part::Vertex points or whole shapes; {object, sub} for "
             "one face or edge (a parametric SubShapeBinder is made and returned in binders).")
_TOOLS = (
    ("part.loft", loft, (
        "Part loft (Part::Loft, not in a body): a smooth or ruled solid or shell through two or more 2D profiles "
        "in order, e.g. a square and a circle on parallel planes; a point may start or end it; closed returns to "
        "the first profile.",
        {"profiles": ["Square", "Circle"], "solid": True, "ruled": False},
    ), _schema(["profiles"], {
        "profiles": _refs(_PROFILES, 2),
        "solid": _SOLID,
        "ruled": {"type": "boolean", "description": "Straight faces between profiles; default false (smooth)."},
        "closed": {"type": "boolean", "description": "Back to the first profile; needs 3 or more profiles."},
        "max_degree": {"type": "integer", "description": "Surface degree 2..25; default 5."},
    })),
    ("part.sweep", sweep, (
        "Part sweep (Part::Sweep, not in a body): move 2D profiles along a spine (a wire, sketch, helix or one "
        "edge) into a solid or shell; frenet keeps the profile upright on a helix; transition shapes the corners.",
        {"profiles": ["Circle"], "spine": "Helix", "solid": True, "frenet": True},
    ), _schema(["profiles", "spine"], {
        "profiles": _refs(_PROFILES),
        "spine": _ref(["string", "object"], "Spine object (name or label), or {object, sub} for one edge."),
        "solid": _SOLID,
        "frenet": {"type": "boolean", "description": "Frenet orientation (helix spines); default false."},
        "transition": _enum(_TRANSITIONS, "Corners of a spine with kinks; default transformed."),
    })),
    ("part.ruled_surface", ruled_surface, (
        "Part ruled surface (Part::RuledSurface): the surface of straight lines between two curves (edges or "
        "wires); orientation reversed joins each start to the other end.",
        {"curve1": "Line", "curve2": {"object": "Box", "sub": "Edge3"}},
    ), _schema(["curve1", "curve2"], {
        "curve1": _ref(["string", "object"], "First curve object, or {object, sub} for one edge."),
        "curve2": _ref(["string", "object"], "Second curve object, or {object, sub} for one edge."),
        "orientation": _enum(_ORIENTATIONS, "auto (default), forward or reversed."),
    })),
    ("part.make_face", make_face, (
        "Part make face (Part::Face): a planar face from closed wires or sketches; an inner wire makes a hole. "
        "maker: bullseye (default, nested holes), cheese (holes in one outer wire), simple (one face per wire), "
        "unified.",
        {"profiles": ["Outline", "Hole"], "maker": "bullseye"},
    ), _schema(["profiles"], {
        "profiles": _refs("Closed planar wires or sketches; {object, sub} for one edge or face."),
        "maker": _enum(_MAKERS, "Face maker; default bullseye."),
    })),
    ("part.project_on_surface", project_on_surface, (
        "Part project on surface (Part::ProjectOnSurface): project faces or edges of sources onto a support face "
        "along a direction. mode all or faces keeps faces, edges gives curves; height > 0 (mode all) makes a "
        "solid that deep; offset moves the result along the face normal.",
        {"support": {"object": "Box", "sub": "Face6"}, "sources": ["Logo"], "mode": "all", "direction": [0, 0, -1]},
    ), _schema(["support", "sources"], {
        "support": _ref("object", "{object, sub} of the face to project on."),
        "sources": _refs("Objects (all their faces, or all edges when they have none) or {object, sub} faces or edges."),
        "mode": _enum(_PROJECT_MODES, "all (default), faces or edges."),
        "direction": {"type": "array", "items": {"type": "number"}, "description": "[x, y, z]; default [0, 0, 1]; either sign works."},
        "height": {"type": "number", "description": "Solid depth, mm >= 0; only with mode all; default 0."},
        "offset": {"type": "number", "description": "mm along the face normal; default 0."},
    })),
)


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
