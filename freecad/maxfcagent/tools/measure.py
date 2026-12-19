# SPDX-License-Identifier: LGPL-3.0-only
"""Read-only measure.* tools (wave 5 T1, S2 of odd/tasks/wave5-measure-material-io.md): what 26.3's Std_Measure
(distance, angle, length, area, radius, position) and Std_MassProperties (volume, mass, centre of mass, inertia)
show. They read the Part shape API in document (global) coordinates and never change the document; the Measure
module's objects would add document objects."""

import math

import numpy

from .. import fmt, refs
from .document import DOCUMENT_PARAM
from .part_create import _invalid, _vector
from .part_shape import _global, _shaped
from .partdesign import _with_example

# 26.3 gives every new shape this "Default" card: a placeholder density of 1 kg/m^3, not a real material.
_DEFAULT_MATERIAL = "7f9fd73b-50c9-41d8-b7b2-575a030c1eeb"
_G_PER_MM3 = 1e-6  # 1 kg/m^3 in g/mm^3
_SET_DENSITY = "assign a material card that has a density (material.assign) or give density in kg/m^3"
_UNITS = "Lengths in mm, areas in mm^2, volumes in mm^3, angles in degrees, in document (global) coordinates."


def _element(doc, ref, path, kinds):
    """The global shape of ``ref``: the whole object, or its sub-element of one of ``kinds``."""
    obj = _shaped(doc, ref["object"], path + ".object")
    shape = _global(obj)
    if "sub" in ref:
        shape = shape.getElement(refs.subelement(obj, ref["sub"], path + ".sub", kinds))
    return obj, shape


def _kind(geometry):
    return type(geometry).__name__


def distance(params):
    doc = refs.find_document(params.get("document"))
    _, first = _element(doc, params["from"], "params.from", ("Face", "Edge", "Vertex"))
    _, second = _element(doc, params["to"], "params.to", ("Face", "Edge", "Vertex"))
    value, pairs, _ = first.distToShape(second)
    point1, point2 = pairs[0]
    return {"distance": fmt.num(value), "point1": fmt.vec(point1), "point2": fmt.vec(point2),
            "delta": fmt.vec(point2 - point1)}  # fmt: skip


def _direction(doc, item, path):
    if "direction" in item:
        if "object" in item or "sub" in item:
            raise _invalid(path, "give either direction or object and sub, not both")
        return _vector(item["direction"], path + ".direction", nonzero=True)
    if "object" not in item or "sub" not in item:
        raise _invalid(path, "give object and sub (a straight edge or a planar face), or direction")
    obj, element = _element(doc, item, path, ("Edge", "Face"))
    if element.ShapeType == "Edge":
        if _kind(element.Curve) not in ("Line", "LineSegment"):
            raise _invalid(path + ".sub", "%s of %s is not straight (%s); give a straight edge, a planar face or a "
                           "direction" % (item["sub"], obj.Name, _kind(element.Curve)))  # fmt: skip
        return element.Vertexes[-1].Point - element.Vertexes[0].Point
    if _kind(element.Surface) != "Plane":
        raise _invalid(path + ".sub", "%s of %s is not planar (%s); give a planar face, a straight edge or a "
                       "direction" % (item["sub"], obj.Name, _kind(element.Surface)))  # fmt: skip
    u0, u1, v0, v1 = element.ParameterRange
    return element.normalAt((u0 + u1) / 2, (v0 + v1) / 2)


def angle(params):
    doc = refs.find_document(params.get("document"))
    first = _direction(doc, params["first"], "params.first")
    second = _direction(doc, params["second"], "params.second")
    return {"angle": fmt.num(math.degrees(first.getAngle(second))), "direction1": fmt.vec(first.normalize()),
            "direction2": fmt.vec(second.normalize())}  # fmt: skip


def _totals(params, kind, quantity):
    """Sum ``quantity`` (length or area) over the elements: sub-elements of ``kind``, or whole objects."""
    doc = refs.find_document(params.get("document"))
    if not params["elements"]:
        raise _invalid("params.elements", "give at least one element")
    items, total = [], 0.0
    for i, ref in enumerate(params["elements"]):
        path = "params.elements[%d]" % i
        obj, shape = _element(doc, ref, path, (kind,))
        parts = [shape] if "sub" in ref else getattr(shape, kind + "s")
        if not parts:
            raise _invalid(path + ".object", "%r has no %ss to measure the %s of" % (obj.Name, kind.lower(), quantity))
        value = sum(getattr(part, quantity.capitalize()) for part in parts)
        total += value
        items.append({"object": obj.Name, "sub": ref.get("sub"), quantity: fmt.num(value)})
    return {quantity: fmt.num(total), "elements": items}


def length(params):
    return _totals(params, "Edge", "length")


def area(params):
    return _totals(params, "Face", "area")


def radius(params):
    doc = refs.find_document(params.get("document"))
    ref, path = params["element"], "params.element"
    obj, element = _element(doc, ref, path, ("Edge", "Face"))
    if element.ShapeType == "Edge":
        geometry = element.Curve
        if _kind(geometry) != "Circle":
            raise _invalid(path + ".sub", "%s of %s is not a circle or arc (%s); give a circular edge or a cylinder "
                           "or sphere face" % (ref["sub"], obj.Name, _kind(geometry)))  # fmt: skip
    else:
        geometry = element.Surface
        if _kind(geometry) not in ("Cylinder", "Sphere"):
            raise _invalid(path + ".sub", "%s of %s is not a cylinder or sphere face (%s); give a cylinder or "
                           "sphere face or a circular edge" % (ref["sub"], obj.Name, _kind(geometry)))  # fmt: skip
    return {"radius": fmt.num(geometry.Radius), "diameter": fmt.num(2 * geometry.Radius),
            "center": fmt.vec(geometry.Center), "axis": fmt.vec(geometry.Axis), "kind": _kind(geometry)}  # fmt: skip


def position(params):
    doc = refs.find_document(params.get("document"))
    _, vertex = _element(doc, params["element"], "params.element", ("Vertex",))
    return {"position": fmt.vec(vertex.Point)}


def _solids(doc, params):
    """(object, its global solids) for each of ``params.objects``."""
    if not params["objects"]:
        raise _invalid("params.objects", "give at least one object")
    found = []
    for i, ref in enumerate(params["objects"]):
        path = "params.objects[%d]" % i
        obj = _shaped(doc, ref, path)
        solids = _global(obj).Solids
        if not solids:
            raise _invalid(path, "%r has no solid (it is a %s); volume and mass need a closed solid, which "
                           "part.make_solid makes from closed faces" % (obj.Name, obj.Shape.ShapeType))  # fmt: skip
        found.append((obj, solids))
    return found


def _centre(weighted):
    """The centre of (weight, point) pairs."""
    total = sum(w for w, _ in weighted)
    return sum((p * w for w, p in weighted[1:]), weighted[0][1] * weighted[0][0]) * (1 / total)


def volume(params):
    doc = refs.find_document(params.get("document"))
    items, weighted = [], []
    for obj, solids in _solids(doc, params):
        parts = [(s.Volume, s.CenterOfMass) for s in solids]
        items.append({"object": obj.Name, "volume": fmt.num(sum(v for v, _ in parts)),
                      "center": fmt.vec(_centre(parts))})  # fmt: skip
        weighted += parts
    return {"volume": fmt.num(sum(v for v, _ in weighted)), "center": fmt.vec(_centre(weighted)), "objects": items}


def _density(obj, path):
    """(card name, density in kg/m^3) of the object's ShapeMaterial."""
    material = getattr(obj, "ShapeMaterial", None)
    if material is None:
        raise _invalid(path, "%r has no material; %s" % (obj.Name, _SET_DENSITY))
    if material.UUID == _DEFAULT_MATERIAL:
        raise _invalid(path, "%r has only the placeholder material 'Default' (1 kg/m^3); %s" % (obj.Name, _SET_DENSITY))
    value = material.getPhysicalValue("Density") if material.hasPhysicalProperty("Density") else None
    density = float(value.getValueAs("kg/m^3")) if value is not None else 0.0
    if density <= 0:
        raise _invalid(path, "the material %r of %r has no density; %s" % (material.Name, obj.Name, _SET_DENSITY))
    return material.Name, density


def _matrix(shape):
    matrix = shape.MatrixOfInertia
    return numpy.array([[matrix.A[row * 4 + col] for col in range(3)] for row in range(3)])


def mass(params):
    doc = refs.find_document(params.get("document"))
    given = params.get("density")
    if given is not None and given <= 0:
        raise _invalid("params.density", "must be > 0 kg/m^3, got %s" % given)
    items, parts, total_volume = [], [], 0.0  # parts: (mass in g, global centre, inertia about it in g mm^2)
    for i, (obj, solids) in enumerate(_solids(doc, params)):
        name, density = (None, given) if given is not None else _density(obj, "params.objects[%d]" % i)
        rho = density * _G_PER_MM3
        own = [(rho * s.Volume, s.CenterOfMass, rho * _matrix(s)) for s in solids]
        own_volume = sum(s.Volume for s in solids)
        total_volume += own_volume
        items.append({"object": obj.Name, "material": name, "density": fmt.num(density),
                      "volume": fmt.num(own_volume), "mass": fmt.num(sum(m for m, _, _ in own))})  # fmt: skip
        parts += own
    total = sum(m for m, _, _ in parts)
    centre = _centre([(m, c) for m, c, _ in parts])
    inertia = numpy.zeros((3, 3))
    for m, c, own in parts:  # parallel axis theorem, about the common centre
        d = numpy.array([c.x - centre.x, c.y - centre.y, c.z - centre.z])
        inertia += own + m * (d.dot(d) * numpy.eye(3) - numpy.outer(d, d))
    moments, axes = numpy.linalg.eigh(inertia)
    return {
        "mass": fmt.num(total), "volume": fmt.num(total_volume), "center_of_mass": fmt.vec(centre),
        "inertia": {"matrix": [[fmt.num(v) for v in row] for row in inertia],
                    "principal_moments": [fmt.num(v) for v in moments],
                    "principal_axes": [[fmt.num(v) for v in axes[:, k]] for k in range(3)]},
        "objects": items,
    }  # fmt: skip


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


_OBJECT = {"type": "string", "description": "Name or label of an object with a shape (a Body gives its whole solid)."}


def _ref(sub, required=("object",)):
    return {"type": "object", "additionalProperties": False, "required": list(required),
            "properties": {"object": _OBJECT, "sub": {"type": "string", "description": sub}}}  # fmt: skip


_ANY = _ref('Optional element such as "Vertex1", "Edge3" or "Face6" (pick with shape.topology); without it the '
            "whole object.")  # fmt: skip
_DIRECTION = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "object": _OBJECT,
        "sub": {"type": "string", "description": 'A straight edge ("Edge3", its direction from its first to its last '
                "vertex) or a planar face (\"Face6\", its outward normal)."},
        "direction": {"type": "array", "items": {"type": "number"}, "description": "Or a direction [x, y, z], not "
                      "zero, instead of object and sub."},
    },
}  # fmt: skip
_OBJECTS = {"type": "array", "items": {"type": "string"}, "description": "Names or labels of solids; they are "
            "summed as given (overlapping volume counts twice)."}  # fmt: skip

_TOOLS = (
    ("measure.distance", distance, (
        "Measure the minimum distance between two shapes or sub-elements (vertex, edge, face, or whole objects), "
        "with the closest points point1 and point2 and delta = point2 - point1 (dx, dy, dz). 0 when they touch or "
        "overlap. " + _UNITS,
        {"from": {"object": "Box", "sub": "Face2"}, "to": {"object": "Cylinder"}},
    ), _schema(["from", "to"], {"from": _ANY, "to": _ANY})),
    ("measure.angle", angle, (
        "Measure the angle, 0..180 degrees, between two directions, each a straight edge, a planar face's outward "
        "normal or a given vector; the result lists both unit directions. A straight edge has no inherent sense, so "
        "180 - angle is the same pair of lines. " + _UNITS,
        {"first": {"object": "Box", "sub": "Face1"}, "second": {"direction": [0, 0, 1]}},
    ), _schema(["first", "second"], {"first": _DIRECTION, "second": _DIRECTION})),
    ("measure.length", length, (
        "Measure the length of edges, or the total edge length of whole objects (a wire, sketch or curve), summed, "
        "with each element's length. " + _UNITS,
        {"elements": [{"object": "Box", "sub": "Edge1"}, {"object": "Sketch"}]},
    ), _schema(["elements"], {"elements": {"type": "array", "items": _ref(
        'Optional edge such as "Edge3"; without it every edge of the object.'), "description": "One or more."}})),
    ("measure.area", area, (
        "Measure the area of faces, or the total surface area of whole objects, summed, with each element's area. "
        + _UNITS,
        {"elements": [{"object": "Box", "sub": "Face6"}]},
    ), _schema(["elements"], {"elements": {"type": "array", "items": _ref(
        'Optional face such as "Face6"; without it every face of the object.'), "description": "One or more."}})),
    ("measure.radius", radius, (
        "Measure the radius and diameter of a circular edge (circle or arc) or of a cylinder or sphere face, with "
        "its centre and axis. " + _UNITS,
        {"element": {"object": "Cylinder", "sub": "Edge2"}},
    ), _schema(["element"], {"element": _ref('A circular edge ("Edge2") or a cylinder or sphere face ("Face1").',
                                             ("object", "sub"))})),  # fmt: skip
    ("measure.position", position, (
        "Measure the position (x, y, z) of a vertex. " + _UNITS,
        {"element": {"object": "Box", "sub": "Vertex1"}},
    ), _schema(["element"], {"element": _ref('A vertex such as "Vertex1".', ("object", "sub"))})),
    ("measure.volume", volume, (
        "Measure the volume of solids and their centre of volume (the centre of mass at uniform density), in "
        "total and per object; no density needed. " + _UNITS,
        {"objects": ["Body"]},
    ), _schema(["objects"], {"objects": _OBJECTS})),
    ("measure.mass", mass, (
        "Mass properties of solids (as Std_MassProperties): mass in g, volume, centre of mass, and the inertia "
        "tensor about the centre of mass in global axes in g*mm^2 with its principal moments (ascending) and "
        "principal axes. The density, in kg/m^3, is density when given (for every object), else each object's "
        "material card (ShapeMaterial); the placeholder 'Default' card or a card without a density is an error. "
        + _UNITS,
        {"objects": ["Body"], "density": 7850},
    ), _schema(["objects"], {"objects": _OBJECTS, "density": {"type": "number", "description": "kg/m^3 > 0 "
                             "(e.g. 7850 steel, 2700 aluminium, 1240 PLA); default: each object's material."}})),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func)
