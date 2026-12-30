---
name: fem
description: "Trigger: finite element analysis with the FEM workbench: structural, thermal, flow and electromagnetic simulation, a FEM analysis, solid, fluid, nonlinear and reinforced materials, beam, shell and fluid sections, constraints and loads (fixed, force, pressure, displacement, contact, tie, spring, bearing, self weight, centrifugal, temperature, heat flux, flow velocity, potential...), Gmsh and Netgen meshes and refinements, the CalculiX, Elmer, Z88 and Mystran solvers, asynchronous solver runs, results (displacement, von Mises and principal stresses, temperature), values at a point or along a line, result filters, purging and exporting results (fem.analysis, fem.material, fem.vacuum_permittivity, fem.element_geometry, fem.mechanical_constraint, fem.thermal_constraint, fem.flow_constraint, fem.electromagnetic_constraint, fem.mesh_gmsh, fem.mesh_netgen, fem.mesh_refinement, fem.mesh_clear, fem.mesh_info, fem.mesh_to_mesh, fem.mesh_node_set, fem.solver, fem.equation, fem.solvers, fem.write_input, fem.solve, fem.status, fem.cancel, fem.results, fem.result_values, fem.result_filter, fem.results_purge, fem.result_export). Teaches the model to mesh to solver to run to results workflow, the solver programs and their errors, units, asynchronous runs and the pitfalls."
---

# FEM

The `fem.*` tools drive FreeCAD 26.3's FEM workbench without its task panels: you pass references, values and
settings instead. Every call that builds the model is one undo step; put the model in one `batch`. Results report
the object's `name`, `type` and `fem_type`, its `analysis` and what it holds (references, values, node counts).

## Workflow

1. **Shape:** a solid (Part or PartDesign), shell faces or beam edges. Read its topology (`document.inspect`) and
   pick faces and edges by geometry, never by guessing the number.
2. **Analysis:** `fem.analysis` `{}`. Every later tool goes into the document's only analysis, or the one you name.
3. **Material and element geometry:** `fem.material`; `fem.element_geometry` for beams, shells and fluid pipes.
4. **Constraints and loads:** `fem.mechanical_constraint`, `fem.thermal_constraint`, `fem.flow_constraint`,
   `fem.electromagnetic_constraint`.
5. **Mesh:** `fem.mesh_gmsh` (or `fem.mesh_netgen`), then refinements and a remesh if needed.
6. **Solver:** `fem.solvers` first, then `fem.solver` (and `fem.equation` for Elmer).
7. **Run**, outside any batch: `fem.solve`, then `fem.status` until it is no longer `running`.
8. **Results:** `fem.results`, `fem.result_values`, `fem.result_filter`; `fem.result_export` writes them.

## Units

- **Give every quantity with its unit:** `"1000 N"`, `"1 MPa"`, `"0.1 mm"`, `"300 K"`, `"210 GPa"`. A bare number is
  read in FreeCAD's internal units: a force of `1000` is 1000 **mN**, that is 1 N. Lengths in `max_size`,
  `width` and points are mm.
- **CalculiX results are in mm, N, MPa and K.** `fem.results` and `fem.result_values` return them unrounded in the
  solver's units.

## Solver programs (check them first)

- **`fem.solvers`** `{}` lists each program: CalculiX `ccx`; Elmer `ElmerGrid` and `ElmerSolver`; Z88 `z88r`;
  Mystran `mystran` with the `pyNastran` Python module: `found`, `path`, `version` and, when missing, `install`.
  It looks in the FEM preferences (read only), FreeCAD's own `bin`, then `PATH`, and writes nothing.
- FreeCAD ships `ccx` and `gmsh`; Elmer, Z88, Mystran (and pyNastran) and Netgen's Python module are usually missing.
- A tool that needs a missing program fails before any change with `execution_error`: "fem.solve needs Elmer FEM
  (the ElmerGrid program, elmerfem package), which was not found in ... Install it; nothing was changed", with
  `details.binary` and `details.install`. Tell the user what to install; do not retry.

## Analysis, materials and element geometry

- **`fem.analysis`** `{name?, analysis?, add?, remove?}`: makes an analysis, or changes one's members. An object
  already in another analysis or group is refused (FreeCAD would move it silently).
- **`fem.material`** `{kind: solid|fluid|reinforced|nonlinear, library + path | uuid, values?, references?}`:
  - a card, e.g. `"library": "System", "path": "Standard/Metal/Steel/CalculiX-Steel.FCMat"` (`material.list`
    finds others), and/or `values` with units (`{"YoungsModulus": "210 GPa", "PoissonRatio": 0.3}`); values
    override the card's;
  - no `references`: the whole model; otherwise solids, shell faces or beam edges. One material per region;
  - `reinforced`: the matrix card plus `reinforcement` (a card or values);
  - `nonlinear`: `base` (a solid FEM material) and `yield_points` `[[stress MPa, plastic strain], ...]`,
    strains increasing, `model` isotropic or kinematic hardening.
- **`fem.vacuum_permittivity`** `{value?}`: F/m, for electrostatic Elmer runs.
- **`fem.element_geometry`** `{kind, references?}`: `beam` with `section` `rectangle` (`width`, `height`),
  `circle` (`diameter`) or `pipe` (`diameter`, `thickness`); `rotation` (`angle`, 1D); `shell` (`thickness`,
  2D faces); `fluid` (`liquid_type`, `settings`). Parameters the kind does not use are refused.

## Constraints

Four tools, one `type` each, and `values` by FreeCAD property name (`{"Force": "1000 N"}`), checked by type. An
unknown name is refused with the closest ones.

- **`fem.mechanical_constraint`**: `fixed`, `force` (`Force`, `Direction` an edge or face `{object, sub}`,
  `Reversed`), `pressure`, `displacement` (`xDisplacement "0.1 mm"`, `xRotation "1 deg"`), `contact` and `tie`
  (`references` are the slave faces, `master` one face; a tie's master may not be a slave), `spring`, `bearing`,
  `gear`, `pulley` (one cylindrical face), `plane_rotation`, `transform`, `rigid_body`, `self_weight`,
  `centrifugal` (`RotationAxis` an edge), `section_print`.
- **`fem.thermal_constraint`**: `temperature`, `heat_flux`, `initial_temperature`, `body_heat_source`.
- **`fem.flow_constraint`**: `flow_velocity`, `initial_flow_velocity`, `initial_pressure`, `fluid_boundary`.
- **`fem.electromagnetic_constraint`**: `current_density`, `electric_charge_density`, `electromagnetic`
  (potential, the old electrostatic potential), `magnetization`.
- **References are required**, except: `self_weight` and `initial_temperature` refuse them (whole model);
  `centrifugal`, `body_heat_source`, `initial_flow_velocity`, `initial_pressure` and `magnetization` without them
  apply to the whole model.
- **A value turns its switch on:** `xDisplacement` sets `xFree` false, `FilmCoef` makes a convection flux,
  `TotalPower` sets the mode. Giving the switch the opposite value, or a value together with its formula,
  is refused.
- Values FreeCAD computes from the references (a force's `DirectionVector`, a bearing's `Axis`, ...) are refused.
  A `Location` or `Direction` FreeCAD cannot use makes the call fail, and nothing is changed.

## Mesh

- **`fem.mesh_gmsh`** `{shape, max_size?, min_size?, order?, dimension?, algorithm_2d?, algorithm_3d?, timeout?}`
  runs gmsh now (default timeout 300 s) and reports `nodes` and `elements`. A new mesh is 2nd order. `{mesh}`
  remeshes an existing one with its refinements and groups. It goes into the named analysis, the only one, or none.
- **`fem.mesh_netgen`** `{shape, engine?, fineness?, max_size?, min_size?, second_order?}`: `engine` `builtin`
  (default, FreeCAD's own Netgen, always there) or `python` (Netgen's Python module, usually missing: the
  missing-program error). The builtin engine takes no refinements.
- **`fem.mesh_refinement`** `{mesh, kind, references?, settings}`: `region` (`CharacteristicLength` > 0),
  `boundary_layer` (`MinimumThickness` > 0), `group` (a named element group), `distance`, `manipulate`,
  `advanced`, `shape`, `transfinite_curve`/`surface`/`volume` (Gmsh). Then remesh with `fem.mesh_gmsh {mesh}`.
  - **Text settings** (an advanced refinement's `Equation`, `M11`..`M33`, `ResultField`, `Include`) go into the
    .geo file gmsh runs: `'`, `"`, `;`, `\` and control characters are refused, also when they were stored by
    `object.set` or in a saved file (the remesh is refused, naming the refinement).
- **`fem.mesh_info`** (counts by element type, groups), **`fem.mesh_clear`** `{mesh, groups?}`,
  **`fem.mesh_to_mesh`** (the outer surface as a Mesh object), **`fem.mesh_node_set`** `{mesh, references?, nodes?}`.

## Solvers

- **`fem.solver`** `{kind, analysis_type?, settings?}`: `calculix` (`static`, `frequency`, `thermomech`, `check`,
  `buckling`, `electromagnetic`), `elmer` (no analysis type: add equations, and `settings.SimulationType`),
  `z88` (`static`, `test`) or `mystran` (`static`). `settings` are the solver's properties, e.g.
  `{"EigenmodesCount": 5}`; a value FreeCAD would clamp or change is refused. Change one later with `object.set`.
- **`fem.equation`** `{kind, solver?, settings?}`: an Elmer equation (`elasticity`, `heat`, `flow`, `flux`,
  `electrostatic`, `electric_force`, `magnetodynamic`, `magnetodynamic_2d`, `static_current`, `deformation`).
- **`fem.write_input`** `{solver?}`: writes the solver's input without running it (CalculiX `.inp`, Elmer
  `case.sif` and `mesh.unv`, Z88 `z88*.txt`, Mystran `.bdf`, which needs pyNastran) and returns the files and the
  commands a run would execute. It needs one non-empty mesh and passes CalculiX's model check first.

## Running (asynchronous)

- **`fem.solve`** `{solver?}` writes the input into a new `maxfcagent-fem-<solver>-*` directory under the system
  temp dir, starts the program and returns a `run` id at once (state `running`).
- **`fem.status`** `{run}`: `state` (`running`, `done`, `failed`, `cancelled`, `orphaned`), `exit_code`,
  `step`/`steps`, `log` and `log_tail` (the end of the solver's output). **Poll it** every second or so: a run
  only advances when `fem.solve`, `fem.status` or `fem.cancel` is called (Elmer's second program starts then).
  The first call that sees the run `done` loads the results into the solver's Results, as one undo step, and
  lists them in `results` (CalculiX: `SolverCalculiXResult`, a result pipeline).
- `failed` gives the exit code and the log tail: read it. The bundled ccx has no PARDISO or PaStiX, so
  `MatrixSolverType` pardiso or pastix fails with exit code 201.
- **One run per solver:** a second `fem.solve` of a solver is refused while its run is running or finished but
  not yet read with `fem.status`. A new run removes the solver's previous working directory.
- **`fem.cancel`** `{run}` kills a running solver and the processes it started; the document is unchanged.
  Cancelling a run that is no longer running is refused, naming its state.
- **Orphaned runs:** if the document is closed, or the solver or analysis is deleted (or the solver leaves the
  analysis), the run is killed and never loaded into another document; `fem.status` reports it `orphaned` once,
  then the id is forgotten. Solvers still running when FreeCAD exits are killed.
- `fem.solve`, `fem.status` and `fem.write_input` are **refused inside a batch**: a rollback cannot stop a solver.

## Results and filters

- **`fem.results`** `{result?, frame?, fields?}`: per frame (a time step or eigenmode), each field's `min` and
  `max` with `min_at`/`max_at`; a vector's magnitude plus its `x`, `y`, `z` ranges; a tensor's component ranges.
  Fields: `Displacement`, `von Mises Stress`, `Major`/`Intermediate`/`Minor Principal Stress`, `Stress`,
  `Strain`, `Temperature` and others. Changes nothing.
- **`fem.result_values`** `{point}` or `{line: {start, end, samples}}`: values at a point or along a line; a point
  outside the mesh reports `inside` false.
- **`fem.result_filter`** `{kind, settings?, function?}`: `clip_region` and `cut` (with a `function`: plane,
  sphere, box or cylinder), `clip_scalar`, `warp`, `contours`, `glyph`, `data_along_line`, `data_at_point`,
  `calculator` (`Function` such as `"mag(Displacement)"`, `FieldName`). In the default Serial pipeline each filter
  reads the previous one's output: after a filter that leaves no points (a cut outside a clipped region), the next
  one has no fields to choose from. For independent filters, first `object.set` `{"object":
  "SolverCalculiXResult", "property": "Mode", "value": "Parallel"}`. Read a filter with
  `fem.results {result: <filter>}`.
- **`fem.show_result`** `{field, component?, result?}` (GUI only): colours the result in the 3D view by that field,
  e.g. `{"field": "von Mises Stress"}` or `{"field": "Displacement", "component": "Z"}`. It hides the mesh and the
  shape it meshes (`hidden`), which would cover it, and leaves the result's other post objects as outlines. Call it
  before `view.screenshot`, and for a new filter, which shows as an outline until then.
- **`fem.results_purge`** `{analysis?}` removes the results (one undo step). **`fem.result_export`** `{path, frame?,
  fields?, overwrite?}`: one frame as `.csv` or binary `.vtk`, absolute path; an existing file only with
  `overwrite: true`.

## Pitfalls

- **Undo does not restore a FEM mesh.** Undoing a remesh puts its settings back but keeps the new nodes; undoing
  `fem.mesh_clear` brings the objects back but the mesh stays empty. Remesh with `fem.mesh_gmsh {mesh}`.
- **Forces without a unit** are millinewtons (above). Check `values` in each result.
- **Change the model, then solve again:** results are not updated by themselves. A new run replaces the solver's
  results.
- **Mystran** also needs FreeCAD's `hfcMystranNeuIn` reader to load results, which FreeCAD does not ship.
- **Elmer** needs at least one equation before writing or solving.

## Out of scope

The legacy CalculiX ccxtools solver (the new CalculiX solver covers it), the material editor dialog (use card and
values), the solver control task panel (`fem.write_input` and `fem.solve`), clipping planes and
the line plot, histogram and table views (display only), and the FEM examples.

## Worked example

A steel cantilever 200 x 20 x 20 mm, fixed at x 0, with 1000 N down at its free end; a Gmsh mesh of 5 mm and a
CalculiX static analysis. Body faces: `Face4` is the end at x 0, `Face2` the end at x 200; `Edge2` runs along +z
at x 200, so with `Reversed` the force points down:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 200, "height": 20}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 200},
          {"type": "distance", "geo1": 1, "value": 20}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 20}},
      {"command": "fem.analysis", "params": {}},
      {"command": "fem.material", "params": {"kind": "solid", "library": "System",
                                             "path": "Standard/Metal/Steel/CalculiX-Steel.FCMat"}},
      {"command": "fem.mechanical_constraint", "params": {"type": "fixed",
                                                          "references": [{"object": "Body", "sub": "Face4"}]}},
      {"command": "fem.mechanical_constraint", "params": {"type": "force",
        "references": [{"object": "Body", "sub": "Face2"}],
        "values": {"Force": "1000 N", "Direction": {"object": "Body", "sub": "Edge2"}, "Reversed": true}}},
      {"command": "fem.mesh_gmsh", "params": {"shape": "Body", "max_size": 5}},
      {"command": "fem.solver", "params": {"kind": "calculix", "analysis_type": "static"}}
    ]
  }
}
```

The mesh has about 6600 nodes and 3600 second-order tetrahedra. Then, outside the batch:

1. `fem.solvers` `{}`: `calculix.ccx.found` is true.
2. `fem.solve` `{}` returns `{"run": "<id>", "state": "running", ...}`.
3. `fem.status` `{"run": "<id>"}` every second until `state` is not `running`: `done`, `exit_code` 0, `results`
   `["SolverCalculiXResult", "SolverCalculiXOutput"]` (about a second here).
4. `fem.results` `{"fields": ["Displacement", "von Mises Stress"]}`: the largest displacement is 0.95 mm at the
   free end (`max_at` x 200; `z` down to -0.95 mm; beam theory F L³ / 3 E I = 0.952 mm), and the largest von Mises
   stress about 149 MPa at the fixed end (beam theory M c / I = 150 MPa).
5. `fem.result_values` `{"point": [100, 10, 20], "fields": ["von Mises Stress"]}`: about 75 MPa at mid-span on
   top, half the root value. For a picture, `fem.result_filter` `{"kind": "warp", "settings": {"Factor": 50}}`
   and, in the GUI, `fem.show_result` `{"result": "Warp", "field": "von Mises Stress"}` and `view.screenshot`.
