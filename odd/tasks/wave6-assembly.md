# Wave 6: Assembly

This wave covers the wave 6 row of `odd/tasks/workbench-coverage.md`, exhaustively, for the bundled FreeCAD 26.3. It follows that plan's conventions:
- core tools named `assembly.<feature>`;
- one transaction per mutating call;
- test-first;
- a GUI macro check;
- the wave ends with a skill.

Branches are `feat/wave6-*`, with one PR of about 400 lines per slice.

## Specs

- **S1 — scope (plan row, verbatim):** "Assembly creation, insert part and link, every joint type (fixed, revolute, cylindrical, slider, ball, distance, parallel, perpendicular, angle, rack-pinion, screw, gears, belt), grounding, solve, simulation/motion, exploded views, BOM"
  - The inventory (L2) widens this to every command it lists in `Mod/Assembly`: rigid group, snapshot, `Assembly_InsertNewPart` and the ASMT export.
  - Commands that are out of scope are listed in L2 with the reason.
- **S2 — assembly and components:**
  - Create an assembly (`Assembly::AssemblyObject` with its `Joints` group).
  - Insert a component as an `App::Link` to an object of the same or another open document, and create a new empty part in the assembly (`UtilsAssembly.createPart`).
  - List an assembly: components, joints, grounded parts, and which parts are connected to ground.
  - Remove a component together with the joints that reference it.
- **S3 — components, user decision (verbatim):** "Todos, con anidados y sub-ensamblajes (recomendado)". The option said: "Body, App::Part, links y Assembly::AssemblyLink, con la resolución de sub-nombres para Body y Part anidados (getComponentReference). Es más trabajo, pero es el uso real."
  - A joint reference names a component and an element (face, edge or vertex) of it, also inside a Body, an `App::Part` or a sub-assembly. The tool builds the full sub-name with the bundled `UtilsAssembly` helpers.
- **S4 — joints:**
  - Create every joint type of 26.3, through `JointObject.Joint`: Fixed, Revolute, Cylindrical, Slider, Ball, Distance, Parallel, Perpendicular, Angle, RackPinion, Screw, Gears and Belt.
  - Each type accepts only the properties that apply to it: distances, angle, offsets, limits and reverse. Any other property is an error that names the ones that apply.
  - Edit and delete a joint.
- **S5 — grounding and solving:**
  - Ground and unground a part (`GroundedJoint`), and make a rigid group (`RigidGroupJoint`).
  - Solve and report the solver code with its meaning: 0 solved, -1 solver error, -2 redundant, -3 conflicting, -4 over-constrained, -5 malformed, -6 no part is grounded.
  - A mutating call that leaves the assembly unsolved reports the code. It does not hide it.
- **S6 — BOM, snapshot and export:**
  - Create a BOM (`Assembly::BomObject`) with its column, detail and only-parts options, and read its rows. CSV export goes through the existing `spreadsheet.*` tools.
  - Snapshots: capture and restore the positions of the parts.
  - Export to ASMT (`exportAsASMT`) with the shared safe-write rules of wave 5.
- **S7 — exploded views and simulation, user decision (verbatim):** "Requieren GUI, error claro sin ella (recomendado)". The option said: "Mismo criterio que glTF y appearance en la wave 5: en la GUI usan las clases propias de FreeCAD; en headless se rechazan y el documento queda igual."
  - Exploded view: create a view, and add Normal and Radial move steps.
  - Simulation: create a simulation with its times, add Angular and Linear motions with a formula, generate it, and move the assembly to a frame.
  - Without the GUI, the call is refused with a clear error and the document is unchanged.
- **S8 — video export, user decision (verbatim):** "Fuera (recomendado)". The option said: "Se cubren generar la simulación y moverse a un frame (tool + screenshot). El video queda fuera y se anota en el log."
- **S9 — skill and checks:**
  - The wave ends with `skills/assembly.md`.
  - A GUI macro check covers S7.
  - The chat try is the user's.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T0 | — | Inline: probes (L2), this document, and the empty modules `assembly`, `assembly_joint`, `assembly_output` and `assembly_motion` registered in `tools/__init__.py`, so the parallel writers don't share that file. | `feat/wave6-inventory` |
| T1 | S2, S3, S5 | Worker. `tools/assembly.py` and its tests: create, insert link and new part, list, remove component, ground and unground, rigid group, solve. It also holds the shared reference helper (S3). | `feat/wave6-inventory` |
| T2 | S3, S4 | Worker, after T1. `tools/assembly_joint.py` and its tests: create, edit and delete every joint type. | `feat/wave6-joints-output` |
| T3 | S6 | Worker, after T1, in parallel with T2. `tools/assembly_output.py` and its tests: BOM, snapshot and ASMT export. | `feat/wave6-joints-output` |
| T4 | S7, S8 | Worker, after T2. `tools/assembly_motion.py` and its tests: exploded view and simulation, GUI-only. | `feat/wave6-motion` |
| T5 | S9 | Inline or worker. The skill, the GUI macro and the closing log. | `feat/wave6-motion` |

## Log

L1: 2026-12-19. The user, after wave 5 closed and the material colour decision (wave 5 L9): "vamos". Wave 6, Assembly, starts.

L2: 2026-12-19. Inventory by the explorer, from the bundled 26.3 `.freecad-test/26.3/squashfs-root/usr/Mod/Assembly`, and two headless probes (isolated profile, `user.cfg` md5 unchanged).
- **Commands:** `Assembly_CreateAssembly`, `Assembly_InsertLink`, `Assembly_InsertNewPart`, `Assembly_ToggleGrounded`, `Assembly_CreateJointRigidGroup`, the 13 `Assembly_CreateJoint*`, `Assembly_SolveAssembly`, `Assembly_CreateView`, `Assembly_CreateSimulation`, `Assembly_CreateSnapshot`, `Assembly_CreateBom` and `Assembly_ExportASMT`.
- **Out of scope:**
  - `Assembly_ActivateAssembly` (GUI edit mode);
  - `Assembly_LinkSelectLinked`, `Assembly_SelectJointsOfComponent` (selection only);
  - `Part_LinkArrays` (wave 3);
  - `Assembly_CreateJointGearBelt` (a group command);
  - the `.asmt` importer (a placeholder in 26.3);
  - simulation video export (S8).
- **Headless probe results:**
  - `JointObject`, `UtilsAssembly`, `Preferences`, `pivy.coin` and `CommandCreateSnapshot` import in freecadcmd.
  - `CommandCreateView`, `CommandCreateSimulation` and `CommandCreateBom` fail with `NameError: QtCore`, so the exploded view and simulation proxies need the GUI (S7).
  - Create, ground, a Revolute joint through `Proxy.setJointConnectors` and `solve()` work: the solve returns 0. `exportAsASMT` writes a file.
  - `Assembly::BomObject` is C++ and works headless once `columnsNames` is set. The rows are filled on recompute.
  - `generateSimulation`, `numberOfFrames` and `updateForFrame` exist on the assembly, but they are missing from the stub.
- **API facts for workers:**
  - `Reference1/2` are `App::PropertyXLinkSub` of `(obj, [element, vertex])`.
  - `UtilsAssembly.activeAssembly()` needs `Gui`, so the tools pass the assembly explicitly.
  - Solve and presolve run on joint property changes.
  - Joints made headless have no view provider.

L3: 2026-12-19. T1, by the worker, with an inline fix by the parent.
- **The solver never returns -6.** `AssemblyObject::getGroundedParts` always adds the assembly Origin, so an assembly with nothing grounded solves to 0.
  - The worker first faked -6 without calling the solver. The parent changed that: the solver always runs, since joints to the Origin also ground parts. With no `GroundedJoint`, the report adds `UNGROUNDED_WARNING`.
- Codes -1 to -5 could not be produced from simple over-constrained cases (Fixed+Fixed, Parallel+Perpendicular on the same faces). They are mapped but not tested.
- A cross-document link needs both documents saved, so it is refused up front.
- A link's label is made unique, so "Box" becomes "Box001".
- Joints also appear in `assembly.Group`, so `assembly.list` filters to components.
- `getSubObjects()` on a Body is empty, so a reference names the Body (`Body.Face1`), never a feature inside it.
- Bundled code prints harmless tracebacks: `RigidGroupJoint` during construction, and `Joint.execute` on undo of `remove_component`.
- Public helpers for T2 and T3 in `tools/assembly.py`: `component_reference(assembly, component, element, vertex=None, path="params")`, `find_assembly`, `find_component`, `components`, `solve_report` and `SOLVE_CODES`.

L4: 2026-12-19. T2, by the worker, with an inline change by the parent. The tools are `assembly.create_joint`, `edit_joint` and `delete_joint`, for the 13 types. Which property applies to which type comes from the bundled `JointObject.JointUsing*` lists.
- **Reverse is an action:** `Proxy.flipOnePart` flips the part once per call. Gears and Belt have no reverse, because the GUI checkbox only switches between the two types.
- The GUI offset is `Offset2.Base = (0, 0, v)`, and its rotation is the yaw of `Offset2`. The `rotation` param applies to Fixed and Slider.
- The bundled code may swap the references (`ensureUnconnectedIsSecondRef`), so the results report the real Reference1/2.
- RackPinion, Screw, Gears and Belt stacked on the same two faces as earlier joints return -1. Created alone, every type solves to 0.
- Parent change: `delete_joint` also dissolves a rigid group, which was otherwise impossible to remove. `edit_joint` still refuses rigid groups, and both refuse groundings (`assembly.unground`).

L5: 2026-12-19. T3, by the worker. The tools are `assembly.bom_create`, `bom_read`, `snapshot_create`, `snapshot_restore` and `export_asmt`.
- `onlyParts` lists only `App::Part` containers. Solids such as Bodies are left out.
- The BOM Name column uses the linked object's label.
- BOM columns are limited to the five built-in names: Index, Name, Description, File Name and Quantity. The GUI's free-named custom columns are not offered.
- `exportAsASMT` does not raise when it cannot write, and it writes any extension. `safe_write.check_target` and `write_atomic`'s empty-file check guard it.

L6: 2026-12-19. T4, by the worker. Six GUI-only tools: `assembly.exploded_view_create`, `exploded_view_step`, `simulation_create`, `simulation_motion`, `simulation_generate` and `simulation_frame`.
- Headless, each one validates its params, then refuses with `GUI_REQUIRED` and leaves the document unchanged. `CommandCreateView` and `CommandCreateSimulation` are imported only after the GUI check.
- Frames are lost between calls, so `simulation_frame` regenerates the simulation in the same call. `updateForFrame` accepts out-of-range frames silently, so the tool checks the range.
- Angular formulas are in radians.
- Motions: Revolute takes Angular, Slider takes Linear, and Cylindrical takes both.
- An exploded-view step moves top-level components as a whole, as the GUI's default does. A new step is hidden, and `explodeTemporarily` applies it.
- Not offered: applying the exploded view as a tool (proxy-only, temporary state), and deleting a step or a view (that is `object.delete`).
- GUI macro check (`/tmp/w6t4/gui_check.FCMacro`, through `tools/freecad-dev.py`): 18 PASS, among them a Revolute solve, both step types, a simulation with 102 frames, a frame that moves the part, undo/redo of each call, and a screenshot. The `user.cfg` md5 was unchanged.

L7: 2026-12-19. T5, by a worker. Wave 6 is done: 23 `assembly.*` tools.
- **Tools per module:** `assembly` 9 (create, insert_link, new_part, list, remove_component, ground, unground,
  rigid_group, solve), `assembly_joint` 3 (create_joint, edit_joint, delete_joint, for the 13 joint types),
  `assembly_output` 5 (bom_create, bom_read, snapshot_create, snapshot_restore, export_asmt) and `assembly_motion` 6
  (GUI-only exploded views and simulation).
- **Branches:** #89 = T0+T1, #90 = T2+T3, `feat/wave6-motion` = T4+T5.
- **Skill:** `skills/assembly.md` teaches the workflow, the properties per joint type, dotted component paths,
  the solver code and the ungrounded warning (L3), BOM, snapshots and ASMT export, and the GUI-only tools (L6),
  with a Pitfalls section for the L3-L6 surprises. Its worked example (two links of a Body, a grounding, a
  Revolute joint and a BOM) runs in `test_skills`.
  - L6 first named `objects.delete` for deleting a step or view; the tool is `object.delete`, and L6 and the skill now say so.
- **GUI macro check (S9):** the T4 macro of L6, 18 PASS. Video export stays out (S8).
- **Suites:** FreeCAD 1375 OK (0 skipped); host 647 OK. The real `user.cfg` md5 was unchanged
  (`c569655eaaa22c120b451936e5538c5d`).
- The chat try is the user's. Next is wave 7, Draft.
