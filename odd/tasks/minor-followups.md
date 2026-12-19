# Minor follow-ups from waves 3 and 4

Closes the four minor items that waves 3 (Part) and 4 (CAM) left open (`odd/tasks/wave3-part.md` L8, `odd/tasks/wave4-cam.md` L5/L6).
Branch `feat/minor-followups`; one PR per slice, as in the waves.

## Specs

- **S1 — link_array references inside a container.** Wave 3 L8 left open: "link_array `path`, `points`, and axis or direction references inside a container are not probed or checked". `part.link_array` refuses `points`, and the object form of `direction`, `direction2`, `axis` and `binormal`, when the referenced object is inside a Body or App::Part. It uses the same message the `source` check gives (`outside_containers`, `freecad/maxfcagent/tools/part_compound.py:22`): "%r is inside %r, whose placement would be lost; give %r itself, or %s". `path` and `tangent_axis` inside a container keep working, because 26.3 reads them in global coordinates (L2). String axes ("X", "Y", "Z") are unaffected. A refused call leaves the document unchanged. The schema descriptions and the doc say which references may sit inside a container.
- **S2 — gouge detection in `cam.simulate`.** Wave 4 L6 left open: "`cam.simulate` does not detect gouges". After each simulated operation, `cam.simulate` reports where the simulated stock surface lies below the Job's model surface by more than a tolerance derived from the simulation resolution: a `gouges` entry per gouging operation (operation name and label, number of gouged samples, maximum depth, one sample location) and a warning naming the operation. A correct operation that cuts exactly to the model wall reports no gouge; an operation that cuts into the model reports one. Operations that do not gouge add nothing. The existing payload fields keep their meaning.
- **S3 — op Array Points and Custom from a file.** Wave 4 L6 left open: "op Array Points and Custom from a file are not covered".
  - `cam.op_array` accepts `Type` "Points" (26.3 `Op/Gui/Array.py`): a points source (object, optional vertex subs; vertices give one repeat each), an optional origin, and `Automatic`/`Manual` sorting. A Points array with no source is refused with `invalid_params`.
  - `cam.custom` accepts G-code from a file as an alternative to inline `gcode` (exactly one of the two). The file follows the same path rules as the probe file (`cam_dressup.py:_probe_file`): absolute, an allowed extension, existing. Every line must parse, as inline G-code does today; a refused call leaves the document unchanged.
- **S4 — restore of a saved Job.** Wave 4 L6 left open: "opening a saved document with a Job runs 26.3's own post classification and shape lookup". This stays FreeCAD's behavior; `skills/cam.md` Pitfalls says so and names what the tools do instead (`bundled_posts_only`, `bundled_shapes_only` only wrap the tool calls).

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1 | Inline, test-first. `part_arrays.py`, `test_part_arrays.py`, `skills/part.md` if it describes the refs | PR #72, `71b18b6` |
| T2 | S2 | Worker (background), test-first. `cam_check.py`, `test_cam_check.py`. Risk: item 6 checked by the new tests | PR #73, `bd2308c` |
| T3 | S3 | Worker (background), test-first. `cam_ops_3d.py`, `test_cam_ops_3d.py`. Risk: item 2 (reads a user file) → verify + escalated review | `2d76da6`, `d0eca26`, `a51d4a9` |
| T4 | S2, S3, S4 | Inline. `skills/cam.md`: the Pitfalls note, plus the docs for T2 and T3 once they land | `0b0c11c` (#72), T2 docs in #73, T3 docs with T3 |

## Log

L1: 2026-12-19. User: "Veamos \"Pendientes menores:\"". The user then picked all four: "1. link_array en contenedor", "3. Array Points + Custom archivo", "2. Gouges en cam.simulate", "4. Restore de Job: documentar".

L2: 2026-12-19. Probes `/tmp/mfu/probe.py` and `probe2.py` put each reference inside an App::Part placed at (5, 7, 50) and rotated 90° about X, then compared it against the same reference transformed to the root.
- `path` and `tangent_axis`: same copies, so 26.3 honors the container.
- `points` with RelativeToFirst (start "on_points"): copies at z = 5 instead of 55, so the container placement is lost.
- Polar `axis`, linear `direction` and `direction2`, circular `axis` and `binormal`: different copies, so the container placement is lost.

S1 narrowed to the lossy references.

L3: 2026-12-19. T2 is done (PR #73). Gouge rule: a cell the op lowered by more than `resolution + 5*resolution/side` below the lowest model top over its 3x3 neighbourhood counts as gouged, so a cut that stops at a wall is not flagged. The test fixture's op "Ring" turned out to be a real gouge: an outside profile of the hole that cuts into the block. Two existing simulate assertions now expect it.

L4: 2026-12-19. Harness incident: the test FreeCAD profile (`.freecad-test/26.3-profile`) imports `freecad.maxfcagent` from the main working tree at startup, so a suite run from a worktree tests the main tree's code. Engram #9121 has the workaround (`/tmp/mfu/wt_suite.py`).

L5: 2026-12-19. T3. The escalated native review of `2d76da6` approved it with 9 advisories. The independent verify FAILED: 26.3 silently drops Points that coincide with the origin. `d0eca26` fixed that blocker and the advisories:
- refuses vertices on the origin and duplicate vertices;
- file errors carry no file content;
- symlink targets must have an allowed extension;
- a 16 MiB cap;
- blank lines are refused, because 26.3 turns them into empty commands.

`reverse` stays allowed on Points, because 26.3 honors it. The re-verify PASSED. The second escalated review approved with 6 advisories, and the small ones are applied before the PR. R3-004 (pairwise coincidence scan) is left as is: points sources with thousands of vertices are not realistic for a CAM array.
