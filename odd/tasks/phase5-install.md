# Phase 5, first pass: installation ready for users

This pass is on branch `feat/phase5-install`, which starts from `main` at `806d10e`. It removes the host `python3` requirement and installs the chat agent from the panel. It also researches a direct-API mode; that part is research only.

## Specs

S1. **Phase 5 scope.** Asked "¿Qué entra en la primera tanda de "instalación lista para usuarios"?", the user selected:
- "MCP por HTTP dentro de FreeCAD (sin python3)": "Servir las herramientas desde el bridge; el usuario no necesita Python del sistema. Primero una prueba con Claude, Codex y Antigravity."
- "Instalar el agente desde el panel": "Usar el registro oficial ACP: binario verificado cuando existe, npx si no (requiere Node)."

S2. **Direct API.** Asked "¿Sumamos también un modo de API directa con clave (incluido Ollama local), como la mayoría de los addons?", the user chose "Sí, investigarlo para la Fase 5": "Implica escribir un agente propio dentro del addon; es un bloque grande." This pass researches it and writes a design note. It writes no implementation.

S3. **Background question, verbatim:** "un usuario instala MaxFCAgent en su freecad, debe instalar algo mas para poder usarlo?" Today the answer is: host `python3` >= 3.10 on PATH for the MCP server, an ACP agent (for Claude, Node >= 22 and `@agentclientprotocol/claude-agent-acp`), and the agent's login.

S4. **Research basis (L1):**
- freecad-ai serves MCP over HTTP from inside FreeCAD.
- The ACP registry (https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json, FORMAT.md) lists agents as `binary` (with sha256), `npx` or `uvx`. `claude-acp` has macOS and Linux binaries; `codex-acp` is npx only.
- In the 2026-12-14/15 probes, the agents advertised these `mcpCapabilities`: claude-agent-acp `{http, sse}`, codex-acp `{http}`, agy `{http}`.

S5. **T4 decisions, verbatim.**
- Asked "¿Qué agentes ofrece el panel para instalar?", the user chose "Una lista corta (Recomendado)": "Claude, Codex, Gemini y Antigravity, más tu comando propio. Menos opciones para probar y documentar."
- Asked "¿Cuándo descarga el panel un agente?", the user chose "Solo cuando aprieto "Instalar" (Recomendado)": "Muestra qué va a bajar, de dónde y cuánto pesa; verifica el sha256 antes de ejecutar."

S6. **ACP registry facts.** Read 2026-12-15 from https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json (version 1.0.0, 46 agents):
- `claude-acp` 0.118.0: binary for darwin and linux (aarch64 and x86_64, plus musl), and npx.
- `codex-acp` 2.16.0: npx only.
- `gemini` 0.73.0: npx only.
- `antigravity-acp` 1.5.29: binary for darwin, linux and windows (aarch64 and x86_64).

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T1 | S1, S4 | Spike, writer: give each of Claude, Codex and Antigravity an HTTP MCP server through ACP `session/new` and observe that it calls a tool. Scratch code in /tmp; a report only. | `odd/spikes/phase5-http-mcp.md` | 870d664 |
| T2 | S2 | Research, explorer: direct-API mode (providers, Ollama, the agent loop over the existing tool registry, credentials, how freecad-ai does it). The parent writes the note. | `odd/spikes/phase5-direct-api.md` | 59ab43a |
| T3 | S1, S3 | Writer: serve MCP over HTTP from the in-FreeCAD bridge, with a per-session secret, and pass it to agents that advertise `mcpCapabilities.http`. Fall back to stdio and host `python3` otherwise. Follows the L3 and spike recommendation. Risk item 2 (a local server executing tools): independent verify plus escalated native review. | `freecad/maxfcagent/mcp_http.py`, `mcp/maxfcagent_mcp.py`, `freecad/maxfcagent/bridge.py`, `freecad/maxfcagent/bridge_core.py`, `freecad/maxfcagent/gui_bridge.py`, `freecad/maxfcagent/acp/client.py`, `freecad/maxfcagent/chat/controller.py`, `tests/host/test_mcp_http.py`, `tests/host/test_mcp_server.py`, `tests/host/test_acp_client.py`, `tests/host/test_chat_controller.py`, `tests/host/test_gui_bridge.py`, `tests/host/test_bridge_core.py`, `tests/host/fake_acp_agent.py`, `tests/host/chat_test_support.py`, `tests/freecad/test_mcp_http.py` | |
| T3b | S1 | Parent, inline: the transcript `command` also for Codex (`mcp.maxfcagent.call_command`, `rawInput.arguments.command`) and Antigravity ("MCP Tool call_command", `rawInput.Arguments.command`) | `freecad/maxfcagent/chat/controller.py`, `tests/host/test_chat_controller.py` | eb6fa8e |
| T4 | S1, S3, S5, S6 | Writer: install the four agents from the panel through the ACP registry, only on an explicit Install with what, where and size shown. A binary is sha256-verified and safely extracted into FreeCAD's user data dir; npx needs Node, and its absence is explained, never installed. Risk items 2 and 5: independent verify plus escalated native review. | `freecad/maxfcagent/chat/agents.py`, `freecad/maxfcagent/chat/install_dialog.py`, `freecad/maxfcagent/chat/providers.py`, `freecad/maxfcagent/chat/topbar.py`, `freecad/maxfcagent/chat/dock.py`, `tests/host/test_agents.py`, `tests/host/test_providers.py`, `tests/host/test_topbar.py`, `tests/host/test_chat_dock.py`, `tests/host/fixtures/acp_registry/**` | |
| T5 | S1, S3 | Docs, plus a GUI test with the user on a profile without host python3 | `docs/**`, `README.md` | |

## Log

L1: The user asked what else a user must install, how claude-agent-acp is installed, and then: "Primero investiga como hacen otros addons". An explorer researched other projects and the parent relayed the findings:
- freecad-ai (stdlib, direct API to 27 providers, MCP over HTTP inside FreeCAD);
- neka-nat/freecad-mcp (needs uv and Python 3.12);
- gencad and freecad-agent (Addon Manager, direct API or Ollama);
- Zed together with the ACP registry (binary or npx installs, with the agent owning its login);
- the Addon Manager's pip and interpreter mechanics (it does not install Node or uv).
Nobody has a diagnostic UI. The user then chose S1 and S2.

L2: T2 is done. The explorer's direct-API research is in `odd/spikes/phase5-direct-api.md`.
- **Recommended:** an OpenAI-compatible client first, plugged in as an in-process fake ACP transport so the controller stays unchanged.
- **Credentials:** env:, file: and cmd: sources.
- **Size:** about 1.0k to 1.4k lines in ~6 tasks.
- Three open questions for the user.

L3: T1 spike passed (`odd/spikes/phase5-http-mcp.md`). Claude, Codex and Antigravity each connected to a stdlib HTTP MCP server passed as `{"type":"http", name, url, headers:[Authorization: Bearer]}` in ACP `session/new`, called `spike_echo` and answered "SPIKE-OK:hello". Timings: 7.1 s, 18.1 s and 25.8 s.
- **What the server needs:**
  - Plain JSON responses are enough (no SSE).
  - Notifications get 202. GET may get 405, and DELETE 200.
  - The `Mcp-Session-Id` is echoed back.
  - No agent sends an Origin header.
- **Protocol:** Claude and Antigravity probe `server/discover` (MCP 2026-07-28) first, then fall back to `initialize` after an HTTP 200 carrying JSON-RPC -32601. They accept our `2025-06-18`.
- **Wrong token:** the server answers 401 and `session/new` still succeeds. The failure shows only as chat text.
- **Tool-call shapes per agent:**
  - Claude: title `mcp__<server>__<tool>`.
  - Codex: title `mcp.<server>.<tool>`, rawInput `{server, tool, arguments}`.
  - Antigravity: title "MCP Tool <tool>", rawInput `{ServerName, ToolName, Arguments}`.
  - So the transcript's `command` extraction (controller, title equal to `mcp__maxfcagent__call_command`) misses Codex and Antigravity. That is a separate small fix, T3b.
- **No ACP permission request before MCP calls:** Claude's session defaulted to bypassPermissions, and Codex auto-approved through its "Guardian Review".
- **Cleanup:** the parent removed the /tmp scratch. A harmless schema cache that Antigravity created is left at `~/.gemini/antigravity-cli/mcp/spike/`, because a recursive delete in home is blocked by the safety policy; the user is told.

L4: T3b is done (`eb6fa8e`). The transcript `command` is now read from Codex rawInput `{server, tool, arguments}` and Antigravity rawInput `{ServerName, ToolName, Arguments}`, server `maxfcagent` only, as well as from Claude's title. RED: the new test failed with commands None. GREEN: host suite OK.

L5: The T3 writer finished; the implementation is commit `7eb001d` (base `160ae1d`).
- **Server:** `freecad/maxfcagent/mcp_http.py`, stdlib ThreadingHTTPServer on 127.0.0.1 and an ephemeral port, path /mcp.
  - Responses: JSON; 202 for notifications; -32601 for `server/discover`.
  - Refusals: 401 for a missing or wrong Bearer (hmac.compare_digest); 403 when an Origin is present or the Host is foreign; 413 above 4 MiB; 411 without Content-Length.
  - The secret comes from `secrets.token_urlsafe(32)` and lives in memory only.
  - It reuses `mcp/maxfcagent_mcp.py`'s handler and BridgeClient, so tool calls follow the same bridge path as stdio.
- **Controller:** it chooses http in `on_initialized` when `mcpCapabilities.http is True`, and falls back to stdio on bind failure with an info line. It exposes `mcp_transport`, and `_drop_process` stops the server.
- **RED to GREEN:**
  - test_mcp_http and test_acp_client failed at import, then passed (19 and 58 OK);
  - test_chat_controller had 9 errors and 1 failure, then passed (134 OK).
- **Results:** host suite 533 OK; FreeCAD suite 240 OK. The parent re-ran both.
- **Real Claude smoke run:** `mcp_transport=http`, `mcp__maxfcagent__inspect_document` completed, the secret was not in the transcript, and the port was released after close.
- **Known gaps:**
  - no socket timeout for idle connections;
  - the BridgeClient's error text uses stdio wording;
  - the python3 error now appears after `initialize`.
- **Next:** independent verify (item 2), then escalated native review of `7eb001d`.

L6: The independent verify of `7eb001d` passed S1 and S3, and every auth, Origin, Host, body, path, method and bind rule it attacked.
- **D1 (medium, security), fixed:** `stop()` left open keep-alive connections able to reach the bridge. Repro: POST, stop(), then POST on the same connection gave 200.
- **D2 (advisory), fixed:** idle connections never timed out.
- **D3 (advisory), fixed:** an early disconnect wrote a traceback to stderr, which is FreeCAD's report view.
- **Fixes (`a9c3553`):**
  - a `stopped` flag answers 503 before Host and auth;
  - `_Handler.timeout = IDLE_TIMEOUT = 120` s, longer than the agents' keep-alive (Node undici 4 s, Go and hyper 90 s);
  - `_Server.handle_error` is silent.
- **RED:** the D1 test got 200; the D2 test found the timeout None; the D3 test caught a traceback on stderr. **GREEN:** test_mcp_http 23 OK, host suite OK, FreeCAD suite 240 OK.
- **Next:** escalated native review of `160ae1d..a9c3553`.

L7: The escalated native review of `160ae1d..d38c8c7` (lenses risk, resilience and reliability; 3 reviewer runs) **approved**; lineage `review-cadda32c74711cae`, authority burned. It left 6 non-blocking advisories:
- **R1-001 (risk, WARNING):** stop() was checked only before the body read.
- **R3-001 (reliability) and R4-001 (resilience), WARNING:** `handle_error` swallowed every exception, so an internal error was invisible on both sides.
- **R3-002 (reliability, WARNING):** the python3 error comes after `initialize`. This is the known gap from L5, accepted.
- **R3-003 (reliability, SUGGESTION):** no test for a non-OSError HTTP start failure.
- **R4-002 (resilience, WARNING):** only an OSError fell back to stdio, against T3's "fall back otherwise".

Follow-up `002899f` fixes R1-001, R3-001/R4-001, R4-002 and R3-003:
- the stopped flag is checked again after the body is read (503);
- an exception from `respond` returns JSON-RPC -32603 and writes one stderr line with its type and message, never the secret;
- `handle_error` is silent only for ConnectionError and TimeoutError;
- any exception from `mcp_http.start` falls back to stdio with the info line.

RED: 1 failure and 2 errors in the three new tests. GREEN: host suite OK; FreeCAD suite 240 OK.

L8: The user chose S5 (a short list; install only on an explicit Install). The parent read the registry (S6). T4 was planned with the surfaces above.

L9: The T4 writer finished; the implementation is commit `ca79b2b` (base `7a0be35`).
- **`chat/agents.py`:** the curated registry client. It fetches the registry over HTTPS only, with size and timeout caps.
  - Choosing the platform and plan: musl-aware platform detection; a plan with no network I/O that prefers a binary with a sha256 and falls back to npx.
  - Probe: a HEAD request for the size, and npm's `engines.node`.
  - Download and unpack: streaming sha256 and a size cap; the sha256 is verified before unpacking. The unpack refuses absolute paths, `..`, drive letters, devices and duplicates, re-checks every link with realpath, copies hard links, and caps the unpacked size.
  - Finish: it writes a manifest and moves the folder into place with an atomic rename. No partial folder is left on failure or cancel, and the installer never runs what it downloads.
- **`chat/install_dialog.py`:** shows what, from where, the size, the sha256 and the destination. Install and Cancel, with a worker thread and a queue polled from the GUI. Node guidance for npx agents.
- **`providers.py`:** resolves PATH first, then the MaxFCAgent install, then Claude's npx fallback. Gemini is offered once installed.
- **Top bar and dock:** "<Agent> — install…" entries open the dialog, which selects the agent after success.
- **Design note:** for npx agents (Codex, Gemini), Install writes only a manifest pinning `package@version`.
- **RED to GREEN:** the provider, topbar and dock tests failed (missing parameters and modules) and test_agents had 3 failures, then all passed.
- **Results:** host suite 607 OK; FreeCAD suite 240 OK. The parent re-ran both.
- **Real check:** antigravity-acp 1.5.29 for linux-x86_64 (117 MB tar.gz, 7.9 s, sha256 verified, 339 MB unpacked) answered an ACP `initialize`. Scratch removed.
- **Known gaps:**
  - opening the dialog fetches metadata (registry, HEAD, npm) and runs the user's `node --version`;
  - `.partial-*` folders can remain after a crash;
  - sizes show MiB labelled "MB".
- **Next:** independent verify (items 2 and 5).

L10: The independent verify of `ca79b2b` ran 73 crafted archive and registry cases.
- **Passed:** S1, S3, S5a and S6. It found no escape on Linux. The sha256 is checked before any unpacking (0 unpack calls on a mismatch). Nothing executes before Install.
- **Defects:**
  - **D1 (medium, security, Windows):** a drive in a later path segment (`x/D:evil`) escapes through `ntpath.join`.
  - **D2 (medium):** cancel is ignored on a slow download, because each read blocks for 64 KiB with a per-read timeout only.
  - **D3 (S5b gap):** npx agents show no size.
  - **D4 (low):** a version folder without a manifest blocks reinstall.
  - **D5 (low):** a TypeError instead of an AgentError for an escaping cmd in a hand-built plan.
- **Advisories:**
  - a trailing "\n" is accepted by the `^…$` patterns;
  - npm dist-tags pass the pin;
  - Claude counts as installed through unversioned npx, so the binary install is never offered while Node is present.
- **Next:** a fix writer for D1-D5, the fullmatch patterns and refusing dist-tags.

L11: Fixes for the T4 verify findings (`f093398`).
- **D1:** segments containing `:` or ending in a dot or space are refused, and every file or folder must resolve inside the install tree before it is written.
- **D2:** downloads use `read1`, so cancel is checked after each piece, with an overall deadline of 600 s plus 1 s per 32 KiB.
- **D3:** the npx size comes from npm's `dist.unpackedSize` and is labelled as the package only.
- **D4:** stale `.partial-*` folders are removed, and a version folder without a valid manifest is replaced; a valid install is never touched.
- **D5:** an AgentError is raised for an invalid cmd.
- **Advisories:** the patterns use `fullmatch`, and npx pins require a concrete semver.
- **RED to GREEN:** test_agents went from 25 failures and 10 errors to 63 OK.
- **Results:** host suite 619 OK; FreeCAD suite 240 OK. The parent re-ran both.
- **Next:** escalated native review of `7a0be35..f093398` (items 2 and 5).

L12: Escalated native review of `7a0be35..dca0346`, items 2 and 5, lineage `review-271718dfa799ba96`, lenses risk, resilience and reliability, plus a refuter.
- **R1-001 (risk, CRITICAL, introduced):** a tar archive could chain symlinks that resolve inside when each is made (`l` -> `p/q/r/../../..` before p, q and r exist) but escape once later symlinks `p`, `q` and `r` -> `.` exist. A hard-link entry `l/<file>` was then copied through `l` outside the tree, before the final check.
- **RED:** the parent's regression test reproduced the write: the victim file outside the tree held `evil`.
- **Correction plan:** 90 lines. The correction commit is `dca0346` (63 diff lines). It copies hard links first, while no symlink exists, with destination checks (not existing, inside the tree). It then checks every symlink made so far after each new symlink.
- **GREEN:** test_agents 65 OK; host suite OK; FreeCAD suite 240 OK.
- **Validation:** a targeted validator confirmed the fix and the review approved; authority burned.
- **Non-blocking advisories:** R3-001 and R4-002 (the staging sweep removes live installs), R3-002 and R4-001 (a truncated download is reported as a sha256 mismatch), R3-003 (install dialogs are never released). A follow-up writer is fixing them.

L13: Follow-up `bf14f5e` fixes the T4 review advisories.
- **R3-001 / R4-002:** a `.partial-*` folder is removed only when the newest mtime of the folder and its direct entries is older than `STALE_PARTIAL_SECONDS` (24 h).
- **R3-002 / R4-001:** a stream shorter than the announced Content-Length raises "download was incomplete (… of … bytes) … Try again."
- **R3-003:** install dialogs get `WA_DeleteOnClose`, and the dock drops its reference on `finished`.
- **RED to GREEN:**
  - live staging folders were deleted, then kept;
  - a truncated download gave a sha256 mismatch message, then the incomplete message;
  - setAttribute was called 0 times, then once.
- **Results:** host suite 624 OK; FreeCAD suite 240 OK. Assessed medium; review not due.
- **T4 is done.**
- **Remaining:** T5 (docs, plus a GUI test with the user: install from the panel and the chat over HTTP), then the user's delivery decision.

**Branch state:** feat/phase5-install, local, not pushed, about 3.9k authored lines. The work units:
- T1 and T2 notes;
- T3b `eb6fa8e`;
- T3 `7eb001d`, `a9c3553` and `002899f`;
- T4 `ca79b2b`, `f093398`, `dca0346` and `bf14f5e`.

L14: T5 GUI test. The parent asked the user to check three things in the installed FreeCAD 26.3:
- (1) the chat with Claude, Codex and Antigravity, now over HTTP MCP;
- (2) "Gemini — install…" opening the dialog (what, from where, size, destination; the Node.js hint or Install) and the dialog's theme;
- (3) Cancel leaving nothing installed.
The user answered "Todo ok". The parent's attempt at a branch-wide native review (`806d10e..56de043`, 3.9k lines) stopped with `lens_context_budget_exceeded`; no authority was created. The high-risk slices are already reviewed (L7 T3, L12 T4). Delivery will be as chained PRs matching those slices. Docs are next.

L15: T5 docs (`e0de129`).
- **`docs/chat.md`:**
  - prerequisites: python3 only as the fallback, with the info-line text;
  - "Choose the agent": order PATH, then installed, then npx, and Gemini added;
  - a new "Install an agent" section: registry, binary with sha256 and destination, npx with Node.js guidance.
- **README:** Try it (python3 still needed for external MCP setups), the chat paragraph, and the status line now saying Phase 5 is in progress.
- **Parent correction:** "Claude, Codex and Antigravity do" advertise HTTP MCP. Gemini is unverified (S4 probed only the three).
- **T5 is done.**
- **Delivery:** chained PRs. PR #11 holds T1-T3 (`806d10e..76bf5a9`; assessed medium, review not due). PR 2 holds T4-T5 on top of it.
