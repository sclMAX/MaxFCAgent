---
name: assembly
description: "Trigger: assembling parts: an assembly, inserting or linking parts, grounding, joints (fixed, revolute, cylindrical, slider, ball, distance, parallel, perpendicular, angle, rack-pinion, screw, gears, belt), solving, a rigid group, a bill of materials (BOM), snapshots, ASMT export, an exploded view, or a motion simulation (assembly.create, assembly.insert_link, assembly.new_part, assembly.list, assembly.remove_component, assembly.ground, assembly.unground, assembly.rigid_group, assembly.solve, assembly.create_joint, assembly.edit_joint, assembly.delete_joint, assembly.bom_create, assembly.bom_read, assembly.snapshot_create, assembly.snapshot_restore, assembly.export_asmt, assembly.exploded_view_create, assembly.exploded_view_step, assembly.simulation_create, assembly.simulation_motion, assembly.simulation_generate, assembly.simulation_frame). Teaches the workflow, which properties each joint takes, component references, reading the solver code, BOM and export, the GUI-only exploded views and simulations, and the pitfalls."
---

# Assembly

The `assembly.*` tools drive FreeCAD 26.3's Assembly workbench. An assembly (`Assembly::AssemblyObject`) holds
components (links to parts) and a `Joints` group; the solver moves the components to satisfy the joints. Every
mutating call is one undo step, and every call that can move parts returns `solve` (see "Solve").

## Workflow

1. **Model the parts first** (Part or PartDesign skills), as Bodies, `App::Part`s or Part features.
2. `assembly.create` (optional `label`): the assembly at the document root, with its `Joints` group.
3. Add components:
   - `assembly.insert_link` `{assembly, object}`: a link to a Body, `App::Part`, Part feature or link. Insert the
     same object twice for two copies. An assembly becomes a rigid sub-assembly (`Assembly::AssemblyLink`).
     `source_document` links an object of another open document; **both documents must be saved** first
     (`document.save` with a path), or the call is refused.
   - `assembly.new_part` `{assembly, name?}`: a new empty `App::Part` with a Body and a sketch, linked in (as
     Assembly_InsertNewPart). Model it with the PartDesign tools on the returned `body`.
   - Use the returned `name` for the component afterwards: the label is made unique (see Pitfalls).
4. `assembly.ground` one component (usually the base or frame). `assembly.unground` removes it.
5. `assembly.create_joint` for each connection (below). Check each result's `solve`.
6. `assembly.list`: components (linked object, `grounded`, `connected` to ground through joints), joints with
   their type and components, and the grounded ones. A component with `connected: false` floats.

`assembly.remove_component` removes a component and every joint that references it; the object a link points to
stays.

## Joints

`assembly.create_joint` `{assembly, type, reference1, reference2, ...properties}`. Types: Fixed, Revolute,
Cylindrical, Slider, Ball, Distance, Parallel, Perpendicular, Angle, RackPinion, Screw, Gears, Belt.

Each reference is `{component, element, vertex?}`:

- `element` is a face, edge or vertex of the component: `"Face6"`, `"Edge2"`, `"Vertex1"`. Pick it with
  `shape.topology` on the source object (a link has the same topology). The joint's axis and origin come from
  it: a planar face gives its normal through its centre, a circular edge or cylinder its axis.
- `vertex` optionally sets the joint origin on the same component; default the element's own.
- `component` is a **dotted path** from the assembly to the object that owns the element, each step a name, a
  label, or the linked object's name or label:
  - `"Box001"`: a top-level component;
  - `"Link.Body"`: a Body inside a linked `App::Part`;
  - `"SubAsm.Inner"`: a part of a sub-assembly.
- A Body is referenced as **the Body**, never a feature in it: `{"component": "Body001", "element": "Face6"}`,
  not `Pad`.

The bundled code may swap the two references so the unconnected part moves; the result's `references` are the
real Reference1/2.

### Properties per type

Only the properties that apply to a type are accepted; any other is refused with a message that lists the
accepted ones.

| Property | Meaning | Types |
|---|---|---|
| `distance` | mm: gap (Distance), pitch radius (RackPinion), thread pitch (Screw), radius 1 (Gears, Belt) | Distance, RackPinion, Screw, Gears, Belt |
| `distance2` | mm: radius 2 | Gears, Belt |
| `angle` | degrees between the connectors | Angle |
| `offset` | mm along the joint axis | Fixed, Revolute |
| `rotation` | degrees about the joint axis | Fixed, Slider |
| `length_min`, `length_max` | mm; each enables its limit | Cylindrical, Slider |
| `angle_min`, `angle_max` | degrees; each enables its limit | Revolute, Cylindrical |
| `reverse` | `true` flips the moving part | Fixed, Revolute, Cylindrical, Slider, Distance, Parallel |

- **`reverse` is an action, not a state**: each call with `reverse: true` flips the part once (the GUI's Reverse
  button). To flip back, call `assembly.edit_joint` with `reverse: true` again. `reverse: false` does nothing.
- Gears and Belt have no `reverse`: in the GUI that checkbox only switches between the two types. Delete the
  joint and create the other type instead.
- Ball, Perpendicular and Parallel (except `reverse`) take no properties.

`assembly.edit_joint` `{assembly, joint, ...}` changes properties and/or references; the type stays (delete and
recreate to change it). `assembly.delete_joint` deletes a joint.

### Rigid groups and groundings

- `assembly.rigid_group` `{assembly, components}` locks 2 or more components together (`RigidGroupJoint`).
  `assembly.delete_joint` dissolves it; `assembly.edit_joint` refuses it.
- A grounding is not a joint for `edit_joint` or `delete_joint`; remove it with `assembly.unground`.

## Solve

`assembly.solve` solves again; every mutating call already returns `solve`:

- `code` and `meaning`: 0 solved, -1 solver error, -2 redundant, -3 conflicting, -4 over-constrained,
  -5 malformed, -6 no part is grounded.
- `warning`: present when **no component is grounded**. 26.3's solver always fixes the assembly origin, so it
  never returns -6: an ungrounded assembly solves to 0, and only joints to the origin hold parts in place. Read
  the warning and `assembly.ground` a part.

A non-zero code is reported, not hidden; the parts may not have moved. Remove or edit the last joint, then
`assembly.list` to see which component is still unconnected.

## BOM, snapshots and export

- `assembly.bom_create` `{assembly, columns?, detail_parts?, detail_sub_assemblies?, only_parts?, label?}` makes
  an `Assembly::BomObject` (a spreadsheet) and returns its `header` and `rows`. `assembly.bom_read` `{bom}` reads
  it again.
  - Columns are the five built-in ones, each once, in your order: Index, Name, Description, File Name, Quantity
    (default all). Index, Name, File Name and Quantity are filled from the components; Description is kept as
    written. Free-named columns are not offered.
  - Two links to one object are one row with Quantity 2.
  - `detail_parts` (default true) lists the parts inside `App::Part`s; `detail_sub_assemblies` (default true)
    the parts of sub-assemblies.
  - `only_parts: true` lists **only `App::Part` containers**; Bodies and Part features are left out. With an
    assembly of bare Bodies it gives no rows.
  - CSV: `spreadsheet.export` with `sheet` = the BOM's returned `name`.
- `assembly.snapshot_create` `{assembly, label?}` captures the placements (and visibility) of the parts;
  `assembly.snapshot_restore` `{assembly, snapshot}` puts them back and solves (parts removed since are skipped).
  Take one before experimenting with joints.
- `assembly.export_asmt` `{assembly, path, overwrite?}` writes the Ondsel solver's `.asmt` file, with the shared
  safe-write rules: an absolute path ending in `.asmt`, an existing directory, no symbolic link; an existing file
  is replaced only with `overwrite: true`; the file is written to a hidden temp file and moved into place, so a
  failed export leaves no file and an old file as it was. It returns the size in `bytes`.

## Exploded views and simulation (GUI only)

These are FreeCAD's own GUI objects. **Without the FreeCAD GUI each call is refused with `gui_required`** after
its params are checked, and nothing changes; say so to the user instead of retrying.

- `assembly.exploded_view_create` `{assembly, label?}`, then `assembly.exploded_view_step` `{assembly, view,
  components, ...}` for each move. Each component moves as a whole.
  - `type: "Normal"` (default): `translation` [x, y, z] mm and/or `rotation` `{axis, angle (degrees), center?}`;
    the rotation is applied first.
  - `type: "Radial"`: `distance` mm away from the assembly's centre.
  - The parts stay in place, and a new step is hidden: the view applies the steps when the user shows it
    (FreeCAD's explode), not when the step is added. Delete a step or view with `object.delete`.
- Simulation:
  1. `assembly.simulation_create` `{assembly, start?, end?, step?, tolerance?, fps?}` (seconds; defaults 0, 1,
     0.01, 1e-6, 30).
  2. `assembly.simulation_motion` `{assembly, simulation, joint, formula, type?}` drives a joint with a formula of
     `time`: Revolute takes **Angular**, Slider **Linear**, Cylindrical both (default its first, Angular).
     **Angular formulas are in radians** (`"2*pi*time"` is one turn per second); Linear in mm.
  3. `assembly.simulation_generate` runs it and returns `frames` and `last_frame`; the parts stay in place.
  4. `assembly.simulation_frame` `{assembly, simulation, frame}` moves the parts to one frame (0 to
     `last_frame`). It **regenerates the simulation in the same call**, because frames are not kept between
     calls. Then `view.screenshot` to show it.
- **Video export is not offered.** Offer frames and screenshots instead.

## Pitfalls

- **Labels get a suffix.** Linking `Box` gives a component labelled `Box001` (labels are unique), and a second
  link `Box002`. Use the `name` returned by `insert_link`, or `assembly.list`.
- **Cross-document links need saved documents**: save both the assembly's and the source's documents first.
- **The BOM Name is the linked object's label** (`Box`), not the component's (`Box001`).
- **Stacked joints on the same faces can fail.** RackPinion, Screw, Gears or Belt added on the same two faces as
  earlier joints can return -1; each alone solves to 0. Use other faces or edges, or delete the earlier joint.
- **No grounded part is not -6** in 26.3: watch for `warning` in `solve`.
- Reference a Body by its name (`Body001.Face6`), not its Pad or another feature.
- Harmless tracebacks from the bundled Assembly code may appear in the report view (a rigid group's
  construction, undoing a component removal); they do not mean the call failed.

## Worked example

A 40 x 40 x 10 plate, linked twice: the first copy grounded, the second turning on it with a Revolute joint on
their top and bottom faces, then a BOM (one row, Quantity 2):

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 40, "height": 40}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 40},
          {"type": "distance", "geo1": 1, "value": 40}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 10}},
      {"command": "assembly.create", "params": {}},
      {"command": "assembly.insert_link", "params": {"assembly": "Assembly", "object": "Body"}},
      {"command": "assembly.insert_link", "params": {"assembly": "Assembly", "object": "Body"}},
      {"command": "assembly.ground", "params": {"assembly": "Assembly", "component": "Body001"}},
      {"command": "assembly.create_joint", "params": {
        "assembly": "Assembly", "type": "Revolute",
        "reference1": {"component": "Body001", "element": "Face6"},
        "reference2": {"component": "Body002", "element": "Face5"}}},
      {"command": "assembly.list", "params": {"assembly": "Assembly"}},
      {"command": "assembly.bom_create", "params": {"assembly": "Assembly", "columns": ["Index", "Name", "Quantity"]}}
    ]
  }
}
```

Each step's `solve` should be code 0; the ground step removes the warning. In the GUI, add
`assembly.simulation_create`, `assembly.simulation_motion` on the `Revolute` joint with `"2*pi*time"`, and
`assembly.simulation_frame`, then `view.screenshot`.
