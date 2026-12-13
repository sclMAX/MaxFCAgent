# Phase 2: MaxProFrame pilot adapter

This phase is built on branch `feat/phase2-maxproframe`, which starts from `main` at `686cf04`, after the merges of Phase 0 and Phase 1. The goal is to prove the workbench adapter contract (ADR 0001, AGENT_API v1) on a real workbench: an external agent builds a welded frame with mitered corners and its BOM through MaxProFrame's `agent_tools.py`.

## Specs

S1. **Scope and exit criterion.**
- Phase 2 as agreed: "2 MaxProFrame pilot".
- It is done when Claude Code, through MCP, builds a welded rectangular frame with four 45° mitered corners and its BOM/cut list on FreeCAD 26.3. The strict checker must pass and the user must accept it visually.
- The user started the phase by choosing "Arrancar la Fase 2 completa": the core tools, the integration test, the frame checker and 1-3 Claude Code eval runs.

S2. **Constraints carried over:**
- agnostic, with no pip dependencies;
- FreeCAD 26.3+;
- LGPL-3.0-only;
- SolidCraft as inspiration only;
- the shared FreeCAD lock and the tmpfs rule (Engram #9081): every FreeCAD launch goes through `tools/freecadcmd-locked`, and FreeCAD is never left running.

MaxProFrame code is never copied into this repo. It is used only as an installed workbench.

S3. **Pilot adapter source.**
- MaxProFrame branch `feat/headless-factories` ships the adapter:
  - `d4c1a4d` (agent_tools.py);
  - `c2cce40` (T4b).
- It is local and not pushed.
- On this machine it is installed for FreeCAD 26.3 through the symlink `~/.local/share/FreeCAD/v26-3/Mod/FrameForge -> MaxProFrame`.
- Its tools are `maxproframe.{find_profiles, make_profile, end_miter, notch, extend_cut, make_bom}`.
- It has a module-level `describe` hook, which the core `describe` dispatches to.
- Its skill `agent/skill.md` includes a worked example in two JSON `batch` blocks: a 600x400 rectangle of 40x40x3 square tube, four 45° miters, then the BOM and the cut list.
- MaxProFrame declares `freecadmin` 1.1.4 and tests on 1.1.4. Its behaviour on 26.3 is unproven: that is the first gate (S4).

S4. **Integration test on 26.3 (the gate).**
- A FreeCAD-suite test runs the skill's worked example through the real registry and adapters, on a new document, as the agent would.
- It asserts the following:
  1. `adapters.list` includes `maxproframe` and nothing is skipped.
  2. There are four End Miter pieces.
  3. `describe` of each piece has `"describer": "maxproframe"`, one miter of 45.0° at end A and at end B, and an empty `unresolved_treatments`.
  4. The lengths are 640/440/640/440 (±0.01 mm).
  5. `make_bom` returns `bom_rows` and `cut_list_rows` whose lengths match describe's.
  6. The whole second block is one undo step: one undo removes every profile and miter, and the sketch stays.
- The test skips, with a clear reason, only when `freecad.maxproframe.agent_tools` cannot be imported. This is the case in CI, because MaxProFrame is not public at that commit.
- The CI skip gate must keep failing on any other skip, and must not fail on this one.
- Any 26.3 incompatibility found here is reported to the MaxProFrame session with a reproducer; it is not patched here.

S5. **Sketch outside a PartDesign Body.**
- `sketch.create` gains a document-level mode for frame paths and other non-solid uses. It is chosen explicitly with `"standalone": true`.
- The sketch is created at document level. It is attached by placement to the origin plane `XY`/`XZ`/`YZ`, with the same orientation conventions as the body planes; note that the normal of an XZ sketch is -Y.
- An optional `offset` (mm, along the normal) is accepted.
- Geometry, constraints and their verification work as in a body sketch, including DOF and solver status.
- Invalid mixes are `invalid_params` naming the conflict:
  - `standalone` with `body`;
  - `standalone` with `face`;
  - `standalone` without `plane`.
- A body sketch keeps working unchanged.
- `skills/partdesign.md` documents the mode in one short paragraph.

S6. **Frame checker and eval prompt.**
- The eval checker learns a frame spec. For FreeCAD 26.3 with MaxProFrame installed, it loads the saved `.FCStd` and checks:
  - the count of MaxProFrame pieces;
  - each piece's end treatments and angles, via MaxProFrame's describe hook;
  - each piece's lengths against the expected multiset (±0.05 mm);
  - that a BOM and a cut-list spreadsheet exist, with rows whose lengths match the pieces.
- Every failure is a specific message, as the P1-P3 checks are.
- A new eval prompt, P4, describes the frame in plain language, without tool names:
  - path 600x400 mm;
  - 40x40x3 square tube;
  - mitered corners;
  - BOM and cut list.
- `run_eval.py` runs P4 like the other parts.
- The checker has tests: a good frame passes, and a frame with a butt corner or a wrong length fails with the expected message.

S7. **Eval runs.**
- The user authorized 1-3 Claude Code runs of P4 at the Phase 0 cost, about USD 0.5 each.
- Results are recorded in `docs/phase0-eval.md` (or a new `docs/phase2-eval.md`): pass/fail, error count and tool-call count.
- The user then checks the part visually.

S8. **Viewing workbench parts.** `tools/freecad-dev.py` gains a repeatable `--mod PATH` option. Each PATH must be an existing directory; it is symlinked into the isolated profile's Mod dir under its basename. The option:
- refuses a name clash with a different target, the same way the MaxFCAgent link already does;
- leaves existing links alone;
- needs no change to the lock or profile behaviour.

This lets the user open eval parts made with a workbench (for example MaxProFrame) with that workbench loaded. Tests are in `tests/host/test_lock_path.py`, next to the existing launcher tests.

S9. **The e2e test tolerates lock contention.**
- Today `tests/host/test_e2e_headless.py` (`test_pad_a_sketch_over_mcp` and its siblings) fails with "did not write the bridge file within 90 s" whenever another session holds the shared FreeCAD lock. This happens often while MaxProFrame runs its suites.
- The startup wait must not count time spent queued on the lock. Bounded by the launcher's own lock timeout, the test waits for as long as the child is alive and still waiting for the lock. The 90 s budget starts only once FreeCAD has actually started.
- A child that dies, or a FreeCAD that starts but never writes the bridge file, still fails fast, with a clear message.
- No production behaviour changes unless needed. If the MCP server's `--headless` start-up timeout has the same flaw, fix it the same way and test it.

S10. **Polish from the review advisories (L9, L10).**
- The headless start-up wait has a server-side ceiling. Total time in the "waiting" state is capped at the launcher's lock wait (1800 s) plus HEADLESS_START_TIMEOUT. It does not hang if the state file never turns "locked".
- The wrapper writes "locked" with `&&`, so a failed write stops the launch, and it unsets MAXFCAGENT_LOCK_STATE_FILE before exec'ing FreeCAD.
- The state is read after `poll()` reports an exit.
- `lock_state_file=None` is safe.
- The timing tests have wider margins.
- freecad-dev `--mod`: links are named by the given path's basename, falling back to the resolved name for `.` or `/`. A clash between two --mod args has its own message naming both. The alias test no longer depends on the checkout's directory name.
- check_part: a cut-list row with a Length but an empty Quantity is reported. Problems and lengths use distinct names in _frame_checks.

## Tasks

| Task | Specs | Edit surfaces | Order |
|---|---|---|---|
| T1 | S4 | `tests/freecad/test_maxproframe_pilot.py` (new); the CI skip gate in `.github/workflows/ci.yml` or `tests/freecad/run_tests.py`, only if needed | Starts now |
| T2 | S5 | `freecad/maxfcagent/tools/sketch.py`, `tests/freecad/test_tools.py` (or a new `tests/freecad/test_sketch_standalone.py`), `freecad/maxfcagent/skills/partdesign.md` | Starts now, in parallel with T1 |
| T3 | S6 | `tools/check_part.py`, `tools/run_eval.py`, `tools/eval_prompts.json`, `tests/freecad/test_check_part.py`, `tests/host/test_run_eval.py` | After T1, because the gate shows what 26.3 needs |
| T4 | S7 | `docs/` | Parent, after T1-T3 |
| T6 | S9 | `tests/host/test_e2e_headless.py`, and `mcp/maxfcagent_mcp.py` + `tests/host/test_mcp_server.py` only if the server has the same flaw | Any time |
| T7 | S10 | `mcp/maxfcagent_mcp.py`, `tools/freecadcmd-locked`, `tools/freecad-dev.py`, `tools/check_part.py` and their tests | After T6 |
| T5 | S8 | `tools/freecad-dev.py`, `tests/host/test_lock_path.py` | After T4, from the user's visual check |

## Log

L1: The user chose "Arrancar la Fase 2 completa" once MaxProFrame landed `agent_tools.py` (`d4c1a4d`). Branch `feat/phase2-maxproframe` was created from `main` `686cf04`.

L2: T1 landed as e1a908c. MaxProFrame's worked example passes on 26.3 through the real registry, with no change needed in MaxProFrame or in our core:
- 4 End Miters, each with a 45° miter at A and at B;
- lengths 640/440/640/440;
- the BOM and cut list match describe;
- the frame is undone in one step.
freecadcmd 26.3 already puts user Mods' `freecad` dirs on `freecad.__path__`. The test skips only on ModuleNotFoundError of the package. Worker suites: FreeCAD 146 OK (skip=0 installed; skip=1 with an empty FREECAD_USER_HOME, so CI stays green), host 124 OK. Note: BOM cells use the locale decimal comma (`45,0`).

L3: T2 landed as 91f504e (developed in worktree .worktrees/phase2-t2, applied as a patch, worktree removed). sketch.create gained `standalone: true`: a document-level sketch whose Placement uses the 26.3 body-plane rotations (XY identity, XZ 90° about X, YZ 120° about (1,1,1)), with an optional offset and `body: null`. RED: 17 errors (unknown field). GREEN: FreeCAD 156 OK, host 124 OK (worker). Review assess: not due (medium, under budget). Slice boundary: the ~400-line slice was passed at 91f504e (409 lines in 3 commits since main); T3 starts a new slice.

L4: T3 landed as 241287a: the P4 frame checker (pieces found through MaxProFrame describe, sheets found by layout), the P4 prompt and run_eval PARTS. Worker RED: host 3 failures and FreeCAD 4F+4E. GREEN: FreeCAD 161 OK, host 127 OK. Slice review (base d1a7c58) approved; the whole-branch review against main (about 650 lines, fits the budget now) was also approved. Both reviews left non-blocking advisories on the checker: unguarded describe, a None angle, a zero or empty quantity counted as 1, a sheet-detection heuristic, and P4 logic untested in CI. They are being fixed in T3b before any eval run.
Parent re-ran the suites on 241287a: FreeCAD ran=161 OK, skipped=0. The first host run had 1 failure under heavy lock contention (the MaxProFrame session was running long suites), but the summary did not capture the test's name. The rerun passed, 127 OK, in 1034 s. This is the known intermittent e2e lock-wait timeout risk.

L5: T3b landed as 206e45c and hardens the P4 checker:
- Describe problems (it raises, returns junk, or has no ends or angle) become a `describe` check; any unexpected error becomes a `frame` check.
- Quantities and lengths are validated per row.
- BOM and cut-list sheets are matched by their Length and Quantity title cells (English or translated, from MaxProFrame create_bom.py 272-285 and 415-422).
- Shared fixtures moved to tests/freecad/_frame_support.py.
- FrameHelpersTest and FrameWithFakeDescribeTest run without MaxProFrame, so CI covers the P4 logic.

Accepted the new `describe` check in the P4 verdict. Worker RED: 4F+18E. GREEN: FreeCAD ran=183 OK. Host 127: the one failure is now identified as test_e2e_headless.test_pad_a_sketch_over_mcp, whose bridge file did not appear within 90 s while it waited for the shared lock; it passed on rerun. Review assess: not due.
Follow-up: make the e2e bridge wait tolerate lock contention.

L6: T4 eval: P4 passed 3/3 (runs P4-20261213-094437, -105605 and -105644). Each run made 12 tool calls with 1 harmless error: bad_reference from inspect_document before document.create. Wall time was 31-62 s and each run cost about USD 0.57. Every run used the T2 standalone sketch and batched the four miters. Two earlier attempts hit the Claude 5-hour quota before reaching the model and were moved to .eval/invalid/. The report is docs/phase2-eval.md. The exit criterion is met by the checker; the user's visual acceptance is pending.

L7: The user's visual check of P4-20261213-105644: "El bastidor lo armó pero no con MaxProFrame". The tree is flat, the icons are generic and the base profiles are still visible under the miters. Diagnosis:
- The file does hold MaxProFrame objects (Profile and TrimmedProfile proxies), but it was opened through tools/freecad-dev.py, whose isolated profile only links MaxFCAgent. That is fixed by T5 (S8).
- MaxProFrame objects made headless have no view providers. The factories attach them only when GuiUp, and onDocumentRestored does not attach them. Base profiles also keep Visibility=true, because hiding them is done by the GUI view provider. Opened in a GUI, a headless-made frame therefore looks generic and overlapped. This was reported to the MaxProFrame session.

L8: T5 landed as 3d1729e. freecad-dev.py has a repeatable --mod PATH: every path is validated before any write, links are named by the basename of the resolved path, and the clash rules are shared with the MaxFCAgent link in check_link. Worker RED: 6 failures (unrecognized --mod). GREEN: host 134 OK, twice. The parent re-ran test_lock_path: 18 OK. Review approved (risk and reliability). Non-blocking advisories:
- R3-001: the MaxFCAgent-alias test assumes the checkout dir is named MaxFCAgent. It fails in a worktree; CI is fine.
- R3-002: link names come from the resolved target, not the given basename.
- R3-003: a path that resolves to `/` gives an empty name.
- R3-004: the clash message does not name both sources.
MaxProFrame is fixing the view-provider part as its T7 (attach VPs on GUI restore, apply App-level Visibility headless). After its SHA: re-run P4, then the user's visual check with `--mod ../MaxProFrame`.

L9: Review of 241287a..8372381 (T3b, eval report, T5, tracker) was approved. Advisories to batch into a polish task after T6:
- freecad-dev: name links by the given path's basename, falling back to the resolved name for `.` or `/`, so the docs say true (R2-001, R3-003). Give the clash between two --mod args its own message (R2-002). Fix the misleading comment and the worktree dependence in the alias test (R2-003, R3-004).
- check_part: a cut-list row with a Length but an empty Quantity is skipped silently (R3-001). Use distinct names for problems and lengths in _frame_checks (R2-004).
- Translated-title detection depends on the checker's language. Accepted: eval runs share the profile (R3-002).

L10: T6 landed as 6a15238. freecadcmd-locked writes waiting/locked to $MAXFCAGENT_LOCK_STATE_FILE only when that variable is set, so the argv is unchanged otherwise. The server pauses its 90 s start-up deadline while the state is "waiting". The e2e FIRST_CALL_TIMEOUT is 1800+120. Worker RED: 3F+1E. GREEN: 25 OK twice; host 138 OK; real e2e OK in 1.1 s, with the lock free. Review (risk, resilience, reliability) approved. Advisories: no server-side ceiling if the state stays "waiting" (R3-002, R4-001); `;` instead of `&&` before exec (R4-001); the variable leaks into FreeCAD (R3-005); state read before poll (R3-003); None guard (R3-001); tight timing margins (R3-004). All of them go to T7 (S10), together with the L9 advisories.

L11: T7 (S10) landed as 41f8527. It adds:
- the server ceiling LOCK_WAIT_TIMEOUT 1800 + 90;
- the state read after poll, and a None guard on lock_state_file;
- in the wrapper, `&& unset ... && exec`;
- --mod links named by the given basename, plus the clash messages;
- a cut-list sentinel on columns E:H, so an empty Quantity is reported;
- clearer names in _frame_checks.

Worker RED per item. GREEN: FreeCAD 184 OK, host 147 OK, e2e OK. Review (resilience, reliability) approved. Remaining advisories, accepted for a dev tool and a rare failure path:
- the same directory linked twice under two names (alias plus real name) is not detected (R3-001, R4-001); the dev profile only holds the MaxFCAgent link today;
- a failed "locked" write is reported as an exit "while waiting" (R3-002);
- the "waiting" write is unchecked (R3-003);
- LOCK_WAIT_TIMEOUT is kept equal to the wrapper's 1800 only by a comment (R3-004).

L12: The user opened P4-20261213-105644 with `freecad-dev.py --mod ../MaxProFrame` and accepted it: "El marco esta ok". The S1 exit criterion is met: the strict checker passed 3/3 and the user accepted the part visually. MaxProFrame's view-provider fix for headless-made files (its T7) remains its own follow-up.
