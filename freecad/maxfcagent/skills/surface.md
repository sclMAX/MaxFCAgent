---
name: surface
description: "Trigger: freeform surfaces with the Surface workbench: filling an N-sided patch from boundary edges, boundary (geom fill) surfaces from 2 to 4 curves, skinning through section curves, extending a face, blend curves between edges, cutting a surface by another shape, curves on a mesh, sewing faces into a shell and closing it into a solid (surface.filling, surface.geom_fill, surface.sections, surface.extend, surface.blend_curve, surface.cut, surface.sew, then part.make_solid; mesh.curve_on_mesh for curves on a mesh). Teaches the boundary to surface to shell to solid workflow, edge order and continuity, the extension fractions, the sewing tolerance and the pitfalls."
---

# Surface

The `surface.*` tools drive FreeCAD 26.3's Surface workbench without its task panels: you pass the edges, faces
and points by reference instead of picking them. Every tool makes a **parametric** feature that follows its
inputs, and every call is one undo step. Results report the real `type` (the FreeCAD TypeId), the `name` and the
`shape` (`type`, `faces`, `area`, `bbox`, `valid`).

A Surface feature is a face, a shell or an edge, not a solid. A solid needs a closed set of faces: sew them with
`surface.sew`, then close the shell with `part.make_solid`. Plain lofts and sweeps of closed profiles are Part
(`part.loft`, `part.sweep`); a feature history of solids is PartDesign.

## References

- An element: `{object, sub}` such as `{"object": "Box", "sub": "Edge4"}`; `FaceN` and `VertexN` the same way.
- A name or label alone takes **every** element of the asked kind of that object, in order: a Draft wire or a
  B-spline as one edge, a part's 6 faces for `surface.sew`.
- Surface features read elements in the **object's own coordinates**. Objects inside a moved PartDesign Body or
  App::Part are not handled: build at the document root, or with the Body at the origin.
- Element names are FreeCAD's (`Edge4` is not "the top front edge"): read the object's topology
  (`document.inspect`, the face centres and edge ends) and pick by geometry, never by guessing the number.

## Workflow

1. **Boundary curves.** Edges of a part, Draft wires, arcs and B-splines (`draft.bspline`, `draft.bezier`),
   Part primitives (`part.primitive` circle, line, polyline) or a curve on a mesh (below).
2. **Surface** from them: `surface.filling`, `surface.geom_fill` or `surface.sections`.
3. **Edit** it: `surface.extend`, `surface.blend_curve`, `surface.cut`.
4. **Close** it: `surface.sew` the faces into a shell; when it reports `closed: true`, `part.make_solid` on the
   sewing gives the solid.
5. **Check** `verification` (`recompute` "ok", no `invalid_objects`) and `valid` in each `shape`. Put the steps in
   one `batch` for one undo step.

## Surfaces from curves

**`surface.filling`** (`Surface::Filling`, an N-sided patch) `{boundary, unbound?, points?, initial?, settings?}`:

- `boundary`: **2 edges or more that close one loop** end to end. Any order: the tool chains them (FreeCAD needs
  them consecutive) and returns the order it used as `boundary_order` (indices into `boundary`). Edges that do not
  close one loop are refused.
- **One closed edge (a circle) always fails** in FreeCAD, with or without points, so it is refused: split it into
  2 arcs (`part.primitive` circle with `angle1`/`angle2`, or `draft.arc` twice).
- Each boundary item may carry `continuity`: `C0` (default, passes through the edge), `G1` (tangent) or `G2`
  (curvature), **with a `support` face of the same object holding that edge** (`{object, sub: EdgeN,
  continuity: "G1", support: "FaceM"}`). G1/G2 without a support face, or with a face that does not hold the edge,
  is refused.
- `points`: vertices the surface passes through (e.g. a `part.primitive` point), the way to raise a dome.
  `unbound`: edges inside the loop the surface follows. `initial`: a face to start from.
- Settings are FreeCAD's: `degree` (3), `points_on_curve` (15), `iterations` (2), `anisotropy`, `tolerance_2d`,
  `tolerance_3d` (1e-4 mm), `tolerance_angular`, `tolerance_curvature`, `maximum_degree` (8), `maximum_segments`.

**`surface.geom_fill`** (`Surface::GeomFillSurface`, a boundary surface) `{edges, fill_type?, reversed?}`:

- 2, 3 or 4 curves. 3 or 4 must meet end to end; 2 may be apart (a ruled-like skin between them).
- `fill_type`: `stretched` (default), `curved` (2 curves must then share an end) or `coons`, which **needs Bézier
  curves for 3 or 4 edges** (`draft.bezier`; B-splines and lines fail in FreeCAD with "Curves are disjoint", so
  the tool refuses them).
- `reversed`: one flag per edge, to flip a curve that twists the surface.

**`surface.sections`** (`Surface::Sections`, skinning) `{sections}`: a face through 2 or more open curves, in
order. For closed profiles that should become a solid, use `part.loft` instead.

## Editing

- **`surface.extend`** (`Surface::Extend`) `{face, u_neg?, u_pos?, v_neg?, v_pos?, symmetric_u?, symmetric_v?,
  samples_u?, samples_v?, tolerance?}` makes a new face that grows a face past its edges. **Each extension is a
  fraction of the face's length in that direction, not mm**: 0.1 on a 10 mm face adds 1 mm; the default 0.05 per
  side turns a 10 mm square into 11 mm. Range -0.5 to 10 (negative trims). `symmetric_u`/`symmetric_v` put one
  value on both sides: give `u_neg` or `u_pos`, not two different values. `face` is one face: an object with one
  face or `{object, sub: FaceN}`.
- **`surface.blend_curve`** (`Surface::FeatureBlendCurve`) `{start, end, start_parameter?, end_parameter?,
  start_continuity?, end_continuity?, start_size?, end_size?}`: a Bézier edge bridging a point of one edge to a
  point of another. The parameter is 0 (the edge's first end, default) to 1 (its last end); continuity 0 touches,
  1 tangent, 2 curvature (default), up to 21; the curve's degree is start + end continuity + 1. Use it as a
  boundary edge of the next filling.
- **`surface.cut`** (`Surface::Cut`) `{shape, tool}`: trims a surface or shell by **another whole object** (no
  sub-elements). A freeform face cut by a cylinder gives a shell with a hole. Cutting solids is `part.boolean` with `operation: "cut"`.

## Sewing and closing into a solid

**`surface.sew`** (`Surface::Sewing`, parametric) `{shapes, tolerance?, degenerate_shape?, cut_free_edges?,
nonmanifold?}` joins 2 or more faces from any objects into a shell. It returns:

- `closed`: true when the result is one shell with no free edges, ready to become a solid;
- `shells` and `free_edges` (`EdgeN` of the result bounding one face only: where the gaps are).

**The tolerance matters.** FreeCAD's default 1e-7 mm leaves even a 0.05 mm gap open; `tolerance: 0.1` closes it.
Pass a tolerance a little above the gaps you expect (0.01 to 0.1 for modelled parts), and when `closed` is false
read `free_edges`, then fix the faces or raise the tolerance.

Then **`part.make_solid`** `{object: "Sewing"}` closes the shell into a solid (a fixed `Part::Feature` named
`Sewing_solid`; call it again after changing the inputs). `part.build` `{kind: "solid", elements}` does the same
from picked faces, and `part.check` tells why a solid is broken. There is no `surface.*` solid tool.

## Curve on a mesh

There is no `surface.*` tool for FreeCAD's Surface_CurveOnMesh: it only runs MeshPart's CurveOnMesh, which is
**`mesh.curve_on_mesh`** `{mesh, coordinates, direction, curve: "spline", tolerance?}` (see the mesh skill). It
projects the path through 2 or more `coordinates` onto the mesh along `direction` and makes a polyline wire, or
with `curve: "spline"` a B-spline that fits it within `tolerance`. Use those curves as boundaries of
`surface.filling` or `surface.geom_fill` to rebuild a scanned shape as surfaces; `mesh.boundary` gives the open
edges of a mesh the same way.

## Pitfalls

- **Edge order:** FreeCAD's filling fails on edges out of order ("Boundary edges must be added in a consecutive
  order"); the tool orders them, and reports `boundary_order`.
- **One closed edge** never fills: split it into arcs.
- **An open chain** of boundary edges makes an invalid face of negative area in FreeCAD; the tool refuses it.
- **G1/G2 at a corner:** tangency to two perpendicular faces that meet at a corner (the sides of a box) cannot be
  met by one surface; FreeCAD gives a face of area 0. The call fails and rolls back: use C0 there, or a support
  that allows one tangent surface.
- **Coons** works only on Bézier curves for 3 or 4 edges; use `stretched` or `curved` for B-splines and lines.
- **Silent clamping:** FreeCAD clamps out-of-range values without a word (extensions to -0.5..10, samples to at
  least 2, blend parameters to 0..1, continuity to 0..21, size to -100..100, the extend tolerance to 0..10). The
  tools refuse them instead: read the error and give a value in range.
- **Symmetric extension:** FreeCAD's own default is symmetric on, where setting one side overwrites the other;
  the tool defaults to off and sets the flag first, so each side means what you passed.
- **Blend ends that coincide** give a null edge; they are refused.
- **Cut** takes exactly two whole objects; an object cut by itself is empty and refused. A box cut by a cylinder
  gives a compound of faces, not a shell.
- **Sewing tolerance:** see above; FreeCAD's default 1e-7 is too tight for real gaps. A whole object given by
  name is sewn face by face (FreeCAD would make a compound of it).
- **Moved Body or App::Part:** elements are read in the object's own coordinates; a surface on faces of a moved
  container lands in the wrong place.

## Worked example

A 10 mm cube made in a PartDesign body; a dome filled over its 4 top edges, raised through a point at z 14;
the dome sewn with the cube's 5 other faces into a closed shell, and the shell closed into a solid:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 10, "height": 10}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 10},
          {"type": "distance", "geo1": 1, "value": 10}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 10}},
      {"command": "part.primitive", "params": {"shape": "point", "x": 5, "y": 5, "z": 14}},
      {"command": "surface.filling", "params": {
        "boundary": [{"object": "Body", "sub": "Edge4"}, {"object": "Body", "sub": "Edge10"},
                     {"object": "Body", "sub": "Edge7"}, {"object": "Body", "sub": "Edge12"}],
        "points": ["Point"]}},
      {"command": "surface.sew", "params": {
        "shapes": [{"object": "Body", "sub": "Face1"}, {"object": "Body", "sub": "Face2"},
                   {"object": "Body", "sub": "Face3"}, {"object": "Body", "sub": "Face4"},
                   {"object": "Body", "sub": "Face5"}, "Filling"],
        "tolerance": 0.01}},
      {"command": "part.make_solid", "params": {"object": "Sewing"}}
    ]
  }
}
```

The cube's top face is `Face6` and its edges are `Edge4`, `Edge7`, `Edge10` and `Edge12` (read from the Body's
topology). They are given out of order: the filling chains them and reports `boundary_order` `[0, 2, 1, 3]`.
The sewing reports `closed` true, `shells` 1 and no `free_edges`, and `Sewing_solid` is a valid solid of about
1139 mm³ (the cube's 1000 plus the dome). In the GUI, hide `Body` and take a `view.screenshot`.
