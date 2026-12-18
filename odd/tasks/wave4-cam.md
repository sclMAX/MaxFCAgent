# Wave 4: CAM, exhaustive

Wave 4 of `odd/tasks/workbench-coverage.md` covers every CAM workbench command of FreeCAD 26.3 with MaxFCAgent core tools (`cam.<feature>`). Branch `feat/wave4-cam` starts from `main` at `a45ade3`. Each slice of about 400 lines is its own commit and PR.

## Specs

S1. **Verbatim, the user (2026-12-18):** "sigamos". The user said it in reply to the wave 3 close, which ended: "Lo que sigue es tu prueba desde el chat de las waves 2 y 3; después viene la **wave 4 (CAM)**, que es la de alto riesgo porque el G-code termina en una máquina real."

S2. **Scope (`workbench-coverage.md`, wave 4 row and S3):** "Job (model, stock, setup sheet), tool library and controllers, operations (profile, pocket, face, adaptive, drilling, helix, engrave, V-carve, deburr, slot, thread milling, 3D surface, waterline), dressups (dogbone, tag, ramp, lead-in/out, boundary), simulation, post-processing to G-code". The scope is "Exhaustivo": every CAM command of 26.3 from the T1 inventory is covered before wave 5.

S3. **Conventions (`workbench-coverage.md`):**
- **Core tools:** they live under `freecad/maxfcagent/tools/`, with ids `cam.<feature>`.
- **Transactions:** every mutating call is one transaction, rolled back as a whole on error.
- **Results:** results are checked against the document, and refs are stable.
- **Each tool:** it has a `describe` entry, an example, and errors that tell the agent how to fix the call.
- **Checks:** test-first, then the host suite, the FreeCAD suite, and a GUI macro through `tools/freecad-dev.py`.
- **Skill:** the wave ends with `freecad/maxfcagent/skills/cam.md`, which has a frontmatter `Trigger:` and is listed in the skill index, plus a real try from the chat. The try is done by the user.

S4. **Safety (`workbench-coverage.md`, wave 4 risk column, verbatim):** "**High:** G-code runs on a real machine. The tools only write files and never send them to a machine; the skill warns to check them in the simulator. Post-processors are bundled."

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2, S4 | Read-only inventory of the CAM commands and their Python API in 26.3 (job, stock, tools and controllers, every operation, dressups, simulation, post-processors), plus anything in 26.3 that could send G-code to a machine. The result goes into the Log, and the later tasks are derived from it | (L2) |
| T2 | S2, S3, S4 | Worker, test-first, lands first: `tools/cam_common.py` (find a job; tool-bit assets; create an op, recompute it and reject a near-empty path, L2; faces of the job's model clone) and `tools/cam_job.py`: `cam.job_create` (models; stock box, cylinder or from-base; optional template), `cam.stock`, `cam.setup_sheet`, `cam.job_info`, `cam.workplane`. Asset and machine directories must never be created or written in the user's FreeCAD profile: the probe left an empty `CamAssets/Machines` there (L2), so the tool uses the bundled assets read-only and the tests point every CAM directory into a temp dir || PR #63 |
| T3 | S2, S3 | Worker, test-first, after T2: `tools/cam_tools.py`: `cam.toolbit` (bundled `.fctb` or shape id plus parameters), `cam.tool_controller` (create and edit: tool number, feeds, spindle), `cam.library_list` (bundled bits and library, read-only) || PR #65 |
| T4 | S2, S3 | Worker, test-first, after T2: `tools/cam_ops_2d.py`: profile, pocket (3D), pocket_shape, mill_face, mill_facing, adaptive, slot, helix. A slot that collides with the model is an error || PR #66 |
| T5 | S2, S3 | Worker, test-first, after T2: `tools/cam_ops_holes.py`: drilling, tapping, thread_milling, engrave, vcarve, deburr, probe. Each refuses a tool controller whose bit is the wrong type (26.3 silently makes a 2-command path, L2) || PR #69 |
| T6 | S2, S3 | Worker, test-first, after T2: `tools/cam_ops_3d.py`: surface, waterline, planar_surface, rotary_surface (refused without a rotary machine), plus custom, comment, stop, fixture, copy, simple_copy, op array, active toggle and start point || PR #67 |
| T7 | S2, S3 | Worker, test-first, after T2: `tools/cam_dressup.py`: all 12 dressups; the GUI-only ones are built by hand (L2). A dressup that leaves no path (Boundary2 gave 0) is an error. z-correct reads its probe file through a read-path check || PR #70 |
| T8 | S2, S3, S4 | Worker, test-first, after T2. **High risk (S4): independent verify and an escalated review.** `tools/cam_post.py`: `cam.post_list` and `cam.post`. Only the bundled post-processors directory, never the user Macro directory or `sys.path`. smoothie, `--ip-addr` and `remote_post` are refused, and `Machine` is never set. The sections returned by `export()` are written only through `_check_path`; free-form arguments are refused or allow-listed; SystemExit, fablin's dialog and dxf's stray `-` file are guarded. Plus `cam.export_template`. Nothing ever reaches a network, a serial port or an external program || PR #64 |
| T9 | S2, S3 | Worker, test-first, after T2: `tools/cam_check.py`: `cam.sanity` (squawks, optional HTML file, never opened in a browser), `cam.inspect` (an op's G-code, read-only), `cam.simulate` (the `PathSim` voxel engine; its result must be shown to be meaningful first, L2) || PR #68 |
| T10 | S3, S4 | `freecad/maxfcagent/skills/cam.md` (Trigger; every `cam.*` tool; the S4 warnings: files only, check every program in the simulator before running it on a machine), the skill index, and a GUI macro check through `tools/freecad-dev.py`. Then the user tries it from the chat || this PR |

## Log

L1: 2026-12-18. The user, verbatim: "sigamos".

L2: T1 inventory, 26.3. Evidence: `addCommand` calls in `Mod/CAM/**`, the lists in `InitGui.py:128-345`, `strings usr/lib/PathGui.so`, and four `tools/freecadcmd-locked` probes (a 50x50x10 box with a hole and a pocket, its Job, every op, every dressup and every bundled post). Paths below are under `usr/Mod/CAM/`.
- **Commands, by group** (GUI = only a dialog or panel; API = a Python call the probe ran headless):
  - **Job and setup:** `CAM_Job` (API `Path.Main.Job.Create(name, [models], templateFile)`, `Path/Main/Job.py:1309`; it adds a Model clone, a Stock, a SetupSheet and a default `TC: 5mm Endmill`), `CAM_ExportTemplate` (`JobCmd.py:149`, `job.Proxy.templateAttrs` to JSON; its module is GUI-side), `CAM_Workplane` (API `Path.Main.Workplane.createWorkplane`), `CAM_Fixture` (class `Path.Main.Gui.Fixture.Fixture`, built by hand: 1 command, "(inactive operation)" by default), `CAM_PropertyBag` (API `Path.Base.PropertyBag.Create`). SetupSheet: `Path.Base.SetupSheet.Create`; every op logs "SetupSheet has no support for <Op>" (INFO, harmless).
  - **Stock:** no command of its own (Job panel); API `Path.Main.Stock.CreateBox/CreateCylinder/CreateFromBase/CreateFromTemplate` (`Stock.py:428-559`), all three valid headless.
  - **Tool bits, library, controllers:** `CAM_ToolBitCreate`, `CAM_ToolBitLoad`, `CAM_ToolBitSave`, `CAM_ToolBitSaveAs` (`Path/Tool/toolbit/ui/cmd.py:154`), `CAM_ToolBitLibraryOpen`, `CAM_ToolBitDock` (`library/ui/cmd.py:92`), `CAM_ToolController` (`Path/Tool/Gui/Controller.py:510`). All GUI. API: `ToolBit.from_file(<.fctb>)` or `ToolBit.from_shape_id("v-bit.fcstd")`, then `.attach_to_doc(doc=)`, then `Path.Tool.Controller.Create(name, tool=, toolNumber=)` and `job.Proxy.addToolController(tc)`; feeds and speed are `HorizFeed`, `VertFeed`, `SpindleSpeed`. Bundled bits: 15 `.fctb` in `Tools/Bit` (endmills, drill, ball, bullnose, 4 V-bits, chamfer, thread cutter, 2 taps, probe, slitting saw); one library `Tools/Library/Default.fctl`; 15 shapes in `Tools/Shape`.
  - **2D ops:** `CAM_Profile`, `CAM_Pocket_Shape`, `CAM_MillFacing`, `CAM_Helix`, `CAM_Adaptive`, `CAM_Slot` (toolbar); `CAM_MillFace` and `CAM_Pocket3D` (registered, menu or 3D group). **Drilling:** `CAM_Drilling`, `CAM_ThreadMilling`, `CAM_Tapping` (registered, not in the toolbar lists). **Engrave:** `CAM_Engrave`, `CAM_Deburr`, `CAM_Vcarve`. **3D (only when the OCL preference is on and opencamlib imports, `InitGui.py:226`):** `CAM_Surface`, `CAM_Waterline`, `CAM_PlanarSurface`, `CAM_RotarySurface`. **Supplemental:** `CAM_Comment`, `CAM_Stop`, `CAM_Custom`, `CAM_Probe`. **Experimental (preference, `InitGui.py:221`):** `CAM_PathShape`, `CAM_Flute`, and the C++ `CAM_Area`, `CAM_Area_Workplane`, `CAM_Compound`, `CAM_Shape` (`PathGui.so`: `CmdPathArea`, `CmdPathAreaWorkplane`, `CmdPathCompound`, `CmdPathShape`).
  - **Path modification:** `CAM_OperationCopy`, `CAM_Copy` (class `Path.Op.Gui.Copy.ObjectPathCopy`), `CAM_SimpleCopy` (a Custom op filled with the selection's G-code, `SimpleCopy.py:85-99`), `CAM_Array` (class `Path.Op.Gui.Array.ObjectArray`), `CAM_OpActiveToggle` (the op's `Active`), `CAM_SetStartPoint` (`StartPoint`/`UseStartPoint` properties), `CAM_SelectLoop` (selection helper, nothing to script).
  - **Dressups (12):** `CAM_DressupArray`, `CAM_DressupAxisMap`, `CAM_DressupPathBoundary`, `CAM_DressupPathBoundary2`, `CAM_DressupDogbone`, `CAM_DressupDragKnife`, `CAM_DressupLeadInOut`, `CAM_DressupMirror`, `CAM_DressupPlungeMilling`, `CAM_DressupRampEntry`, `CAM_DressupTag`, `CAM_DressupZCorrect`.
  - **Simulation:** `CAM_SimulatorGL` (C++ `CAMSimulator`, GUI only) and `CAM_Simulator` (legacy, `Path/Main/Gui/Simulator.py`; its voxel engine `PathSimulator.PathSim` has `BeginSimulation`, `SetToolShape`, `ApplyCommand`, `GetResultMesh` and runs headless).
  - **Post and checks:** `CAM_Post`, `CAM_PostSelected` (`Path/Post/Command.py:416`), `CAM_Sanity` (HTML report) and `CAM_QuickValidate` (`SanityCmd.py:175`), `CAM_Inspect` (G-code dialog; `Path.Command.toGCode()` is the API), `CAM_Camotics` (only with an external `camotics` >= 1.2.2; not present).
  - **Not tools:** `CAM_MachineEditor`/`CAM_MachineImport` (GUI editor of user machine files), the group commands `CAM_PostTools`, `CAM_SimTools`, `CAM_EngraveTools`, `CAM_DrillingTools`, `CAM_DressupTools`, `CAM_3dTools`, and preference pages.
- **Modules present in 26.3:** `opencamlib` imports (`ocl` does not; the code tries both), `area` (libarea), `PathSimulator`, `CAMSimulator`, `FreeCADGui` and `pivy` import headless; `camotics` is missing.
- **Ops, headless** (`Path.Op.<X>.Create(name, parentJob=job)`, then `op.Base = [(job.Model.Group[0], ["FaceN"])]`, `op.ToolController = tc`, `doc.recompute()`). Commands after recompute: Profile 33, Pocket (3D) 19, PocketShape 18, MillFacing 90, Adaptive 871, Helix 18, Slot 10, Drilling 7 (G81), Engrave 21, Deburr 25, Custom 5 (from `Gcode`), Surface 144, Waterline 16, PlanarSurface 109. All end `Up-to-date` and `isValid()`.
  - **Silent near-empty paths (2 commands, object still valid and Up-to-date):** MillFace with no Base (59 with the top face); Tapping with a non-tap tool ("requires a Tap tool with Pitch"); ThreadMilling without a thread-mill tool; Vcarve without a V-bit; Probe without a probe tool; RotarySurface with no Job `Machine` ("no machine configured ... at least one rotary axis"). With the right bit: Tapping 8, ThreadMilling 31, Vcarve 13, Probe 5. Flute (experimental) gave 0. Slot logged "Slot operation collides with model" and still made 10. The tasks must reject these instead of returning an empty path.
  - **Asset trap:** headless, `ToolBit.from_file` fails on every shape ("Dependency for shape 'endmill.fcstd' not found") until `Path.Tool.camassets.cam_assets.setup()` runs (InitGui does it in the GUI). Bit paths are under `FreeCAD.getHomePath()`, not `getResourceDir()` (`usr/share/`). The default TC from `Job.Create` works without it.
- **Dressups, headless:** API `Create(base)` in `Path.Dressup.DogboneII`, `.Tags`, `.Boundary`, `.Array` works (33, 55, 4, 33 commands on a 33-command profile; Boundary's 4 not checked). The other eight live only in `Path/Dressup/Gui/*.py`: their `Create` (e.g. `LeadInOut.py:856`) fails headless on `obj.ViewObject` ("'NoneType' object has no attribute 'Object'"), and AxisMap, Dragknife and ZCorrect have no `Create`. Built by hand (`addObject("Path::FeaturePython")`, `ObjectDressup(obj, base)` or `ObjectDressup(obj)` plus `obj.Base`, `job.Proxy.addOperation(obj, base)`, `setup(obj)` when present) all recompute: LeadInOut 43, RampEntry 36, Mirror 33, AxisMap 129, PlungeMilling 1959, Dragknife 122, ZCorrect 33 (no probe file), Boundary2 0 (on a pocket, not investigated).
- **Supplemental, headless:** Comment (`()`), Stop (`M1`), Copy (33) built from their Gui-module classes; op Array gave 0 with defaults (not investigated).
- **Sanity, headless:** `Path.Main.Sanity.Sanity.CAMSanity.validate_job(job)` returns (all, critical) squawks (20 and 15 here: TCs without feed or spindle speed); `CAMSanity(job, file).get_output_report()` returns a 203 kB HTML string.
- **Post-processing:** `PostProcessorFactory.get_post_processor(job, name).export()` (`Path/Post/Processor.py:326`) returns `[(section, gcode)]` and writes nothing; `CAM_Post` writes them with `_write_file` (`Command.py:130`). 41 bundled posts in `Path/Post/scripts`. `job.PostProcessor` is an enumeration of the 27 legacy-type posts only; the 14 `POST_TYPE = "machine"` posts (centroid, dynapath, estlcam, fanuc, generic, generic_multi_axis_industrial, generic_sheet_cutting, haas, heidenhain, linuxcnc, mach3_mach4, marlin, opensbp, smoothie) still run through `export()` with no Job `Machine`; `export2()` fails without one ("'NoneType' object has no attribute 'postprocessor_properties'"), and no machine template is bundled (`Machine/machines` is absent).
  - **Ran to G-code:** KineticNCBeamicon2, centroid, dynapath_4060, dynapath, estlcam, fangling, fanuc, grbl, jtech, linuxcnc, mach3_mach4, marlin, rrf, uccnc, wedm (legacy); grbl, masso_g3, svg, test (classes); all 13 machine posts above except smoothie via `export()`. `nccad_legacy` gave 1 line.
  - **Failed:** fablin_legacy (`getMainWindow` on None: opens a dialog), heidenhain_legacy (`Path.Op.ProfileEdges` missing), opensbp_legacy and philips_legacy (`KeyError 'X'`), rml_legacy (`could not convert string to float`). **snapmaker_legacy raises `SystemExit(2)`** without `--machine` (`snapmaker_legacy_post.py:426`): it ended the third probe process (exit 2); the bridge already catches SystemExit (`bridge_core.py:47`). **dxf_post ignores the "-" filename and wrote a DXF file named `-` into the current directory** (`dxf_post.py:84`, `importDXF.export(objlist, filename)`).
- **Safety (S4): every path in 26.3 CAM that reaches beyond a file.**
  - **Network:** `smoothie_post.py:163-262` `remote_post` opens a TCP socket to `--ip-addr` port 115 and uploads the G-code; it runs when the machine config has `output.remote_post` (`Machine/models/machine.py:152`, mapped at `Processor.py:1111`) and `--ip-addr` is set. `Processor.py:3121` calls `self.remote_post(...)` after every export as STAGE 6; the base hook is a no-op (`:3288`), but any post can override it.
  - **Arbitrary code:** posts are loaded with `exec_module` from `Path.Preferences.searchPathsPost()`, which includes the user Macro directory first (`~/.local/share/FreeCAD/v26-3/Macro`), then `sys.path` (`Processor.py:331`). A `<name>_post.py` there runs inside FreeCAD. Legacy posts take free-form `PostProcessorArgs`, and some open their own files (`pyopen(filename, "w")` in fablin, rml, philips, opensbp).
  - **External processes:** `Camotics.py:79` `subprocess.Popen(["camotics", filename])`; `InitGui.py:229` and `GuiInit.py:98` run `camotics --version` at GUI start; `SanityCmd.py:118` `webbrowser.open_new_tab(report)`; `Machine/ui/editor/machine_editor.py:983` opens the machines add-on URL.
  - **None found:** no serial port (`pyserial`), LinuxCNC/Grbl sender, telnet or "send to machine" command in 26.3 CAM. `--ip-addr` is the only network option (smoothie).
  - **Side effects of the probes:** `MachineFactory.get_config_directory()` created an empty `~/.local/share/FreeCAD/v26-3/CamAssets/Machines`; tests must point the CAM asset and machine directories into a temp dir.
- **Repo template:** mutating tools register with `mutating=True` (`registry.py:53`) and run in `executor.run_transaction`; file outputs reuse `tools/techdraw_export.py:21` `_check_path` (absolute, extension, existing directory, `overwrite`). No `cam.*` tool and no `skills/cam.md` exist yet.
- **Proposed tasks** (each module plus its tests in `tests/freecad/`, about 400 authored lines; T3 to T8 touch disjoint modules once T2 has landed `cam_common.py`):
  - **T2:** `tools/cam_job.py` plus `tools/cam_common.py` (find the job, `cam_assets.setup()`, op create, recompute, reject an empty path, faces of the job's model clone): `cam.job_create` (models, stock box, cylinder or from-base, optional template), `cam.stock`, `cam.setup_sheet`, `cam.job_info`, `cam.workplane`.
  - **T3:** `tools/cam_tools.py`: `cam.toolbit` (bundled `.fctb` or shape id plus parameters), `cam.tool_controller` (create and edit: tool number, feeds, spindle), `cam.library_list` (bundled bits and library, read-only).
  - **T4:** `tools/cam_ops_2d.py`: profile, pocket (3D), pocket_shape, mill_face, mill_facing, adaptive, slot, helix.
  - **T5:** `tools/cam_ops_holes.py`: drilling, tapping, thread_milling, engrave, vcarve, deburr, probe; each checks the tool type it needs.
  - **T6:** `tools/cam_ops_3d.py`: surface, waterline, planar_surface, rotary_surface (refuses without a rotary machine), plus custom, comment, stop, fixture, copy, simple_copy, op array, active toggle, start point.
  - **T7:** `tools/cam_dressup.py`: dogbone, tag, boundary, boundary2, array, mirror, lead-in/out, ramp, plunge milling, axis map, drag knife, z-correct (z-correct takes a probe file through a read-path check); the Gui-only ones built by hand.
  - **T8:** `tools/cam_post.py`: `cam.post_list` and `cam.post` (bundled scripts directory only, never the Macro dir; refuse smoothie, `--ip-addr` and `remote_post`; never set `Machine`; write the returned sections to `_check_path` files; guard SystemExit, fablin's dialog and dxf's stray `-` file), `cam.export_template`.
  - **T9:** `tools/cam_check.py`: `cam.sanity` (squawks, optional HTML file), `cam.inspect` (G-code text of one op, read-only), `cam.simulate` (`PathSim` voxel run; its mesh result is unverified: 4 and 8 facets on the probe).
  - **T10:** `skills/cam.md` (Trigger, every `cam.*` tool, the file-only and simulator warnings of S4), the skill index, and the GUI macro check through `tools/freecad-dev.py` (CAM_SimulatorGL is GUI only).

L3: 2026-12-18. The parent derived T2-T10 from the L2 proposal and cleaned up the probe's side effects: the DXF file named `-` in the repo root, the empty `~/.local/share/FreeCAD/v26-3/CamAssets/Machines` it created today (its `Tools` sibling dates from October and was left alone), and the scratch directory. T2 lands first because every later task uses `cam_common.py`. T8 is high risk (S4).

L4: 2026-12-18. T2 merged (#63, `62346a6`). T3-T9 ran as seven parallel workers on stub modules wired on `feat/wave4-batch` (`772cf19`). Focused runs: T3 11, T4 11, T5 16, T6 11, T7 4 (12 tools in subtests), T8 13, T9 11; each worker's 26.3 traps are in its commit message.
- **T8 independent verify (high risk):** S2 pass, S3 fail, S4 pass.
  - **Blocker B1:** repeated or contradictory post args were accepted, and 26.3 silently kept the last one: `--metric --inches` wrote G20.
  - **Advisories:**
    - A1: a dangling symlink at the output path was written through to its target;
    - A3: split output needed the base path to be absent, and kept stale files from an earlier run;
    - A4: a Touched op posted its old path, and a failed split write left partial output;
    - A2: a post that edits existing objects or writes by absolute path goes undetected; only fake posts do this, so it is left open.
  - B1, A1, A3 and A4 are fixed test-first.
- **Code outside the bundled set was being loaded (S4).** Found by the verifier and the follow-ups:
  - 26.3's `Job.Create` runs every `*_post.py` in the user post and Macro dirs to classify them.
  - It builds its default "TC: 5mm Endmill" from the user's `CamAssets/Tools/Shape/endmill.fcstd` before the bundled one.
  - Bundled bits and shape ids resolve their shapes the same way.
  - All are now bundled-only: `cam_common.bundled_posts_only()` and `bundled_shapes_only()` around `Job.Create`, `bundled_toolbit()` for every bit, and `cam.post` runs inside `bundled_posts_only()`. Tests plant files that write a marker, or same-named shapes, and watch which files are opened.
- **Through-the-part cuts (S4):**
  - `cam.vcarve` kept 26.3's default final depth, the stock bottom, and carved through the part. `final_depth` is now required.
  - `cam.vcarve`, `cam.engrave` and `cam.deburr` refuse a depth below the part's bottom under the geometry.
- **Open, minor:**
  - opening a saved document with a Job runs user posts and resolves user shapes; that is 26.3's own restore, outside the tools;
  - `cam.simulate` does not detect gouges;
  - Array Points and Custom from a file are not covered;
  - view providers when the GUI is up are to be checked in T10.
- **Suites with the whole batch:** FreeCAD 1071 OK, host 647 OK.

L5: 2026-12-18. Batch merged in order with `gh pr update-branch` before each CI: #64 (bundled-only loading and `cam.post`), then #65, #66, #67, #68, #69 and #70; main `d15ffc5`.
- **#64's escalated native review** (risk, resilience and reliability lenses, plus a refuter):
  - It found 2 CRITICAL issues, the same defect: a write that failed after the target was opened (a full disk) left a truncated G-code program, and with overwrite it truncated the previous one.
  - The correction (`9d72dea`) writes every output in full to a synced temp file first, then links or replaces it into place. The targeted validator approved it, and the authority was burned.
  - The advisories were fixed before merge (`8d25dd0`).

L6: 2026-12-18. T10.
- **GUI macro check** (`tools/freecad-dev.py`: box, job, bundled 5 mm endmill, tool controller, profile, lead-in/out, sanity, simulate, post to grbl):
  - no modal dialog;
  - no Invalid object;
  - every Path object has its view provider;
  - the post wrote only `job.nc`;
  - `CamAssets` still holds only `Tools`.

  It found the dressed base still visible; every 26.3 dressup command hides it, so the tools now do too (`2a24ed4`, test-first).
- **Skill:** `skills/cam.md` puts the S4 safety rules first, then the workflow, the 54 `cam.*` tools by job with their errors, and two worked batches. The tests run those batches. A test pins the Trigger list.
- **Suites:** FreeCAD 1078 OK, host 647 OK.
- **Open, minor:**
  - `cam.simulate` does not detect gouges;
  - op Array Points and Custom from a file are not covered;
  - opening a saved document with a Job runs 26.3's own post classification and shape lookup;
  - the chat try is the user's (S3).
