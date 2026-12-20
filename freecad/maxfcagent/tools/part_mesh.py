# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.from_mesh and part.curve_net (T11). Wave 3, odd/tasks/wave3-part.md."""

import os

import Part

from .. import fmt, path_policy, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .part_create import _checked
from .partdesign import _with_example

_CURVE_NET_FORMATS = (".brep", ".brp", ".step", ".stp", ".iges", ".igs")  # what Part::CurveNet reads in 26.3


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _mesh(doc, params):
    obj = refs.find_object(doc, params["mesh"], "params.mesh")
    if not obj.isDerivedFrom("Mesh::Feature"):
        raise ToolError(BAD_REFERENCE, "params.mesh: %r is a %s, not a Mesh::Feature; give a mesh object"
                        % (obj.Name, obj.TypeId), {"path": "params.mesh"})  # fmt: skip
    if not obj.Mesh.CountFacets:
        raise _invalid("params.mesh", "%r has no triangles; give a mesh with facets" % obj.Name)
    return obj


def _points(doc, mesh):
    import Points

    feature = doc.addObject("Points::Feature", "MeshPoints")
    feature.Points = Points.Points([p.Vector for p in mesh.Mesh.Points])  # mesh points include its placement
    feature.recompute()
    box = feature.Points.BoundBox
    return {"name": feature.Name, "label": feature.Label, "type": feature.TypeId, "source": mesh.Name,
            "points": feature.Points.CountPoints, "bbox": {"min": [fmt.num(box.XMin), fmt.num(box.YMin),
            fmt.num(box.ZMin)], "max": [fmt.num(box.XMax), fmt.num(box.YMax), fmt.num(box.ZMax)]}}  # fmt: skip


def from_mesh(params):
    output = params.get("output", "shape")
    shape_only = [f for f in ("tolerance", "sew", "solid", "refine") if f in params]
    if output == "points" and shape_only:
        raise _invalid("params." + shape_only[0], "only output shape takes it; points copies the vertices, leave it out")
    tolerance, sew = params.get("tolerance", 0.1), params.get("sew", True)
    if tolerance <= 0:  # 26.3 takes a tolerance <= 0 without a word
        raise _invalid("params.tolerance", "must be > 0 mm, got %s" % tolerance)
    if params.get("solid") and not sew:
        raise _invalid("params.solid", "a solid needs the triangles sewn into a shell; leave sew true")
    doc = refs.find_document(params.get("document"))
    mesh = _mesh(doc, params)
    if output == "points":
        return _points(doc, mesh)
    shape = Part.Shape()
    shape.makeShapeFromMesh(mesh.Mesh.Topology, tolerance, sew)  # world coordinates: the mesh placement is applied
    if params.get("solid"):
        shell = Part.Shell(shape.Faces)
        if not shell.isClosed():  # Part.Solid of an open shell gives an invalid solid without an error (26.3)
            raise ToolError(EXECUTION_ERROR, "part.from_mesh: the mesh is not closed, so it makes no solid. Repair "
                            "its holes, raise tolerance to sew the gaps, or leave solid out for a shell.")  # fmt: skip
        shape = Part.Solid(shell)
    if params.get("refine"):
        refined = shape.removeSplitter()
        if len(refined.Faces) == len(shape.Faces):
            raise ToolError(EXECUTION_ERROR, "part.from_mesh: refine merges nothing: no coplanar neighbour triangles "
                            "(a curved mesh); leave refine out.")  # fmt: skip
        shape = refined
    feature = doc.addObject("Part::Feature", "MeshShape")
    feature.Shape = shape
    _checked("part.from_mesh", feature, "Raise tolerance to close gaps between triangles or repair the mesh first.",
             params.get("solid", False))  # fmt: skip
    return {
        "name": feature.Name,
        "label": feature.Label,
        "type": feature.TypeId,
        "source": mesh.Name,
        "parametric": False,  # a plain copy: it does not follow later edits of the mesh
        "shape": {"type": shape.ShapeType, "solids": len(shape.Solids), "faces": len(shape.Faces),
                  "volume": fmt.num(shape.Volume if shape.Solids else 0), "area": fmt.num(shape.Area),
                  "bbox": fmt.bbox(shape)},  # fmt: skip
    }


def _check_path(path):
    if not os.path.isabs(path):
        raise _invalid("params.path", "give an absolute file path, got %r" % path)
    if os.path.splitext(path)[1].lower() not in _CURVE_NET_FORMATS:
        raise _invalid("params.path", "a curve network is a %s file, got %r" % (", ".join(_CURVE_NET_FORMATS), path))
    path_policy.check(path, write=False)
    if not os.path.isfile(path):
        raise _invalid("params.path", "the file %r does not exist" % path)


def curve_net(params):
    path = params["path"]
    _check_path(path)
    doc = refs.find_document(params.get("document"))
    feature = doc.addObject("Part::CurveNet", "CurveNet")
    feature.FileName = path
    feature.recompute()
    if feature.Shape.isNull():  # an unreadable file of a known format leaves a null shape and no error (26.3)
        raise ToolError(EXECUTION_ERROR, "part.curve_net: %r gives no shape: %s. Give a valid BREP, STEP or IGES "
                        "file." % (path, feature.getStatusString()), {"status": feature.getStatusString()})
    _checked("part.curve_net", feature, "Give a BREP, STEP or IGES file with valid curves.")
    shape = feature.Shape
    return {"name": feature.Name, "label": feature.Label, "type": feature.TypeId, "path": path,
            "shape": {"type": shape.ShapeType, "edges": len(shape.Edges), "faces": len(shape.Faces),
                      "bbox": fmt.bbox(shape)}}  # fmt: skip


FROM_MESH_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["mesh"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "mesh": {"type": "string", "description": "Mesh::Feature object (name or label)."},
        "output": {"type": "string", "enum": ["shape", "points"], "description": "shape (default): a Part shape "
                   "of the triangles; points: a Points::Feature cloud of the vertices."},
        "tolerance": {"type": "number", "description": "Sewing tolerance in mm, > 0; default 0.1. Shape only."},
        "sew": {"type": "boolean", "description": "Sew the triangles into a shell; default true. false gives a "
                "compound of loose faces. Shape only."},
        "solid": {"type": "boolean", "description": "Make a solid of a closed mesh; default false. Shape only."},
        "refine": {"type": "boolean", "description": "Merge coplanar triangles into single faces; default false. "
                   "Shape only."},
    },
}  # fmt: skip
CURVE_NET_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["path"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "path": {"type": "string", "description": "Absolute path of an existing .brep/.brp, .step/.stp or "
                 ".iges/.igs file."},
    },
}  # fmt: skip
FROM_MESH_DOC = (
    "Part shape from a mesh (Part ShapeFromMesh, PointsFromMesh): convert a Mesh::Feature of triangles into a "
    "Part shape (a sewn shell, optionally a solid with coplanar triangles merged by refine) or a point cloud. "
    "The result is a plain copy that does not follow later mesh edits. An open mesh asked for a solid, or a "
    "refine that merges nothing, is an error."
)
CURVE_NET_DOC = (
    "Import a curve network file (Part::CurveNet) of wires and edges from BREP, STEP or IGES, for building "
    "surfaces from curves. The object keeps the file name and rereads it on recompute. A file that gives no "
    "shape is an error."
)


def register(registry):
    registry.register("part.from_mesh", _with_example(FROM_MESH_DOC, {"mesh": "Mesh", "solid": True, "refine": True}),
                      FROM_MESH_INPUT, from_mesh, mutating=True)  # fmt: skip
    registry.register("part.curve_net", _with_example(CURVE_NET_DOC, {"path": "/home/user/net.brep"}),
                      CURVE_NET_INPUT, curve_net, mutating=True)  # fmt: skip
