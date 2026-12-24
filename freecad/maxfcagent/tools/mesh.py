# SPDX-License-Identifier: LGPL-3.0-only
"""Mesh and MeshPart tools. Wave 5, odd/tasks/wave5-measure-material-io.md.

T6: mesh.from_shape, mesh.primitive, mesh.evaluate and mesh.repair. T7: mesh.decimate, mesh.smooth, mesh.transform,
mesh.demolding, mesh.boolean, mesh.merge, mesh.split_components, mesh.remove_components, mesh.segment, the cuts
(mesh.trim_plane, mesh.cross_sections, mesh.polygon_cut), the MeshPart tools (mesh.section, mesh.project,
mesh.curve_on_mesh, mesh.boundary) and the external ones (the netgen method of mesh.from_shape, mesh.remesh_gmsh,
mesh.unwrap, mesh.unwrap_face). The shared helpers come first (mesh summary, evaluation, mesh feature creation), then
one section per tool.

In-place edits copy obj.Mesh (it carries the placement), change the copy and assign it back, as one undo step. Mesh
kernel calls on such a copy (trimByPlane, crossSections, trim, section, the MeshPart projections) work in document
coordinates; MeshPart.wireFromMesh and wireFromSegment do not, so their wires get the placement applied.
"""

import functools
import math
import os
import shutil
# Audited: only runs gmsh, with an argument list and no shell (added nosec B404)
import subprocess  # nosec B404
import tempfile

import FreeCAD as App

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import limits
from . import partdesign_primitives as pd
from .document import DOCUMENT_PARAM
from .part_create import _PLANE_NORMALS
from .part_mesh import _mesh
from .part_shape import _fixed, _global, _shaped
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
_USER_SIZES = ("growth_rate", "segments_per_edge", "segments_per_radius")
_NETGEN = ("fineness",) + _USER_SIZES + ("second_order", "optimize", "allow_quad", "max_length", "min_length")
_METHODS = {"standard": _STANDARD, "mefisto": _MEFISTO, "netgen": _NETGEN}
_FINENESS = ("very_coarse", "coarse", "moderate", "fine", "very_fine")  # MeshPart's Fineness 0 to 4


@functools.lru_cache(maxsize=None)
def _netgen_available():
    """Whether this FreeCAD's MeshPart is built with Netgen: without it meshFromShape rejects the Netgen keywords.
    Probed once per process; a probe that fails in any way counts as no Netgen."""
    import MeshPart
    import Part

    try:
        MeshPart.meshFromShape(Shape=Part.makeBox(1, 1, 1), Fineness=0)
    except Exception:  # TypeError without Netgen; a Netgen that cannot mesh a box is not usable either
        return False
    return True


def _netgen_settings(params):
    user = [field for field in _USER_SIZES if field in params]
    if user:  # the second Netgen signature: sizes instead of a fineness, and no lengths
        if "fineness" in params:
            raise _invalid("params." + user[0], "sets the sizes instead of fineness; give fineness, or "
                           "growth_rate, segments_per_edge and segments_per_radius")  # fmt: skip
        for field in _USER_SIZES:
            if field not in params:
                raise _invalid("params." + field, "is required with %s (sizes instead of fineness)" % user[0])
        for field in ("max_length", "min_length"):
            if field in params:
                raise _invalid("params." + field, "is a setting of fineness, not of growth_rate and the segments")
        if not 0 < params["growth_rate"] <= 1:
            raise _invalid("params.growth_rate", "must be > 0 and <= 1, got %s" % params["growth_rate"])
        for field in _USER_SIZES[1:]:
            if params[field] <= 0:
                raise _invalid("params." + field, "must be > 0, got %s" % params[field])
        settings = {field: params[field] for field in _USER_SIZES}
    else:
        settings = {"fineness": params.get("fineness", "moderate")}
        if params.get("max_length", 1) <= 0:
            raise _invalid("params.max_length", "must be > 0 mm, got %s" % params["max_length"])
        if params.get("min_length", 0) < 0:
            raise _invalid("params.min_length", "must be >= 0 mm, got %s" % params["min_length"])
        if "max_length" in params and params.get("min_length", 0) > params["max_length"]:
            raise _invalid("params.min_length", "must not exceed max_length (%s mm), got %s"
                           % (params["max_length"], params["min_length"]))  # fmt: skip
        settings.update((field, params[field]) for field in ("max_length", "min_length") if field in params)
    settings.update(second_order=params.get("second_order", False), optimize=params.get("optimize", True),
                    allow_quad=params.get("allow_quad", False))  # fmt: skip
    return settings


def _netgen_mesh(shape, settings):
    import MeshPart

    kwargs = {"SecondOrder": int(settings["second_order"]), "Optimize": int(settings["optimize"]),
              "AllowQuad": int(settings["allow_quad"])}  # fmt: skip
    if "fineness" in settings:
        kwargs["Fineness"] = _FINENESS.index(settings["fineness"])
        kwargs.update(MaxLength=settings.get("max_length", 0), MinLength=settings.get("min_length", 0))
    else:
        kwargs.update(GrowthRate=settings["growth_rate"], SegPerEdge=settings["segments_per_edge"],
                      SegPerRadius=settings["segments_per_radius"])  # fmt: skip
    return MeshPart.meshFromShape(Shape=shape, **kwargs)


def _from_shape_settings(params):
    method = params.get("method", "standard")
    for field in dict.fromkeys(_STANDARD + _MEFISTO + _NETGEN):
        if field in params and field not in _METHODS[method]:
            owners = " or ".join(name for name, fields in _METHODS.items() if field in fields)
            raise _invalid("params." + field, "is a setting of method %s, not %s" % (owners, method))
    if method == "netgen":
        if not _netgen_available():
            raise ToolError(EXECUTION_ERROR, "mesh.from_shape: method netgen needs FreeCAD built with Netgen, and "
                            "this FreeCAD is not; use method standard or mefisto")  # fmt: skip
        return method, _netgen_settings(params)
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
    if settings["angular_deflection"] < limits.MIN_ANGLE:
        raise _invalid("params.angular_deflection", "the limit is %s degree or more, got %s: FreeCAD would freeze on a "
                       "round face; give a smaller linear_deflection instead"
                       % (limits.MIN_ANGLE, settings["angular_deflection"]))  # fmt: skip
    return method, settings


def _check_facets(shapes, method, settings):
    """Refuse settings that make too many triangles of ``shapes`` together, before they are meshed."""
    if method == "standard":
        facets = sum(limits.curved_facets(shape, settings["linear_deflection"], settings["relative"]) for shape in shapes)
        limits.within("params.linear_deflection", facets, limits.CURVED_FACETS, "triangles", "give a larger "
                      "linear_deflection" + (", or fewer objects" if len(shapes) > 1 else ""))  # fmt: skip
    elif "max_length" in settings:
        limits.within("params.max_length", limits.cells(sum(shape.Area for shape in shapes), settings["max_length"], 2),
                      limits.MEFISTO_CELLS if method == "mefisto" else limits.NETGEN_CELLS, "squares of max_length",
                      "give a larger max_length" + (", or method standard" if method == "mefisto" else ""))  # fmt: skip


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
    _check_facets([shape], method, settings)
    if method == "mefisto":
        mesh = MeshPart.meshFromShape(Shape=shape, MaxLength=settings["max_length"])
    elif method == "netgen":
        mesh = _netgen_mesh(shape, settings)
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
    if shape in ("cylinder", "cone"):  # the defaults are FreeCAD's
        facets = 2 * values.get("sampling", 50) * limits.ratio(values["length"], values.get("edge_length", 1))
        limits.within("params.edge_length", facets, limits.FACETS, "triangles", "give a larger edge_length or a "
                      "smaller sampling")  # fmt: skip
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
    limits.within("params.iterations", iterations * obj.Mesh.CountFacets, limits.SMOOTHING, "triangle smoothings "
                  "(iterations x facets)", "give fewer iterations, or decimate the mesh first")  # fmt: skip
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


# --- shared by the cuts and the MeshPart tools ---------------------------------------------------------------------


def _direction(params, field="direction", default=None):
    direction = pd._vector(params.get(field, default), "params." + field)
    if direction.Length == 0:
        raise _invalid("params." + field, "must not be [0, 0, 0]")
    direction.normalize()
    return direction


def _plane(params):
    base = pd._vector(params["base"], "params.base")
    return base, _direction(params, "normal")


def _world(mesh):
    """A copy of mesh in document coordinates and without a placement, for calls that ignore a mesh's placement."""
    import Mesh

    world = Mesh.Mesh()
    world.addFacets(mesh.Topology, False)
    return world


def _wires(polylines):
    """Part wires from polylines (lists of vectors), without repeated consecutive vertices."""
    import Part

    wires = []
    for line in polylines:
        kept = [v for i, v in enumerate(line) if not i or (v - line[i - 1]).Length > 1e-7]
        if len(kept) >= 2:
            wires.append(Part.makePolygon(kept))
    return wires


def _wire_feature(doc, name, wires, tool, source):
    import Part

    hint = "Check the input with mesh.evaluate."
    return _fixed(doc, name, Part.Compound(wires), tool, hint, [source])


# --- mesh.trim_plane (Mesh_TrimByPlane) ----------------------------------------------------------------------------


def trim_plane(params):
    base, normal = _plane(params)
    keep = params["keep"]
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    mesh = obj.Mesh.copy()
    mesh.trimByPlane(base, normal if keep == "below" else normal * -1)  # removes the side the normal faces
    box = _bbox(obj.Mesh)
    if not mesh.CountFacets:
        raise ToolError(EXECUTION_ERROR, "mesh.trim_plane: keeping the side %s the plane removes every facet of %r "
                        "(it spans %s to %s); keep the other side or move the plane"
                        % (keep, obj.Name, box["min"], box["max"]))  # fmt: skip
    if mesh.Topology == obj.Mesh.Topology:
        raise ToolError(EXECUTION_ERROR, "mesh.trim_plane: the plane does not cut %r, which spans %s to %s; nothing "
                        "to trim on the %s side" % (obj.Name, box["min"], box["max"], keep))  # fmt: skip
    return _edit(obj, mesh, {"keep": keep})


# --- mesh.cross_sections (Mesh_CrossSections) ----------------------------------------------------------------------


def cross_sections(params):
    positions, plane = params["positions"], params["plane"]
    if not positions:
        raise _invalid("params.positions", "give at least one position")
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    normal = App.Vector(*_PLANE_NORMALS[plane])
    axis = {"XY": "z", "XZ": "y", "YZ": "x"}[plane]
    box = obj.Mesh.BoundBox
    low, high = getattr(box, axis.upper() + "Min"), getattr(box, axis.upper() + "Max")
    wires, sections = [], []
    for i, lines in enumerate(obj.Mesh.crossSections([(normal * p, normal) for p in positions], 1e-6, True)):
        found = _wires(lines)
        if not found:
            raise _invalid("params.positions[%d]" % i, "a %s plane at %s = %g cuts nothing; %r spans %g to %g"
                           % (plane, axis, positions[i], obj.Name, low, high))  # fmt: skip
        wires += found
        sections.append({"position": positions[i], "wires": len(found),
                         "length": fmt.num(sum(w.Length for w in found))})  # fmt: skip
    result = _wire_feature(doc, obj.Name + "_cs", wires, "mesh.cross_sections", obj.Name)
    result["sections"] = sections
    return result


# --- mesh.section (MeshPart_Section) -------------------------------------------------------------------------------


def section(params):
    import MeshPart

    plane = [field for field in ("base", "normal") if field in params]
    if plane and "object" in params:
        raise _invalid("params.object", "give object, or base and normal (a plane), not both")
    if not plane and "object" not in params:
        raise _invalid("params.normal", "give base and normal (a plane), or object (a shape or a mesh)")
    for field in ("base", "normal"):
        if plane and field not in params:
            raise _invalid("params." + field, "is required for a plane section (base and normal)")
    if plane:
        base, normal = _plane(params)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    if plane:
        lines, what = obj.Mesh.crossSections([(base, normal)], 1e-6, True)[0], "the plane"  # True: connected
    else:
        other = refs.find_object(doc, params["object"], "params.object")
        if other == obj:
            raise _invalid("params.object", "is the same mesh as mesh; give another object")
        if other.isDerivedFrom("Mesh::Feature"):
            tool = _world(other.Mesh)
        else:
            shape = _global(_shaped(doc, params["object"]))
            tool = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.1)  # the mesh.from_shape default
        lines, what = obj.Mesh.section(tool), repr(other.Name)
    wires = _wires(lines)
    if not wires:
        raise ToolError(EXECUTION_ERROR, "mesh.section: %s does not cut %r, which spans %s to %s"
                        % (what, obj.Name, _bbox(obj.Mesh)["min"], _bbox(obj.Mesh)["max"]))  # fmt: skip
    return _wire_feature(doc, obj.Name + "_Section", wires, "mesh.section", obj.Name)


# --- mesh.polygon_cut (Mesh_PolyCut, Mesh_PolyTrim, Mesh_PolySplit, Mesh_PolySegm) ---------------------------------


def _polygon(params):
    """The polygon corners projected on a plane across direction, and the 2D outline seen along direction."""
    direction = _direction(params, default=[0, 0, 1])
    polygon = params["polygon"]
    if len(polygon) < 3:
        raise _invalid("params.polygon", "give at least 3 corners [x, y, z], got %d" % len(polygon))
    corners = [pd._vector(corner, "params.polygon[%d]" % i) for i, corner in enumerate(polygon)]
    flat = [c - direction * (c - corners[0]).dot(direction) for c in corners]
    view = App.Rotation(App.Vector(0, 0, 1), direction).inverted()  # direction becomes z: x, y is the outline
    outline = [(view.multVec(c).x, view.multVec(c).y) for c in flat]
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1])) / 2
    if abs(area) < 1e-9:
        raise _invalid("params.polygon", "has no area seen along direction %s; give corners around an area"
                       % fmt.vec(direction))  # fmt: skip
    return direction, flat, view, outline


def _contains(outline, x, y):
    inside = False
    for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _inside_facets(mesh, view, outline):
    """Indices of the facets whose centre lies inside the outline, seen along the view direction."""
    points, facets = mesh.Topology
    inside = []
    for index, (a, b, c) in enumerate(facets):
        centre = view.multVec((points[a] + points[b] + points[c]) * (1.0 / 3))
        if _contains(outline, centre.x, centre.y):
            inside.append(index)
    return inside


def polygon_cut(params):
    direction, flat, view, outline = _polygon(params)
    operation = params["operation"]
    if "keep" in params and operation not in ("cut", "trim"):
        raise _invalid("params.keep", "is a setting of cut and trim, not %s" % operation)
    keep = params.get("keep", "outside")
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    inside = _inside_facets(obj.Mesh, view, outline)
    count = obj.Mesh.CountFacets
    if not inside:
        raise ToolError(EXECUTION_ERROR, "mesh.polygon_cut: no facet of %r has its centre inside the polygon seen "
                        "along direction %s; check the corners and the direction"
                        % (obj.Name, fmt.vec(direction)))  # fmt: skip
    mesh = obj.Mesh.copy()
    extra = {"operation": operation, "direction": fmt.vec(direction), "inside": len(inside)}
    if operation == "cut":
        removed = inside if keep == "outside" else sorted(set(range(count)) - set(inside))
        mesh.removeFacets(removed)
    elif operation == "trim":
        mesh.trim(flat, 0 if keep == "outside" else 1)  # 0 removes the inside, cutting facets along the outline
    elif operation == "split":
        mesh.removeFacets(inside)
    else:
        extra["segment"] = mesh.countSegments()
        mesh.addSegment(inside)
    if operation in ("cut", "trim"):
        extra["keep"] = keep
    if not mesh.CountFacets:
        raise ToolError(EXECUTION_ERROR, "mesh.polygon_cut: %s would remove every facet of %r; nothing would be "
                        "left" % (operation, obj.Name))  # fmt: skip
    if operation != "segment" and mesh.Topology == obj.Mesh.Topology:
        raise ToolError(EXECUTION_ERROR, "mesh.polygon_cut: every facet of %r is inside the polygon; nothing to "
                        "remove when keeping the inside" % obj.Name)  # fmt: skip
    if operation == "split":
        feature = _new_feature(doc, obj.Mesh.meshFromSegment(inside), obj.Name + "_Split")
        extra["split"] = {"name": feature.Name, "label": feature.Label, "mesh": _info(feature.Mesh)}
    return _edit(obj, mesh, extra)


# --- mesh.project, mesh.curve_on_mesh, mesh.boundary (MeshPart_CurveOnMesh, projectShapeOnMesh, wireFromSegment) ----


def _hit(mesh, location, direction):
    """The nearest mesh hit on the line through location along direction, or None. A line that runs exactly along
    mesh edges can miss facets in 26.3, so two lines 0.0001 mm aside, across the direction, are tried too."""
    across = App.Rotation(App.Vector(0, 0, 1), direction)
    hits = []
    for offset in (App.Vector(), App.Vector(1e-4, 0, 0), App.Vector(0, 1e-4, 0)):
        found = mesh.foraminate(tuple(location + across.multVec(offset)), tuple(direction))  # every hit on the line
        hits += [App.Vector(*hit) for hit in found.values()]
    return min(hits, key=lambda hit: (hit - location).Length) if hits else None


def _hits(mesh, coordinates, direction):
    """Each location projected on the mesh along direction (or against it)."""
    hits = []
    for i, coordinate in enumerate(coordinates):
        path = "params.coordinates[%d]" % i
        hit = _hit(mesh, pd._vector(coordinate, path), direction)
        if hit is None:
            raise _invalid(path, "%s does not hit the mesh along direction %s or against it"
                           % (coordinate, fmt.vec(direction)))  # fmt: skip
        hits.append(hit)
    return hits


def project(params):
    import MeshPart
    import Part

    if ("object" in params) == ("coordinates" in params):
        both = ", not both" if "object" in params else ""
        raise _invalid("params.object", "give object (a shape with edges) or coordinates" + both)
    if "coordinates" in params and not params["coordinates"]:
        raise _invalid("params.coordinates", "give at least one location [x, y, z]")
    direction = _direction(params)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    if "coordinates" in params:
        hits = _hits(obj.Mesh, params["coordinates"], direction)
        result = _fixed(doc, obj.Name + "_Projection", Part.Compound([Part.Vertex(h) for h in hits]),
                        "mesh.project", "Check the coordinates.", [obj.Name])  # fmt: skip
        result["projected"] = [fmt.vec(h) for h in hits]
        return result
    other = _shaped(doc, params["object"])
    shape = _global(other)
    if not shape.Edges:
        raise _invalid("params.object", "%r has no edges to project" % other.Name)
    wires = _wires(MeshPart.projectShapeOnMesh(shape, obj.Mesh, direction))
    if not wires:
        raise ToolError(EXECUTION_ERROR, "mesh.project: %r does not hit %r along direction %s or against it"
                        % (other.Name, obj.Name, fmt.vec(direction)))  # fmt: skip
    return _wire_feature(doc, obj.Name + "_Projection", wires, "mesh.project", obj.Name)


_CURVE_SAMPLES = 1000  # most path samples of one mesh.curve_on_mesh call (at least one per pair of coordinates)


def _band(mesh, a, b, direction, margin):
    """A copy of mesh cut to the band over the path from a to b seen along direction, widened by margin, so the
    samples of that path test only the facets near it instead of the whole mesh."""
    band = mesh.copy()
    along = (b - a) - direction * (b - a).dot(direction)
    if along.Length <= margin:  # one sample: cutting would cost more than it saves
        return band
    along.normalize()
    side = direction.cross(along)
    for base, normal in ((a - along * margin, along * -1), (b + along * margin, along),
                         (a + side * margin, side), (a - side * margin, side * -1)):  # fmt: skip
        band.trimByPlane(base, normal)  # removes the side the normal faces
    return band


def curve_on_mesh(params):
    import Part

    coordinates = params["coordinates"]
    if len(coordinates) < 2:
        raise _invalid("params.coordinates", "give at least 2 locations [x, y, z] for the curve to pass")
    curve = params.get("curve", "polyline")
    if "tolerance" in params and curve != "spline":
        raise _invalid("params.tolerance", "is a setting of curve spline, not %s" % curve)
    tolerance = params.get("tolerance", 0.1)
    if tolerance <= 0:
        raise _invalid("params.tolerance", "must be > 0 mm, got %s" % tolerance)
    direction = _direction(params)
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    mesh = obj.Mesh
    path = _hits(mesh, coordinates, direction)[:1]  # each location must lie over the mesh
    # projectShapeOnMesh would follow the mesh on both sides of a closed mesh, so sample the path between the
    # locations at about half the mean facet size and project each sample onto the near side. A fine mesh gets at
    # most _CURVE_SAMPLES samples, and each pair of locations tests only the facets in the band over its path.
    step = math.sqrt(2 * mesh.Area / mesh.CountFacets) / 2
    pairs = [(App.Vector(*coordinates[i]), App.Vector(*coordinates[i + 1])) for i in range(len(coordinates) - 1)]
    counts = [max(1, int(math.ceil(((b - a) - direction * (b - a).dot(direction)).Length / step))) for a, b in pairs]
    if sum(counts) > _CURVE_SAMPLES:
        counts = [max(1, count * _CURVE_SAMPLES // sum(counts)) for count in counts]
    for i, ((a, b), count) in enumerate(zip(pairs, counts)):
        band = _band(mesh, a, b, direction, step)
        found = [_hit(band, a + (b - a) * (k / count), direction) for k in range(1, count + 1)]
        if any(hit is None for hit in found):
            raise ToolError(EXECUTION_ERROR, "mesh.curve_on_mesh: the path between coordinates[%d] and "
                            "coordinates[%d] leaves %r; add locations over the mesh"
                            % (i, i + 1, obj.Name))  # fmt: skip
        path += found
    wires = _wires([path])
    if not wires:
        raise ToolError(EXECUTION_ERROR, "mesh.curve_on_mesh: the coordinates project to one location on %r; give "
                        "locations apart across direction" % obj.Name)  # fmt: skip
    if curve == "spline":
        try:
            spline = Part.BSplineCurve()
            spline.approximate(Points=[v.Point for v in wires[0].OrderedVertexes], Tolerance=tolerance)
            wires = [Part.Wire(spline.toShape())]
        except Exception as exc:  # an OCC failure: no document change was made yet
            raise ToolError(EXECUTION_ERROR, "mesh.curve_on_mesh: no spline fits the path on %r (%s); use curve "
                            "polyline or a larger tolerance" % (obj.Name, exc)) from exc  # fmt: skip
    result = _wire_feature(doc, obj.Name + "_Curve", wires, "mesh.curve_on_mesh", obj.Name)
    ends = wires[0].OrderedVertexes
    result.update(curve=curve, start=fmt.vec(ends[0].Point), end=fmt.vec(ends[-1].Point))
    return result


def boundary(params):
    import MeshPart

    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    mesh = obj.Mesh
    if "segment" in params:
        index, count = params["segment"], mesh.countSegments()
        if not count:
            raise _invalid("params.segment", "%r has no segments; mesh.from_shape segments or mesh.polygon_cut "
                           "segment make them" % obj.Name)  # fmt: skip
        if not 0 <= index < count:
            raise _invalid("params.segment", "must be 0 to %d, got %d" % (count - 1, index))
        found = MeshPart.wireFromSegment(mesh, mesh.getSegment(index))
    else:
        found = MeshPart.wireFromMesh(mesh)
        if not found:
            raise ToolError(EXECUTION_ERROR, "mesh.boundary: %r has no open edges (it is closed); give segment for "
                            "the outline of a segment" % obj.Name)  # fmt: skip
    matrix = mesh.Placement.toMatrix()  # these wires ignore the placement
    result = _wire_feature(doc, obj.Name + "_Boundary", [w.transformed(matrix) for w in found], "mesh.boundary",
                           obj.Name)  # fmt: skip
    result["wires"] = len(found)
    if "segment" in params:
        result["segment"] = params["segment"]
    return result


# --- mesh.remesh_gmsh (Mesh_RemeshGmsh, the Gmsh mesher) -----------------------------------------------------------

_GMSH_TIMEOUT = 300  # seconds
_GMSH_ALGORITHMS = {"mesh_adapt": 1, "automatic": 2, "delaunay": 5, "frontal": 6, "bamg": 7, "frontal_quad": 8,
                    "packing_parallelograms": 9, "quasi_structured_quad": 11}  # fmt: skip


def _gmsh_executable():
    """The gmsh program: the Mesh preference gmshExe (as Mesh_RemeshGmsh reads it), gmsh on PATH, or FreeCAD's own."""
    group = App.ParamGet("User parameter:BaseApp")
    for name in ("Preferences", "Mod", "Mesh"):  # ParamGet of the full path would create the missing groups
        if not group.HasGroup(name):
            group = None
            break
        group = group.GetGroup(name)
    configured = group.GetString("gmshExe") if group is not None else ""
    for candidate in (configured, shutil.which("gmsh"), os.path.join(App.getHomePath(), "bin", "gmsh")):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _gmsh_settings(params):
    settings = {"max_size": params["max_size"], "min_size": params.get("min_size", 0),
                "algorithm": params.get("algorithm", "automatic")}  # fmt: skip
    if settings["max_size"] <= 0:
        raise _invalid("params.max_size", "must be > 0 mm, got %s" % settings["max_size"])
    if not 0 <= settings["min_size"] <= settings["max_size"]:
        raise _invalid("params.min_size", "must be >= 0 and <= max_size (%s mm), got %s"
                       % (settings["max_size"], settings["min_size"]))  # fmt: skip
    if not 1 <= params.get("angle", 40) <= 135:
        raise _invalid("params.angle", "must be 1 to 135 degrees, got %s" % params["angle"])
    return settings


def _run_gmsh(executable, folder, source, settings):
    script = ['Merge "%s";' % source, "Mesh.Algorithm = %d;" % _GMSH_ALGORITHMS[settings["algorithm"]],
              "Mesh.CharacteristicLengthMax = %r;" % float(settings["max_size"]),
              "Mesh.CharacteristicLengthMin = %r;" % float(settings["min_size"])]  # fmt: skip
    if "angle" in settings:  # a mesh: split it into surfaces at sharp edges, then give each a geometry to remesh
        script += ["ClassifySurfaces{%r * Pi / 180, 1, 1};" % float(settings["angle"]), "CreateGeometry;"]
    with open(os.path.join(folder, "remesh.geo"), "w", encoding="utf-8") as geo:
        geo.write("\n".join(script) + "\n")
    output = os.path.join(folder, "output.stl")
    try:
        # Audited: the executable is the one _gmsh_executable found, the arguments are fixed, no shell
        # (added nosec B603)
        run = subprocess.run([executable, "-", "-bin", "-2", "remesh.geo", "-o", "output.stl"],  # nosec B603
                             cwd=folder, capture_output=True, text=True, errors="replace",
                             timeout=_GMSH_TIMEOUT)  # fmt: skip
    except subprocess.TimeoutExpired as exc:
        raise ToolError(EXECUTION_ERROR, "mesh.remesh_gmsh: gmsh timed out after %s s; give a larger max_size"
                        % _GMSH_TIMEOUT) from exc  # fmt: skip
    except OSError as exc:
        raise ToolError(EXECUTION_ERROR, "mesh.remesh_gmsh: gmsh failed to start (%s): %s" % (executable, exc)) from exc
    if run.returncode or not os.path.isfile(output):
        errors = [line.strip() for line in (run.stdout + run.stderr).splitlines() if "Error" in line]
        raise ToolError(EXECUTION_ERROR, "mesh.remesh_gmsh: gmsh failed (exit code %d): %s"
                        % (run.returncode, "; ".join(errors[:3]) or "no output"))  # fmt: skip
    return output


def remesh_gmsh(params):
    import Mesh

    settings = _gmsh_settings(params)
    doc = refs.find_document(params.get("document"))
    obj = refs.find_object(doc, params["object"], "params.object")
    if obj.isDerivedFrom("Mesh::Feature"):
        obj = _mesh_ref(doc, params, "object")
        settings["angle"] = params.get("angle", 40)
    else:
        if "angle" in params:
            raise _invalid("params.angle", "is a setting for a mesh (where to split it into surfaces), not a shape")
        obj = _shaped(doc, params["object"])
        if not obj.Shape.Faces:
            raise ToolError(BAD_REFERENCE, "params.object: %r has no faces to mesh" % obj.Name,
                            {"path": "params.object"})  # fmt: skip
    executable = _gmsh_executable()
    if executable is None:
        raise ToolError(EXECUTION_ERROR, "mesh.remesh_gmsh needs the gmsh program and none was found: set its "
                        "path in the Mesh preference gmshExe (BaseApp/Preferences/Mod/Mesh) or put gmsh on "
                        "PATH")  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="maxfcagent-gmsh-") as folder:  # gmsh writes only in here
        if "angle" in settings:
            source = "input.stl"
            _world(obj.Mesh).write(os.path.join(folder, source))
        else:
            source = "input.brep"
            _global(obj).exportBrep(os.path.join(folder, source))
        mesh = Mesh.Mesh(_run_gmsh(executable, folder, source, settings))
    if not mesh.CountFacets:
        raise ToolError(EXECUTION_ERROR, "mesh.remesh_gmsh: gmsh gave no triangles for %r" % obj.Name)
    feature = _new_feature(doc, mesh, obj.Name + "_Remesh")
    return {"name": feature.Name, "label": feature.Label, "source": obj.Name, "executable": executable,
            "settings": settings, "mesh": _info(feature.Mesh)}  # fmt: skip


# --- mesh.unwrap, mesh.unwrap_face (MeshPart_CreateFlatMesh, MeshPart_CreateFlatFace) ------------------------------


def _flatmesh():
    """FreeCAD's flatmesh module, or None in a FreeCAD built without it (it needs pybind11)."""
    try:
        import flatmesh
    except ImportError:
        return None
    return flatmesh


def _need_flatmesh(tool):
    module = _flatmesh()
    if module is None:
        raise ToolError(EXECUTION_ERROR, "%s needs FreeCAD's flatmesh module (MeshPart built with pybind11), and "
                        "this FreeCAD has none" % tool)  # fmt: skip
    return module


def unwrap(params):
    import MeshPart
    import numpy
    import Part

    flatmesh = _need_flatmesh("mesh.unwrap")
    doc = refs.find_document(params.get("document"))
    obj = _mesh(doc, params)
    if not MeshPart.wireFromMesh(obj.Mesh):
        raise ToolError(EXECUTION_ERROR, "mesh.unwrap: %r is closed; unwrapping needs an open mesh with a "
                        "boundary: cut it open first (mesh.polygon_cut, mesh.trim_plane)" % obj.Name)  # fmt: skip
    vertices, facets = obj.Mesh.Topology
    try:
        unwrapper = flatmesh.FaceUnwrapper(numpy.array([[v.x, v.y, v.z] for v in vertices]),
                                           numpy.array(facets, dtype=numpy.int64))  # fmt: skip
        unwrapper.findFlatNodes(5, 0.95)  # the settings of MeshPart_CreateFlatMesh
        boundaries = unwrapper.getFlatBoundaryNodes()
    except Exception as exc:
        raise ToolError(EXECUTION_ERROR, "mesh.unwrap: flatmesh cannot unwrap %r: %s" % (obj.Name, exc)) from exc
    wires = [Part.makePolygon([App.Vector(*node) for node in nodes]) for nodes in boundaries]
    result = _wire_feature(doc, obj.Name + "_Flat", wires, "mesh.unwrap", obj.Name)
    result["boundaries"] = [{"length": fmt.num(w.Length), "closed": w.isClosed()} for w in wires]
    return result


def unwrap_face(params):
    import Part

    flatmesh = _need_flatmesh("mesh.unwrap_face")
    doc = refs.find_document(params.get("document"))
    obj = _shaped(doc, params["object"])
    name = refs.subelement(obj, params["face"], "params.face", ("Face",))
    try:  # MeshPart_CreateFlatFace: a B-spline copy of the face whose poles are moved onto the unwrapped mesh
        surface = _global(obj).getElement(name).toNurbs().Faces[0].Surface
        surface.setUNotPeriodic()
        surface.setVNotPeriodic()
        spline = surface.toBSpline(1, "C0", "C0", 3, 3, 10)
        face = spline.toShape()
        face.tessellate(0.01)
        unwrapper = flatmesh.FaceUnwrapper(face)
        unwrapper.findFlatNodes(5, 0.99)
        poles = iter(unwrapper.interpolateFlatFace(face))
        for u in range(len(spline.getPoles())):
            for v in range(len(spline.getPoles()[0])):
                spline.setPole(u + 1, v + 1, App.Vector(*next(poles)))
        flat = spline.toShape()
    except Exception as exc:
        raise ToolError(EXECUTION_ERROR, "mesh.unwrap_face: flatmesh cannot unwrap %s of %r: %s"
                        % (name, obj.Name, exc)) from exc  # fmt: skip
    result = _fixed(doc, obj.Name + "_FlatFace", flat, "mesh.unwrap_face", "Give a face that unrolls (a cylinder, "
                    "cone or gently curved face).", [obj.Name])  # fmt: skip
    result["face"] = name
    return result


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
        "method": {"type": "string", "enum": list(_METHODS), "description": "standard (default): the OCC "
                   "tessellation, set by the deflections; mefisto: triangles no longer than max_length; netgen: the "
                   "Netgen mesher, set by fineness or by growth_rate and the segments."},
        "linear_deflection": _number("standard: largest distance from the surface to a triangle, mm > 0; default "
                                     "0.1. Smaller gives more triangles."),
        "angular_deflection": _number("standard: largest angle between neighbour triangles on a curve, degrees, "
                                      ">= 1 and <= 180; default 28.65 (0.5 rad)."),
        "relative": {"type": "boolean", "description": "standard: linear_deflection is relative to each edge "
                     "length; default false."},
        "segments": {"type": "boolean", "description": "standard: one mesh segment per face of the shape; "
                     "default false."},
        "max_length": _number("mefisto, required: longest triangle edge, mm > 0. netgen with fineness: longest "
                              "element edge, mm > 0."),
        "fineness": {"type": "string", "enum": list(_FINENESS), "description": "netgen: element size preset; "
                     "default moderate."},
        "min_length": _number("netgen with fineness: shortest element edge, mm >= 0 and <= max_length."),
        "growth_rate": _number("netgen, instead of fineness: how fast elements grow, > 0 and <= 1; needs "
                               "segments_per_edge and segments_per_radius."),
        "segments_per_edge": dict(_number("netgen, with growth_rate: elements per edge, > 0."),
                                  maximum=limits.SEGMENTS),
        "segments_per_radius": dict(_number("netgen, with growth_rate: elements per radius of curvature, > 0."),
                                    maximum=limits.SEGMENTS),
        "second_order": {"type": "boolean", "description": "netgen: second-order elements; default false."},
        "optimize": {"type": "boolean", "description": "netgen: optimise the surface mesh; default true."},
        "allow_quad": {"type": "boolean", "description": "netgen: quad-dominated mesh (quads split into "
                       "triangles); default false."},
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
        "sampling": {"type": "integer", "maximum": limits.SAMPLING, "description": "cylinder, cone, sphere, "
                     "ellipsoid, torus: points around a circle, >= 3; default 50."},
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
_COORDINATES = {"type": "array", "items": _VEC3}
_PROJECTION = dict(_VEC3, description="Projection direction [x, y, z]; the projection hits the mesh along it or "
                   "against it.")  # fmt: skip
TRIM_PLANE_INPUT = _schema(
    ["mesh", "base", "normal", "keep"], mesh=_MESH_PARAM,
    base=dict(_VEC3, description="A location on the plane [x, y, z], document coordinates."),
    normal=dict(_VEC3, description="Plane normal [x, y, z]."),
    keep={"type": "string", "enum": ["below", "above"], "description": "Side to keep: below (against the normal) "
          "or above (the side the normal faces)."},
)  # fmt: skip
CROSS_SECTIONS_INPUT = _schema(
    ["mesh", "plane", "positions"], mesh=_MESH_PARAM,
    plane={"type": "string", "enum": list(_PLANE_NORMALS), "description": "Planes parallel to XY (positions "
           "along z), XZ (along y) or YZ (along x)."},
    positions={"type": "array", "items": {"type": "number"}, "description": "Plane offsets along the axis, mm."},
)  # fmt: skip
SECTION_INPUT = _schema(
    ["mesh"], mesh=_MESH_PARAM,
    base=dict(_VEC3, description="Plane section: a location on the plane [x, y, z]; with normal."),
    normal=dict(_VEC3, description="Plane section: the plane normal [x, y, z]; with base."),
    object={"type": "string", "description": "Instead of a plane: a Part or PartDesign object, or another mesh "
            "(name or label)."},
)  # fmt: skip
POLYGON_CUT_INPUT = _schema(
    ["mesh", "polygon", "operation"], mesh=_MESH_PARAM,
    polygon={"type": "array", "items": _VEC3, "description": "3 or more corners [x, y, z] of a closed outline, "
             "in order; projected along direction."},
    direction=dict(_VEC3, description="View direction [x, y, z] the outline is seen along; default [0, 0, 1]."),
    operation={"type": "string", "enum": ["cut", "trim", "split", "segment"], "description": "cut: remove "
               "whole facets; trim: cut the facets along the outline; split: move the inside to a new mesh; "
               "segment: add the inside as a mesh segment."},
    keep={"type": "string", "enum": ["outside", "inside"], "description": "cut, trim: what stays; default "
          "outside (the inside is removed)."},
)  # fmt: skip
PROJECT_INPUT = _schema(
    ["mesh", "direction"], mesh=_MESH_PARAM, direction=_PROJECTION,
    object={"type": "string", "description": "Part or PartDesign object whose edges are projected (name or "
            "label)."},
    coordinates=dict(_COORDINATES, description="Instead of object: locations [x, y, z] to project."),
)  # fmt: skip
CURVE_ON_MESH_INPUT = _schema(
    ["mesh", "coordinates", "direction"], mesh=_MESH_PARAM, direction=_PROJECTION,
    coordinates=dict(_COORDINATES, description="2 or more locations [x, y, z] the curve passes, in order."),
    curve={"type": "string", "enum": ["polyline", "spline"], "description": "polyline (default) along the "
           "facets, or a B-spline approximating it."},
    tolerance=_number("spline: largest distance from the polyline, mm > 0; default 0.1."),
)  # fmt: skip
BOUNDARY_INPUT = _schema(
    ["mesh"], mesh=_MESH_PARAM,
    segment={"type": "integer", "description": "Outline this mesh segment (index from 0) instead of the open "
             "edges."},
)  # fmt: skip
REMESH_GMSH_INPUT = _schema(
    ["object", "max_size"],
    object={"type": "string", "description": "A mesh, or a Part or PartDesign object with faces (name or "
            "label)."},
    max_size=_number("Largest element size, mm > 0."),
    min_size=_number("Smallest element size, mm >= 0 and <= max_size; default 0."),
    algorithm={"type": "string", "enum": list(_GMSH_ALGORITHMS), "description": "Gmsh 2D algorithm; default "
               "automatic."},
    angle=_number("Mesh input: edges sharper than this angle (degrees, 1 to 135) split it into surfaces; default "
                  "40."),
)  # fmt: skip
UNWRAP_INPUT = _schema(["mesh"], mesh=_MESH_PARAM)
UNWRAP_FACE_INPUT = _schema(
    ["object", "face"],
    object={"type": "string", "description": "Part or PartDesign object (name or label)."},
    face={"type": "string", "description": "Face to unwrap, e.g. Face1."},
)  # fmt: skip

FROM_SHAPE_DOC = (
    "Mesh from a shape (Mesh_FromPartShape, MeshPart_Mesher standard, Mefisto and Netgen): triangulate the faces "
    "of a Part or PartDesign object into a new Mesh::Feature at the document root, in document coordinates (a "
    "Body or App::Part placement applied). Tessellation settings: method standard with linear_deflection, "
    "angular_deflection, relative, segments; method mefisto with max_length; method netgen with fineness (and "
    "max_length, min_length) or growth_rate, segments_per_edge, segments_per_radius, plus second_order, optimize, "
    "allow_quad (refused when FreeCAD lacks Netgen). For the Gmsh mesher use mesh.remesh_gmsh. The mesh is a "
    "plain copy that does not follow later edits of the shape. The result gives the facet and vertex counts, "
    "area, volume (closed meshes), solid and bounding box."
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

TRIM_PLANE_DOC = (
    "Trim a mesh by a plane in place, one undo step (Mesh_TrimByPlane): the plane through base with normal cuts "
    "the facets it crosses; keep below (against the normal) or above. The cut stays open. A plane that misses "
    "the mesh, or would remove every facet, is an error."
)
CROSS_SECTIONS_DOC = (
    "Mesh cross sections (Mesh_CrossSections): planes parallel to XY, XZ or YZ at positions along the axis cut "
    "the mesh into wires, collected in one new Part::Feature (a fixed shape). Gives wires and length per plane; "
    "a plane that cuts nothing is an error. For a Part shape use part.cross_sections."
)
SECTION_DOC = (
    "Section a mesh with a plane or with a shape or another mesh (MeshPart_Section): the intersection wires go "
    "into a new Part::Feature (a fixed shape), in document coordinates. Plane: base and normal. Object: a Part "
    "or PartDesign object (tessellated at 0.1 mm) or a mesh. No intersection is an error."
)
POLYGON_CUT_DOC = (
    "Cut a mesh with a polygon given in coordinates, seen along a view direction (the non-interactive "
    "Mesh_PolyCut, Mesh_PolyTrim, Mesh_PolySplit, Mesh_PolySegm). A facet is inside when its centre lies inside "
    "the outline. operation cut removes whole facets, trim cuts the facets along the outline (keep outside or "
    "inside, default outside), split moves the inside facets to a new mesh, segment adds them as a mesh segment. "
    "One undo step; no facet inside, or nothing left, is an error."
)
PROJECT_DOC = (
    "Project onto a mesh along a direction (MeshPart projectShapeOnMesh): the edges of a Part object become "
    "polyline wires lying on the mesh, or coordinates become vertices at the nearest mesh hit on their line, in a "
    "new Part::Feature (a fixed shape). The projection hits the mesh along the direction or against it; a miss is "
    "an error."
)
CURVE_ON_MESH_DOC = (
    "Curve on a mesh through given coordinates (the non-interactive MeshPart_CurveOnMesh): the path between the "
    "locations, sampled at about half the facet size (at most 1000 samples in all, so a fine mesh gets a coarser "
    "path), is projected onto the near side of the mesh along direction and becomes a polyline wire on the "
    "surface, or a B-spline approximating it within tolerance, in a new Part::Feature. Gives start, end and "
    "length. A path that leaves the mesh, or a spline that does not fit, is an error."
)
BOUNDARY_DOC = (
    "Boundary wires of a mesh (MeshPart wireFromMesh, wireFromSegment): the open edges of the mesh (its holes and "
    "border), or the outline of one mesh segment, in document coordinates, in a new Part::Feature. A closed mesh "
    "without segment is an error."
)
REMESH_GMSH_DOC = (
    "Remesh with Gmsh into a new Mesh::Feature (Mesh_RemeshGmsh, the Gmsh mesher of MeshPart_Mesher): a mesh is "
    "split into surfaces at edges sharper than angle and remeshed; a Part shape is meshed directly. Sizes "
    "max_size, min_size and a 2D algorithm. Runs the gmsh program (Mesh preference gmshExe, gmsh on PATH or the "
    "one shipped with FreeCAD) in a temporary folder with a time limit; refused when no gmsh is found."
)
UNWRAP_DOC = (
    "Unwrap (flatten) an open mesh (MeshPart_CreateFlatMesh, flatmesh): its boundary laid flat in the XY plane as "
    "wires of a new Part::Feature, with each boundary length. A closed mesh must be cut open first. Refused when "
    "FreeCAD lacks the flatmesh module."
)
UNWRAP_FACE_DOC = (
    "Unwrap (flatten) one face of a Part object into a flat B-spline face (MeshPart_CreateFlatFace, flatmesh), in "
    "a new Part::Feature in the XY plane; area is kept as far as the face allows. Refused when FreeCAD lacks the "
    "flatmesh module."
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
        ("trim_plane", TRIM_PLANE_DOC, {"mesh": "Mesh", "base": [0, 0, 5], "normal": [0, 0, 1], "keep": "below"},
         TRIM_PLANE_INPUT, trim_plane, True),
        ("cross_sections", CROSS_SECTIONS_DOC, {"mesh": "Mesh", "plane": "XY", "positions": [2, 4, 6]},
         CROSS_SECTIONS_INPUT, cross_sections, True),
        ("section", SECTION_DOC, {"mesh": "Mesh", "base": [0, 0, 5], "normal": [1, 0, 1]}, SECTION_INPUT, section,
         True),
        ("polygon_cut", POLYGON_CUT_DOC, {"mesh": "Mesh", "polygon": [[0, 0, 0], [10, 0, 0], [10, 10, 0]],
         "direction": [0, 0, 1], "operation": "trim"}, POLYGON_CUT_INPUT, polygon_cut, True),
        ("project", PROJECT_DOC, {"mesh": "Mesh", "object": "Sketch", "direction": [0, 0, -1]}, PROJECT_INPUT,
         project, True),
        ("curve_on_mesh", CURVE_ON_MESH_DOC, {"mesh": "Mesh", "coordinates": [[0, 0, 20], [10, 5, 20]],
         "direction": [0, 0, -1], "curve": "spline"}, CURVE_ON_MESH_INPUT, curve_on_mesh, True),
        ("boundary", BOUNDARY_DOC, {"mesh": "Mesh"}, BOUNDARY_INPUT, boundary, True),
        ("remesh_gmsh", REMESH_GMSH_DOC, {"object": "Mesh", "max_size": 2}, REMESH_GMSH_INPUT, remesh_gmsh, True),
        ("unwrap", UNWRAP_DOC, {"mesh": "Mesh"}, UNWRAP_INPUT, unwrap, True),
        ("unwrap_face", UNWRAP_FACE_DOC, {"object": "Body", "face": "Face1"}, UNWRAP_FACE_INPUT, unwrap_face, True),
    ):  # fmt: skip
        registry.register("mesh." + tool, _with_example(doc, example), schema, func, mutating=mutating)
