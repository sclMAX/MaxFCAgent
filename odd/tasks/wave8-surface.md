# Wave 8: Surface

This wave covers the wave 8 row of `odd/tasks/workbench-coverage.md`, exhaustively, for the bundled FreeCAD 26.3. It follows that plan's conventions:
- core tools named `surface.<feature>`;
- one transaction per mutating call;
- test-first;
- a GUI macro check;
- the wave ends with a skill.

Branches are `feat/wave8-*`, with one PR of about 400 lines per slice. Stacked PRs are retargeted to `main` before their base branch is deleted (wave 6 lesson).

## Specs

- **S1 — scope (plan row, verbatim):** "Filling, sections, extend face, blend curve, curve on mesh, geom fill (boundary surfaces), sew and close into a solid"
  - The inventory (L2) widens this to every command and feature it lists: Surface Cut (`Surface::Cut`) and the parametric `Surface::Sewing`, which has no toolbar command.
  - Commands that are out of scope are listed in L2 with the reason.
- **S2 — the user's rules for this night (verbatim):** new scope doubts: "Elegir la opción recomendada y anotarla (recomendado)". The accepted defaults:
  - Parts that need the GUI are refused headless with `gui_required` and the document unchanged.
  - Interactive commands get a non-interactive equivalent that takes references and numbers.
  - Curve on mesh: "CurveOnMesh reutiliza las tools de MeshPart de la wave 5" (S7).
- **S3 — filling (`Surface::Filling`):**
  - Boundary edges, each with an optional continuity (C0, G1, G2) and support face.
  - Unbound edges and faces, free points the surface passes through, and an initial face.
  - The algorithm settings: degree, maximum degree and segments, points on curve, iterations, anisotropy and the 2D, 3D, angular and curvature tolerances.
  - FreeCAD needs the boundary edges in consecutive order (L2, night decision N3).
- **S4 — boundary and section surfaces:**
  - Geom fill (`Surface::GeomFillSurface`) from 2, 3 or 4 boundary edges, with the fill type (stretched, coons, curved) and a reversed flag per edge.
  - Sections (`Surface::Sections`) through 2 or more curves.
- **S5 — extend, blend and cut:**
  - Extend face (`Surface::Extend`): the four extensions, symmetric U and V, samples and tolerance. FreeCAD measures each extension as a fraction of the face's length in that direction (L2).
  - Blend curve (`Surface::FeatureBlendCurve`): start and end edges, each with a parameter, a continuity and a size.
  - Cut (`Surface::Cut`): one shape cut by another.
- **S6 — sew and close into a solid:**
  - Sew (`Surface::Sewing`) faces or whole objects into a shell, with its tolerance and options. The result says whether the shell is closed.
  - Closing a closed shell into a solid reuses wave 3's `part.make_solid` and `part.build solid` (night decision N1).
- **S7 — curve on mesh, user decision (verbatim):** "CurveOnMesh reutiliza las tools de MeshPart de la wave 5".
  - `Surface_CurveOnMesh` only runs `MeshPart_CurveOnMesh`, which wave 5's `mesh.curve_on_mesh` already covers (with `curve` `spline`). No new tool; the skill teaches it.
- **S8 — skill and checks:**
  - The wave ends with `skills/surface.md`, with a worked example that closes a freeform surface into a solid.
  - A GUI macro check covers the view providers of the new features.
  - The chat try is the user's.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T0 | — | Inline: inventory and probe (L2), this document, and the empty modules `surface_fill`, `surface_edit` and `surface_sew` registered in `tools/__init__.py`. | `feat/wave8-inventory` |
| T1 | S3, S4 | Worker. `tools/surface_common.py`, the shared helpers (edge, face and vertex references to link-sub lists, chaining edges into consecutive order, the result report with shape validity), plus `tools/surface_fill.py` (`surface.filling`, `surface.geom_fill`, `surface.sections`) and their tests. | `feat/wave8-inventory` |
| T2 | S5 | Worker, after T1. `tools/surface_edit.py` (`surface.extend`, `surface.blend_curve`, `surface.cut`) and its tests. | `feat/wave8-edit-sew` |
| T3 | S6 | Worker, after T1. `tools/surface_sew.py` (`surface.sew`) and its tests, including a sewn freeform shell that `part.make_solid` closes. | `feat/wave8-edit-sew` |
| T4 | S7, S8 | Worker. `skills/surface.md`, the GUI macro and the closing log. | `feat/wave8-close` |

## Log

L1: 2026-12-19. The user said: "SI arranca la 8 luego la 9, define las dudas que tengas, asi me puedo ir a dormir, tu implementa todo, luego commit push y merge y al terminar apaga la pc". For new scope doubts the user chose: "Elegir la opción recomendada y anotarla (recomendado)" (S2). Wave 8, Surface, starts.

L2: 2026-12-19. T0 inventoried the bundled 26.3 `Mod/Surface` and probed it headless, with an isolated profile (`/tmp/w8t0/probe.py`, `probe2.py`).
- **Module:** `Init.py` only adds the unit tests; `InitGui.py` loads `SurfaceGui::Workbench` (C++). `import SurfaceGui` fails in freecadcmd ("Cannot load Gui module in console application"). The Python module `Surface` exports `BlendCurve` and `BlendPoint`.
- **Commands (`SurfaceGui.so`):** `Surface_Filling`, `Surface_GeomFillSurface`, `Surface_Sections`, `Surface_ExtendFace`, `Surface_BlendCurve`, `Surface_Cut` and `Surface_CurveOnMesh`. `Surface_BSplineSurface` is only an icon name. Every command but Cut and CurveOnMesh opens a task panel to pick edges.
- **App features (`Surface.so`):** `Surface::Filling`, `GeomFillSurface`, `Sections`, `Extend`, `FeatureBlendCurve`, `Cut` and `Sewing`. Their own properties:
  - Filling: `BoundaryEdges`, `BoundaryFaces` (strings), `BoundaryOrder` (integers), `UnboundEdges`, `UnboundFaces`, `UnboundOrder`, `FreeFaces`, `FreeOrder`, `Points`, `InitialFace`, `Degree`, `PointsOnCurve`, `Iterations`, `Anisotropy`, `Tolerance2d`, `Tolerance3d`, `TolAngular`, `TolCurvature`, `MaximumDegree` and `MaximumSegments`.
  - GeomFillSurface: `BoundaryList`, `FillType` (`Stretched`, `Coons`, `Curved`) and `ReversedList`.
  - Sections: `NSections`.
  - Extend: `Face`, `ExtendUNeg`, `ExtendUPos`, `ExtendVNeg`, `ExtendVPos` (default 0.05 each), `ExtendUSymetric`, `ExtendVSymetric`, `SampleU`, `SampleV` and `Tolerance`.
  - FeatureBlendCurve: `StartEdge`, `EndEdge`, `StartParameter`, `EndParameter`, `StartContinuity`, `EndContinuity` (default 2), `StartSize` and `EndSize`.
  - Cut: `ShapeList`.
  - Sewing: `ShapeList`, `Tolerance`, `SewingOption`, `DegenerateShape`, `CutFreeEdges` and `Nonmanifold`.
- **Probe, headless (every feature computes without the GUI; undo of a created feature works):**
  - OK, valid face: Filling over the 4 top edges of a box in consecutive order; with a free point at z 14 the dome reaches z 14; over 3 B-spline edges.
  - FAIL: Filling with the box edges out of order, "Boundary edges must be added in a consecutive order"; over one circle plus a point, "Failed to create a face from constraints"; with G1 to the box's side faces plus a point, a face of area 0 that is not valid. T1 confirms these.
  - OK, valid face: GeomFillSurface from 4 and from 2 B-spline edges, and from 3 with `Stretched` and `Curved`. FAIL: `Coons` with 3 edges, "Curves are disjoint".
  - OK, valid face: Sections through 3 B-spline curves.
  - OK, valid face: Extend of a freeform face and of a box face (10 mm square to 11 mm with the default 0.05, so the amounts are fractions). `ExtendUPos` 3.0 was accepted.
  - OK, valid edge: FeatureBlendCurve between two B-spline edges. `Surface.BlendCurve(...).compute()` returns a `BezierCurve`.
  - OK, valid shell: Cut of a freeform face by a cylinder.
  - OK: Sewing of the 6 box faces gives a closed shell, and `Part.Solid` of it is valid with volume 1000. Sewing the box's 5 other faces with the dome gives a closed shell and a valid solid (1139.34). Sewing 5 faces gives an open shell. Whole objects (empty subelement) give a compound.
  - OK: a freeform face, its mirror and 4 ruled sides sew into a closed shell and a valid solid (466.667).
- **Overlap with existing tools:** `part.loft`, `part.sweep`, `part.ruled_surface`, `part.make_face` and `part.project_on_surface` (`part_surface.py`) and `part.make_solid`, `part.build` shell and solid (`part_shape.py`, sewing with `sewShape`) stay where they are. `mesh.curve_on_mesh` covers `Surface_CurveOnMesh` (S7).
- **Out of scope:**
  - the task panels and their edge picking (S2: the tools take references instead);
  - `Surface.BlendCurve` and `BlendPoint` as loose Python geometry, since the tools make document objects (`surface.blend_curve` uses `Surface::FeatureBlendCurve`);
  - `Surface_CurveOnMesh` as its own tool (S7).
- **GUI:** no Surface feature needs the GUI headless, so no `surface.*` tool is GUI-only. The `gui_required` default (S2) has nothing to apply to; the T4 macro checks the view providers.
- **Night decision (recommended option), for the user to review:**
  - **N1 — close into a solid:** reuse `part.make_solid` and `part.build solid` instead of a new `surface.*` solid tool. `surface.sew` reports whether its shell is closed and names `part.make_solid` as the next step. The other option was a `surface.solid` tool, a second copy of wave 3's.
  - **N2 — sewing:** `Surface::Sewing` has no command in 26.3 but is in the plan row ("sew"), so it becomes `surface.sew`, a parametric feature that follows its inputs. The other option was only wave 3's one-off `part.build shell`.
  - **N3 — filling edge order:** `surface.filling` puts the boundary edges in consecutive order itself, carrying each edge's continuity and support face, reports the order it used, and refuses edges that do not form one chain. The other option was to refuse any out-of-order list.
- **`user.cfg`:** its md5 was `72dbc0147544d4c84e3660e0f75ed9b3` before and after each probe.

L3: 2026-12-20. T1, by the worker: `surface.filling`, `surface.geom_fill` and `surface.sections`, plus the shared helpers in `tools/surface_common.py` (`invalid`, `JOIN`, `ref_schema`, `link`, `links`, `shape`, `chain`, `report`).
- **The L2 failures are real, not probe artefacts:**
  - Filling with edges out of order is handled by N3's chaining.
  - Filling fails on a single closed edge, with or without a point, so it is refused: "give 2 edges or more".
  - G1/G2 to two perpendicular faces that meet at a corner gives an invalid face. It is caught after recompute and rolled back.
  - Coons works only when every edge is a Bézier curve. B-splines and lines fail for all 16 reversal combinations, so they are refused up front. This rule is empirical.
- **Also refused up front:**
  - an open chain, which gives an invalid face with negative area;
  - G1 without a support face;
  - a support face that does not hold its edge, which silently gives a wrong face;
  - Curved from 2 disjoint edges;
  - geom_fill on 3 edges that do not meet.
- Surface features read elements in the object's own coordinates. Objects inside a moved Body or App::Part are not handled.

L4: 2026-12-20. T2 and T3, by two parallel workers.
- **T2:** `surface.extend`, `surface.blend_curve` and `surface.cut`.
  - FreeCAD silently clamps out-of-range values: extension to -0.5..10 (fractions, not mm), samples to at least 2, blend parameter to 0..1, continuity to 0..21, size to -100..100, tolerance to 0..10. The tools refuse out-of-range values instead.
  - `ExtendUSymetric` and `ExtendVSymetric` default to True, and while on, setting one side overwrites the other. The tool sets the symmetric flag first.
  - Blend curve degree is start + end continuity + 1. Coinciding ends give a null edge, so they are refused.
  - Cut takes whole objects, exactly two. Cutting an object by itself gives an empty compound, so it is refused. A box cut by a cylinder gives a 7-face compound, not a shell.
- **T3:** `surface.sew` reports shells, free edges and `closed` (one shell, no free edges), ready for `part.make_solid` (N1).
  - `SewingOption=False` always fails with "Resulting shape is null", so it is not offered.
  - The default tolerance of 1e-7 leaves a 0.05 mm gap open; tolerance 0.1 closes it. A tolerance of 0 or less is refused.

L5: 2026-12-20. T4, by the worker: GUI macro check (`/tmp/w8t4/gui_check.FCMacro`, through `tools/freecad-dev.py`
with the isolated profile). It calls the tools through `bridge.registry_methods()["call"]`. 10 PASS, 0 FAIL.
- `surface.filling` (a dome over a box's 4 top edges through a point at z 14), `surface.geom_fill` (2 B-splines
  apart), `surface.sections` (3 B-splines), `surface.extend`, `surface.blend_curve` and `surface.cut` (the dome
  by a cylinder, a 1-face shell) each give a valid shape with a visible view provider (`SurfaceGui::ViewProvider*`
  for Filling, GeomFillSurface, Sections, Extend and BlendCurve; `PartGui::ViewProviderPart` for Cut and Sewing).
- `surface.sew` of the box's 5 other faces and the dome, tolerance 0.01: `closed` true; `part.make_solid` on it
  gives a valid solid of 1139.34 mm³ (N1).
- `document.undo` after a `surface.extend` removes it; no object is invalid after the checks.
- `view.screenshot` returns an 800x600 PNG.
- No tool bug was found. A doc slip: `surface.cut`'s description says "For solids use part.cut", a tool id that
  does not exist (it is `part.boolean` with `operation` cut); the skill names the right one.

L6: 2026-12-20. T4, by the worker. Wave 8 is done: 7 `surface.*` tools.
- **Tools per module:** `surface_fill` 3 (filling, geom_fill, sections), `surface_edit` 3 (extend, blend_curve,
  cut) and `surface_sew` 1 (sew). `surface_common` holds the shared helpers. Curve on mesh is wave 5's
  `mesh.curve_on_mesh` (S7) and closing into a solid is wave 3's `part.make_solid` (N1).
- **Branches:** #96 = T0+T1, #97 = T2+T3, `feat/wave8-close` = T4.
- **Skill:** `skills/surface.md` teaches the boundary to surface to shell to solid workflow, the references, each
  tool (edge order, continuity and support faces, Coons on Bézier curves, extensions as fractions, the sewing
  tolerance), curve on mesh with `mesh.curve_on_mesh`, and a Pitfalls section for the L2-L4 surprises. Its
  worked example (a 10 mm cube in a body, a filling dome through a point, sewn with the 5 other faces and closed
  by `part.make_solid` into a 1139.34 mm³ solid) runs in `test_skills`.
- **GUI macro check (S8):** L5, 10 PASS.
- **Suites:** FreeCAD 1480 OK (0 skipped); host 647 OK.
- **`user.cfg`:** a prototype run of the example through `tools/freecadcmd-locked` with the real profile changed
  the real `user.cfg` md5 from `72dbc0147544d4c84e3660e0f75ed9b3` to `13a021ae97a2f2dfb8417d0f6fbd46ae`; later
  prototypes ran with `FREECAD_USER_HOME` in a temp dir. It was `13a021ae…` before and after the FreeCAD suite and
  the GUI check.
- Night decisions N1-N3 (L2) are still for the user to review.
- The chat try is the user's. Next is wave 9, BIM.

L7: 2026-12-20. User review of the night decisions: N1-N3 approved as logged ("Sí, aprobadas").
