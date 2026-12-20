# SPDX-License-Identifier: LGPL-3.0-only
"""Shared helpers of the draft.* tools (wave 7 T1, odd/tasks/wave7-draft.md; S8: no persistent working plane).

A tool takes its coordinates in a plane given by an optional ``placement`` or a reference face ``plane``, never by
the GUI working plane. Parameter names avoid "face": it would tie every draft.* tool with partdesign.draft in
``find`` ("draft angle faces"). ``Draft.make_*`` add objects to ``App.ActiveDocument``: run them inside
``active(doc)``."""

import FreeCAD as App
import WorkingPlane
from draftutils import utils

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, ToolError
from .cam_common import active  # noqa: F401  (re-exported for the draft.* modules)
from .part_create import _invalid, _vector

invalid = _invalid
vector = _vector  # vector(value, path, nonzero=False): [x, y, z] -> App.Vector, or invalid_params at ``path``

VECTOR = {"type": "array", "items": {"type": "number"}}
PLACEMENT_PARAM = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "position": dict(VECTOR, description="[x, y, z] origin of the plane, mm; default [0, 0, 0]."),
        "axis": dict(VECTOR, description="[x, y, z] rotation axis; default [0, 0, 1]."),
        "angle": {"type": "number", "description": "Rotation about axis, degrees; default 0."},
    },
    "description": "The plane of the coordinates, as describe reports placements: the object's Placement. Not "
                   "with plane.",
}  # fmt: skip
SUB_REF = {
    "type": "object",
    "additionalProperties": False,
    "required": ["object", "sub"],
    "properties": {"object": {"type": "string", "description": "Name or label of the object."},
                   "sub": {"type": "string", "description": "Element of its shape, e.g. Face6 or Edge2."}},
}  # fmt: skip
PLANE_PARAM = dict(SUB_REF, description="A planar reference face {object, sub}: the coordinates are in its plane, "
                   "origin at the face's centre of mass, z along its normal (Draft's working plane on a face). Not "
                   "with placement.")  # fmt: skip
PLANE_PARAMS = {"placement": PLACEMENT_PARAM, "plane": PLANE_PARAM}


def positive(params, key):
    """``params[key]`` checked > 0."""
    if params[key] <= 0:
        raise invalid("params." + key, "must be > 0, got %s" % params[key])
    return params[key]


def element(obj, sub, path, kinds=("Face", "Edge", "Vertex")):
    """The sub-shape ``sub`` of ``obj`` in global coordinates (``obj`` may sit in a Body or App::Part).
    ``path`` names the {object, sub} parameter; errors point to ``path + ".sub"``."""
    refs.subelement(obj, sub, path + ".sub", kinds)
    shape = obj.Shape.getElement(sub).copy()
    shape.transformShape((obj.getGlobalPlacement() * obj.Placement.inverse()).toMatrix())
    return shape


def shaped(doc, ref, path):
    """The object named or labelled ``ref``, after a recompute so its shape is current (an object made earlier in
    the same transaction has none before it); refused without a shape."""
    obj = refs.find_object(doc, ref, path)
    doc.recompute()
    shape = getattr(obj, "Shape", None)
    if not hasattr(shape, "isNull") or shape.isNull():
        raise ToolError(BAD_REFERENCE, "%s: %r has no shape" % (path, obj.Name), {"path": path})
    return obj


def face_placement(doc, ref, path="params.plane"):
    """The placement of a planar reference face {object, sub}, as Draft's ``PlaneBase.align_to_face`` sets it."""
    obj = shaped(doc, ref["object"], path + ".object")
    face = element(obj, ref["sub"], path, ("Face",))
    plane = WorkingPlane.PlaneBase()
    if not plane.align_to_face(face):
        raise invalid(path + ".sub", "%s of %s is not planar; give a planar face or a placement"
                      % (ref["sub"], obj.Name))  # fmt: skip
    return plane.get_placement()


def placement(doc, params):
    """The plane of the call's coordinates: ``params["placement"]``, the face ``params["plane"]`` (S8) or the
    global XY."""
    if "placement" in params and "plane" in params:
        raise invalid("params.plane", "give placement or plane, not both")
    if "plane" in params:
        return face_placement(doc, params["plane"])
    given = params.get("placement", {})
    position = vector(given.get("position", [0, 0, 0]), "params.placement.position")
    axis = vector(given.get("axis", [0, 0, 1]), "params.placement.axis", nonzero=True)
    return App.Placement(position, App.Rotation(axis, given.get("angle", 0)))


def report(obj):
    """The real type and name of ``obj`` and the state of its shape (S4): call after a recompute."""
    shape = obj.Shape
    return {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, "draft_type": utils.get_type(obj),
            "placement": fmt.placement(obj.Placement),
            "shape": {"null": shape.isNull(), "valid": not shape.isNull() and shape.isValid(),
                      "bbox": fmt.bbox(shape)}}  # fmt: skip


def created(obj, tool, hint):
    """Recompute and report a new object; ``obj`` None (a ``Draft.make_*`` failure) or a null or invalid shape is
    an execution error, so the call's transaction is rolled back."""
    if obj is None:
        raise ToolError(EXECUTION_ERROR, "%s: Draft made no object. %s" % (tool, hint), {})
    obj.Document.recompute()
    result = report(obj)
    if not result["shape"]["valid"]:
        raise ToolError(EXECUTION_ERROR, "%s: the %s has a null or invalid shape. %s" % (tool, result["draft_type"],
                        hint), {"status": obj.getStatusString()})  # fmt: skip
    return result
