# TechDraw tools

This feature adds core `techdraw.*` tools so an agent can draw a part: pages, views, projection groups, dimensions, sections, texts, balloons and export. It is on branch `feat/techdraw`, which starts from `main` at `801b02f`. TechDraw ships with FreeCAD, so the tools are core (`freecad/maxfcagent/tools/`), not an adapter.

## Specs

S1. **User request, verbatim:** "Empecemo por Techdraw".

S2. **Scope, from the form the user submitted.** The answer to "¿Qué herramientas entran en la primera pasada?" chose all seven options:
- "Página con plantilla (A4/A3, ISO/ASME, orientación)"
- "Vista simple de un objeto (dirección, escala, posición)"
- "Grupo de proyección (frente/planta/lateral, 1er/3er diedro)"
- "Cotas (distancia X/Y/total, radio, diámetro, ángulo)"
- "Vista de corte"
- "Textos y globos"
- "Exportar la página"

S3. **Edge references, as the user chose them.** For "¿Cómo referencia el agente las aristas al acotar?" the answer was: "Por arista del sólido 3D (Edge7 del Body); la herramienta la mapea a la arista proyectada — recomendado, el agente ya conoce esas aristas".
- A reference to a 3D edge or vertex that is not visible in the view is an error. The error names the view and the edges that are visible.

S4. **Export formats, as the user chose them.** "PDF (solo con GUI; el chat corre dentro de FreeCAD, así que normalmente está)" and "DXF (anda también headless)". SVG is out of scope.
- PDF without the GUI is a `gui_required` error, like `view.screenshot`.

S5. **Skill, as the user chose it.** "Agregar una skill techdraw.md con el flujo de trabajo (como partdesign.md)": yes.

## Spike evidence (FreeCAD 26.3, headless, `/tmp/td2`)

- Templates live under `Mod/TechDraw/Templates/`.
  - `ISO/`: A0-A4, Landscape and Portrait. The variants are `ISO5457_advanced`, `ISO5457_minimal`, `ISO5457_notitleblock` and `blank`.
  - `ASME/`: ANSI A-E and Arch.
  - The root has `Default_Template_A4_Landscape.svg`.
  - `Template.EditableTexts` holds the title-block fields (title, creator, scale, ...).
- `DrawViewPart`, `DrawProjGroup` (`ProjectionType` is `First angle` / `Third angle` / `Default`), `DrawViewSection`, `DrawViewAnnotation`, `DrawViewBalloon` and `DrawViewDimension` all recompute cleanly headless.
- Dimensions:
  - `References3D` with `MeasureType="Projected"` works for distances.
  - It fails for radius and diameter ("can not get arc points") and gives NaN for angle.
  - So a 3D edge is mapped to the view's 2D edge (`getEdgeByIndex`), and `References2D` is used.
  - View 2D coordinates are unscaled and centred.
  - `projectPoint(p)` gives the unscaled projection, and the centring offset is the projected source centre.
- The dimension text uses the locale's decimal comma, so read `getRawValue()` instead.
- `TechDraw.writeDXFPage(page, path)` works headless.
  - PDF needs `TechDrawGui.exportPageAsPdf` (GUI only).
  - There is no `writeSVGPage`.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2 (page, view, projection group) | Inline, test-first | 20cabe8 |
| T2 | S2 (dimensions), S3 | Worker, test-first (tests written by the parent) | see L6 |
| T3 | S2 (section, texts, balloons), S3 | Worker, test-first | 1182dac |
| T4 | S2 (export), S4 | Worker, test-first; PDF checked in the GUI | c09b1cc |
| T5 | S5 | Skill and docs | see L9 |
| T6 | L13 advisories | Inline, test-first | bd6011e |
| T7 | S3 (curves) | Worker, spike then test-first | see L16 |

## Log

L1: The user's original request, verbatim: "Empecemo por Techdraw".

L2: The user submitted the scope form. `tools` = page, view, projgroup, dims, section, annot, export; `dimref` = 3d; `export` = pdf, dxf; `skill` = true; `notes` = empty.

L3: T1 implemented test-first (RED: 10 errors, unknown tool). `techdraw.page`, `techdraw.view` and `techdraw.projection_group` are in `freecad/maxfcagent/tools/techdraw.py`, with tests in `tests/freecad/test_techdraw.py`. FreeCAD 26.3 ships ISO portrait only in A4.

L4: The T2 design comes from spikes `/tmp/td2/spike3.py` and `/tmp/td2/spike4.py`.
- **Edge mapping:**
  - Recompute the view first.
  - View 2D coordinates follow `view.projectPoint(p) - view.projectPoint(view.getGeometricCenter())`. They are unscaled, even at `Scale` 2, and Y is not inverted.
  - `getEdgeByIndex(i)` and `getVertexByIndex(j)` index only visible geometry; hidden edges are not computed.
  - A circle's centre appears as a 2D vertex.
  - Match a 3D edge by its projected endpoints and midpoint, or by centre and radius for circles.
  - A 3D vertex matches a 2D vertex by its point.
- **Native measurements on 2D references:**
  - Diameter on a circle gives 8.
  - Angle between two lines gives 90.
  - Distance between two vertices gives 20.
  - Line-to-line DistanceX gives 40.
  - Line-to-circle DistanceX gives 26, the nearest point, so a circle paired with another ref is mapped to its centre vertex instead.
- **Value:** `getRawValue()`, after `dim.recompute()` inside the tool.
- **Default dimension X/Y:** 0, the view centre.

L5: T1 committed as `20cabe8`.
- Host suite: 631 OK.
- FreeCAD suite: 265 tests. The only errors were the 10 RED T2 tests, now moved to `tests/freecad/test_techdraw_dimension.py`.
- The context backstop fired, so T2 and T4 went to two parallel workers with disjoint surfaces. T4 is in a new module, `tools/techdraw_export.py`.
- T4 refuses to overwrite an existing file unless `overwrite` is true. This keeps an export from silently replacing a user's file.

L6: T4 is committed as `c09b1cc`. The parent added an mtime check: an overwritten file left unchanged is an error. The 7 export tests pass. The PDF branch is still to be checked in the GUI.

T2 is done by its worker. All 11 parent-written tests pass unchanged. Suites: host 631 OK, FreeCAD 273 OK.
- **Matching:** lines match by endpoints, with the midpoint on the 2D edge. Circles and arcs match by centre and radius. The tolerance is 1e-4 mm.
- **Known gap:** curves that are not lines or circles (B-splines, and circles seen at an angle, which project as ellipses) are not covered by any test. Closed non-circular edges never match.

L7: T3 was done by a worker and committed as `1182dac`.
- 12 tests were added; their RED was observed as unknown tool.
- The worker found that left and right views left XDirection along the view direction. The parent fixed it test-first (RED: 3 failures). XDirection is now Z × direction, so Z stays up.
- Suites: host 631 OK, FreeCAD 287 OK.

L8: The GUI check ran `/tmp/td2/gui_check.FCMacro` through `tools/freecad-dev.py`.
- **First run:** `techdraw.dimension` failed with "visible edges of Body: none". With the GUI up, HLR runs in a Qt worker thread.
  - Fixed in `6602027`, which waits for the thread pool and then delivers only the FutureCallOut events. Risk items 4 and 6 apply, so it gets an independent verify plus an escalated native review.
- **Second run:** all tools worked and the PDF (30 KB) and DXF were written. The rendered PDF showed every dimension text at the view centre, overlapping.
  - Dimension text now goes outside the drawing by default (8 mm on the page), and new `x`/`y` params let the agent place it.
  - Dimension X/Y are page mm from the view centre, with +Y up: the unscaled 2D point times the scale. Source: QGIViewDimension `setPosFromCenter(x, -y)` without scaling.
  - Two tests were added. They were written after the code, so no RED was observed.
- **Third run:** the PDF reads correctly.
  - The texts 100, 8, Ø8 and 20 sit outside the views.
  - The balloon arrow lands on the top edge.
  - Section A-A is hatched, with the hole cut.
  - The right view sits to the left of the front view, as first angle projection places it.

L9: Dimension placement is committed as `fbc31e8`, and T5 (skill `techdraw.md` and the `skill_reference` hint) as `7f0e6ae`. Suites: host 631 OK, FreeCAD 289 OK.
- The verify of `6602027` (items 4 and 6) is running.
- The escalated native review of `6602027` is pending.

L10: The independent verify of `6602027` checked four items.
- **Pass:** re-entrancy (only FutureCallOut events are delivered, and the bridge dispatches through QTimer events) and hang (the wait is bounded at 60 s, and the timeout aborts the transaction).
- **Fail: stale geometry.** `DrawViewPart::execute` skips a recompute while an earlier HLR result is pending. Two recomputes before delivery therefore mapped the older geometry.
- **Advisory:** other views' pending HLR results now land inside the tool's transaction.
- **Fix:** drain before and after the recompute.
  - The spy test went RED, then GREEN.
  - A GUI macro (`/tmp/td2/stale.FCMacro`) changed the pad length twice before dimensioning, giving 20, 24 and 36 as expected.
  - Suites: host 631 OK, FreeCAD 290 OK.

L11: The escalated native review of `1182dac..502e11e` was approved, and its authority burned.
- **Lineage:** `review-e2dc71e38caf923a`.
- **Lenses:** resilience and reliability.
- **Advisories:** five non-blocking findings.
  - **R3-001:** a partial `x` or `y` puts the other coordinate at 0 instead of the computed default.
  - **R3-002 and R4-global-pool-wait:** the global pool wait covers unrelated tasks, so the GUI can freeze for up to about 120 s across the two drains, with a misleading message.
  - **R3-003:** the GUI timeout branch has no test.
  - **R3-004:** several placement branches have no position test.

L12: The user chose "Sí, una pasada corta ahora (Recomendado)" for the advisories, and "Push + 1 PR, merge si el CI da verde" for delivery.

The advisories pass was test-first. RED was observed for R3-001, the shared budget and the timeout message.
- **R3-001:** a missing `x` or `y` keeps its computed default.
- **R3-002 and R4:** Python cannot reach the view's own future, so the wait stays on the global pool.
  - Now one 60 s budget covers the whole call, instead of 60 s per wait.
  - The timeout message names background work in FreeCAD.
- **R3-003:** a faked GUI (FreeCAD.GuiUp, PySide.QtCore) tests FutureCallOut-only delivery, the shared budget, and that a timeout gives `execution_error` with the snapshot unchanged.
- **R3-004:** the placement branches have position tests: above, right, aligned, and the centred fallback.
- **Results:** host 631 OK, FreeCAD 294 OK. The GUI macros still give 20, 24 and 36, and the A3 drawing.

L13: The escalated native review of `8247805..97b1dd0` was approved, and its authority burned.
- **Lineage:** `review-b949fad7e5381414`.
- **Advisories:** four non-blocking findings, kept for later work.
  - **R3-001:** a timeout on the second wait, after the recompute, has no test.
  - **R3-002:** the fake GUI is restored through `addCleanup`, which runs after `DocTestCase.tearDown`.
  - **R3-003:** the `max(0, ...)` clamp, which keeps a negative wait from becoming infinite, has no test.
  - **R3-004:** `_text_position` now runs even when both `x` and `y` are given.

The user's delivery decision: push, one PR, merge if CI is green.

L14: User, verbatim: "vamos con los pendiente y additions". This covers two pending items: the four L13 advisories (T6), and dimensioning edges that are neither lines nor circles (T7: B-splines, and circles seen at an angle, which project as ellipses). The two additions, `overwrite` on export and `x`/`y` on dimensions, already shipped.

L15: T6 is on branch `fix/techdraw-followups`.
- **R3-004:** `_text_position` is skipped when both `x` and `y` are given. RED, then GREEN.
- **R3-001:** a test times out the second wait, after the recompute, and checks the snapshot is unchanged.
- **R3-003:** a test drives a spent budget and asserts `waitForDone` gets 0.
- **R3-002:** the fake GUI is restored in `tearDown`, before `DocTestCase` closes the document.
- R3-001 and R3-003 add coverage only; their code already behaved.
- The focused file passes, 21 OK.

L16: T7 was done by a worker. Spike in `/tmp/td7`.
- **How curves come out:** HLR draws a circle seen at an angle as 2-3 ellipse arcs, and a B-spline as one or more 2D B-spline pieces. Projections are exact (≤1e-14 mm).
- **Fallback for curves:** the existing line and circle rules run first. A curved 3D edge then maps when a set of 2D pieces lies on its projection, chains end to end, and covers 7 projected samples.
- **What TechDraw measures:**
  - Paired with a vertex, line or circle, a curved edge is measured to its nearest point.
  - Alone, a curved edge measures 0 or gives Invalid.
  - Radius and diameter of an ellipse are wrong (3.155 for a true 4), so these are refused with `invalid_params` and a hint.
  - Curve-to-curve pairs were not spiked, so they are refused.
- **RED:** 4 failures, the false not-visible error among them.
- **GREEN:** the focused file passes, 25 OK. Suites: host 631 OK, FreeCAD 301 OK.
- **Parent GUI re-run:** the stale macro still gives 20, 24 and 36, and the A3 drawing gives 100, 8, Ø8 and 20.

L17: Real use from the FreeCAD chat (the Antigravity agent, part Body001 at x 40..120 with a 2 mm fillet). `techdraw.dimension` failed in every view but Front with "visible edges of Body001: none", so the drawing got only 2 of its dimensions.
- **Root cause, found by a worker:**
  - TechDraw centres a view on the exact, mesh-free optimal bounding box of its sources, in the view's axes.
  - `getGeometricCenter()` measures the live shape, which in the GUI carries its display mesh. On curved faces it is off by about 0.006 mm, beyond the 1e-4 mm tolerance.
- **Fix:** `_Projection` computes TechDraw's centre itself.
- **Error messages:**
  - A view with no edges now says it has no drawn geometry yet.
  - When nothing maps, the error says how many edges the view draws.
- **RED:** 3 failures on a tessellated plate with a fillet. **GREEN:** 28 OK.
- **Suites:** host 631 OK, FreeCAD 304 OK.
- **GUI macros:** stale gives 20, 24 and 36. gui_check gives 100, 8, Ø8 and 20. The fillet macro gives Front 80, Top 80 and Ø10, Left 50, and iso 65.32.
