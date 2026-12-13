# Phase 0 spike: FreeCAD tool registry over MCP

Find out, as cheaply as possible, whether an external agent (Claude Code) can model acceptable parts in FreeCAD through a small typed tool registry exposed over MCP.
This is the riskiest assumption of MaxFCAgent. If the spike fails, the project is rethought before any chat UI is built.

## Specs

S1. Scope as approved by the user ("dale"): "Registro mínimo + MCP + ~5 herramientas de Sketcher/PartDesign + captura, manejado desde Claude Code externo".

S2. Exit criterion, verbatim: "El modelo construye 3 piezas de referencia aceptables". "Acceptable" is checked by a deterministic geometry checker (volume, bounding box, solid count, validity) against the reference parts in S9, plus a screenshot for the human.

S3. Agnostic: "que sea los mas agnostico y escalable posible".
- The registry lives inside FreeCAD and knows nothing about any model or agent.
- The MCP server is a separate host-Python process that uses the stdlib only, so any MCP client (Claude Code, Codex, Gemini, agy) can use it.
- The FreeCAD-side code uses only FreeCAD, its bundled Python stdlib and Qt via FreeCAD's `PySide` shim. No pip dependencies on either side.

S4. FreeCAD version: "La ultima release en adelante 26.3". Code targets FreeCAD 26.3+ (`AttachmentSupport`, not the old `Support`). Tests run on the 26.3 binary agreed with the MaxProFrame session: `/home/max/AppImages/freecad.appimage`, extracted (gitignored) to `.freecad-test/26.3/squashfs-root/`. `usr/bin/freecadcmd --version` prints `FreeCAD 26.3.0 Revision: 20261203`.

S5. License: LGPL ("SI"). LGPL-3.0-only, the same as MaxProFrame.

S6. "Solidcraft solo como inspiracion": no SolidCraft code is copied. Ideas reused: a single command registry, `find_commands` + `call_command` with schema validation before execution, results that carry verification, a per-launch token on loopback.

S7. Tool registry (FreeCAD side, package `freecad/maxfcagent/`).
- A tool has an `id` (dotted, e.g. `partdesign.pad`), a `doc`, an `input` JSON schema (subset: type, properties, required, items, enum, minimum, maximum, additionalProperties) and a Python function.
- `find(query, limit)` ranks tools by matching tokens in id, doc and parameter names. It returns `{id, doc, input}`.
- `call(id, params)` validates `params` against the schema first. On mismatch it returns an error that names the offending field and runs nothing.
- Every mutating call runs inside one document transaction (`openTransaction`/`commitTransaction`; `abortTransaction` on exception), then recomputes. The result carries verification:
  - recompute status;
  - objects that are invalid or in error, with their status string;
  - for each sketch touched: DoF, conflicting, redundant and malformed constraints.
- Unknown tool ids and bad references (object or sub-element not found) return errors that list the valid options or the closest matches.
- Spike tools, at least:
  - `document.create`, `document.inspect` (tree with type, label, placement, bounding box, validity; sketches with DoF), `document.save`, `document.undo`;
  - `partdesign.body`;
  - `sketch.create`: on plane XY/XZ/YZ of a body, or attached to a face `{object, sub}`, with an optional offset. Geometry: line, circle, arc, rectangle helper. Constraints: coincident, horizontal, vertical, distance, distance_x, distance_y, radius, diameter, equal, parallel, perpendicular, tangent, symmetric, fix/lock;
  - `partdesign.pad` and `partdesign.pocket` (length, through-all, reversed, midplane);
  - `partdesign.fillet` and `partdesign.chamfer` on edges;
  - `shape.topology`: faces with surface type, normal, center, area; edges with curve type, length, endpoints, radius for circles. This lets the agent pick faces and edges by geometry;
  - `object.set` (numeric, bool or string property) and `object.delete`;
  - `selection.get`: object, sub-elements, picked points; GUI only, empty headless;
  - `view.screenshot`: iso/front/top/right/...; fit all; PNG returned as base64; GUI only, clear error headless.
- Documents created by the registry have undo enabled (`UndoMode = 1`).

S8. Bridge and MCP.
- The FreeCAD side listens on 127.0.0.1 on an ephemeral port and speaks JSON lines.
- On start it writes `{port, token, pid, version}` to `$XDG_RUNTIME_DIR/maxfcagent/bridge.json` (dir 0700, file 0600). Without `XDG_RUNTIME_DIR` it falls back to a per-user temp dir.
- Every request carries the token, compared with `hmac.compare_digest`. A wrong token gets an error and nothing runs.
- In the GUI, requests run on the Qt main thread, serialized in FIFO order. Headless (FreeCADCmd), the server runs in the main thread.
- The MCP server (`mcp/maxfcagent_mcp.py`, host `python3`, stdlib) speaks MCP stdio JSON-RPC 2.0 (`initialize`, `notifications/initialized`, `tools/list`, `tools/call`, `ping`) and forwards to the bridge. It exposes `find_commands`, `call_command`, `inspect_document` and `screenshot`. `screenshot` returns MCP image content.
- `--headless <FreeCADCmd>` makes the MCP server spawn its own headless FreeCAD bridge, with a private bridge file, for tests and evaluations without a GUI.
- Bridge wire protocol: one JSON object per line, UTF-8, each way.
  - Request: `{"id": <int|str>, "token": "<hex>", "method": "ping"|"find"|"call"|"inspect"|"screenshot", "params": {...}}`.
  - Methods and params:
    - `ping {}` returns `{"version": str}`.
    - `find {"query": str, "limit"?: int}` returns `{"tools": [{id, doc, input}]}`.
    - `call {"tool": str, "params": {...}}` returns the tool result object, including `verification` for mutating tools.
    - `inspect {}` returns the same as `call document.inspect`.
    - `screenshot {"view"?: str, "width"?: int, "height"?: int}` returns `{"mime": "image/png", "data": <base64>, "width": int, "height": int}`.
  - Response: `{"id": <same>, "ok": true, "result": {...}}`, or `{"id": <same>, "ok": false, "error": {"code": str, "message": str, "details"?: any}}`.
  - Error codes: `unauthorized`, `bad_request`, `unknown_method`, `unknown_tool`, `invalid_params`, `bad_reference`, `gui_required`, `execution_error`, `timeout` (added in Phase 1 S15: a connection dropped after an output stall).
- Bridge file lookup, used by both sides: env `MAXFCAGENT_BRIDGE_FILE` if set; else `$XDG_RUNTIME_DIR/maxfcagent/bridge.json`; else `<tempdir>/maxfcagent-<uid>/bridge.json`.
- Headless entry point: `freecad/maxfcagent/headless_serve.py`, run as `<FreeCADCmd> <repo>/freecad/maxfcagent/headless_serve.py`. It honours `MAXFCAGENT_BRIDGE_FILE` and adds the repo root to `sys.path` itself.
- MCP tool mapping:
  - `find_commands {query, limit?}` maps to `find`.
  - `call_command {command, params}` maps to `call`. A bridge error becomes `isError: true` with the error JSON as text.
  - `inspect_document {}` maps to `inspect`.
  - `screenshot {view?, width?, height?}` maps to `screenshot` and returns MCP `image` content.
  - If the bridge is unreachable, the tool result is `isError: true` with a message saying how to start it.

S9. Reference parts for S2 (dimensions in mm):
- P1, mounting plate: 100x60x8; four Ø6 through holes centred 10 from both edges at each corner; vertical corner edges filleted R5.
- P2, L-bracket: L profile with legs 50 (vertical) and 40 (horizontal), thickness 5, extruded 80; one Ø8 through hole centred on each leg face (at mid-length, centred on the leg); inner bend edge filleted R3.
- P3, flanged bushing: flange Ø60x8; hub Ø30, 25 tall on top of the flange; Ø16 bore through everything; four Ø6 holes on a Ø45 bolt circle through the flange.

S10. Resources: "coordinen el uso de recursos para no matar la pc si lanzan varias instancias de freecad".
- Every command that launches FreeCAD runs under `flock -w 1800 /run/user/1000/freecad-agents.lock nice -n 10 <command>`, held for the whole command.
- At most 2 FreeCAD processes run at a time.
- The lock is never held while idle or waiting for the user.
- The convention is shared with the MaxProFrame session.
- `/tmp` is a RAM-backed tmpfs (7.8 GB). AppImages are extracted to disk (`.freecad-test/`), never to `/tmp`; `/tmp` is only for small scratch files.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 Repo scaffolding: git, LICENSE, README, package.xml, this document | S4-S6 | inline | 6166857, cf9b355, 1309486 |
| T2 Registry + executor + core tools, headless tests under FreeCADCmd | S3, S4, S7, S10 | worker | 8056536 |
| T3 MCP stdio server (host python) + tests against a fake bridge | S3, S8 | worker | 083315e |
| T4 Bridge (token file, Qt dispatch, headless mode) + GUI command + dev launcher + e2e MCP to headless FreeCAD test | S8, S10 | worker | ce6d837, 2886877, 73f57c2, d9e85d9 |
| T5 Evaluation: reference-part checker, Claude Code runs for P1-P3, results report | S2, S9, S10 | worker | e627ac3, a367aba, a7a878f |

## Log

L1 (user, original request): "Quiero analizar y hablar la posibilidad de crear un Agente (un chat) para freecad que permita conectar modelos como claude, codex, gemini, etc. y permita que el agente maneje freecad y sus workbench para dibujar, que el usuario puede modificar lo que hizo el agente y vicebersa, tener la posibilidad de seleccionar cosas y que el agente sepa que es lo que esta seleccionado, poder hacer anotaciones en pantalla (dibujos a mano alsada) para explicar al agente por ejemplo que quiero modificar y como, poder adjuntar pdfs con planos, pegar capturas de pantalla, etc."

L2 (user): "recapitulemos como seria la forma optima de encarar este proyecto, para que sea los mas agnostico y escalable posible?" The answer was the layered plan with phases 0-5 (Engram #9077).

L3 (user decisions): "La ultima release en adelante 26.3" / "SI" (LGPL) / "Solidcraft solo como inspiracion".

L4 (user): "dale" (start Phase 0).

L5 (user): "lo que si coordinen el uso de recursos para no matar la pc si lanzan varias instancias de freecad". The flock convention was sent to the MaxProFrame session; its confirmation and the 26.3 binary path are pending.

L7: The MaxProFrame session accepted S10 and gave the 26.3 binary path. A 1.9 GB extraction to /tmp filled the tmpfs, which killed the first T3 worker (ENOSPC). The extraction was moved to `.freecad-test/26.3`, and the tmpfs rule was added to S10 and sent to MaxProFrame.

L8: T3 done in 083315e: 22 host tests pass (`python3 -m unittest discover -s tests/host`). Resolved choices: only connect failures are retried, so a mutating call is never sent twice; one request per connection; headless child started on the first tool call. The server itself does not apply flock, so whoever runs `--headless` wraps it, as T4/T5 will. Slice boundary: about 900 authored lines (mostly tests) since main; the review slice for T2/T4 starts after 083315e.

L9: T2 done in 8056536. 54 headless tests pass under FreeCADCmd 26.3 with the flock wrapper (re-run by the parent).
- API for T4: `freecad.maxfcagent.tools.build_registry()`, then `.find()` / `.call()`; `call` raises ToolError(code, message, details) with `.to_dict()`.
- `selection.get` headless returns empty, as S7 says; `view.screenshot` headless returns gui_required.
- The GUI paths are not verified yet: offscreen QOpenGLWidget is unsupported, so they need a real GUI session in T4.
- Launcher gotchas: also insert `<repo>/freecad` into `freecad.__path__`; flush stdout, then `os._exit`; `__name__` is not `"__main__"`.
- 26.3 API notes:
  - Pad has no ThroughAll, so `UpToLast` is used.
  - Midplane is deprecated in favour of SideType.
  - Solver constraint indices are 1-based.
  - Sketches on XZ have normal -Y.

L10: T4 done (ce6d837, 2886877, 73f57c2, d9e85d9). Parent re-ran the suites: host `Ran 62 tests ... OK` (e2e included) and FreeCAD `ran=58 ... OK`; no stray freecadcmd processes.
- The worker drove a real GUI smoke test on 26.3: bridge file with 0600 permissions; pad over MCP (volume 10000); a screenshot PNG showing the box; selection.get returned Pad/Face6 with the picked point after a click; the global toolbar works.
- The parent could not view the PNGs: the worker's scratch dir had already been removed.
- Choices made:
  - The GUI polls the selector server with a 50 ms QTimer on the main thread.
  - flock does not forward SIGTERM, so headless_serve uses PR_SET_PDEATHSIG (Linux-only).
  - The 90 s headless start timeout includes the time spent waiting for the lock.
  - A GUI or headless session holds the lock for its whole life.

L11: T5 done (e627ac3, a367aba, a7a878f). Claude Code (claude-opus-5-5), with only our 4 MCP tools and built-in tools disabled, built P1, P2 and P3 on the first try: 11-14 calls, about 30-36 s and about USD 0.5 per part, with 1 recoverable invalid_params error.
- The parent re-ran the FreeCAD suite (`ran=67 ... OK`) and the checker on the three saved parts: all pass.
- The deterministic half of S2 is met. The human visual review of `.eval/P*/part.FCStd` is still pending.
- Fixes suggested for Phase 1, in docs/phase0-eval.md: point-on-object constraint; a clearer error for pos "edge"; polar and linear patterns; a screenshot path for eval; hole-position checks.

L12: The whole-branch review was rejected (lens_context_budget_exceeded, about 5100 lines). The user chose "Revisar por partes, empezando por el puente".
- The bridge commit ce6d837 was reviewed alone (risk + resilience, escalated as item 2 security), in a detached worktree with base 5b6cb9a.
- CRITICAL R1-001: deeply nested JSON raised RecursionError before the token check and killed the headless bridge. Fixed test-first (26a8510 in the review worktree, cherry-picked here as d5024c3). The review was approved, and its receipt was burned (lineage review-bfea7df62cee1429).
- Advisory follow-ups for Phase 1, not blocking:
  - sendall blocks the main thread when a client does not read (R1-002, R4-blocking-sendall);
  - the pre-auth connection count and buffers are unbounded (R1-003, R4-unbounded-preauth-buffers);
  - json.dumps errors are not guarded (part of R4-unauth-recursion-crash);
  - the uid 1000 lock path is hardcoded in tools/freecadcmd-locked (R4-hardcoded-lock-uid).
- Slices still pending review: registry 8056536, MCP server 083315e, GUI 2886877, eval e627ac3/a367aba.

L13 (user): "las piezas estan ok". The human visual review of P1-P3 (.eval/P*/part.FCStd) passed. S2 is fully met, and the Phase 0 exit criterion is reached. The P2 reading of "centred on the leg" (middle of each leg's full outside length) is accepted.

L14: Slice review finished. Each slice was reviewed in a detached worktree with base = its parent commit; all were approved and their receipts burned.
- MCP server 083315e (risk + resilience, escalated as item 2): approved, no correction (lineage review-a4e47adf69169674).
- GUI 2886877 (resilience + reliability): approved (review-0865460802524b67).
- Registry 8056536 (reliability + risk; the user asked for it although it was not due): CRITICAL R3-pad-pocket-silently-drops-length. pad/pocket silently ignored `length` together with `through_all`, and `reversed` together with `midplane`. Fixed test-first, rejecting the conflicting parameters as invalid_params (RED: 2 failures; GREEN: 56 OK). The fix is 5ef9936, cherry-picked here as 37af6c3. Approved (review-fd7ecb0042348a00).
- Eval e627ac3+a367aba (reliability): approved (review-e08b17da8ae34461).
- Advisory follow-ups for Phase 1 (non-blocking):
  - MCP server:
    - check owner and mode of the fallback bridge file/dir;
    - a timeout message that says the outcome is unknown and to inspect before retrying;
    - a blocking stdio loop with no cancel;
    - detect a dead headless child;
    - remove the tmpdir when Popen fails.
  - GUI:
    - a stop() during a nested event loop;
    - stop() not exception-safe;
    - no lifecycle tests;
    - the poll error log floods;
    - the dev launcher waits silently for the lock.
  - Registry:
    - document.save writes to any path or extension (data loss);
    - transactions need UndoMode for documents not created by document.create;
    - sketch body/face cross-body attachment;
    - object.set does not report the coerced value;
    - degenerate arcs;
    - delete relink/undo not tested;
    - a test coupled to FreeCAD's message text.
  - Eval:
    - P1/P2 hole positions and exact counts are unchecked;
    - checker timeout or bad JSON loses the summary;
    - lock failure is misreported;
    - os._exit on import as `check_part`;
    - no CLI or transcript-parsing tests.
  - Cross-cutting: the hardcoded /run/user/1000 lock path in three scripts.

L6: License version chosen as LGPL-3.0-only to match MaxProFrame (`package.xml`, `LICENSE-Code`).
