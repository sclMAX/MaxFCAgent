# SPDX-License-Identifier: LGPL-3.0-only
"""Mesh and MeshPart tools. Wave 5, odd/tasks/wave5-measure-material-io.md.

T6: mesh.from_shape, mesh.primitive, mesh.evaluate and mesh.repair. T7: mesh.decimate, mesh.smooth, mesh.transform,
mesh.demolding, mesh.boolean, mesh.merge, mesh.split_components, mesh.remove_components and mesh.segment. The shared
helpers come first (mesh summary, evaluation, mesh feature creation), then one section per tool.

In-place edits copy obj.Mesh (it carries the placement), change the copy and assign it back, as one undo step.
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


# --- in-place edits: mesh.decimate (Mesh_Decimating), mesh.smooth (Mesh_Smoothing) --------------------------------


def _edit(obj, mesh, extra=None):
    """Assign the edited copy back and report the summary before and after."""
    before = _info(obj.Mesh)
    obj.Mesh = mesh
    result = {"name": obj.Name, "label": obj.Label, "before": before, "after": _info(obj.Mesh)}
    result.update(extra or {})
    return result


def decimate(params):
    target, reduction = params.get("target_facets"), params.get("reduction")
    if target is None and reduction is None:
        raise _invalid("params.target_facets", "give target_facets or reduction")
    if target is not None and reduction is not None:
        raise _invalid("params.reduction", "give target_facets or reduction, not both")
    if "tolerance" in params and reduction is None:
        raise _invalid("params.tolerance", "is a setting of reduction, not of target_facets")
    if reduction is not None and not 0 < reduction < 1:
        raise _invalid("params.reduction", "must be between 0 and 1 (the fraction of facets to remove), got %s"
                       % reduction)  # fmt: skip
    tolerance = params.get("tolerance", 0.1)
    if tolerance <= 0:
        raise _invalid("params.tolerance", "must be > 0 mm, got %s" % tolerance)
    if target is not None and target < 1:
        raise _invalid("params.target_facets", "must be >= 1, got %s" % target)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    count = obj.Mesh.CountFacets
    if target is not None and target >= count:
        raise _invalid("params.target_facets", "must be less than %d, the facets of %r" % (count, obj.Name))
    mesh = obj.Mesh.copy()
    if target is not None:
        mesh.decimate(target)
    else:
        mesh.decimate(tolerance, reduction)
    if mesh.CountFacets == count:
        raise ToolError(EXECUTION_ERROR, "mesh.decimate: nothing to remove from %r within tolerance %s mm; give a "
                        "larger tolerance or target_facets" % (obj.Name, tolerance))  # fmt: skip
    return _edit(obj, mesh)


_SMOOTHERS = {"laplace": "Laplace", "taubin": "Taubin", "plane_fit": "PlaneFit", "median_filter": "MedianFilter"}
_SMOOTH_SETTINGS = {"lambda": ("Lambda", ("laplace", "taubin")), "micro": ("Micro", ("taubin",))}


def smooth(params):
    method = params.get("method", "laplace")
    iterations = params.get("iterations", 1)
    if iterations < 1:
        raise _invalid("params.iterations", "must be >= 1, got %s" % iterations)
    kwargs = {"Method": _SMOOTHERS[method], "Iteration": iterations}
    for field, (keyword, methods) in _SMOOTH_SETTINGS.items():
        if field not in params:
            continue
        if method not in methods:
            raise _invalid("params." + field, "is a setting of %s, not %s" % (" and ".join(methods), method))
        if params[field] <= 0:
            raise _invalid("params." + field, "must be > 0, got %s" % params[field])
        kwargs[keyword] = params[field]
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    mesh = obj.Mesh.copy()
    mesh.smooth(**kwargs)
    moved = max((a - b).Length for a, b in zip(obj.Mesh.Topology[0], mesh.Topology[0]))
    return _edit(obj, mesh, {"method": method, "iterations": iterations, "max_displacement": fmt.num(moved)})


# --- mesh.transform (Mesh_Scale, Mesh_Transform) -------------------------------------------------------------------


def _transform_matrix(params):
    """The document-coordinates matrix: matrix alone, or scale, then rotation, then position."""
    if not any(f in params for f in ("scale", "matrix", "position", "rotation")):
        raise _invalid("params", "give scale, matrix, or position and rotation")
    if "matrix" in params:
        if any(f in params for f in ("scale", "position", "rotation")):
            raise _invalid("params.matrix", "is given alone; put the scale, rotation and position in it")
        rows = params["matrix"]
        if len(rows) != 4 or any(len(row) != 4 for row in rows):
            raise _invalid("params.matrix", "give 4 rows of 4 numbers")
        if [float(v) for v in rows[3]] != [0, 0, 0, 1]:
            raise _invalid("params.matrix", "the last row must be [0, 0, 0, 1], got %s" % rows[3])
        matrix = App.Matrix(*[v for row in rows for v in row])
        if abs(matrix.determinant()) < 1e-12:
            raise _invalid("params.matrix", "is singular (determinant 0); it would flatten the mesh")
        return matrix
    scale = params.get("scale", 1)
    factors = scale if isinstance(scale, list) else [scale] * 3
    if len(factors) != 3:
        raise _invalid("params.scale", "give one factor or 3 factors [x, y, z], got %s" % scale)
    if min(factors) <= 0:
        raise _invalid("params.scale", "factors must be > 0, got %s" % scale)
    matrix = App.Matrix()
    matrix.scale(App.Vector(*factors))
    return pd._offset(params).toMatrix().multiply(matrix)


def transform(params):
    matrix = _transform_matrix(params)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    mesh = obj.Mesh.copy()
    placement = obj.Placement.toMatrix()
    mesh.transform(placement.inverse().multiply(matrix).multiply(placement))  # copy points are local; keep placement
    obj.Mesh = mesh
    return {"name": obj.Name, "label": obj.Label, "placement": fmt.placement(obj.Placement), "mesh": _info(obj.Mesh)}


# --- mesh.demolding (Mesh_Demolding, without the interactive rotation) ---------------------------------------------


def demolding(params):
    direction = pd._vector(params.get("direction", [0, 0, 1]), "params.direction")
    if direction.Length == 0:
        raise _invalid("params.direction", "must not be [0, 0, 0]")
    draft = params.get("draft_angle", 3)
    if not 0 <= draft < 90:
        raise _invalid("params.draft_angle", "must be >= 0 and < 90 degrees, got %s" % draft)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    direction.normalize()
    limit = math.sin(math.radians(draft))
    faces = {name: {"facets": 0, "area": 0.0} for name in ("draws", "low_draft", "undercut")}
    for facet in obj.Mesh.Facets:  # normals in document coordinates
        along = facet.Normal.dot(direction)
        face = faces["draws" if along > limit else "undercut" if along < -limit else "low_draft"]
        face["facets"] += 1
        face["area"] += facet.Area
    for face in faces.values():
        face["area"] = fmt.num(face["area"])
    return {"name": obj.Name, "label": obj.Label, "direction": fmt.vec(direction), "draft_angle": draft,
            "faces": faces}  # fmt: skip


# --- mesh.boolean (Mesh_Union, Mesh_Difference, Mesh_Intersection) -------------------------------------------------

# The GUI commands call OpenSCAD; these are FreeCAD's own mesh set operations, which need nothing external.
_BOOLEANS = {"union": ("unite", "Union"), "difference": ("difference", "Difference"),
             "intersection": ("intersect", "Intersection")}  # fmt: skip


def _mesh_ref(doc, params, field):
    try:
        return _mesh(doc, {"mesh": params[field]})
    except ToolError as err:
        hint = "; tessellate a shape with mesh.from_shape first" if err.code == BAD_REFERENCE else ""
        raise ToolError(err.code, err.message.replace("params.mesh", "params." + field) + hint,
                        {"path": "params." + field})  # fmt: skip


def boolean(params):
    doc = refs.find_document(params.get("document"))
    base, tool = _mesh_ref(doc, params, "base"), _mesh_ref(doc, params, "tool")
    if base == tool:
        raise _invalid("params.tool", "is the same mesh as base; give another mesh")
    method, name = _BOOLEANS[params["operation"]]
    mesh = getattr(base.Mesh, method)(tool.Mesh)  # in document coordinates
    if not mesh.CountFacets:
        raise ToolError(EXECUTION_ERROR, "mesh.boolean: the %s of %r and %r is empty; check that they overlap and "
                        "are closed (mesh.evaluate)" % (params["operation"], base.Name, tool.Name))  # fmt: skip
    feature = _new_feature(doc, mesh, name)
    return {"name": feature.Name, "label": feature.Label, "operation": params["operation"], "base": base.Name,
            "tool": tool.Name, "mesh": _info(feature.Mesh)}  # fmt: skip


# --- mesh.merge (Mesh_Merge), mesh.split_components (Mesh_SplitComponents) ----------------------------------------


def merge(params):
    import Mesh

    names = params["meshes"]
    if len(names) < 2:
        raise _invalid("params.meshes", "give at least two meshes")
    doc = refs.find_document(params.get("document"))
    objs = [_mesh_ref(doc, {"meshes[%d]" % i: n}, "meshes[%d]" % i) for i, n in enumerate(names)]
    for obj in objs:
        if objs.count(obj) > 1:
            raise _invalid("params.meshes", "lists %r twice; give each mesh once" % obj.Name)
    mesh = Mesh.Mesh()
    for obj in objs:
        part = Mesh.Mesh()
        part.addFacets(obj.Mesh.Topology, False)  # Topology is in document coordinates; addMesh drops placements
        mesh.addMesh(part)
    feature = _new_feature(doc, mesh, "Mesh")
    return {"name": feature.Name, "label": feature.Label, "sources": [o.Name for o in objs],
            "components": feature.Mesh.countComponents(), "mesh": _info(feature.Mesh)}  # fmt: skip


def split_components(params):
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    parts = obj.Mesh.getSeparateComponents()
    if len(parts) < 2:
        raise ToolError(EXECUTION_ERROR, "mesh.split_components: %r has one component; nothing to split" % obj.Name)
    features = [_new_feature(doc, part, obj.Name + "_Component") for part in parts]
    return {"source": obj.Name, "components": [{"name": f.Name, "label": f.Label, "mesh": _info(f.Mesh)}
                                               for f in features]}  # fmt: skip


# --- mesh.remove_components (Mesh_RemoveComponents, the non-interactive Mesh_RemoveCompByHand) ---------------------


def remove_components(params):
    limit = params["max_facets"]
    if limit < 1:
        raise _invalid("params.max_facets", "must be >= 1, got %s" % limit)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    sizes = sorted(part.CountFacets for part in obj.Mesh.getSeparateComponents())
    removed = sum(1 for size in sizes if size <= limit)
    if not removed:
        raise ToolError(EXECUTION_ERROR, "mesh.remove_components: no component of %r has at most %d facets; the "
                        "smallest has %d" % (obj.Name, limit, sizes[0]))  # fmt: skip
    if removed == len(sizes):
        raise ToolError(EXECUTION_ERROR, "mesh.remove_components: every component of %r has at most %d facets; "
                        "nothing would be left (sizes %s)" % (obj.Name, limit, sizes))  # fmt: skip
    mesh = obj.Mesh.copy()
    mesh.removeComponents(limit)  # removes the components with at most limit facets (26.3)
    result = _edit(obj, mesh, {"removed_components": removed})
    result["after"]["components"] = obj.Mesh.countComponents()
    return result


# --- mesh.segment (Mesh_Segmentation, Mesh_SegmentationBestFit) ----------------------------------------------------

_SURFACES = {"plane": "Plane", "cylinder": "Cylinder", "sphere": "Sphere"}


def _segments(mesh, params):
    method, surface = params["method"], params.get("surface")
    if method == "planar" and surface is not None:
        raise _invalid("params.surface", "is a setting of best_fit and curvature, not planar")
    if method != "planar" and surface is None:
        raise _invalid("params.surface", "is required for %s: plane, cylinder or sphere" % method)
    if "radius" in params and method != "curvature":
        raise _invalid("params.radius", "is a setting of method curvature, not %s" % method)
    if method == "curvature" and (surface == "plane") == ("radius" in params):
        raise _invalid("params.radius", "is required for a curvature cylinder or sphere, and not for a plane")
    if params.get("radius", 1) <= 0:
        raise _invalid("params.radius", "must be > 0 mm, got %s" % params["radius"])
    deviation = params.get("deviation", 0.01 if method != "curvature" else 0.1)
    if deviation <= 0:
        raise _invalid("params.deviation", "must be > 0, got %s" % deviation)
    least = params.get("min_facets", 1)
    if least < 1:
        raise _invalid("params.min_facets", "must be >= 1, got %s" % least)
    if method == "planar":
        return mesh.getPlanarSegments(deviation, least)
    if method == "best_fit":
        return mesh.getSegmentsOfType(_SURFACES[surface], deviation, least)
    k = 1.0 / params["radius"] if surface != "plane" else 0.0
    return mesh.getSegmentsByCurvature([(k, k if surface == "sphere" else 0.0, deviation, deviation, least)])


def segment(params):
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    found = [indices for indices in _segments(obj.Mesh, params) if indices]
    if not found:
        raise ToolError(EXECUTION_ERROR, "mesh.segment: no segment of %r matches; give a larger deviation or a "
                        "smaller min_facets" % obj.Name)  # fmt: skip
    group = doc.addObject("App::DocumentObjectGroup", obj.Name + "_Segments")
    segments = []
    for indices in found:
        feature = _new_feature(doc, obj.Mesh.meshFromSegment(indices), obj.Name + "_Segment")
        group.addObject(feature)
        info = _info(feature.Mesh)
        segments.append({"name": feature.Name, "label": feature.Label, "facets": info["facets"],
                         "area": info["area"], "bbox": info["bbox"]})  # fmt: skip
    return {"source": obj.Name, "method": params["method"], "group": group.Name, "segments": segments}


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
_VEC3 = {"type": "array", "items": {"type": "number"}}


def _schema(required, **properties):
    properties = dict({"document": DOCUMENT_PARAM}, **properties)
    return {"type": "object", "additionalProperties": False, "required": required, "properties": properties}


DECIMATE_INPUT = _schema(
    ["mesh"], mesh=_MESH_PARAM,
    target_facets={"type": "integer", "description": "Facet count to reduce to, >= 1 and below the current count."},
    reduction=_number("Instead of target_facets: fraction of facets to remove, between 0 and 1."),
    tolerance=_number("reduction: largest allowed surface error, mm > 0; default 0.1."),
)  # fmt: skip
SMOOTH_INPUT = _schema(
    ["mesh"], mesh=_MESH_PARAM,
    method={"type": "string", "enum": list(_SMOOTHERS), "description": "laplace (default; shrinks), taubin "
            "(keeps the volume better), plane_fit, median_filter."},
    iterations={"type": "integer", "description": "Smoothing passes, >= 1; default 1."},
    **{"lambda": _number("laplace, taubin: step size > 0."), "micro": _number("taubin: inflating step size > 0.")},
)  # fmt: skip
TRANSFORM_INPUT = _schema(
    ["mesh"], mesh=_MESH_PARAM,
    scale={"type": ["number", "array"], "items": {"type": "number"}, "description": "Factor > 0, or [x, y, z] "
           "factors, about the document origin."},
    rotation=dict(pd.INPUT["properties"]["rotation"], description="{axis, angle} about the document origin, "
                  "after scale."),
    position=dict(_VEC3, description="[x, y, z] move in mm, after scale and rotation."),
    matrix={"type": "array", "items": {"type": "array", "items": {"type": "number"}}, "description": "4 rows of "
            "4 numbers, the last [0, 0, 0, 1]; given alone."},
)  # fmt: skip
DEMOLDING_INPUT = _schema(
    ["mesh"], mesh=_MESH_PARAM,
    direction=dict(_VEC3, description="Pull direction [x, y, z]; default [0, 0, 1]."),
    draft_angle=_number("Least draft angle in degrees, >= 0 and < 90; default 3."),
)  # fmt: skip
BOOLEAN_INPUT = _schema(
    ["operation", "base", "tool"],
    operation={"type": "string", "enum": list(_BOOLEANS), "description": "union, difference (base minus tool) "
               "or intersection."},
    base=dict(_MESH_PARAM, description="First mesh (name or label)."),
    tool=dict(_MESH_PARAM, description="Second mesh (name or label)."),
)  # fmt: skip
MERGE_INPUT = _schema(["meshes"], meshes={"type": "array", "items": {"type": "string"}, "description": "Two or "
                      "more meshes (names or labels)."})  # fmt: skip
SPLIT_INPUT = _schema(["mesh"], mesh=_MESH_PARAM)
REMOVE_COMPONENTS_INPUT = _schema(
    ["mesh", "max_facets"], mesh=_MESH_PARAM,
    max_facets={"type": "integer", "description": "Remove every component with at most this many facets, >= 1."},
)  # fmt: skip
SEGMENT_INPUT = _schema(
    ["mesh", "method"], mesh=_MESH_PARAM,
    method={"type": "string", "enum": ["planar", "best_fit", "curvature"], "description": "planar: flat "
            "regions; best_fit: regions fitting surface; curvature: regions with the curvature of surface."},
    surface={"type": "string", "enum": list(_SURFACES), "description": "best_fit, curvature, required."},
    radius=_number("curvature cylinder or sphere, required: its radius, mm > 0."),
    deviation=_number("Allowed deviation, > 0: planar and best_fit distance (default 0.01 mm), curvature "
                      "tolerance (default 0.1)."),
    min_facets={"type": "integer", "description": "Smallest segment, in facets, >= 1; default 1."},
)  # fmt: skip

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

DECIMATE_DOC = (
    "Decimate a mesh in place, one undo step (Mesh_Decimating): reduce to target_facets, or remove a reduction "
    "fraction of the facets within tolerance (mm). The result gives the summary before and after. A call that "
    "removes nothing is an error."
)
SMOOTH_DOC = (
    "Smooth a mesh in place, one undo step (Mesh_Smoothing): method laplace (lambda), taubin (lambda, micro; "
    "keeps the volume better), plane_fit or median_filter, with iterations. The result gives the summary before "
    "and after and the largest vertex displacement."
)
TRANSFORM_DOC = (
    "Transform a mesh's geometry in document coordinates, one undo step (Mesh_Scale, Mesh_Transform): scale "
    "(one factor or [x, y, z]), then rotation, then position, all about the document origin; or a 4x4 matrix "
    "alone. The object's placement is kept. To move the object instead, set its Placement with object.set."
)
DEMOLDING_DOC = (
    "Check a mesh for demolding along a pull direction, read-only (Mesh_Demolding without the interactive "
    "rotation). Each facet is classed by the angle of its normal to direction: draws (leaves the mold), "
    "low_draft (within draft_angle of the pull direction's perpendicular, so it drags) or undercut (faces "
    "against the pull; the other mold half or a slide). Gives facets and area per class."
)
BOOLEAN_DOC = (
    "Mesh boolean into a new Mesh::Feature (Mesh_Union, Mesh_Difference, Mesh_Intersection): union, difference "
    "(base minus tool) or intersection of two closed meshes, in document coordinates; the inputs are kept. Uses "
    "FreeCAD's mesh set operations, not OpenSCAD. For Part shapes, tessellate with mesh.from_shape first, or use "
    "part.boolean on the shapes. An empty result is an error."
)
MERGE_DOC = (
    "Merge meshes into one new Mesh::Feature (Mesh_Merge), in document coordinates; the inputs are kept. The "
    "result keeps each input as a separate component."
)
SPLIT_DOC = (
    "Split a mesh into one new Mesh::Feature per connected component (Mesh_SplitComponents); the input is kept. "
    "A mesh with one component is an error."
)
REMOVE_COMPONENTS_DOC = (
    "Remove small components of a mesh in place, one undo step (Mesh_RemoveComponents; the non-interactive "
    "Mesh_RemoveCompByHand): every component with at most max_facets facets goes. Removing none, or all, is an "
    "error that gives the component sizes."
)
SEGMENT_DOC = (
    "Segment a mesh into new Mesh::Features in a group (Mesh_Segmentation, Mesh_SegmentationBestFit): method "
    "planar (flat regions), best_fit with surface plane, cylinder or sphere (regions within deviation of a fitted "
    "surface), or curvature with surface and radius (regions with that curvature). min_facets drops small "
    "segments. Gives facets, area and bounding box per segment; no match is an error."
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
    for tool, doc, example, schema, func, mutating in (
        ("decimate", DECIMATE_DOC, {"mesh": "Mesh", "target_facets": 2000}, DECIMATE_INPUT, decimate, True),
        ("smooth", SMOOTH_DOC, {"mesh": "Mesh", "method": "taubin", "iterations": 5}, SMOOTH_INPUT, smooth, True),
        ("transform", TRANSFORM_DOC, {"mesh": "Mesh", "scale": 25.4}, TRANSFORM_INPUT, transform, True),
        ("demolding", DEMOLDING_DOC, {"mesh": "Mesh", "direction": [0, 0, 1], "draft_angle": 2}, DEMOLDING_INPUT,
         demolding, False),
        ("boolean", BOOLEAN_DOC, {"operation": "difference", "base": "Mesh", "tool": "Mesh001"}, BOOLEAN_INPUT,
         boolean, True),
        ("merge", MERGE_DOC, {"meshes": ["Mesh", "Mesh001"]}, MERGE_INPUT, merge, True),
        ("split_components", SPLIT_DOC, {"mesh": "Mesh"}, SPLIT_INPUT, split_components, True),
        ("remove_components", REMOVE_COMPONENTS_DOC, {"mesh": "Mesh", "max_facets": 20}, REMOVE_COMPONENTS_INPUT,
         remove_components, True),
        ("segment", SEGMENT_DOC, {"mesh": "Mesh", "method": "planar", "min_facets": 2}, SEGMENT_INPUT, segment,
         True),
    ):  # fmt: skip
        registry.register("mesh." + tool, _with_example(doc, example), schema, func, mutating=mutating)
