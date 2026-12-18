# SPDX-License-Identifier: LGPL-3.0-only
"""Part workbench tools: part.compound, part.explode, part.compound_filter, part.refine, part.reverse and part.copy (T7). Wave 3, odd/tasks/wave3-part.md."""

import Part
from CompoundTools import CompoundFilter, Explode

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

# Tool filter names -> CompoundFilter FilterType (26.3).
_FILTERS = {"items": "specific items", "collision": "collision-pass", "volume": "window-volume",
            "area": "window-area", "length": "window-length", "distance": "window-distance"}  # fmt: skip
_COPY_MODES = ("simple", "transformed", "element")


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def outside_containers(obj, path, fix="first make a part.copy with mode transformed"):
    """Refuse ``obj`` inside a Body or App::Part: in 26.3 its Shape is local to the container, so a root Part
    feature of it would lose the container placement."""
    container = obj.getParentGeoFeatureGroup()
    if container is not None:
        raise _invalid(path, "%r is inside %r, whose placement would be lost; give %r itself, or %s"
                       % (obj.Name, container.Name, container.Name, fix))  # fmt: skip
    return obj


def _object(doc, ref, path, top_level=True):
    """The object ``ref`` with a non-null shape; ``top_level`` refuses objects inside a body or part."""
    obj = refs.find_object(doc, ref, path)
    shape = getattr(obj, "Shape", None)
    if not isinstance(shape, Part.Shape) or shape.isNull():
        raise ToolError(BAD_REFERENCE, "%s: %r has no shape; give a Part or PartDesign object" % (path, obj.Name),
                        {"path": path})  # fmt: skip
    return outside_containers(obj, path) if top_level else obj


def _compound_object(doc, params):
    obj = _object(doc, params["object"], "params.object")
    if obj.Shape.ShapeType != "Compound":
        raise _invalid("params.object", "%r is a %s, not a compound; make one with part.compound or part.split"
                       % (obj.Name, obj.Shape.ShapeType))  # fmt: skip
    return obj


def _checked(tool, feature, hint):
    """Recompute ``feature``; an error, a null or invalid shape raises, so the call rolls back."""
    feature.recompute()
    if "Invalid" in feature.State or "Error" in feature.State or not feature.isValid():
        status = feature.getStatusString()
        raise ToolError(EXECUTION_ERROR, "%s: %s. %s" % (tool, status, hint), {"status": status})
    if feature.Shape.isNull() or not feature.Shape.Vertexes:
        raise ToolError(EXECUTION_ERROR, "%s: gives an empty shape. %s" % (tool, hint))
    if not feature.Shape.isValid():
        raise ToolError(EXECUTION_ERROR, "%s: gives an invalid shape. %s" % (tool, hint))
    return feature.Shape


def _children(shape):
    return len(shape.childShapes(False, False)) if shape.ShapeType == "Compound" else 1


def _result(feature, inputs, extra=None, hide=True):
    for obj in inputs if hide else ():
        obj.Visibility = False  # as the Part GUI commands do
    shape = feature.Shape
    result = {
        "name": feature.Name,
        "label": feature.Label,
        "inputs": [o.Name for o in inputs],
        "shape": {
            "type": shape.ShapeType,
            "children": _children(shape),
            "solids": len(shape.Solids),
            "faces": len(shape.Faces),
            "orientation": shape.Orientation,
            "volume": fmt.num(shape.Volume if shape.Solids else 0),
            "bbox": fmt.bbox(shape),
        },
    }
    result.update(extra or {})
    return result


def compound(params):
    doc = refs.find_document(params.get("document"))
    objects = []
    for i, ref in enumerate(params["objects"]):
        obj = _object(doc, ref, "params.objects[%d]" % i)
        if obj in objects:  # 26.3 drops a repeated link without a word
            raise _invalid("params.objects[%d]" % i, "%r is given twice; give each object once" % obj.Name)
        objects.append(obj)
    if len(objects) < 2:
        raise _invalid("params.objects", "give 2 or more objects; a compound of one adds nothing (use part.copy)")
    feature = doc.addObject("Part::Compound", "Compound")
    feature.Links = objects
    _checked("part.compound", feature, "Give objects with valid shapes.")
    return _result(feature, objects)


def explode(params):
    doc = refs.find_document(params.get("document"))
    obj = _compound_object(doc, params)  # 26.3 explodes a solid into its bare shell without a word
    group, pieces = Explode.explodeCompound(obj)
    for piece in pieces:
        _checked("part.explode", piece, "Check the compound's pieces with part.check.")
    obj.Visibility = False
    return {
        "source": obj.Name,
        "group": group.Name if group is not doc else None,
        "pieces": [{"name": p.Name, "label": p.Label, "type": p.Shape.ShapeType} for p in pieces],
    }


def _filter_params(doc, params, count):
    kind = params["filter"]
    if kind == "items":
        if "items" not in params:
            raise _invalid("params.items", "is required with filter items; give the piece indices, from 0")
        if not params["items"]:
            raise _invalid("params.items", "give at least one piece index")
        for i, index in enumerate(params["items"]):
            if not 0 <= index < count:
                raise _invalid("params.items[%d]" % i, "%s is out of range; the compound has pieces 0..%d"
                               % (index, count - 1))  # fmt: skip
            if index in params["items"][:i]:
                raise _invalid("params.items[%d]" % i, "repeats %s; give each index once" % index)
        for field in ("stencil", "window"):
            if field in params:
                raise _invalid("params." + field, "filter items ignores it; leave it out")
        return None
    if "items" in params:
        raise _invalid("params.items", "only filter items takes items; leave it out")
    if kind == "collision" and "window" in params:
        raise _invalid("params.window", "filter collision ignores it; leave it out")
    if kind in ("collision", "distance") and "stencil" not in params:
        raise _invalid("params.stencil", "filter %s needs a stencil object to measure against" % kind)
    stencil = _object(doc, params["stencil"], "params.stencil") if "stencil" in params else None
    low, high = params.get("window", [80, 100])
    if not 0 <= low <= high or stencil is None and high > 100:
        raise _invalid("params.window", "give [from, to] percent with 0 <= from <= to <= 100 (to may pass 100 "
                       "only with a stencil, which sets the 100%%), got %r" % (params.get("window"),))  # fmt: skip
    return stencil


def compound_filter(params):
    doc = refs.find_document(params.get("document"))
    obj = _compound_object(doc, params)
    count = _children(obj.Shape)
    stencil = _filter_params(doc, params, count)
    feature = CompoundFilter.makeCompoundFilter("CompoundFilter", doc)
    feature.Base = obj
    feature.FilterType = _FILTERS[params["filter"]]
    if params["filter"] == "items":
        feature.items = ";".join(str(i) for i in params["items"])  # 26.3 ignores invert on "a:b" ranges
    feature.Stencil = stencil
    feature.WindowFrom, feature.WindowTo = params.get("window", [80, 100])
    feature.Invert = params.get("invert", False)
    shape = _checked("part.compound_filter", feature, "Loosen the filter (other items, a wider window, or "
                     "invert) so some pieces pass.")  # fmt: skip
    if _children(shape) == count:
        raise ToolError(EXECUTION_ERROR, "part.compound_filter: every piece passes, so nothing is filtered; narrow "
                        "the items or the window, or use invert")  # fmt: skip
    if stencil is not None:
        stencil.Visibility = False  # as Part_CompoundFilter does
    return _result(feature, [obj], {"pieces": {"before": count, "after": _children(shape)}})


def _source_feature(params, type_id, name):
    doc = refs.find_document(params.get("document"))
    obj = _object(doc, params["object"], "params.object")
    feature = doc.addObject(type_id, name)
    feature.Source = obj
    return obj, feature


def refine(params):
    obj, feature = _source_feature(params, "Part::Refine", "Refine")
    shape = _checked("part.refine", feature, "Give a shape with valid geometry.")
    if (len(shape.Faces), len(shape.Edges)) == (len(obj.Shape.Faces), len(obj.Shape.Edges)):
        raise ToolError(EXECUTION_ERROR, "part.refine: %r has nothing to merge (no coplanar or co-cylindrical faces "
                        "side by side); it is already refined" % obj.Name)  # fmt: skip
    return _result(feature, [obj])


def reverse(params):
    obj, feature = _source_feature(params, "Part::Reverse", "Reverse")
    _checked("part.reverse", feature, "Give a shape with valid geometry.")
    return _result(feature, [obj], hide=False)  # Part_ReverseShape leaves the source shown


def copy(params):
    doc = refs.find_document(params.get("document"))
    mode = params.get("mode", "simple")
    if (mode == "element") != ("sub" in params):
        raise _invalid("params.sub", "is required with mode element and ignored by the other modes")
    obj = _object(doc, params["object"], "params.object", top_level=False)
    if mode == "simple":  # 26.3: a simple copy takes the shape local to the container
        outside_containers(obj, "params.object", "use mode transformed")
    sub = refs.subelement(obj, params["sub"], "params.sub") if mode == "element" else ""
    top, path = obj, sub
    if mode != "simple":
        while top.getParentGeoFeatureGroup() is not None:  # the path from the top container applies its placement
            path, top = top.Name + "." + path, top.getParentGeoFeatureGroup()
    shape = Part.getShape(top, path, needSubElement=mode == "element", refine=False).copy()
    if shape.isNull():
        raise ToolError(EXECUTION_ERROR, "part.copy: %r gives an empty shape" % obj.Name)
    feature = doc.addObject("Part::Feature", obj.Name)
    feature.Shape = shape
    _checked("part.copy", feature, "Give an object with a valid shape.")
    return _result(feature, [], {"source": obj.Name, "mode": mode, "parametric": False})


_DOC = {"type": "string", "description": "Name or label of an object with a shape, not inside a body or part."}
_COMPOUND = dict(_DOC, description="Name or label of a compound (part.compound, part.split, a Part::Compound).")


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


_TOOLS = (
    ("part.compound", compound, (
        "Part compound (Part::Compound): group several objects into one compound shape without fusing them; the "
        "pieces stay separate and follow their objects, which are hidden.",
        {"objects": ["Box", "Box001"]},
    ), _schema(["objects"], {"objects": {"type": "array", "items": {"type": "string"},
                                         "description": "2 or more names or labels, each once."}})),  # fmt: skip
    ("part.explode", explode, (
        "Explode a compound (CompoundTools.Explode): one object per child piece, in a group when there are "
        "several; each piece follows the compound. The result lists the pieces in child order.",
        {"object": "Compound"},
    ), _schema(["object"], {"object": _COMPOUND})),
    ("part.compound_filter", compound_filter, (
        "Compound filter (CompoundTools.CompoundFilter): keep some pieces of a compound. filter items keeps the "
        "pieces at items (indices from 0); collision keeps pieces touching the stencil object; volume, area, "
        "length and distance keep pieces whose value is within window [from, to] percent of the largest piece "
        "(or of the stencil's value; distance is to the stencil). invert keeps the rejected pieces instead.",
        {"object": "Compound", "filter": "items", "items": [0, 2]},
    ), _schema(["object", "filter"], {
        "object": _COMPOUND,
        "filter": {"type": "string", "enum": list(_FILTERS), "description": "How pieces are chosen; see the doc."},
        "items": {"type": "array", "items": {"type": "integer"}, "description": "filter items: piece indices."},
        "stencil": {"type": "string", "description": "Object for collision and distance (required) or the 100% "
                    "of volume, area and length."},
        "window": {"type": "array", "items": {"type": "number"}, "description": "[from, to] percent; default "
                   "[80, 100]."},
        "invert": {"type": "boolean", "description": "Keep the pieces the filter rejects."},
    })),  # fmt: skip
    ("part.refine", refine, (
        "Refine shape (Part::Refine): a parametric copy with coplanar and co-cylindrical faces side by side merged "
        "into one (the seams left by a boolean). A shape with nothing to merge is an error.",
        {"object": "Fusion"},
    ), _schema(["object"], {"object": _DOC})),
    ("part.reverse", reverse, (
        "Reverse shape (Part::Reverse): a parametric copy with the orientation flipped (face normals, an inside-"
        "out solid gets the right side out). The result gives the orientation.",
        {"object": "Box"},
    ), _schema(["object"], {"object": _DOC})),
    ("part.copy", copy, (
        "Copy a shape into a plain, non-parametric Part::Feature that no longer follows the source. mode simple "
        "copies the shape of a root object (one inside a body or part is refused); transformed also applies the placement of every body "
        "or part it sits in (its global position); element copies one face, edge or vertex (sub) as its own "
        "object, at its global position.",
        {"object": "Box", "mode": "element", "sub": "Face6"},
    ), _schema(["object"], {
        "object": dict(_DOC, description="Name or label of an object with a shape (transformed and element: may "
                       "sit in a body or part)."),
        "mode": {"type": "string", "enum": list(_COPY_MODES), "description": "simple (default), transformed or "
                 "element."},
        "sub": {"type": "string", "description": 'mode element only: "Face6", "Edge1" or "Vertex2"; pick with '
                "shape.topology."},
    })),  # fmt: skip
)


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
