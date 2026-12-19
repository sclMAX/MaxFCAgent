# Small follow-ups 2

These close three small items still open from waves 1 and 4 and from the previous follow-ups. The work is on branch `feat/small-followups-2`, with one PR per slice.

## Specs

- **S1 — three missing `sketch.create` shapes.** Wave 1 (`odd/tasks/wave1-partdesign-sketcher.md`) says: "**Not covered:** Rectangle3Points_Center, Ellipse_3points, and arc segments in a polyline."
  - `sketch.create` makes each of them the way the 26.3 GUI command does, ported from its handler, and keeps the GUI's helper constraints.
  - Each new shape is pinned by tests that check its geometry and constraints.
  - Bad input is refused with `invalid_params`, and the document stays unchanged.
  - The sketcher skill documents the new shapes.
- **S2 — R3-004.** The T3 native review said: "The coincident-vertex check is a pairwise scan, giving n*(n-1)/2 Python Vector comparisons. With the default every-vertex source, a points object with a few thousand vertices makes op_array noticeably slow before anything is created."
  - `cam.op_array` with type Points finds coincident vertices in linear time.
  - The refusals stay exactly the same, with the same messages and the same 26.3 equality.
- **S3 — CAM A2.** Wave 4 (`odd/tasks/wave4-cam.md` L-review) says: "A2: a post that edits existing objects or writes by absolute path goes undetected; only fake posts do this, so it is left open."
  - While `cam.post` runs a post, the post may not change the document, and it may not write any file other than the requested output (the post's own temporary files excepted, if 26.3 needs them).
  - A violation is refused with `execution_error` naming what happened. The document is left as it was, and no partial output stays on disk.
  - Bundled posts that behave keep working unchanged.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1 | Worker (background), test-first. `tools/sketch.py`, `tests/freecad/test_sketch*.py`, `skills/sketcher.md`. | PR #77, `85a075e` |
| T2 | S2 | Inline, test-first. `tools/cam_ops_3d.py`, `tests/freecad/test_cam_ops_3d.py`. | `6e99ab1` |
| T3 | S3 | Worker (background), test-first. `tools/cam_post.py`, `tools/cam_common.py`, `tests/freecad/test_cam_post*.py`, `skills/cam.md`. Risk: item 2, so it gets a verify and an escalated review. | `5b63408`, `f415075` |

## Log

L1: 2026-12-19. The user asked "como seguimos?", chose "Pendientes chicos", then selected all three: "A. sketch.create: 3 formas que faltan", "B. R3-004: coincidencias sin O(n²)" and "C. CAM A2: posts que editan/escriben fuera".

L2: 2026-12-19. T1 shipped on its own (PR #77, about 455 lines) to keep this slice small. It has three deliberate departures from the GUI: a rim point outside the axis span is refused, there is no backward arc, and a first arc takes +X as its reference. The polyline fillet toggle was not ported.

L3: 2026-12-19. T2 was profiled first. In 26.3, `getElement` costs O(n) per call and the pairwise scan was O(n²): 16000 vertices took 19.6 s. Both are fixed now. The cell size of 1e-12 is far above the tolerance of 26.3's `Vector ==`, which is about 2e-16.

L4: 2026-12-19. T3. The escalated review `review-ce2ca52a10e6c223` approved it with 6 advisories, and the independent verify PASSED with advisories A1-A5. The fix commit applied all of them:
- the refusal claims a rollback only when the abort can undo every recorded change;
- dynamic properties, the property editor, extensions and saves are detected;
- sqlite3 and ctypes are blocked;
- one audit hook survives module reloads;
- every allowed post is pinned by a test.

Documented limits: writes made in C++, `os.mkfifo` and `os.mknod`, `_posixsubprocess.fork_exec`, `obj.touch()`, and in-process tampering. It is a guard against misbehaving posts, not a sandbox.
