---
name: mesh
description: "Trigger: triangle meshes (STL-like), tessellating a part for printing or export, checking a mesh for holes, flipped normals, self-intersections or non-manifolds, repairing it, mesh primitives, decimating, smoothing, scaling, mesh booleans, merging and splitting meshes, segmentation, demolding checks (mesh.from_shape, mesh.primitive, mesh.evaluate, mesh.repair, mesh.decimate, mesh.smooth, mesh.transform, mesh.demolding, mesh.boolean, mesh.merge, mesh.split_components, mesh.remove_components, mesh.segment). Teaches the tessellation settings, how to read an evaluation, the repair order, the editing tools and each tool's errors."
---

# Meshes

A mesh (`Mesh::Feature`) is a set of triangles with no feature history: the format of STL, OBJ, 3MF and 3D
printing. Model in Part or PartDesign, then tessellate the result into a mesh at the end. Convert a mesh back into
a Part shape with `part.from_mesh` (the part skill).

## Workflow

1. **Tessellate** a finished solid: `mesh.from_shape {object: "Body"}`. The mesh is a plain copy at the document
   root, in document coordinates (a Body or App::Part placement is applied); it does not follow later edits, so
   mesh again after a change.
2. **Evaluate**: `mesh.evaluate {mesh}`. `ok` true means no defect. Otherwise `problems` lists each defect with
   the `mesh.repair` operation that fixes it, in the order to run them.
3. **Repair** imported or broken meshes: `mesh.repair {mesh, operations: [...]}` with the operations from
   `problems`, in that order. The call is one undo step and returns the evaluation `before` and `after`.
4. **Check again**: `after.ok`, `after.solid` (a closed, consistently oriented mesh) and `after.volume`.

## The tools

### mesh.from_shape (Mesh_FromPartShape, MeshPart_Mesher)

- `method: "standard"` (default), OCC tessellation:
  - `linear_deflection`: the largest distance from the surface to a triangle, in mm (default 0.1);
  - `angular_deflection`: the largest angle between neighbour triangles on a curve, in degrees (default 28.65);
  - `relative: true`: linear_deflection is a fraction of each edge length;
  - `segments: true`: one mesh segment per face.
  Smaller deflections give more triangles and a volume closer to the solid's. Flat faces stay 2 triangles each.
- `method: "mefisto"`, `max_length` (required): no triangle edge is longer than this, even on flat faces
  (evenly sized triangles, e.g. for simulation).
- Errors: an object without a shape, an object that is already a mesh, a shape with no faces (a sketch, a wire),
  a setting of the other method, deflections <= 0 or an angle above 180.

### mesh.primitive (Mesh_BuildRegularSolid)

Parametric mesh solids: `box` (length, width, height; centred on its placement), `cylinder` (radius, length) and
`cone` (radius1, radius2, length), both along x from 0, with `edge_length`, `closed`, `sampling`; `sphere`
(radius), `ellipsoid` (radius1, radius2), `torus` (radius1, radius2), each with `sampling` (points around a
circle, default 50). `position` and `rotation` set the placement. For an accurate solid, model it in Part and use
`mesh.from_shape`.

### mesh.evaluate (Mesh_Evaluation, EvaluateSolid, BoundingBox, EvaluateFacet, CurvatureInfo)

Read-only. It returns counts (`facets`, `points`, `edges`, `components`), `area`, `volume` (solids only), `bbox`,
`solid`, `closed`, `open_edges`, `holes`, `wrong_oriented_facets`, `inward` (closed mesh with all normals
inside), `duplicated_points`, `duplicated_facets`, `degenerated_facets`, `folds`, `non_manifolds`,
`self_intersections` and `corrupted`. A corrupted mesh (indices out of range) gets null for the other checks:
repair it with `fix_indices` first, then evaluate again. `curvature: true` adds min, max and average of the
principal, mean and gaussian curvatures; `facets: [i, ...]` describes facets by index.

### mesh.repair (HarmonizeNormals, FlipNormals, FillupHoles, the evaluation repairs)

`operations` run in the given order, each once:

| Problem | Operation |
|---|---|
| corrupted | `fix_indices` |
| duplicated_points | `remove_duplicated_points` |
| duplicated_facets | `remove_duplicated_facets` |
| non_manifolds | `remove_non_manifolds` (removes the extra facets; may open holes) |
| degenerated_facets | `fix_degenerations` |
| self_intersections | `fix_self_intersections` (removes the crossing facets; may open holes) |
| folds | `remove_folds` |
| very short edges | `remove_needles` with `needle_length` (mm) |
| wrong_oriented_facets | `harmonize_normals` |
| inward | `flip_normals` |
| holes | `fill_holes` with `max_hole_edges` (fills holes with at most that many boundary edges) |

Fill holes last: the removals before it can open new holes. `fill_holes` is the non-interactive form of
Mesh_FillInteractiveHole: pick the size from `open_edges`. `harmonize_normals` makes the normals agree with each
other; when they agree but point inside (`inward`), use `flip_normals`.

Errors: a call where no operation changes anything (it names what `mesh.evaluate` finds), a call that would
remove every facet, an empty or repeated operation list, a missing or misplaced setting.

### Editing in place: mesh.decimate, mesh.smooth, mesh.transform, mesh.remove_components

Each changes the mesh object itself as one undo step, keeps its placement and returns the summary `before` and
`after`.

- `mesh.decimate` (Mesh_Decimating): `target_facets` (below the current count), or `reduction` (fraction of facets
  to remove, 0 to 1) with `tolerance` (largest surface error, mm, default 0.1). Removing nothing is an error: raise
  the tolerance. Flat faces of a box are already minimal.
- `mesh.smooth` (Mesh_Smoothing): `method` `laplace` (default, `lambda`; shrinks the mesh), `taubin` (`lambda`,
  `micro`; keeps the volume better), `plane_fit`, `median_filter`; `iterations` (default 1). Returns
  `max_displacement`.
- `mesh.transform` (Mesh_Scale, Mesh_Transform): changes the geometry in document coordinates, about the document
  origin: `scale` (factor or `[x, y, z]`), then `rotation` `{axis, angle}`, then `position` `[x, y, z]`; or a
  `matrix` (4 rows of 4, last row `[0, 0, 0, 1]`) alone. Inch to mm: `scale: 25.4`. To move the object without
  touching its geometry, set `Placement` with `object.set`.
- `mesh.remove_components` (Mesh_RemoveComponents, the non-interactive Mesh_RemoveCompByHand): removes every
  connected component with at most `max_facets` facets (loose debris after an import). Removing none or all is an
  error that lists the component sizes; `mesh.evaluate` gives `components`.

### New meshes: mesh.boolean, mesh.merge, mesh.split_components, mesh.segment

These add new `Mesh::Feature` objects in document coordinates and keep the inputs.

- `mesh.boolean` (Mesh_Union, Mesh_Difference, Mesh_Intersection): `operation` union, difference (base minus
  tool) or intersection of the meshes `base` and `tool`. It uses FreeCAD's own mesh set operations (the GUI
  commands need OpenSCAD). Both meshes should be closed solids (`mesh.evaluate`); an empty result is an error.
  For Part shapes, prefer `part.boolean` on the shapes and tessellate the result.
- `mesh.merge` (Mesh_Merge): `meshes`, two or more, into one mesh; each input stays a separate component.
- `mesh.split_components` (Mesh_SplitComponents): one new mesh per connected component.
- `mesh.segment` (Mesh_Segmentation, Mesh_SegmentationBestFit): new meshes in a group, one per region.
  - `method: "planar"`: flat regions (a box gives 6); `deviation` (mm, default 0.01).
  - `method: "best_fit"`, `surface` plane, cylinder or sphere: regions that fit that surface within `deviation`.
  - `method: "curvature"`, `surface` with `radius` (cylinder, sphere): regions with that curvature; `deviation`
    is the curvature tolerance (default 0.1).
  - `min_facets` drops small segments. No match is an error.

### mesh.demolding (Mesh_Demolding)

Read-only. For a pull `direction` (default `[0, 0, 1]`) and a least `draft_angle` (degrees, default 3), each facet
is `draws` (leaves the mold), `low_draft` (nearly parallel to the pull, it drags) or `undercut` (faces against the
pull: the other mold half or a slide). Gives facets and area per class. Try several directions and pick the one
with the least `low_draft` and `undercut` area. The GUI command only shows this while rotating the mesh.

## Interactive commands and their equivalents

Pick-on-screen commands are not tools: Mesh_Pipette, Mesh_AddFacet, Mesh_CursorFillInteractive, Mesh_Tree and the
clicking of Mesh_RemoveCompByHand. Their non-interactive equivalents are `mesh.repair` `fill_holes`
(Mesh_FillInteractiveHole), `mesh.remove_components` (Mesh_RemoveCompByHand), `mesh.evaluate` `facets`
(Mesh_EvaluateFacet) and `mesh.demolding` with a `direction` (the Mesh_Demolding rotation).

Not covered yet: trim by plane, cross sections, polygon cuts, MeshPart section, projection and curve on mesh,
Gmsh remeshing and unwrapping. For sections of a solid, use `part.cross_sections` on the shape.

## Pitfalls (FreeCAD 26.3)

- The mesh is not linked to its shape: re-run `mesh.from_shape` after editing the model, and delete the old mesh.
- A repair can make a closed mesh open (`remove_non_manifolds`, `fix_self_intersections`): evaluate after it
  and fill the holes it left.
- Editing a `mesh.primitive` solid's size rebuilds it and drops any repair or edit made to it.
- Mesh booleans fail or give open results on coplanar or touching faces and on open meshes: offset the tool
  slightly, check both with `mesh.evaluate`, and evaluate the result.
- `mesh.transform` scales about the document origin, so a mesh away from the origin also moves.

## Worked example

Tessellate a padded plate finely and check that it is a closed solid with no problems.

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
      {"command": "mesh.from_shape", "params": {"object": "Body", "linear_deflection": 0.05,
                                                "angular_deflection": 15}},
      {"command": "mesh.evaluate", "params": {"mesh": "Mesh"}}
    ]
  }
}
```
