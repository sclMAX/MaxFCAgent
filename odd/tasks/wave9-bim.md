# Wave 9: BIM

This wave covers the wave 9 row of `odd/tasks/workbench-coverage.md`, exhaustively, for the bundled FreeCAD 26.3. It follows that plan's conventions:
- core tools named `bim.<feature>`;
- one transaction per mutating call;
- test-first;
- a GUI macro check;
- the wave ends with a skill.

Branches are `feat/wave9-*`, with one PR of about 400 lines per slice. Stacked PRs are retargeted to `main` before their base branch is deleted (wave 6 lesson).

## Specs

- **S1 — scope (plan row, verbatim):** "Site, building, level, wall, structure, slab, window, door, roof, stairs, rebar, space, equipment, pipe, panel, frame, axis/grid, section plane, schedules, IFC import/export, 2D views"
  - The inventory (L2) widens this to every command it lists: project, building part, project setup, add/remove components, axis system, structural system, curtain wall, join walls, cut plane, debase, column, beam, profile, precast, railing, covering, space boundaries, generic component, reference, pipe connector, panel cut and sheet, nesting, truss, fence, materials and multimaterials, IFC type, properties and classification, report (SQL), check, section SVG and the TechDraw Arch view.
  - Commands that are out of scope, or covered by tools of earlier waves, are listed in L2 with the reason.
- **S2 — the user's rules for this night (verbatim):** new scope doubts: "Elegir la opción recomendada y anotarla (recomendado)". Each such choice is logged in L2 as "Night decision (recommended option), for the user to review". The accepted defaults:
  - Rebar only from Arch (no Reinforcement addon).
  - GUI-needed parts refuse headless with GUI_REQUIRED (the `gui_required` error code), and the document is unchanged.
  - Interactive commands get a non-interactive equivalent that takes references, points and numbers.
  - Schedules go through Spreadsheet.
  - IFC: "Import/export IFC clásico (recomendado)": import a .ifc into BIM objects and export the model to .ifc with the wave 5 safe-write rules. NativeIFC is out.
- **S3 — spatial structure:**
  - Project, site, building, level (`BuildingPart` with IfcType "Building Storey") and the generic building part with any IfcType.
  - Adding and removing children and components (`Arch.addComponents`, `Arch.removeComponents`): hosting in the hierarchy, additions and subtractions.
  - Project setup, the non-interactive equivalent of `BIM_ProjectManager` (night decision N7): a project, site, building and N levels of a given height, with an optional axis grid.
  - Axis, axis system and the Arch grid (rows, columns, sizes).
- **S4 — walls:**
  - Wall from a line, wire or sketch, or from a length without a base, with width, height, alignment and offset.
  - Join walls (`Arch.joinWalls`, `Arch_MergeWalls`), curtain wall on a line, cut plane (`ArchCutPlane.cutComponentwithPlane`) and debase.
- **S5 — windows and doors:**
  - Windows and doors from the 11 presets (`ArchWindowPresets`) or from a closed sketch or wire with window parts, hosted in walls (`Hosts`), so the wall gets the opening.
  - A tool lists the presets and their parameters. Zero part sizes are refused up front (L2).
- **S6 — structure and slab:**
  - Column (no base, from a section), beam between two points (night decision N3) and slab from a closed profile (IfcType "Slab").
  - Structure from any base or face reference and a height; profile (the bundled profile library) and precast elements.
  - Structural system (structures repeated on axes).
- **S7 — rebar, user decision (verbatim):** "rebar only from Arch (no Reinforcement addon)".
  - `Arch.makeRebar` in a host structure, from a Draft wire or a sketch attached to a face, with diameter, amount and offset. The result reports the bar count and spacing.
- **S8 — building elements:**
  - Roof on a closed wire (angles, runs, thickness, overhang per edge), stairs (no base or on a line) and railing.
  - Covering on a face or a closed profile; space from a solid or from boundary faces, with adding and removing boundaries.
  - Equipment from a shape or mesh, generic component (convert any object, clone a component) and reference to a part of another `.FCStd` file.
- **S9 — systems, panels and frames:**
  - Pipe on a line or wire or by length, and pipe connector between two pipes.
  - Panel (by size or from a closed profile), panel cut, panel sheet and nesting of panel cuts into sheets.
  - Frame (a profile along a wire), truss on a line and fence (section, post, path).
- **S10 — materials and IFC data:**
  - Arch materials and multimaterials (layered walls), assigned to BIM objects (night decision N8).
  - IFC type and predefined type, the force-brep flag, IFC properties and classification: the non-interactive equivalents of `BIM_IfcElements`, `BIM_IfcProperties`, `BIM_IfcQuantities` and `BIM_Classification`.
  - Check (`Arch.check`, plus the `BIM_Preflight` tests that need no GUI; night decision N7).
- **S11 — schedules, user decision (verbatim):** "schedules go through Spreadsheet".
  - `Arch.makeSchedule` with operation, value, unit, objects and filter rows; its result is a `Spreadsheet::Sheet` (`CreateSpreadsheet`), which the wave 2 `spreadsheet.*` tools then read, format and export.
  - The SQL report (`Arch.makeReport`, target spreadsheet) and a read-only query (`Arch.select`).
- **S12 — IFC import/export, user decision (verbatim):** "Import/export IFC clásico (recomendado)".
  - Export the model, or chosen objects, to `.ifc` with the classic exporter (`importers.exportIFC.export`), through the wave 5 safe-write rules (`safe_write.check_target`, `write_atomic`).
  - Import a `.ifc` into BIM objects with the classic importer (`importers.importIFC.insert`), sequentially (night decision N1).
  - Neither tool writes user preferences: both pass an explicit preferences dict (night decision N2). NativeIFC (`nativeifc`, `IFC_*` commands) is out.
- **S13 — section planes and 2D views:**
  - Section plane on a list of objects with a placement.
  - Its 2D view as a Draft Shape2DView (reusing `draft.shape2dview` if it accepts the plane; N9), as an SVG file (`ArchSectionPlane.getSVG`, safe-write) and as a TechDraw Arch view (`TechDraw::DrawViewArch`) on a `techdraw.page`.
  - The BIM drawing view container (`Arch.make2DDrawing`, `BIM_DrawingView`).
  - SVG render modes that need Coin (`getCoinSVG` refuses without the GUI) are refused headless with `gui_required` (S2).
- **S14 — skill and checks:**
  - The wave ends with `skills/bim.md`, with a worked example: a project with a level, walls with a window and a door, a slab, a schedule in a Spreadsheet and an IFC round trip.
  - A GUI macro check covers the view providers, the GUI-only parts and the section plane display.
  - The chat try is the user's.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T0 | — | Inline: inventory and probe (L2) and this document. The parent registers the empty modules `bim_spatial`, `bim_walls`, `bim_structure`, `bim_building`, `bim_systems`, `bim_data` and `bim_ifc` in `tools/__init__.py`. | `feat/wave9-inventory` |
| T1 | S2, S3 | Worker. `tools/bim_common.py`, the shared helpers (object and sub-element references, points and placement input, recomputing the sources before chaining, the result report with IfcType and shape validity, the `level`/host parenting, the `gui_required` refusal), plus `tools/bim_spatial.py` (`bim.project`, `bim.site`, `bim.building`, `bim.level`, `bim.building_part`, `bim.project_setup`, `bim.add`, `bim.remove`, `bim.axis`, `bim.axis_system`, `bim.grid`) and their tests. | `feat/wave9-inventory` |
| T2 | S4, S5 | Worker, after T1. `tools/bim_walls.py` (`bim.wall`, `bim.join_walls`, `bim.curtain_wall`, `bim.cut_plane`, `bim.debase`, `bim.window`, `bim.door`, `bim.window_presets`) and its tests. | `feat/wave9-elements` |
| T3 | S6, S7 | Worker, after T1. `tools/bim_structure.py` (`bim.column`, `bim.beam`, `bim.slab`, `bim.structure`, `bim.profile`, `bim.precast`, `bim.structural_system`, `bim.rebar`) and its tests. | `feat/wave9-elements` |
| T4 | S8 | Worker, after T1. `tools/bim_building.py` (`bim.roof`, `bim.stairs`, `bim.railing`, `bim.covering`, `bim.space`, `bim.space_boundaries`, `bim.equipment`, `bim.component`, `bim.reference`) and its tests. | `feat/wave9-elements` |
| T5 | S9 | Worker, after T1. `tools/bim_systems.py` (`bim.pipe`, `bim.pipe_connector`, `bim.panel`, `bim.panel_cut`, `bim.panel_sheet`, `bim.nest`, `bim.frame`, `bim.truss`, `bim.fence`) and its tests. | `feat/wave9-systems-data` |
| T6 | S10, S11 | Worker, after T1. `tools/bim_data.py` (`bim.material`, `bim.multi_material`, `bim.ifc_type`, `bim.ifc_properties`, `bim.classification`, `bim.check`, `bim.schedule`, `bim.report`, `bim.query`) and its tests. | `feat/wave9-systems-data` |
| T7 | S12, S13 | Worker, after T1. `tools/bim_ifc.py` (`bim.ifc_export`, `bim.ifc_import`, `bim.section_plane`, `bim.section_svg`, `bim.techdraw_view`, `bim.drawing_view`) and its tests, including an IFC round trip and the safe-write refusals. | `feat/wave9-systems-data` |
| T8 | S14 | Worker. `skills/bim.md`, the GUI macro and the closing log. | `feat/wave9-close` |

## Log

L1: 2026-12-19. The user said: "SI arranca la 8 luego la 9, define las dudas que tengas, asi me puedo ir a dormir, tu implementa todo, luego commit push y merge y al terminar apaga la pc". For new scope doubts the user chose: "Elegir la opción recomendada y anotarla (recomendado)". The accepted defaults: rebar only from Arch (no Reinforcement addon); GUI-needed parts refuse headless with GUI_REQUIRED; interactive commands get a non-interactive equivalent; schedules go through Spreadsheet. For IFC the user chose: "Import/export IFC clásico (recomendado)" (S2). Wave 9, BIM, starts after wave 8.

L2: 2026-12-19. T0 inventoried the bundled 26.3 `Mod/BIM` by reading its code and probed it headless, with an isolated profile (`/tmp/w9t0/probe.py`, `probe2.py`, `probe3.py`).
- **Module:** `InitGui.py` builds the toolbars (drafting, snap, 3D/BIM, annotation, modify, manage) and menus from `bimcommands/Bim*.py` and `Arch*.py`. They register 148 commands: 18 are drop-down groups (`*Tools`), 9 are `BIM_Nudge_*` and 7 are NativeIFC `IFC_*`. The toolbars also show about 40 Draft commands (wave 7). `Init.py` registers `importers.exportIFC` for `.ifc` export but `nativeifc.ifc_import` for `.ifc` import; the classic `importers.importIFC` is only reachable by calling it.
- **Headless API:** `Arch.make*` in `Arch.py` (`makeWall`, `makeStructure`, `makeWindow`, `makeWindowPreset`, `makeRoof`, `makeStairs`, `makeRailing`, `makeRebar`, `makeSpace`, `makeEquipment`, `makePipe`, `makePipeConnector`, `makePanel`, `makePanelCut`, `makePanelSheet`, `makeFrame`, `makeTruss`, `makeFence`, `makeCurtainWall`, `makeCovering`, `makeProfile`, `makeAxis`, `makeAxisSystem`, `makeGrid`, `makeStructuralSystem`, `makeSite`, `makeBuilding`, `makeFloor`, `makeBuildingPart`, `makeProject`, `makeSectionPlane`, `make2DDrawing`, `makeSchedule`, `makeReport`, `makeMaterial`, `makeMultiMaterial`, `makeReference`, `joinWalls`, `debaseWall`, `placeAlongEdge`), `ArchCommands.py` (`addComponents`, `removeComponents`, `makeComponent`, `cloneComponent`, `check`, `meshToShape`, `survey`, `makeIfcSpreadsheet`), `ArchSql.py` (`Arch.select`), `ArchPrecast.makePrecast`, `ArchCutPlane.cutComponentwithPlane`, `ArchNesting.Nester` and `ArchSectionPlane.getSVG`. `import Arch` works in freecadcmd (`GuiUp` 0); `import bimcommands.BimWall` fails there (ImportError, GUI).
- **Probe, headless (every object recomputed after its sources; the document ends with no invalid object; undo of a created wall works):**
  - OK, valid solid: wall from a Draft line, from an L wire (align Center), from a sketch and with no base (length); the 4 m wall is 2.4e9 mm³.
  - OK: window preset "Open 1-pane" hosted in the wall (`Hosts`): the wall loses 2.4e8 mm³. Door preset "Simple door" hosted: the wall loses 3.78e8 mm³. 10 of the 11 presets make a valid shape (IfcType Window or Door); "Opening only" makes a null shape (IfcType "Opening Element"). A window from a closed sketch with `WindowParts` is valid.
  - FAIL: `makeWindowPreset` with h3, w1 or w2 = 0 returns `None` ("Width, Height, H1, H2, W1 and W2 parameters cannot be zero. Aborting"). `makeWindow` with no base gives a null shape.
  - OK, valid solid: column (no base, IfcType Column), slab from a Draft rectangle (`IfcType = "Slab"`), structure from an HEA100 profile, beam between two points with `placeAlongEdge` (IfcType Beam), structural system on two axes.
  - FAIL: structure on a Draft line with width and height gives a null shape ("Column has an invalid shape"); a profile base with a line as `Tool` gives only the flat profile (volume 0). T3 confirms the second.
  - OK, valid: roof on a rectangle (4 edges at 30°), stairs with no base (14 steps) and on a line, rebar in a column from a Draft wire (4 bars) and from a sketch attached to its Face6 (`AttachmentSupport`, not `Support`, in 26.3; spacing 1475 mm), space from a box (area 9 m²) and from a slab face, equipment from a Part box (IfcType Furniture by default), two pipes and their connector, pipe by length, panel by size and from a rectangle, panel cut (edges) and panel sheet, frame of an HEA100 along a wire, curtain wall on a line (5 solids), truss on a line (10 solids), fence (161 solids), covering on a slab face (`(obj, "Face6")`, not a list) and on a rectangle, generic component, clone of a component, reference (empty), Arch grid once `Width` and `Height` are set (12 faces; with only rows and columns it is null), axis (4 axes, distances 0/3000/3000/3000), axis system (no shape).
  - OK: material and multimaterial on walls (`MaterialContainer`); a multimaterial wall gives one solid per layer. `Arch.removeComponents([box], wall)` subtracts the box (1.5e9 → 1.45e9 mm³). `ArchCutPlane.cutComponentwithPlane(wall, face, 0)` halves the wall with a `Part.Face`, not a `(obj, sub)` tuple.
  - OK: site, building and two levels (`App::GeometryPython`, IfcType "Building Storey"); project. The site has a null shape without terrain. A column added to a level at z 3000 keeps its own placement (z 0): children are placed in global coordinates (N5).
  - OK: section plane on walls and a column, `ArchSectionPlane.getSVG` "Wireframe" (1906 characters), Draft Shape2DView of the section plane (`Cutfaces`, 6 faces), `TechDraw::DrawViewArch` on a page (symbol of 2046 characters).
  - OK: schedule with rows "Walls" (`count`, `IfcType:Wall`) and "Wall volume" (`Shape.Volume`, `m^3`) and `CreateSpreadsheet` gives a `Result` sheet: A1..C1 the headers, B2 = 2, B3 = 1.2, C3 "m^3". The row titles are `Operation` (there is no `Description`).
  - OK: report (`Statements`, `Target` sheet "ReportResult"), `Arch.select("SELECT Label FROM document WHERE IfcType = 'Wall'")` returns the labels, `Arch.check` returns `[]` for valid walls, `Arch.meshToShape`, `ArchPrecast.makePrecast` and `ArchNesting.Nester` exist.
  - FAIL: `Arch.makeIfcSpreadsheet(window)` returns `None` ("The object does not have an IfcProperties attribute").
- **IFC round trip:**
  - ifcopenshell 0.9.0post1 is bundled. The classic exporter `exportIFC.export([site], path, preferences=exportIFC.getPreferences())` writes a valid IFC4 file (16101 bytes, metre units): IfcSite, IfcBuilding, 2 IfcBuildingStorey, IfcWall, IfcWindow, IfcDoor, 2 IfcOpeningElement, IfcSlab and IfcColumn. It writes straight to the given path.
  - FAIL: the classic import (`importIFC.insert`, and the `importIFCmulticore` path it takes by default, since `MULTICORE` is `max(1, …)`) fails: "'settings' object has no attribute 'USE_BREP_DATA'". It was written for ifcopenshell 0.7; 0.8 replaced that setting with `ITERATOR_OUTPUT = SERIALIZED`, which only `nativeifc` handles.
  - OK with a shim: inside a context manager that maps `USE_BREP_DATA` to `ITERATOR_OUTPUT = SERIALIZED` on `ifcopenshell.geom.settings` and restores it afterwards, `importIFC.insert(path, doc, preferences={…, "MULTICORE": 0})` imports 15 objects with no invalid one: Project, Site, Building, 2 Building Storeys, Wall, Slab, Column, Window, Door and 5 `Part::Feature` bodies. The imported wall keeps its openings (1.782e9 mm³, the same as exported). The multicore path still fails with the shim ("in method 'file_by_id', argument 2 of type 'int'").
- **Overlap with existing tools (no new `bim.*` tool; the skill names them):**
  - The Draft commands of the BIM toolbars (lines, wires, arcs, splines, dimensions, text, label, hatch, move, rotate, scale, mirror, offset, join, split, stretch, upgrade, downgrade, arrays, clone, layers, working plane, shape2dview) and `BIM_DimensionAligned/Horizontal/Vertical`, `BIM_Text`, `BIM_Leader`, `BIM_Clone`, `BIM_Copy`, `BIM_SimpleCopy`, `BIM_Unclone`, `BIM_LinkMake`, `BIM_Offset2D`, `BIM_Trimex`, `BIM_Layers`, `BIM_Ungroup`, `BIM_SetWP*`: wave 7 `draft.*`.
  - `BIM_Fuse`, `BIM_Cut`, `BIM_Common`, `BIM_Compound`, `BIM_Glue`, `BIM_Extrude`, `BIM_ExtrudeFace`, `BIM_Box`, `BIM_Sketch`, `BIM_Rewire`: wave 3 `part.*` and `sketch.*`.
  - `Arch_MeshToShape`, `Arch_SplitMesh`, `Arch_RemoveShape`, `Arch_CloseHoles`: wave 3 `part.from_mesh` and wave 5 `mesh.*`.
  - `BIM_TDPage`: `techdraw.page`. `Arch_Survey` (clicking edges and faces): wave 5 `measure.*` (N7). Schedules read and export with wave 2 `spreadsheet.*`.
- **Out of scope:**
  - GUI state and help: `BIM_Setup` (writes user preferences), `BIM_Views`, `BIM_WPView`, `BIM_Background`, `BIM_Welcome`, `BIM_Help`, `BIM_Tutorial`, `BIM_Examples`, the 9 `BIM_Nudge_*`, `BIM_Trash`, `BIM_EmptyTrash`, `BIM_MoveView`, `BIM_Reorder`, `BIM_ResetCloneColors`, `Arch_ToggleSubs`, `Arch_SelectNonSolidMeshes`.
  - Dialogs whose data other tools cover: `BIM_Windows` (`object.set` and `bim.schedule`), `BIM_Library` (online and local library browser), `BIM_Builder` and `BIM_ImagePlane` (interactive shape and image tools), `BIM_Reextrude` (face picking; `bim.structure` from a face reference covers it), `BIM_Convert` (`bim.component` covers it).
  - IFC tools outside the classic path (S12): the 7 NativeIFC `IFC_*` commands, `BIM_IfcExplorer`, `BIM_Diff` ("Shows the difference between two IFC-based documents"), `BIM_ProjectManager`'s template save/load, `Arch_IfcSpreadsheet` (fails headless, above; `bim.ifc_properties` covers it) and the ifcJSON export (needs `ifcjson`, not probed).
  - Third-party integrations `InitGui.py` loads only when installed: Reinforcement (`RebarTools`, S7), Flamingo, Fasteners, BIMServer, Git, Sketchfab.
- **GUI:** no probed `Arch.make*` call needs the GUI. View-provider properties (colours, section plane `DisplayLength`/`DisplayHeight`), `getCoinSVG` and `Arch.survey` do; they are refused headless with `gui_required` (S2) or left to the skill. The T8 macro checks them.
- **Night decision (recommended option), for the user to review:**
  - **N1 — IFC import with ifcopenshell 0.9:** `bim.ifc_import` calls the classic `importIFC.insert` sequentially (`MULTICORE` 0) inside a scoped shim that maps `USE_BREP_DATA` to `ITERATOR_OUTPUT = SERIALIZED` and restores `ifcopenshell.geom.settings` afterwards, even on error. The probe round trip works this way. The other options were a new IFC reader (a second copy of the importer) or NativeIFC, which the user left out.
  - **N2 — IFC preferences:** both IFC tools build their preferences dict from `getPreferences()` (read only) plus the tool's own parameters (schema, units, merge mode), and never write `Arch` preferences or `user.cfg`. The export writes to a temp file through `safe_write.write_atomic`, so an existing file is replaced only with `overwrite`. The import goes into the active document, in one transaction. The other option was to set the BIM preferences, which changes the user's FreeCAD.
  - **N3 — beam:** `bim.beam` takes two points and builds the structure as `BIM_Beam` does (`makeStructure` with no base, `placeAlongEdge`), since a structure on a line base is null (L2). `bim.structure` refuses a line base with that hint. A profile swept along a `Tool` path is offered only if T3 makes it give a solid. The other option was to pass the line through and report the null shape.
  - **N4 — window presets:** `bim.window` and `bim.door` default the part sizes to the GUI dialog's defaults and refuse zero sizes up front, since `makeWindowPreset` aborts on them. "Opening only" is offered only if T2 makes it give a valid opening; otherwise it is refused with a clear error. The other option was to expose every raw parameter with no defaults.
  - **N5 — levels:** BIM tools take global coordinates and an optional `level` (or host) that only parents the new object; they do not shift it by the level's elevation, because Arch does not (L2). The skill teaches giving the level's z. The other option was to offset every element by its level's placement, which would differ from Arch and from the GUI.
  - **N6 — schedules:** `bim.schedule` always sets `CreateSpreadsheet` and returns the sheet's name and its values, so the wave 2 `spreadsheet.*` tools take over (S11). `bim.report` (SQL) also writes to a sheet. The other option was a schedule without a sheet, read only through its view provider.
  - **N7 — non-interactive equivalents:** `BIM_ProjectManager` becomes `bim.project_setup` (no template files); `BIM_Preflight` becomes `bim.check` (`Arch.check` plus the preflight tests that need no GUI; T6 lists them); `Arch_Survey` is covered by `measure.*`; `BIM_IfcElements`, `BIM_IfcProperties`, `BIM_IfcQuantities` and `BIM_Classification` become `bim.ifc_type`, `bim.ifc_properties` and `bim.classification`. The other option was to refuse them as interactive.
  - **N8 — materials:** `bim.material` and `bim.multi_material` make Arch material objects in the `MaterialContainer`, which walls layer by and the IFC export reads. Wave 5's `material.*` (shape material cards) stays for Part objects. The other option was to map BIM materials onto wave 5's cards, which the IFC exporter does not read.
  - **N9 — 2D views:** a section plane's Draft Shape2DView reuses `draft.shape2dview` if it accepts the plane as source (T7 checks; otherwise `bim.section_plane` creates it). The SVG goes through `bim.section_svg` with safe-write; render modes that need Coin are `gui_required`. TechDraw pages stay `techdraw.page`; `bim.techdraw_view` adds the `DrawViewArch`. The other option was a separate BIM page tool.
- **`user.cfg`:** its md5 was `13a021ae97a2f2dfb8417d0f6fbd46ae` before and after each of the three probes.

L3: 2026-12-20. T1, by the worker: 11 spatial tools (`bim.project`, `site`, `building`, `level`, `building_part`, `project_setup`, `add`, `remove`, `axis`, `axis_system`, `grid`), plus the shared `tools/bim_common.py` (`source`, `parent`, `report`, `created`, `run`, `require_gui`, `bim_type`, `is_container`, the schema pieces, and re-exports from draft_common and surface_common).
- `Arch.removeComponents` without a host crashes headless (`o.ViewObject.show()` on None). So `bim.remove` takes a required `host` and does its own take-out unless `subtract` is set.
- `Arch.makeWall`'s positional order is `(baseobj, height, length, width)`.
- Axes turned 90° run toward -x, so `project_setup` moves the y axes and adds a 1000 mm overhang so every pair crosses.
- A BuildingPart moves its children when its placement changes, so levels get their placement before anything is added.
- `Arch.addComponents` fails silently, so `bim.add` refuses when nothing changed.
- Spatial objects may have an empty shape. They are reported (`null: true`), not refused.

L4: 2026-12-20. T2, by the worker: `bim.wall`, `join_walls`, `curtain_wall`, `cut_plane`, `debase`, `window`, `door` and `window_presets`.
- `Arch.joinWalls` keeps the **last** wall, not the first as its docstring says. It swaps the base for a new WallTrace sketch and leaves the old lines in the document. The tool reorders the list so the first wall survives, and reports `removed`.
- `makeWindowPreset` refuses zero sizes for most parts, but `h3` can be 0 for some presets. The tool refuses every size ≤ 0, except the offsets `o1` and `o2`.
- A curtain wall is 50 mm taller than its height, because the mullions are centred on the edges.
- `cutComponentwithPlane` side 0 removes what is behind the face normal and side 1 what is in front. The tool exposes this as `remove: behind|front`.
- **Night decisions** (recommended option), for the user to review:
  - N10: "Opening only" is offered only with `hosts`. It is reported `null: true` and accepted because each host loses volume. Its IFC export is unchecked.
  - N11: a window or door needs a `preset` or a `base`. `bim.window` takes the 8 window presets and `bim.door` the 3 door presets. Sizes and placement apply to presets only. A preset's lower-left corner is at the position, upright in XZ, as `BimWindow` places it.
  - N12: hosts can be Wall, Structure or Roof, as in `BimWindow`. A host that loses no volume is refused. A cut plane must remove volume.

L5: 2026-12-20. T4, by the worker: `bim.roof`, `stairs`, `railing`, `covering`, `space`, `space_boundaries` (works headless), `equipment`, `component` and `reference`.
- `Arch.makeStairs` always adds Pipe railings. Its default sizes are GUI preferences, which are 0 headless and give a null shape. The top step sits at height − one riser.
- `Arch.makeRailing` duplicates railings on every call.
- A single face given to `makeSpace` becomes the whole object as its Base. Real boundary spaces need `makeSpace()` followed by `addSpaceBoundaries`, on inner room faces.
- Equipment made only from a mesh has a null Shape (it goes into HiRes).
- A `.dxf` reference would write `Mod/Arch/RefDxfImport` preferences.
- `makeRoof` silently pads or truncates its per-edge lists.
- **Night decisions** (recommended option), for the user to review:
  - N13: stairs require width and height. Without a base they also need length and steps, since Arch's defaults are 0 headless. Steps must be ≥ 2, because 1 makes a landing.
  - N14: `bim.railing` calls makeRailing only when the stairs has none, so railings are never duplicated.
  - N15: `bim.reference` takes `.FCStd` only. `.ifc` would need NativeIFC, and `.dxf` writes preferences.
  - N16: mesh-only equipment is reported with a null shape, as Arch makes it.
  - N17: covering exposes thickness and predefined_type. Tile sizes go through `object.set`.
  - N18: the roof's per-edge lists hold 1..edges values. Angles are 0..90. The base must be a closed wire.
  - N19: a space takes exactly one of a solid `base` or `boundaries`.

L6: 2026-12-20. T3, by the worker: `bim.column`, `beam`, `slab`, `structure`, `profile`, `precast`, `structural_system` and `rebar`.
- L2's flat profile + Tool face is fixed by `BasePerpendicularToTool = True`. A profile swept along a path gives a solid.
- A structure on a line is still null, so slab and structure refuse an open line and point to `bim.beam`.
- `placeAlongEdge` gives no rotation for a vertical edge, so `bim.beam` refuses vertical beams and points to `bim.column`.
- `BIM_Slab` extrudes down, so the slab's top sits at the base.
- Precast Slab and Stairs are null with zero details.
- Rebar bars repeat along -z of the base placement.
- A column with length > height is classed as a Beam by Arch. This is passed through.
- **Night decisions** (recommended option), for the user to review:
  - N20: `bim.profile` is one read-only tool that lists categories, then presets, and creates a profile in its own transaction when given `preset`.
  - N21: a face reference for a slab or structure is copied into a Part::Feature, as `BIM_Reextrude` does.
  - N22: `bim.structure` takes a path only with a profile preset. Placement is refused when a base or path places it.
  - N23: `bim.structural_system` takes one structure.
  - N24: rebar `points` are global, become a sketch attached to the host face, and must lie in its plane. `spacing` sets the bar count from Arch's span. `diameter` is required. The host must be a Structure or Precast.
  - N25: precast details default to 0, not to the user's preferences. Dents are not exposed.

L7: 2026-12-20. T5, by the worker: `bim.pipe`, `pipe_connector`, `panel`, `panel_cut`, `panel_sheet`, `nest`, `frame`, `truss` and `fence`.
- `ArchNesting` works headless. Its only GUI use is `processEvents`.
- `makePanel` ignores its `placement` argument, so the tool sets Placement itself.
- `makePipeConnector` shortens the connected pipes. Pipes that share no end point give a null shape.
- A panel sheet with cuts is a Compound, which would abort `Nester.addContainer`, so the tool passes `Faces[0]`. Arch_Nest in the GUI may hit the same problem.
- Arch's default IfcTypes are passed through: frame is "Railing", fence "Actuator", truss "Beam", panel "Plate".
- **Night decisions** (recommended option), for the user to review:
  - N26: `bim.nest` uses Arch's default rotations, tolerance and subdivisions. If nothing fits it refuses, and the document is unchanged. Overflow pieces go to the right of the container.
  - N27: `panel_cut` defaults to `make_face` true, so cuts can be nested. `panel_sheet` always sets MakeFace and requires width and height.
  - N28: `pipe` requires `diameter` or a profile, never the preference. `truss` takes one straight line. `fence` takes solid section and post and an edge-only path.
  - N29: left out are pipe Square/Rectangle profile types (a profile object covers them), pipe offsets, frame align/rotation, and nest rotations.

L8: 2026-12-20. T7, by the worker: `bim.ifc_export`, `ifc_import`, `section_plane`, `section_svg`, `techdraw_view` and `drawing_view`.
- **IFC round trip works.** Site, building, storey, wall with a window, slab and column export to IFC4 and import back with the same types. The wall's volume, opening included, matches.
- **The N1 shim needs more than L2 said.** `importIFC.insert` also uses `SEW_SHELLS`, which ifcopenshell 0.9 removed. The shim adds `USE_BREP_DATA` (mapped to `ITERATOR_OUTPUT=SERIALIZED`) and `SEW_SHELLS` (ignored) and overrides `settings.set`. It touches only the class, inside the import, and a `finally` restores it. This is tested after a good import and after a failing one.
- **Residual risk:** the shim is not thread-safe if another thread iterates ifcopenshell geometry during an import.
- **Export side effects:**
  - `exportIFC` defaults to `STORE_UID` True, which would write IfcUID into objects outside a transaction, so the export forces it False.
  - The importer writes a colordict into `doc.Meta`, which undo does not revert.
- **SVG:** `getSVG` returns a fragment without extent. The tool wraps it in a full `<svg>` with a viewBox from `TechDraw.project`. The "Solid" render needs the GUI.
- `draft.shape2dview`'s code accepts a section plane, so N9 is confirmed and the code is reused.
- **Night decisions** (recommended option), for the user to review:
  - N30: `section_plane` has no size. The size is a view-provider property and does not change the cut.
  - N31: `section_svg` needs a path, as `draft.export_svg` does.
  - N32: `drawing_view` follows BIM_DrawingView: a 2D container plus viewed and cut Shape2DViews.
  - N33: `techdraw_view` needs a page from `techdraw.page`.
  - N34: export with no objects exports the root objects. Its only option is `schema` (IFC4 or IFC2X3). Import exposes no merge mode.

L9: 2026-12-20. T6, by the worker: `bim.material`, `multi_material`, `ifc_type`, `ifc_properties`, `classification`, `check`, `schedule`, `report` and `query`.
- `bimcommands.BimPreflight` cannot load headless. So `bim.check` reimplements the model checks on top of `Arch.check`: hierarchy, sites, buildings, storeys, undefined, materials and standards. It lists the rest in `not_run`, each with a reason.
- **IfcType undo:** changing an IfcType rebuilds the IFC attributes. Undo restores the type but resets PredefinedType, and redo drops it. So the tool skips an unchanged IfcType. The cause is not isolated.
- **Global observers:** Arch schedules and reports keep `AutoUpdate=True`, which registers document observers that outlive their objects.
- **GUI path:** `bim.report` calls `resetEdit` when the GUI is up, because makeReport opens its task panel. This is untested headless.
- **Night decisions** (recommended option), for the user to review:
  - N35: `bim.material` creates a material (from a wave 5 card if given) or assigns an existing one to objects.
  - N36: multimaterial layers may be 0 thick (filling the rest, as Arch does) and must total > 0. On walls the layers set the width.
  - N37: `bim.classification` stores `StandardCode = "<system> <code>"`, which the classic exporter turns into an IfcClassificationReference.
  - N38: `bim.ifc_properties` covers the IfcQuantities export flags. Property values are type-checked.
  - N39: `bim.check` takes a `checks` subset. `bim.query` takes either `sql` or filters, not both.

L10: 2026-12-20. T8, by the worker: GUI macro check (`/tmp/w9t8/gui_check.FCMacro`, through `tools/freecad-dev.py`
with the isolated profile). It calls the tools through `bridge.registry_methods()["call"]`. 17 PASS, 2 FAIL.
- **PASS:** `bim.project_setup` (2 levels and an axis grid; `ViewProviderBuildingPart`), `bim.wall` on a closed wire
  (`_ViewProviderWall`), `bim.window` hosted (the wall loses 2.88e8 mm³), `bim.slab` (z -200..0), `bim.column`,
  `document.undo` of the column, `bim.stairs` (2 railings), `bim.space` (9 m²), `bim.schedule` (`Result` sheet),
  `bim.report` (its GUI `resetEdit` path leaves nothing in edit; L9), `bim.section_plane` (`_ViewProviderSectionPlane`,
  `DisplayLength` 9020 mm), `techdraw.page` + `bim.techdraw_view` (5099-character symbol), `bim.section_svg` with the
  GUI-only `Solid` render, `bim.ifc_export` (IFC4, 30697 bytes, with IfcGrid, IfcStair, IfcSpace), `view.screenshot`
  (800x600 PNG), both import target documents left empty after the failures below, and no invalid object.
- **FAIL, tool bug:** `bim.ifc_import` of the exported model: "'tuple' object has no attribute 'append'"
  (`importIFCHelper.py:209`, `buildRelProductsAnnotations`: ifcopenshell 0.9's `by_type` returns a tuple, and the
  importer appends each IfcGrid to it). Expected: the model imported; observed: refused, nothing imported. It fails
  headless too, on any file with an IfcGrid (axes from `project_setup` `axes`, `axis_system` or `axis`); without
  axes the headless import works. The N1 shim does not cover it.
- **FAIL, tool bug, GUI only:** `bim.ifc_import` of a file with only a project, a wall and a window: "type must be
  int, dict or tuple, not float" (`importIFC.py:977`, `obj.ViewObject.Transparency = 1.0 - colors[pid][3]`: the
  integer property gets a float). Expected: imported; observed: refused, nothing imported. The same file imports
  headless. So `bim.ifc_import` does not work in the GUI today.
- Also seen: in the profile's Spanish locale Arch labels are translated (the wall is "Muro"), so the skill tells
  the agent to use the returned names. `bim.check` on the whole document reports a PartDesign body's origin planes
  as "is not closed" (Arch.check); the skill passes `objects`.
- The tool modules were not changed: the fixes belong to `bim_ifc.py` and are for the parent to schedule.

L11: 2026-12-20. T8, by the worker. Wave 9 is done: 60 `bim.*` tools.
- **Tools per module:** `bim_spatial` 11, `bim_walls` 8 (7 in `_TOOLS` plus `bim.window_presets`), `bim_structure`
  8, `bim_building` 9, `bim_systems` 9, `bim_data` 9 and `bim_ifc` 6. `bim_common` holds the shared helpers.
- **Branches:** #99 = T0+T1, #100 = T2-T4, #101 = T5-T7, `feat/wave9-close` = T8.
- **Skill:** `skills/bim.md` teaches the project to walls to openings to structure to data to IFC and 2D workflow,
  global coordinates with levels that only parent (N5), each tool group, and a Pitfalls section for the L2-L10
  surprises (sizes that are GUI preferences, join walls keeping the first wall, `bim.remove`'s host, the IfcType undo
  quirk, the IFC import shim and its two remaining failures, `doc.Meta`'s colour table). Its worked example (a room
  on `Level 0`: a wall around a closed wire, a window and a door hosted in it, a floor slab, a PartDesign kitchen
  unit as equipment, a concrete material, a schedule in a Spreadsheet and `bim.check`) runs in `test_skills`; the
  IFC round trip and the plan are described after it, since they write files.
- **GUI macro check (S14):** L10, 17 PASS and 2 FAIL (`bim.ifc_import`, above).
- **Suites:** FreeCAD 1567 OK (0 skipped); host 647 OK.
- **`user.cfg`:** its md5 was `13a021ae97a2f2dfb8417d0f6fbd46ae` before and after every FreeCAD run (probes with
  `FREECAD_USER_HOME`, `FREECAD_USER_DATA`, `FREECAD_USER_TEMP`, `XDG_CONFIG_HOME` and `XDG_DATA_HOME` in a temp dir,
  the suite and the GUI check).
- Night decisions N1-N39 (L2-L9) are still for the user to review.
- The chat try is the user's. Next is wave 10, FEM.

L12: 2026-12-20. T7 follow-up, by the worker: both `bim.ifc_import` failures of L10 are fixed inside the N1 shim
(`_legacy_settings`). The shim's `finally` restores both wrapped `importIFCHelper` functions as well.
- **IfcGrid:** `importIFCHelper.buildRelProductsAnnotations` is wrapped. It gets a thin proxy of the file whose
  `by_type` returns a list, as ifcopenshell 0.7 did, so the importer can append each IfcGrid. Axes come back as Axis
  and AxisSystem objects.
- **GUI transparency:** the 4th value of an importer colour is already a transparency percentage (0..100,
  `getColorFromStyledItem`), not an alpha. `importIFC.py:977` sets `Transparency = 1.0 - colour[3]`, a float.
  - In the GUI only, `importIFCHelper.buildRelProductColors` (the table `insert` reads, not `buildRelColors`) is
    wrapped. Each 4th value becomes a `_Transparency(float)`, whose `__rsub__` returns the percentage as an int.
  - So an opaque colour gives 0, not 1 %. Its `repr` is the original value, so a material's `DiffuseColor` string
    is unchanged.
  - Headless the table is not wrapped: there it only goes into `doc.Meta`'s JSON colordict, which a float subclass
    would change.
- **Tests:**
  - A headless round trip of `project_setup` with axes plus a wall: RED with the L10 error, then GREEN.
  - The restore checks after a good and a failing import now cover both wrapped functions.
  - A unit check: `1.0 - _Transparency(25) == 25`, of type int.
- **Suites:** FreeCAD 1569 OK; host 647 OK.
- **GUI macro rerun** (`/tmp/w9t8/gui_check.FCMacro`, unchanged): 18 PASS and 2 FAIL.
  - Both imports PASS: 28 objects with Axis and AxisSystem, and 8 objects for the file without axes.
  - The 2 FAIL lines are the macro's "target document after the import" checks. They were written to confirm that
    the failed imports left the targets empty, so they now report the 28 and 8 imported objects.
  - A second GUI macro read the imported objects' `Transparency`: an int, 0 on every object.
- **`user.cfg`:** its md5 was `13a021ae97a2f2dfb8417d0f6fbd46ae` before and after every FreeCAD run.

L13: 2026-12-20. User review of the night decisions N1-N39, all approved as logged:
- N1: "Dejarlo + anotar deuda técnica (recomendado)". The ifcopenshell 0.9 shim stays. Technical debt: it wraps
  `importIFC` internals (`USE_BREP_DATA`, `buildRelProductsAnnotations`, `buildRelProductColors`), so recheck it,
  and drop what upstream fixed, on every FreeCAD upgrade.
- N5: "Coordenadas globales, como Arch (recomendado)".
- N8: "Sí, Arch para BIM y cards para Part (recomendado)".
- Every other decision: "Sí, aprobadas".
