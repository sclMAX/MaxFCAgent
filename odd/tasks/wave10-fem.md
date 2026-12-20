# Wave 10: FEM

This wave covers the wave 10 row of `odd/tasks/workbench-coverage.md`, exhaustively, for the bundled FreeCAD 26.3. It follows that plan's conventions:
- core tools named `fem.<feature>`;
- one transaction per mutating call;
- test-first;
- a GUI macro check;
- the wave ends with a skill.

Branches are `feat/wave10-*`, with one PR of about 400 lines per slice. Stacked PRs are retargeted to `main` before their base branch is deleted (wave 6 lesson). Every FreeCAD run, in tests, probes and workers, uses a throwaway `FREECAD_USER_HOME`, so the real `user.cfg` never changes (wave 8 lesson).

## Specs

- **S1 — scope (plan row, verbatim):** "Analysis, solid/shell/beam, constraints (fixed, force, pressure, displacement, temperature, contact, etc.), materials, mesh (Gmsh, Netgen), solvers (CalculiX, Elmer, Z88, Mystran), running and reading results, result filters"
  - The inventory (L2) widens this to every FEM command it lists. Commands that are out of scope are listed in L2 with the reason.
- **S2 — the user's decisions for this wave (verbatim):**
  - External binaries: "Detectar + error claro; tests se saltean (recomendado)". The tools look for each binary in the FEM preferences (read only), in the FreeCAD bundle's `bin` and on `PATH`. If one is missing, the call fails with a clear error naming what to install, and the document is unchanged. Tests that need a missing binary are skipped. Nothing is installed on the host or in CI.
  - Solvers: "Los cuatro": CalculiX, Elmer, Z88 and Mystran.
  - Long runs: "Asíncrono con estado". `fem.solve` starts the run and returns an id; `fem.status` and `fem.cancel` follow it.
- **S3 — analysis, materials and element geometry:**
  - Analysis container; adding and removing members.
  - Solid, fluid, mechanical nonlinear and reinforced materials, from a material card or explicit values, on the whole model or on references; the constant vacuum permittivity.
  - Element geometry: beam section (rectangle, circle, pipe) and rotation (1D), shell thickness (2D), fluid section (1D).
- **S4 — constraints:** every constraint type of the inventory (L2), on references, with its parameters:
  - mechanical: fixed, force, pressure, displacement, contact, tie, spring, bearing, gear, pulley, plane rotation, transform, rigid body, self weight, centrifugal, section print;
  - thermal: temperature, heat flux, initial temperature, body heat source;
  - flow: flow velocity, initial flow velocity, initial pressure, fluid boundary;
  - electromagnetic: current density, electric charge density, electrostatic potential, magnetization.
- **S5 — mesh:**
  - Gmsh mesh from a shape (sizes, order, element dimension, algorithm), run synchronously with a timeout. The result reports node and element counts.
  - Netgen mesh from a shape (fineness, sizes, second order), with the S2 binary rule (Netgen's Python module).
  - Mesh region, boundary layer, group, Gmsh refinements (distance, transfinite curve, surface and volume, advanced), clear, mesh information, FEM mesh to a Mesh object and node sets.
- **S6 — solvers:**
  - Solver objects for the four solvers with their analysis settings (static, frequency, thermomechanical, check, buckling and so on), and the Elmer equations.
  - `fem.solvers` reports each binary: found or not, the path and the version.
  - Writing the solver input without running it.
  - Mystran's writer needs the `pyNastran` Python module (missing from the bundle, L2). Without it, writing or running Mystran fails with the S2 error naming `pyNastran`.
  - Each solver's input is written into an explicit working directory under the system temp dir. No preference is written, and nothing is written next to the document.
- **S7 — asynchronous runs (S2):**
  - `fem.solve` writes the input, starts the solver with `subprocess.Popen` and returns a run id at once.
    - FreeCAD's QProcess path needs a Qt event loop, and `freecadcmd` has none (L2).
  - `fem.status` reports the run's state (running, done, failed, cancelled), its exit code and the tail of its log. When it first sees a finished run, it loads the results into the document in one transaction, on the calling thread.
  - `fem.cancel` stops a running solver; the document is unchanged.
  - A run whose analysis or document was closed or deleted is reported, never loaded into another document.
- **S8 — results and post-processing:**
  - Read results: maxima and minima of displacement, stresses (von Mises, principal), temperature and other fields, per frame, and values at a point and along a line.
  - Result pipeline and its filters: clip region, scalar clip, cut, warp, contours, glyph, data along line, data at point and calculator.
  - Purging results.
  - Exporting result data (CSV or VTK) through the wave 5 safe-write rules.
- **S9 — skill and checks:**
  - The wave ends with `skills/fem.md`, with a worked example: a cantilever beam with steel, fixed and force constraints, a Gmsh mesh, an asynchronous CalculiX static run, and the maximum displacement and von Mises stress read back.
  - A GUI macro check covers the view providers, the GUI-only parts and a run under the GUI's event loop.
  - The chat try is the user's.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T0 | — | Inline: inventory and probe (L2) and this document. The parent registers the empty modules `fem_analysis`, `fem_constraints`, `fem_mesh`, `fem_solver`, `fem_run` and `fem_results` in `tools/__init__.py`. | `feat/wave10-inventory` |
| T1 | S2, S3 | Worker. `tools/fem_common.py`, the shared helpers (references, the analysis lookup, binary lookup without writing preferences, the temp working directory, the missing-binary error), plus `tools/fem_analysis.py` (`fem.analysis`, `fem.material`, `fem.element_geometry`) and their tests. | `feat/wave10-model` |
| T2 | S4 | Worker, after T1. `tools/fem_constraints.py` and its tests. | `feat/wave10-model` |
| T3 | S5 | Worker, after T1. `tools/fem_mesh.py` and its tests. | `feat/wave10-mesh-solver` |
| T4 | S2, S6 | Worker, after T1. `tools/fem_solver.py` (`fem.solver`, `fem.equation`, `fem.solvers`, `fem.write_input`) and its tests. | `feat/wave10-mesh-solver` |
| T5 | S7 | Worker, after T3 and T4. `tools/fem_run.py` (`fem.solve`, `fem.status`, `fem.cancel`) and its tests. Its own commit and PR, with an independent verifier: Risk item 4 (concurrency, a process outliving the call). | `feat/wave10-run` |
| T6 | S8 | Worker, after T5. `tools/fem_results.py` and its tests. | `feat/wave10-results` |
| T7 | S9 | Worker. `skills/fem.md`, the GUI macro and the closing log. | `feat/wave10-close` |

## Log

L1: 2026-12-20. The user approved wave 10 after these decisions (verbatim): binaries "Detectar + error claro; tests se saltean (recomendado)"; solvers "Los cuatro"; long runs "Asíncrono con estado". Then, to "¿Arranco?" (T0), the user said "si".

L2: 2026-12-20. T0 inventoried the bundled 26.3 `Mod/Fem` by reading its code (explorer) and probed it headless with an isolated profile (`/tmp/w10t0/probe.py`, `probe2.py`). The real `user.cfg` md5 was `fcefff8914c3fd71b41323c5afc57c14` before and after both probes. It was `13a021ae…` at the end of wave 9, so it changed between sessions, outside these probes.
- **Binaries in the bundle:** `usr/bin/ccx` (CalculiX 2.23) and `usr/bin/gmsh` (4.15.2) both run.
  - ElmerSolver, ElmerGrid, z88r and mystran are not in the bundle or on `PATH`.
  - Netgen's Python module is missing from the bundled Python.
  - Mystran's input writer needs the `pyNastran` module, which is also missing ("Module pyNastran not found. Writing Mystran solver input will not work.").
  - FEM's own lookup (`femsolver/settings.py` `get_binary`: preference, then `shutil.which`) does not find the bundled `ccx`/`gmsh`, so `fem_common` adds the bundle's `bin`, as `tools/mesh.py` does for gmsh.
  - Preference keys: `Mod/Fem/Ccx` `ccxBinaryPath`; `Elmer` `elmerBinaryPath`, `gridBinaryPath`; `Z88` `z88BinaryPath`; `Mystran` `mystranBinaryPath`; `Gmsh` `gmshBinaryPath`; Netgen `NetgenPythonPath`.
  - Reading a missing `ParamGet` group creates it, so the lookup reads only existing groups (`tools/mesh.py` already does this).
- **Headless API, probed:**
  - `ObjectsFem.makeAnalysis`, `makeMaterialSolid`, `makeConstraintFixed`/`Force` and the five solver factories (`makeSolverCalculiX`, `CalculiXCcxTools`, `Elmer`, `Z88`, `Mystran`) all work headless.
  - `GmshTools(mesh).create_mesh()` meshes headless (a 100×10×10 box at size 5: 198 nodes). `makeMeshNetgen` creates the object; meshing needs Netgen.
  - `CalculiXTools(solver).prepare()` writes `Mesh.inp` without running anything. Z88's and Elmer's `prepare()` write their input without the binaries (Elmer: `case.sif`, `mesh.unv`, `ELMERSOLVER_STARTINFO`; ElmerGrid is needed later).
  - `makePostVtkFilterWarp` works headless on the result pipeline.
- **Running, probed:**
  - `CalculiXTools.compute()` starts a QProcess. Headless it stays in `Starting` for 60 s, because `freecadcmd` has no `QCoreApplication` and no event loop.
  - With `subprocess.Popen([ccx, "-i", "Mesh"], cwd=workdir)` the run finished in 0.1 s with exit code 0 (`.frd`, `.dat`, `.sta`).
  - `CalculiXTools.update_properties()` then loaded the results as a `Fem::FemPostPipeline` (`CalculiXResult`).
  - So S7 runs every solver with `Popen` and loads results through each solver's own tools on the main thread, in the GUI and headless alike.
- **Commands, by group (all GUI commands; headless through `ObjectsFem` and the solver tools):**
  - Analysis: `FEM_Analysis`.
  - Materials: solid, fluid, mechanical nonlinear, reinforced, material editor; constant vacuum permittivity.
  - Element geometry: 1D (beam section), rotation 1D, 2D (shell thickness), fluid 1D.
  - Constraints, Python: body heat source, centrif, current density, electric charge density, electromagnetic, flow velocity, initial flow velocity, initial pressure, magnetization, section print, self weight, tie.
  - Constraints, C++: fixed, force, pressure, displacement, temperature, heat flux, initial temperature, contact, bearing, gear, pulley, spring, plane rotation, transform, rigid body, fluid boundary.
  - Mesh: Gmsh and Netgen from shape, FEM mesh to mesh, boundary layer, region, group, distance, manipulate, advanced, shape, Gmsh refinement, transfinite curve, surface and volume, clear, clear groups, display info, node sets.
  - Solvers: CalculiX (new and legacy ccxtools), Elmer, Z88, Mystran, solver control, solver run; Elmer equations: deformation, elasticity, electric force, electrostatic, flow, flux, heat, magnetodynamic, magnetodynamic 2D, static current.
  - Results and post: result show, purge, pipeline from result, apply changes, frames; filters clip region, clip scalar, cut, warp, contours, data along line, data at point, glyph; calculator, create functions, linearized stresses, line plot, histogram and table; clipping planes.
  - Utilities: FEM examples (`femexamples`).
- **Out of scope:** the legacy `SolverCalculiXCcxTools` (it calls `os.putenv` and `QDir.setCurrent`, pops message boxes, and the new CalculiX solver covers it); the material editor dialog (S3's values cover it); the solver control task panel (S6 covers it); clipping planes, result show colouring and the line plot, histogram and table views (display only, GUI); `FEM_Examples` (example scripts, not modelling).
- **Pitfalls:**
  - The working directory follows the preferences (temp, beside the document, or custom), so the tools always set it explicitly.
  - `femsolver/run.py` registers a global document observer that deletes temp dirs, and its finish handler recomputes the document; the tools do not use `run.py`.
  - Z88's and Elmer's preprocessing uses `QProcess.waitForFinished(-1)`, which blocks: T4/T5 check it headless.
