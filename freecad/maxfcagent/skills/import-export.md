---
name: import-export
description: "Trigger: saving a model to a file for another CAD program, a supplier or a 3D printer, or bringing a model file in: STEP, STEPZ, IGES, BREP, STL, OBJ, 3MF, AMF, PLY, OFF, DXF, SVG or glTF export or import (model.export, model.import). Teaches the formats, the safe-write rules for files, mesh tessellation, container placements, what an import creates and each error."
---

# Import and export of model files

`model.export` writes objects to a file and `model.import` inserts a file into a document. The format follows the
file extension (any case):

- **STEP** (`.step`, `.stp`): exchange with other CAD programs, the default choice. Shapes carry the object
  labels. Import gives one `Part::Feature` per shape with its STEP name; several sit under an `App::Part`.
- **STEPZ** (`.stpz`): STEP compressed with gzip, for smaller files; otherwise as STEP. Import also reads a zip
  of STEP files: every `.step` and `.stp` file in it is imported, folders and other files are skipped. A STEPZ
  file may unpack to at most 1 GiB, and a zip may hold at most 1000 entries.
- **IGES** (`.iges`, `.igs`): older CAD and CAM programs. Labels are written but not read back. Import gives one
  `Part::Feature` named after the file, holding faces, not solids.
- **BREP** (`.brep`, `.brp`): exact OpenCASCADE geometry, FreeCAD to FreeCAD, without names. Import gives one
  `Part::Feature` named after the file.

- **Mesh files**: STL (`.stl`, binary; `ascii: true` for ASCII STL), AST (`.ast`, ASCII STL), OBJ (`.obj`),
  3MF (`.3mf`), PLY (`.ply`), OFF (`.off`), SMF (`.smf`), BMS (`.bms`, FreeCAD's own binary mesh) and AMF
  (`.amf`, export only: FreeCAD cannot read it). For 3D printing use 3MF or STL. Triangles only: curved faces
  become flat facets and the exact geometry is lost. Import gives one `Mesh::Feature` named after the file (OBJ:
  one per group; an OBJ export writes one group per object). Turn a mesh into a shape with `part.from_mesh`.
- **DXF** (`.dxf`): 2D drawings for laser, plasma and CAD drafting. Export the sketch or flat wire you want: every
  edge is written as a 3D line, circle, arc or spline, with no projection, so a solid becomes all its edges (the
  shared ones twice) and faces are not written. For a flat drawing of a 3D part, use TechDraw (`techdraw.export`)
  or export the sketch that made it. Import gives one `Part::Feature` per DXF entity, plus layer objects; the
  user's DXF import preferences (layers, joining, texts) apply.
- **SVG** (`.svg`, import only): one `Part::Feature` per element, in the XY plane, faces for filled shapes and wires
  for outlines. SVG's Y axis points down, so the drawing comes in mirrored: Y values are negative.
- **glTF** (`.gltf`, `.glb`): web and render viewers. Only the FreeCAD GUI reads and writes it; headless, both
  tools refuse with `gui_required` and change nothing: use STEP, OBJ or 3MF there. glTF holds triangles, so an
  import gives an `App::Part` (named after the exported object) with one `Part::Feature` per face, each a shell
  of flat triangles: no solid and no exact geometry. Use STEP to exchange solids.

Colours are not written.

## Export

1. **Pick the objects.** `objects` takes names or labels of anything with a shape: Part features, a PartDesign
   Body (its tip, the finished solid), a feature inside a Body, or a whole App::Part. Export the Body, not its
   last feature, unless the user asks for an intermediate state. Groups and objects without a shape are refused.
   For a mesh format `objects` also takes `Mesh::Feature` objects; a mesh cannot go to STEP, IGES, BREP or DXF
   (convert it with `part.from_mesh` first).
2. **Positions are global.** Every shape and mesh is written in document coordinates, so a Body or feature inside
   an App::Part, a feature inside a moved Body, or a moved mesh lands where it shows in the model.
3. **Mesh fineness.** For a mesh format, shapes are tessellated as `mesh.from_shape` does: `linear_deflection`
   (mm between surface and triangles, default 0.1), `angular_deflection` (degrees, default 28.65) and `relative`.
   Smaller values give more facets and a closer volume. These settings, and `ascii`, are refused for other formats.
4. **The path.** An absolute path, ending in one of the extensions above, in a directory that exists. A
   symbolic link is refused (it would write somewhere else). An existing file is replaced only with
   `overwrite: true`: ask the user before overwriting a file.
5. **Check the result.** It gives `format`, `bytes` and the global `bbox` of what was written: compare the bbox
   with the model's size. A mesh export also gives `facets` and the `tessellation` settings used.

The file is written in full to a hidden temp file in the same directory and only then moved into place, so a
failed export never leaves a half-written file and never touches the file it would replace. Without
`overwrite`, a file that appears at that path during the export is kept and the call fails. A replaced file
keeps its permissions; a new file gets the permissions the umask allows.

Example: `model.export` with `{"objects": ["Body"], "path": "/home/me/bracket.step"}`; again with
`"overwrite": true` once the user agrees to replace the file. For printing:
`{"objects": ["Body"], "path": "/home/me/bracket.3mf", "linear_deflection": 0.05}`.

## Import

`model.import` with `{"path": "/home/me/bracket.step"}` inserts the file into the active document (or
`document`), as one undo step, and returns the created objects with their shape type, solids, volume and bbox
(meshes: `mesh` with facets, points, volume, whether it is a closed solid, and bbox).
The imported objects are plain shapes: they do not follow later changes to the file, and they have no feature
history. To edit one, model on top of it (a Part boolean, or a PartDesign Body with it as a base feature).

The path is an absolute path to an existing file with one of the extensions, also after following symbolic
links. A missing, empty or unreadable file, or one with no shape, changes nothing.

## Errors

| Error | Fix |
|---|---|
| `params.path: give an absolute file path` | Give the full path from `/`. |
| `params.path: the file must end in ...` | Use one of the listed extensions; it picks the format. |
| `params.path: ... already exists; pass overwrite true` | Ask the user, then `overwrite: true`; or another name. |
| `params.path: ... is a symbolic link` | Give the path of the real file. |
| `params.path: the directory ... does not exist` | Use an existing directory; the tools never create one. |
| `params.objects[i]: ... has no shape` | Export a Body, feature or App::Part, not a group. |
| `params.path: ... is not a readable STEP file` (import) | The file is damaged, or its extension is wrong. |
| `params.path: ... unpacks to more than ... bytes` (STEPZ) | Unpack it yourself and import the STEP files. |
| `params.path: ... holds no .step or .stp file` (STEPZ) | The zip holds no STEP file; check what it contains. |
| `params.linear_deflection: applies to mesh formats only` | Drop the setting, or export a mesh format. |
| `params.ascii: applies to .stl files only` | ASCII is an STL choice; drop it for other formats. |
| `params.objects[i]: ... has no faces to mesh` | A mesh format needs faces; export a wire or sketch as DXF. |
| `params.path: ... is not a readable STL file` (any format) | The file is damaged, or its extension is wrong. |
| `gui_required: ... glTF ... needs the FreeCAD GUI` | Run in the FreeCAD GUI, or use STEP, OBJ or 3MF. |
| `execution_error: cannot write in the directory of ...` | The directory is read-only; pick another one. |
| `execution_error: writing ... failed ...; no file was written` | Read the reason (disk full, permissions). |
