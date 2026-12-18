# Wave 1: PartDesign + Sketcher, exhaustive

Wave 1 of `odd/tasks/workbench-coverage.md` covers every PartDesign and Sketcher feature of FreeCAD 26.3 with MaxFCAgent tools. It starts with what organic shapes need: revolution, groove, loft, pipe (sweep) and B-spline curves. Branch `feat/wave1-partdesign-sketcher` starts from `main` at `89b5c45`; each slice of about 400 lines is its own commit and PR.

## Specs

S1. **Verbatim, from the chat agent (2026-12-16):** "Te soy 100% honesto con lo técnico: con las herramientas que tengo expuestas en maxfcagent hoy (solo pad, pocket, fillet, chamfer y sketches de líneas/arcos/círculos — sin Revolution, AdditiveLoft, AdditivePipe/Sweep, ni B-Splines/superficies), no se puede modelar una forma realmente orgánica ni realista (curvatura natural, asimetrías suaves, transición anatómica continua)." The user's reply, verbatim: "anotalo para encararlo mañana".

S2. **Verbatim user decisions (`workbench-coverage.md` S3):**
- The scope is "Exhaustivo": every PartDesign and Sketcher command of 26.3 is covered before wave 2.
- Wave 1 started with "vamos con eso", in reply to "Lo que sigue es la ola 1, PartDesign + Sketcher, que empieza por revolución, loft, barrido y B-splines para las piezas orgánicas."

S3. **Organic slice.** The agent must be able to:
- **Revolve and groove:** revolve a sketch into a solid (`partdesign.revolution`) and cut by revolving (`partdesign.groove`), about a sketch axis, a body origin axis or an edge, with an angle, symmetric or reversed.
- **Loft:** loft through two or more sketches at different heights, additively and subtractively (`partdesign.loft`), with ruled or smooth sections, open or closed.
- **Pipe:** sweep a profile along a path, additively and subtractively (`partdesign.pipe`), with the path given as a sketch or edges, and a transition and orientation mode.
- **Curves in `sketch.create`:** draw smooth curves with B-splines, through control points or interpolated through points, open or periodic, plus ellipses, points and construction geometry, so profiles and paths can be smooth.

These follow the same contract as the existing tools:
- Each call is one transaction.
- Results are checked against the shape: a feature that produces no valid solid is an error that tells the agent how to fix the call.
- Refs and maps are returned as `pad` and `sketch.create` return them.
- Each tool has a `describe` entry and an example.

S4. **Exhaustive remainder.** Every other PartDesign and Sketcher command from the T1 inventory becomes a later task of this wave, sliced into PRs.

S5. **Skill.** `skills/partdesign.md` teaches the organic workflow: offset sketches, then a loft or pipe with B-splines, then fillets. It ends with a real try from the chat.

S6. **Verbatim, the user:** "Faltan los patrones". Every PartDesign pattern is covered with every option 26.3 exposes (properties read from the 26.3 binary, L3):
- **`linear_pattern`:**
  - a second direction for grids (`Direction2`, `Occurrences2`, `Mode2`, `Offset2`/`Length2`, `Reversed2`);
  - `Extent` mode (total length) besides `Spacing`;
  - custom spacings (`Spacings`, `SpacingPattern`).
- **`polar_pattern`:** spacing mode (`Offset`) besides the total angle, and custom spacings.
- **New tools:**
  - `mirrored`: features mirrored across a plane;
  - `scaled`;
  - `multi_transform`: chained transformations;
  - `path_pattern`: along a sketch or edge path, with count, spacing mode, offsets and alignment;
  - `point_pattern`: on the points of a sketch;
  - `circular_pattern`: concentric rings, new in 26.3, with number of circles, radial and tangential distance and symmetry.
- **Every pattern:** suppressed occurrences (`SuppressedIndices`), and `TransformMode` (repeat the features or the whole body shape).
- **Sketcher:** the rectangular array of geometry is covered in T10.

S7. **Verbatim, the user:** "y si le pasamos unskill index? puedes revisar como lo hace gentle-ai?". The user chose "Sí, junto con la skill del Sketcher". Done gentle-ai style:
- Every skill gets frontmatter: `name`, and a `description` that starts with `Trigger:`.
- An index is generated from that frontmatter. It covers the core skills and the adapter skills.
- The index is injected into the chat's `AGENT_CONTEXT` and into the MCP `initialize` `instructions`.
- `skill_reference` without a name returns the same index.
- A test checks that every skill has frontmatter and appears in the index.

S8. **Verbatim, the user (2026-12-18):** chose "Pendientes chicos de la wave 1", which the option described as: "El skill sketcher enseña rotate/scale/merge; sketch.create gana angle y snell; rechazar features sustractivos que no quitan nada; boolean dentro de un App::Part; advisories SKX (L27)". Branch `feat/wave1-followups` from `main` at `bb81c9f`.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2, S4 | Read-only explorer: inventory the PartDesign and Sketcher commands of 26.3; the result goes into the Log | |
| T2 | S3 (revolution, groove, loft, pipe) | Worker A, test-first | db773f5 |
| T3 | S3 (sketch curves) | Worker B, test-first | 28b3f41 |
| T4 | S5 | Worker: skill and GUI check; the chat try is the user's | c95e001 |
| T4b | S3, S5 | Worker, test-first: dress-up features (fillet, chamfer) and pad/pocket are checked with `_checked_solid`; a solid with volume ≤ 0 is rejected (L6) | c221af5 |
| T4c | S3, S5 | Worker, test-first: the review and verify advisories (L8) | b2e2888 |
| SKX | S5, S7 | Split skills/sketcher.md out of partdesign.md, and add the skill index (S7) | 653ac28, 2127b81 |
| T5 | S4 | PartDesign: helix (additive and subtractive), hole (threads, cut types, depth types), 8 additive and 8 subtractive primitives | e7a9c21, e7ab260 |
| T6 | S4 | PartDesign: draft, thickness, defeaturing | b211ba6 |
| T6P | S4, S6 | PartDesign patterns, complete: see S6 | 6e6241e, c34d80d |
| T6P2 | S6 | One `suppressed` convention for all patterns; multi_transform steps take the new linear and polar options (L11) | 11d0933 |
| T7 | S4 | PartDesign: datum plane, line, point and coordinate system; shape binder and sub-shape binder; clone | af4f219 |
| T7b | S4 | PartDesign: boolean; move tip, move feature, duplicate; involute gear and sprocket (L16) | 7d19dff |
| SK | S5 | Skill: helix, hole, primitives, patterns, dress-ups | 6d13813 |
| T7c | S4 | Fix the T7b review advisories (L19) before T7b ships | 7963c49 |
| T8 | S4 | Sketcher geometry (a6ad47f): 3-point arc and circle, ellipse arc, hyperbola and parabola arcs, polyline, rectangle variants (centre, 3-point, rounded, frame), regular polygon, slot and arc slot | |
| T9 | S4 | (af60a91) Sketcher on an existing sketch (`sketch.edit` or similar): add and delete geometry and constraints, angle and snell constraints, driving/reference and construction toggles, remap | |
| T10 | S4 | (e99709e) Sketcher operations: trim, extend, split, fillet and chamfer, offset, symmetry and mirror, copy, move, rotate, scale and array, external geometry (projection and intersection), carbon copy, join curves, merge sketches | |
| T10c | S4 | Fix the T10 review advisories (L24) before T10 ships | 7e011f5 |
| T10d | S4 | Fix the T10b review advisories (L29) before T10b ships | d0f79b4 |
| T10b | S4 | (dcf5c8b) Sketcher rotate and scale (no SketchObject API in 26.3; port the GUI handlers), merge sketches | |
| T11 | S4 | (45c6bdf) Sketcher B-spline tools: degree, knot multiplicity, insert knot, pole weight, convert to NURBS | |
| T12 | S4 | (23706cd) Sketcher diagnostics as data: solver status, degrees of freedom, conflicting, redundant and malformed constraints, validate | |
| T13 | S8 | Inline, after T14: `skills/sketcher.md` teaches rotate, scale, `sketch.merge`, and angle/snell in `sketch.create` | 6bedc2c |
| T14 | S8 | Worker, test-first: `sketch.create` accepts angle and snell through one path shared with `sketch.edit` (L21) | 6be2a77 |
| T15 | S8 | Worker, test-first: a subtractive feature (pocket, groove, subtractive loft/pipe/helix, hole, subtractive primitives) that removes no volume is rejected and rolled back (L8, L10, L15). Risk: item 3 | 9fb36e1 |
| T16 | S8 | Inline, spike first: `partdesign.boolean` accepts a tool body inside the same App::Part as the receiving body (L20); every other holder is still refused | 2b8019d |
| T17 | S8 | Worker, test-first: the SKX advisories of L27 | 842a0cf |

## Log

L1: The user: "vamos con eso".
- Context: `sketch.create` already supports `offset` on an origin plane, so lofts can use offset sketches.
- Today `partdesign.*` has body, pad, pocket, fillet, chamfer, linear_pattern and polar_pattern.
- Today `sketch.create` has line, circle, arc and rectangle, plus 15 constraint types and lock.

L2: T1 inventory of the 26.3 command names, taken from `strings` on PartDesignGui.so and SketcherGui.so; groups and properties are from knowledge of FreeCAD.
- **PartDesign today:** Body and Pad/Pocket are covered, plus NewSketch through `sketch.create`.
- **Patterns:** Linear and Polar are covered.
- **Dress-up:** Fillet and Chamfer are covered.
- **PartDesign still to do:**
  - Revolution, Groove, AdditiveLoft and SubtractiveLoft, AdditivePipe and SubtractivePipe (T2).
  - Additive and subtractive Helix, Hole, and the 8 additive and 8 subtractive primitives (T5).
  - Draft, Thickness, Defeaturing, Mirrored, Scaled, PathPattern, PointPattern and MultiTransform (T6).
  - Plane, Line, Point and CoordinateSystem datums; ShapeBinder and SubShapeBinder; Clone; Boolean; MoveTip, MoveFeature, MoveFeatureInTree, DuplicateSelection and Migrate; InvoluteGear and Sprocket (T7). WizardShaft is a GUI wizard; it is reached through the other tools.
- **Sketcher geometry:** Line, Circle, centre Arc and Rectangle are covered. B-splines (4 kinds), centre ellipse and point are T3. The remaining geometry is T8.
- **Sketcher constraints:** the 16 existing types are covered. Angle, SnellsLaw, driving/reference and construction toggles, and delete are T9.
- **Sketcher editing tools:** T10.
- **B-spline tools:** T11.
- **Validate, and selection of conflicting, redundant and malformed constraints:** T12, returned as data.
- **GUI-only, no tool needed:** view and edit modes, grid, snap, render order, virtual space, selection helpers, toolbar groups (Comp*) and the `_Constr` continue-mode variants.
- **Open design point:** `sketch.create` only creates a sketch. T9 to T12 need a way to change an existing sketch; decide its shape in T9.

L3: The user: "Faltan los patrones".
- **Today:** `linear_pattern` covers one direction in Spacing mode only, and `polar_pattern` covers the total angle only.
- **Properties read from 26.3** (`addObject` on each type):
  - LinearPattern: Direction/Direction2, Mode/Mode2, Offset/Offset2, Length/Length2, Occurrences/Occurrences2, Reversed/Reversed2, Spacings/Spacings2, SpacingPattern/SpacingPattern2, SuppressedIndices, TransformMode.
  - PolarPattern: Angle, Axis, Mode, Offset, Occurrences, Spacings, SpacingPattern, Reversed.
  - Mirrored: MirrorPlane.
  - Scaled: Factor, Occurrences.
  - MultiTransform: Transformations.
  - PathPattern: Path, Count, Spacing, SpacingMode, StartOffset, EndOffset, CyclicOffset, Align, TangentAxis, VerticalAxis, flips, ReversePath, RelativeToFirst, OriginPointIndex.
  - PointPattern: PointObject, OriginPointIndex, RelativeToFirst.
  - CircularPattern (new): Axis, NumberCircles, RadialDistance, TangentialDistance, Symmetry, StartAtShape, BinormalAxis.
- Added S6 and task T6P.

L4: T2 was done by worker A.
- **Tools:** `partdesign.revolution` and `partdesign.groove` (axis: V_Axis/H_Axis, X/Y/Z or an edge; angle, symmetric, reversed). `partdesign.loft` and `partdesign.pipe` each take a `subtractive` flag. Pipe also takes `transition` (transformed, right_corner, round_corner) and `orientation` (standard, fixed, frenet).
- **New `_checked_solid`:** an invalid, null or solid-less result raises `execution_error` with a hint, and the call rolls back.
- **Examples:** each new tool's doc ends with `Example: {json}`, and a test checks it against the schema.
- **Tests:** RED with unknown_tool, then GREEN with 19 tests. A PRESERVE test checks that `polar_pattern`'s axis error is unchanged.
- **Open:** a feature that yields 2+ solids is not rejected.

L5: T3 was done by worker B.
- **New geometry:** `bspline` (poles with degree ≤25, positive weights and periodic; or `through`, interpolated, optionally periodic), `ellipse`, `ellipse_arc`, `point` and `construction: true`.
- **Internal alignment:** not exposed. The spike showed that exposing it adds 14 geometries and 21 constraints for 7 poles and makes Block redundant. The poles can be shown on demand in the GUI.
- **Validation:** buildFromPoles silently lowers the degree, so the tool checks `poles ≥ degree+1` itself. Duplicate `through` points become INVALID_PARAMS.
- **Tests:** RED, then GREEN with 10 tests. The full FreeCAD suite ran 341 OK, and host 636 OK.
- **Slice boundary:** PR A holds the docs and T2. PR B holds T3, T4 and the skill.

L6: T4 was done by a worker.
- **Skill:** the section "Turned and organic shapes", with 3 JSON examples run headless and covered by test_skills.
- **GUI:** a B-spline loft (29237 mm³), a vase made with revolution, groove and a rim fillet, and a pipe along a B-spline. The parent looked at all 3 screenshots, and the shapes are right.
- **Suites:** full 341 OK, host 636 OK.
- **Defects found:**
  1. A fillet on any loft edge gives a shape that fails `isValid()`, but verification reports ok. Fillet and chamfer never check their shape.
  2. A failed fillet stays as the tip instead of rolling back.
  3. `_checked_solid` lets through a pad of a self-intersecting B-spline (volume −0.7) and a pipe whose profile lies in the path plane (volume 0).
- **Fix, in task T4b:** the parent decided to check dress-ups, pad and pocket with `_checked_solid`, and to reject volume ≤ 0.

L7: T4b was done by a worker.
- **Change:** `_checked_solid` also rejects volume ≤ 1e-6 mm³, and pad, pocket, fillet and chamfer now use it. A failed call rolls back: names, UndoCount and Tip are unchanged.
- **Tests:** RED with 6 failures and 1 error, then GREEN with 24 tests. Full suite 346 OK, host 636 OK.
- **Risk item 3:** this changes how existing tools fail. Before, they succeeded and left an invalid or failed tip; now they raise. A pocket that removes the whole body is now an error.

L8: The native review `review-8de974eddee8aca7` approved `3d0c5ed..6483e4c` (escalated, item 3). The independent verify met every item: 31 differential scenarios of valid pad, pocket, fillet and chamfer give identical results, rollback is complete, and both suites pass.

**To fix in T4c:**
- **R3-001/R2-001:** `ellipse_arc` angles are documented as polar but passed as parametric. Convert polar θ to parametric t with t = atan2(a·sin θ, b·cos θ), and test at 45°.
- **R2-002/R3-002 and A1:** the error reason says "Touched", and pocket's hint is wrong when the pocket removes everything. Build the reason from what failed, give a per-kind hint, and test a failing pocket.
- **R3-004:** add a test of a failing chamfer with rollback, and construction on line, rectangle, point and bspline (the verifier's mixed-geometry test).
- **R2-003:** state which bbox quantity is loose.
- **A2:** the skill should say "fillet or chamfer loft edges".
- **A3:** document that start and end of a periodic B-spline may be used.
- **R3-003:** mark the loft-fillet test as specific to FreeCAD 26.3 behaviour.

**Left as is:**
- A 0.009 mm cube is now rejected; that size is unrealistic.
- Two behaviours predate this change: a pocket in an empty body, and a pocket that splits the body into 2 solids.

L9: T4c was done by a worker.
- **All L8 items fixed.** `_parameter()` converts polar angles to ellipse parameters and keeps the turn. Tested at 45° on major-axis angles 0 and 30, and probed across 0°.
- **Error reasons:** the reason is built from what failed: "leaves no material", "gives an invalid shape", or the feature's status. Pad and pocket now have separate hints.
- **Tests:** RED with 3 failures (21.80 != 45, and "Touched"), then GREEN. Full suite 352 OK, host 636 OK.
- **Skill:** the loose bbox is BoundBox Y ±7.6 against a true ±4.

L10: T5 was done by two workers in parallel.

- **`partdesign.helix`** (`subtractive` flag): modes pitch-height, pitch-turns, height-turns and height-turns-growth.
  - It sets `HasBeenEdited=True`, so the GUI dialog does not replace the agent's pitch.
  - `_check_turns_apart` rejects overlapping turns, which FreeCAD 26.3 accepts as valid.
- **`partdesign.hole`**: holes at the non-construction circles, arcs and points of a sketch.
  - Depth: dimension or through all; flat or angled drill point.
  - Threads: the 26.3 standards and sizes. Sizes are exact strings such as "M6x1.0"; a wrong one returns the list of options.
  - Cuts: counterbore, countersink, counterdrill or the screw standards.
  - Taper is available.
  - Not exposed: thread depth type, DrillForDepth, start offset. The helix property `Outside` is deprecated in 26.3.
- **`partdesign.primitive`**: one tool with a `shape` enum (box, cylinder, sphere, cone, ellipsoid, torus, prism, wedge) and a `subtractive` flag.
  - Placement uses `sketch._support` (plane or face) with `position` and `rotation {axis, angle}`. It always attaches, because FreeCAD ignores AttachmentOffset while deactivated.
  - Range checks catch what 26.3 would silently clamp or hang on, e.g. a sphere with Angle3=0.
- **Tests:** RED, then GREEN: 18 for helix and hole, 19 for primitives. The full suite ran 389 OK, host 636 OK.
- **Open:**
  - a subtractive primitive or pocket that removes nothing is accepted;
  - an additive primitive apart from the solid gives 2 solids;
  - the skill does not teach helix, hole or primitives yet. Per the plan, the skill for those comes at the end of the wave.

L11: T6P was done by two workers in parallel.

**Linear, polar, mirrored and scaled:**
- `linear_pattern` gains a second direction, length or spacing per direction, and custom spacings.
- `polar_pattern` gains a step mode and custom spacings.
- New tools: `mirrored` (origin plane, sketch V/H axis, planar face) and `scaled`, which works standalone in 26.3.
- Every tool takes `suppressed` and `transform` (features or shape), and its result goes through `_checked_solid`.
- 26.3 traps:
  - Spacings2 defaults to [0], so the tool sets it to [-1]·(n-1).
  - SuppressedIndices only reaches the first row; the tool sets SuppressedPositions (i, j) instead.
  - Suppressing index 0 removes the original.
  - SpacingPattern (experimental) is not exposed.

**Path, point, circular and multi-transform**, in the new module `partdesign_patterns.py`:
- `path_pattern`:
  - SpacingMode: Fixed count, Fixed spacing, or both.
  - Count below 1 is clamped silently, so the tool rejects count < 2.
  - TangentAxis requires `align`.
- `point_pattern`: copies on every vertex of the sketch.
- `circular_pattern` (rings): ring k holds floor(2πr/tangential) copies, rounded down to a multiple of `symmetry`.
- `multi_transform`: steps are created with `body.newObject` and no Originals, like the GUI. An empty list and a scaled step that does not divide the count are rejected.

**Checks:**
- RED, then GREEN: 19 tests plus 17 tests.
- Full suite 425 OK, host 636 OK.
- PRESERVE tests pin the existing linear and polar calls.

**Follow-up T6P2:**
- `suppressed` means 1..count-1 on linear, polar, mirrored and scaled, but any index ≥ 0 on path, point and circular.
- multi_transform steps only take the original linear and polar fields.

L12: The escalated review `review-312954eda25cb66a` approved T6P part 1 (`10dc2fe..6e6241e`, item 3). It left 8 advisories, which go into T6P2:
- **R2-001:** linear writes both SuppressedIndices and SuppressedPositions. Write only the one that works, or document why both.
- **R2-002/R3-002:** `scaled` uses the default pattern hint ("reduce occurrences or spacing"), but it has no spacing. Give it its own hint and a test of a failing scaled call.
- **R2-003:** the tool name in the error is rebuilt with a regex. Pass the tool id explicitly.
- **R2-004:** mirrored passes a bare `2` as the count. Use a keyword with a comment.
- **R3-001:** no test drives linear or polar through the new `_checked_solid` failure path.
- **R3-003:** a polar spacing sum above 360° wraps silently. Reject it or document it, and test it.
- **R3-004:** the `spacings2` count check has no test.

L13: T6 was done by a worker.
- **Tools:** `partdesign.draft`, `partdesign.thickness` and `partdesign.defeaturing` in the new module `partdesign_dressup.py`.
- **26.3 traps** the tools now reject:
  - a draft without a neutral plane is Invalid;
  - an edge given as a draft face is accepted as Valid;
  - thickness: FreeCAD's `Reversed` defaults to inward, and a value that is too large returns the unchanged box as Valid;
  - defeaturing a plane face silently leaves the shape unchanged.
- **Check:** `_changed` rejects a result whose volume and face count are unchanged.
- **Tests:** RED, then GREEN, 17 tests. Full suite 442 OK.

L14: T6P2 was done by a worker.
- **One `suppressed` rule:** indices 0..n-1 of the occurrences the pattern makes. Counts known before recompute are checked up front; the others are probed after recompute with `_suppressed_made`.
- **Grid fix:** SuppressedIndices is converted using the current Occurrences2, so it is now written after configure. L11's "first row only" was a write-order bug. FreeCAD numbers grids along direction2 first.
- **multi_transform:** steps reuse `_linear_setup` and `_polar_setup`.
- **L12 advisories:** all fixed.
- **Tests:** RED, then GREEN, 43 focused tests. Full suite 449 OK, host 636 OK.

L15: A worker updated the skill; it went out as PR #31.
- **New content:** a which-tool table, sections on holes, helices, primitives, patterns and dress-ups, 15 real error strings, and 3 examples (flange 22021.43, moulded box 14926.93, spring 986.96).
- **Gap it found:** a pattern copy, mirror or hole that misses the solid is accepted and removes nothing. This extends the open item in L10.

L16: T7 part 1 was done by a worker.
- **`partdesign.datum`:** one tool, with `kind` = plane, line, point or coordinate_system.
  - Modes come from `Part.AttachEngine.suggestModes()`; 18 common modes are exposed. Without `mode`, FreeCAD's best fit is used.
- **`partdesign.shape_binder`:** a `sub_shape` flag selects the SubShapeBinder.
- **`partdesign.clone`:** a new Body with BaseFeature set to the source.
- **Sketches on a datum plane:** `sketch.create` attaches with `face: {object: <datum>, sub: "Face1"}`, so no change to sketch.py is needed.
- **Tests:** RED, then GREEN, 13 tests. Full suite 462 OK, host 636 OK.
- **T7b findings:**
  - Boolean works with `body.newObject('PartDesign::Boolean')`, `addObjects([body])` and `Type`; the spike gave fuse 1500, cut 500, common 500.
  - Gear and sprocket produce only a wire, so each tool must also pad it.
  - Sprocket loads a `.ui` file through FreeCADGui, so headless it needs its own proxy setup.
  - Moving, reordering and duplicating features have not been spiked yet.

L17: T8 was done by a worker.
- **New `sketch.create` geometry:** arc_3points, circle_3points, hyperbola_arc, parabola_arc, polyline (lines only), rectangle (centre, rounded, frame), rectangle_3points, regular_polygon, slot and arc_slot (with `flat`).
- **Each type is ported from the GUI handler** in the 1.1.4 source and keeps the GUI's helper constraints.
  - Hyperbola and parabola do not expose their internal geometry, as with the ellipse.
  - Parabola angles are polar about the focus.
- **Not covered:** Rectangle3Points_Center, Ellipse_3points, and arc segments in a polyline.
- **Open polyline:** padding it fails in pad with an execution_error and rolls back. That is correct, because an open polyline is a valid path.
- **Tests:** RED, then GREEN, 22 tests.

L18: T7b was done by a worker.
- **`partdesign.boolean`:** rejects cutting a body by itself, which in FreeCAD would leave a cycle that never recomputes.
- **`partdesign.move_tip`.**
- **`partdesign.move_feature`:**
  - It moves any feature to another body or reorders it. The GUI only moves a body's first feature.
  - It uses single `removeObject`/`addObject` and `insertObject` calls; `removeObjects` emptied a whole body in a spike.
  - It enforces dependency order itself.
- **`partdesign.duplicate`:** `copyObject`, with an `offset`.
- **`partdesign.gear`:** profile plus pad in one call. An internal gear needs `rim_diameter` and is cut from a cylinder.
- **`partdesign.sprocket`:** its proxy is set up without `__init__`, which needs FreeCADGui. Chain sizes come from FreeCAD's 30-size table.
- **Tests:** RED, then GREEN, 20 tests. Full suite 504 OK, host 636 OK.

L19: The escalated review `review-278c9093a3645f73` approved T7b (`a6ad47f..7d19dff`, item 1). Its advisories are fixed in T7c before T7b ships:
- **R3-001:** `duplicate` with an offset silently leaves the copies it cannot move in place. Make that an error, or move them.
- **R3-002:** `move_feature` error paths index the body-ordered list instead of the caller's.
- **R3-003:** the gear/sprocket profile error names `partdesign.involutegear`. Pass the real tool id, and test that path and its rollback.
- **R3-004:** `boolean` can silently take a body or feature away from its earlier owner (another Boolean, another body, or an App::Part). Reject tools that already have an owner other than the document root, and accept only bodies.
- **R3-005:** missing tests for boolean through the `_checked_solid` failure, move_tip onto an invalid feature, move after Origin succeeding, move with body plus after, and sprocket chain plus override.
- **R4-001:** the PartDesign Python features are imported at module load, so a failing import would break the whole registry. Import them lazily inside gear and sprocket.

L20: T7c fixed every L19 item.
- **Tests:** RED with 6 failures and 1 error, then GREEN with 32 focused tests. Full suite 516 OK, host 636 OK.
- **Open:** `boolean` now refuses a body inside an App::Part, even when the receiving body sits in the same Part. That is stricter than the GUI; revisit it if users keep both bodies in one Part.

L21: T12, the skill and T9 were done by three workers in parallel.

**T12, `sketch.diagnose`** (read-only):
- It reads the stored DoF and the Conflicting, Redundant, PartiallyRedundant and Malformed constraints instead of calling `solve()`, which marks the sketch Touched.
- It also reports OpenVertices, MissingPointOnPointConstraints and degenerate geometry (computed in Python), and wires/closed_profile.
- `getGeometryWithDependentParameters` returns wrong positions in 26.3, so only geometry indexes are reported.
- 8 tests.

**Skill:**
- New content: sketch shapes, datums, binders, clone, boolean, feature order, duplicate, gears and sprockets, and 18 failures.
- New examples: M10 nut 1319.660, a gear pair (turn 180/teeth for an even count), a hole on a tilted datum 30839.168.
- It is 743 lines; split it into skills/sketcher.md.

**T9, `sketch.edit`:**
- Ops: add/delete geometry and constraints, set_value, set_construction, set_driving, rename_constraint, reattach.
- `snell` takes the ratio n2/n1, as the GUI does.
- 26.3 traps the tool rejects:
  - `setDatum` on a reference silently does nothing;
  - a negative value gives a misleading error;
  - reattaching onto its own pad leaves a non-DAG document.
- Solver conflicts roll back and name each constraint's source.
- **Follow-up:** `sketch.create` should accept angle and snell through one shared path.
- 15 tests. Full suite 539 OK, host 636 OK.

L22: T11 was done by a worker: `sketch.bspline`, in the new module `sketch_bspline.py`.
- **Ops:** degree, increase_degree, decrease_degree, knot_multiplicity, insert_knot, weight, show_poles, hide_poles, convert.
- **Shape check:** raising the degree, inserting a knot or raising a multiplicity must keep the shape within 1e-6 mm, or the call rolls back.
- **26.3 behaviour:**
  - show_poles adds pole circles and knot points: 5+3 geometries for 5 poles.
  - decrease_degree deletes the curve and re-adds it last, approximated with a deviation of about 0.2 mm, and drops its constraints. The tool finds the new index by geometry id.
  - weight with the poles hidden: setWeight on a copy of the curve, then reassign it.
  - weight with the poles shown: a Weight constraint, which removes the Equal ties and moves the Weight on pole 0.
  - convert is exact, but OCC reads the volume of rational faces about 0.2% high.
- **Tests:** RED, then GREEN, 9 tests. Full suite 560 OK, host 636 OK.

L23: T10 was done by a worker.
- **13 new `sketch.edit` ops:** trim, extend, split, fillet, chamfer, offset (ported from DrawSketchHandlerOffset), symmetric, copy, move, array, external, carbon_copy and join.
- **Reporting:** `add_constraints` accepts external indexes (-3, …). Changes are reported by geometry id: new, removed and renumbered.
- **26.3 traps** (checked up front):
  - `split` with an out-of-range index SEGFAULTS.
  - extending a circle, mirroring about a circle or about itself, a 1×1 array and a bad external sub are all silently accepted.
- **Not done:** rotate, scale and merge sketches (T10b).
- **Tests:** RED, then GREEN, 12 tests. Full suite 560 OK, host 636 OK.

L24: The escalated review `review-b4d54c612c5cca98` approved T10 (`9d8c994..0746046`, item 1). Its advisories are fixed in T10c before T10 ships:
- **R1-001:** `array` has no upper bound on cols×rows, and a huge array can hang FreeCAD or exhaust its memory. Bound the resulting geometry count.
- **R3-001:** `extend` with `to` on an arc wraps modulo 2π, so it can add almost a full turn. Reject a target inside the arc's span, and test length/start on arcs.
- **R3-002:** `symmetric` about a point accepts a position the geometry lacks, because getPoint returns (0,0,0) silently. Validate the position against the geometry type, and test the point form.
- **R3-003:** external indexes are checked as the X axis inside build_constraints. Validate against the real external curve, and test center/radius on an external arc and constraints between two externals.
- **R3-005:** add a test that a `split` with an out-of-range index is rejected; that case crashes FreeCAD.
- **R4-001/R3-004:** the offset joint pass breaks on full circles, e.g. a washer. Guard non-arc and full-circle curves, wrap every call in `_freecad`, and test circles and arcs.
- **R4-002:** offset receives raw Part errors for points and non-planar chains. Validate the geometry kinds up front.
- **R4-003:** `_freecad` maps TypeError and AttributeError to INVALID_PARAMS. Keep those internal and include the exception type.

L25: T10c fixed every L24 item.
- **Tests:** RED with 13 subtest failures, then GREEN with 22 tests. Full suite 570 OK, host 636 OK.
- **New crash found:** `addSymmetric` about a Point's end crashes FreeCAD (exit 139). The new position check rejects it.
- **Not tested:** that exactly 1000 geometries is accepted, because it is slow.

L26: SKX was done by a worker. The parent hardened it after the review.
- **Sketcher skill:** the new `skills/sketcher.md` (247 lines) takes the sketch content from partdesign.md (now 689 lines) and adds sketch.edit, sketch.diagnose and sketch.bspline, with 2 examples.
- **Frontmatter:** every skill has frontmatter with a Trigger description.
- **Index:** `skill_index.py` (stdlib only) builds the index and appends it to AGENT_CONTEXT and to the MCP initialize instructions in `mcp/maxfcagent_mcp.py`, which covers both stdio and HTTP.
- **skill_reference:** keeps its `summary` key, as the user's choice B; the value is now the description.
- **Review:** `review-737716206ee40fb6` (due: native high, process boundary) was approved.
  - Fixed: R3-001/R4-001, so a bad skill file or a missing skill_index.py no longer stops the server or the chat (commit above, host tests RED then GREEN).
  - Open:
    - R2-001: the frontmatter `name` is unused; the identity is the file stem, and a test pins name == stem.
    - R2-002: a test name.
    - R3-002: the frontmatter parser is single-line only.

L27: The SKX hardening review `review-ada75b12d06a9219` was approved. Its open SUGGESTION/WARNING advisories:
- R3-001/R4-003: an exception other than OSError or UnicodeError, raised by summary() on content, would still escape.
- R3-002: no test covers a non-UTF-8 skill.
- R3-003: no initialize-level test without the index.
- R3-004: the L26 wording about the chat; it should name the MCP server only.
- R4-001: a dropped skill is not logged.
- R4-002: only some exceptions are caught at index load.

L28: T10b was done by a worker.
- **rotate:** ported from DrawSketchHandlerRotate. `copies` 0 moves the geometry; it uses the GUI's exact constraint remap and keeps the 1000 bound.
- **scale:** ported from DrawSketchHandlerScale. The order is delete, add, then `setGeometryIds`; dimensions are rebuilt × factor.
- **`sketch.merge`:** a new tool that ports 26.3 Merge Sketches (upstream d34081b9fe). It refuses sketches on different planes, which the GUI would silently misplace.
- **Tests:** RED, then GREEN, 31 tests. Full suite 580 OK, host 642 OK.
- **Not tested:** scaling a reference or inactive dimension (spike only).

L29: The escalated review `review-5c6288427ac3459a` of T10b (item 1) required one correction.
- **Corrected:** R3-001 (CRITICAL). `scale` kept an Angle to unselected geometry, which retargeted it onto another line. Fixed in 39fc7a1 with a RED test, then the validator approved.
- **Advisories, fixed in T10d before T10b ships:**
  - R1-001: bound `copies` on its own, and reject an empty selection.
  - R3-002: `rotate` keeps a Distance to unselected geometry; drop it as documented.
  - R3-003: `merge` loses the defining and intersection flags of external geometry.
  - R3-004: the `merge` plane check uses local placements; handle sketches in different bodies, or refuse them.
  - R3-005: test scaling a reference or inactive dimension, and wrap its constructor call in `_freecad`.
  - R3-006: test scaling a subset (renumbering), constraints to unselected geometry, and merge's solver-rejection rollback.
  - R4-001: `rotate` reads every constraint once per copy; build the copies from the kept originals only.
  - R4-002: `merge` imports external geometry before setting the Placement; set the Placement first.

L30: T10d fixed every L29 advisory.
- **Tests:** RED with 10 failures and 1 error, then GREEN with 39 tests. Full suite 588 OK, host 642 OK.
- **26.3 trap:** addCopy and addRectangularArray add stray geometry for an empty list. Empty selections are now refused for rotate, scale, copy, move and array.

L31: 2026-12-18. The user asked "en que estabamos?" and chose "Pendientes chicos de la wave 1" (S8), which became T13-T17.
- **T15 scope (parent decision):** the "removes nothing" rule covers only subtractive features. Boolean cut, thickness, draft, and pattern copies that miss the solid are left as they are. A subtractive feature in a body with no base solid keeps the L8 behaviour.
- **T17 scope:** only the L27 advisories. The L26 leftovers (R2-001, R2-002, R3-002) stay open.

L32: T17 was done by a worker. It fixed every L27 advisory.
- **Code:** `skill_index.index_text` leaves out a skill that fails for any reason and logs "maxfcagent skill index: left out <file> (<type>: <message>)" to stderr. `_load_skill_index` in the MCP server catches any exception and logs its type.
- **Tests:** RED with 3 failures and 1 error, then GREEN with 18 tests. Host suite 647 OK. The new tests cover:
  - a non-UTF-8 skill;
  - an exception raised by summary();
  - a missing skill, which is logged;
  - initialize without the index, when it is missing or raises.
- **L26 correction (R3-004):** the R3-001/R4-001 fix means a bad skill file or a missing `skill_index.py` no longer stops the MCP server. The chat imports `skill_index` directly from the package (`chat/controller.py:34`), so a missing `skill_index.py` would still stop the chat.
- **Open, not an L27 advisory:** `skill_reference` (`tools/skills.py`) still calls summary() with no guard, so a non-UTF-8 skill makes its listing raise.

L33: T14 was done by a worker.
- **Code:** `EXTRA_FORMS` and `extra_constraints` moved into `sketch.py`. `build_constraints` (sketch.create) and `sketch.edit` `add_constraints` share them, with no second copy. Snell's 3 constraints map to one item.
- **Tests:** RED with 2 failures and 2 errors, then GREEN with 3 new tests. The sketch.edit angle and snell tests are unchanged and pass.
- **Open:** `sketch.diagnose` reports these constraints as "Angle" and "SnellsLaw", not as the form names.

L34: T15 was done by a worker.
- **Code:** `_checked_solid(tool, feature, hint, misses)` reads the BaseFeature volume before the recompute. The feature is rejected when it removes ≤ `_MIN_VOLUME` (1e-6 mm³), with the message `<tool>: removes no material: the cut misses the solid (volume X mm³ before and X mm³ after). Check <what>, so the cut overlaps the solid.`
- **Scope:** pocket, groove and hole always pass `misses`. Loft, pipe, helix and primitive pass it only when they are subtractive (the `_misses` helper). With no base solid, nothing is compared (L8).
- **Tests:** a new file, `tests/freecad/test_partdesign_subtractive.py`. RED with 15 failures, then GREEN with 10 tests, 2 of them preserve tests.
- **Fixture:** `test_context` pocketed with a cut that missed (72000 mm³ before and after). The parent added `reversed: true` so that the cut lands in the plate.
- **Not tested:** a subtractive feature on top of a clone's BaseFeature.
- **Skill:** "Check the volume" in `skills/partdesign.md` names the new error.

L35: T16 was done inline.
- **Spike (26.3):** with both bodies in one App::Part (placed at x 100), the Boolean fuse is valid at 1500 mm³, and the tool body stays in the Part.
- **Code:** `boolean` allows a holder equal to `owner.getParentGeoFeatureGroup()`. A body in another Part, in a group, or already in a Boolean is still refused.
- **Tests:** two new tests, same Part accepted and another Part refused. RED with 1 error, then GREEN with 7 BooleanTest tests.
- **Docs:** the schema text and the skill say "at the document root or in the receiving body's App::Part".

L36: T13 was done inline. `skills/sketcher.md` teaches:
- rotate, with copies;
- scale;
- `sketch.merge`, in a new section and in 3 rows of the which-tool table;
- angle and snell in sketch.create.
The frontmatter lists `sketch.merge`.

L37: The S8 suites pass: FreeCAD 603 OK and host 647 OK. The slice is 522 lines, so it ships as two chained PRs:
- (a) T17 and T14, up to 6be2a77;
- (b) T15, T16 and T13. T15 (risk item 3) gets an escalated review.

L38: Slice (a) shipped as PR #41, merge e711a11.
- **Review:** `review-595de5f1ac272b74` was approved. 1cee77c fixed its 4 advisories:
  - a shared `_matched_form`;
  - create tests for invalid angle and snell items;
  - the initialize test compares against TOOL_INSTRUCTIONS.
- **Tests:** FreeCAD 593 OK, host 647 OK.

L39: The escalated review `review-86d054bdec8011db` of slice (b) (item 3) was approved with 10 advisories, all fixed by a worker.
- **Boolean refusal:** the App::Part hint appears only when the receiving body is in a Part. A same-Part tool body that is already in a Boolean is still refused (new test).
- **Miss check:** `misses` became `miss_hint` (checked with `is not None`), and every subtractive caller goes through `_miss_hint`.
- **R3-001, absolute 1e-6 mm³ threshold kept on evidence:** on a B-spline loft and on a revolved cylinder, a touching miss removes -9.09e-13 mm³ and is rejected, while a 0.02 mm cube cut removes 4.0e-6 mm³ and is accepted. `CurvedBaseTest` pins both on each base.
- **R3-002:** a pocket in an empty body is accepted by 26.3 and makes a cylinder. `NoBaseSolidTest` pins this L8 behaviour. Additive loft, pipe and helix are unaffected.
- **Tests:** FreeCAD 608 OK, host 647 OK.

L40: Independent verify of slice (b) (risk item 3), comparing e711a11 with f631acf. S3 and S8 are met, with no regressions.
- **Probes:** 65 probes in isolated documents. In-scope misses are rejected with full rollback, including:
  - a cut inside an existing hole;
  - a pocket on a clone;
  - a batch with a hit and then a miss.
- **Unchanged from baseline:** normal cuts; additive features; out-of-scope features (patterns, boolean cut, thickness, draft); a body with no base solid.
- **Boolean, same Part:** accepted. A group or nested Part inside the Part is still refused.
- **Suites:** FreeCAD 610 OK, host 647 OK.
- **Two wording fixes, done inline:**
  - a pocket miss hint now also names `through_all`;
  - rotate docs (skill and tool DOC) say that geometry turned in place also drops horizontal, vertical and `distance_x`/`distance_y`, and that the limit is copies × selected geometry ≤ 1000.
- **Unverified:** the external MaxProFrame adapter, which is not installed locally.
- **Regression tests suggested, not added:** the probes proved these cases, and the slice was kept as is.
  - a cut inside a hole;
  - a batch rollback;
  - a clone base;
  - a group or nested Part inside the same Part;
  - the root-body hint.
