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
  - External binaries: "Detectar + error claro; tests se saltean (recomendado)". The tools look for each binary in the FEM preferences (read only), in the FreeCAD bundle's `bin` and on `PATH`. If one is missing, the call fails with a clear error naming what to install, and the document is unchanged. Tests never skip (CI requires `skipped=0`; L4): when the binary is present the test runs it, and when it is missing the test asserts the clear error and an unchanged document. Nothing is installed on the host or in CI.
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
| T0 | — | Inline: inventory and probe (L2) and this document. The parent registers the empty modules `fem_analysis`, `fem_constraints`, `fem_mesh`, `fem_solver`, `fem_run` and `fem_results` in `tools/__init__.py`. | #104 (`2d74dcb`) |
| T1 | S2, S3 | Worker. `tools/fem_common.py`, the shared helpers (references, the analysis lookup, binary lookup without writing preferences, the temp working directory, the missing-binary error), plus `tools/fem_analysis.py` (`fem.analysis`, `fem.material`, `fem.element_geometry`) and their tests. | #105 (`8fcba06`, `f16faa2`) |
| T2 | S4 | Worker, after T1. `tools/fem_constraints.py` and its tests. | #105 (`8937d9f`, `cb660a4`) |
| T3 | S5 | Worker, after T1. `tools/fem_mesh.py` and its tests. | #106 (`5bde4cb`) |
| T4 | S2, S6 | Worker, after T1. `tools/fem_solver.py` (`fem.solver`, `fem.equation`, `fem.solvers`, `fem.write_input`) and its tests. | #106 (`0ebb695`) |
| T5 | S7 | Worker, after T3 and T4. `tools/fem_run.py` (`fem.solve`, `fem.status`, `fem.cancel`) and its tests. Its own commit and PR, with an independent verifier: Risk item 4 (concurrency, a process outliving the call). | #107 (`9e400cf`; follow-ups `b6a60fd`, `6311dde`, `df1d52b`) |
| T6 | S8 | Worker, after T5. `tools/fem_results.py` and its tests. | #108 (`4ea6a7c`) |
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

L3: 2026-12-20. T1, by the worker: `fem.analysis`, `fem.material`, `fem.vacuum_permittivity` and `fem.element_geometry`, plus the shared `tools/fem_common.py` (`references`, `find_analysis`, `analysis_of`, `add_to_analysis`, `report`, `run`, `find_binary`, `require_binary`, `working_dir`, the schema pieces). Probes: `/tmp/w10t1/probe.py`, `probe2.py`, `probe3.py`, isolated profile.
- `FemAnalysis.addObject` silently moves an object out of another analysis or group. So `fem.analysis` refuses an object that is already in a group and names that group.
- FreeCAD clamps a negative shell thickness, fluid area or fluid length to 0 without an error, so the tools check each one is > 0. The `Material` map accepts any text.
- FreeCAD's own constant vacuum permittivity is a unitless expression read in internal units: `getValueAs("F/m")`, which the Elmer writer reads, gives 8.85e-3 F/m.
- `femmesh.netgentools` opens its preference group at class definition, so importing it writes `Mod/Fem/Netgen`. `fem_common` does not import it; T3 must keep it out of the lookup.
- The binary lookup reads FEM preferences only from groups that already exist, then the bundle's `bin`, then `PATH`. Netgen is a Python interpreter that imports `netgen` (the `NetgenPythonPath` preference, the bundled `python`, `python3` on `PATH`; checked with `-E -c "import netgen"`). `pyNastran` is looked up with `find_spec` in FreeCAD's own Python, where the Mystran writer imports it. A missing one raises `execution_error` naming what to install, with `details.binary`. `working_dir(solver)` is a new `maxfcagent-fem-<solver>-*` directory under the system temp dir; the caller removes it.
- **Decisions** (the alternative in brackets):
  - D1: the vacuum permittivity is its own tool, `fem.vacuum_permittivity`. It has no card, values or references, and FreeCAD makes it a separate command and object (`Fem::ConstraintPython`), so it would share no parameter with `fem.material`. [A `fem.material` kind.]
  - D2: its value is an expression with its unit (`"<value> F/m"`, default `femtools.constants.vacuum_permittivity()`), so the writer reads 8.854e-12 F/m. [FreeCAD's default, which gives Elmer 8.85e-3 F/m.]
  - D3: the nonlinear material is a `fem.material` kind with a `base`, any solid `App::MaterialObjectPython`, as `FEM_MaterialMechanicalNonlinear` allows. It is linked by the base's `Nonlinear` and not added to the analysis, as FreeCAD does; the CalculiX writer reads it there. Yield points are [stress MPa > 0, plastic strain ≥ 0] with increasing strains. [A separate tool.]
  - D4: explicit `values` are checked against the material models' property types. A Quantity needs its unit, of the model's dimension; Float and Integer take numbers; String takes text; colours, arrays and files are refused. Values override the card's and clear the card's UUID, since the map no longer is that card. [Raw strings into the map.]
  - D5: a reference by name takes every element of the first kind its shape has (material: solid, face, edge; beam, rotation and fluid: edge; shell: face). Mixing kinds on one object is refused, since FEM reads one kind per object (`femutils.get_refshape_type`). [Name means the whole object, left empty.]
  - D6: beam sections are rectangle, circle and pipe, as S3 lists. FreeCAD also has Elliptical and Box; they are not exposed (open). The fluid section takes FreeCAD's liquid type names and a `settings` map of that type's own properties (by property group). Every parameter the chosen kind or section does not use is refused. [Ignore extra parameters.]
- Open: S2 says tests that need a missing binary are skipped, but CI fails on any skip (`skipped=0`, `ci.yml`). T3–T5 must resolve this, for example with tests that check the S2 error instead of skipping.
- Tests: 31 new (`test_fem_common.py` 10, `test_fem_analysis.py` 21). RED: every one failed first (no `fem_common` module, `unknown tool 'fem.analysis'`). GREEN after the vacuum permittivity unit fix. Full FreeCAD suite: ran 1600, 0 failures, 0 errors, 5 skipped (MaxProFrame is not installed locally; CI installs it). Host suite: 647 OK.
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L4: 2026-12-20. T1 found that CI fails on any skipped test (`.github/workflows/ci.yml` requires `skipped=0`), which clashes with S2's skips. CI has ccx and gmsh (bundled), but not Elmer, Z88, Mystran with pyNastran, or Netgen. The user chose (verbatim): "Testear el error en vez de saltear (recomendado)". S2 now says so. T1 committed as `8fcba06`.

L5: 2026-12-20. Native review of T1 (`a9feff8..e5a8f97`, lineage `review-ae2fc233016e47be`, lenses risk, resilience, reliability): approved and acknowledged, 8 non-blocking findings. T1 review follow-up, by the worker: the findings on `8fcba06`, test-first. Probe: `/tmp/w10t1r/probe.py`, isolated profile.
- R1-001 (Netgen probe imports from the working directory): fixed. RED proved it: a `netgen.py` planted in FreeCAD's working directory was imported and run by the bundled python. The probe now runs from a new empty temp directory. It keeps `-E` and the inherited environment, as FEM runs Netgen (`netgentools.py` `compute`: `-X utf8 -E <script>`); `-I` would also drop user site-packages, which that run keeps.
- R3-005 / R4-001 (uncached, blocking probe): fixed, except the `PYTHONPATH` point.
  - A hit or a timeout is cached per (interpreter path, mtime). A miss is not cached, so a later install is seen; a miss costs one fast interpreter start.
  - The timeout went from 30 s to 10 s, and output goes to DEVNULL, so a child process holding the pipe cannot hang the lookup.
  - The S2 error for netgen adds `details.timed_out` (the interpreters) and "<python> timed out after 10 s … not tried again until it changes or FreeCAD restarts".
  - `PYTHONPATH`/`PYTHONHOME` not fixed: FreeCAD's own Netgen run uses `-E`, so a netgen reachable only through them would fail there too. The probe and that run agree. T3 must run Netgen the same way (`-E`, inherited environment).
- R3-001 (liquid map proved for 2 of 11): fixed. A subTest for each liquid type sets one of its own settings and reads it back from the object and the result. It passed at once: all 11 groups match `ElementFluid1D` (probe).
- R3-002 (yield points rounded by `%g`): fixed. Stored with `%r`, so the validated strains are the stored ones. RED: `[[240.1234567, 0.1234567], [241, 0.12345678]]` was stored as `240.123, 0.123457` / `241, 0.123457`.
- R3-003 (bundle-before-PATH unproved): fixed. A test puts `ccx` and `gmsh` scripts on PATH and asserts the bundle's real paths win. It passed at once.
- R3-004 (Integer takes fractions): fixed. A non-whole number is refused (`OgdenExponent` 2.5 → `invalid_params`, `params.values.OgdenExponent`); a whole one is stored as an integer (4.0 → "4").
- R3-006 (`_card` re-prefix unguarded): not fixed. Every `ToolError` that `material.find_card` raises is built by `_invalid` or `_bad_reference` (`material.py:46-54`), and both always set `details.path`. No real error reaches the unguarded case, so a guard would be code without a producer.
- Tests: 6 new (`test_fem_common.py` 13, `test_fem_analysis.py` 24); focused run 37 OK, 0 skipped. The full FreeCAD suite's only failures (27) were in T3's then unfinished `test_fem_mesh.py` (`unknown tool 'fem.mesh_*'`); none in T1's files.
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.
- T3 decision taken by the parent on the worker's question: Netgen gets `engine` = "builtin" (default; the bundled legacy C++ `Fem::FemMeshShapeNetgenObject`, FreeCAD's own default) or "python" (S2 rule). The alternatives were only the Python module (always an error here and in CI) or only the built-in one.

L6: 2026-12-20. T2, by the worker: `fem.mechanical_constraint`, `fem.thermal_constraint`, `fem.flow_constraint` and `fem.electromagnetic_constraint`, every S4 constraint type (28) on references with its parameters (`tools/fem_constraints.py`). Probes: `/tmp/w10t2/probe.py`–`probe4.py`, isolated profile.
- Every `ObjectsFem.makeConstraint*` works headless. S4's "electrostatic potential" is FreeCAD 26.3's Electromagnetic boundary condition (`Fem::ConstraintElectromagnetic`; `migrate_app` maps the old `ConstraintElectrostaticPotential` to it): potential, electric flux, capacitance body, AV and magnetic flux density.
- FreeCAD computes some properties from the references and overwrites a value set on them: Force's and FluidBoundary's `DirectionVector` (from `Direction`, else the face normal); bearing, gear and pulley `Axis`, `BasePoint`, `Height`, `Radius`; gear and pulley `DirectionVector`; pulley `BeltAngle`, `BeltForce1/2`; transform `Axis`, `BasePoint`, `NameDispl`, `RefDispl`. ElectricChargeDensity `Concentrated` is read-only.
- FreeCAD accepts a bearing or plane rotation on any face, without an error. A Location or Direction it cannot use makes the object Invalid on recompute, which `fem_common.run` turns into an error, and the transaction is rolled back.
- Contact and tie: FEM reads the last element of `References` as the master and the rest as the slave (`meshsetsgetter`). `PropertyLinkSubList` keeps repeated, non-consecutive objects in order.
- FEM's writers apply centrifugal, body heat source, initial flow velocity, initial pressure and magnetization to the whole model when they have no references. CalculiX's centrifugal writer reads `RotationAxis[0]`.
- **Decisions** (the alternative in brackets):
  - D1: one tool per S4 family with a `type` enum, as `part.primitive` and `assembly.create_joint` group similar commands. Names: `fem.<family>_constraint`. [One tool per type, 28 tools; or one `fem.constraint`.]
  - D2: parameters are `values`, the type's own FreeCAD properties by name. The allowed names are taken from the object itself: not the base constraint's, not hidden, read-only or computed (as above). Each value is checked by property type: a quantity needs its unit, of the property's dimension; also float, integer, bool, enumeration, text, [x, y, z], {axis, angle}, {position, axis, angle}, rows of numbers for `AmplitudeValues` [time, factor] and `ThermalContactConductance`, and a reference for `Direction`, `Location`, `RotationAxis`. An unknown name is refused with the closest ones and the full list, like T1's fluid `settings` (D6). [Hand-named snake_case parameters per type.]
  - D3: a value that FreeCAD ignores while its switch or mode is off turns it on, e.g. xDisplacement → xFree false, VelocityX → VelocityXUnspecified false, CurrentDensity_re_1 → EnableCurrentDensity_1 and Mode Custom, TotalPower → Mode Total Power, FilmCoef → ConstraintType Convection, ForceX → TranslationalModeX Load, AmplitudeValues → EnableAmplitude. Giving the switch the opposite value is refused. [Raw properties, where a value is silently ignored.]
  - D4: references are required, except self weight and initial temperature, which refuse them (whole model), and centrifugal, body heat source, initial flow velocity, initial pressure and magnetization, where none means the whole model, as FEM's writers read it. Element kinds follow FreeCAD's task panels. Bearing, gear and pulley take one cylindrical face; plane rotation takes planar faces; a cylindrical transform takes cylindrical faces. [FreeCAD's "any face".]
  - D5: contact and tie take the slave `references` and one `master` element, appended last. [One list where the master is the last item, which grouping by object could reorder.]
  - D6: centrifugal requires `RotationAxis`. [Optional, which fails later in the writer.]
- No constraint needs an external program, so S2's binary rule does not apply here.
- Tests: 22 new (`test_fem_constraints.py`). RED: every one failed first (`unknown tool 'fem.electromagnetic_constraint'`; ran 22, 48 failures, 20 errors), except the fluid boundary `DirectionVector` refusal, which was added with its code after a probe. GREEN: focused FEM tests 59 OK, 0 skipped. Full FreeCAD suite: ran 1663, 0 failures, 0 errors, 5 skipped (MaxProFrame not installed locally). Host suite: 647 OK.
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L7: 2026-12-20. T3, by the worker: `fem.mesh_gmsh`, `fem.mesh_netgen`, `fem.mesh_refinement`, `fem.mesh_clear`, `fem.mesh_info`, `fem.mesh_to_mesh` and `fem.mesh_node_set` in `tools/fem_mesh.py`. Probes: `/tmp/w10t3/probe.py` to `probe7.py`, isolated profile.
- The bundle is built with `BUILD_FEM_NETGEN`. FreeCAD's built-in ("legacy") Netgen, `Fem::FemMeshShapeNetgenObject` from `makeMeshNetgenLegacy`, meshes headless on recompute without the Python module (a default box: 86 nodes). `FEM_MeshNetgenFromShape` uses it by default (`Mod/Fem/Netgen` `UseLegacyNetgen`, default 1).
- `GmshTools` and `NetgenTools` open preference groups when they run: `ObjectTools.__init__` opens `Mod/Fem`, and the tools also open `Fem/Gmsh` and `Fem/General`. `netgentools` opens `Fem/Netgen` when imported. `GmshTools.get_gmsh_command` looks only at the preference and `PATH`, so it misses the bundled gmsh.
- A group removed with `RemGroup` while a handle to it is still alive leaves the tree. A later `ParamGet` of the same path makes a new group that the old handle also sees, so user preferences written later still persist.
- FreeCAD's undo does not restore a `FemMesh` (probe6: undoing a FemMesh change kept the new mesh). Clearing a builtin Netgen mesh and then recomputing does not remesh it.
- **Decisions** (the alternative in brackets):
  - D1: `fem.mesh_netgen` takes `engine`. `builtin` is the default: FreeCAD's own default, which reads and writes no preference and is tested for real. `python` is `makeMeshNetgen`, under the S2 rule, with the L4 error tested. The parent approved this (L5). [A: only the Python engine, as S5 was written, which always fails here and in CI. B: only the builtin engine, dropping the S2 rule for Netgen.]
  - D2: a new mesh goes into the named analysis, or the document's only one, or into none when the document has no analysis. FreeCAD meshes outside an analysis too. Several analyses with none named is refused. [Always require an analysis, as `fem_common.run` does.]
  - D3: Gmsh uses FEM's `GmshTools` to write the .geo with every refinement and group. The tool runs the gmsh found by `fem_common` itself, with `subprocess.run` and a timeout (default 300 s, as `mesh.remesh_gmsh`), in a `working_dir("gmsh")`. The directory is removed after the run, and the object's `WorkingDirectory` is put back. [`GmshTools.run`/`create_mesh`, which use QProcess, have no timeout and look for gmsh only on `PATH`. Or `tools/mesh.py`'s own .geo, which has no FEM refinements.]
  - D4: FEM's tools run inside `_no_new_fem_preferences`, which removes the empty `Mod/Fem/...` groups they create. Existing values are only read, for example `NumOfThreads`. [Rewriting FEM's .geo and Netgen writers so they never open a group.]
  - D5: a `FemMesh` is replaced only after a run produced nodes and elements, and is put back if the call fails afterwards. Undo cannot restore it. [Relying on the transaction abort.]
  - D6: one `fem.mesh_refinement` tool with `kind` (region, boundary_layer, group, distance, manipulate, advanced, shape, transfinite_curve/surface/volume) and `settings`. Settings are the kind's FreeCAD properties, checked by property type; link settings must be refinements of the same mesh. Region needs `CharacteristicLength` > 0 and boundary_layer needs `MinimumThickness` > 0, or Gmsh ignores them. Gmsh meshes take every kind, Python Netgen meshes only regions, and builtin Netgen meshes none. [One tool per kind.]
  - D7: a new Gmsh mesh is 2nd order, as `FEM_MeshGmshFromShape` makes it. A new Netgen mesh is `Moderate`, and a Python one has `EndStep` `OptimizeVolume`, as `FEM_MeshNetgenFromShape` sets them. A remesh keeps every setting it is not given.
  - D8: a node set is a `Fem::FemSetNodesObject` linked to the mesh and not added to the analysis. Its nodes are given by number and/or taken from the nodes on shape elements (`getNodesBy*`). [The GUI's box selection only.] Clearing groups is `fem.mesh_clear` with `groups: true` (FEM_MeshClearGroups).
- Tests: 21 new (`test_fem_mesh.py`). RED: every one failed first (`unknown tool 'fem.mesh_gmsh'` / `'fem.mesh_netgen'`). GREEN after fixing the test's state helper, which compared repr addresses. Netgen's Python module is missing, so the L4 test asserts the S2 error and an unchanged document. A fake `python3` that "imports" netgen runs `netgentools` and proves that no preference is written; it fails with the guard disabled. Not covered: the Python Netgen success path (module missing); the Gmsh no-preference test only catches the first Gmsh call in a process (the guard itself is proven by the fake-Netgen test and a mutation check). Full FreeCAD suite: ran 1663, 0 failures, 0 errors, 5 skipped (MaxProFrame).
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L8: 2026-12-20. T4, by the worker: `fem.solver`, `fem.equation`, `fem.solvers` and `fem.write_input` in `tools/fem_solver.py`, plus `prepare()` for T5. Probes: `/tmp/w10t4/probe.py`, `probe2.py`, isolated profile.
- `fem.solver` makes CalculiX (not the legacy ccxtools solver, L2), Elmer, Z88 or Mystran in the analysis. Its `analysis_type` is the solver's AnalysisType: CalculiX static, frequency, thermomech, check, buckling, electromagnetic; Z88 static, test; Mystran static. Elmer has none: its equations and `SimulationType` decide what it solves. `fem.equation` adds any of the ten Elmer equations to an Elmer solver, by default the document's only one.
- `fem.solvers` reports ccx, ElmerGrid, ElmerSolver, z88r, mystran and pyNastran through `fem_common.find_binary`: found or not, path, version, and what to install when missing. It writes nothing.
- `fem.write_input` writes the input into `fem_common.working_dir(<kind>)` and returns the files and the commands a run would execute. CalculiX writes `Mesh.inp`. Elmer writes `case.sif`, `mesh.unv` and `ELMERSOLVER_STARTINFO`. Z88 writes `z88i1.txt` and the other `z88*.txt` files. Mystran writes `.bdf`, and without `pyNastran` it gets the S2 error (S6).
- `prepare(tool, solver, programs=False)` returns `Prepared(kind, tools, working_dir, input_file, commands, env)`. T5 runs `commands` in order with `Popen` in `working_dir` with `env` added, then calls `tools.update_properties()` on the main thread. `tools` is the solver's own `CalculiXTools`, `ElmerTools` or `Z88Tools`, and None for Mystran. With `programs=True`, a missing program raises the S2 error before anything changes.
  - Commands: CalculiX `[[ccx, "-i", deck]]` (env OMP_NUM_THREADS, PASTIX_MIXED_PRECISION); Elmer `[[ElmerGrid, "8", "2", <wd>/mesh.unv, "-out", wd], [ElmerSolver]]` (env OMP_NUM_THREADS); Z88 `[[z88r, "-t", "-<SolverType>"], [z88r, "-c", "-<SolverType>"]]`; Mystran `[[mystran, "<name>.bdf"]]`.
- Found while reading FreeCAD's code:
  - `CalculiXTools.prepare` computes `check_member_for_solver_calculix` and ignores the result.
  - An integer-constraint property is clamped silently: `EigenmodesCount` 1000 becomes 100.
  - A wrong unit raises "Not matching Unit!".
  - `ccx -v` exits with 201 but prints "This is Version 2.23".
  - Making a solver opens the empty FEM preference groups Ccx, Elmer, Mystran and Z88. FEM's own code does this; no value is written.
  - For T5: `ElmerTools._load_vtk_results` sets `pipeline.ViewObject` without checking GuiUp, which would fail headless. Mystran's results need `hfcMystranNeuIn`, which is missing.
- **Decisions** (the alternative in brackets):
  - D1: `fem.write_input` changes the document. It sets the solver's WorkingDirectory in one undo step, because the solver's tools read the results from there (T5). [Write the input and restore the property.]
  - D2: no QProcess. `ElmerTools.prepare` blocks on ElmerGrid with `waitForFinished(-1)`, and so does `Z88Tools.compute` on its test pass. So the tools write Elmer's input with its writer and `FemMesh.write`, and ElmerGrid becomes the run's first command. Z88's test pass is likewise the run's first command. Writing needs no program, except pyNastran for Mystran. Elmer runs as a single task, not MPI. [Call `ElmerTools.prepare`, which runs ElmerGrid during the write with no time limit.]
  - D3: settings are the object's own properties, checked by type: choice, true/false, integer, number, text, list, or a quantity with its unit. A value FreeCAD would change is refused. `analysis_type` is its own parameter, and `settings.AnalysisType` is refused. Later changes go through `object.set`. [Raw setattr, which clamps silently.]
  - D4: `write_input` refuses, before any change: a solver in no analysis; no mesh, several meshes, or an empty mesh; CalculiX's own model check; an Elmer solver with no equation; the legacy ccxtools solver. [FreeCAD's prepare, which ignores the CalculiX check.]
  - D5: versions come from `-v` for ccx and ElmerSolver (10 s limit) and from package metadata for pyNastran. ElmerGrid, z88r and mystran report null, since they have no version option and running them could start work. [Run each program.]
- Tests: 14 new in `test_fem_solver.py`. RED: every one failed first (`unknown tool 'fem.solver'`). L4: ccx is run on the written input and its results are loaded with `CalculiXTools.update_properties()`. Elmer, Z88 and Mystran (pyNastran) are missing here, so their tests assert the S2 error, an unchanged document and no leftover working directory. Not covered: Mystran's write path with pyNastran installed, real Elmer/Z88/Mystran runs, Z88 analysis_type "test". Full FreeCAD suite: ran 1663, 0 failures, 0 errors, 5 skipped (MaxProFrame).
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L9: 2026-12-20. Native reviews, both approved and acknowledged, every finding non-blocking:
- `review-7c2d9d64b6d7294d` (`e5a8f97..8937d9f`: T1 fixes + T2; lenses risk, resilience, reliability). Findings R3-001 (AmplitudeValues/ThermalContactConductance stored with `%g`), R3-002 (a value and its formula both accepted), R3-003 (contact/tie master on the slave's object unproved; master among the slaves accepted), R3-004 (many D3 switch mappings untested; switches set before values are checked), R3-005 (flaky, leaky Netgen timeout test), R3-006/R4-001 (a single probe timeout cached for the whole session), R4-002 (an unusable temp dir raises a raw OSError from the Netgen probe). A worker fixes them in parallel with T5 (T2 review follow-up).
- `review-dd5d0a55dd5aba8a` (`8937d9f..45912a0`: T3 + T4). Findings, queued for after T5 because they touch `fem_mesh.py` and `fem_solver.py`, which T5 builds on:
  - R1-001 (WARNING, risk): string refinement settings (the advanced refinement's `Equation`) reach the .geo that gmsh runs; if GmshTools does not escape quotes, a value could inject .geo statements such as `System`. Check the writer; refuse quotes and newlines if it does not escape them.
  - R1-002: `fem.solvers` runs `ccx -v`/`ElmerSolver -v` in FreeCAD's working directory; run them from a fresh empty temp dir.
  - R3-001/R4-001: undo does not restore a FemMesh (L7), so `fem.mesh_clear` and a remesh are not really undoable; say so in the tool docs and results, and test what undo does restore.
  - R3-002: builtin Netgen failure path untested; a failed remesh could report the stale mesh.
  - R3-003: `_setting`'s fallback treats unknown property types as refinement links; refuse unknown types explicitly.
  - R3-004: mesh tests watch the whole temp dir; filter on the working-directory prefix.
  - R3-005: Elmer's `mesh.unv` is a plain `FemMesh.write`; prove it carries the boundary groups `case.sif` targets, as FEM's own `ElmerTools.prepare` exports them.
  - R3-006: Z88 `analysis_type` "test" branch untested.
  - R4-002: every `fem.write_input` leaves a `maxfcagent-fem-*` dir with the full deck, never removed; repeated writes grow the temp dir (RAM on tmpfs). Remove the previous working directory when a new one replaces it, and the directory when the transaction aborts.

L10: 2026-12-20. T5, by the worker: `fem.solve`, `fem.status` and `fem.cancel` in `tools/fem_run.py`. Probes: `/tmp/w10t5/probe.py` to `probe4.py`, isolated profile.
- `fem.solve` finds the solver, refuses before any change, then in one transaction calls `fem_solver.prepare(tool, solver, programs=True)`. That writes the input into a new `maxfcagent-fem-<kind>-*` directory, sets `WorkingDirectory` and gives the S2 error for a missing program. Then `fem.solve` starts the first command with `Popen` and returns the run id at once, with the working directory, the log and the commands.
- The run's state is kept in a module registry, keyed by a `uuid4` hex id. Every `fem.solve`, `fem.status` and `fem.cancel` call advances every run: it polls the process; after an exit code of 0 it starts the next command, so a chain advances only when one of these tools is called; it stops at a non-zero exit (failed, with the exit code and the program's name); it orphans a run whose document, solver or analysis is gone.
- `fem.status` reports run, state, document, solver, kind, working_dir, log, step/steps, exit_code, results, message, and `log_tail` (the last 20 lines of at most the last 4 KB). The first `fem.status` that sees every command exit with 0 loads the results in one transaction (one undo step, with `verification`). It never loads them again.
- Each command's output goes to `solver.log` in the working directory (stdout and stderr, stdin from DEVNULL), never to a pipe.
- Found by probing:
  - FreeCAD gives the same Python object for a document or object each time it is looked up. A deleted object reads `getObject` None. A closed document raises ReferenceError on access. A reopened document with the same name is a new object.
  - The bundled ccx is built without PARDISO and PaStiX: `MatrixSolverType` pardiso or pastix stops it with "*ERROR in linstatic: the PARDISO library is not linked" and exit code 201. A singular model (all displacements free) still exits 0.
  - freecadcmd runs `atexit` at a normal exit. `run_tests.py` and `headless_serve.py` leave with `os._exit`, which skips it.
  - FEM's own Mystran run reads results only through `hfcMystranNeuIn`, an outside module that FreeCAD does not ship.
- **Decisions** (the alternative in brackets):
  - D1: no thread, no QProcess, no timer. Runs advance only when `fem.solve`, `fem.status` or `fem.cancel` is called, on the calling thread. [A watcher thread, which would touch the document off the main thread; or QProcess, which needs an event loop (L2).]
  - D2: each command runs in its own process group (`start_new_session`). Cancel and orphaning kill the whole group with SIGKILL (only while the process is not yet reaped, so its pid is still ours), then `wait()`, so no zombie is left. [`Popen.kill()` on the direct child only; the mutation check proved it leaves the child running.]
  - D3: cancelling a run that is not running is an `invalid_params` error naming its state. Nothing changes. [A silent no-op.]
  - D4: a run is orphaned, killed and never loaded when its document was closed (or replaced by another of the same name), its solver or analysis was deleted, or the solver left the analysis. The check uses object identity. The process is killed on the next `fem.*` run call, not at the moment the document closes. [A document observer that kills at once: a second observer next to S10's.]
  - D5: at FreeCAD's normal exit an `atexit` handler kills and reaps every running solver. Exits through `os._exit` (`headless_serve.py`, `run_tests.py`) skip it. Open: `headless_serve.py` should call `fem_run._kill_all()` in its `finally` (outside T5's surfaces). [Solvers that outlive FreeCAD.]
  - D6: one run per solver. A second `fem.solve` is refused (`params.solver`, with `details.run`) while the previous run is running or has finished without being read. [Several runs sharing the solver's `WorkingDirectory` and `Results`.]
  - D7: the three tools are not registry-mutating. `fem.solve` and `fem.status` open their own transaction through `executor.run_transaction`. If the solve transaction fails after the process started, the process is killed and its directory removed. Both refuse to run inside a batch or any other open transaction: a batch rollback cannot stop a solver, and loading the results is its own undo step. [Registry-mutating, where an aborted batch would leave a running solver.]
  - D8: Elmer's results load through `_load_vtk_results` and `_load_dat_results`. The AttributeError from the view defaults that FreeCAD sets without checking GuiUp is ignored only when there is no GUI and the new pipeline has no ViewObject (L8). [Our own copy of FreeCAD's pipeline code.]
  - D9: Mystran gets an S2-style error at solve time. It checks `mystran`, then `pyNastran`, then the `hfcMystranNeuIn` reader (`details.binary`), before anything changes. With the reader present, the results load as `femsolver/mystran/tasks.py` loads them. [Running it and reporting "results unavailable".]
  - D10: the loader puts the solver's `WorkingDirectory` back to the run's directory if it changed, for example after an undone `fem.solve`. The working directory is kept in every state, because it holds the log.
  - D11: no preference guard on loading. FEM's tools open the empty groups `Mod/Fem/General` and `Ccx` as FreeCAD does, and no value is written.
- Tests: 11 new (`test_fem_run.py`). RED: all 11 failed first (`unknown tool`); GREEN with 0 skipped.
  - Real ccx: a run loads its results once, in one undo step; a pardiso failure reports exit 201 and the log tail; a closed document is never loaded into another of the same name; unknown run ids and calls inside a batch are refused.
  - A fake ElmerSolver script first on PATH, asserted to be the one found (no code seam): cancel kills the solver and its child, with no zombie; a second solve is refused; a run is orphaned when its solver or analysis is deleted; the commands run in order and Elmer's results load headless; a failing first command stops the chain; the log tail is bounded.
  - A second freecadcmd exits normally with a run going, and its solver and the solver's child are gone afterwards.
  - L4: Elmer, Z88 and Mystran are missing here, so the test asserts the S2 error, an unchanged document, no new directory and no child process.
  - A mutation check (no group kill, no atexit) made 4 tests fail.
  - Full FreeCAD suite: ran 1680, 0 failures, 0 errors, 5 skipped (MaxProFrame). Host suite: 647 OK.
- Not covered: real Elmer, Z88 and Mystran runs; Mystran with pyNastran and the reader installed (`_load_mystran` never ran); Elmer's view defaults under the GUI (T7's macro check); the `WorkingDirectory` restore after an undone solve; process cleanup when the headless bridge exits (D5).
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L11: 2026-12-20. T2 and T1 review follow-up, by the worker: the native review of `e5a8f97..8937d9f` (L9) approved them with 7 non-blocking findings on `fem_constraints` and `fem_common`'s Netgen probe; each one is handled test-first. Probe: `/tmp/w10t2r/probe.py`, isolated profile.
- R3-001 (rows rounded by `%g`): fixed. `AmplitudeValues` and `ThermalContactConductance` rows are stored with `%r`, as T1's yield points are. FEM's CalculiX writer copies each row verbatim (`write_amplitude.py`). RED: `[[0.1234567, 0.98765432], [0.1234568, 1]]` was stored as `0.123457, 0.987654` / `0.123457, 1`, so two distinct times became equal.
- R3-002 (a value and its formula both accepted): fixed. A numeric component value now also needs its formula switch off (xDisplacement → hasXFormula false; VelocityX → VelocityXHasFormula false, for flow and initial flow velocity). So giving it with its formula, or with the formula switch on, is refused through D3's switch rule.
- R3-003 (master ordering on one object): proved and fixed for tie. FreeCAD merges a slave and a master on one object into one entry, master last (`(Box, ('Face3', 'Face1', 'Face2'))`); FEM flattens References element by element and reads the last one as the master. A test proves this for contact and tie. A tie whose master is also one of its slaves is refused (`params.master`).
- R3-004 (D3 mappings without positive tests): fixed. One subTest per mapping (82) reads the switch back from the object and the result. A misnamed switch is already a typed error: the registry turns any exception into `execution_error` (`registry.py:96-97`), and the transaction rolls back; a test with a planted bogus switch proves it, so no guard was added.
- R3-005 (non-hermetic timeout test): fixed. Every `test_fem_common` test starts and ends with an empty probe cache, and the timeout test probes only the planted script.
- R3-006 / R4-001 (a timeout cached for the whole process): fixed. A timeout is kept for `_PROBE_RETRY` = 300 s, then probed again. The error says "not tried again for 300 s or until it changes".
- R4-002 (an unusable temp dir raised a raw OSError): fixed. It is now a miss, and `require_binary` raises the S2 error.
- **Decisions** (the alternative in brackets):
  - D1: a value and its formula are exclusive through the existing switch rule. [A separate list of exclusive pairs.]
  - D2: a probe timeout is retried after 300 s. [Retry once with a longer timeout before caching.]
  - D3: only a tie refuses a master that is also a slave. A contact accepts it (self contact), as FEM's `meshsetsgetter.py` notes ("contact: master and slave could be the same face"; "tie: master and slave have to be separate faces"). [Refuse it for both, as the review asked.]
- Tests: 6 new (`test_fem_constraints.py` 26, `test_fem_common.py` 15) and 7 new refusal subTests. RED: ran 41, 17 failures, 2 errors. GREEN: focused 41 OK, 0 skipped. Full FreeCAD suite: ran 1680, 0 failures, 0 errors, 5 skipped (MaxProFrame). Host suite: 647 OK.
- Not covered: a real interpreter whose cold start exceeds 10 s (simulated with a script); self contact as a CalculiX run.
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L12: 2026-12-20. Native review `review-17db0b1f09057353` (`b0d777f..cb660a4`: T5 + the T2 follow-up; lenses risk, resilience, reliability; escalated Risk item 4): approved and acknowledged, 7 non-blocking findings. R3-001..R3-004, R4-001 and R4-002 (fem_run: cancel's `details.state` on a finished unread run, Elmer's AttributeError guard on a second run, the "solver left its analysis" orphan test, the D10 restore test, working directories and registry entries never removed, the headless bridge exit) went to the T3-T4 follow-up worker. R3-005 (the Netgen retry test expected a fresh `/bin/sh` start within the patched 0.5 s probe timeout, flaky on a loaded runner) is fixed by the parent: only the hung leg runs under the short timeout. `test_fem_common.py` 15 OK; `user.cfg` md5 unchanged.

L13: 2026-12-20. T3-T4 review follow-up and T5 D5, by the worker: the findings of native reviews `review-dd5d0a55dd5aba8a` (T3-T4, L9) and `review-17db0b1f09057353` (T5, L12), plus T5's open D5, each test-first through the public tools. Probes: `/tmp/w10t34r/probe.py`, `probe2.py`, isolated profile.
- R1-001 (.geo injection, security): fixed. FEM's `GmshTools` writes the advanced refinement's `Equation`, `M11`-`M33` as `'<text>'` and `ResultField` inside `'...'` and an unquoted `Include` (`adaptivetools.generate_view_code`), all unescaped; gmsh accepts single-quoted strings and runs `System`. RED proved it: `1'; System "touch <marker>"; Field[1].F = '1` was accepted, and the next remesh created the marker. Every text setting of a refinement now refuses `'`, `"`, `;`, `\` and control characters (`invalid_params`, `params.settings.<name>`); the payload is refused and never runs. These eight are the only text settings of any kind (probe; the test asserts the list). Labels and mesh group names never reach the .geo (groups are written as `Vertex`/`Edge`/`Face`/`Solid` + index; named groups are added to the FemMesh afterwards); a group whose label carries a `System` payload meshes and runs nothing.
- R1-002 (`-v` in FreeCAD's cwd): fixed. `fem.solvers` runs `ccx -v` and `ElmerSolver -v` in a new empty `maxfcagent-version-*` temp directory, removed afterwards.
- R3-001 / R4-001 (undo does not restore a FemMesh): now said honestly, no undo mechanism invented. A remesh's result and every `fem.mesh_clear` result have a `note` ("FreeCAD's undo does not restore a FEM mesh: ..."), and the three tool docs say it. Tests: undoing a remesh puts the settings back but keeps the new nodes; undoing a clear restores the document's objects, and the mesh stays cleared until a remesh.
- R3-002 (stale builtin Netgen mesh reported as success): fixed. The builtin path checks the object's state after recompute and fails with FreeCAD's status text; the mesh and the document are unchanged. RED: the call reported the old 89-node mesh as success.
- R3-003 (`_setting` fallback): fixed. Only `App::PropertyLinkList` is read as refinement names; any other unknown type is refused (`invalid_params`, naming the type).
- R3-004 (mesh tests watch the whole temp dir): fixed. `temp_entries` globs `maxfcagent-fem-*`.
- R3-005 (Elmer `mesh.unv`): proved, no fix needed. FEM's `ElmerTools.prepare` exports the same mesh; the test compares: `mesh.unv` is byte-identical, and every `Body`/`Boundary Condition` name in `case.sif` is a group in it.
- R3-006 (Z88 "test"): tested; the commands are only `[[z88r, "-t", "-sorcg"]]`.
- R4-002 (`maxfcagent-fem-*` left forever) with T5 R4-001 (runs and directories never pruned): fixed by one rule, `fem_run.release(solver, previous)`. When `fem.write_input` or `fem.solve` replaces a solver's working directory, the solver's finished runs are forgotten and their directories and the previous one are removed, each only if it is ours (directly under the system temp dir, `maxfcagent-fem-` prefix) and no active run uses it. A run whose document, analysis or solver is gone drops its references at once (killed if running); the next `fem.status` reports it one last time with its log tail, then it is forgotten and its directory removed. A forgotten run id gives `bad_reference` ("forgotten"). `fem.write_input` now runs its own transaction; its new directory is removed if the transaction aborts, and the previous one only after the commit.
- T5 D5 / T5 R4-002 (bridge exits with `os._exit`): fixed. `headless_serve.py` calls `_stop_fem_solvers()` in its existing `finally`, which calls `fem_run._kill_all()` only when `fem_run` is already imported and prints any exception. A host test drives the real bridge with a fake Elmer: after stdin closes, the solver and its child are gone. RED, with the call commented out: "the solver outlived the bridge".
- T5 R3-001: `fem.cancel` on a finished, unread run reports `details.state` "finished". T5 R3-002: `_load_elmer` ignores the AttributeError only when this load created exactly one new pipeline without a ViewObject, headless; a run whose loader fails before reading is now "failed" (RED: it was "done" with the old pipeline). T5 R3-003 (solver left its analysis) and R3-004 (D10 restore after an undone solve): tested, passed at once.
- **Decisions** (the alternative in brackets):
  - D1: text settings refuse `' " ; \` and control characters. [Escaping them ourselves, which the .geo syntax does not define for these strings; or a whitelist of math characters, which would also limit `ResultField` names.]
  - D2: `fem.write_input` opens its own transaction and is refused inside a batch, as `fem.solve` is (T5 D7). [Staying registry-mutating, where an aborted batch would leak the new directory or point the solver at a removed one.]
  - D3: a solver's previous working directory and its finished runs are released when a new `fem.solve` or `fem.write_input` of that solver commits; a finished run keeps its log until then. [Keeping every directory while FreeCAD runs; or removing it as soon as the results load, which loses the log.]
  - D4: "ours" means directly under the system temp dir with the `maxfcagent-fem-` prefix, so a directory left by an earlier session is removed too. [Only directories made in this process.]
  - D5: undo of a remesh or clear is not made to work; the result and the tool doc say so. [A copy of the FemMesh kept to restore it on undo: a new undo mechanism.]
  - D6: the bridge kills solvers only if `fem_run` is already imported. [Importing `fem_run` in the `finally`, which could fail or load FEM at exit.]
- Not covered: a real Elmer, Z88 or Mystran run. After an undo of `fem.write_input`, `WorkingDirectory` can point to a removed directory (D10 resets it for runs only). Solver text settings in `.inp`/`.sif` are not checked: neither file is executed.
- Tests: 18 new (`test_fem_mesh.py` 27, `test_fem_solver.py` 19, `test_fem_run.py` 17, `tests/host/test_headless_serve.py` 4), two existing tests extended. RED: ran 19, 10 failures, 6 errors; the host test failed. GREEN: focused 19 OK, 0 skipped. Full FreeCAD suite: ran 1697, 0 failures, 0 errors, 5 skipped (MaxProFrame). Host suite: ran 648, OK.
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L14: 2026-12-20. Native review `review-c916ebfcfb66d9d3` (`fede1e1..b6a60fd`, the L13 follow-up; escalated Risk item 2): approved and acknowledged, 11 non-blocking findings, to fix before `feat/wave10-run` is published (after the T5 verifier, which runs on `b6a60fd`):
- R1-001 / R3-004: the .geo guard checks text settings only at `fem.mesh_refinement`; a value set through `object.set` or loaded from a saved document still reaches the .geo and runs `System` on the next remesh. Validate the stored text settings in `fem.mesh_gmsh` right before GmshTools writes the .geo, and test both routes.
- R3-001 / R4-001: `_remove` compares `realpath(folder)` with the raw working directories in `_active_dirs()`; with a symlinked temp dir (TMPDIR through a symlink, macOS `/var`) the active-run guard never matches and `fem.write_input` during a run deletes the running solver's directory. Normalise both sides; test with a symlinked TMPDIR.
- R1-002: D4 removes any `maxfcagent-fem-*` directory a solver points at, including one an active run of another session (the same saved document open in the GUI and the headless bridge) is using. Decide and document.
- R3-002 / R4-003: a detached run (document closed, solver or analysis gone) is forgotten only when `fem.status` queries its id; never queried, its directory and registry entry stay all session.
- R3-003 / R4-002: `fem.write_input` during a running or finished-unread run writes a new directory that the later load (D10 restore) leaves unreferenced forever; the test hides it with its own cleanup.
- R3-005: `_stop_fem_solvers()` runs after `bridge.stop()` without its own guard; if `stop()` raises, solvers are not killed.
- R3-006: tab, other C0 controls and DEL are refused but not tested.

L15: 2026-12-20. Independent verifier of T5 at `b6a60fd` (Risk item 4): every S7 bullet and S2 on `fem.solve` pass; no blockers. FreeCAD suite 1697 OK (5 MaxProFrame skips), host 648 OK; `user.cfg` md5 unchanged. Adversarial probes passed: 300 status calls during a run (no document change); cancel racing ccx's own finish (no child or zombie left); two concurrent solvers in one document; a closed document replaced by one with the same name (orphaned, nothing loaded, directory removed); solve-undo-solve; deleting the working directory mid-run; normal FreeCAD exit with three runs going (all six processes gone); batches refused. Unverified: real Elmer, Z88 and Mystran runs; a missing ccx; bridge exit on SIGTERM. Findings, fixed with L14 in one pass:
- F1 (should-fix, `fem_run.py:275-283`): an Elmer run whose commands exit 0 but write no result file is `done`, with an empty `SolverElmerResult` pipeline (FreeCAD's `elmertools.py:146-150` swallows every exception from `_collect_multiframe`). CalculiX in the same case is `failed`. Treat a pipeline with no points as a failed load.
- F2 (should-fix, `fem_run.py:82`, `128`): the process group is killed only while the leader is unreaped; a solver that exits leaving a child (`sleep 30 &; exit 0`) leaves that child alive past the run, cancel and exit. `killpg` stays safe after the leader exits, since Linux does not reuse a group id while a member lives.
- F3 (should-fix, `tests/freecad/test_fem_run.py:43-45`): `children()` can raise `FileNotFoundError` when a thread exits between listing and opening; catch it per thread.
- N1 = L14 R3-002/R4-003 (orphaned run kept until queried); N2 = L14 R3-003/R4-002 (write_input directory left after the D10 restore); N3: after a normal exit the working directories stay until D4's rule removes them; N4: `fem.cancel` is allowed inside a batch and a rollback does not undo it (document unchanged; harmless).
- Also observed: without a locale, `run_tests.py` crashes printing a non-ASCII traceback and freecadcmd exits 0 with no summary line (CI greps the summary line, so CI would still fail it).

L16: 2026-12-20. L14-L15 follow-up, by the worker: the findings of native review `review-c916ebfcfb66d9d3` (L14) and the T5 verifier (L15), each test-first through the public tools. Probes: `/tmp/w10fix3/probe_link.py`, `probe_tx.py`, isolated profile.
- L14 R1-001 / R3-004 (.geo guard only at `fem.mesh_refinement`, security): fixed. `fem.mesh_gmsh` on an existing mesh checks every text setting of every refinement that GmshTools writes into the .geo, before anything changes: its `MeshRefinementList` and the refinements those link through `Refinement`/`Refinements` (the probe proved a linked-only refinement's `System` payload ran). A bad value is refused with `invalid_params`, `params.mesh` and `details.refinement`/`details.property`; gmsh does not run and the document is unchanged. RED: three routes (`object.set`; a payload saved and reopened; a linked refinement) were all accepted. GREEN: refused, no marker created.
- L14 R3-001 / R4-001 (symlinked temp dir): `_active_dirs()` now uses real paths like `_remove`; the symlinked-TMPDIR test passed at once (`working_dir` already returns a real path).
- L14 R1-002 (another session's active run): fixed. Only directories this FreeCAD process made are removed (`fem_solver._MADE`, filled by `prepare`), and only when no active run uses them. RED: a directory made outside `prepare` was removed by `fem.write_input`; now kept.
- L14 R3-002 / R4-003, L15 N1 (detached runs kept all session): fixed. `fem.status` still reports a detached run once; if nobody asks, any later run call forgets it and removes its directory `_DETACHED_GRACE` = 300 s after it was found gone.
- L14 R3-003 / R4-002, L15 N2 (`fem.write_input` directory left after the D10 restore): fixed. When the load puts `WorkingDirectory` back to the run's directory, it removes the replaced directory after the commit (if this process made it and no active run uses it). The test lost the cleanup that hid this; it covers running, finished-unread, and solve → undo → `fem.write_input` → finish.
- L14 R3-005: `_stop_fem_solvers()` runs first in the `finally`; a host test with a fake bridge whose `poll` and `stop` raise proves `_kill_all` runs.
- L14 R3-006: tab, ESC and DEL are in the breakout test for all eight text settings (already refused).
- L15 F1 (Elmer exits 0 with no result → `done`): fixed. The load is `failed` when the run's `Result` folder has no result file of the run's format or the last pipeline has no points ("ElmerSolver exited with 0 but left no result: …"); the transaction rolls back.
- L15 F2 (children left after the leader exits): fixed. `_Run.poll` sees the exit with `waitid(WNOWAIT)` and kills the process group while the unreaped zombie still holds the group id, then reaps; RED (`sleep 300 &` in the fake commands) → GREEN.
- L15 F3: `children()` catches FileNotFoundError per thread.
- Verifier regressions added: cancel racing ccx's end; two CalculiX solvers of one document at once; ElmerGrid/ElmerSolver without a shebang (`execution_error` "could not start", nothing changed). All passed at once.
- Found: `doc.removeObject` outside a transaction leaves the next tool's transaction open; the detached-run test deletes through `object.delete`.
- **Decisions** (the alternative in brackets):
  - D1: stored text settings are checked in `fem.mesh_gmsh` before any change, over the refinement list and its links. [Checking right before `write_gmsh_input_files`, after the call's own changes.]
  - D2: only directories this process made are removed (replaces L13 D4); a directory left by an earlier session that exited or was killed stays for the OS to clean. [A pid marker in each directory, skipped while that pid lives.]
  - D3: a detached run is forgotten on any run call 300 s after it was found gone. [Forgetting it at once, which could lose the orphaned report.]
  - D4: a load that puts `WorkingDirectory` back removes the replaced directory; undoing that load points the solver at a removed directory, as after an undone `fem.write_input` (L13).
  - D5: a command's process group is killed when it exits, before reaping. [killpg after reaping, which can hit a reused group id.]
- Tests: 9 new (`test_fem_mesh.py` 1, `test_fem_run.py` 7, host 1), 5 changed. RED: focused ran 12, 12 failures and 1 error across 7 tests; host test failed. GREEN: focused 12 OK; `test_fem_mesh` + `test_fem_solver` + `test_fem_run` 71 OK. Full FreeCAD suite: ran 1705, 0 failures, 0 errors, 5 skipped (MaxProFrame). Host suite: ran 649, OK.
- Not covered: real Elmer, Z88 and Mystran runs; `poll` without `os.waitid` (non-Linux fallback, the old behaviour).
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L17: 2026-12-20. Native review `review-26857186f185fec2` (`8c354f8..6311dde`, the L16 follow-up; escalated Risk item 2): approved and acknowledged, 3 non-blocking findings, left as follow-ups (T6 for R3-001, which concerns loading results):
- R3-001: the Elmer no-result guard checks only that the last pipeline has points; if FreeCAD's loader fails before re-reading a reused pipeline, the previous run's data is reported `done`.
- R3-002: the detached-run test patches the grace to 0, so it proves neither that `fem.status` still reports the run before the grace ends nor that the grace counts from the first detection.
- R4-001: directories from earlier sessions are no longer reclaimed (L16 D2's trade-off); a per-directory owner marker (pid plus start time) would restore it safely.
`feat/wave10-run` (T5 and the review follow-ups L11-L16) is published as one PR.

L18: 2026-12-20. CI of the `feat/wave10-run` PR failed once (1705 ran, 1 error): `test_cancel_kills_the_solver_and_its_children` raised `ProcessLookupError` in the test helper `alive()`, because the killed process exited between opening and reading `/proc/<pid>/stat`. A race in the test, not in `fem_run`: the process was gone, which is what the test asserts. `alive()` now treats `ProcessLookupError` like `FileNotFoundError` (gone).

L19: 2026-12-20. T6, by the worker: `fem.results`, `fem.result_values`, `fem.result_filter`, `fem.results_purge` and `fem.result_export` in `tools/fem_results.py`, plus L17 R3-001 in `fem_run.py`. Probes: `/tmp/w10t6/probe1.py` to `probe9.py`, isolated profile.
- `fem.results` reads, per frame, each field's minimum and maximum: a scalar with the point where each occurs; a vector's magnitude with those points plus each component's range; a tensor's component ranges (xx, yy, zz, xy, yz, xz). It works on a pipeline (every frame, or `frame`) or any filter (its pipeline's current frame), on all fields or the `fields` given, and changes nothing. The pipeline also reports `frame_type` and `frame_unit`.
- `fem.result_values` gives the values at a `point`, or at 2 to 10000 evenly spaced samples along a `line`, using VTK's probe filter. A point outside the mesh reports `inside` false and no values. It changes nothing.
- `fem.result_filter` adds one of nine filter kinds to a pipeline as one undo step: clip_region, clip_scalar, cut, warp, contours, glyph, data_along_line (returns its samples), data_at_point (returns its values) or calculator. Clip region and cut need a `function` (plane, sphere, box or cylinder), made in the pipeline's single function provider. `fem.results_purge` is FEM_ResultsPurge (`resulttools.purge_results`) on an analysis and reports what it removed. `fem.result_export` writes one frame as CSV or binary legacy `.vtk` through `check_target` and `write_atomic`.
- Found by probing:
  - A pipeline's `Data` is a `vtkMultiBlockDataSet` with one block per frame; each block's field data has `TimeValue`; the pipeline's `TimeInfo` is [type, unit]. The `Frame` choices are locale-formatted text ("1,13 kHz").
  - CalculiX results are in mm, N, MPa and K. A force's internal unit is mN: the T4/T5 test beam's `Force = 1000` is 1 N; T6's beam uses "1000 N".
  - `pipeline.Data` returns a new copy on every read. `read` marks the pipeline Touched, and an abort restores its data; a direct `Data = <vtk object>` is not restored by an abort.
  - In a Serial pipeline (FreeCAD's default) each filter reads the previous filter's output. A clip region keeps whole cells unless `CutCells` is set. The scalar clip's `Value` is silently clamped to the field's range. The warp filter rescales `Factor` itself when `Vector` changes. The enumerations fill only after a recompute.
  - Data along line and data at point fill their plot lists only for a field chosen in read-only properties; headless they stay [0]; their output datasets carry every field.
  - A calculator whose expression VTK cannot parse has no error state: its field is simply missing.
  - `ObjectsFem.makePostVtkFilterCutFunction` makes a ClipFilter (a FreeCAD bug), so the cut is added as `Fem::FemPostCutFilter` directly.
  - `writeVTK` on a pipeline writes only `.vtm` plus a folder, and silently nothing for other extensions.
  - Purging a pipeline removes its filters and its function provider; undo brings them back with their data.
- **Decisions** (the alternative in brackets):
  - D1: five tools, and one `fem.result_filter` with a `kind` enum, as T2 D1. [One tool per filter: nine.]
  - D2: reads use VTK's probe directly and add no object; the data_at_point and data_along_line filters are also offered as document objects that return their values. [Only FreeCAD's filters, which add an object for every read.]
  - D3: settings are the filter's or function's own properties, checked by `fem_solver._value` plus [x, y, z] for vectors, set in the given order with a recompute after each; a value FreeCAD clamps is refused. A calculator field that VTK did not compute is an `execution_error`, and the transaction rolls back. [Raw setattr, which clamps silently.]
  - D4: a filter is appended to the pipeline as the GUI does; Serial chaining is kept, and the report names the filter's `input`. [Forcing Parallel mode.]
  - D5: values are not rounded (`fmt.num` rounds to 6 decimals, which would erase strains) and stay in the solver's units.
  - D6: export is one frame, as CSV (point, x, y, z, then each field; vectors and tensors as `_x`.. columns) or binary legacy `.vtk` (every field; `fields` refused), through `check_target` and `write_atomic`. [`writeVTK`'s `.vtm`: several files, not atomic.]
  - D7: purge is FreeCAD's `purge_results`, which also removes any `App::TextDocument` in the analysis.
  - D8 (L17 R3-001): `_load_elmer` fails a load when the reused pipeline was up to date before it and is not touched after it ("FreeCAD's loader did not read its result into ..."); the previous data stay. [A content fingerprint, which makes an identical rerun look stale; or emptying the pipeline before the load, whose direct `Data` assignment an abort does not restore.]
- Tests: 12 new (`test_fem_results.py` 11, `test_fem_run.py` 1). RED: ran 12, 17 failures, 9 errors (`unknown tool`; R3-001 reported `done`). GREEN: focused 12 OK. Real ccx runs check: max displacement 0.00476 mm ±3% at x = 100 and 0 at the fixed face; von Mises 10 MPa ±3% at mid-span; temperature 300 to 400 K and linear along the line; 3 eigenmode frames; each filter's output; purge and undo; CSV and VTK read back; the safe-write refusals. Full FreeCAD suite: ran 1717, 0 failures, 0 errors, 5 skipped (MaxProFrame). Host suite: ran 649, OK.
- Not covered: Elmer, Z88 and Mystran results; branch filters and a filter outside a pipeline; the frequency run's `frame_type`; the R3-001 check when the reused pipeline was already Touched before the load (the no-points check still applies); the GUI (T7).
- `user.cfg` md5: `fcefff8914c3fd71b41323c5afc57c14` before and after.

L20: 2026-12-20. T7, by the worker: GUI macro check (`/tmp/w10t7/gui_check.FCMacro`, through `tools/freecad-dev.py` with the isolated profile). It calls the tools through `bridge.registry_methods()["call"]`, and it drives every wait from `QTimer` callbacks, so the tools run under the GUI's event loop. 59 PASS, 0 FAIL.
- **PASS, the skill's example:** the `fem.md` batch builds with no invalid object. View providers: Analysis (`FemGui::ViewProviderFemAnalysis`), material (`VPMaterialCommon`), fixed and force (`ViewProviderFemConstraintFixed`/`Force`), Gmsh mesh (`VPMeshGmsh`), solver (`VPSolverCalculiX`).
- **PASS, CalculiX under the event loop:** `fem.solve` returns `running` at once. `fem.status`, polled from timers, reports `done` with exit code 0 after 6 polls in 1.0 s, and a 10 ms timer ticked 52 times in between. The load is one undo step. The result pipeline (`ViewProviderFemPostPipeline`) is visible with Field Displacement. `fem.results`: max displacement 0.9548 mm and max von Mises 148.6 MPa, the skill's numbers.
- **PASS, filters:** with the pipeline in Parallel mode (`object.set Mode`), each of the nine kinds gets its view provider and output points: clip_region (3504), clip_scalar (6600), cut (230), warp (6600), contours (14960), glyph (204600), data_along_line (21), data_at_point (10), calculator (6600).
- **PASS, other GUI-only parts:** `view.screenshot` gives an 800x600 PNG of the result. `fem.results_purge` removes the pipeline, its filters and functions, and `document.undo` brings them back.
- **PASS, view providers in a second document:** every material, element geometry and constraint family, the Gmsh and builtin Netgen meshes, the Elmer, Z88 and Mystran solvers, the elasticity equation, a region and a group refinement, a remesh (1526 nodes, 28 groups in `fem.mesh_info`), a node set (161 nodes) and `fem.mesh_to_mesh`. No object is invalid.
- **PASS, Elmer's loader under the GUI (L10 D8):** with fake ElmerGrid and ElmerSolver scripts first on PATH, an Elmer run loads as `done`, and FreeCAD's view defaults are set on the new pipeline.
- **PASS, cancel and orphaned runs:** `fem.cancel` of a slow fake run gives `cancelled`, and its child process is gone. Closing the document during a run makes the run `orphaned`.
- **First run, before the macro fixes:** 51 PASS, 7 FAIL, none a tool bug: five were mistakes in the macro, and two came from FreeCAD's default Serial chain (a cut outside the clipped region left no points, so the next filters had no fields). The skill now explains it and how to switch to Parallel.
- The tool modules were not changed.

L21: 2026-12-20. T7, by the worker. Wave 10 is done: 27 `fem.*` tools.
- **Tools per module:** `fem_analysis` 4 (analysis, material, vacuum_permittivity, element_geometry), `fem_constraints` 4 (mechanical, thermal, flow, electromagnetic: 28 types), `fem_mesh` 7, `fem_solver` 4 (solver, equation, solvers, write_input), `fem_run` 3 (solve, status, cancel) and `fem_results` 5 (results, result_values, result_filter, results_purge, result_export). `fem_common` holds the shared helpers.
- **PRs:** #104 = T0, #105 = T1+T2, #106 = T3+T4, #107 = T5 and the review follow-ups (L11-L18), #108 = T6, `feat/wave10-close` = T7.
- **Skill:** `skills/fem.md` teaches the shape → analysis → material → constraints → mesh → solver → run → results workflow, the solver programs (`fem.solvers` first; the missing-program error), units (a bare force is mN; CalculiX results in mm, N, MPa, K), asynchronous runs (one per solver, polling, `fem.cancel`, orphaned runs, not inside a batch), undo not restoring a FEM mesh, the .geo text restriction, Netgen `builtin`/`python`, Serial vs Parallel filters, and what is out of scope (L2). Its worked example is a steel cantilever 200x20x20 mm with fixed and "1000 N" force constraints, a 5 mm Gmsh mesh and a CalculiX static run, reading back max displacement 0.95 mm and max von Mises about 149 MPa (beam theory: 0.952 mm, 150 MPa). The batch runs in `test_skills`, and `FemSkillExampleTest` runs its `fem.solve`, `fem.status` polling and `fem.results`.
- **Suites:** FreeCAD ran 1718, 0 failures, 0 errors, 5 skipped (MaxProFrame not installed locally); host ran 649, OK.
- **`user.cfg`:** md5 `fcefff8914c3fd71b41323c5afc57c14` before and after every FreeCAD run.
- Not covered: real Elmer, Z88 and Mystran runs (not installed).
- The chat try is the user's. Wave 10 is the plan's last wave.
