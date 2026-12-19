# SPDX-License-Identifier: LGPL-3.0-only
"""Mesh and MeshPart tools. Wave 5, odd/tasks/wave5-measure-material-io.md.

T6: mesh.from_shape, mesh.primitive, mesh.evaluate and mesh.repair. The shared helpers come first (mesh summary,
evaluation, mesh feature creation), then one section per tool; later mesh tools reuse the helpers.
"""

import math

import FreeCAD as App

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import partdesign_primitives as pd
from .document import DOCUMENT_PARAM
from .part_mesh import _mesh
from .part_shape import _global, _shaped
from .partdesign import _with_example

_MESH_PARAM = {"type": "string", "description": "Mesh::Feature object (name or label)."}


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _bbox(mesh):
    box = mesh.BoundBox
    return {"min": [fmt.num(box.XMin), fmt.num(box.YMin), fmt.num(box.ZMin)],
            "max": [fmt.num(box.XMax), fmt.num(box.YMax), fmt.num(box.ZMax)]}  # fmt: skip


def _info(mesh):
    """Summary of a Mesh.Mesh in the coordinates it carries (its placement applied)."""
    solid = mesh.isSolid()
    return {"facets": mesh.CountFacets, "points": mesh.CountPoints, "area": fmt.num(mesh.Area),
            "volume": fmt.num(mesh.Volume) if solid else None, "solid": solid, "bbox": _bbox(mesh)}  # fmt: skip


def _new_feature(doc, mesh, name):
    feature = doc.addObject("Mesh::Feature", name)
    feature.Mesh = mesh
    return feature


# --- evaluation (Mesh_Evaluation, EvaluateSolid, BoundingBox) -----------------------------------------------------

# Each problem field and the mesh.repair operation that fixes it, in the order to repair them.
_PROBLEMS = (
    ("corrupted", "fix_indices"),
    ("duplicated_points", "remove_duplicated_points"),
    ("duplicated_facets", "remove_duplicated_facets"),
    ("non_manifolds", "remove_non_manifolds"),
    ("degenerated_facets", "fix_degenerations"),
    ("self_intersections", "fix_self_intersections"),
    ("folds", "remove_folds"),
    ("wrong_oriented_facets", "harmonize_normals"),
    ("inward", "flip_normals"),
    ("holes", "fill_holes"),
)
_CHECKS = ("closed", "open_edges", "holes", "wrong_oriented_facets", "inward", "duplicated_points",
           "duplicated_facets", "degenerated_facets", "folds", "non_manifolds", "self_intersections")  # fmt: skip


def _loops(open_edges):
    """Number of boundary loops (holes) formed by the open edges."""
    parent = {}

    def root(v):
        while parent.setdefault(v, v) != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for a, b in open_edges:
        parent[root(a)] = root(b)
    return len({root(v) for v in parent})


def _signed_volume(points, facets):
    return sum(points[a].dot(points[b].cross(points[c])) for a, b, c in facets) / 6.0


def _evaluate(mesh):
    """Counts and defects of a Mesh.Mesh, with the repair for each problem found."""
    points, facets = mesh.Topology
    corrupted = any((mesh.hasCorruptedFacets(), mesh.hasInvalidPoints(), mesh.hasPointsOutOfRange(),
                     mesh.hasFacetsOutOfRange(), mesh.hasInvalidNeighbourhood()))  # fmt: skip
    result = {"facets": mesh.CountFacets, "points": mesh.CountPoints, "edges": mesh.CountEdges,
              "components": mesh.countComponents(), "area": fmt.num(mesh.Area), "volume": None,
              "solid": False if corrupted else mesh.isSolid(), "bbox": _bbox(mesh)}  # fmt: skip
    if corrupted:  # indices out of range: the geometric checks would read past the points, so fix_indices first
        result.update(dict.fromkeys(_CHECKS), corrupted=True)
    else:
        uses = {}
        for a, b, c in facets:
            for edge in ((a, b), (b, c), (c, a)):
                key = (min(edge), max(edge))
                uses[key] = uses.get(key, 0) + 1
        open_edges = [edge for edge, count in uses.items() if count == 1]
        folds = mesh.copy()
        folds.removeFoldsOnSurface()  # the folds are what this removes; FreeCAD has no separate count
        result.update(
            closed=not open_edges,
            open_edges=len(open_edges),
            holes=_loops(open_edges),
            wrong_oriented_facets=mesh.countNonUniformOrientedFacets(),
            inward=_signed_volume(points, facets) < 0 if not open_edges else None,  # Volume is unsigned in 26.3
            duplicated_points=len(points) - len({(p.x, p.y, p.z) for p in points}),
            duplicated_facets=len(facets) - len({tuple(sorted(f)) for f in facets}),
            degenerated_facets=sum(1 for f in mesh.Facets if f.isDegenerated()),
            folds=mesh.CountFacets - folds.CountFacets,
            non_manifolds=mesh.hasNonManifolds(),
            self_intersections=len(mesh.getSelfIntersections()),
            corrupted=False,
        )
        if result["solid"]:
            result["volume"] = fmt.num(mesh.Volume)
    result["problems"] = [{"problem": field, "repair": repair} for field, repair in _PROBLEMS if result[field]]
    result["ok"] = not result["problems"]
    return result


def _stats(values):
    return {"min": fmt.num(min(values)), "max": fmt.num(max(values)), "average": fmt.num(sum(values) / len(values))}


def _curvature(mesh):
    """Summary of the principal curvatures per vertex (Mesh_VertexCurvature, Mesh_CurvatureInfo), in 1/mm."""
    pairs = [(max(k1, k2), min(k1, k2)) for k1, k2, _, _ in mesh.getCurvaturePerVertex()]
    return {"max": _stats([a for a, _ in pairs]), "min": _stats([b for _, b in pairs]),
            "mean": _stats([(a + b) / 2 for a, b in pairs]), "gaussian": _stats([a * b for a, b in pairs])}  # fmt: skip


def _facet_info(mesh, indices):
    """Mesh_EvaluateFacet without the pick: the given facets by index."""
    count = mesh.CountFacets
    for i, index in enumerate(indices):
        if not 0 <= index < count:
            raise _invalid("params.facets[%d]" % i, "facet index must be 0 to %d, got %d" % (count - 1, index))
    facets = mesh.Facets
    return [{"index": index, "points": [fmt.vec(App.Vector(*p)) for p in facets[index].Points],
             "normal": fmt.vec(facets[index].Normal), "area": fmt.num(facets[index].Area),
             "neighbours": [n for n in facets[index].NeighbourIndices], "degenerated": facets[index].isDegenerated()}
            for index in indices]  # fmt: skip


def evaluate(params):
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    mesh = obj.Mesh
    result = {"name": obj.Name, "label": obj.Label}
    result.update(_evaluate(mesh))
    if params.get("curvature"):
        result["curvature"] = _curvature(mesh)
    if "facets" in params:
        result["facet_info"] = _facet_info(mesh, params["facets"])
    return result


# --- mesh.from_shape (Mesh_FromPartShape, MeshPart_Mesher) ---------------------------------------------------------

_STANDARD = ("linear_deflection", "angular_deflection", "relative", "segments")
_MEFISTO = ("max_length",)


def _from_shape_settings(params):
    method = params.get("method", "standard")
    fields = _STANDARD if method == "standard" else _MEFISTO
    for field in _STANDARD + _MEFISTO:
        if field in params and field not in fields:
            other = "mefisto" if method == "standard" else "standard"
            raise _invalid("params." + field, "is a setting of method %s, not %s" % (other, method))
    if method == "mefisto":
        if "max_length" not in params:
            raise _invalid("params.max_length", "is required for method mefisto (the longest triangle edge, mm)")
        if params["max_length"] <= 0:  # 26.3 takes 0 and meshes with its own size
            raise _invalid("params.max_length", "must be > 0 mm, got %s" % params["max_length"])
        return method, {"max_length": params["max_length"]}
    settings = {"linear_deflection": params.get("linear_deflection", 0.1),
                "angular_deflection": params.get("angular_deflection", math.degrees(0.5)),
                "relative": params.get("relative", False), "segments": params.get("segments", False)}  # fmt: skip
    if settings["linear_deflection"] <= 0:
        raise _invalid("params.linear_deflection", "must be > 0 mm, got %s" % settings["linear_deflection"])
    if not 0 < settings["angular_deflection"] <= 180:
        raise _invalid("params.angular_deflection", "must be > 0 and <= 180 degrees, got %s"
                       % settings["angular_deflection"])  # fmt: skip
    return method, settings


def from_shape(params):
    import MeshPart

    method, settings = _from_shape_settings(params)
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["object"], "params.object")
    if obj.isDerivedFrom("Mesh::Feature"):
        raise ToolError(BAD_REFERENCE, "params.object: %r is already a mesh; give a Part or PartDesign object"
                        % obj.Name, {"path": "params.object"})  # fmt: skip
    obj = _shaped(doc, params["object"])
    shape = _global(obj)  # a mesh at the document root, so the Body or App::Part placement is applied
    if not shape.Faces:
        raise ToolError(BAD_REFERENCE, "params.object: %r has no faces to mesh (only wires, edges or points)"
                        % obj.Name, {"path": "params.object"})  # fmt: skip
    if method == "mefisto":
        mesh = MeshPart.meshFromShape(Shape=shape, MaxLength=settings["max_length"])
    else:
        mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=settings["linear_deflection"],
                                      AngularDeflection=math.radians(settings["angular_deflection"]),
                                      Relative=settings["relative"], Segments=settings["segments"])  # fmt: skip
    if not mesh.CountFacets:
        raise ToolError(EXECUTION_ERROR, "mesh.from_shape: %r gives no triangles; check its shape with part.check"
                        % obj.Name)  # fmt: skip
    feature = _new_feature(doc, mesh, "Mesh")
    info = _info(feature.Mesh)
    if settings.get("segments"):
        info["segments"] = feature.Mesh.countSegments()
    return {"name": feature.Name, "label": feature.Label, "type": feature.TypeId, "source": obj.Name,
            "parametric": False, "method": method, "settings": settings, "mesh": info}  # fmt: skip


# --- mesh.primitive (Mesh_BuildRegularSolid) -----------------------------------------------------------------------

_SAMPLED = ("sampling",)
_TUBE = ("edge_length", "closed", "sampling")
# type id, required and optional fields of each regular solid.
_SOLIDS = {
    "box": ("Mesh::Cube", ("length", "width", "height"), ()),
    "cylinder": ("Mesh::Cylinder", ("radius", "length"), _TUBE),
    "cone": ("Mesh::Cone", ("radius1", "radius2", "length"), _TUBE),
    "sphere": ("Mesh::Sphere", ("radius",), _SAMPLED),
    "ellipsoid": ("Mesh::Ellipsoid", ("radius1", "radius2"), _SAMPLED),
    "torus": ("Mesh::Torus", ("radius1", "radius2"), _SAMPLED),
}
_PROPERTIES = {"edge_length": "EdgeLength"}


def _solid_fields(params):
    """The solid's field values. FreeCAD 26.3 clamps a negative size to 0 and builds empty or flat meshes from it, so
    the values are checked here."""
    shape = params["shape"]
    _, required, optional = _SOLIDS[shape]
    named = "fields of a %s: %s" % (shape, ", ".join(required + optional))
    for field in sorted({f for _, r, o in _SOLIDS.values() for f in r + o}):
        if field in params and field not in required + optional:
            raise pd._invalid(field, "is not a field of a %s (%s)" % (shape, named))
    for field in required:
        if field not in params:
            raise pd._invalid(field, "is required for a %s (%s)" % (shape, named))
    values = {f: params[f] for f in required + optional if f in params}
    for field, value in values.items():
        if field in ("closed", "sampling"):
            continue
        if shape == "cone" and field in ("radius1", "radius2"):
            if value < 0:
                raise pd._invalid(field, "must be >= 0, got %s" % value)
        elif value <= 0:
            raise pd._invalid(field, "must be > 0, got %s" % value)
    if values.get("sampling", 3) < 3:
        raise pd._invalid("sampling", "must be >= 3 (points around a circle), got %s" % values["sampling"])
    if shape == "cone" and values["radius1"] == values["radius2"] == 0:
        raise pd._invalid("radius2", "radius1 and radius2 cannot both be 0")
    if shape == "torus" and values["radius2"] >= values["radius1"]:
        raise pd._invalid("radius2", "the tube radius must be less than radius1")
    return values


def primitive(params):
    shape = params["shape"]
    values = _solid_fields(params)
    placement = pd._offset(params)
    doc = refs.find_document(params.get("document"))
    type_id = _SOLIDS[shape][0]
    feature = doc.addObject(type_id, type_id.split("::")[1])
    for field, value in values.items():
        setattr(feature, _PROPERTIES.get(field, field.title()), value)
    feature.Placement = placement
    feature.recompute()
    if not feature.Mesh.CountFacets or "Invalid" in feature.State:
        raise ToolError(EXECUTION_ERROR, "mesh.primitive: the %s gives no triangles (%s). Check its sizes."
                        % (shape, feature.getStatusString()))  # fmt: skip
    return {"name": feature.Name, "label": feature.Label, "type": feature.TypeId,
            "placement": fmt.placement(feature.Placement), "mesh": _info(feature.Mesh)}  # fmt: skip


# --- mesh.repair (Mesh_HarmonizeNormals, FlipNormals, FillupHoles, the Mesh_Evaluation repairs) -------------------

_REPAIRS = {
    "fix_indices": lambda mesh, params: mesh.fixIndices(),
    "remove_duplicated_points": lambda mesh, params: mesh.removeDuplicatedPoints(),
    "remove_duplicated_facets": lambda mesh, params: mesh.removeDuplicatedFacets(),
    "remove_non_manifolds": lambda mesh, params: mesh.removeNonManifolds(),
    "fix_degenerations": lambda mesh, params: mesh.fixDegenerations(),
    "fix_self_intersections": lambda mesh, params: mesh.fixSelfIntersections(),
    "remove_folds": lambda mesh, params: mesh.removeFoldsOnSurface(),
    "remove_needles": lambda mesh, params: mesh.removeNeedles(params["needle_length"]),
    "harmonize_normals": lambda mesh, params: mesh.harmonizeNormals(),
    "flip_normals": lambda mesh, params: mesh.flipNormals(),
    "fill_holes": lambda mesh, params: mesh.fillupHoles(params["max_hole_edges"]),
}
# Settings of one repair: (operation, minimum, description of the minimum).
_SETTINGS = {"max_hole_edges": ("fill_holes", 3, ">= 3"), "needle_length": ("remove_needles", 0, "> 0 mm")}


def _check_operations(params):
    operations = params["operations"]
    if not operations:
        raise _invalid("params.operations", "give at least one operation; mesh.evaluate names the repair for each "
                       "problem")  # fmt: skip
    for operation in operations:
        if operations.count(operation) > 1:
            raise _invalid("params.operations", "lists %s twice; give each operation once" % operation)
    for setting, (operation, minimum, rule) in _SETTINGS.items():
        if operation in operations and setting not in params:
            raise _invalid("params." + setting, "is required for %s" % operation)
        if setting in params and operation not in operations:
            raise _invalid("params." + setting, "is a setting of %s, which operations does not list" % operation)
        value = params.get(setting)
        if value is not None and not (value >= minimum if minimum else value > 0):
            raise _invalid("params." + setting, "must be %s, got %s" % (rule, value))


def repair(params):
    _check_operations(params)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    before = _evaluate(obj.Mesh)
    mesh = obj.Mesh.copy()
    steps = []
    for operation in params["operations"]:
        topology = mesh.Topology
        _REPAIRS[operation](mesh, params)
        mesh.rebuildNeighbourHood()  # fixDegenerations and fixIndices leave stale neighbour indices (26.3)
        steps.append({"operation": operation, "changed": mesh.Topology != topology})
    names = ", ".join(params["operations"])
    if not any(step["changed"] for step in steps):
        found = ", ".join("%s (%s)" % (p["problem"], p["repair"]) for p in before["problems"]) or "no problem"
        raise ToolError(EXECUTION_ERROR, "mesh.repair: nothing to repair: %s changed nothing on %r. mesh.evaluate "
                        "finds %s." % (names, obj.Name, found), {"evaluation": before})  # fmt: skip
    if not mesh.CountFacets:
        raise ToolError(EXECUTION_ERROR, "mesh.repair: %s removes every facet of %r; nothing would be left. Use "
                        "a smaller setting or other operations." % (names, obj.Name))  # fmt: skip
    obj.Mesh = mesh
    return {"name": obj.Name, "label": obj.Label, "operations": steps, "before": before, "after": _evaluate(obj.Mesh)}


# --- schemas and registration --------------------------------------------------------------------------------------


def _number(description):
    return {"type": "number", "description": description}


FROM_SHAPE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["object"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "object": {"type": "string", "description": "Part or PartDesign object with faces (name or label); a "
                   "body gives its result solid."},
        "method": {"type": "string", "enum": ["standard", "mefisto"], "description": "standard (default): the "
                   "OCC tessellation, set by the deflections; mefisto: triangles no longer than max_length."},
        "linear_deflection": _number("standard: largest distance from the surface to a triangle, mm > 0; default "
                                     "0.1. Smaller gives more triangles."),
        "angular_deflection": _number("standard: largest angle between neighbour triangles on a curve, degrees, "
                                      "> 0 and <= 180; default 28.65 (0.5 rad)."),
        "relative": {"type": "boolean", "description": "standard: linear_deflection is relative to each edge "
                     "length; default false."},
        "segments": {"type": "boolean", "description": "standard: one mesh segment per face of the shape; "
                     "default false."},
        "max_length": _number("mefisto, required: longest triangle edge, mm > 0."),
    },
}  # fmt: skip
PRIMITIVE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["shape"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "shape": {"type": "string", "enum": list(_SOLIDS), "description": "Which regular solid; fields are in "
                  "the doc."},
        "length": _number("box: along x; cylinder, cone: along the axis (x); mm > 0."),
        "width": _number("box: along y, mm > 0."),
        "height": _number("box: along z, mm > 0."),
        "radius": _number("cylinder, sphere: mm > 0."),
        "radius1": _number("cone: at x = 0, mm >= 0; ellipsoid: along x, mm > 0; torus: centre to tube centre, "
                           "mm > 0."),
        "radius2": _number("cone: at x = length, mm >= 0 (not both 0); ellipsoid: along y and z, mm > 0; torus: "
                           "tube radius, mm > 0 and less than radius1."),
        "edge_length": _number("cylinder, cone: longest edge along the axis, mm > 0; default 1."),
        "closed": {"type": "boolean", "description": "cylinder, cone: close the ends; default true."},
        "sampling": {"type": "integer", "description": "cylinder, cone, sphere, ellipsoid, torus: points around a "
                     "circle, >= 3; default 50."},
        "position": {"type": "array", "items": {"type": "number"}, "description": "[x, y, z] placement, mm."},
        "rotation": pd.INPUT["properties"]["rotation"],
    },
}  # fmt: skip
EVALUATE_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["mesh"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "mesh": _MESH_PARAM,
        "curvature": {"type": "boolean", "description": "Add min, max and average of the principal, mean and "
                      "gaussian curvature per vertex (1/mm); default false."},
        "facets": {"type": "array", "items": {"type": "integer"}, "description": "Facet indices to describe: "
                   "points, normal, area, neighbours, degenerated."},
    },
}  # fmt: skip
REPAIR_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["mesh", "operations"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "mesh": _MESH_PARAM,
        "operations": {"type": "array", "items": {"type": "string", "enum": list(_REPAIRS)}, "description":
                       "Repairs to run in this order, each once; mesh.evaluate names the repair for each problem."},
        "max_hole_edges": {"type": "integer", "description": "fill_holes, required: fill holes with at most this "
                           "many boundary edges, >= 3."},
        "needle_length": _number("remove_needles, required: collapse edges shorter than this, mm > 0."),
    },
}  # fmt: skip

FROM_SHAPE_DOC = (
    "Mesh from a shape (Mesh_FromPartShape, MeshPart_Mesher standard and Mefisto): triangulate the faces of a "
    "Part or PartDesign object into a new Mesh::Feature at the document root, in document coordinates (a Body or "
    "App::Part placement applied). Tessellation settings: method standard with linear_deflection, "
    "angular_deflection, relative, segments; method mefisto with max_length. The mesh is a plain copy that does "
    "not follow later edits of the shape. The result gives the facet and vertex counts, area, volume (closed "
    "meshes), solid and bounding box."
)
PRIMITIVE_DOC = (
    "Add a parametric mesh regular solid (Mesh_BuildRegularSolid): box length, width, height (centred on its "
    "placement); cylinder radius, length, then edge_length, closed, sampling; cone radius1, radius2, length, then "
    "edge_length, closed, sampling (cylinder and cone lie along x from 0); sphere radius, then sampling; ellipsoid "
    "radius1, radius2, then sampling; torus radius1, radius2, then sampling. position and rotation set the "
    "placement. A field of another solid is an error."
)
EVALUATE_DOC = (
    "Evaluate a mesh, read-only (Mesh_Evaluation, Mesh_EvaluateSolid, Mesh_BoundingBox, Mesh_EvaluateFacet, "
    "Mesh_CurvatureInfo): counts (facets, points, edges, components), area, volume, bounding box, solid and "
    "closed, open edges and holes, wrongly oriented facets, inward normals, duplicated points and facets, "
    "degenerated facets, folds, non-manifolds, self-intersections and corrupted indices. problems lists each "
    "defect with the mesh.repair operation that fixes it, in repair order; ok is true without problems. "
    "curvature adds curvature statistics; facets describes facets by index."
)
REPAIR_DOC = (
    "Repair a mesh in place, as one undo step (Mesh_HarmonizeNormals, Mesh_FlipNormals, Mesh_FillupHoles and the "
    "Mesh_Evaluation repairs). operations run in the given order: fix_indices, remove_duplicated_points, "
    "remove_duplicated_facets, remove_non_manifolds, fix_degenerations, fix_self_intersections, remove_folds, "
    "remove_needles (needle_length), harmonize_normals, flip_normals (inward normals), fill_holes (max_hole_edges, "
    "the non-interactive Mesh_FillInteractiveHole). The result gives each operation's changed flag and the "
    "evaluation before and after. A call that changes nothing, or would remove every facet, is an error."
)


def register(registry):
    registry.register("mesh.from_shape", _with_example(FROM_SHAPE_DOC, {"object": "Body", "linear_deflection": 0.05,
                      "angular_deflection": 15}), FROM_SHAPE_INPUT, from_shape, mutating=True)  # fmt: skip
    registry.register("mesh.primitive", _with_example(PRIMITIVE_DOC, {"shape": "cylinder", "radius": 5, "length": 20,
                      "sampling": 64, "position": [0, 0, 10]}), PRIMITIVE_INPUT, primitive, mutating=True)  # fmt: skip
    registry.register("mesh.evaluate", _with_example(EVALUATE_DOC, {"mesh": "Mesh", "curvature": True}),
                      EVALUATE_INPUT, evaluate)  # fmt: skip
    registry.register("mesh.repair", _with_example(REPAIR_DOC, {"mesh": "Mesh", "operations": [
                      "remove_duplicated_points", "harmonize_normals", "fill_holes"], "max_hole_edges": 20}),
                      REPAIR_INPUT, repair, mutating=True)  # fmt: skip
