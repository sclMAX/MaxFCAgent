# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.boolean, part.split and part.join (T3). Wave 3, odd/tasks/wave3-part.md."""

import FreeCAD as App
import Part
from BOPTools import JoinFeatures, SplitFeatures
from CompoundTools import Explode

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .part_compound import outside_containers
from .partdesign import _with_example

# operation: (FreeCAD type of two objects, of three or more or None, object name)
_BOOLEANS = {
    "cut": ("Part::Cut", None, "Cut"),
    "fuse": ("Part::Fuse", "Part::MultiFuse", "Fusion"),
    "common": ("Part::Common", "Part::MultiCommon", "Common"),
    "section": ("Part::Section", None, "Section"),
}
# operation: (module, class suffix of Feature*/ViewProvider*, object name, takes [base, tool] instead of a list)
_PYTHON = {
    "fragments": (SplitFeatures, "BooleanFragments", "BooleanFragments", False),
    "slice": (SplitFeatures, "Slice", "Slice", True),
    "slice_apart": (SplitFeatures, "Slice", "Slice", True),
    "xor": (SplitFeatures, "XOR", "XOR", False),
    "connect": (JoinFeatures, "Connect", "Connect", False),
    "embed": (JoinFeatures, "Embed", "Embed", True),
    "cutout": (JoinFeatures, "Cutout", "Cutout", True),
}
_MODES = {"standard": "Standard", "split": "Split", "compsolid": "CompSolid"}
_DEFAULT_MODE = {"fragments": "Standard", "slice": "Split", "slice_apart": "Split"}  # as the Part commands do
_TWO = ("cut", "section", "embed", "cutout")


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _objects(doc, params):
    """The objects named in params.objects: each once, each with a non-null shape."""
    found = []
    for i, ref in enumerate(params["objects"]):
        path = "params.objects[%d]" % i
        obj = refs.find_object(doc, ref, path)
        shape = getattr(obj, "Shape", None)
        if not isinstance(shape, Part.Shape) or shape.isNull():
            raise _invalid(path, "%r has no shape; give a Part or PartDesign object (a box, a body, a feature)" % obj.Name)
        if obj in found:
            raise _invalid(path, "%r is given twice (also objects[%d]); give each object once" % (obj.Name, found.index(obj)))
        found.append(outside_containers(obj, path))
    operation = params["operation"]
    if len(found) < 2:  # the schema validator does not check minItems
        raise _invalid("params.objects", "%s takes at least 2 objects, got %d" % (operation, len(found)))
    if operation in _TWO and len(found) != 2:
        raise _invalid("params.objects", "%s takes exactly 2 objects, [base, tool], got %d; combine several tools "
                       "first with part.boolean fuse" % (operation, len(found)))
    return found


def _signature(shape):
    if shape.isNull():
        return None
    return (len(shape.Solids), len(shape.Faces), len(shape.Edges), fmt.num(shape.Volume), fmt.num(shape.Area),
            str(fmt.bbox(shape)))  # fmt: skip


def _checked(tool, feature, objects, hint):
    """Recompute ``feature``; an error, an invalid or empty shape, or a result equal to an input raises."""
    feature.recompute()
    shape = feature.Shape
    if "Invalid" in feature.State or "Error" in feature.State or not feature.isValid():
        raise ToolError(EXECUTION_ERROR, "%s: failed: %s. %s" % (tool, feature.getStatusString(), hint),
                        {"status": feature.getStatusString()})
    if shape.isNull() or not shape.Vertexes:
        raise ToolError(EXECUTION_ERROR, "%s: gives an empty shape: the objects do not overlap. %s" % (tool, hint))
    if not shape.isValid():
        raise ToolError(EXECUTION_ERROR, "%s: gives an invalid shape. %s" % (tool, hint))
    result = _signature(shape)
    for i, obj in enumerate(objects):
        if result == _signature(obj.Shape):
            raise ToolError(
                EXECUTION_ERROR,
                "%s: leaves objects[%d] (%s) unchanged: the other objects miss it or add nothing to it. %s"
                % (tool, i, obj.Name, hint),
            )
    if result == _signature(Part.makeCompound([o.Shape for o in objects])):
        raise ToolError(
            EXECUTION_ERROR,
            "%s: the objects do not touch, so nothing is combined or split. %s" % (tool, hint),
        )
    return shape


def _result(feature, objects, shape):
    for obj in objects:
        obj.Visibility = False  # the Part commands hide their inputs
    return {
        "name": feature.Name,
        "label": feature.Label,
        "type": feature.TypeId,
        "inputs": [o.Name for o in objects],
        "shape": {
            "type": shape.ShapeType,
            "solids": len(shape.Solids),
            "faces": len(shape.Faces),
            "edges": len(shape.Edges),
            "volume": fmt.num(shape.Volume),
            "bbox": fmt.bbox(shape),
        },
    }


_HINT = (
    "Move the objects so they overlap (see their bounding boxes with shape.topology), or pick other objects; to "
    "group shapes that do not touch, use a compound."
)


def boolean(params):
    doc = refs.find_document(params.get("document"))
    objects = _objects(doc, params)
    operation = params["operation"]
    if operation == "section" and "refine" in params:
        raise _invalid("params.refine", "a section gives edges, which refine does not change; leave refine out")
    two, many, name = _BOOLEANS[operation]
    if len(objects) == 2:
        feature = doc.addObject(two, name)
        feature.Base, feature.Tool = objects
    else:
        feature = doc.addObject(many, name)
        feature.Shapes = objects
    feature.Refine = params.get("refine", True)
    shape = _checked("part.boolean", feature, objects, _HINT)
    return _result(feature, objects, shape)


def _python_feature(doc, operation, objects):
    module, kind, name, base_tool = _PYTHON[operation]
    feature = doc.addObject("Part::FeaturePython", name)
    getattr(module, "Feature" + kind)(feature)
    if App.GuiUp:
        getattr(module, "ViewProvider" + kind)(feature.ViewObject)
    if not base_tool:
        feature.Objects = objects
    elif operation in ("slice", "slice_apart"):
        feature.Base, feature.Tools = objects[0], objects[1:]
    else:
        feature.Base, feature.Tool = objects
    return feature


def split(params):
    doc = refs.find_document(params.get("document"))
    objects = _objects(doc, params)
    operation = params["operation"]
    if "mode" in params and operation not in ("fragments", "slice"):
        raise _invalid("params.mode", "only fragments and slice take a mode; %s ignores it, leave it out" % operation)
    feature = _python_feature(doc, operation, objects)
    if operation in _DEFAULT_MODE:
        feature.Mode = _MODES[params["mode"]] if "mode" in params else _DEFAULT_MODE[operation]
    shape = _checked("part.split", feature, objects, _HINT)
    result = _result(feature, objects, shape)
    if operation == "slice_apart":
        group, pieces = Explode.explodeCompound(feature)
        for piece in pieces:
            _checked("part.split", piece, [], _HINT)
        feature.Visibility = False
        result["pieces"] = [p.Name for p in pieces]
        result["group"] = group.Name if group is not doc else None
    return result


def join(params):
    doc = refs.find_document(params.get("document"))
    objects = _objects(doc, params)
    feature = _python_feature(doc, params["operation"], objects)
    feature.Refine = params.get("refine", True)
    shape = _checked("part.join", feature, objects, _HINT)
    return _result(feature, objects, shape)


def _schema(operations, objects_doc, extra):
    properties = {
        "document": DOCUMENT_PARAM,
        "operation": {"type": "string", "enum": list(operations), "description": "Which operation; see the doc."},
        "objects": {"type": "array", "items": {"type": "string"}, "minItems": 2, "description": objects_doc},
    }
    properties.update(extra)
    return {"type": "object", "additionalProperties": False, "required": ["operation", "objects"],
            "properties": properties}  # fmt: skip


_REFINE = {"type": "boolean", "description": "Merge coplanar faces left by the operation; default true."}

BOOLEAN_INPUT = _schema(_BOOLEANS, "Names or labels. cut and section: exactly [base, tool]; fuse and common: 2 or "
                        "more (3 or more make a MultiFuse or MultiCommon).", {"refine": _REFINE})
SPLIT_INPUT = _schema(("fragments", "slice", "slice_apart", "xor"), "Names or labels. slice and slice_apart: the "
                      "object to cut first, then the cutting objects; fragments and xor: 2 or more.", {
                          "mode": {"type": "string", "enum": list(_MODES), "description": "fragments and slice "
                                   "only. standard: wires, shells and compsolids stay in one piece (fragments "
                                   "default); split: they are split too (slice default); compsolid: solid pieces "
                                   "are glued into a compsolid."}})  # fmt: skip
JOIN_INPUT = _schema(("connect", "embed", "cutout"), "Names or labels. connect: 2 or more; embed and cutout: exactly "
                     "[base, tool].", {"refine": _REFINE})

BOOLEAN_DOC = (
    "Part boolean of whole objects (not inside a Body or App::Part: give the Body itself): cut removes the tool "
    "from the base, fuse unites, common keeps the shared volume, section gives the intersection edges. The inputs are hidden and "
    "stay linked, so the result follows their changes. A result that is empty or equal to an input, or a fuse "
    "of objects that do not touch, is an error."
)
SPLIT_DOC = (
    "Split objects into pieces at their intersections. fragments: every piece of the overlapping objects, as "
    "one compound. slice: cut the first object with the others (solids, faces or planes) into a compound of "
    "pieces. slice_apart: a slice plus one object per piece (result pieces, in a group). xor: keep what lies in "
    "an odd number of the objects. A result that is empty or splits nothing is an error."
)
JOIN_DOC = (
    "Join walls and tubes made of solids or shells. connect: fuse them and remove the parts inside the others; "
    "embed: fuse the tool into the base, keeping the base's inside; cutout: cut the base where the tool passes "
    "(e.g. a hole for a pipe). A result that is empty or leaves the base unchanged is an error."
)


def register(registry):
    for tool_id, doc, schema, func, example in (
        ("part.boolean", BOOLEAN_DOC, BOOLEAN_INPUT, boolean, {"operation": "cut", "objects": ["Box", "Box001"]}),
        ("part.split", SPLIT_DOC, SPLIT_INPUT, split, {"operation": "slice", "objects": ["Box", "Box001"]}),
        ("part.join", JOIN_DOC, JOIN_INPUT, join, {"operation": "cutout", "objects": ["Box", "Box001"]}),
    ):
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
