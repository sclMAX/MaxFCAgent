# Wave 3: Part, exhaustive

Wave 3 of `odd/tasks/workbench-coverage.md` covers every Part workbench command of FreeCAD 26.3 with MaxFCAgent core tools (`part.<feature>`). Branch `feat/wave3-part` starts from `main` at `c4f9599`. Each slice of about 400 lines is its own commit and PR.

## Specs

S1. **Verbatim, the user (2026-12-18):** "vamos con 3." The user chose it in reply to: "¿Probás primero la wave 2 desde el chat, o arranco con la wave 3 (Part)?"

S2. **Scope (`workbench-coverage.md`, wave 3 row and S3):** "Primitives (box, cylinder, sphere, cone, torus, tube, wedge, prism, helix, spiral, plane, circle, ellipse, polygon, point, line), boolean (cut, fuse, common, section, slice, split), extrude, revolve, loft, sweep, mirror, fillet, chamfer, offset 2D/3D, thickness, compound and its explode, check geometry, refine shape, ruled surface, shape from mesh, projection on surface, attachment". The scope is "Exhaustivo": every Part command of 26.3 from the T1 inventory is covered before wave 4.

S3. **Conventions (`workbench-coverage.md`):**
- **Core tools:** they live under `freecad/maxfcagent/tools/`, with ids `part.<feature>`.
- **Transactions:** every mutating call is one transaction, rolled back as a whole on error.
- **Results:** results are checked against the document, and refs are stable.
- **Each tool:** it has a `describe` entry, an example, and errors that tell the agent how to fix the call.
- **Checks:** test-first, then the host suite, the FreeCAD suite, and a GUI macro through `tools/freecad-dev.py`.
- **Skill:** the wave ends with `freecad/maxfcagent/skills/part.md`, which has a frontmatter `Trigger:` and is listed in the skill index, plus a real try from the chat. The try is done by the user.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2 | Read-only inventory of the Part commands and their Python API in 26.3, and how the repo's PartDesign tools are built (the template for Part). Done inline because the explorer's quota ran out (L2). The later tasks are derived from it | (L2) |
| T2 | S2, S3 | Test-first: `part.primitive`. Solids: box, cylinder, sphere, cone, torus, ellipsoid, prism, wedge, and tube (`BasicShapes.Shapes.makeTube`). Curves and 2D: plane, circle, ellipse, regular polygon, point (`Part::Vertex`), line, polyline (`Part::Polygon`), helix and spiral. Placement plus an optional attachment. Reuses the size and angle validation of `partdesign_primitives.py`. Module `tools/part_primitives.py` || PR #50, `286a628` |
| T3 | S2, S3 | Test-first: `part.boolean` (cut, fuse, common, section; fuse and common of 3+ shapes through `Part::MultiFuse` and `MultiCommon`; refine). `part.split` (boolean fragments, slice, slice apart, XOR through `BOPTools.SplitFeatures`). `part.join` (connect, embed, cutout through `BOPTools.JoinFeatures`). An empty or no-op result is an error. Module `tools/part_boolean.py` || PR #51, `77ae267` |
| T4 | S2, S3 | Test-first: `part.extrude` (`Part::Extrusion`: length forward and back, symmetric, direction, taper, solid), `part.revolve` (`Part::Revolution`), `part.mirror` (`Part::Mirroring`), `part.scale` (`Part::Scale`). Inputs are sketches, shapes or faces. Module `tools/part_create.py` || PR #52, `34225d4` |
| T5 | S2, S3 | Test-first: `part.loft` (`Part::Loft`), `part.sweep` (`Part::Sweep`: spine, Frenet, transition), `part.ruled_surface`, `part.make_face` (`Part::Face` from sketches and wires), `part.project_on_surface` (`Part::ProjectOnSurface`). Module `tools/part_surface.py` || PR #54, `b586cdc` |
| T6 | S2, S3 | Test-first: `part.fillet` and `part.chamfer` (`Part::Fillet`/`Chamfer`, edges by stable ref with per-edge sizes), `part.offset` (3D, `Part::Offset`), `part.offset2d` (`Part::Offset2D`), `part.thickness` (`Part::Thickness`, faces to remove). Module `tools/part_dressup.py` || PR #53, `901abbe` |
| T7 | S2, S3 | Test-first: `part.compound` (create), `part.explode` (`CompoundTools.Explode`), `part.compound_filter`, `part.refine` (`Part::Refine`), `part.reverse` (`Part::Reverse`), `part.copy` (simple, transformed, element copy). Module `tools/part_compound.py` || PR #55, `edbf8ee` |
| T8 | S2, S3 | Test-first: `part.check` (Check geometry and Shape info; read-only, reports every problem with its sub-element), `part.make_solid` (convert to solid), `part.build` (Shape builder: edge, wire, face, shell, solid from sub-elements), `part.defeaturing`, `part.cross_sections`, `part.tolerance_set`. These four have no parametric type in 26.3 (L2) except tolerance set; each says so in its result. Module `tools/part_shape.py` || PR #56, `64f5a48` |
| T9 | S2, S3 | Test-first: `part.datum` (`Part::DatumPlane`, `DatumLine`, `DatumPoint`, `LocalCoordinateSystem`) and `part.attachment` (edit the attachment of any attachable object: references, mode, offset). Reuses the attacher helpers of `partdesign_reference.py`. Module `tools/part_attach.py` || PR #57, `8c72ad5` |
| T10 | S2, S3 | Test-first: `part.link_array` (the 26.3 `Part::LinkArrayLinear`, `LinkArrayPolar`, `LinkArrayCircular`, `LinkArrayPath`, `LinkArrayPoint`). Module `tools/part_arrays.py` || PR #58, `afc82ee` |
| T11 | S2, S3 | Test-first: `part.from_mesh` (Shape from mesh with a sewing tolerance, Points from mesh) and `part.curve_net` (`Part::CurveNet` import). Module `tools/part_mesh.py` || PR #59, `37f5d3f` |
| T12 | S3 | Inline: `freecad/maxfcagent/skills/part.md` (Part vs PartDesign, when to use each tool, worked examples), the skill index, and a GUI macro check. Then the user tries it from the chat || PR #61, `99e2c41` |

## Log

L1: 2026-12-18. The user, verbatim: "vamos con 3."

L2: T1 inventory, 26.3. The explorer subagent failed on quota (Antigravity, "resets in 19h19m"), so the parent did it inline. Evidence: `strings usr/lib/PartGui.so` for `Part_*` names, `Mod/Part/**` `addCommand` calls, and two `tools/freecadcmd-locked` probes of `doc.addObject` for every type.
- **Commands (PartGui.so plus Python):**
  - **Primitives:** Box, Cylinder, Sphere, Cone, Torus, Tube, and the Primitives dialog: plane, box, cylinder, cone, sphere, ellipsoid, torus, prism, wedge, helix, spiral, circle, ellipse, point, line, regular polygon, spline.
  - **Booleans:** Boolean dialog, Cut, Fuse, Common, Section; BOPTools: BooleanFragments, Slice, SliceApart, XOR, JoinConnect, JoinEmbed, JoinCutout, ToleranceSet.
  - **Creation and modification:** Extrude, Revolve, Mirror, Scale, Fillet, Chamfer, MakeFace, Loft, Sweep, Section, CrossSections, Offset (3D), Offset2D, Thickness, ProjectionOnSurface, RuledSurface, RefineShape, ReverseShape, MakeSolid, Defeaturing, Shapebuilder, SimpleCopy, TransformedCopy, ElementCopy, Compound, ExplodeCompound, CompoundFilter, CheckGeometry, ShapeInfo.
  - **Datums and attachment:** DatumPlane, DatumLine, DatumPoint, CoordinateSystem, EditAttachment.
  - **Link arrays (new in 26.3):** LinkArrayLinear, LinkArrayPolar, LinkArrayCircular, LinkArrayPath, LinkArrayPoint.
  - **Mesh:** ShapeFromMesh, PointsFromMesh; ImportCurveNet.
  - **Out of this wave:** Import, Export and FeatureImport go to wave 5 (Import). ColorPerFace goes to wave 5 (appearance). SectionCut is a view tool. The selection filters, BoxSelection, PickCurveNet and NewDoc are GUI helpers with nothing to script.
- **Document types created headless by the probe:** Box, Cylinder, Sphere, Cone, Torus, Ellipsoid, Prism, Wedge, Helix, Spiral, Plane, Circle, Ellipse, RegularPolygon, Vertex, Line; Cut, Fuse, Common, Section, MultiFuse, MultiCommon; Extrusion, Revolution, Mirroring, Scale, Fillet, Chamfer, Loft, Sweep, Offset, Offset2D, Thickness, RuledSurface, Face, ProjectOnSurface, Refine, Reverse, Compound, Compound2; DatumPlane, DatumLine, DatumPoint, LocalCoordinateSystem; LinkArray, LinkArrayLinear, LinkArrayCircular; CurveNet. **Listed by `supportedTypes()` but not probed:** Polygon, LinkArrayPolar, LinkArrayPath, LinkArrayPoint (their tasks probe them first).
- **No document type:** `Part::Tube` (it is the Python feature `BasicShapes.Shapes.makeTube`), `Part::Defeaturing` and `Part::Builder` (their results are plain `Part::Feature` shapes from `shape.defeaturing` and the `Part.make*` builders). `Part::Spline` and `Part::CustomFeature` have no own properties.
- **Python APIs:** `BOPTools.SplitFeatures.makeBooleanFragments/makeSlice/makeXOR`, `BOPTools.JoinFeatures.makeConnect/makeEmbed/makeCutout`, `BOPTools.ToleranceFeatures.makeToleranceSet`, `CompoundTools.Explode.explodeCompound`, `CompoundTools.CompoundFilter.makeCompoundFilter`. Shapes have `check`, `defeaturing`, `removeSplitter`, `makeOffsetShape`, `makeThickness`, `makeOffset2D`, `slice(s)`, `generalFuse`, `fix`, `fixTolerance` and `isValid`.
- **Key properties:** Fillet and Chamfer take `Base` and `Edges`; Extrusion takes `Base`, `Dir`/`DirLink`/`DirMode`, `LengthFwd`, `LengthRev`, `Symmetric`, `Solid`, `TaperAngle`(`Rev`), `FaceMakerClass`; Revolution takes `Source`, `Axis`/`AxisLink`, `Angle`, `Symmetric`, `Solid`; Loft takes `Sections`, `Solid`, `Ruled`, `Closed`, `MaxDegree`; Sweep takes `Sections`, `Spine`, `Solid`, `Frenet`, `Transition`; Offset and Offset2D take `Source`, `Value`, `Mode`, `Join`, `Fill`, `Intersection`, `SelfIntersection`; Thickness takes `Faces` and `Value`; ProjectOnSurface takes `SupportFace`, `Projection`, `Mode`, `Direction`, `Height`, `Offset`.
- **Repo template:** `tools/partdesign_primitives.py` (the `SHAPES` table, size and angle validation, `register` with `_with_example`) and `tools/partdesign_reference.py` (attacher modes and `_checked_attached`). The tests use `DocTestCase` in `tests/freecad/`. No `part.*` tool exists yet.

L3: 2026-12-18. Batch 1: T2, T3, T4 and T6 ran as four parallel workers on stub modules the parent wired in (`8f5fc91`). Focused runs: T2 10/10, T3 12/12, T4 16/16, T6 18/18. Each worker's 26.3 traps are in its commit message.
- **Search ties:** a `part.X` tool ties with its `partdesign.X` twin in `Registry.find`, and the tie breaks by id, so `part.` wins. Three older catalog tests asked for the first hit only (`primitive cylinder sphere`, `thickness shell hollow`, `fillet edges radius`). The parent added `partdesign` to those three queries and left the registry as it is: a real tie has no right winner, and both tools show up in a normal search. T4 avoided two more ties by saying "2D profile" instead of "sketch" in its docs.
- **Suites with all four:** FreeCAD 865 OK, host 647 OK.

L4: 2026-12-18. Batch 1 merged: #50 (`9823b90`), #51, #52, #53; main `5b8e94c`, CI green. Review assess: not due on any of them (under budget). Batch 2 (T5, T7, T8, T9, T10, T11) runs as six parallel workers on stub modules wired on `feat/wave3-batch2`.

L5: 2026-12-18. Batch 2 workers done. Focused runs: T5 15/15, T7 14/14, T8 19/19, T9 9/9, T10 10/10, T11 7/7. Each worker's 26.3 traps are in its commit message.
- **Container placement:** in 26.3, `obj.Shape` of an object inside a Body or App::Part is local to it, and an attachment to a body's Tip ignores the body placement. The T8 and T9 workers found it. T8 now builds every root result from the global shape. A follow-up fixes `part.primitive`, which attached to the Tip; it now uses T9's same-container rule, so a body is given as itself.
- **`test_registry` cap:** `find("", 100)` listed only the first 100 tool ids, and the registry now has more. The test asks for 1000. The bridge takes any limit, so this is test-only.
- **Suites with all of batch 2:** FreeCAD 941 OK, host 647 OK.

L6: 2026-12-18. Batch 2 merged: #54 to #60 (main `782454c`). #54 first failed CI on its own, because the `find("", 1000)` test fix was only in #55; it was added to #54 too, and every later PR was updated from main before its CI ran. #60 fixed `part.primitive` attachments to a moved body.

L7: 2026-12-18. T12. The GUI macro check (`tools/freecad-dev.py`: box minus cylinder, fillet, `part.check`, polar link array) found the fillet's source still visible. Every tool now hides or shows its inputs like its 26.3 Part GUI command, checked against FreeCAD's source (`d8b8feb`). After that, the check shows no Invalid object and only the array visible. `skills/part.md` covers all 35 `part.*` tools, and a test pins the Trigger list. PR #61 (`081d8bb`).

L8: 2026-12-18. A probe confirmed what the skill writer suspected: boolean, split, join, fillet, chamfer, offset, offset2d, thickness, link_array and a simple copy lose the placement of the Body or App::Part that holds their input. They now refuse an inner object and say to give the container itself or make a transformed copy first.
- **Suites:** FreeCAD 960 OK, host 647 OK.
- **Open, minor:**
  - link_array `path`, `points`, and axis or direction references inside a container are not probed or checked;
  - a Body nested in an App::Part has no test;
  - the chat try is the user's (S3).
