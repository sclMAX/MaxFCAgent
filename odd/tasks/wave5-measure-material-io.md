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
| T0 | — | Inline: register empty modules `measure`, `material`, `model_io` and `mesh` in `tools/__init__.py`, so the parallel writers don't share that file. | |
| T1 | S2 | Worker. `tools/measure.py` and its tests. | |
| T2 | S3, S8 (appearance) | Worker. `tools/material.py` (list, read, assign, appearance) and its tests. | |
| T3 | S4 | Worker, after T2 in the same module. Create and edit cards in the User library. Risk: item 1 (user card files), so it gets a verify and an escalated review. | |
| T4 | S5 | Worker. The shared safe-write module, plus import and export of BREP, IGES, STEP and STEPZ. Risk: item 1 (overwriting user files), so it gets a verify and an escalated review. | |
| T5 | S5, S8 | Worker, after T4. Mesh formats, DXF, SVG and glTF. | |
| T6 | S6, S7 | Worker. `tools/mesh.py`: mesh from shape, evaluate, repair, primitives. | |
| T7 | S6, S7, S8 | Worker, after T6. Decimate, smooth, transform, booleans, merge and split, segmentation, trim and sections, demolding, MeshPart tools, gmsh and flatmesh. | |
| T8 | S9 | Inline or worker. The skills, the GUI macro and the closing log. | |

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
