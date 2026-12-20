# Built-in workbench coverage: action plan

This plan covers every built-in FreeCAD 26.3 workbench with MaxFCAgent tools, in waves ordered by the user. Each wave is its own feature with its own document (`odd/tasks/<wave>.md`), split into PRs of about 400 lines, each with tests, a GUI check and a skill.

## Specs

S1. **Organic modeling, verbatim from the chat agent (2026-12-16):** "Te soy 100% honesto con lo técnico: con las herramientas que tengo expuestas en maxfcagent hoy (solo pad, pocket, fillet, chamfer y sketches de líneas/arcos/círculos — sin Revolution, AdditiveLoft, AdditivePipe/Sweep, ni B-Splines/superficies), no se puede modelar una forma realmente orgánica ni realista (curvatura natural, asimetrías suaves, transición anatómica continua)." The user's reply, verbatim: "anotalo para encararlo mañana".

S2. **The user, verbatim:** "ok anota para mañana crear un plan de accion para implementar todas las funcionalidades de los workbenchs que trae por defecto freecad (veremos con que orden y prioridad)".

S3. **User decisions (2026-12-17):**
- Order, set by the user in the plan table: 1 PartDesign + Sketcher, 2 Spreadsheet, 3 Part, 4 CAM, 5 Measure + Material + Import/Mesh, 6 Assembly, 7 Draft, 8 Surface, 9 BIM, 10 FEM.
- Scope: "Exhaustivo". Each workbench is covered whole before the next one starts.
- Legacy workbenches: "No cubrirlos". Plot, OpenSCAD, Points, ReverseEngineering, Inspection and Robot are out of the plan.

## Conventions for every wave

- **Inventory first.** The first task of each wave lists every command of `Mod/<wb>` in the bundled 26.3 (from `InitGui.py`, the toolbars and the command registrations). That list is the wave's exhaustive scope. The feature lists below are only a starting point, written from knowledge of FreeCAD.
- **Core tools, not adapters.** Built-in workbenches get core tools under `freecad/maxfcagent/tools/`, with ids `<wb>.<feature>`. AGENT_API adapters remain for third-party workbenches.
- **Same contract as today:**
  - Every mutating call is one transaction (per-call rollback).
  - Results are validated against the shape, and refs are stable.
  - Every tool has a `describe` entry, an example and errors that tell the agent how to fix the call.
- **Checks:** test-first, then the host suite, the FreeCAD suite and a GUI macro through `tools/freecad-dev.py`.
- **Each wave ends with a skill** (`skills/<wb>.md`) that teaches the agent the workflow, plus a real try from the chat.

## Waves

| Wave | Workbench | Exhaustive scope (starting point) | Effort | Risk / dependencies |
|---|---|---|---|---|
| 1 | PartDesign + Sketcher | **PartDesign:** revolution, groove, additive/subtractive loft, pipe and helix, hole, additive/subtractive primitives, draft, thickness, mirrored, multitransform, scaled, datum plane/line/point, local coordinate system, shape binder and sub-shape binder, involute gear and sprocket. **Sketcher:** ellipse and its arc, hyperbola and parabola arcs, B-spline (control points and interpolated), polyline, slot, polygon, point, external geometry, construction mode, and the constraints angle, block, snell, internal alignment and equal arcs; sketch edits (trim, extend, split, offset, fillet). | XL (4-6 PRs) | Low: same pattern as pad and pocket. Delivers S1 first (revolution, loft, pipe, B-spline). |
| 2 | Spreadsheet + expressions | Sheets, cells (values, units, formulas), aliases, ranges, merge, styles, import/export CSV, and binding any property to an expression (`setExpression`) | M | Low |
| 3 | Part | Primitives (box, cylinder, sphere, cone, torus, tube, wedge, prism, helix, spiral, plane, circle, ellipse, polygon, point, line), boolean (cut, fuse, common, section, slice, split), extrude, revolve, loft, sweep, mirror, fillet, chamfer, offset 2D/3D, thickness, compound and its explode, check geometry, refine shape, ruled surface, shape from mesh, projection on surface, attachment | L | Low |
| 4 | CAM | Job (model, stock, setup sheet), tool library and controllers, operations (profile, pocket, face, adaptive, drilling, helix, engrave, V-carve, deburr, slot, thread milling, 3D surface, waterline), dressups (dogbone, tag, ramp, lead-in/out, boundary), simulation, post-processing to G-code | XL | **High:** G-code runs on a real machine. The tools only write files and never send them to a machine; the skill warns to check them in the simulator. Post-processors are bundled. |
| 5 | Measure + Material + Import/Mesh | **Measure:** distance, angle, length, area, volume, mass, centre of mass, inertia. **Material:** assign, read and edit materials and appearance. **Import/Export:** STEP, IGES, BREP, STL, 3MF, OBJ, glTF, DXF and SVG. **Mesh/MeshPart:** mesh from shape (tessellation settings), evaluate and repair, decimate, smooth, mesh boolean, mesh to shape, unwrap. | L | Low; writes files outside the document |
| 6 | Assembly | Assembly creation, insert part and link, every joint type (fixed, revolute, cylindrical, slider, ball, distance, parallel, perpendicular, angle, rack-pinion, screw, gears, belt), grounding, solve, simulation/motion, exploded views, BOM | XL | Medium: joint solver; a recent workbench whose API may still change |
| 7 | Draft | 2D objects (line, wire, fillet, arc, circle, ellipse, rectangle, polygon, B-spline, cubic Bézier, point, facebinder, shape string, text, label, dimensions, hatch), modifications (move, rotate, scale, mirror, offset, trim/extend, stretch, join, split, upgrade, downgrade, wire to B-spline, draft to sketch, clone), arrays (ortho, polar, circular, path, point, link arrays), working plane, layers, styles, annotation scales, DXF/SVG | XL | Low; many commands |
| 8 | Surface | Filling, sections, extend face, blend curve, curve on mesh, geom fill (boundary surfaces), sew and close into a solid | L | Medium: surfaces that do not close into solids. Completes S1 for freeform shapes. |
| 9 | BIM | Site, building, level, wall, structure, slab, window, door, roof, stairs, rebar, space, equipment, pipe, panel, frame, axis/grid, section plane, schedules, IFC import/export, 2D views | XL | IFC needs ifcopenshell. Niche: architecture. |
| 10 | FEM | Analysis, solid/shell/beam, constraints (fixed, force, pressure, displacement, temperature, contact, etc.), materials, mesh (Gmsh, Netgen), solvers (CalculiX, Elmer, Z88, Mystran), running and reading results, result filters | XL | Needs external `ccx` and `gmsh`; long runs |
| — | Legacy | Out of the plan (S3) | — | — |

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| W1 | S1, S2, S3 | Wave 1 feature doc (`odd/tasks/wave1-partdesign-sketcher.md`), then PRs | PRs #22-#42 |
| W2 | S2, S3 | Wave 2 feature doc (`odd/tasks/wave2-spreadsheet.md`): Spreadsheet, expressions, and VarSet (added by the user) | PRs #43-#49 |
| W3 | S2, S3 | Wave 3 feature doc (`odd/tasks/wave3-part.md`): 35 `part.*` tools and `skills/part.md` | PRs #50-#62 |
| W4 | S2, S3 | Wave 4 feature doc (`odd/tasks/wave4-cam.md`): 54 `cam.*` tools and `skills/cam.md`, files only (S4) | PRs #63-#71 |
| W5 | S2, S3 | Wave 5 feature doc (`odd/tasks/wave5-measure-material-io.md`): 41 tools (`measure.*`, `material.*`, `model.export`/`model.import`, `mesh.*`) and four skills | PRs #79-#87 |
| W6 | S2, S3 | Wave 6 feature doc (`odd/tasks/wave6-assembly.md`): 23 tools (`assembly.*`) and `skills/assembly.md` | PRs #89-#91 |
| W7 | S2, S3 | Wave 7 feature doc (`odd/tasks/wave7-draft.md`): 59 tools (`draft.*`) and `skills/draft.md` | PRs #92-#95 |
| W8 | S2, S3 | Wave 8 feature doc (`odd/tasks/wave8-surface.md`): 7 tools (`surface.*`) and `skills/surface.md` | PRs #96-#98 |
| W9 | S2, S3 | Wave 9 feature doc (`odd/tasks/wave9-bim.md`): 60 tools (`bim.*`) and `skills/bim.md` | PRs #99-#102 |
| W10 | S2, S3 | Wave 10 feature doc (`odd/tasks/wave10-fem.md`): 27 tools (`fem.*`) and `skills/fem.md` | PRs #104-#108, `feat/wave10-close` |

## Log

L1: The user's request is S2.
- A read-only explorer mapped the tools registered today: document.*, object.set/delete, shape.topology, selection.get, view.screenshot, sketch.create (line, circle, arc, rectangle; 15 constraint types plus lock), partdesign.{body, pad, pocket, fillet, chamfer, linear_pattern, polar_pattern}, techdraw.*, annotation.*, batch, describe, skill_reference, adapters.list.
- No adapters are installed.
- The workbenches in the bundled 26.3 `Mod/` are: Assembly, BIM, CAM, Draft, Fem, Import, Inspection, Material, Measure, Mesh, MeshPart, OpenSCAD, Part, PartDesign, Plot, Points, ReverseEngineering, Robot, Sketcher, Spreadsheet, Surface and TechDraw.

L2: The user set the order and scope in the plan table and chose exhaustive coverage without the legacy workbenches (S3).

L3: 2026-12-18. Wave 2 is done. The user added `App::VarSet` to it (wave 2 S4), which is not part of the Spreadsheet workbench. The wave delivered 17 core tools: `spreadsheet.*`, `expression.*` and `varset.*`, plus the skill `skills/spreadsheet.md`. The chat try is the user's. Next is wave 3, Part.

L4: 2026-12-18. Wave 3 is done: 35 `part.*` tools and `skills/part.md` (PRs #50-#62, main `a45ade3`). The chat try is the user's. Wave 4 (CAM) starts on the user's "sigamos".

L5: 2026-12-18. Wave 4 is done: 54 `cam.*` tools that only write files and load only bundled post-processors and tool shapes, plus `skills/cam.md`. Its high-risk slice (#64) had an independent verify and an escalated native review. The chat try is the user's. Next is wave 5: Measure, Material and Import/Mesh.

L6: 2026-12-19. Between waves, three features merged to main:
- minor follow-ups (#72-#74);
- the Params VarSet default, `skills/varset.md` and sketch constraint binding (#75, #76);
- small follow-ups 2 (#77, #78).

The user then tried waves 2-4 and the Params default from the chat: "Ya probe, todo ok, sigugamos con el 5". Wave 5 starts: Measure, Material and Import/Mesh.

L7: 2026-12-19. Wave 5 is done: 41 tools (8 `measure.*`, 8 `material.*`, `model.export` and `model.import`, 23
`mesh.*`; mesh to shape stays `part.from_mesh`), plus `skills/measure.md`, `material.md`, `import-export.md` and
`mesh.md` (PRs #79-#86). The material-card and file-writing slices (#83, #84) had an independent verify and an
escalated review. The GUI macro check passed: appearance, glTF and screenshot (wave 5 L7). The chat try is the
user's. Next is wave 6, Assembly.

L8: 2026-12-19. Wave 6 is done: 23 `assembly.*` tools (9 for the assembly, components, grounding and solve, 3 for
the 13 joint types, 5 for BOM, snapshots and ASMT export, 6 GUI-only for exploded views and simulation), plus
`skills/assembly.md` (PRs #89, #90, `feat/wave6-motion`). The GUI macro check passed (wave 6 L6). Video export is
out of scope. The chat try is the user's. Next is wave 7, Draft.

L9: 2026-12-19. Wave 7 is done: 59 `draft.*` tools (12 for 2D objects, 10 for annotations, 12 for modifications,
7 for conversions with trim and extend, 7 for arrays, 11 for layers, groups, the working plane, the GUI-only styles
and the SVG export), plus `skills/draft.md` (PRs #92-#94, `feat/wave7-close`). The GUI macro check passed (wave 7
L6). DXF stays with `model.export`. The chat try is the user's. Next is wave 8, Surface.

L10: 2026-12-20. Wave 8 is done: 7 `surface.*` tools (3 for filling, geom fill and sections, 3 for extend, blend
curve and cut, 1 for sewing), plus `skills/surface.md` (PRs #96-#97, `feat/wave8-close`). Curve on mesh reuses
wave 5's `mesh.curve_on_mesh` and closing into a solid wave 3's `part.make_solid`. The GUI macro check passed
(wave 8 L5). Night decisions N1-N3 are for the user to review. The chat try is the user's. Next is wave 9, BIM.

L11: 2026-12-20. Wave 9 is done: 60 `bim.*` tools (11 for the spatial structure and axes, 8 for walls, windows and
doors, 8 for structure and rebar, 9 for roofs, stairs, spaces and equipment, 9 for pipes, panels, frames, trusses and
fences, 9 for materials, IFC data, checks, schedules and reports, 6 for IFC and 2D views), plus `skills/bim.md` (PRs
#99-#101, `feat/wave9-close`). The GUI macro check (wave 9 L10) passed 17 checks and failed 2: `bim.ifc_import`
fails on files with an IfcGrid, and in the GUI even on a plain wall-and-window file; IFC export works. Night
decisions N1-N39 are for the user to review. The chat try is the user's. Next is wave 10, FEM.

L12: 2026-12-20. Wave 10 is done: 27 `fem.*` tools (4 for the analysis, materials, vacuum permittivity and element
geometry, 4 constraint families covering 28 types, 7 for Gmsh and Netgen meshes, refinements and mesh utilities, 4
for solvers, equations, the solver programs and writing input, 3 for asynchronous runs, 5 for results, values,
filters, purge and export), plus `skills/fem.md` (PRs #104-#107, `feat/wave10-results`, `feat/wave10-close`).
CalculiX and Gmsh ship with FreeCAD; Elmer, Z88, Mystran (with pyNastran) and Netgen's Python module are detected
and give a clear error when missing. The GUI macro check (wave 10 L20) passed 59 checks, including a CalculiX run
under the GUI's event loop and Elmer's loader with a fake Elmer. The chat try is the user's. Wave 10 is the last
wave of the plan.
