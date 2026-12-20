---
name: bim
description: "Trigger: buildings and architecture with the BIM (Arch) workbench: a project, site, building and levels, walls, windows and doors, columns, beams, slabs, steel profiles, precast elements, rebar, roofs, stairs, railings, coverings, spaces (rooms), equipment and furniture, pipes, panels and nesting, frames, trusses, fences, axes and grids, BIM materials and layered walls, IFC types, properties and classification, model checks, schedules and SQL reports in a Spreadsheet, IFC import and export, section planes and 2D plans (bim.project, bim.site, bim.building, bim.level, bim.building_part, bim.project_setup, bim.add, bim.remove, bim.axis, bim.axis_system, bim.grid, bim.wall, bim.join_walls, bim.curtain_wall, bim.cut_plane, bim.debase, bim.window, bim.door, bim.window_presets, bim.column, bim.beam, bim.slab, bim.structure, bim.profile, bim.precast, bim.structural_system, bim.rebar, bim.roof, bim.stairs, bim.railing, bim.covering, bim.space, bim.space_boundaries, bim.equipment, bim.component, bim.reference, bim.pipe, bim.pipe_connector, bim.panel, bim.panel_cut, bim.panel_sheet, bim.nest, bim.frame, bim.truss, bim.fence, bim.material, bim.multi_material, bim.ifc_type, bim.ifc_properties, bim.classification, bim.check, bim.schedule, bim.report, bim.query, bim.ifc_export, bim.ifc_import, bim.section_plane, bim.section_svg, bim.techdraw_view, bim.drawing_view). Teaches the project to walls to openings to structure to data to IFC and 2D workflow, global coordinates with levels, the required sizes and the pitfalls."
---

# BIM

The `bim.*` tools drive FreeCAD 26.3's BIM workbench (the Arch objects) without its dialogs and clicks: you pass
names, points and sizes instead. Every mutating call is one undo step; put a whole floor in one `batch` for one undo
step. Results report the real `type` (TypeId), `name`, `label`, `bim_type` (Arch's kind: Wall, Structure,
Window...), `ifc_type` and `shape` (`null`, `valid`, `bbox`).

Refer to objects by the **`name` a result returned**. Arch labels are its own ("Wall", a slab may be labelled
"Beam") and are translated in a localized GUI ("Muro" in Spanish); give `name` to set your own label.

## Coordinates and levels

- **Every point and placement is global, in mm.** A `level` (or `parent`) parameter only puts the new object in
  that level, building part, building, site, project or group; it does **not** move it. On a level at elevation
  3000, give z 3000 yourself (Arch does the same).
- Set a level's elevation when you create it. A level (a BuildingPart) moves its children when its own placement
  changes, so moving it later with `object.set` moves everything in it.
- Spatial objects (project, site without terrain, building, level, axis system, schedule) may have an empty shape:
  they report `null: true`, which is fine for them.

## Workflow

1. **Project:** `bim.project_setup` `{levels, level_height, axes?}` makes the project, site, building and levels
   named `Level 0`, `Level 1`... at z 0, level_height, ..., all nested, plus an optional axis grid `{count_x,
   spacing_x, count_y, spacing_y}` in the building. Or build it piece by piece: `bim.project`, `bim.site`
   `{parent}`, `bim.building` `{parent}`, `bim.level` `{elevation, height, parent}`, `bim.building_part`
   `{ifc_type}` (e.g. Element Assembly).
2. **Walls** on Draft lines or wires (`draft.line`, `draft.wire` with `fill: false`) or sketches.
3. **Windows and doors** from presets, hosted in the walls they cut.
4. **Structure:** columns, beams, slabs, profiles, precast elements, rebar.
5. **Building elements:** roofs, stairs, railings, coverings, spaces, equipment.
6. **Systems:** pipes, panels and nesting, frames, trusses, fences.
7. **Data:** materials, IFC types and properties, classification, `bim.check`, schedules and reports.
8. **Output:** IFC export (and import), section planes and their 2D views.

Check each result's `shape.valid` and the batch `verification` (`recompute` "ok", no `invalid_objects`).

## Spatial structure and axes

- `bim.add` `{objects, host}` (Arch.addComponents): children of a level, building, site, project or group; on a
  wall or structure the objects become **additions** fused to it (a window gets the wall as host, an axis becomes a
  structure's axis). Nothing changed is refused.
- `bim.remove` `{objects, host, subtract?}`: takes the objects out of the host's children or additions; with
  `subtract: true` they are cut from a wall or structure (a box makes a hole). `host` is required.
- `bim.axis` `{count, spacing, length?, placement?}`: parallel lines along y, spaced along x (turn them with the
  placement angle). `bim.axis_system` `{axes}` groups axes and reports its intersection `points`. `bim.grid`
  `{rows, columns, width, height}`: an Arch grid of equal cells over width (x) by height (towards -y).

## Walls

**`bim.wall`** `{base | length, width, height, align?, offset?, placement?, name?, level?}`:

- On a `base` (line, wire, sketch or face) the base places it; without one, a `length` along x, and `placement`
  is the middle of its bottom centre line.
- `align`: `Center` (default), `Left` or `Right` of the base; `offset` from the base, mm.
- **Always give `width` and `height`**: Arch's defaults are user preferences.
- A closed wire gives one wall around a room; a multimaterial sets the width from its layers (below).

**`bim.join_walls`** `{walls}`: merges 2 or more walls on lines into the **first** one (Arch_MergeWalls). The others
are deleted (reported as `removed`) and their windows move to it. The walls need the same width, height and align.

**`bim.curtain_wall`** `{base, height?, vertical_sections?, horizontal_sections?}`: mullions and glass panels on a
line, wire or face. **`bim.cut_plane`** `{object, plane: {object, sub}, remove?}`: cuts a wall or structure with a
planar face; `remove` `behind` (default) or `front` of the face normal. **`bim.debase`** `{wall}`: a wall on one
straight line keeps its shape and is driven by its own length.

## Windows and doors

`bim.window_presets` lists the presets with their tool and IfcType, and the size parameters with defaults.

- **`bim.window`** presets: `Fixed`, `Open 1-pane`, `Open 2-pane`, `Sash 2-pane`, `Sliding 2-pane`,
  `Sliding 4-pane`, `Awning`, `Opening only`. **`bim.door`** presets: `Simple door`, `Sliding door`, `Glass door`.
- Sizes: `width`, `height` (window 1000 x 1000, door 1000 x 2100 by default), the frame sizes `h1`, `h2`, `h3`,
  `w1` (frame depth, 100), `w2` and the offsets `o1`, `o2`. Every size but the offsets must be > 0.
- `placement.position` is the **lower-left corner**, global; unturned, the window stands in the XZ plane, width
  along x, height along z. Put it **inside the wall**: for a wall along x centred on y 0, use y 0 and the sill
  height in z. Turn it with the placement angle for walls along y.
- `hosts`: the walls, structures or roofs it cuts. Each host must lose volume, else the call is refused (the
  window is not in the wall); the result lists each host's `removed_volume`.
- `Opening only` is just a hole: it needs `hosts` and reports `null: true`.
- Or build one on a closed `base` (sketch or wire) with `parts` `[{name, type: Frame|Solid panel|Glass panel|Louvre,
  wires: "Wire0,Wire1", thickness, offset}]`; sizes are for presets only.

## Structure

- **`bim.column`** `{height, length + width | profile, placement}`: a section centred on its placement, extruded up.
- **`bim.beam`** `{start, end, width + height | profile}`: between two points, section upright. A vertical beam is
  refused: use a column.
- **`bim.slab`** `{base, thickness}`: from a **closed** base (closed wire, rectangle, sketch or face object, or one
  face `{object, sub}`), extruded **down**, so the slab's top is the base. IfcType Slab.
- **`bim.structure`** `{base, height}` or `{profile, height | path}`: a closed base or face extruded along its
  normal, or a profile preset extruded up or swept along a path. An open line base is refused (use `bim.beam`).
- **`bim.profile`**: no params lists the categories (HEA, IPE, RHS, CHS...); `{category}` lists its presets and
  dimensions; `{preset, placement?}` makes the 2D profile.
- **`bim.precast`** `{type: Beam|I-Beam|Pillar|Panel|Slab|Stairs, length, width, height, ...details}`: precast
  concrete from its lower-left corner. Details default to 0; Slab needs a wide enough section and Stairs need
  `riser_number`, `riser` and `tread`, else the shape is null and refused.
- **`bim.structural_system`** `{structure, axes}`: one structure repeated at the axes' intersections.
- **`bim.rebar`** `{host, diameter, amount | spacing, path | face + points, offset?, offset_end?}`: Arch rebar (not
  the Reinforcement addon) in a structure or precast host. The bar follows an open wire or sketch `path`, or
  `points` (global, >= 2, in the plane of `face`, e.g. `Face6`, the top of a column). Reports `bars` and `spacing`.

## Building elements

- **`bim.roof`** `{base, angles?, runs?, thickness?, overhang?}`: on a closed wire; each list holds one value for
  every edge or one per edge (angle 90 makes a gable end).
- **`bim.stairs`** `{width, height, length + steps | base}`: one flight with Arch's railings on both sides, along x
  from its placement, or along a base line. `steps` >= 2.
- **`bim.railing`** `{stairs, height?, offset?}`: adds railings to stairs that have none, or changes them.
- **`bim.covering`** `{base, thickness?, predefined_type?}`: a floor finish, cladding or ceiling on a face
  `{object, sub}` or a closed profile.
- **`bim.space`** `{base | boundaries}`: a room from a solid, or bounded by faces (the walls' inner faces, a
  floor's top); reports its floor `area` in mm². `bim.space_boundaries` `{space, add?, remove?}` edits them.
- **`bim.equipment`** `{base?, mesh?, ifc_type?, model?, product_url?, standard_code?, power?}`: furniture or an
  appliance from any shape (a PartDesign body, a Part box). Default IfcType Furniture.
- **`bim.component`** `{base | clone_of, ifc_type?}`: makes any shape a BIM object, or clones a component.
- **`bim.reference`** `{file, part?, placement?}`: one part (or all) of another `.FCStd` file.

## Systems

- **`bim.pipe`** `{base | length, diameter | profile, wall_thickness?}`: along one open line or wire, or by
  length up z. **`bim.pipe_connector`** `{pipes, radius?}`: 2 pipes sharing an end give an elbow, 3 a tee; the
  pipes are shortened by the radius.
- **`bim.panel`** `{thickness, base | length + width}`; **`bim.panel_cut`** `{panel}` its flat outline;
  **`bim.panel_sheet`** `{cuts, width, height}` a stock board; **`bim.nest`** `{container, objects}` places one-face
  cuts in a one-face sheet (it moves them; overflow sheets go to the right; nothing fits is refused).
- **`bim.frame`** `{base, profile}`: a profile preset or closed 2D object swept along every edge of a base.
- **`bim.truss`** `{base, height_start?, height_end?, strut_width?, strut_height?, rod_size?, rod_sections?,
  rod_type?, rod_mode?}`: on one straight line; Arch's sizes are tiny (100/200 mm), give yours.
- **`bim.fence`** `{section, post, path}`: solid section and post, drawn from x 0 along x, repeated along a path.

## Data: materials, IFC data, checks and schedules

- **BIM materials are Arch materials**, which walls layer by and the IFC export reads: **`bim.material`**
  `{name, color?, density?, description?, card?, objects?}` makes one (optionally from a wave 5 card, `card`
  `{uuid}` from `material.list`) and assigns it; `{material, objects}` assigns an existing one.
  **`bim.multi_material`** `{layers: [{material, thickness}], objects}` makes layered walls: the wall width becomes
  the layers' sum, one solid per layer; a 0 thickness fills the rest. Wave 5's `material.assign` is for Part
  objects, not BIM objects.
- **`bim.ifc_type`** `{object, ifc_type?, predefined_type?, force_brep?}`: the IfcType (checked against Arch's list;
  the error names the closest), the PredefinedType and the export-as-brep flag.
- **`bim.ifc_properties`** `{object, set?, remove?, quantities?}`: reads with no change; `set` `[{name, pset, type,
  value}]` (e.g. `IsExternal`, `Pset_WallCommon`, `IfcBoolean`, `true`; values are type-checked), `quantities`
  `{Height: true}` the exported quantities.
- **`bim.classification`** `{objects, system, code}`: stored as `StandardCode` "system code" (system one word, e.g.
  Uniformat), exported as an IfcClassificationReference.
- **`bim.check`** `{objects?, checks?}`, read-only: Arch.check (non-closed, invalid or non-solid shapes) plus the
  headless BIM_Preflight tests (`hierarchy`, `sites`, `buildings`, `storeys`, `undefined`, `materials`,
  `standards`). It reports `problems`, `passed` and the preflight tests it did `not_run`, with the reason. Pass
  `objects` (e.g. `["Building"]`) to check only the model: the whole document also includes helpers such as a
  PartDesign body's origin planes, which Arch reports as "not closed".
- **`bim.schedule`** `{name?, rows: [{operation, value, unit?, objects?, filter?}]}`: each row counts (`value`
  `count`) or sums a property (`Shape.Volume`, `Length`, `Area`) with a unit (`m`, `m^2`, `m^3`); `filter`
  `IfcType:Wall`, `!Label:temp`, joined by `;`. The result goes to a **Spreadsheet** (`sheet`, e.g. `Result`) and
  the call returns its `rows`. Read, format and export it with `spreadsheet.get`, `spreadsheet.format` and
  `spreadsheet.export`.
- **`bim.report`** `{name?, statements: [{query}]}`: Arch SQL `SELECT ... FROM document WHERE ...`, written in
  order into a `ReportResult` sheet. **`bim.query`** `{sql}` or `{bim_type?, ifc_type?, property?: {name,
  value?}}` finds objects without changing anything.

## IFC and 2D

- **`bim.ifc_export`** `{path, objects?, schema?, overwrite?}`: the classic exporter, `IFC4` (default) or
  `IFC2X3`, metre units. Without `objects` it exports the root objects with their contents (the project). It
  writes through a temp file and replaces an existing file only with `overwrite: true`; it reports the IfcProduct
  `entities` written (IfcWall, IfcWindow, IfcOpeningElement...).
- **`bim.ifc_import`** `{path}`: the classic importer, sequentially, into the call's document as one undo step
  (open a new one with `document.create` first); reports the new objects by IfcType. A wall comes back with its
  openings. See the pitfalls for what does not import yet.
- Neither writes your FreeCAD preferences. NativeIFC (IFC_* commands) is not used.
- **`bim.section_plane`** `{objects, placement?}`: cuts the listed objects along its placement's z (default:
  horizontal through their centre). For a floor plan, place it at sill height, e.g. `[x, y, 1500]` on level 0.
- **`bim.section_svg`** `{section, path, render?, overwrite?}`: the cut as an `.svg` file (`Wireframe`; `Solid` needs
  the GUI). **`bim.techdraw_view`** `{page, section, scale?, x?, y?}`: a TechDraw Arch view on a `techdraw.page`
  (scale 0.02 is 1:50). **`bim.drawing_view`** `{section}`: a 2D drawing in the 3D document with the viewed lines
  and the cut faces. `draft.shape2dview` of the section plane gives one Shape2DView alone.

## Pitfalls

- **Sizes are required.** Arch's default sizes are GUI preferences, 0 headless, which give null shapes: give wall
  width and height, stairs width, height, length and steps, pipe diameter, panel sheet width and height, and the
  precast details you need. Truss defaults are tiny.
- **Levels only parent** (above): give the level's z yourself.
- **Join walls keeps the first wall** here (Arch's own joinWalls keeps the last) and leaves the old base lines in
  the document; the walls need the same width, height and align.
- **Window presets:** a zero size is refused (Arch would make nothing). A window that does not cross its host is
  refused. A curtain wall is 50 mm taller than its height (mullions are centred on the edges).
- **Structure on an open line is null:** use `bim.beam`. A column longer than it is high is classed as a Beam by
  Arch. A slab extrudes down; its default label may read "Beam": give `name`.
- **Rebar** bars repeat along -z of the base's placement; `points` off the face plane are refused.
- **Stairs** always get railings; the top step is one riser below `height`. `bim.railing` never duplicates them.
- **A single face** as a space base becomes the whole space; bound a room with several inner faces instead.
  Equipment from a mesh alone has an empty shape.
- **Roof lists** longer than the base's edges are refused (Arch would cut them silently).
- **Default IfcTypes** pass through from Arch: a frame is Railing, a fence Actuator, a truss Beam, a panel Plate,
  equipment Furniture. Set the right one with `bim.ifc_type`.
- **IfcType undo:** changing an IfcType rebuilds the IFC attributes; undo restores the type but resets
  PredefinedType, and redo drops it. Set PredefinedType again after an undo.
- **Schedules and reports** keep Arch's AutoUpdate on: they follow the model, and their document observers
  outlive the objects (Arch's behaviour).
- **`bim.remove`** needs its `host` (Arch's hostless path crashes headless); `bim.add` refuses a call that changes
  nothing.
- **IFC import:** the classic importer was written for ifcopenshell 0.7. `bim.ifc_import` runs it with a scoped
  settings shim that is restored afterwards, also on error. It still fails, and imports nothing, on:
  - a file with an **IfcGrid** (axes from `bim.project_setup` `axes`, `bim.axis_system` or `bim.axis`):
    "'tuple' object has no attribute 'append'";
  - **in the FreeCAD GUI**, even a plain wall-and-window file: "type must be int, dict or tuple, not float" (the
    importer sets a view's transparency to a float). Import headless (the MCP server's headless mode).
  The importer also writes a colour table into the document's metadata, which undo does not revert. Export works
  in both, with or without axes.
- **Rolled-back batches** with hosted windows may print ArchWindow "deleted object" tracebacks in the log; the
  rollback is still complete.
- **Section plane size** is a view property (`DisplayLength`/`DisplayHeight`); it does not change the cut.

## Worked example

A 5 x 4 m room on one level: a project with `Level 0`, a 200 mm wall around a closed wire, a 1200 x 1200 window
and a door hosted in its front side, a 200 mm floor slab, a kitchen unit modelled in PartDesign and made BIM
equipment, concrete on the wall and slab, a schedule of walls, windows and doors in a Spreadsheet and a model check:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [500, 3200], "width": 1200, "height": 600}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 1200},
          {"type": "distance", "geo1": 1, "value": 600}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 900}},
      {"command": "bim.project_setup", "params": {"levels": 1, "level_height": 3000}},
      {"command": "draft.wire", "params": {"points": [[0, 0, 0], [5000, 0, 0], [5000, 4000, 0], [0, 4000, 0]],
                                           "closed": true, "fill": false}},
      {"command": "bim.wall", "params": {"base": "Wire", "width": 200, "height": 3000, "align": "Center",
                                         "level": "Level 0"}},
      {"command": "bim.window", "params": {"preset": "Open 2-pane", "width": 1200, "height": 1200,
                                           "hosts": ["Wall"], "placement": {"position": [1000, 0, 900]},
                                           "level": "Level 0"}},
      {"command": "bim.door", "params": {"preset": "Simple door", "hosts": ["Wall"],
                                         "placement": {"position": [3500, 0, 0]}, "level": "Level 0"}},
      {"command": "draft.rectangle", "params": {"corner": [-100, -100, 0], "length": 5200, "height": 4200}},
      {"command": "bim.slab", "params": {"base": "Rectangle", "thickness": 200, "name": "Floor slab",
                                         "level": "Level 0"}},
      {"command": "bim.equipment", "params": {"base": "Body", "ifc_type": "Furniture", "name": "Kitchen unit",
                                              "level": "Level 0"}},
      {"command": "bim.material", "params": {"name": "Concrete", "color": [0.7, 0.7, 0.7], "density": 2400,
                                             "objects": ["Wall", "Floor slab"]}},
      {"command": "bim.schedule", "params": {"name": "Quantities", "rows": [
        {"operation": "Walls", "value": "count", "filter": "IfcType:Wall"},
        {"operation": "Wall volume", "value": "Shape.Volume", "unit": "m^3", "filter": "IfcType:Wall"},
        {"operation": "Windows", "value": "count", "filter": "IfcType:Window"},
        {"operation": "Doors", "value": "count", "filter": "IfcType:Door"}]}},
      {"command": "bim.check", "params": {"objects": ["Building"]}}
    ]
  }
}
```

The window removes 0.288 m³ from the wall and the door 0.42 m³ (each step lists its host's `removed_volume`); the
door is named `Window001` with IfcType Door. The slab spans z -200 to 0. The schedule writes the `Result` sheet:
1 wall of 10.092 m³ (18 m of centre line x 0.2 x 3, minus the openings), 1 window, 1 door. `bim.check` passes
`arch`, `hierarchy`, `sites`, `buildings`, `storeys` and `undefined`, and lists the window, door and kitchen unit
under `materials` and every element and the material under `standards` (no classification yet:
`bim.classification`).

Then, outside the batch: `bim.ifc_export` `{"path": "/home/me/room.ifc"}` writes IfcSite, IfcBuilding,
IfcBuildingStorey, IfcWall, IfcWindow, IfcDoor, 2 IfcOpeningElement, IfcSlab, IfcFurnishingElement and one
IfcBuildingElementProxy; headless, `document.create` and `bim.ifc_import` `{"path": "/home/me/room.ifc"}` read it
back (wall, window, door, slab, furnishing element and the material). For a floor plan,
`bim.section_plane` `{"objects": ["Wall", "Window", "Window001"], "placement": {"position": [2500, 2000, 1500]}}`,
then `techdraw.page` and `bim.techdraw_view` `{"page": "Page", "section": "Section", "scale": 0.02}`, or
`bim.section_svg`. In the GUI, take a `view.screenshot`.
