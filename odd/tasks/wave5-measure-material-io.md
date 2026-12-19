# Wave 5: Measure, Material, Import/Export and Mesh

This wave covers the wave 5 row of `odd/tasks/workbench-coverage.md`, exhaustively, for the bundled FreeCAD 26.3. It follows that plan's conventions:
- core tools named `<wb>.<feature>`;
- one transaction per mutating call;
- test-first;
- a GUI macro check;
- the wave ends with a skill.

Branches are `feat/wave5-*`, with one PR of about 400 lines per slice.

## Specs

- **S1 — scope (plan row, verbatim):** "**Measure:** distance, angle, length, area, volume, mass, centre of mass, inertia. **Material:** assign, read and edit materials and appearance. **Import/Export:** STEP, IGES, BREP, STL, 3MF, OBJ, glTF, DXF and SVG. **Mesh/MeshPart:** mesh from shape (tessellation settings), evaluate and repair, decimate, smooth, mesh boolean, mesh to shape, unwrap."
  - The inventory (L2) widens this to every command it lists for these modules: `Std_Measure`, `Std_MassProperties`, `Material_Edit`, every registered import and export type in the scope, every `Mesh_*` command and every `MeshPart_*` command.
  - Commands that are out of scope are listed in L2 with the reason.
- **S2 — measure:**
  - Read-only tools for distance (between shapes or subelements, with the closest points), angle, length, area, radius, position, volume, centre of mass, mass and inertia (matrix, principal moments and axes).
  - Mass takes the density from the object's material, or from an explicit density.
  - A missing density is an error that says how to set one.
- **S3 — material:**
  - List the libraries and cards, read a card (physical and appearance properties), and assign a card to an object (`ShapeMaterial`).
  - Set the appearance. It needs the GUI and gives a clear error without it.
- **S4 — material cards, user decision (verbatim):** "También crear/editar en mi librería". The option said: "material.create/edit escriben .FCMat en la librería User."
  - Create and edit `.FCMat` cards only in the user's own `User` library.
  - System cards are never modified.
  - Overwriting an existing user card needs an explicit `overwrite`.
  - Tests use the isolated test profile, never the user's real one.
- **S5 — import/export:**
  - Import and export every in-scope format that 26.3 registers headless: BREP, IGES, STEP, STEPZ, STL, AST, BMS, OBJ, OFF, PLY, AMF, SMF, 3MF, DXF and SVG import.
  - glTF needs the GUI: the tool exists and gives a clear error without it.
  - Imports read a file through `cam_common.input_file` rules.
  - Exports follow the existing safe-write rules:
    - an absolute path;
    - an allowed extension;
    - an existing directory;
    - `overwrite` to replace a file;
    - no symlink;
    - an atomic temp-then-rename write.
  
  These rules are shared in one module.
- **S6 — mesh:**
  - Mesh from shape, with the tessellation settings of `MeshPart.meshFromShape`.
  - Evaluate (solid, self-intersections, non-manifolds, holes, curvature, bounding box).
  - Repair (fill holes, harmonize and flip normals, remove duplicates, folds, needles and non-manifolds).
  - Decimate, smooth, scale and transform.
  - Mesh booleans.
  - Merge and split components.
  - Segmentation.
  - Trim by plane, and cross sections.
  - Mesh primitives (`Mesh_BuildRegularSolid`).
  - Demolding.
  - Mesh to shape, already done as `part.from_mesh`.
  - MeshPart: curve on mesh, section, and project onto a mesh.
- **S7 — interactive commands, user decision (verbatim):** "Equivalente no interactivo (recomendado)". The option said: "Ej.: fill holes por tamaño, trim por plano o polígono dado en coordenadas; los de 'clic en pantalla' quedan fuera."
  - Pipette, add facet by hand, interactive hole fill and the polygon cuts get a non-interactive equivalent where one exists: a hole size, a plane, or a polygon given in coordinates.
  - The commands that only pick on screen stay out.
- **S8 — GUI or external dependencies, user decision (verbatim):** "Incluir si está disponible (recomendado)". The option said: "La tool existe y da un error claro cuando falta la GUI o el ejecutable."
  - This covers glTF, appearance, remeshing with gmsh (`Mesh_RemeshGmsh`), unwrap or flatten with flatmesh (`MeshPart_CreateFlatMesh`, `MeshPart_CreateFlatFace`) and the Netgen and Gmsh meshers.
  - When the GUI, executable or module is missing, the call is refused with a clear error and the document is unchanged.
- **S9 — skill:** the wave ends with skills that teach measure, material, I/O and mesh (`skills/*.md`), a GUI macro check, and a real try from the chat.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T0 | — | Inline: register empty modules `measure`, `material`, `model_io` and `mesh` in `tools/__init__.py`, so the parallel writers don't share that file. | PR #79 |
| T1 | S2 | Worker. `tools/measure.py` and its tests. | PR #79 |
| T2 | S3, S8 (appearance) | Worker. `tools/material.py` (list, read, assign, appearance) and its tests. | PR #80 |
| T3 | S4 | Worker, after T2 in the same module. Create and edit cards in the User library. Risk: item 1 (user card files), so it gets a verify and an escalated review. | PR #83 |
| T4 | S5 | Worker. The shared safe-write module, plus import and export of BREP, IGES, STEP and STEPZ. Risk: item 1 (overwriting user files), so it gets a verify and an escalated review. | PR #84 |
| T5 | S5, S8 | Worker, after T4. Mesh formats, DXF, SVG and glTF. | PR #85 |
| T6 | S6, S7 | Worker. `tools/mesh.py`: mesh from shape, evaluate, repair, primitives. | PR #81 |
| T7 | S6, S7, S8 | Worker, after T6. Decimate, smooth, transform, booleans, merge and split, segmentation, trim and sections, demolding, MeshPart tools, gmsh and flatmesh. | PRs #82 (T7a), #86 (T7b) |
| T8 | S9 | Inline or worker. The skills, the GUI macro and the closing log. | `feat/wave5-close` |

## Log

L1: 2026-12-19. The user: "Ya probe, todo ok, sigugamos con el 5". On the scope questions the user chose:
- "También crear/editar en mi librería" (material cards);
- "Equivalente no interactivo (recomendado)" (interactive Mesh commands);
- "Incluir si está disponible (recomendado)" (GUI or external dependencies).

L2: 2026-12-19. Inventory by the explorer, from the bundled 26.3 `.freecad-test/26.3/squashfs-root/usr/`.
- **Measure:** `Std_Measure` is the unified measure command (distance, angle, length, area, radius, position). `Std_MassProperties` covers volume, mass, centre of mass and inertia. Headless, they map to the `Measure` module objects and the Part shape API.
- **Material:** `Material_Edit`, plus the `Materials` API (`MaterialManager`: libraries, `getMaterial`, `getMaterialByPath`). It ships about 200 cards in System, Appearance, Machining and Fluid. `obj.ShapeMaterial` assigns a card. Appearance (`ShapeAppearance`) is on the view provider, so it needs the GUI.
- **Import/Export:**
  - Part: BREP and IGES, both ways.
  - Import: STEP and STEPZ, plus glTF (ImportGui, GUI only) and PLMXML import.
  - Mesh: STL, AST, BMS, OBJ, OFF, PLY, SMF and 3MF, both ways, plus AMF export.
  - Draft: DXF both ways, and SVG import.
- **Mesh:**
  - Export and import: Mesh_Import, Mesh_Export.
  - From a shape or remeshing: FromPartShape, RemeshGmsh.
  - Evaluate and repair: Evaluation, EvaluateFacet, EvaluateSolid, FlipNormals, HarmonizeNormals, FillupHoles, FillInteractiveHole, CursorFillInteractive.
  - Inspect: BoundingBox, CurvatureInfo, VertexCurvature, Tree, Pipette.
  - Smooth and decimate: Smoothing, Decimating.
  - Transform and primitives: Scale, Transform, Demolding, BuildRegularSolid.
  - Booleans: Union, Difference, Intersection.
  - Merge and split: Merge, SplitComponents.
  - Segmentation: Segmentation, SegmentationBestFit.
  - Cuts: PolyCut, PolyTrim, PolySplit, PolySegm, TrimByPlane, CrossSections.
  - Edit: AddFacet, RemoveComponents, RemoveCompByHand.
- **MeshPart:** Mesher, CurveOnMesh, CreateFlatMesh, CreateFlatFace, Section. The flatmesh module may not be shipped.
- **Out of scope:**
  - Points formats (asc, pcd, e57), OpenSCAD, IFC and other BIM formats (wave 9), DWG (needs an external converter) and PLMXML.
  - TechDraw exports, which `techdraw.export` already covers.
  - Commands that only pick on screen (S7).
- **Existing tools reused:** `part.from_mesh` (mesh to shape), `cam_common.input_file` (read rules), `techdraw_export._check_path` and `cam_post._check_target` / `_write_temp` / `_write_all` (write rules).
- **Uncertain, so each worker probes it first:** which `Mesh.Mesh` methods exist (only their names were seen), whether `Measure::*` objects work headless, whether `ShapeMaterial` exists on `Part::Feature`, and headless STEP export.

L3: 2026-12-19. T0 and T1 merged together (#79): 8 read-only `measure.*` tools and `skills/measure.md`.
- 26.3 gives every new shape the placeholder card `Default` (1 kg/m^3); `measure.mass` treats it as no density
  and says how to set one.
- Objects in a Body or App::Part are measured in global coordinates; several objects are combined about their
  common centre of mass (parallel axis theorem).

L4: 2026-12-19. Material.
- **T2 (#80):** `material.libraries`, `list`, `get`, `assign`, `object` and `appearance`.
  - A Body and its features share one `ShapeMaterial`, so `material.assign` reports `also_changed`.
  - Headless, `material.appearance` is refused with `gui_required` and the document unchanged.
- **T3 (#83):** `material.create` and `material.edit`, only in the `User` library. Risk item 1, so it had an
  independent verify (PASS) and an escalated review (approved); the advisories were fixed in `7243380`.
  - Measured: shapes keep a card's old values until it is assigned again or the document is reopened.
  - NaN, infinity and a Density <= 0 are refused; a replaced card keeps its UUID.
- **Incident:** a T3 probe touched the user's real `~/.config/FreeCAD/v26-3/user.cfg`. It was restored and
  verified unchanged (md5 `c569655eaaa22c120b451936e5538c5d`). T8 checked it again after the GUI runs and the
  full suite: same md5.

L5: 2026-12-19. Import and export.
- **T4 (#84):** `model.export` and `model.import` for BREP, IGES, STEP and STEPZ. Risk item 1, so it had an
  independent verify (PASS) and an escalated review (approved); the advisories were fixed in `a7999a0`.
  - The write rules moved into `tools/safe_write.py`: a hidden temp file, then `os.replace` or `os.link`; without
    hard links (FAT, exFAT, SMB) an O_EXCL placeholder; an overwrite keeps the file's mode.
  - 26.3's `Import.export` drops a single shape's placement unless `keepPlacement` is passed.
  - STEPZ is unpacked in chunks, with a 1 GiB and 1000-entry limit; its gzip header names the final file.
- **T5 (#85):** the mesh formats, DXF, SVG import and glTF.
  - DXF goes through `Import.readDXF` and `writeDXFObject`: Draft's `importDXF` writes preferences and opens its
    own transaction.
  - glTF needs `ImportGui`, so headless calls are refused with `gui_required`.

L6: 2026-12-19. Mesh.
- **T6 (#81):** `mesh.from_shape`, `primitive`, `evaluate` and `repair`; `fill_holes` by size replaces the
  interactive hole fill (S7).
- **T7a (#82):** decimate, smooth, transform, demolding, booleans, merge, split, remove components, segment.
  - Booleans use the mesh kernel: the GUI commands need OpenSCAD, and `Mesh::SetOperations` ignores placements.
  - Demolding ports the view provider's draft classification as a read-only tool.
- **T7b (#86):** cuts, sections, MeshPart projection and curve on mesh, gmsh remesh, flatmesh unwrap, Netgen.
  - Its review was due at the process boundary and approved; the advisories were fixed in `b0ff538`.
  - `mesh.curve_on_mesh` caps its samples at 1000 and cuts the mesh to a band per pair of points.
  - The reported CurveOnMesh test flake was not reproduced; the T8 full suite passed it too. It stays open.

L7: 2026-12-19. T8.
- **GUI macro check** (`/tmp/w5c/gui_check.FCMacro` through `tools/freecad-dev.py`; profile, user config and
  data under `.freecad-test/26.3-profile`). Every call went through `bridge.registry_methods()["call"]`, the
  path the chat uses. Part: a 100 x 60 x 8 plate with a 10 mm radius hole.
  - `measure.volume`: 45486.725877 mm^3, centre [50, 30, 4], as expected. `measure.mass` before a material:
    refused with the `Default` card message.
  - `material.assign` CalculiX-Steel: `also_changed` Pad and Sketch. `measure.mass`: 359.345134 g at 7900 kg/m^3,
    as expected, with principal moments 115180, 317420 and 428767 g*mm^2.
  - `material.appearance` on the real view provider: colour [1, 0, 0] and transparency 40 changed
    `ShapeAppearance`; undo restored it exactly, redo applied it again. The `Appearance/Gold.FCMat` card works.
  - Found: in the GUI, assigning the CalculiX-Steel card turns the Body's appearance black (corrected in L9: the card carries a black appearance)
    ([0, 0, 0]); undo restores the grey. This is 26.3's own view provider; `skills/material.md` now says so.
  - `model.export` to `.glb` with the real `ImportGui`: 7544 bytes, bbox 100 x 60 x 8. `model.import` of it:
    an `App::Part` with 7 `Part::Feature` shells, one per face, no solid. `skills/import-export.md` now says so.
    Undo removed the import.
  - STEP: export 8250 bytes; the import gave one solid of the same volume. Undo removed it.
  - `mesh.from_shape` (0.05 mm, 15 degrees): 208 facets, a closed solid with a view provider. `mesh.evaluate`:
    ok, no problems. `mesh.transform` raised it by 10 mm, and undo restored it. `mesh.decimate` 0.5: 104 facets.
  - No modal dialog and no invalid object; every object has a view provider; only `part.glb` and `part.step`
    were written.
  - `view.screenshot` iso: an 800 x 600 PNG of the plate. When the macro called it in the same event-loop turn
    as the document's creation, the 3D view ignored the camera change and the image was the top view. Called
    in a later turn, as a chat call is, it gave the iso view.
- **Skills:** measure, material, import-export, mesh and varset were checked against the final tools. Fixes:
  - material: the black appearance after assigning a steel card in the GUI (L9);
  - import-export: what a glTF import creates;
  - measure: points to `mesh.evaluate` for a mesh's volume, and to `material.list` `model: "Density"`;
  - mesh: `model.export` writes the mesh file;
  - varset: a `Material` enumeration does not set the density; `material.assign` does.
- **Suites:** skill tests 9 OK; FreeCAD 1322 OK (0 skipped); host 647 OK.
- **Open:** the chat try is the user's (S9); the `curve_on_mesh` flake stays not reproduced.

L8: 2026-12-19. The user decided on the GUI finding that assigning a card with no colour turns the part black: "Conservar el color anterior (recomendado)". The option said: "Si la tarjeta no trae apariencia, material.assign restaura el color que tenía la pieza." It ships as a follow-up fix after #87.

L9: 2026-12-19. The L8 fix was not implemented, because a probe showed its premise was wrong (worker report, headless and GUI through `tools/freecad-dev.py`; the real `user.cfg` md5 was unchanged).
- In 26.3, a card with no appearance model already keeps the shape's colour. 25 of the 208 System cards have no appearance model, for example Fluid/Air, Thermoplast and Glass.
- CalculiX-Steel carries the "Basic Rendering" appearance, inherited from Appearance/Steel. Its DiffuseColor is (0,0,0) and its specular is 0.98: a dark metallic look. 102 cards have a near-black diffuse colour (max RGB < 0.05): every Standard/Metal/Steel card, Iron-Generic, Machining/Steel-Generic, and Appearance/Steel, Metalized, Plastic and Satin.
- The view provider changes only ShapeAppearance.

So "si la tarjeta no trae apariencia, restaura el color" is FreeCAD's own behaviour, and it would not change the steel case. `skills/material.md` was corrected.

Options offered to the user:
- (A) keep the previous colour also when the card's diffuse colour is near-black;
- (B) `material.assign` never changes the colour, and colour is left to `material.appearance`;
- (C) keep FreeCAD's behaviour, docs only.

L9: 2026-12-19. The user chose "C: dejar el comportamiento de FreeCAD". `material.assign` keeps FreeCAD's behaviour, documented in `skills/material.md` (#88). No code change.
