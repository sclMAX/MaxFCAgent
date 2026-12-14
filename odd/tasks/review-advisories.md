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
| T1 | S2 | Writer, in parallel | `freecad/maxfcagent/tools/document.py`, `freecad/maxfcagent/bridge_core.py`, `tools/check_part.py`, `tests/freecad/test_tools.py`, `tests/freecad/test_check_part.py`, `tests/host/test_bridge_core.py` | |
| T2 | S3, S4 | Writer, in parallel. Risk item 2 (permissions) and item 1 (undo) | `freecad/maxfcagent/chat/**`, `freecad/maxfcagent/acp/client.py`, `freecad/maxfcagent/turns.py`, `freecad/maxfcagent/init_gui.py`, `tests/host/test_chat_*.py`, `tests/host/test_acp_client.py`, `tests/host/chat_test_support.py`, `tests/freecad/test_turns.py` | |
| T3 | S5 | Writer, in parallel | `tools/freecadcmd-locked`, `tools/freecad-dev.py`, `mcp/maxfcagent_mcp.py`, `tests/host/test_lock_path.py`, `tests/host/test_mcp_server.py`, `tests/host/test_e2e_headless.py` | |

## Log

L1: The user's request, verbatim: "ataquemos las observaciones". Asked which blocks to attack, they selected all four: "A. Agente y evals (Recomendado)", "B. Robustez del chat (Recomendado)", "C. Calidad de tests (Recomendado)" and "D. Herramientas de desarrollo (Fase 2)". The S2-S5 quotes are the descriptions of those options.
