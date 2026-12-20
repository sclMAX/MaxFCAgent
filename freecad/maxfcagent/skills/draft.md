---
name: draft
description: "Trigger: 2D drafting with the Draft workbench: lines, wires, arcs, circles, ellipses, rectangles, polygons, B-splines, Bézier curves, points, 2D fillets, texts, labels, dimensions, ShapeStrings, hatches, facebinders, moving, rotating, scaling, mirroring, offsetting, joining, splitting, stretching, trimming or extending, upgrade/downgrade, Draft to sketch, Draft arrays, a working plane, layers, groups, styles, annotation scales or an SVG export (draft.line, draft.wire, draft.arc, draft.arc_3_points, draft.circle, draft.ellipse, draft.rectangle, draft.polygon, draft.bspline, draft.bezier, draft.point, draft.fillet, draft.text, draft.label, draft.linear_dimension, draft.radial_dimension, draft.angular_dimension, draft.flip_dimension, draft.shape_string, draft.fonts, draft.hatch, draft.facebinder, draft.move, draft.rotate, draft.scale, draft.mirror, draft.offset, draft.join, draft.split, draft.clone, draft.copy, draft.extrude, draft.heal, draft.move_subelements, draft.upgrade, draft.downgrade, draft.draftify, draft.wire_to_bspline, draft.to_sketch, draft.shape2dview, draft.trim_extend, draft.ortho_array, draft.polar_array, draft.circular_array, draft.path_array, draft.twisted_path_array, draft.point_array, draft.edit_array, draft.layer, draft.layer_add, draft.layers, draft.group, draft.group_add, draft.working_plane, draft.plane_proxy, draft.layer_style, draft.style, draft.annotation_scale, draft.export_svg). Teaches coordinates and the working plane, each tool group, the GUI-only styles, the SVG export and the pitfalls."
---

# Draft

The `draft.*` tools drive FreeCAD 26.3's Draft workbench without its interactive commands: every 2D object,
annotation, modification and array is one call with explicit coordinates. Every mutating call is one undo step.
Results report the **real type and name** of each object (`type` is the FreeCAD TypeId, `draft_type` Draft's own
kind), and shaped results their `shape` (`null`, `valid`, `bbox`).

Draft objects are 2D geometry at the document root: profiles, plans, annotations, layouts. A solid part with a
feature history is PartDesign; CSG of solids is Part.

## Coordinates and the working plane

There is **no persistent working plane** (the GUI's one is never read or changed). Each creation tool takes its
points in the plane given by:

- `placement` `{position, axis, angle}`: the plane's origin and rotation, as `describe` reports placements; or
- `plane` `{object, sub: "FaceN"}`: a planar face; the origin is the face's **centre of mass**, z its normal; or
- neither: the global XY plane.

Not both. `draft.working_plane` computes a plane **without changing anything**, from a face (`plane`), 3 points
(the first is the origin, the second on +x), a `point` with a `normal`, or a `view` (`top`, `front`, `side`),
moved `offset` mm along its normal. It returns `placement`, `normal`, `u` and `v`: pass that `placement` to the
other tools to draw in that plane. `draft.plane_proxy` stores a plane in the document as a WorkingPlaneProxy.

Exceptions: `draft.fillet`, `draft.radial_dimension` (`dim_line`), the modifications and the array `center`s are
**global** coordinates.

## Workflow

1. **Look first.** `document.inspect` for names. Draft names objects after their kind: `Line`, `Wire`,
   `Rectangle`, `Circle`, `Text`, `Dimension`, `Array`, `Layer`...; use the `name` each result returns.
2. **Pick the plane** (above). For faces of a part, read `shape.topology` and pick the face by geometry.
3. **Draw** the 2D objects, then **annotate**, **modify**, **convert** and **array** them (below).
4. **Organise** them in layers or groups; style them in the GUI.
5. **Check** `verification` (`recompute` "ok", no `invalid_objects`) and `valid` in each result's `shape`. Put the
   steps in one `batch` for one undo step.

## 2D objects

| Tool | Takes |
|---|---|
| `draft.line` | `start`, `end` |
| `draft.wire` | `points` (>= 2; >= 3 `closed`), `closed`, `fill` (a face in a closed wire) |
| `draft.arc` | `center`, `radius`, `start_angle`, `end_angle` (degrees, counter-clockwise from the plane's x) |
| `draft.arc_3_points` | exactly 3 `points`: start, a point on the arc, end; **not collinear** |
| `draft.circle` | `center`, `radius` |
| `draft.ellipse` | `center`, `major_radius` along the plane's x, `minor_radius` along y; **minor <= major** |
| `draft.rectangle` | `corner`, `length` along x, `height` along y |
| `draft.polygon` | `center`, `sides` (>= 3), `radius`, `inscribed` (default true: corners on the circle) |
| `draft.bspline` | `points` it interpolates, `closed` |
| `draft.bezier` | control `points`, `closed`, `degree` (3 makes a cubic Bézier of joined segments) |
| `draft.point` | `point` |
| `draft.fillet` | 2 `edges` that share an end (a line/wire name or `{object, sub}`), `radius`, `chamfer`; global; the sources stay |

An ellipse with its long axis along y: turn the plane (`placement` with `angle: 90`), the tool refuses
`minor_radius > major_radius`.

## Annotations

- `draft.text` `{text: [lines], position, height}`: `height` is the **font size, a view property applied only
  with the GUI**; headless the text is made with the preference size.
- `draft.label` `{position, target?, target_point?, label_type?, text?}`: a leader to `target_point` (default the
  target's centre). `label_type` other than `Custom` shows a property of the target (an object or its `FaceN`,
  `EdgeN`, `VertexN`), such as `Length` or `Area`; the result `text` is what it shows.
- `draft.linear_dimension` `{start, end}` or `{edge: {object, sub}}` (it then follows the object), `dim_line` a
  point the dimension line passes through. The result gives `distance` in mm.
- `draft.radial_dimension` `{edge, mode: radius|diameter, dim_line?}` of a circle or arc edge.
- `draft.angular_dimension` `{center, start_angle, end_angle, radius}`: the result gives `angle`, computed by the
  tool (headless Draft leaves its `Angle` 0; the GUI shows the same value).
- `draft.flip_dimension` `{dimension}`: reverses its normal, so the text reads from the other side.
- `draft.shape_string` `{string, font, size, tracking?, position}`: the outline of text in a font file;
  `draft.fonts` lists the fonts bundled with FreeCAD (name and absolute path). Use one of those paths.
- `draft.hatch` `{objects, pattern, file?, scale?, rotation?}` on planar faces; `file` defaults to FreeCAD's
  `FCPAT.pat` (Diamond, Diagonal4, Square, Horizontal5...). An unknown pattern is refused and the error lists the
  file's patterns.
- `draft.facebinder` `{objects: [{object, sub: FaceN}]}`: a shape of faces that follows them.

Texts, labels and dimensions have no shape: their results carry the measured value instead of `shape`.

## Modifications

All global coordinates. Each result lists `created`, `changed` (edited in place) and `removed` objects with their
real types: read them, because Draft often makes other types or deletes inputs.

- `draft.move` `{objects, vector}`, `draft.rotate` `{objects, angle, center?, axis?}`, `draft.scale`
  `{objects, factors, center?}`: in place by default; `copy: true` leaves the objects and changes copies.
  `draft.scale` with `clone: true` makes scaled clones that follow their sources.
- `draft.mirror` `{objects, points: [p1, p2]}` mirrors across the plane through the 2 points, perpendicular to the
  call's plane (`placement`/`plane`, default XY), or `{objects, across: {object, sub: FaceN}}`. It makes new
  `Part::Mirroring` objects; the sources stay.
- `draft.offset` `{object, distance, copy?, bind?}`: **signed distance**: positive is to the left of the first edge
  looking down the object's z (inside a counter-clockwise shape) and grows a circle. In place unless `copy`
  (a Part, PartDesign or Sketcher object is always offset as a copy). `bind` joins an open wire and its offset into
  a face. B-splines and Bézier curves are refused.
- `draft.join` `{objects}` (>= 2 Draft lines or wires sharing ends): merged into the first, the others removed.
- `draft.split` `{object, edge, point?}` (`edge` 1 for Edge1): an open wire splits at `point` on that edge into
  two wires; a closed one opens by taking that edge out as a new line.
- `draft.clone` (follows its sources), `draft.copy` (independent), `draft.extrude` `{object, vector, solid?}`
  (a `Part::Extrusion`), `draft.heal` (remakes damaged old Draft objects).
- **Stretch** is `draft.move_subelements` `{elements: [{object, sub: VertexN|EdgeN}], vector}`: the given vertices
  and edges of Draft lines and wires move, the other points stay.

## Conversions, trim and extend

- `draft.upgrade` / `draft.downgrade` `{objects, delete?, force?}`: one step up (edges to a wire, a closed wire to a
  face, faces to a shell or solid, objects to a compound) or down (face to wire, wire to edges, ...); `force` picks
  the step. `draft.draftify` turns Part features and sketches into Draft wires, circles and arcs. All three report
  `created`, `changed` (an open Draft wire upgraded in place gets `Closed`) and `removed`; "nothing to do" is an
  error.
- `draft.wire_to_bspline` makes a B-spline from a Draft wire, or a wire from a B-spline; the source stays.
- `draft.to_sketch` `{objects, autoconstraints?}` makes a Sketcher sketch of coplanar objects (the reverse is
  `draft.draftify`). Its sketch is not fully constrained: constrain it with the sketcher tools before padding.
- `draft.shape2dview` `{object, projection?, faces?}`: a 2D projection of a solid on global XY.
- `draft.trim_extend` `{object, end: start|end, ...}` moves **one end** of an open Draft line or wire by `length`
  mm along its end edge (negative trims, across corners), of a Draft arc by `angle` degrees (negative trims), or of
  either **`to`** a target (an object name, all its edges, or `{object, sub: EdgeN}`): the end goes to the nearest
  crossing of its extended line or circle with the target. Exactly one of `length`, `angle`, `to`. It returns the
  new `end` point, global mm.

## Arrays

`draft.ortho_array` (`number_x/y/z`, `interval_x/y/z`; without `number_z` a 2D array), `draft.polar_array`
(`number` >= 2, `angle`, `center`, `axis`), `draft.circular_array` (`radial_distance`, `tangential_distance`,
`number` of rings, `symmetry`), `draft.path_array` (`path`, `count`, `edges`, `align`, ...),
`draft.twisted_path_array` (`path`, `count`, `rot_factor`) and `draft.point_array` (a copy at every vertex of a
`points` object). `draft.edit_array` changes the counts and intervals of an existing one.

- `use_link` (default true, as Draft) makes the copies `App::Link` elements: lighter, not fused. `false` copies the
  shape (needed to fuse the copies into one solid).
- Polar spacing is `angle/number` at 360° and `angle/(number - 1)` otherwise.
- The result gives `count`, `solids` and `link`.
- **Which array:** a Draft array for 2D layouts and repeated Draft or Part objects; `part.link_array` for a
  `Part::LinkArray` of a whole part; inside a PartDesign Body, `partdesign.linear_pattern` /
  `partdesign.polar_pattern` (features stay in the body's history).

## Layers and groups

- `draft.layer` `{label?, objects?}` creates a layer (in the document's LayerContainer); `draft.layer_add` moves
  objects into a layer (an object leaves its other layer); `draft.layers` lists them with their members. A layer
  cannot hold layers.
- `draft.group` `{label?, objects?}` makes an `App::DocumentObjectGroup`; `draft.group_add` moves objects into one.

## Styles and annotation scale (GUI only)

`draft.layer_style` (line and shape colour, line width, draw style, transparency; the layer passes them to its
members), `draft.style` (the same plus `text_color`, `font_size`, `font_name`; each object gets the properties its
view provider has) and `draft.annotation_scale` (`ScaleMultiplier` of texts, labels and dimensions) set **view
properties**. Colours are `[r, g, b]` from 0 to 1.

**Without the FreeCAD GUI each call is refused with `gui_required`** after its params are checked, and nothing
changes; say so to the user instead of retrying. In the GUI each call is one undo step like any other. No tool
writes user preferences.

## SVG export

`draft.export_svg` `{objects, path, direction?, fill?, linewidth?, scale?, font_size?, overwrite?}` writes Draft's
SVG projected along `direction` (default `[0, 0, 1]`, the top view). `fill` is `shape color` (default), `none` or
`#rrggbb`. Safe-write rules: an absolute path ending in `.svg`, in an existing directory, no symbolic link; an
existing file is replaced only with `overwrite: true`; the file is written to a hidden temp file and moved into
place, so a failed export leaves no file. It returns `bytes` and `size_mm`.

**DXF goes through `model.export`** (import-export skill), not a Draft tool.

## Pitfalls

- **Recompute before chaining** is done by the tools: an object made earlier in the same batch has no shape until
  recomputed, and Draft then fails ("null shape", `[]`, `None`). Use the tools, not raw Draft calls.
- **Undo of an in-place move or rotate of a Draft wire** displaces it in 26.3; the tools record the points first,
  so `document.undo` restores it. Keep using the tools for in-place moves.
- **Ellipse:** Draft silently swaps the axes when minor > major; the tool refuses it. Turn the plane instead.
- **3-point arcs:** collinear points make no arc; the tool refuses them.
- **Bad counts:** Draft accepts bad counts silently (a polar array with `number: 1`); the array tools check them
  and refuse them. A path with no edges is refused too.
- **`plane` origin is the face's centre of mass**, not a corner: a `corner: [0, 0, 0]` on a 100 x 60 top face
  sits at its centre. Read `draft.working_plane` to see the axes.
- **Texts headless:** `height` does nothing and `draft.export_svg` refuses texts and dimensions (Draft's SVG of
  them is empty without the GUI). Export them from the GUI.
- **Fill headless:** Draft's SVG of an object fills faces grey whatever `fill` says; the tool exports the bare
  shape instead, so `fill` is honoured in both modes.
- **The base of an array is hidden only in the GUI**; headless it stays visible.
- **Results that remove objects:** join, heal, upgrade/downgrade with `delete`, and offset with `bind` and no `copy`
  remove their sources; their names are in `removed`. Use the `created` names afterwards.

## Worked example

A 100 x 60 x 8 plate; on its top face a 6 x 6 square, repeated 6 times round the face's centre in a polar array,
a dimension of the plate's front edge, and both in a layer:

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
      {"command": "draft.working_plane", "params": {"plane": {"object": "Body", "sub": "Face6"}}},
      {"command": "draft.rectangle", "params": {"plane": {"object": "Body", "sub": "Face6"},
                                                "corner": [15, -3, 0], "length": 6, "height": 6}},
      {"command": "draft.polar_array", "params": {"object": "Rectangle", "number": 6, "center": [50, 30, 8]}},
      {"command": "draft.linear_dimension", "params": {"start": [0, 0, 8], "end": [100, 0, 8],
                                                       "dim_line": [0, -10, 8]}},
      {"command": "draft.layer", "params": {"label": "Marks", "objects": ["Array", "Dimension"]}},
      {"command": "draft.layers", "params": {}}
    ]
  }
}
```

`draft.working_plane` reports the face's plane (origin at its centre `[50, 30, 8]`), so the square's corner sits at
`[65, 27, 8]`. The array reports `count` 6 and `link` true, the dimension `distance` 100. In the GUI, add
`draft.layer_style` on `Layer` (e.g. `line_color` `[1, 0, 0]`) and `view.screenshot`; export the plan with
`draft.export_svg`.
