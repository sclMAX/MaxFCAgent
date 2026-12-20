# Security follow-ups: close the known limits left by security-hardening

Close the follow-ups and "Known limits" that PR #114 (`odd/tasks/security-hardening.md` L12, `docs/security.md`) left open.
Branch `feat/security-followups` from main `9ffe926`.

## Specs

The user reviewed the table "Seguimientos de seguridad" and chose "Las 9" rows. Each row's text is quoted verbatim.

- S1 (state): "Carpetas de estado escribibles (hooks/settings que corren fuera del sandbox)". Proposed fix: "montar settings/hooks de cada proveedor de solo lectura encima".
- S2 (lxd): "Sockets LXD/Incus no ocultos". Proposed fix: "sumar rutas a SYSTEM_SOCKET_*".
- S3 (creds): "Otras credenciales (.npmrc, .pypirc, .netrc, .git-credentials, keyrings, perfiles de navegador)". Proposed fix: "ampliar HIDDEN_DIRS/archivos".
- S4 (x11): "Socket abstracto de X11 + cookie de Xauthority". Proposed fix: "ocultar la cookie; el socket abstracto exige otro namespace de red".
- S5 (preflight): "Chequeo previo de bwrap en el hilo de la UI en cada chat". Proposed fix: "cache por proceso".
- S6 (small): "Detalles: test de symlink sin skip de userns, _shown_folder, carpeta con pathsep descartada en silencio, test de fuentes condicional".
- S7 (toctou): "Carrera (TOCTOU) en escrituras in-place vía symlink". Proposed fix: "openat/O_NOFOLLOW en todo".
- S8 (win): "Windows: allowlist de entorno y commonpath entre unidades". Noted: "sin máquina Windows para validar".
- S9 (design): "settingSources vacío / modo de Codex cambiable / comando custom". Noted: "Decisiones tuyas de diseño"; each needs a user decision before any change.

- S10 (claude connectors): the GUI check (L7) found Claude in the chat sees the claude.ai "Claude Docs" connector tools (create, update, delete cloud docs) and claude-agent-acp runs with permissionMode 'bypassPermissions'. The user chose "Meterlo en este PR": "Investigo y lo cierro acá mismo antes del PR; más grande y requiere otra review." Refined after T9 research.

Each spec is refined after exploration and the user's decisions; the quoted text stays verbatim.

Decisions (L2) and refinements:

- S1a: The user chose "Solo lectura sobre lo que existe (Recomendado)": "Monta esos archivos y carpetas de solo lectura encima de la carpeta escribible. Login y sesiones siguen funcionando. Límite: si un archivo no existe, el agente lo puede crear; queda documentado."
  - Per provider, the existing config/hook/plugin/instruction paths inside its writable state dirs are bound read-only on top (credentials and session state stay writable). Candidates from T1: claude `settings.json`, `settings.local.json`, `hooks`, `plugins`, `agents`, `commands`, `skills`, `output-styles`, `CLAUDE.md`; codex `config.toml`, `hooks.json`, `plugins`, `packages`, `rules`, `AGENTS.md`; gemini/antigravity `settings.json`, `settings.json.bak`, `config`, `extensions`, `commands`, `GEMINI.md`, `antigravity-cli`.
  - A missing path is not created; that limit goes to "Known limits".
- S2a: hide `/var/lib/lxd`, `/var/snap/lxd/common/lxd`, `/var/lib/incus`, `/run/lxd`, `/run/incus` (dirs) and their `unix.socket` files, when they exist.
- S3a: hidden files `~/.npmrc`, `~/.pypirc`, `~/.netrc`, `~/.git-credentials`; hidden dirs `~/.local/share/keyrings`, `~/.password-store`, `~/.mozilla`, `~/.thunderbird`, `~/.config/google-chrome`, `~/.config/chromium`, `~/.config/BraveSoftware`, `~/.var/app` browser profiles.
- S4a: hide `~/.Xauthority` and the file `$XAUTHORITY` names; the abstract X11 socket stays a documented limit (the agent needs the host network).
- S5a: cache only a successful preflight, per process and per bwrap path; a failure is re-checked next time.
- S7a: Python writers write through the existing atomic temp path; the final placement opens the target's parent with `O_NOFOLLOW` component by component and places the file relative to that directory fd. FreeCAD (C++) writers write to a private temp folder first where FreeCAD allows it; whatever cannot be covered is named in "Known limits".
- S8a: `commonpath` across drives means "not inside" (no `ValueError`); the env allowlist adds Windows' own names (`SYSTEMROOT`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `TEMP`, `TMP`, `COMSPEC`, `PATHEXT`, `WINDIR`, `PROGRAMDATA`, `PROGRAMFILES*`, `SYSTEMDRIVE`) case-insensitively on Windows only. Tested by simulation; no Windows run.
- S9a: The user chose "Dejarlo vacío (Recomendado)" for Claude's `settingSources`: "Ningún hook tuyo corre en el chat; las herramientas ya están limitadas a Read/Glob/Grep/Web + MCP. Solo se documenta mejor."
- S9b: The user chose "Bloquearlo en read-only + corregir la doc (Recomendado)": "El controller rechaza cualquier cambio de modo de Codex fuera de read-only, aunque más adelante aparezca un selector."
- S9c: The user chose "Aviso al iniciar (Recomendado)" for the custom command: "El chat muestra una línea: "comando custom: sus herramientas no están limitadas, solo el sandbox". Y si el sandbox está apagado, lo dice también."

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1-S9 | explore (done, handoff in L3) | - |
| T2 | S1, S9 | ask (done, L2) | - |
| T3 | S1-S5, S6 (symlink test) | worker A: `chat/sandbox.py`, `tests/host/test_sandbox.py` | c3b07e0 |
| T4 | S6 (dock, preference page, font test) | inline | 15f652b, fe7f03d |
| T5 | S7, S8 (`material.py` commonpath) | worker B: `tools/safe_write.py` and the in-place writer tools | a9b1154 |
| T6 | S8 (`path_policy._inside`, env allowlist) | inline | 15f652b |
| T7 | S9 | inline: Codex mode lock, custom-command notice | 15f652b |
| T9 | S10 | explore + inline `providers.session_meta`; GUI check | a6a75c7 |
| T8 | all (advisories f4f3328, docs f62a85f) | inline docs (`docs/security.md`, `docs/chat.md`), verify, native review, PR | |

## Log

- L1: User request, verbatim: "revisemos el 1" (item 1 = security follow-ups). Then picked "Todo lo marcado "hacer" (recomendado)", and on the clarification about the 9 selected table rows picked "Las 9".
- L2: Design decisions through ask_user_question, recorded as S1a, S9a, S9b and S9c.
- L3: T1 explore facts: dock has no mode picker (only model and thought level); `_preflight` runs on the GUI thread from `ChatController.start`; `~/.Xauthority` exists and is readable in the sandbox; `XDG_RUNTIME_DIR` is already a tmpfs; `/tmp` is private; no LXD/Incus on this machine; in-place writers: `document.save`, `techdraw_export`, `spreadsheet_io`, `cam_check`, `fem_results`, `material`, `model_io` (only `cam_post` uses `O_NOFOLLOW`).
- L4: T3 (worker A) c3b07e0: sandbox tests 38 OK incl. real bwrap. T4/T6/T7 inline 15f652b with es/pt translations and docs/security.md (S7 text pending T5). Host suite 838 OK. Slice boundary: past ~400 authored lines after 15f652b; T5 goes in its own commit (risk item 2).
- L5: T5 (worker B) a9b1154: `safe_write.open_folder` walks below the allowed folder with O_NOFOLLOW dir fds; exporters write into a private mkdtemp folder, then the file is placed through the opened folder. Residual: document.save and the Materials manager's C++ save write by path; pre-existing in-folder symlinks are followed; Windows falls back to paths. FreeCAD suite 1756 OK, skipped=0; host 838 OK. test_cam_post spies adapted to dir_fd (same assertions).
- L6: Native review review-d8942317417ed9c9 (9ffe926..HEAD, escalated item 2, lenses risk/resilience/reliability): one correction R3-001 (Windows: temp fd open while renaming) fixed in 58457c3 (validator approved), authority burned. Advisories R4-001, R3-003, R3-004 go to one advisory round (worker); R1-001, R3-002/R4-002, R4-003 documented in Known limits; R3-005 accepted (generic no-data message).
- L7: Verify (all S#): no change-caused bypass. Pre-existing: an allowed folder nested in another writable allowed folder can be replaced by a symlink (documented). docs/chat.md updated. GUI check: real Claude and Codex start under bwrap with settings read-only, settings.json/config.toml md5 unchanged. New: claude.ai connector tools visible and bypassPermissions (S10).
- L8: T9 research: bypassPermissions comes from the user's ~/.claude/settings.json permissions.defaultMode, which claude-agent-acp's SettingsManager reads regardless of settingSources; a `_meta` permissionMode is overwritten. User chose "MCP de MaxFCAgent + lectura/web preaprobados (Recomendado)": "Las herramientas de FreeCAD, Read/Glob/Grep y WebSearch/WebFetch corren sin preguntar, como hoy. Cualquier otra cosa que aparezca pide permiso en el chat." Options: allowDangerouslySkipPermissions false, strictMcpConfig true, settings.disableClaudeAiConnectors true, allowedTools [mcp__maxfcagent + CLAUDE_TOOLS].
- L9: S10 GUI check (real Claude, sandbox): tools = Glob, Grep, Read, WebFetch, WebSearch + 4 mcp__maxfcagent (no claude_ai connectors); currentModeId default, availableModes default/acceptEdits/plan/auto (stderr: "Ignoring permission mode bypassPermissions: not available in this session."); find_commands ran with no permission request; the CLAUDE_SDK_CAN_USE_TOOL_SHADOWED warning names exactly the allowedTools list (expected). settings.json md5 d441fbed894f879b9a24d2ed34e8eae6, same as before the first GUI check. Advisory: Claude still offers `auto` mode; the dock has no mode picker.
- L10: Advisory round f4f3328 (R4-001 disk errors, R3-003 unreadable folder, R3-004 font test outside allowed folders): FreeCAD 1759 OK skipped=0, host 838 OK. Native review review-9ec7d7ec11f7434a of 58457c3..f4f3328 (escalated item 2) approved, burned. Open follow-ups: R3-101 (the 0o300 test would fail as root; CI runs as the runner user), R3-102/R4-S1 (name the system temp folder when staging there fails), Claude `auto` mode not locked (no picker in the dock), verify V4 Codex lock keys on category only.
