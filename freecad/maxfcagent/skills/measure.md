---
name: measure
description: "Trigger: measuring a model: a distance or clearance, an angle, an edge length, a face area, a hole radius or diameter, a vertex position, a volume, a mass or weight, a centre of mass or gravity, or moments of inertia (measure.distance, measure.angle, measure.length, measure.area, measure.radius, measure.position, measure.volume, measure.mass). Teaches which tool to use, units, global coordinates, density and materials, and the errors."
---

# Measure

The `measure.*` tools give what FreeCAD's Std_Measure and Std_MassProperties show, as numbers the agent can use.
They are **read-only**: they never add a measurement object, never open a transaction and never change the
document, so call them freely before and after edits (for example to check a clearance or a wall thickness).

## Which tool

| Question | Tool | Give |
|---|---|---|
| How far apart are two things, and where are they closest? | `measure.distance` | `from`, `to`: `{object, sub?}` |
| Angle between faces, straight edges or axes | `measure.angle` | `first`, `second`: `{object, sub}` or `{direction}` |
| Length of edges, a wire, a sketch | `measure.length` | `elements`: `[{object, sub?}]` |
| Area of faces, total surface area | `measure.area` | `elements`: `[{object, sub?}]` |
| Radius or diameter of a hole, a fillet, an arc, a sphere | `measure.radius` | `element`: `{object, sub}` |
| Coordinates of a corner | `measure.position` | `element`: `{object, sub: "VertexN"}` |
| Volume and centre of volume (no density) | `measure.volume` | `objects` |
| Mass, centre of mass, inertia | `measure.mass` | `objects`, optional `density` |

Pick sub-elements (`"Face6"`, `"Edge3"`, `"Vertex1"`) with `shape.topology`, which lists each face's normal and
each edge's length and endpoints. A Body is given as itself (`"Body"`): its shape is the whole solid.

## Units and coordinates

- Lengths in mm, areas in mm^2, volumes in mm^3, angles in degrees (0..180).
- Mass in **g**, inertia in **g*mm^2**, density in **kg/m^3** (7850 steel, 2700 aluminium, 1240 PLA).
- Every point, centre, axis and direction is in **document (global) coordinates**, also for an object inside a
  moved Body or App::Part: the tools place its shape by the container's placement first.

## The tools

- **`measure.distance`**: the minimum distance between two shapes or sub-elements (vertex, edge, face or a whole
  object), with the closest points `point1` and `point2` and `delta` = point2 - point1. It is 0 when they touch,
  overlap or one is inside the other: it measures clearance, not penetration.
- **`measure.angle`**: each side is a straight edge (direction from its first to its last vertex), a planar face
  (outward normal) or a `direction` vector. Two faces that face each other give 180; a straight edge has no sense,
  so read 180 - angle when you need the acute angle. The result lists both unit directions.
- **`measure.length` / `measure.area`**: sum over the elements; an element without `sub` is the whole object
  (every edge, or every face). Each element's own value is listed too.
- **`measure.radius`**: a circle or arc edge, or a cylinder or sphere face; gives radius, diameter, centre and
  axis.
- **`measure.position`**: a vertex's x, y, z.
- **`measure.volume`**: total and per-object volume and centre of volume of solids. With uniform density this is
  the centre of mass, so no density is needed.
- **`measure.mass`**: mass, volume, centre of mass, the inertia tensor about the centre of mass in global axes
  (products of inertia with the tensor's minus sign), the principal moments (ascending) and the principal axes.
  Several objects are combined about their common centre of mass (parallel axis theorem).

Objects are summed as given: overlapping solids count twice, and a Body plus its own Pad counts the Pad twice.

## Density and materials

`measure.mass` takes the density from:

1. `density` (kg/m^3), when given; it applies to every object and the result's `material` is null.
2. Otherwise each object's material card (`ShapeMaterial`), set with `material.assign`. The result lists each
   object's card name and density.

Every new shape in 26.3 has the placeholder card `Default` (1 kg/m^3), which is not a real material, and some
cards (the CAM `Machining` ones such as `Steel-Generic`) have no density. Both are refused with `invalid_params`;
assign a card that has a density or pass `density`. The material skill finds such a card (`material.list` with
`model: "Density"`). Ask the user for the material when it matters (a weight for
shipping, a part's inertia for a motor), and say which density you used.

## Errors and how to fix them

- `bad_reference` on `...object`: no such object, or it has no shape (a group, an App::Part, a mesh). Name a
  shaped object; list an App::Part's objects one by one; read a mesh's volume and area with `mesh.evaluate`, or
  convert it with `part.from_mesh`.
- `bad_reference` on `...sub`: the element does not exist or is the wrong kind (a vertex for an angle, a face for
  a length). Pick it with `shape.topology`; the message lists the valid range.
- `invalid_params` "not straight" or "not planar": an angle on a curved edge or face. Use a straight edge, a
  planar face or a `direction`.
- `invalid_params` "not a circle or arc" or "not a cylinder or sphere face": the radius of a straight edge or a
  flat face. Pick the circular edge or the round face.
- `invalid_params` "must not be [0, 0, 0]": a zero `direction`. Give a non-zero vector.
- `invalid_params` "has no solid": the volume or mass of a face, shell or sketch. `part.make_solid` closes faces
  into a solid.
- `invalid_params` "placeholder material 'Default'" or "has no density": no real density. `material.assign` a
  card with a density, or give `density`.
- `invalid_params` on `params.elements` or `params.objects`: an empty list. Give at least one.

## Worked example

A 100 x 60 x 8 mm plate, then its volume and its mass in steel (the read-only steps can run in a batch after the
modelling steps, or as separate calls):

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 100, "height": 60}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 100},
          {"type": "distance", "geo1": 1, "value": 60}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 8}},
      {"command": "measure.volume", "params": {"objects": ["Body"]}},
      {"command": "measure.mass", "params": {"objects": ["Body"], "density": 7850}}
    ]
  }
}
```

The volume is 48000 mm^3 with its centre at [50, 30, 4]; the mass is 376.8 g. To measure a hole, call
`shape.topology` on the Body, take the cylinder face, and call `measure.radius` with it.
