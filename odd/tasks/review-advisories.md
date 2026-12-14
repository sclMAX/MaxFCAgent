# Review advisories from Phases 2 and 3

This work is on branch `fix/review-advisories`, which starts from `main` at `30a8be1` (after the Phase 3 merge). It addresses the non-blocking advisories that native reviews and independent verifiers left in `odd/tasks/phase2-maxproframe.md` (L9, L11) and `odd/tasks/phase3-acp-chat.md` (L4-L7), plus two eval observations from Phase 2.

## Specs

S1. **Scope.** The user asked "ataquemos las observaciones" and selected all four blocks. Each block is quoted verbatim below. Advisories that cannot be reached with the current code are out of scope, because no tool or caller can trigger them:
- the agent's redo is not tracked (no redo tool exists);
- a stale `opening` entry after an aborted agent transaction;
- the JSON id `true` colliding with `1`.

S2. **A. Agente y evals.** "inspect_document sin documento abierto devuelve bad_reference (es el primer error de cada eval). El checker de P4 no valida familia ni espesor del tubo."
- With no open document, `inspect_document` returns a successful result. That result says no document is open and how to create one, so an agent's first look at FreeCAD is not an error.
- The P4 frame checker fails a frame whose tube is not the requested family and size (`40x40x3` square hollow tube, per the P4 prompt in `tools/eval_prompts.json`), and its report names the expected and the found tube.

S3. **B. Robustez del chat.** "terminate() idempotente; New chat durante un turno no cancela permisos; aviso fuera de turno con write fallido; undo parcial si doc.undo() falla a mitad; rutas de Windows en AgentCommand; botón de chat en toolbars existentes."
- **terminate() idempotent:** a second `QProcessTransport.terminate()` does nothing, so it never releases twice (phase 3 L7, R3-001).
- **New chat or close during a turn:** pending permission requests are answered `cancelled` before the process is dropped (phase 3 L7, verify advisory 1).
- **Outside-a-turn note:** the "it was cancelled" note is shown only when the cancel was actually sent (phase 3 L7, R4-001).
- **Partial undo:** if `doc.undo()` raises partway through `undo_turn()`, the error names the documents already undone and the one that failed (phase 3 L4, R1-002).
- **Windows paths:** on Windows, `AgentCommand` is split so that a path with backslashes survives (phase 3 L6, R3-003).
- **Existing toolbars:** a profile whose MaxFCAgent toolbar already exists gains the chat command; nothing else in the toolbar changes, and no duplicate is added (phase 3 L6, verify finding 6).

S4. **C. Calidad de tests.** "Test de 20 pasos atado al default; aserciones del documento cerrado; edición en documento no tocado; caminos de falla del dock; import del helper de tests; terminate sin señal."
- The undo-stack-limit test derives its count from the document's actual undo limit (phase 3 L4, R3-002).
- The closed-document tests assert `end()`'s return value and that the other documents are untouched (phase 3 L5, R3-001).
- A hand edit to a document the turn never touched leaves `undo_turn` working on the touched ones (phase 3 L4, R3-003).
- The dock failure paths have tests (phase 3 L6, R3-005):
  - a write that fails (`QProcess.write` returns -1);
  - a crash exit;
  - the stderr tail cap;
  - an error response to `session/new`.
- `test_chat_dock.py` no longer depends on how the suite is invoked to import its helper (phase 3 L6, R3-006).
- The non-signal `terminate()` path (New chat or quit with a running agent) has an ordering test (phase 3 L7, R3-002).

S5. **D. Herramientas de desarrollo (Fase 2).** "freecadcmd-locked: escritura de 'waiting' sin chequear y 'locked' fallido mal informado; LOCK_WAIT_TIMEOUT atado al wrapper por un comentario; freecad-dev no detecta el mismo directorio enlazado con dos nombres."
- `tools/freecadcmd-locked` checks the "waiting" state write. A failed "locked" write is reported as a failed state write, not as an exit while waiting (phase 2 L11, R3-002/R3-003).
- The MCP server's `LOCK_WAIT_TIMEOUT` and the wrapper's 1800 s lock wait come from one source, or a test fails when they diverge (phase 2 L11, R3-004).
- `tools/freecad-dev.py` refuses to link the same directory twice under two names (phase 2 L11, R3-001/R4-001).

S6. **Constraints carried over:**
- stdlib only;
- FreeCAD 26.3+;
- LGPL-3.0-only;
- FreeCAD is launched only through `tools/freecadcmd-locked`;
- every rule is test-first, with RED evidence.

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T1 | S2 | Writer, in parallel | `freecad/maxfcagent/tools/document.py`, `freecad/maxfcagent/bridge_core.py`, `tools/check_part.py`, `tests/freecad/test_tools.py`, `tests/freecad/test_check_part.py`, `tests/host/test_bridge_core.py`, `tests/host/test_headless_serve.py` (one assertion, approved), then `freecad/maxfcagent/refs.py` (parent fix) | `6e86159`, `9ccab32`, `e45a7d9` |
| T2 | S3, S4 | Writer, in parallel. Risk item 2 (permissions) and item 1 (undo) | `freecad/maxfcagent/chat/**`, `freecad/maxfcagent/acp/client.py`, `freecad/maxfcagent/turns.py`, `freecad/maxfcagent/init_gui.py`, `tests/host/test_chat_*.py`, `tests/host/test_acp_client.py`, `tests/host/chat_test_support.py`, `tests/freecad/test_turns.py` | `6306dd1`, `74e9034` (docs), `b98f28e`, `a90a4ce` |
| T3 | S5 | Writer, in parallel | `tools/freecadcmd-locked`, `tools/freecad-dev.py`, `mcp/maxfcagent_mcp.py`, `tests/host/test_lock_path.py`, `tests/host/test_mcp_server.py`, `tests/host/test_e2e_headless.py` | `2032ca7`, `37d67cb` |

## Log

L1: The user's request, verbatim: "ataquemos las observaciones". Asked which blocks to attack, they selected all four: "A. Agente y evals (Recomendado)", "B. Robustez del chat (Recomendado)", "C. Calidad de tests (Recomendado)" and "D. Herramientas de desarrollo (Fase 2)". The S2-S5 quotes are the descriptions of those options.

L2: T1 landed as `6e86159`.
- `document.inspect` with no document returns `{document: null, objects: [], message: "no document is open; create one with document.create"}`; naming a missing document is still `bad_reference`.
- The P4 checker has a `tube` check against `Square Hollow 40x3.0`, MaxProFrame's catalog name.
- Worker RED: 4 failures and 5 errors, including a real 40x2.0 frame that the old checker passed. GREEN: FreeCAD 205 OK, host 269 OK.
- The parent approved one assertion change in `tests/host/test_headless_serve.py` that pinned the old `bad_reference`.
- Accepted limitation: a frame built with free `dims` fails the tube check, because describe gives no wall thickness.
- `docs/phase2-eval.md` is left as the historical record of that run.

L3: T3 landed as `2032ca7`.
- freecadcmd-locked checks its "waiting" write; a failed "locked" or "waiting" write exits 3 with a message.
- The MCP server reports exit 3 as a state-write failure (`LAUNCHER_STATE_WRITE_FAILED`).
- freecad-dev refuses one directory under two names, including links already in the profile.
- LOCK_WAIT_TIMEOUT has a drift-guard test rather than a shared runtime value. A shared value would need the server to parse a shell script, or an env var that FreeCAD inherits.
- Worker RED: 7 failures and 1 error. GREEN: the focused modules pass; the parent re-ran them.

L4: T2 landed as `6306dd1`, with the chat docs in `74e9034`.
- Changes:
  - New chat and close cancel pending permissions before terminating;
  - terminate() is idempotent;
  - the outside-a-turn note shows only when the cancel was sent;
  - a partial undo names the documents (`_last` is cleared after every check passes);
  - Windows command split;
  - existing toolbars gain the chat command;
  - the S4 test items.
- Worker RED: 10 host failures and 2 FreeCAD errors. GREEN: host 284 OK, FreeCAD 207 OK.
- The write-failure message no longer repeats its prefix.

L5: Native review of 6e86159..74e9034 (resilience, reliability, escalated item 5 for the launcher) was approved.
- R3-003 showed the drift guard checked the wrapper branch the server doesn't use. The parent fixed it in `37d67cb`: RED with the state-file branch at 1700 gave `1700.0 != 1800.0`.
- Accepted advisories:
  - the toolbar re-adds a deliberately removed chat button (R3-001);
  - links that were already duplicated in a profile before this change are not refused (R3-004);
  - the transport write error drops its own prefix (R3-005).

L6: Independent verify of T2 found S3 and S4 met except one blocker: on Windows, `--name="a b"` split into two arguments.
- The parent fixed it in `b98f28e` (shlex posix without escapes); RED: `['--name="a', 'b"', ...]`.
- Native review of b98f28e+9ccab32 stopped as escalated (unknown causality). R3-001: shlex treats `#` as a comment. R3-002: an apostrophe in a path, such as O'Brien, now raised.
- The parent fixed both in `a90a4ce`: as in Windows, only double quotes group words, and `#` and `'` are literal. A test covers `C:\Users\O'Brien\agent#2\agent.exe --tag=#1`.
- Re-review of 37d67cb..a90a4ce (risk, reliability, escalated item 3) was approved. Accepted: single-quoted Windows arguments are no longer grouped (R3-001), which matches Windows itself.

L7: The full-range native review of 30a8be1..37d67cb (risk, resilience, reliability) was approved.
- R3-001 and R4-001: the inspect shortcut keyed on ActiveDocument, so with documents open but none active it claimed none were open.
- The parent fixed it in `9ccab32`. The shortcut now keys on `App.listDocuments()`. Because the shared `refs.find_document` had the same false message, it now raises `bad_reference` "no document is active; name one of: ..." with the open names as options.
- Parent RED: `ToolError not raised`, then `options []`. GREEN: FreeCAD 208 OK, host 285 OK.
- Independent verify, with a differential across all 21 tools in 3 states: only state (c), documents open but none active, differs, in message and options. `document.inspect` (c) goes from a false success to `bad_reference` with options, which is intended: S2's success is only for "no open document".
- `e45a7d9` pins the shared error on `partdesign.body`. FreeCAD 209 OK.
- Risk: item 3 (shared `find_document`), covered by the differential, the verify and the escalated review.
