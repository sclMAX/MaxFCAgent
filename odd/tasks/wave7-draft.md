# Wave 7: Draft

This wave covers the wave 7 row of `odd/tasks/workbench-coverage.md`, exhaustively, for the bundled FreeCAD 26.3. It follows that plan's conventions:
- core tools named `draft.<feature>`;
- one transaction per mutating call;
- test-first;
- a GUI macro check;
- the wave ends with a skill.

Branches are `feat/wave7-*`, with one PR of about 400 lines per slice. Stacked PRs are retargeted to `main` before their base branch is deleted (wave 6 lesson).

## Specs

- **S1 — scope (plan row, verbatim):** "2D objects (line, wire, fillet, arc, circle, ellipse, rectangle, polygon, B-spline, cubic Bézier, point, facebinder, shape string, text, label, dimensions, hatch), modifications (move, rotate, scale, mirror, offset, trim/extend, stretch, join, split, upgrade, downgrade, wire to B-spline, draft to sketch, clone), arrays (ortho, polar, circular, path, point, link arrays), working plane, layers, styles, annotation scales, DXF/SVG"
  - The inventory (L2) widens this to every command it lists: 3-point arc, twisted path array, shape2dview, heal, draftify, the working plane proxy and flip dimension.
  - Commands that are out of scope are listed in L2 with the reason.
- **S2 — 2D objects:**
  - Line, wire, arc and 3-point arc, circle, ellipse, rectangle, polygon, B-spline, Bézier and cubic Bézier, point and fillet.
  - Each one takes coordinates and an optional `placement`, or a reference face (S8).
- **S3 — annotations:**
  - Text, label, linear, radial and angular dimensions, and flip dimension.
  - ShapeString with a font path. A tool lists the bundled fonts.
  - Hatch with a PAT file and pattern, and facebinder.
- **S4 — modifications:**
  - Move, rotate, scale and mirror, with copy.
  - Offset, join and split, clone and copy, extrude and heal.
  - Moving vertices and edges (subelements).
  - Results report the real type and name of each object they create or change.
- **S5 — conversions:** upgrade, downgrade, draftify, wire to B-spline, draft to sketch and shape2dview.
- **S6 — trim, extend and stretch, user decision (verbatim):** "Trim/extend no interactivo; stretch con move (recomendado)". The option said: "Trim/extend por parámetros para líneas, wires y arcos, armado con get_extended_wire y findIntersection (código nuevo). Stretch se cubre con move de vértices y aristas."
- **S7 — arrays:** ortho, polar, circular, path, twisted path and point arrays, each with the link variant (`use_link`).
- **S8 — working plane, user decision (verbatim):** "Sin plano persistente (recomendado)". The option said: "Cada tool acepta placement o una cara de referencia, más una tool que calcula un plano desde geometría y el WorkingPlaneProxy. No depende de la GUI."
- **S9 — layers, styles and annotation scale, user decision (verbatim):** "Requieren GUI, error claro sin ella (recomendado)". The option said: "Mismo criterio que las waves 5 y 6. Las capas se crean y se llenan headless; el estilo visual solo con GUI."
  - Without the GUI, a style call is refused with a clear error and the document is unchanged.
- **S10 — DXF/SVG, user decision (verbatim):** "Solo export SVG de Draft (recomendado)". The option said: "draft.export_svg con dirección de vista, relleno y grosor de línea (get_svg). DXF sigue por model.*."
  - The SVG export uses the wave 5 safe-write rules.
- **S11 — skill and checks:**
  - The wave ends with `skills/draft.md`.
  - A GUI macro check covers the GUI-only parts and the annotations.
  - The chat try is the user's.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T0 | — | Inline: probe (L2), this document, and the empty modules `draft_create`, `draft_annotate`, `draft_modify`, `draft_convert`, `draft_array` and `draft_layer` registered in `tools/__init__.py`. | `feat/wave7-inventory` |
| T1 | S2, S8 | Worker. `tools/draft_common.py`, the shared helpers (placement or face input, object lookup, the shape report after recompute), plus `tools/draft_create.py` and their tests. | `feat/wave7-inventory` |
| T2 | S3 | Worker, after T1. `tools/draft_annotate.py` and its tests. | `feat/wave7-modify` |
| T3 | S4 | Worker, after T1. `tools/draft_modify.py` and its tests. | `feat/wave7-modify` |
| T4 | S5, S6 | Worker, after T1. `tools/draft_convert.py` and its tests, including trim and extend. | `feat/wave7-modify` |
| T5 | S7 | Worker, after T1. `tools/draft_array.py` and its tests. | `feat/wave7-arrays-layers` |
| T6 | S8, S9, S10 | Worker, after T1. `tools/draft_layer.py` and its tests: layers, groups, construction, the plane from geometry and its proxy, styles and annotation scale (GUI-only), and the SVG export. | `feat/wave7-arrays-layers` |
| T7 | S11 | Worker. The skill, the GUI macro and the closing log. | `feat/wave7-close` |

## Log

L1: 2026-12-19. After wave 6 merged (#89-#91), the user said: "vamos con el 7". Wave 7, Draft, starts.

L2: 2026-12-19. The explorer inventoried the bundled 26.3 `Mod/Draft` by reading its code: 73 commands plus 15 snap toggles. The parent then probed it headless, with an isolated profile.
- **Headless API:** `Draft.make_*` (`draftmake/`) and `draftfunctions/`. `import Draft` works in freecadcmd.
  - These are OK and valid after recompute: wire, line, circle, arc, 3-point arc, ellipse, rectangle, polygon, B-spline, Bézier, point, text, linear/radial/angular dimensions, label, ShapeString, hatch, facebinder, the five array types, layer, move, rotate, scale, mirror (`Part::Mirroring`), clone, shape2dview, the working plane proxy, `WorkingPlane.PlaneBase` and `get_svg`.
  - These failed: `make_fillet` ("null shape"), `offset` ("NoneType has no Edges") and `downgrade` ("null shape"). `draftify` returned `[]` and `make_sketch` returned `None`.
  - The probe chained objects without recomputing them first, so these failures may be its own. T1, T3 and T4 confirm them.
- **Fonts:** 31 bundled under `<home>/fonts`, for example DejaVuSans and SourceCodePro. `make_shapestring` is deprecated; use `make_shape_string`.
- **Hatch:** uses `Mod/TechDraw/PAT/FCPAT.pat` under the resource dir.
- **Trim/extend and stretch:** they exist only as interactive classes (`gui_trimex.py`, `gui_stretch.py`). Reusable pieces are `draftgeoutils.wires.get_extended_wire` and `draftgeoutils.intersections.findIntersection`.
- **Headless state:** annotation objects get no view provider. `make_layer` ignores the colour, width and style arguments (`make_layer.py:224`). Annotation styles and scale are preferences and GUI state.
- **Out of scope:**
  - the 15 snap toggles and `ShowSnapBar`;
  - `Draft_Edit` and `Draft_SubelementHighlight` (interactive);
  - `Draft_Hyperlink` (opens documents in the GUI);
  - `Draft_ToggleGrid` and `Draft_SelectPlane` (GUI plane state; see S8);
  - `Draft_AutoGroup` (GUI state);
  - DXF (S10).
- **`user.cfg`:** its md5 changed between sessions, from `c569655e…` to `73dbc906…`, before this probe. It is consistent with the user opening the FreeCAD GUI. The probe did not change it. From now on the check is "unchanged across the run", not a fixed hash.

L3: 2026-12-19. T1, by the worker: 12 `draft.*` creation tools, plus the shared helpers in `tools/draft_common.py` (`placement`, `face_placement`, `element`, `shaped`, `report`, `created`, `vector`, `positive`, `active`, and the schemas `PLACEMENT_PARAM`, `PLANE_PARAM` and `SUB_REF`).
- **Coordinates:** points are local to the plane, which is the `placement`, a `plane` face or global XY. With a face, the origin is its centre of mass and z is its normal.
- **Fillet:** `make_fillet` works once its sources are recomputed, so the L2 failure was the probe's. Edges that do not meet, or a radius that is too large, make it return `None`, which is reported as `execution_error`. `fillet` works in global coordinates.
- **Draft's own coordinate conventions differ:** `make_wire` and `make_line` convert points to the placement's local coordinates, but `make_bspline` and `make_bez_curve` take them as local already. `make_ellipse` silently swaps its axes when minor > major, so the tool refuses that. `make_arc_3_points` returns `None` for collinear points.
- **Parameter names:** the reference face is `plane` and the face option is `fill`. With `face`, every `draft.*` tool tied with `partdesign.draft` in `find`, which broke a catalog test.
- **`user.cfg`:** it changed again during a run, from `73dbc906…` to `2c6c7bda…` at 19:59:51, with `system.cfg` written at the same moment. That run was isolated, and later runs left the file unchanged. No FreeCAD was running afterwards. The source is not proven.

L4: 2026-12-19. T2, T3 and T4, by three parallel workers.
- **T2:** 10 annotation tools: `draft.text`, `label`, `linear_dimension`, `radial_dimension`, `angular_dimension`, `flip_dimension`, `shape_string`, `fonts`, `hatch` and `facebinder`.
  - `make_text` applies `height` only with the GUI, so the T7 macro checks it.
  - `AngularDimension.Angle` stays 0 headless, so the tool computes it itself.
  - An unknown hatch pattern would make a null shape, so it is refused up front.
- **T3:** 12 modification tools: `draft.move`, `rotate`, `scale`, `mirror`, `offset`, `join`, `split`, `clone`, `copy`, `extrude`, `heal` and `move_subelements`. `move_subelements` also covers stretch (S6).
  - **26.3 undo bug:** undo of an in-place move or rotate of a Draft Wire restores Start/End with the new Placement, so the wire ends up displaced. Writing `obj.Points = obj.Points` first records the Points in the transaction.
  - `offset` works after a recompute. It takes a signed `distance`: positive is to the left of the first edge.
  - `Draft.mirror` uses the GUI working plane, so the tool sets Base and Normal itself (S8).
- **T4:** 7 tools: `draft.upgrade`, `downgrade`, `draftify`, `wire_to_bspline`, `to_sketch`, `shape2dview` and `trim_extend`.
  - The L2 failures of downgrade, draftify and make_sketch were the probe's, since it never recomputed.
  - Upgrading an open Draft wire edits it in place (`Closed`), so results also list `changed`.
  - Objects Draft deletes raise `ReferenceError` afterwards, so the tools record them before the call.
  - `trim_extend` moves one end of an open line or wire by `length`, or `to` a target, and an arc by `angle` or `to` a target. It edits only Points or the angles, as `Trimex` does. Trim never writes Placement, so it does not hit the undo bug.

L5: 2026-12-19. T5 and T6, by two parallel workers.
- **T5:** 7 array tools: `draft.ortho_array` (2D when `number_z` is omitted), `polar_array`, `circular_array`, `path_array`, `twisted_path_array`, `point_array` and `edit_array`. `use_link` defaults to true, as in Draft.
  - Draft accepts bad counts silently (a polar array with `number=1`), so the tool checks them.
  - A path with no edges gives a null shape, so it is refused up front.
  - Polar spacing is `angle/number` at 360° and `angle/(number-1)` otherwise.
  - Link arrays report `Count`, since `ElementCount` is absent.
  - The base object is hidden only with the GUI.
- **T6:** 11 tools:
  - layers and groups: `draft.layer`, `layer_add`, `layers`, `group` and `group_add`;
  - the plane (S8): `draft.working_plane`, read-only, from a face, 3 points, a point and normal, or a view; and `plane_proxy`;
  - GUI-only styles (S9): `draft.layer_style`, `style` and `annotation_scale`;
  - `draft.export_svg` (S10), through `safe_write`.
- **T6 findings:**
  - `align_to_3_points` returns True for collinear points, so the tool checks them itself.
  - Headless, `get_svg(obj)` ignores `fill`, so the export passes `obj.Shape`. It returns `''` for texts, which are refused.
  - Construction mode is left out: it is GUI preferences and view-provider colours. Its group part is `draft.group`.
  - No tool writes user preferences.

L6: 2026-12-19. T7, by the worker: GUI macro check (`/tmp/w7t7/gui_check.FCMacro`, through `tools/freecad-dev.py`
with the isolated profile). It calls the tools through `bridge.registry_methods()["call"]`. 11 PASS, 0 FAIL.
- `draft.text` `height` 7 sets `ViewObject.FontSize` 7 in the GUI (L4).
- `draft.angular_dimension` 30° to 75°: the result `angle` 45 matches `Angle` and the view provider's text
  (`45,00 °`) in the GUI (L4).
- `draft.layer_style` (line colour, shape colour, transparency 50, line width 3) sets the layer and reaches its
  member wire.
- `draft.style` on a wire and a text: the wire gets `LineWidth` and `DrawStyle`, the text `TextColor` and
  `FontSize`. `document.undo` of that call restores both.
- `draft.annotation_scale` 2 sets `ScaleMultiplier` on a text and a dimension.
- `draft.export_svg` in the GUI: `fill` `#ff0000` on a closed wire is in the file, and a text exports (479
  bytes), which headless is refused (L5). The files went to a temp dir under the profile's `tmp`.
- `view.screenshot` returns a PNG.
- No tool bug was found. The real `user.cfg` md5 was unchanged (`2c6c7bda…`).

L7: 2026-12-19. T7, by the worker. Wave 7 is done: 59 `draft.*` tools.
- **Tools per module:** `draft_create` 12 (line, wire, arc, arc_3_points, circle, ellipse, rectangle, polygon,
  bspline, bezier, point, fillet), `draft_annotate` 10 (text, label, linear/radial/angular dimension,
  flip_dimension, shape_string, fonts, hatch, facebinder), `draft_modify` 12 (move, rotate, scale, mirror, offset,
  join, split, clone, copy, extrude, heal, move_subelements), `draft_convert` 7 (upgrade, downgrade, draftify,
  wire_to_bspline, to_sketch, shape2dview, trim_extend), `draft_array` 7 (ortho, polar, circular, path,
  twisted path and point arrays, edit_array) and `draft_layer` 11 (layer, layer_add, layers, group, group_add,
  working_plane, plane_proxy, layer_style, style, annotation_scale, export_svg).
- **Branches:** #92 = T0+T1, #93 = T2-T4, #94 = T5+T6, `feat/wave7-close` = T7.
- **Skill:** `skills/draft.md` teaches the coordinates and the working plane (S8), each tool group, the GUI-only
  styles (S9), the SVG export (S10), and a Pitfalls section for the L2-L5 surprises. Its worked example (a plate,
  a square on its top face, a polar array, a dimension and a layer) runs in `test_skills`.
- **GUI macro check (S11):** L6, 11 PASS.
- **Suites:** FreeCAD 1453 OK (0 skipped); host 647 OK. The real `user.cfg` md5 was unchanged
  (`2c6c7bdad75a2e6ad4b6eac0f8d1aea2`).
- The chat try is the user's. Next is wave 8, Surface.
