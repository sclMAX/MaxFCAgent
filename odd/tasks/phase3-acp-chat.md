# Phase 3: ACP chat inside FreeCAD

This phase is built on branch `feat/phase3-acp-chat`, which starts from `main` at `522c034`, after Phase 2 merged. A chat dock inside the FreeCAD GUI launches an external agent over the Agent Client Protocol (ACP). The agent drives FreeCAD through the MaxFCAgent tools that the running GUI already serves over its bridge.

## Specs

S1. **Scope and exit criterion.**
- Phase 3 as agreed in the roadmap: "3 ACP chat". The user started it by choosing "Arrancar la Fase 3 (chat ACP)".
- Exit (proposed by the parent, L2): on the FreeCAD 26.3 GUI, the user opens the chat dock and asks Claude (through `claude-agent-acp`) to build reference part P1. The agent builds it through the MaxFCAgent tools. "Deshacer turno" removes that whole turn. The user accepts the result visually.

S2. **Constraints carried over:**
- agnostic, with no pip dependencies; stdlib plus FreeCAD only;
- FreeCAD 26.3+;
- LGPL-3.0-only;
- SolidCraft is inspiration only;
- Qt comes from FreeCAD's `PySide`;
- nothing touches FreeCAD off the Qt main thread.

S3. **ACP client.**
- ACP protocol v1, the stable version. v2 is in Preview since 2026-11-20 and stays out of this phase.
- Transport: newline-delimited JSON-RPC 2.0 over the agent process's stdin and stdout. It is hand-written with the stdlib; the official Python SDK needs pydantic.
- `initialize` sends `protocolVersion: 1`. If the agent answers with another version, the client closes the connection and tells the user.
- The client advertises no `fs` or `terminal` capabilities, so the agent uses its own.
- `session/new` sends the cwd and the MaxFCAgent MCP server as a stdio entry:
  - the command is an absolute path to the host `python3`, running `mcp/maxfcagent_mcp.py`;
  - `MAXFCAGENT_BRIDGE_FILE` points to the running GUI bridge's file.
- The client supports `session/prompt` and its `stopReason`, `session/cancel`, and streamed `session/update` notifications.
- `session/request_permission` goes to a UI callback (S6).
- An Agent→Client request for a method the client doesn't implement gets `-32601`.
- If the agent exits or sends a malformed line, the user sees an error and FreeCAD does not crash.

S4. **Agents.** The user chose "Solo Claude (Recomendado)": "Criterio de salida con claude-agent-acp. Los demás se pueden configurar a mano, pero no se prueban."
- The agent launch command is a user preference.
- The default is `claude-agent-acp` (`@agentclientprotocol/claude-agent-acp`).

S5. **Chat dock.**
- A command and a menu entry open a dock widget.
- Opening the chat starts the bridge if it is not already running.
- The dock shows:
  - the user's messages;
  - streamed agent messages;
  - each tool call and its status;
  - errors.
- Send transmits a prompt.
- Stop sends `session/cancel`.
- New chat starts a fresh session.
- The agent process runs through `QProcess` on the main thread.

S6. **Permissions.** The user chose "Botones en el chat para cada pedido (Recomendado)": "Muestra las opciones que ofrece el agente (permitir una vez, siempre, rechazar) y responde con tu elección."
- Stopping the turn answers every pending permission request with the `cancelled` outcome.

S7. **Undo per turn.** The user chose "Botón \"Deshacer turno\" en el chat (Recomendado)": "Ctrl+Z sigue deshaciendo de a una llamada. El chat cuenta cuántos pasos dejó el turno y los deshace juntos. Si editaste a mano en el medio, se niega. No toca el executor."

S8. **Selection context.** The user chose "Sí, adjunta en cada mensaje (Recomendado)": "Objetos y subelementos seleccionados van como contexto del prompt, así \"agrandá esta cara\" funciona."

S9. **Docs.**
- The README covers the chat and drops its stale "Phase 0 spike" status.
- A user guide explains how to set up and use the chat.
- The ADR's "one agent turn is one undo step" note points to S7.

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T1 | S3 | Writer, in parallel with T2 | `freecad/maxfcagent/acp/**`, `tests/host/test_acp_client.py`, `tests/host/fake_acp_agent.py` | `fd265ba` |
| T2 | S7 (tracking and undo, without UI) | Writer, in parallel with T1. Risk item 1: it undoes document steps | `freecad/maxfcagent/turns.py`, `freecad/maxfcagent/context.py`, `tests/freecad/test_turns.py`, `tests/freecad/run_tests.py` | `f076d0e`, fix `0bb5f8e` |
| T3 | S4, S5, S6, S8, S7 (button) | After T1 and T2. Risk item 2: permissions | `freecad/maxfcagent/chat/**`, `freecad/maxfcagent/init_gui.py`, `freecad/maxfcagent/commands.py`, `tests/host/test_chat_*.py` | `0df2386` |
| T3b | S3, S5, S6 (fix pass from L6) | Writer. Risk item 2 | `freecad/maxfcagent/chat/**`, `freecad/maxfcagent/acp/client.py`, `tests/host/test_chat_*.py`, `tests/host/test_acp_client.py` | `4f561de` |
| T4 | S9 | Writer, then parent | `README.md`, `docs/**` | `013ec55`, T3b facts in the L7 commit |
| T5 | S1 | Parent and user, on the GUI | this file | Passed, L11 |

## Log

L1: The user's request, verbatim:
- "en que estabamos?"
- Then they chose "Arrancar la Fase 3 (chat ACP)".
- Then they answered the four design questions:
  - "Botón \"Deshacer turno\" en el chat (Recomendado)";
  - "Solo Claude (Recomendado)";
  - "Botones en el chat para cada pedido (Recomendado)";
  - "Sí, adjunta en cada mensaje (Recomendado)".

L2: Research from 2026-12-14:
- ACP v1 is stable. v2 has been in Preview since 2026-11-20, and the authors advise keeping it opt-in.
- `claude-agent-acp` and `codex-acp` both serve v1 and v2.
- MCP-over-ACP (`"type": "acp"`) is a draft RFD and unstable, so we use a stdio MCP server instead.
- Repo map:
  - an MCP server spawned by any process already reaches the GUI bridge through `MAXFCAGENT_BRIDGE_FILE`;
  - `gui_bridge.start()` returns `.bridge_file`;
  - `batch` is one undo step per call, not per turn;
  - no Qt widget exists yet;
  - real GUI widgets can't be tested in CI, so GUI tests stub PySide the way `tests/host/test_gui_bridge.py` does.
- The S1 exit criterion is the parent's proposal, modelled on Phases 0 and 2.

L3: T1 landed as `fd265ba`: `freecad/maxfcagent/acp/client.py` (`AcpClient`, `AcpListener`, `maxfcagent_mcp_server`) plus 35 tests (31 unit, 4 end-to-end against `tests/host/fake_acp_agent.py`).
- Worker RED: all 35 failed against a skeleton. GREEN: 35 OK; host suite 182 OK. Parent re-ran the 35 and read back the client.
- ACP v1 details verified by the worker: stdio MCP entries carry no `type`; the permission outcome is nested (`{"outcome": {"outcome": "selected", "optionId": ...}}`); capabilities are sent as explicit `false`.
- Malformed agent lines are reported and the client keeps going; only an error response or `connection_closed` fails pending requests.
- Follow-up for T3: v1 `$/cancel_request` (the agent withdrawing a permission request) is ignored, so a withdrawn request's buttons would stay visible.
- Native assess: medium, review not due (under budget). Risk: none (new files; no existing behavior touched).
- Slice boundary: the branch passed ~400 authored lines with T1 (1066 lines across 2 commits); delivery shape is chosen when publishing.

L4: T2 landed as `f076d0e`: `freecad/maxfcagent/turns.py` (`begin`, `end`, `undo_turn`, `TurnError`) and a `context.user_edits` counter that `report()` never clears. `executor.py` is unchanged.
- Worker RED: 29 errors against a stub. GREEN: FreeCAD 196 OK, host 182 OK.
- FreeCAD 26.3 facts:
  - a transaction opens at its first change;
  - an aborted transaction fires no commit;
  - undo and redo fire only `slotUndoDocument`/`slotRedoDocument`;
  - only 20 undo steps are kept (`MaxUndoSize`), so a longer turn is refused;
  - a second `openTransaction` commits the open one first.
- Native review (risk, reliability) approved. Advisories:
  - the agent's redo isn't tracked (R1-001, R3-001); unreachable, since no agent-facing redo tool exists; if one is added, turns.py must count it;
  - a partial undo if `doc.undo()` raises midway (R1-002);
  - the 20-step test hardcodes the default (R3-002);
  - a hand edit to an untouched document is untested (R3-003).
- Independent verify: S7 clauses 1, 2 and 4 PASS; clause 3 FAIL (P1). When the user had an uncommitted transaction at turn start and the agent called `document.undo`, FreeCAD committed the user's transaction, the turn counted it as its own step and popped it, and `undo_turn` succeeded. The user's object was lost. Also P3: a document closed during the turn was silently skipped.

L5: Fix `0bb5f8e`:
- only commits of transactions the registry opened count as turn steps;
- a document closed during the turn makes `undo_turn` refuse.
- Parent RED: 3 new tests failed (P1, a pending user transaction committed by the agent counted as the turn's, closed during the turn). GREEN: FreeCAD 199 OK, host 182 OK.
- Native review (risk, reliability) approved. Advisories:
  - the closed-document test doesn't assert `end()`'s return value or that the other documents are untouched (R3-001);
  - a stale `opening` entry after an aborted agent transaction could count a later foreign commit (R3-002). This is unreachable without a hand edit during the turn, which already refuses.
- Risk: item 1, handled by its own commits, the independent verify and native review.

L6: T3 landed as `0df2386`: `chat/controller.py` (a Qt-free `ChatController`), `chat/dock.py` (`ChatDock`, `QProcessTransport`), and the `MaxFCAgent_OpenChat` command (menu MaxFCAgent > Agent chat; preference `Mod/MaxFCAgent/AgentCommand`).
- Worker RED: 46 errors against the skeletons. GREEN: 54 chat tests OK; host 236 OK.

Native review (risk, resilience, reliability) approved. Independent verify: S4, S5, S7 (button) and S8 met. S6 met, except that the permission label renders HTML. No path sends `selected` without a click, and `turns.begin` is always paired with exactly one `end`.

The T3b fix pass covers:
- (a) R1-001 / verify finding 1: the permission label renders the agent's title as rich text, which could hide what the user approves. Make it plain text. Option buttons must show `&` literally (verify finding 8).
- (b) R3-001 / R4-001: the transport's `QProcess` is released inside its own signal emission (on exit and on version mismatch). This is a crash risk, and S3 says FreeCAD must not crash. Keep it alive until control returns to the event loop.
- (c) R3-002 and the L3 follow-up: when the agent withdraws a permission request with `$/cancel_request`, remove its buttons.
- (d) Verify finding 2: a permission request still pending when the turn ends is answered `cancelled`.
- (e) Verify finding 3: a permission request outside a turn is answered `cancelled` at once, with a note in the transcript.
- (f) Verify finding 4: a permission request reusing a pending id is rejected.
- (g) Verify finding 5: `respond_permission` returns False when the write failed, so the transcript doesn't say "You chose".
- (h) R4-002: coalesce transcript redraws, because every chunk re-renders the whole HTML on the main thread that also runs the agent's tool calls.
- (i) Add the verifier's regression tests.

Accepted, not fixed:
- `shlex` POSIX mode on Windows paths (R3-003): Linux is the only target exercised.
- R3-004 is already guarded by the client (`-32602`).
- Missing failure-path tests (R3-005).
- The test helper import (R3-006).
- Existing installs get no toolbar button; the menu works (verify finding 6).
- Hiding the dock keeps the agent running, which is intended (verify finding 7).

L7: T3b landed as `4f561de` and covers L6 (a)-(i).
- Worker RED: 15 failures and 3 errors across the three modules. GREEN: 112 tests in those modules; host 259 OK.
- ACP v1 `$/cancel_request` is a notification with `{requestId}`. The receiver must still answer the original request, so a withdrawn permission is answered `cancelled`.
- Native review (risk, resilience, reliability) approved. Advisories, accepted because they are unreachable today:
  - `terminate()` is no longer idempotent (R3-001); the controller never calls it twice.
  - The non-signal terminate path has no ordering test (R3-002).
  - The "cancelled outside a turn" note shows even when the write failed (R4-001); the connection error is shown too.
- Independent verify: all of (a)-(i) met. With the new tests copied onto the parent commit, 16 fail, so every item has a test that failed before the fix. The verifier's 18 own probes pass. Advisories:
  - New chat or close during a turn doesn't answer pending requests, but the process is terminated anyway.
  - The JSON `true` id collides with `1`.
  - Real Qt was exercised only through stubs, so T5 must confirm it.
- The verifier's 18 probes were not added to the suite: each rule already has its own test.
- Risk: item 2, handled by its own commit, the independent verify and native review.

L8: T4 docs landed as `013ec55`: the `docs/chat.md` guide, the README status and chat section, and the ADR note pointing to S7. After T3b, the guide's permissions section gained the cancel-on-turn-end, outside-a-turn, withdrawn and plain-text facts.
- The writer flagged statements not derived from code; the parent confirmed them: the Claude login requirement, and FreeCAD's undo-limit preference path. The option names and the example phrase are only illustrative.

L9: T5, first GUI attempt (2026-12-14). The chat opened and reported "Session ready.", then:
- "MCP server "maxfcagent" failed to start". Cause: the AppImage's AppRun exports PYTHONHOME for FreeCAD's Python 3.13, the agent passes it to the MCP server, and the host python3 (3.14) cannot start with it. Fixed in `744977e`: the MCP entry runs `python3 -E`, which ignores all PYTHON* variables. Parent RED: 3 tests, including an entry started with a bogus PYTHONHOME that wrote nothing. GREEN: host 260 OK. The fake agent now requires only the command and the script to be absolute; v1 doesn't require absolute args. Native assess: medium, review not due.
- "session/prompt failed: Authentication required (-32000)". Cause: `tools/freecad-dev.py` sets HOME to a test profile, so Claude can't find the user's login. From a terminal, `claude-agent-acp` works with or without the AppImage PYTHONHOME (`authMethods: []`). This is not a product bug; a normal FreeCAD keeps the real HOME.
- Retry plan: reopen `freecad-dev.py`, set `AgentCommand` to `env HOME=/home/max claude-agent-acp` from the Python console, then send the P1 prompt.
- The user paused the session here ("dejamos aca"). T5 is pending. Nothing has been pushed.

L10: The user asked to run MaxFCAgent in their installed FreeCAD instead of the dev profile ("porque no hacemos un link para que MaxFCAgent funcione en el Freecad que tengo instalado?") and chose "Solo 26.3".
- The parent created `/home/max/.local/share/FreeCAD/v26-3/Mod/MaxFCAgent`, a symlink to the repo checkout. It sits next to the existing `FrameForge` link to MaxProFrame. To undo it, remove the symlink.
- T5 then runs in `~/AppImages/freecad.appimage` (26.3) with the real HOME. Claude's login works, and `AgentCommand` stays empty, so the default `claude-agent-acp` is used.

L11: T5 (S1) passed in the installed FreeCAD 26.3 (`~/AppImages/freecad.appimage`, via the L10 link).
- The chat started `/home/max/.local/bin/claude-agent-acp` in /home/max and reported "Session ready.", and the maxfcagent MCP server started.
- From the P1 prompt, Claude built the mounting plate in a new document `MountingPlate`:
  - a sketch with a 100×60 rectangle and four Ø6 circles at 10 mm from the edges, 0 DoF;
  - a pad of 8;
  - an R5 fillet on the four vertical edges.
- `inspect_document` matched the hand calculation: 47095.22 mm³ before the fillet and 46923.54 mm³ after.
- Every permission was answered by the user's click. "Yes, and don't ask again" options were offered and used.
- The user checked the part visually and tested "Deshacer turno" and Ctrl+Z/redo: "todo ok".
- The S1 exit criterion is met.
