---
name: sketcher
description: "Trigger: drawing, changing, constraining or fixing a sketch (sketch.create, sketch.edit, sketch.diagnose, sketch.bspline, sketch.merge). Teaches sketch shapes and constraints to DoF 0, editing by constraint name, the Sketcher tools, reading a sketch's diagnosis, B-spline editing and the sketch failures."
---

# Sketcher workflow

Draw fully constrained sketches for PartDesign features: `sketch.create` draws, `sketch.edit` changes an existing
sketch, `sketch.diagnose` reads what is wrong, `sketch.bspline` edits B-splines. The partdesign skill turns the
sketches into solids.

## Workflow

1. **Draw.** `sketch.create` on a body plane (`XY`, `XZ`, `YZ`, optionally with `offset`) or on a planar face
   `{object, sub}` (a datum plane is `{object: "Plane", sub: "Face1"}`). The result's `geometry_map` and
   `constraint_map` name each sketch index after the request item it came from.
2. **Constrain to DoF 0.** Add constraints until the result's `verification.sketches[].dof` is 0 and
   `conflicting`/`redundant` are empty. Cheap ways to reach 0:
   - rectangle: `lock` its first corner (`geo1` 0, `pos1` start) and a `distance` on the bottom (geo 0) and right
     (geo 1) sides;
   - circle: `lock` its center or place it with `coincident`/`point_on_object`/`distance_x`/`distance_y`, then
     `diameter` or `radius`;
   - geo -1 is the X axis, -2 the Y axis, and geo -1 pos start is the origin.
3. **Change, do not redraw.** To fix or extend a sketch that features already use, call `sketch.edit` on it: the
   features keep their sketch, and the change is one undo step.
4. **Diagnose before fixing.** When a sketch is not at DoF 0, has conflicts, or a pad says the wire is not closed,
   call `sketch.diagnose` first and act on what it lists (see below), instead of guessing.
5. **B-splines.** Draw them with `sketch.create` (`bspline`), and change their degree, knots and weights with
   `sketch.bspline`.

**Main dimensions go to a `Params` VarSet by default** (the partdesign skill, and the VarSet skill: `varset.*`,
`expression.set`).
To drive an outline size from Params, name its dimension (`sketch.edit` `rename_constraint {constraint, name}`)
and bind it: `expression.set {bindings: [{object: "Sketch", property: "Constraints.width", expression:
"<<Params>>.Width"}]}`. Only a named, driving dimension (distance, distance_x/y, radius, diameter, angle) can be
bound; an index (`Constraints[3]`), a reference dimension or a constraint without a value is refused, and so is a
value the sketch cannot solve. `expression.clear` leaves the dimension at its last value.

## Which tool for which shape

| Shape | Geometry or tool |
|---|---|
| Hex nut, bolt head, polygon boss | `sketch.create` `regular_polygon`, then pad |
| Keyway, adjustment slot | `slot` (straight) or `arc_slot` (curved), then pocket |
| Plate or cover with round corners | `rectangle` with `rounded` (and `center`) |
| Frame, rim, window outline | `rectangle` with `frame` |
| Tilted rectangle or parallelogram | `rectangle_3points`, or `rectangle_3points_center` from its center |
| Outline of straight segments and arcs | `polyline` with `closed` (and `segments` for arcs) |
| Arc, circle or ellipse through 3 known points | `arc_3points`, `circle_3points`, `ellipse_3points` |
| Hyperbolic or parabolic curve (reflector, horn) | `hyperbola_arc`, `parabola_arc` |
| Smooth curve, organic profile or path | `bspline` (`through` or `poles`), then `sketch.bspline` |
| Round or bevel one sketch corner | `sketch.edit` `fillet`, `chamfer` |
| Wall outline at a constant distance | `sketch.edit` `offset` |
| Mirror, copy, move or grid of sketch geometry | `sketch.edit` `symmetric`, `copy`, `move`, `array` |
| Turn sketch geometry, or a ring of copies of it | `sketch.edit` `rotate` (with `copies`) |
| Resize part of a sketch about a point | `sketch.edit` `scale` |
| Combine several sketches into one | `sketch.merge` |
| Use an edge of the solid in the sketch | `sketch.edit` `external` |

## Sketches outside a body

For a non-solid use such as a path for frame profiles, `sketch.create` with `"standalone": true` and `plane`
(`XY`, `XZ`, `YZ`, optionally with `offset`) makes a sketch at document level, outside any body, with the same axes
as a body plane (an `XZ` sketch's normal is -Y). Geometry, constraints and `verification` work as in a body sketch.
It takes no `body` or `face`.

## Sketch shapes

Besides `line`, `circle`, `arc` and `rectangle`, `sketch.create` draws what the Sketcher's GUI tools draw. A shape
becomes several geometries; the result's `geometry_map` names each sketch index (`geometry[0].sides[1]`,
`geometry[0].circumcircle`), so constrain its parts by those indices. Each shape comes with its helper constraints
and leaves the DoF of its own position and sizes.

- `regular_polygon {center, sides, radius or corner, angle}`: `sides[k]` (indices 0..n-1), then the construction
  `circumcircle`. The first corner is at `angle` (default 0, on +X). A hexagon (DoF 4): `coincident` circumcircle
  center to the origin, `horizontal` on side 1, and `distance_y` between the starts of sides 4 and 1 = the width
  across flats (M10 nut: 16).
- `slot {start, end, radius}` (DoF 5): `start_arc`, `end_arc`, `left`, `right`. `lock` the start_arc center,
  `horizontal` on `left` (geo 2), `distance_x` between the two arc centers, `radius` on geo 0. `arc_slot {center,
  radius, start_angle, end_angle, width, flat}`: `outer`, `start_cap`, `end_cap`, `inner` (`start_side`/`end_side`
  with `flat`); width < 2 radius.
- `rectangle` with `rounded` (corner radius, less than half the shorter side) gives lines 0-3, arcs
  `<corner>_arc` 4-7 and construction points; with `center` also a `center` point. Centred and rounded (DoF 5):
  `coincident` center (geo 9) to the origin, `distance_x` and `distance_y` from it to `top_right_point` (geo 8) =
  half width and half height, `radius` on geo 4. `frame` adds `frame_bottom`.. at that offset (> 0 outside, < 0
  inside): padding it gives a frame, the area between the two outlines.
- `rectangle_3points {points}`: the first side from corner 1 to 2, the third point sets the other side (a
  parallelogram if the angle is not 90). `rectangle_3points_center {points: [center, corner, next corner]}`: the
  other two corners are mirrored through the center, and a construction `center` point holds them symmetric; it
  takes `rounded` and `frame` too.
- `polyline {points, closed, segments}`: `segments[k]` joined end to start; `closed` adds the last segment. An
  open polyline is a path, not a profile: a pad of it fails. `segments` gives one kind per segment (default all
  `line`): `tangent_arc` leaves the end of the segment before it in the same direction (a tangent constraint),
  `left_arc` and `right_arc` leave it at 90 degrees to that side (a perpendicular constraint); each arc ends on
  the next point. A first arc starts along +X (`left_arc`: +Y), unconstrained. A slot-like outline:
  `{points: [[0, 0], [20, 0], [20, 20], [0, 20]], closed: true, segments: [line, tangent_arc, line, line]}`. An
  end point on the line of the arc's start direction is refused; use `line` there.
- `ellipse_3points {points: [axis end, axis end, rim point]}`: the rim point must lie between the axis ends,
  measured along them; that axis becomes the major or the minor one, and equal radii give a circle.
- `arc_3points {points: [start, through, end]}` and `circle_3points`; `hyperbola_arc` and `parabola_arc` as in the
  `sketch.create` doc (angles inside the asymptotes for a hyperbola; polar about the focus for a parabola).

## Smooth curves and construction geometry

- **Smooth curves.** A `bspline` with `through` passes through the points; with `poles` it only approaches them,
  except the first and last, and the first two poles set the start direction. `periodic: true` closes it smoothly
  into one closed profile. Close an open B-spline with lines joined to its ends by `coincident`. `fix` (geo1 only)
  holds a whole B-spline or ellipse at DoF 0. `ellipse_arc` start and end angles are polar: the directions of
  its end points from the center, counter-clockwise from the major axis. List the points in order around the
  outline: out of order, the curve crosses itself.
- **Construction geometry.** `construction: true` makes a helper (centre line, guide circle, point) that constraints
  use and the profile leaves out.

## Changing a sketch: sketch.edit

`sketch.edit {sketch, operations}` applies the operations in order, in one transaction. If one fails, or the sketch
then has conflicting, redundant or malformed constraints, nothing changes, and the error names each such
constraint with the operation (or the existing constraint) it came from. Indexes refer to the sketch as the earlier
operations left it, so geometry added by one operation can be constrained by the next.

- **Name the dimensions you will change.** `rename_constraint {constraint, name}` gives a constraint a name; later
  operations and calls take the name as `constraint`, which survives the renumbering that deleting geometry or
  constraints causes. A rectangle's 8 helper constraints come first, so after `lock` (2 constraints) and two
  `distance`s, the width is constraint 10 and the height 11 (see `constraint_map`).
- **Values.** `set_value {constraint, value}` changes a driving dimension (mm, degrees for angles, n2/n1 for
  snell). `set_driving {constraint, driving: false}` turns a dimension into a reference that only measures and
  frees its degree of freedom: use it instead of deleting a dimension the solver reports as redundant when you
  still want to see the size.
- **Add and delete.** `add_geometry` and `add_constraints` take items as in `sketch.create`, `angle` (degrees) and
  `snell` (n2/n1) included; `sketch.create` takes them too. `delete_geometry` renumbers the later geometry down and removes (and reports) the
  constraints on it; `delete_constraints` takes indexes. `set_construction` moves geometry in or out of
  the profile. `reattach {plane | face, offset}` moves the sketch to another plane or face of its body.
- **The Sketcher tools.** `trim`, `split`, `extend` (a line or arc, by `length` or `to` a point), `fillet` and
  `chamfer` at a corner (`vertex {geometry, pos}`), `offset` (closed shapes grow outward for `distance` > 0),
  `symmetric` (about a line, a point, an axis or the origin), `copy`, `move`, `array` (`cols` x `rows`, at most
  1000 geometries), `external` (an edge, vertex or face of another object: external geometry is -3, -4, ... in
  constraints), `carbon_copy` (another sketch's geometry and constraints) and `join` (two curves into one
  B-spline). Each reports `geometry` (new indexes), `removed_geometry` (indexes before) and `renumbered`
  [[before, after]]: re-read them before using an index again.
- **Rotate and scale.** `rotate {geometry, center, angle, copies}` turns geometry counter-clockwise (degrees, not
  a multiple of 360) about `center` ([x, y] or `{geometry, pos}`). Without `copies` (0) it turns the geometry
  itself; with `copies` n it adds n copies, copy i turned by angle x i / n, so angle 270 with copies 3 is a
  4-fold ring with the original. Turned geometry, in place or copied, keeps the constraints within the geometry
  except horizontal, vertical and `distance_x`/`distance_y`, which are dropped; copies x selected geometry is at
  most 1000. `scale {geometry, center, factor}` (factor > 0)
  scales in place: lengths and radii are multiplied by the factor, and constraints to the axes, external or
  other geometry are dropped, so constrain the scaled geometry again. Both take shown B-spline poles and
  ellipse axes along. An empty `geometry` list is refused.
- **Fillets and chamfers drop dimensions.** A trimming fillet or chamfer removes the corner's coincident constraint
  and the length dimensions (`distance` on one line) of the two lines it trims, and the result does not list them.
  Fillet corners whose lines carry no dimension, or dimension again with `distance_x`/`distance_y` between points;
  then add a `radius` on the new arc. The solver state in the result (`dof`) tells you what is left.

## Merging sketches: sketch.merge

`sketch.merge {sketches: [2 or more]}` makes a new sketch with the geometry of each sketch in order, then their
constraints; the given sketches stay as they are. It goes into the body when all the sketches are in one body,
and takes the first sketch's placement. The sketches must lie on the first one's plane with the same axes (a
parallel plane is allowed, its geometry is moved onto the first plane); otherwise the merge is refused, because
each sketch's own coordinates are copied. Read `geometry_map` and `constraint_map` for the new indexes, and
`skipped_constraints` for constraints on external geometry from another body, which are left out. A merge whose
constraints conflict or are redundant is rejected.

## Diagnosing a sketch: sketch.diagnose

`sketch.diagnose {sketch}` is read-only: it changes nothing and is safe on any sketch, also one the user drew in
the GUI. Read it before fixing a sketch, then act on each field:

- `dof` and `fully_constrained`; `under_constrained` lists the geometry that can still move: add dimensions or
  placements on those indexes until `dof` is 0.
- `conflicting`: constraints that cannot all hold. Remove one of them (`delete_constraints`) or change its value
  (`set_value`). Each entry has `index`, `name`, `type` and its `geometry` [{geo, pos}], so you can tell which
  dimension fights which.
- `redundant` and `partially_redundant`: constraints implied by others. Delete them, or make a dimension a
  reference with `set_driving false`.
- `malformed`: constraints whose references are invalid; delete them.
- `open_vertices`: [x, y] of curve ends that do not meet exactly one other curve; the profile is open there.
  `missing_coincidences` lists ends that touch but have no `coincident`: add exactly that constraint (`geo1`,
  `pos1`, `geo2`, `pos2` from the entry). An open vertex with no partner is a gap: move the end with a
  `coincident` to the right point, or `extend`/`trim` the curve.
- `degenerate`: curves of zero length; delete them.
- `wires` and `closed_profile`: pad, pocket and revolution need `closed_profile: true`.
- `needs_recompute: true` means the sketch changed since its last recompute, so `open_vertices` and `wires` are
  out of date; `dof` and the constraint lists are current.

## B-splines: sketch.bspline

`sketch.bspline {sketch, geometry, operations}` changes one B-spline (its index from `geometry_map`), in one
transaction, and returns `bspline` {degree, pole_count, poles, knots, multiplicities, weights, periodic}.

- **Degree.** `degree {to}`, `increase_degree` and `decrease_degree`. Raising keeps the curve exactly and adds
  poles. Lowering approximates it, and FreeCAD deletes the curve and adds it last, dropping its
  constraints: read the returned `geometry` and constrain it again.
- **Knots.** `insert_knot {parameter or at [x, y], multiplicity}` adds poles and keeps the shape (more control
  where you need it). `knot_multiplicity {knot, delta or multiplicity}` on an inner knot: raising keeps the curve,
  lowering or 0 (removes the knot) approximates it. A knot of multiplicity equal to the degree lets the curve make a corner there.
- **Weights.** `weight {pole, weight}` (> 0): a larger weight pulls the curve toward that pole.
- **GUI editing.** `show_poles` adds the pole circles and knot points with their internal alignment, so the user
  can drag and constrain them in the GUI; `hide_poles` removes those not otherwise constrained. While the poles
  are shown, `weight` becomes a Weight constraint, and the solver may move free poles: constrain them first.
- **Convert.** `convert {geometry: indexes}` turns lines, arcs, circles, ellipses and conics into exact B-splines in
  place, to edit them as curves; only their coincident constraints stay. A pad of them may report a volume up to
  0.2% off, while the profile is unchanged.
- Each operation that changes the shape reports `deviation` (mm); one that should keep the shape and moves it more
  than 1e-6 mm is rolled back.

## Common failures and fixes

- Sketch `params.geometry[0].rounded: must be less than 25, or the shorter sides vanish`.
- Sketch `params.geometry[0].width: must be less than 10 (twice radius), or the inner side vanishes` (arc_slot).
- Sketch `params.geometry[0].frame: leaves no opening inside the rectangle; use a thinner frame`.
- Sketch `params.geometry[0].start_angle: must be between -26.5651 and 26.5651 degrees from the major axis, inside
  the asymptotes of this hyperbola; for the other branch add 180 to angle`.
- Pad of an open polyline `gives no valid solid: Wire is not closed.`: set `closed: true`.
- sketch.edit `after the operations the sketch has conflicting constraints ...; nothing was changed`: the message
  names each constraint and where it came from; delete or change one of them, or make a dimension a reference with
  `set_driving false`.
- A sketch at DoF > 0 after a `fillet` or `chamfer`: the trimmed lines lost their dimensions (see above).
- Lowering a B-spline's degree moved its index: use the `geometry` the result returns.

## Pitfalls (FreeCAD 26.3)

- Sketches on `XZ` have normal -Y: sketch x is the body's X, sketch y the body's Z.
- Constraint indices in `verification` are 0-based into the sketch's constraints (the solver counts from 1).
- An arc needs different start and end angles less than 360 degrees apart; use a circle for a full turn.

## Worked examples

Each block is a `batch` call on a new, empty document.

A 100 x 60 plate sketch changed in place: the height dimension is named and set to 50, the top-left corner is
filleted with radius 10 and the new arc dimensioned, back to DoF 0 (pad volume 100 x 50 x 8 - (100 - 25 pi) x 8 =
39828.32):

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
      {"command": "sketch.edit", "params": {"sketch": "Sketch", "operations": [
        {"op": "rename_constraint", "constraint": 11, "name": "height"},
        {"op": "set_value", "constraint": "height", "value": 50},
        {"op": "fillet", "vertex": {"geometry": 2, "pos": "end"}, "radius": 10},
        {"op": "add_constraints", "constraints": [{"type": "radius", "geo1": 4, "value": 10}]}
      ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 8}}
    ]
  }
}
```

A sketch missing its height: `sketch.diagnose` reports `dof` 1 and `under_constrained` [1, 2, 3] (the right, top
and left sides can move), so one `distance` on the right side fixes it (pad volume 48000):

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
          {"type": "distance", "geo1": 0, "value": 100}
        ]}},
      {"command": "sketch.diagnose", "params": {"sketch": "Sketch"}},
      {"command": "sketch.edit", "params": {"sketch": "Sketch", "operations": [
        {"op": "add_constraints", "constraints": [{"type": "distance", "geo1": 1, "value": 60}]}
      ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 8}}
    ]
  }
}
```
