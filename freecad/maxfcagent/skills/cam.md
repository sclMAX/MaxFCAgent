---
name: cam
description: "Trigger: CNC machining, toolpaths, G-code or CAM of a model: a CAM Job with stock, tool bits and tool controllers, 2D, hole, engrave, 3D and supplemental operations, dressups, sanity check, simulation and post-processing to G-code files (cam.job_create, cam.stock, cam.setup_sheet, cam.job_info, cam.workplane, cam.toolbit, cam.tool_controller, cam.library_list, cam.profile, cam.pocket, cam.pocket_shape, cam.mill_face, cam.mill_facing, cam.adaptive, cam.slot, cam.helix, cam.drilling, cam.tapping, cam.thread_milling, cam.engrave, cam.vcarve, cam.deburr, cam.probe, cam.surface, cam.waterline, cam.planar_surface, cam.rotary_surface, cam.custom, cam.comment, cam.stop, cam.fixture, cam.copy, cam.simple_copy, cam.op_array, cam.op_active, cam.start_point, cam.dressup_dogbone, cam.dressup_tag, cam.dressup_boundary, cam.dressup_boundary_shape, cam.dressup_array, cam.dressup_mirror, cam.dressup_lead_in_out, cam.dressup_ramp_entry, cam.dressup_plunge_milling, cam.dressup_axis_map, cam.dressup_drag_knife, cam.dressup_z_correct, cam.sanity, cam.inspect, cam.simulate, cam.post_list, cam.post, cam.export_template). Teaches the safety rules, the Job workflow, each tool and its errors, and worked examples."
---

# CAM: toolpaths and G-code

Turn a model into a CNC program: a Job holds the model, the stock and the tool controllers; operations make
toolpaths on the Job's copy of the model; dressups rewrite a toolpath; `cam.post` writes the G-code file.

## Safety first: G-code runs on a real machine

- **The tools only write G-code files. They never send anything to a machine**: no network, serial port,
  machine sender or external program. Running the file on the machine is the user's step.
- **Only the bundled post-processors run** (`cam.post_list` marks each allowed or refused, with the reason).
  User posts from the Macro or CAM directories, user tool shapes and machine configurations are never loaded.
- **A post may only return G-code.** While `cam.post` runs it, a file write, delete or rename, sqlite or ctypes,
  a new process or thread is blocked, and a change to the document is refused; the output is not written. Object
  changes are rolled back; a commit, undo, save, editor mode, document property or another document is not, and
  the error names it. This guards against a bundled post that misbehaves; it is not a sandbox.
- **Check every program before it runs on a machine:** `cam.sanity` (no critical squawk left), `cam.inspect`
  (read the G-code), `cam.simulate` (every operation removes stock and none gouges the model), and FreeCAD's CAM
  simulator in the GUI (CAM_SimulatorGL) to watch the tool move. `cam.simulate` is approximate: it misses gouges
  smaller than a voxel or right beside a model wall, and it does not see collisions with clamps or the holder.
  Tell the user to look at the program in the simulator and to dry-run it above the part before cutting.
- **Feeds, speeds, depths and tools are the user's responsibility.** Ask for the machine, material, bits and
  clamping when they are not given, say which values you chose, and never claim a program is safe to run.
- The tools refuse cuts 26.3 would make through the part: `cam.vcarve` needs an explicit `final_depth`, and V-carve,
  engrave and deburr refuse a depth below the part's bottom under the geometry.

## Workflow

1. **Model.** One or more solids at the document root (a Part result, or a PartDesign Body given as itself;
   a feature inside a Body is refused). Read face names with `document.inspect` or `shape.topology`; every op
   takes `{object, sub}` against the original model (the Job uses its clone).
2. **Job.** `cam.job_create {models, stock?}`. It adds the default tool controller `TC: 5mm Endmill` (name
   `TC__5mm_Endmill`) **with feeds and spindle speed 0**: set them with `cam.tool_controller` before anything is
   posted. The SetupSheet rapids also start at 0 (`cam.setup_sheet horiz_rapid, vert_rapid`).
3. **Tools.** `cam.toolbit` (a bundled bit or shape), then `cam.tool_controller` (tool number, feeds mm/min,
   spindle rpm). Give each op its `tool_controller` once the Job has more than one.
4. **Operations**, in machining order: facing, roughing (adaptive, pocket), holes, finishing (profile), engrave
   and deburr. Supplemental ops (comment, stop, fixture, custom G-code) sit between them.
5. **Dressups** on an op: dogbone, tags, ramp or lead-in. The dressup takes its base's place in the Job; refer to
   the dressup afterwards (its name is in the result, e.g. `Dressup`, `DressupTag`).
6. **Check:** `cam.sanity`, `cam.inspect`, `cam.simulate`. Build steps 2-6 in one `batch` for one undo step.
7. **Post** in a separate call: `cam.post {post, path}` with a post from `cam.post_list`. Then the user checks the
   file in the simulator.

## Which operation

| Need | Use |
|---|---|
| Flatten the top of the stock | `cam.mill_facing` (whole stock) or `cam.mill_face` (one face) |
| Rough out a lot of material fast | `cam.adaptive` |
| A flat-floored pocket | `cam.pocket_shape`; a curved floor: `cam.pocket` |
| Cut the outline, free the part | `cam.profile` without base + `cam.dressup_tag` |
| Round holes | `cam.drilling` (drill size), `cam.helix` (larger than the endmill), `cam.tapping`, `cam.thread_milling` |
| A slot one tool wide | `cam.slot` |
| Text or lines, a V-shaped carve, chamfered edges | `cam.engrave`, `cam.vcarve`, `cam.deburr` |
| A 3D curved surface | `cam.surface`, `cam.waterline`, `cam.planar_surface` |

## The tools

Common op params: `job` (needed when the document has several), `tool_controller` (name or label; needed when
the Job has several), `label`, `coolant_mode` (2D ops: None, Flood, Mist). Depths are Z in mm: `start_depth`
(default stock top), `final_depth` (default from the base or the model bottom; must be below start_depth),
`step_down` > 0. Every result gives `path {commands, moves}`.

Errors every op shares: `made no cutting moves (2 commands ...)` (26.3 silently makes an empty path without a
base or the right bit; the hint says what to give); `failed: ...` (the op went Invalid); `X is not a model of Job`;
`has 2 tool controllers; name one of`; a wrong element kind (`Face`, `Edge`, `Vertex`). Any failed call is rolled
back, so fix the step and send the whole batch again.

### Job, stock, setup, workplane

- `cam.job_create {models, label?, stock?, template?}`: returns `cam.job_info` of the new Job. `stock`:
  `{type: "from_base", extent_neg?, extent_pos?}` (model box grown, [x, y, z] >= 0, default 1 mm), `{type: "box",
  size?, position?}`, `{type: "cylinder", radius?, height?, axis?, position?}`. `template`: an absolute .json from
  `cam.export_template` (Version 1, no Machine, bundled Post and tool shapes only).
- `cam.stock {stock}` replaces the stock; the result says whether it `encloses_model`.
- `cam.setup_sheet {...}`: defaults of new ops: `horiz_rapid`, `vert_rapid` (mm/min), `safe_height_offset`,
  `clearance_height_offset`, the `*_expression` fields, `coolant_mode`, `collision_avoidance`.
- `cam.job_info {job?}`: models, stock, tool controllers (feeds, spindle), operations (active, moves), workplanes.
- `cam.workplane {face? | origin?, tool_axis?, fixture?, label?}`: a named plane on a planar model face, or at
  origin with tool_axis as +Z; `fixture` G54..G59, G59.1..G59.9 or G54.1 P<n>.
- Errors: `is not a field of box stock`; sizes <= 0; `has no effect with a face` (origin, tool_axis); a non-planar
  face; `can not be a Job model ... inside a Body or Part container (give the container)`; a template that sets
  `Machine`, a non-bundled `Post` or tool shape; `give at least one setting to change`.

### Tool bits and tool controllers

- `cam.library_list {}`: bundled bits (5mm_Endmill, 3.175mm_Endmill, 5mm_Drill, 6mm_Ball_End, 6mm_Bullnose,
  30/45/60/90degree_Vbit, 45degree_chamfer, 5mm-thread-cutter, M8x1.25_Tap, 375-16_Tap, probe, slittingsaw),
  their parameters, the bundled library and the shapes with their parameter names.
- `cam.toolbit {bit | shape, parameters?, label?}`: a bundled `.fctb` bit, or a shape id (endmill, drill,
  v-bit, chamfer, ballend, ...) with `parameters` such as `Diameter`, `CuttingEdgeAngle`, `Flutes`. Its name
  comes from the label (`"Drill 5mm"` gives `Drill_5mm`); refer to it by label. Nothing is saved to a library.
- `cam.tool_controller`: create with `{toolbit, tool_number, horiz_feed, vert_feed, spindle_speed, spindle_dir?,
  label?}` (default label `TC: <bit label>`), or edit with `{controller, ...any field}`. Feeds mm/min > 0,
  spindle rpm; the result shows its G-code (`M6 T2`, `M3 S3000`).
- Errors: `give either bit ... or shape ..., not both`; `is not a parameter of this shape; its parameters: ...`;
  an angle outside 0..180; `the spindle would stay off` (give spindle_speed > 0 for a cutting bit); spindle_dir
  `None with a spindle speed makes 26.3 emit M4`; a probe with a spindle; `T2 is already ... with another bit`;
  `nothing would change` (an edit giving the current values).

### 2D operations

- `cam.profile {base?, side?, direction?, use_compensation?, offset_extra?, num_passes?, stepover?,
  finishing_passes?, finishing_offset?, process_perimeter?, process_holes?, process_circles?}`: no base = the
  model outline (default final depth the model bottom: a cut-out, add tags). Base faces or edges for a contour.
- `cam.pocket {base: floor faces, clearing_pattern?, step_over?, ...}`: 3D pocket down to (non-planar) faces.
- `cam.pocket_shape {base: faces or a closed edge loop, clearing_pattern?, angle?, start_at?, step_over?,
  extra_offset?, finish_depth?, use_outline?}`: 2.5D pocket. Patterns ZigZag, Offset, Line, Grid, No clearing.
- `cam.mill_face {base: planar faces, boundary_shape?, clear_edges?, exclude_raised?}`: face a face flat.
- `cam.mill_facing {clearing_pattern?, step_over?, angle?, pass_extension?, stock_extension?,
  axial_stock_to_leave?}`: face the whole stock top down to the model top (no base; stock must be above it).
- `cam.adaptive {base, operation_type?, side?, step_over?, stock_to_leave?, tolerance?}`: high-speed roughing.
- `cam.slot {base: faces, edges or vertices, extend_start?, extend_end?, path_orientation?, reference1?, ...}`.
- `cam.helix {base: round hole walls or circular edges, max_pitch?, side?, start_at?, step_over?}`.
- Errors: `FreeCAD 26.3 ignores it with these settings; it needs ...`: a setting 26.3 would hide, e.g. profile
  `side` without base faces or edges, `stepover` without num_passes > 1, `angle` with the Offset pattern,
  `start_at` without Offset, `finishing_offset` without finishing_passes, `pass_extension` with a spiral; leave it
  out or give what it needs. `26.3 did not keep params.X` (the value was changed back). `the slot's tool sweep cuts
  into the model` (shorten it with negative extend_start / extend_end). `is not a round hole` (helix).

### Holes, engrave, deburr, probe

Each checks the bit first: `the bit of TC: 5mm Endmill has shape endmill; cam.vcarve needs shape v-bit: give one
of the Job's controllers with one (...) or add one with cam.tool_controller`.

- `cam.drilling {holes, peck_depth?, chip_break?, dwell_time?, extra_offset?}`: G81, G83 with peck_depth, G73 with
  chip_break, G82 with dwell_time. `holes` are cylindrical hole walls only (a top face or an edge is refused: 26.3
  would drill at its centre or to its height). Bits: drill, reamer, endmill, ballend, bullnose, chamfer, v-bit.
- `cam.tapping {holes, dwell_time?, return_level?}`: G84; a tap bit with a pitch, and the controller's
  spindle_speed must be set (`has spindle speed 0 and 26.3 then writes no G84`).
- `cam.thread_milling {holes, major_diameter, minor_diameter, pitch, passes?, orientation?, direction?}`: a
  thread-mill bit; minor < major, and minor larger than the bit (`leaves no room for the ... bit`).
- `cam.engrave {edges: edges or faces, depth}`: depth is required (26.3 engraves at depth 0 otherwise) and may not
  reach below the part's bottom under the edges (`give depth <= ...`). Bits: v-bit, chamfer, endmill, ballend,
  taperedballnose.
- `cam.vcarve {faces, final_depth, finishing_pass?}`: V-bit only. `final_depth` is required (26.3's default is the
  stock bottom: through the part) and must be at or above the part's bottom under the faces.
- `cam.deburr {edges: edges or faces, width?, extra_depth?, direction?}`: chamfer, v-bit or endmill; the cut
  (width / tan(half the bit angle) + extra_depth) may not reach through the part.
- `cam.probe {point_count_x, point_count_y, x_offset?, y_offset?}`: G38.2 grid over the stock, a probe bit.

### 3D operations (OpenCAMLib)

- `cam.surface {faces?, cut_pattern?, step_over?, sample_interval?, boundary?}`: drop-cutter over the model or
  faces. `cam.waterline {faces?, algorithm?, sample_interval?, boundary?}`: constant-Z passes; faces without
  walls (a flat top alone) give no moves. `cam.planar_surface {strategy?, cut_pattern?, ...}`.
- `cam.rotary_surface` is **always refused** (it needs a Job Machine with a rotary axis, never set by these
  tools); use `cam.surface`.
- Errors: `sample_interval: must be > 0 mm`; `cut_pattern: is only used by strategy SurfaceScan`.

### Supplemental operations

- `cam.comment {text}` (no parentheses or line breaks), `cam.stop {mandatory?}` (M0, else M1).
- `cam.fixture {fixture}`: switch to G55, G59.1, G54.1 P3 ... here; it is a Custom op holding that word (26.3's own
  Fixture command breaks headless and writes a malformed word).
- `cam.custom {gcode: [lines]} | {gcode_file}`: every line must parse (26.3 drops a bad line silently; here it is
  an error). `gcode_file` is an absolute path to an existing regular .cnc, .g, .gc, .gco, .gcode, .nc, .ncc, .ngc,
  .tap or .txt file (a symlink's target must have one of those extensions too), at most 16 MiB, with no blank
  lines, checked line by line when the op is made; an error names the line number, not its content. These checks,
  the size cap and the path rules apply only when the op is made: 26.3 re-reads the file on every recompute
  without them, so a later edit or deletion of the file changes the op; prefer inline `gcode` unless the user
  keeps that file.
- `cam.copy {operation}`: linked duplicate. `cam.simple_copy {operations}`: a non-parametric Custom op with their
  G-code (same tool controller and coolant).
- `cam.op_array {operations, type?, copies?, offset?, copies_x?, copies_y?, angle?, centre?, points?, origin?,
  sorting?}`: Linear1D, Linear2D, Polar or Points. Points repeats the ops once per vertex of `points {object,
  vertices?}` (default every vertex), measured from `origin {object, vertex}`, in `sorting` Automatic (default) or
  Manual order (`reverse` reverses it); those objects must not be inside a Body or App::Part (an App::Part itself
  is fine: its vertices are read in global coordinates). Points errors: no `points`, a vertex `is on the origin`
  (default [0, 0, 0]; 26.3 drops that repeat), a vertex `at the same point as` an earlier one. Errors:
  `offset must not be [0, 0, 0]`, `angle must not be 0`, a field of another type (`swap_direction` is Linear2D
  only), ops with another tool controller or with coolant (26.3 gives an empty path).
- `cam.op_active {operation, active}`: inactive ops are not posted; `is already active` is an error.
- `cam.start_point {operation, point?}`: leave point out to clear it; `26.3 ignores the start point` is an error.

### Dressups

`cam.dressup_<kind> {base, label?, ...}`: `base` is an op or dressup at the top of the Job's operation list; the
dressup takes its place (the base is posted inside it, so name the dressup in later calls). A dressup that changes
nothing, leaves no move, or whose value 26.3 changes (`26.3 changed X from ... to ...; give a value in its
range`) is an error.

- `dogbone {side?, style?, incision?, custom?}`: bones in inner corners (a pocket or an inside profile).
- `tag {width?, height?, angle?, radius?}`: holding tags on a through profile (`Make the tags lower than the cut
  depth`). `lead_in_out {lead_in?, lead_out?, style_in?, style_out?, radius_in?, radius_out?, angle_in?, ...}`.
- `ramp_entry {method?, angle?, ...}`: ramps or a helix instead of plunges; the tool controller needs feeds.
- `plunge_milling {step_over?, use_drilling_cycle?, peck_depth?, ...}`. `drag_knife {filter_angle?, offset?,
  pivot_height?}` for a drag-knife cutter.
- `boundary {inside?, offset?}` keeps moves inside the stock box; `boundary_shape {boundary: solid, side?, offset?}`.
- `array {type?, copies?, offset?, ...}`, `mirror {mirror_axis?, keep_base_path?, ...}`.
- `axis_map {axis_map?, radius?}`: wraps a linear axis onto a rotary one, for a 4th-axis machine only.
- `z_correct {probe_file, segment_length?, arc_interpolate?}`: an absolute .txt or .xyz probe file (a symlink's target
  too, else `resolves to`), read only.

### Check, simulate, post

- `cam.sanity {path?, overwrite?}`: read-only squawks (WARNING, CAUTION, NOTE, TIP) and `critical`. Fix every
  WARNING you can: `has no feedrate`, `has no spindlespeed`, `is not used` (an unused controller). The unit
  schema WARNING (a per-second schema) only concerns the GUI display: tools take mm/min and the post writes mm/min.
  `path` writes the HTML report (absolute .html); it is never opened in a browser.
- `cam.inspect {operation?, offset?, limit?}`: the G-code of an op or the whole Job, paged. Feeds show in mm/s
  there (FreeCAD's internal unit: F10 is 600 mm/min).
- `cam.simulate {operations?, resolution?}`: voxel run (3-axis, vertical tool) giving the removed volume of each
  op; `warnings` names an op that removes nothing (check its depths). Resolution 1/2000 to 1/10 of the stock side.
  `gouges` lists each op that cuts into the Job's model: the stock top more than a voxel below the model top,
  with `samples` (cells), `max_depth` (mm) and one `location` [x, y, z]; a warning `<Label> (<Name>) gouges the
  model` names it too. A gouge is an error in the program: fix the op's side, offsets or depths and simulate again.
  A finer resolution finds smaller gouges.
- `cam.post_list {}`: posts with `status` allowed or refused (smoothie uploads over the network; dxf, fablin,
  snapmaker... write their own files, open dialogs or exit), their extensions, and the allowed args.
- `cam.post {post, path, args?, overwrite?}`: absolute path in an existing directory, extension .nc .ngc .gcode
  .tap .cnc .txt (.svg for svg, .sbp for opensbp). `args` from: `--metric`/`--inches`, `--comments`,
  `--header`, `--line-numbers`, `--modal`, `--axis-modal`, `--tlo`, `--translate_drill`, `--split-arcs`,
  `--tool_change` (each with its `--no-` form), `--precision=N` (0..8). With the Job's SplitOutput it writes
  `<stem>-<n>-<section><ext>` files instead of path.
- `cam.export_template {path, tool_controllers?, stock?, setup_sheet?, overwrite?}`: a .json Job template.
- Post errors: `is refused: it uploads G-code over the network`; `'--ip-addr' would send G-code over the network`;
  `'--inches' repeats or contradicts '--metric'` (each setting once); `<post> does not take <flag>`; `operation
  Profile is Touched ...; recompute the document` (only Up-to-date ops are posted); `has no active operation
  with cutting moves`; `already exists; pass overwrite true`; `is a symbolic link`; stale split files `from an
  earlier run`; a Job with `Machine` or PostProcessorPropertyOverrides set. If a post fails, nothing is written.
- Post guard errors (a bundled post that misbehaves, or a broken install): `<post> tried to open '<file>' for
  writing ... blocked` (also os.remove, os.rename, sqlite3.connect, ctypes.dlopen, subprocess.Popen, _thread...);
  `<post> changed the document (<Doc>#<Object>.<Property>, added ..., removed ..., added property ...); ...
  rolled back ...; recompute the document before posting again` (a rolled-back operation can stay Touched, so
  recompute first); `... but the call's rollback cannot undo <committed a transaction in <Doc>, saved <Doc> to
  '<file>', document <Doc>.Label, <Object>.<Property> editor mode or status, added extension ...>: the document
  may keep these changes` (check the document, use undo where needed, recompute); `<post> wrote its own file
  '<name>'`. A guard error comes before any other error of that call (an argument the post does not take, a
  failed load, SystemExit). Report it to the user; do not retry with another path. Limits: a write made in C++ (a save,
  exportStep, importDXF) is not blocked, only a save is named and only relative files in the working directory
  are found; os.mkfifo, os.mknod and _posixsubprocess.fork_exec are not seen; code in FreeCAD's process can switch
  the guard off.

## Pitfalls (FreeCAD 26.3)

- Face names change after every boolean: read the model's faces before picking a pocket floor or hole wall.
- The default tool controller has feeds and spindle speed 0: sanity reports it. Set it with `cam.tool_controller`
  or leave it unused (sanity then says `is not used`).
- A profile without base follows the model outline to the model bottom: a through cut that frees the part. Add
  `cam.dressup_tag`, or raise `final_depth`.
- After `cam.dressup_*`, its base is no longer in the Job's operation list: `cam.inspect`, `cam.copy` and the next
  dressup take the dressup's name.
- Only the tools' own calls are bundled-only. `bundled_posts_only` and `bundled_shapes_only` (in `cam_common.py`)
  wrap `cam.job_create` and `cam.post`. Opening a saved document that holds a Job is 26.3's own restore, which runs
  outside the tools. That restore classifies the user's `*_post.py` scripts and resolves tool shapes from the
  user's CAM asset store first. If the user's CAM folders hold untrusted posts or shapes, say so before opening
  such a document.

## Worked examples

Each block is a `batch` call on a new, empty document; the values are examples, not machining advice.

A 60x40x10 plate with a pocket and a through hole: endmill feeds set, a drill controller, the pocket with a helix
ramp entry, a pecked drilling, the outline cut out with holding tags, then the checks. The model's pocket floor is
`Face12` and the hole wall `Face11` (read them with `shape.topology` on another model):

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "part.primitive", "params": {"shape": "box", "length": 60, "width": 40, "height": 10}},
      {"command": "part.primitive", "params": {"shape": "box", "length": 20, "width": 15, "height": 4, "position": [8, 12, 6]}},
      {"command": "part.primitive", "params": {"shape": "cylinder", "radius": 4, "height": 10, "position": [45, 20, 0]}},
      {"command": "part.boolean", "params": {"operation": "cut", "objects": ["Box", "Box001"]}},
      {"command": "part.boolean", "params": {"operation": "cut", "objects": ["Cut", "Cylinder"]}},
      {"command": "cam.job_create", "params": {"models": ["Cut001"],
        "stock": {"type": "from_base", "extent_neg": [3, 3, 0], "extent_pos": [3, 3, 1]}}},
      {"command": "cam.tool_controller", "params": {"controller": "TC: 5mm Endmill", "horiz_feed": 600,
        "vert_feed": 150, "spindle_speed": 12000}},
      {"command": "cam.toolbit", "params": {"bit": "5mm_Drill", "label": "Drill 5mm"}},
      {"command": "cam.tool_controller", "params": {"toolbit": "Drill 5mm", "tool_number": 2, "horiz_feed": 300,
        "vert_feed": 80, "spindle_speed": 3000, "label": "TC: Drill"}},
      {"command": "cam.pocket_shape", "params": {"base": [{"object": "Cut001", "sub": "Face12"}],
        "tool_controller": "TC: 5mm Endmill", "clearing_pattern": "Offset", "step_over": 40, "step_down": 2}},
      {"command": "cam.dressup_ramp_entry", "params": {"base": "PocketShape", "method": "Helix", "angle": 30}},
      {"command": "cam.drilling", "params": {"holes": [{"object": "Cut001", "sub": "Face11"}],
        "tool_controller": "TC: Drill", "peck_depth": 2}},
      {"command": "cam.profile", "params": {"tool_controller": "TC: 5mm Endmill", "step_down": 2.5}},
      {"command": "cam.dressup_tag", "params": {"base": "Profile", "width": 6, "height": 2}},
      {"command": "cam.sanity", "params": {}},
      {"command": "cam.simulate", "params": {"resolution": 0.2}}
    ]
  }
}
```

Then post it in its own call, after checking it in the simulator (a path the user picks):

```
{"command": "cam.post", "params": {"post": "grbl", "path": "/home/me/cam/plate.nc", "args": ["--precision=3"]}}
```

A V-carved recess and a chamfered top edge: a 60 degree V-bit carves the 1 mm deep recess floor (`Face11`) down to
Z 7.5 at most, a comment and a mandatory stop separate it from the 45 degree chamfer of the top face's edges:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "part.primitive", "params": {"shape": "box", "length": 50, "width": 30, "height": 10}},
      {"command": "part.primitive", "params": {"shape": "box", "length": 30, "width": 12, "height": 1, "position": [10, 9, 9]}},
      {"command": "part.boolean", "params": {"operation": "cut", "objects": ["Box", "Box001"]}},
      {"command": "cam.job_create", "params": {"models": ["Cut"],
        "stock": {"type": "from_base", "extent_neg": [2, 2, 0], "extent_pos": [2, 2, 0]}}},
      {"command": "cam.toolbit", "params": {"bit": "60degree_Vbit", "label": "V60"}},
      {"command": "cam.tool_controller", "params": {"toolbit": "V60", "tool_number": 3, "horiz_feed": 400,
        "vert_feed": 100, "spindle_speed": 18000, "label": "TC: V60"}},
      {"command": "cam.toolbit", "params": {"bit": "45degree_chamfer", "label": "Chamfer45"}},
      {"command": "cam.tool_controller", "params": {"toolbit": "Chamfer45", "tool_number": 4, "horiz_feed": 500,
        "vert_feed": 100, "spindle_speed": 15000, "label": "TC: Chamfer"}},
      {"command": "cam.comment", "params": {"text": "V-carve the recess, then chamfer the top"}},
      {"command": "cam.vcarve", "params": {"faces": [{"object": "Cut", "sub": "Face11"}], "tool_controller": "TC: V60",
        "final_depth": 7.5}},
      {"command": "cam.stop", "params": {"mandatory": true}},
      {"command": "cam.deburr", "params": {"edges": [{"object": "Cut", "sub": "Face3"}], "tool_controller": "TC: Chamfer",
        "width": 0.5}},
      {"command": "cam.inspect", "params": {"operation": "Vcarve", "limit": 20}},
      {"command": "cam.simulate", "params": {"resolution": 0.1}}
    ]
  }
}
```
