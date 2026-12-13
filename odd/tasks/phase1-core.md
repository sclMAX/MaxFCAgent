# Phase 1: core hardening, AGENT_API v1 and headless CI

Phase 1 turns the Phase 0 spike into a solid core, built on branch `feat/phase1-core` (from `feat/phase0-spike`).
It fixes everything the evaluation and the five slice reviews found, adds the shared-editing context and the workbench adapter contract, and runs the suites in CI.

## Specs

S1. Scope and exit criterion. Phase 1 as agreed with the user: "Ejecutor, transacciones, revisión, registro de cambios, selección, contrato v1 y tests sin interfaz en CI". It is done when "Los tests pasan sin interfaz y el undo por turno funciona". Started by the user: "primero push y luego seguimos con la fase 1".

S2. Constraints carried over from Phase 0 (odd/tasks/phase0-spike.md):
- S3: agnostic, no pip dependencies.
- S4: FreeCAD 26.3+.
- S5: LGPL-3.0-only.
- S6: SolidCraft as inspiration only.
- S10: the shared FreeCAD lock and the tmpfs rule.

S3. Bridge hardening, from the review advisories in the phase 0 tracker (L12, L14):
- The bridge never blocks the FreeCAD main thread on a slow or non-reading client. It uses non-blocking writes with per-connection output buffers flushed on EVENT_WRITE, and drops a connection whose pending output passes a bound.
- Concurrent connections are capped.
- Unauthenticated input has a small per-line cap; the large cap applies only after a valid token.
- Buffers do not grow quadratically.
- A response that cannot be serialized becomes an `execution_error`. Nothing that a request can trigger escapes `handle_line` or `poll`.

S4. MCP server hardening:
- The fallback bridge file is trusted only if it and its directory belong to the current user and the directory is 0700.
- A call timeout reports that the command's outcome is unknown, and says to run `inspect_document` before retrying.
- In `--headless` mode, a dead child is detected on every call and reported with its exit code. The message does not tell the user to use `--headless`.
- When the child cannot be started, the private temp dir is removed.
- `ping` is answered while a tool call is in flight, or the documentation states that the server is sequential. Prefer answering.

S5. GUI bridge hardening:
- `stop()` is exception-safe: state is cleared in `finally` and failures are logged.
- A stop requested while a request is in flight is deferred until that request ends.
- Repeated identical poll errors are rate-limited, and the bridge stops after N consecutive failures, logging that it stopped.
- Lifecycle tests with stubbed FreeCAD/PySide cover: start is idempotent, stop when not running is a no-op, the busy guard, serving continues after an exception, and the deferred stop.

S6. Lock path and launcher feedback:
- The lock path is derived from `XDG_RUNTIME_DIR` (fallback: a per-uid temp dir) instead of `/run/user/1000`, in `tools/freecadcmd-locked`, `tools/freecad-dev.py` and `tools/run_eval.py`.
- For this user the path stays `/run/user/1000/freecad-agents.lock`, so the convention shared with MaxProFrame does not change.
- `freecad-dev.py` prints that it is waiting for the shared lock, and on failure prints the exit code and the log path.
- `run_eval.py` reports a lock it cannot open as an error, not as "busy".

S7. Registry fixes:
- `document.save`: only `.FCStd` targets. Refuse to overwrite an existing file unless `overwrite: true`.
- The executor guarantees rollback and one undo step per call on any document: it enables `UndoMode` when it is 0 before opening the transaction.
- `sketch.create` with both `body` and `face` rejects a face whose feature is in another body, as `bad_reference`.
- `object.set` returns the value that actually took effect.
- Degenerate arcs (equal angles, or a span of 360° or more) are `invalid_params`.
- Tests prove that deleting a mid-body feature relinks the next one and moves the Tip, and that deleting a body is undone in one step.
- The test coupled to FreeCAD's message text asserts state only.

S8. New modelling capabilities, from the Phase 0 evaluation:
- `sketch.create` supports a point-on-object constraint (point on an edge, an axis or another curve).
- A position the constraint form does not accept gets a message naming the valid positions; the message no longer says the field is missing.
- `partdesign.polar_pattern` and `partdesign.linear_pattern` exist, each with its occurrence count and angle or spacing.

S9. Atomic batch, the "undo por turno" of S1:
- A `batch` tool runs a list of `{command, params}` in order as ONE transaction and ONE undo step.
- If any step fails, the whole batch is rolled back and the error names the failing step index.
- The result lists each step's result plus one verification.
- Inside the transaction, the document is recomputed before any step that follows a mutating step, so later steps can reference geometry that earlier steps made (for example: pad, then fillet that pad's edges). It stays one transaction and one undo step.
- MCP exposes `batch`. The in-FreeCAD chat (Phase 3) will use the same mechanism to make one agent turn one undo step.

S10. Shared-editing context:
- The document has a revision counter that increases on every change, made by the agent or by the user.
- A document observer records the changes not made by the registry (user edits): objects created, deleted or with changed properties since the agent's last call.
- Every mutating result and `document.inspect` carries `revision` and `user_changes_since_last_call`.
- `selection.get` stays as it is; the selection is part of `inspect` in the GUI.

S11. AGENT_API v1, the workbench adapter contract:
- Written as an ADR in `docs/adr/0001-agent-api-v1.md`.
- A workbench opts in with a module `freecad/<wb>/agent_tools.py`. It does not import MaxFCAgent and exposes:
  - `AGENT_API = 1`;
  - `TOOLS = [{id, doc, input (JSON schema subset), fn: "module:function", example?}]`;
  - optional `describe(obj, sub=None) -> dict`;
  - optional `SKILL` (a path to markdown).
- The registry discovers installed `freecad.*` packages that have `agent_tools`, validates them and registers their tools under the workbench prefix. A broken adapter is reported, never fatal.
- Adapter tools run through the same executor: transaction, recompute and verification.
- Core tools added: `describe` (it dispatches to the owning workbench's describe, with a generic fallback) and `skill_reference` (lists and returns skills, core and adapters).
- The core ships its own skill, `freecad/maxfcagent/skills/partdesign.md`, with worked examples that the tests run.

S12. Eval upgrades:
- The checker verifies hole positions for P1 and P2, and exact (not minimum) counts of holes per radius.
- A checker timeout or a malformed verdict still writes `summary.json` with the failure.
- Importing `check_part` does not exit the process.
- There are tests for the checker CLI and for transcript parsing.
- Phase 0's P1-P3 eval is re-run once at the end of Phase 1, to show no regression (3 Claude runs at most).

S13. Headless CI:
- A GitHub Actions workflow on push and pull_request runs the host suite and the FreeCAD suite on FreeCAD 26.3.
- The AppImage URL is pinned with its sha256 in `ci/targets.json`, extracted on the runner, and the headless suite runs with `freecadcmd`.
- No Claude or eval runs in CI.

S14. Bridge follow-ups from the T1 review (lineage review-061a4afefc8fcfd6, advisories R1-001/R4-001, R1-002/R4-004, R4-002, R4-003):
- A connection that has not completed an authenticated line within a few seconds is closed, so 16 idle connections cannot lock out the real client.
- While a connection's pending output is above a small threshold, the bridge stops reading from it (backpressure). An unauthenticated connection gets a much smaller pending-output cap.
- A single large response is not dropped while the client is draining it; only output that stays unread over time triggers the drop.
- A connection refused by the cap still receives its explanatory line: drain briefly or shutdown(SHUT_WR) before closing.

S15. Bridge follow-ups from the T7 review (lineage review-e248d786d9530283, R1-001/R4-001, R4-002):
- AUTH_DEADLINE and REFUSAL_LINGER cannot be dodged by a peer that keeps sending. That includes blank lines, lines without a valid token, and writes to a refused socket. The deadline is also enforced when the connection is served (in `_read`/`_process`). The ready-event exemption covers only the delay caused by the bridge's own work.
- A connection dropped by the auth deadline or by the output-stall timeout first gets a best-effort error line, when it can still be written without blocking. The drop is logged through the bridge's logger, which is `FreeCAD.Console` in FreeCAD and stderr headless, with the peer and the reason.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 Bridge, MCP, GUI hardening + lock path | S3-S6 | worker | 087dfe1, 812a17a, 4eca70b, 36941d1 |
| T2 Registry fixes + point-on-object + patterns | S7, S8 | worker | 6b4db5a |
| T3 Batch tool + shared-editing context | S9, S10 | worker | 1c8b06a |
| T4 AGENT_API v1: ADR, adapter discovery, describe, skill_reference, core skill | S11 | worker | 9343c81, 620e3da |
| T5 Eval upgrades + P1-P3 re-run | S12 | worker + parent re-run | db933ec, 20c1fa7 |
| T6 Headless CI on GitHub Actions | S13 | worker | 762680b |
| T7 Bridge review follow-ups: idle/auth deadline, backpressure, large responses, refusal message | S14 | worker | 87bfa33 |
| T8 Deadline bypass + silent drops | S15 | worker | cb76477 |

T1 and T2 have disjoint surfaces and run in parallel. T3 and T4 come after T2, because they touch the registry and the executor. T5 comes after T1 (run_eval lock path). T6 is last.

## Log

L1 (user): "primero push y luego seguimos con la fase 1". Phase 0 was pushed to the public repo https://github.com/sclMAX/MaxFCAgent (main + feat/phase0-spike), created at the user's choice "Público en sclMAX/MaxFCAgent". The root commit keeps the author email maxi.indumatics@gmail.com (user: "Dejarlo así y pushear").

L2: Phase 1 scope comes from the agreed plan (Engram #9077), the Phase 0 report (docs/phase0-eval.md) and the review advisories (phase0 tracker L12 and L14).

L3 (MaxProFrame session):
- describe() landed as 297c8f6 on feat/headless-factories (not pushed). Known limits are being fixed in their T3b; don't rely on these yet:
  - mid-profile cutout faces can be reported as end faces;
  - faces given as link paths are bare names;
  - with several trim boundaries, only the first is reported;
  - rotated containers are untested.
- Headless caveat relevant to T3/S10: in freecadcmd 1.1.4, Python document observers never receive slotBeforeRecomputeDocument. T3 must check which observer slots fire under 26.3 headless, rely only on the ones that do, and report the result to MaxProFrame.

L4: The T3 worker asked how to handle the batch recompute. With a single recompute at the end, a step cannot use geometry made by an earlier step. Decision: recompute inside the transaction between mutating steps (option A); S9 was updated.
L5 (MaxProFrame): on a rotated mitered frame, describe's A/B angles equal the cut list. The CuttingAngleA/B properties of End Miter pieces follow trim-boundary order, not end order (pre-existing, trimmed_profile.py:781-790). The Phase 2 adapter takes end angles only from describe or the cut list.

L6: The parent re-ran the suites: T1 host 102 OK; with T3, FreeCAD ran=107 OK and host OK. Commits: T1 087dfe1/812a17a/4eca70b/36941d1, T2 6b4db5a, T3 1c8b06a.
- Native review of T1 bridge+MCP (37794f6..812a17a, risk+resilience, escalated item 2): approved, with advisories that became S14/T7.
- T2 was assessed as medium and not due, so no review was run.
- Observer probe on 26.3 headless: slotBeforeRecomputeDocument DOES fire. Not firing: slotRelabelObject, slotActivateDocument. Sent to MaxProFrame.
L7 (user): "Abre un issue en MaxProFrame sobre ..." (the CuttingAngleA/B order). Opened https://github.com/sclMAX/MaxProFrame/issues/221 (type:bug) and read it back.

L8 (MaxProFrame): T3b landed as df07e88. describe now classifies slot and cutout walls as role "cut"; link-path faces keep their path; every trim boundary is reported (unmatched ones go to unresolved_treatments); the end-A rule is pinned against the cut list in a rotated Part. Still open by choice: stepped Notch faces and the second face of a double miter are role "cut" with end null. Phase 2 does not need them as end faces (decision sent). In progress there: remaining factories headless (T4), and the Folded Bar follower on 1.1.4 (FA).

L9: Workers T4-T7 stopped when the Claude quota ran out. The user said "continua", and all four were resumed and finished.
- The parent verified the final state: FreeCAD suite ran=145 OK, host suite OK, no FreeCAD process left.
- T7 (87bfa33) review: approved, escalated as item 2 (lineage review-e248d786d9530283). Advisory follow-ups, not blocking:
  - R1-001/R4-001: the ready-event exemption lets a peer that keeps sending blank lines, or keeps writing to a refused socket, evade AUTH_DEADLINE and REFUSAL_LINGER;
  - R4-002: deadline and stall drops are silent (no error line, no log).
- T4 and T5: risk medium, review not due.
- The ADR was sent to MaxProFrame.
- The T6 workflow has not run on GitHub yet.

L10: P1-P3 re-run with the stricter checker: 3/3 pass with 0 errors. 8, 8 and 5 tool calls, against 11, 14 and 12 in Phase 0. P3 used point_on_object + polar_pattern in one batch. Details are in docs/phase0-eval.md, "Phase 1 re-run".

Exit check against S1: "Los tests pasan sin interfaz y el undo por turno funciona".
- Headless suites: FreeCAD 145 OK, host OK.
- Undo per turn: batch is one transaction and one undo step, covered by test_batch_is_one_undo_step_and_undo_reverts_it_all.
- PHASE 1 EXIT REACHED locally. CI on GitHub is still to be confirmed with the first push.

L11 (user): "si" (push). feat/phase1-core was pushed. First CI run 49091133091: the FreeCAD 26.3 job passed on the runner; the host job failed in 3 launcher lock tests that hard-coded XDG_RUNTIME_DIR=/run/user/1000 (the runner uid is not 1000). This was a test-only fix, 36f703b. CI run 49092316091 on 36f703b: both jobs succeeded. One local host run had 1 intermittent failure during heavy lock contention with MaxProFrame; the verbose re-run passed 119/119. The failing test was not identified; it is a timing-sensitive risk.

L12 (user): "ok encara las mejora y luego pr". S15/T8 added for the two remaining bridge advisories; a PR to main follows.
L13: T8 is done in cb76477. Parent re-ran the host suite: 124 OK. The worker also ran FreeCAD: 145 OK.
- Review (risk + resilience, escalated as item 2, lineage review-59844243c44677c2): approved.
- Advisories left open:
  - R4-001: a client whose token field arrives after the first read, while the bridge is busy past AUTH_DEADLINE, can be expelled. The window is narrow.
  - R4-002: drop warnings are not rate-limited.
- New S8 error code `timeout` added to the phase0 S8 list.
- Delivery: the user chose stacked PRs to main ("Cadena sobre main, por fases"). PR 1 is feat/phase0-spike -> main; PR 2 is feat/phase1-core -> feat/phase0-spike, retargeted to main after PR 1 merges.

L14: The whole-branch review (main..HEAD, about 10k lines) failed again with lens_context_budget_exceeded, as expected; slice reviews stand.
- The CI commit 762680b (item 5) had not been reviewed, so it was reviewed alone.
- CRITICAL R3-001: the "Run the host suite against FreeCAD" step piped unittest into tee without pipefail, so failing host tests passed the job. Fix: `shell: bash` on that step. RED shown: `bash -e` masks `false | tee`; with pipefail the exit code is 1. Fixed in 748052e (review worktree), cherry-picked here. Approved (lineage review-82651ff18c1660c2).
- Advisories, not blocking: check_runtime.py exceptions bypass os._exit; the skip gate is a substring grep; the freecad job uses system python; curl has no retry.

L15: With pipefail in place, CI exposed a masked failure: test_bridge_core NothingEscapesTest "deep" assumed that a list nested 100k deep overflows json.dumps. The ubuntu-26.04 system Python encodes it, so the test got a result instead of execution_error. This was a test fault; the code was correct. Fixed in ae9ca42: the deep case now forces the encoder RecursionError. CI run 49095366760: both jobs green. This also confirms advisory R3-004 (the freecad job uses the runner system Python).
