---
name: part
description: "Trigger: Part workbench modelling at the document root: CSG of primitives, booleans, multi-solid compounds, curves, wires, surfaces, link arrays, shape repair and mesh conversion (part.primitive, part.boolean, part.split, part.join, part.extrude, part.revolve, part.mirror, part.scale, part.loft, part.sweep, part.ruled_surface, part.make_face, part.project_on_surface, part.fillet, part.chamfer, part.offset, part.offset2d, part.thickness, part.compound, part.explode, part.compound_filter, part.refine, part.reverse, part.copy, part.check, part.make_solid, part.build, part.defeaturing, part.cross_sections, part.tolerance_set, part.datum, part.attachment, part.link_array, part.from_mesh, part.curve_net). Teaches when to use Part or PartDesign, each tool and its errors, and worked examples."
---

# Part workbench modelling

Build shapes at the document root from primitives, curves and other shapes: CSG (boxes and cylinders cut and fused),
compounds of several solids, wires and surfaces, swept and lofted shapes, link arrays, and repair of shapes that came
from elsewhere. Every Part result is its own object that links its inputs; most follow their inputs' later changes.

## Part or PartDesign

**A single solid part with a feature history is PartDesign** (the partdesign skill): one Body, fully constrained
sketches, pads, pockets, holes and patterns. Use Part for the rest:

| Need | Use |
|---|---|
| One machined or printed part, built feature by feature, with sketches you will edit | PartDesign Body |
| Quick shape from boxes, cylinders, spheres cut and fused (CSG), no sketch | `part.primitive` + `part.boolean` |
| Several separate solids kept as one object (an assembly-like group, a kit of plates) | `part.compound` |
| Curves and wires: a helix, a spiral, a polyline path, a circle profile | `part.primitive` |
| Surfaces and shells: lofts, sweeps, ruled surfaces, faces from wires, projections | the surface tools |
| A tube along a 3D path built from primitives (no sketch) | `part.sweep` |
| Copies of a whole object, solid or not, as lightweight links | `part.link_array` |
| Repair, inspect, section or convert a shape (STEP import, mesh) | `part.check`, `part.make_solid`, `part.from_mesh`, ... |

Part tools do not work inside a Body; use the `partdesign.*` twin there (`partdesign.primitive`,
`partdesign.fillet`, `partdesign.datum`, ...). How the two meet:

- **A Body (or App::Part) is given as itself.** It is a root object with the global shape: give `"Body"` to the
  booleans, split, join, fillet, chamfer, offsets, thickness, compound tools, `part.link_array` and `part.copy`,
  and `{object: "Body", sub: "Face6"}` as an attachment reference. A feature inside it (`Pad`) is refused there
  (`invalid_params`): in 26.3 its shape is local to the container, so the result would lose its placement.
- **Sources inside a Body go through a hidden SubShapeBinder.** `part.extrude`, `part.revolve`, `part.mirror`,
  `part.scale`, `part.loft`, `part.sweep`, `part.ruled_surface`, `part.make_face` and `part.project_on_surface`
  take a sketch or feature inside a Body (or a face or edge `{object, sub}`) and link it through a binder that keeps
  the body placement; the result lists it in `binder` or `binders`.
- **`part.copy` with mode `transformed`** turns anything inside a Body or App::Part into a plain root shape at its
  global position. `part.check` and the part_shape tools read the global shape directly.

## Workflow

1. **Look first.** `document.inspect` for the names. FreeCAD names new objects after their type: `Box`, `Box001`,
   `Cylinder`, `Circle`, `Polyline`, `Helix`, `Fusion`, `Cut`, `Common`, `Fillet`, `Sweep`, `ArrayPolar`, ...
2. **Primitives in place.** Give `position` [x, y, z] and `rotation` `{axis, angle}`; Part primitives sit at their
   placement, not on a sketch plane. A box's origin is its corner, a cylinder's or cone's its base center.
3. **Dress-ups on primitives first.** Fillet and chamfer edges of a primitive before booleans: its edge names are
   fixed (box: `Edge1`, `Edge3`, `Edge5`, `Edge7` are the vertical edges at (0,0), (0,W), (L,0), (L,W)). After a
   boolean, read `shape.topology` and pick edges by geometry; never guess `EdgeN`.
4. **Combine.** `part.boolean`, `part.split`, `part.join`; inputs are hidden and stay linked.
5. **Check.** Read `verification` (`recompute` "ok", no `invalid_objects`), then `part.check` on the final object:
   `valid` true and no `problems`. Put the steps in one `batch` for one undo step.

**Main dimensions go to Params by default**, even when the user did not say "parametric": the sizes the user would
plausibly change (overall size, thickness, key hole diameters, counts, spacing) become properties of a VarSet
labelled `Params` (reuse it if the document has one), and `expression.set` binds the primitives and arrays to them
(box `Length`/`Width`/`Height`, cylinder `Radius`, `Placement.Base.x`). Small chamfers, fillets and clearances stay
fixed values. To change a size later, change the Params property, not the object. Skip it for a quick throwaway
shape or when the user wants fixed values. The VarSet skill (`varset.*`, `expression.set`) has the steps and the
reference syntax.

## The tools

### Primitives

- `part.primitive {shape, ...fields, position?, rotation?, attachment?}`. Solids: `box` length, width, height;
  `cylinder` radius, height (angle, first_angle, second_angle); `sphere` radius (angle1..3); `cone` radius1,
  radius2, height (angle); `torus` radius1, radius2 (angle1..3); `ellipsoid` radius1, radius2 (radius3, angle1..3);
  `prism` polygon, circumradius, height; `wedge` xmin..z2max; `tube` outer_radius, inner_radius, height. Face:
  `plane` length, width. Curves: `circle` radius (angle1, angle2 for an arc); `ellipse` major_radius, minor_radius;
  `regular_polygon` polygon, circumradius; `point` x, y, z; `line` start, end; `polyline` points (closed); `helix`
  pitch, height, radius (angle: cone half-angle, left_handed); `spiral` growth, rotations, radius.
- `attachment {references: [{object, sub?}], mode?}` makes it follow 1 to 4 references; position and rotation then
  offset it in the attached axes. The result gives volume, area or length, placement and bounding box.
- Errors: a field of another shape (`is not a field of a box (fields of a box: ...)`), a missing field, sizes <= 0,
  `inner_radius` >= `outer_radius` (use a cylinder), `minor_radius` > `major_radius` (swap them and rotate 90
  degrees), a polyline point that repeats the one before it, `end` equal to `start`, a torus `radius2` >=
  `radius1`. `a polyline cannot be attached; give its points in place, or use position and rotation`. A mode that
  does not fit lists the modes that do. `references place nothing`: give a face, plane, edge, vertices or object.

### Booleans, split and join

- `part.boolean {operation, objects, refine?}`: `cut` and `section` take exactly [base, tool]; `fuse` and `common`
  take 2 or more (3+ make a MultiFuse or MultiCommon). `refine` (default true) merges the coplanar seams; a
  `section` (edges) takes no refine.
- `part.split {operation, objects, mode?}`: `fragments` (every piece of overlapping objects, one compound), `slice`
  (the first object cut by the others: solids, faces or planes), `slice_apart` (a slice plus one object per piece,
  listed in `pieces`), `xor`. `mode` standard, split or compsolid, for fragments and slice only.
- `part.join {operation, objects, refine?}`: walls and tubes. `connect` (2+), `embed` and `cutout` ([base, tool];
  cutout makes the hole for a pipe through a wall).
- Errors, all rolled back: `gives an empty shape: the objects do not overlap`; `leaves objects[1] (Box001)
  unchanged: the other objects miss it or add nothing to it` (a cut by a tool that misses, a fuse with a shape
  fully inside, a **common of a shape fully inside another**: that is the small shape itself, use it directly);
  `the objects do not touch, so nothing is combined or split` (a fuse of separate shapes: use `part.compound`);
  an object given twice; `cut takes exactly 2 objects ... combine several tools first with part.boolean fuse`.
  Move the objects so they overlap (bounding boxes in the results or `shape.topology`).

### Extrude, revolve, mirror, scale

`source` is an object name or `{object, sub}` for one face or edge (made into a binder).

- `part.extrude {source, length, length_back?, symmetric?, reversed?, direction?, taper?, taper_back?, solid?}`:
  a 2D profile (wire, face, sketch, edge) along `"normal"` (default, needs a planar profile), [x, y, z] or a
  straight edge `{object, sub}`. `solid` closes a closed profile; without it a closed wire gives a shell.
- `part.revolve {source, axis, center?, angle?, symmetric?, solid?}`: axis [x, y, z] through center, or a straight
  edge (then no center). angle != 0, -360..360, default 360.
- `part.mirror {source, plane, point?}`: XY, XZ, YZ or a normal [x, y, z] through point, or a planar face
  `{object, sub}` (then no point).
- `part.scale {source, factor | factors}`: about the source's placement origin; factors [x, y, z] make B-splines.
- Errors: `length plus length_back must be > 0`; length_back with symmetric (give one of them); taper outside
  -90..90; `gives no volume` or `gives no area` (solid on an open profile, or a direction in the profile's plane);
  center with an edge axis (the edge sets the point); a profile crossing the revolve axis; `a scale of 1 changes nothing`; a factor <= 0
  (`use part.mirror to flip`); exactly one of factor or factors.

### Loft, sweep, ruled surface, face, projection

- `part.loft {profiles, solid?, ruled?, closed?, max_degree?}`: 2+ profiles in order on separate planes; a point
  (`part.primitive point`) may start or end it. `closed` needs 3+ profiles; max_degree 2..25.
- `part.sweep {profiles, spine, solid?, frenet?, transition?}`: profiles moved along a spine (polyline, helix,
  sketch, or one edge `{object, sub}`). Each profile must cross the spine near its start, not lie in its plane.
  `frenet: true` on a helix keeps the profile upright; `transition` transformed (default), right_corner or
  round_corner for a spine with kinks.
- `part.ruled_surface {curve1, curve2, orientation?}`: straight lines between two edges or wires (both open or both
  closed); orientation auto, forward, reversed. The curves stay visible.
- `part.make_face {profiles, maker?}`: a planar face from closed wires or sketches; an inner wire is a hole with
  maker bullseye (default) or cheese; simple makes one face per wire.
- `part.project_on_surface {support: {object, sub}, sources, mode?, direction?, height?, offset?}`: project faces or
  edges onto a face along direction (default [0, 0, 1], either sign). mode all, faces or edges; `height` > 0 (mode
  all only) makes a solid that deep, e.g. embossed text on a curved face.
- Errors: the hint says what to change: profiles at the same place, `solid` with open profiles, a profile lying in
  the spine plane, `a closed loft needs at least 3 profiles`, `height ... needs mode all`, a projection that misses
  the face (`direction` parallel to it, or sources beside it).

### Fillet, chamfer, offset, thickness

`object` is any object with a shape; show or hide objects with `object.set` `Visibility`.

- `part.fillet {object, edges, radius?}`: edges `"Edge3"` or `{edge, radius, end_radius}` (a varying radius).
  `part.chamfer {object, edges, size?}`: `{edge, size, size2}` for an asymmetric bevel.
- `part.offset {object, value, mode?, join?, fill?, intersection?, self_intersection?}`: 3D; value > 0 grows, < 0
  shrinks; mode skin, pipe, recto_verso; join arc (default), intersection (sharp), tangent; `fill` closes an
  offset face or shell into a solid.
- `part.offset2d {object, value, mode?, join?, fill?, intersection?}`: a planar face, wire or sketch in its plane.
  mode pipe (default) grows or shrinks a closed outline, or outlines an open wire; skin offsets an open wire to one
  side; `fill` gives the ring between them.
- `part.thickness {object, faces, value, ...}`: hollow a solid, removing `faces` (open). value < 0 keeps the outer
  size, > 0 grows outward.
- Errors: `value: must not be 0`; an edge or face given twice; `is required; give it on the edge, or params.radius
  for all`; `leaves the shape unchanged` (26.3 returns the source unchanged when a thickness fails, so it is
  refused); `gives an invalid shape` (a radius too large for the edge or its neighbours: smaller radius, fewer
  edges; an inward offset over half the thinnest wall); `skin is for open wires; leave mode out (pipe)`.

### Compounds, refine, reverse, copy

- `part.compound {objects}`: 2+ objects as one shape without fusing them; they follow their objects.
- `part.explode {object}`: one object per child of a compound, in child order (in a group when several).
- `part.compound_filter {object, filter, items?, stencil?, window?, invert?}`: `items` keeps pieces by index
  (from 0); `collision` keeps pieces touching `stencil`; `volume`, `area`, `length`, `distance` keep pieces within
  `window` [from, to] percent (default [80, 100]) of the largest piece, or of the stencil.
- `part.refine {object}`: a parametric copy with seams merged. `part.reverse {object}`: orientation flipped.
- `part.copy {object, mode?, sub?}`: a plain, **non-parametric** copy: simple (root objects only), transformed
  (global placement of an object inside a Body or App::Part) or element (one face, edge or vertex `sub`).
- Errors: `'Pad' is inside 'Body', whose placement would be lost; give 'Body' itself, or first make a part.copy
  with mode transformed`; `give 2 or more objects; a compound of one adds nothing`; `is a Solid, not a compound`
  (explode, filter); `every piece passes, so nothing is filtered`; an index out of range;
  `has nothing to merge ... it is already refined` (booleans already refine by default).

### Check and repair

- `part.check {object, bop?}`: read-only. `valid`, each problem with its sub-element (`Face3`), and counts, volume,
  area, length, global bounding box. `bop: true` adds the stricter boolean check: run it before a boolean that
  fails on imported shapes.
- `part.make_solid {object}`: close faces or a shell into a solid. `part.build {kind, elements}`: an edge from 2
  vertices, a wire from edges, a face from edges or vertices in outline order, a shell or solid from faces.
- `part.defeaturing {object, faces}`: take out a hole, fillet or boss by all its faces.
- `part.cross_sections {object, plane, positions}`: wires where XY, XZ or YZ planes cut it, at global positions.
- `part.tolerance_set {objects, min_tolerance, max_tolerance?, refine?}`: a parametric copy with tolerances raised,
  for booleans of shapes that almost touch.
- **Not parametric:** make_solid, build, defeaturing and cross_sections make a plain Part::Feature (`parametric`
  false): it will not follow later edits of its inputs; call the tool again after changing them.
- Errors: `is already a solid ... part.check tells why a solid is broken`; `the faces are not closed (the shell has
  gaps)`; `the edges do not connect into one wire (2 pieces)`; `leaves the shape unchanged` (defeaturing: give all
  faces of one feature); `a XY plane at z = 40 cuts nothing; the shape spans 0..10`; `every tolerance is already
  within the limits`; `has no shape ... (a mesh needs part.from_mesh first)`.

### Datums and attachment

- `part.datum {kind, references?, mode?, position?, rotation?, container?}`: plane, line, point or
  coordinate_system at the root or in an App::Part (`partdesign.datum` in a body). With references it follows them:
  flat_face on a face, two_point on an edge, translate on a vertex, object_xy on a whole object.
- `part.attachment {object, references?, mode?, position?, rotation?, detach?}`: change only the given fields of an
  attachable object (Part primitive, Part datum, sketch, PartDesign feature); `detach: true` alone keeps the place.
- Errors: `Pad is in Body but the attached object is in the document root; FreeCAD would ignore the container's
  placement. give the body Body itself with the same sub`; a reference that depends on the object (a cycle); a mode
  that does not fit (lists those that do); `is not attached; give references`; `changes nothing`; an object that
  is not attachable (a Part::Feature copy, a boolean: move it with its placement).

### Link arrays

- `part.link_array {source, kind, ...}`: lightweight links of a whole object; the first copy sits on the source.
  `linear`: count with length or spacing along direction (default "X"), count2 for a grid. `polar`: count about
  axis (default "Z") over angle (default 360) or spacing degrees. `circular`: rings with radial_distance,
  tangential_distance. `path`: along the edges of `path` by count and/or spacing, `align` to the tangent. `point`:
  a copy on every vertex of `points`. "X", "Y", "Z" are the source's own axes through its origin. `path` and
  `tangent_axis` may sit inside a Body or App::Part; `points` and edge directions or axes may not (26.3 drops
  that container placement), so give root objects there.
- Errors: a field of another kind; a count under 2 (one copy is the source itself); exactly one of length or
  spacing; `copies 0 and 5 coincide` (a direction repeats, or a closed path ends where it starts); `gives 3 copies, not 6` (the path is
  too short for spacing); a path or point source with a rotation (rotate the array afterwards).

### Mesh and curve networks

- `part.from_mesh {mesh, output?, tolerance?, sew?, solid?, refine?}`: a Mesh::Feature into a sewn shell, a
  solid (`solid: true`, closed mesh only) or a point cloud (`output: "points"`). A plain copy: not parametric.
- `part.curve_net {path}`: an absolute .brep, .step or .iges file of curves; it is reread on recompute.
- Errors: `the mesh is not closed, so it makes no solid` (repair it, raise tolerance, or leave solid out);
  `refine merges nothing` (a curved mesh); a shape-only field with `output: "points"`; a relative path or another
  extension.

## Pitfalls (FreeCAD 26.3)

- A feature inside a Body or App::Part has a shape local to it; tools without a binder refuse it: give the Body
  itself or make a `part.copy` transformed.
- A boolean result is a Compound holding one solid; `part.check` shows `solids: 1`.
- Booleans refine by default, so `part.refine` on their result has nothing to merge.
- Edge and face names change after every boolean; fillet primitives first, or pick by geometry.
- A sweep profile must sit at the spine start, across it: a circle (normal z) at the start of a spine that rises
  along z, or rotated 90 degrees about x onto the start of a helix at [radius, 0, 0].

## Worked examples

Each block is a `batch` call on a new, empty document.

A CSG bracket: a base plate with two rounded corners, an upright, a hole through each, then a check (one solid,
valid). The fillet is made on the box, whose edge names are fixed, before the booleans renumber them:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "part.primitive", "params": {"shape": "box", "length": 60, "width": 40, "height": 8}},
      {"command": "part.fillet", "params": {"object": "Box", "edges": ["Edge5", "Edge7"], "radius": 8}},
      {"command": "part.primitive", "params": {"shape": "box", "length": 8, "width": 40, "height": 50}},
      {"command": "part.boolean", "params": {"operation": "fuse", "objects": ["Fillet", "Box001"]}},
      {"command": "part.primitive", "params": {"shape": "cylinder", "radius": 5, "height": 8,
        "position": [0, 20, 35], "rotation": {"axis": [0, 1, 0], "angle": 90}}},
      {"command": "part.primitive", "params": {"shape": "cylinder", "radius": 4, "height": 8, "position": [40, 20, 0]}},
      {"command": "part.boolean", "params": {"operation": "cut", "objects": ["Fusion", "Cylinder"]}},
      {"command": "part.boolean", "params": {"operation": "cut", "objects": ["Cut", "Cylinder001"]}},
      {"command": "part.check", "params": {"object": "Cut001", "bop": true}}
    ]
  }
}
```

A swept handle: a polyline spine up, across and down, a circle profile at its start (its normal is z, along the
first segment), and a solid sweep with round corners:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "part.primitive", "params": {"shape": "polyline", "points": [[0, 0, 0], [0, 0, 30], [40, 0, 30], [40, 0, 0]]}},
      {"command": "part.primitive", "params": {"shape": "circle", "radius": 4}},
      {"command": "part.sweep", "params": {"profiles": ["Circle"], "spine": "Polyline", "solid": true,
        "transition": "round_corner"}},
      {"command": "part.check", "params": {"object": "Sweep"}}
    ]
  }
}
```

A polar link array of a bolt: a shank and a hex head fused 30 mm off the z axis, then 6 linked copies around "Z"
(the fused bolt's own axis, through the origin):

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "part.primitive", "params": {"shape": "cylinder", "radius": 3, "height": 20, "position": [30, 0, 0]}},
      {"command": "part.primitive", "params": {"shape": "prism", "polygon": 6, "circumradius": 5.5, "height": 4,
        "position": [30, 0, 20]}},
      {"command": "part.boolean", "params": {"operation": "fuse", "objects": ["Cylinder", "Prism"]}},
      {"command": "part.link_array", "params": {"source": "Fusion", "kind": "polar", "count": 6}},
      {"command": "part.check", "params": {"object": "ArrayPolar"}}
    ]
  }
}
```
