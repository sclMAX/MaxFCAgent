# Security hardening: confine the agent and the MCP tools

Limit what the chat's agent process and MaxFCAgent's MCP tools can read and write, where the code allows it.
Branch `feat/security-hardening` from main `7e6a94b`.

## Specs

- S1: The user chose "Sandbox del agente (bwrap, solo Linux)". The scope is to "escritura solo en la carpeta del proyecto; el resto en solo lectura".
- S2: The user chose "Restringir las herramientas propias del agente". The scope is to "investigar si se pueden desactivar por ACP su shell y su manejo de archivos, para dejarlo solo con las MCP".
- S3: The user chose "Confinar las rutas MCP y unificar chequeos". The scope is:
  - "lecturas y escrituras solo en las carpetas permitidas";
  - "un único safe_write";
  - "document.save sin rutas relativas".
- S4: The user chose "Arreglos chicos". The scope is:
  - "carpeta de trabajo propia en vez de $HOME";
  - "filtrar el entorno";
  - "fijar la versión de Claude por npx".

- S3a: The user chose "Proyecto + lista en Preferencias (Recomendado)".
  - Allowed: "La carpeta del documento activo y la de la sesión, más las que agregues en las preferencias de MaxFCAgent".
  - Refused: "Cualquier otra ruta se rechaza con un error claro".
- S4a: The user chose "~/MaxFCAgent/<fecha-hora> (Recomendado)" as the session folder for an unsaved document, described as "Una carpeta nueva por sesión, visible y fácil de encontrar. Lo que el agente exporte queda ahí."
- S4b: The user chose "Lista blanca (Recomendado)" for the environment filter.
  - Passes: "PATH, HOME, LANG/LC_*, XDG_*, TERM, proxies y las variables propias de cada proveedor (ANTHROPIC_*, OPENAI_*, GEMINI_*/GOOGLE_*...)".
  - Everything else: "El resto no pasa."

- S2a: For Claude the user chose "MCP + leer archivos + web", described as "Agrega Read, Glob, Grep y web: puede leer cualquier cosa que tu usuario lea (sin el sandbox). Sin shell ni escritura."
- S2b: For Codex the user chose "read-only (Recomendado)", described as "Su propio sandbox no le deja escribir nada; los cambios al modelo van por MCP igual."
- S1a: For the sandbox the user chose "Activo por defecto, con opción de apagarlo (Recomendado)", described as "Escritura solo en el proyecto, las carpetas permitidas y las del propio agente; oculta ~/.ssh, ~/.gnupg y credenciales de nube/GitHub. Una preferencia lo apaga".

Refinements (not quotes; they close the review advisories of `review-9077562873fd0eb2`):
- S1/S3a/S4a: "the project folder" means the active document's folder, or the S4a session folder when the document
  is unsaved. Whether the S3a preference folders are writable inside the sandbox is decided in T5.
- S3: `document.save` rejects both relative paths and `~` paths, which have to be absolute.
- S4b: exact membership:
  - always: `PATH`, `HOME`, `LANG`, `LANGUAGE`, `LC_*`, `XDG_*`, `TERM`, and `http_proxy`, `https_proxy`, `no_proxy`,
    `all_proxy` in lower and upper case;
  - claude: `ANTHROPIC_*`, `CLAUDE_*`;
  - codex: `OPENAI_*`, `CODEX_*`;
  - gemini: `GEMINI_*`, `GOOGLE_*`;
  - antigravity: `GOOGLE_*`, `ANTIGRAVITY_*`;
  - custom command: the union of every provider's prefixes.
- S4: Claude through npx is pinned to the version of the locally installed `@agentclientprotocol/claude-agent-acp`
  (from its `package.json`). Acceptance check: the npx argv carries `@<semver>`.

Each spec is refined after T1 research and the user's design decisions; the quoted option text stays verbatim.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2 | explore (web + local): ACP agents' tool/sandbox controls; bwrap recipe for node/binary agents | |
| T2 | S3 | worker (main tree): path policy, allowed folders, one checker for every MCP file read/write, a Python preference page | e930f0a |
| T3 | S4 | worker (worktree `MaxFCAgent-t3`, branch `feat/security-t3`): session folder, environment filter, pinned npx Claude | 44e1200 (merged) |
| T3b | S3a | inline: the chat's session folder becomes an allowed folder until the session ends | f1d3e44, hardened in next commit |
| V1 | S3 | worker: fixes for the verifier's B1/B2/should-fix | ff64cfd |
| T4 | S2, S2a, S2b | worker (worktree `MaxFCAgent-t45`): Claude `_meta` tools allowlist and `settingSources: []`, Codex `INITIAL_AGENT_MODE=read-only` | 703eecb (merged) |
| T5 | S1, S1a | same worker: `chat/sandbox.py` bwrap argv, `AgentSandbox` preference (default on), CI installs bubblewrap | 703eecb (merged), 3f3b443, 6459e96 |
| T4 | S2 | (after T1) restrict the agent's own tools per provider | |
| T5 | S1 | (after T1) bwrap sandbox for the agent process | |

## Log

- L1: The user asked "Ok ahro ahablemos de seguridad, que permisos tiene el agente y en que carpetas?".
  - Explore findings (summary):
    - The agent's own tools are unrestricted: it runs as the user with the inherited environment. Its cwd is the document folder, or `~` when the document is unsaved. MaxFCAgent only relays permission requests.
    - MCP writes accept any absolute path, under two different checkers: `safe_write` and techdraw `_check_path`, which has no symlink check. `document.save` accepts `~` and relative paths.
    - The bridge and MCP HTTP listen on 127.0.0.1 with tokens.
    - The installer checks sha256 for binaries. npx agents are not hash-checked, and Claude via npx is unpinned.
  - Asked which hardening to do. The user selected all four options (S1-S4).
- L2: Local facts:
  - `bwrap` 0.13.1 is at `/usr/bin/bwrap`, and `kernel.unprivileged_userns_clone` is 1.
  - The agents run from pnpm: `claude-agent-acp` and `codex-acp` under `~/.local/share/pnpm/bin`; `agy` is at `~/.local/bin/agy`.
- L4: T1 research (explorer). No agent was run.
  - Claude (claude-agent-acp 0.100.0):
    - `session/new` `_meta.claudeCode.options` is spread into the SDK options (`dist/acp-agent.js:9107,9206-9270`).
    - `tools: []` drops every built-in tool, and our MCP servers are merged separately. Not yet proven with a real session.
    - `settingSources` can be overridden; the default is user, project and local.
    - Modes (`default`, `acceptEdits`, `plan`, `auto`) only change prompting.
    - Claude Code's own sandbox setting wraps Bash only and "isn't a security boundary" (code.claude.com/docs/en/sandboxing).
  - Codex (codex-acp 2.5.0):
    - Modes `read-only`, `workspace-write`, `agent` and `agent-full-access` are session modes and a `mode` config option.
    - The `INITIAL_AGENT_MODE` env var and the `CODEX_CONFIG` JSON env var set them.
    - Its own Landlock/seccomp sandbox applies. No verified switch disables its shell.
  - Gemini: `tools.exclude` in `settings.json`, and a sandbox only through docker or podman. Neither is proven under ACP.
  - Antigravity: nothing documented for the client.
  - The ACP spec has no client-side way to forbid an agent's internal tools.
  - bwrap design (not run):
    - `--ro-bind / /`, `--dev`, `--proc`, `--tmpfs /tmp`, `--die-with-parent`, `--new-session`, `--unshare-user,pid,ipc,uts`, no net unshare.
    - Bind writable: the project folder, the agent state dirs, and the npm/pnpm caches.
    - Read-only bind: `$XDG_RUNTIME_DIR/maxfcagent`.
    - `--clearenv --setenv` for the allowlist.
    - Prior art: anthropics/sandbox-runtime.
  - Existing state dirs: `~/.claude/`, `~/.claude.json`, `~/.codex/`, `~/.gemini/`, `~/.npm/`, `~/.local/share/claude/`, `~/.cache/{claude,claude-cli-nodejs,antigravity,pnpm}`, and the pnpm store under `~/.local/share/pnpm`.
- L5: T2 and T3 results.
  - T2 (`e930f0a`):
    - Adds `path_policy.check`, with real paths and `commonpath`. It refuses relative paths, `~` and NUL.
    - Routes every tool that opens an agent-given path through it: 13 write tools, including `document.save` and `cam.post`, and the read tools (`input_file` users, `spreadsheet.import`, `cam.job_create` template, `part.curve_net`, `object.set` file properties).
    - Adds the preference page `AllowedFoldersPage`.
    - The material `..` guard was confirmed at `material.py:347-360`.
    - The RED run wrote `plate.FCStd` into the repo root, `sub/` and `~`. The parent removed those files.
    - FreeCAD: 1734 OK.
  - T3 (`44e1200`):
    - `~/MaxFCAgent/<YYYY-MM-DD_HH-MM-SS>` per session.
    - `agent_env.agent_environment` applied through `QProcessEnvironment`.
    - `DEFAULT_PACKAGE` is `...@0.100.0`.
    - Host: 748 OK.
  - Parent:
    - Translated the 5 new preference-page strings (137 in total).
    - T3b wires `path_policy.set_session_folder(cwd)` at start and clears it in `_drop_process`. RED then GREEN in `SessionFolderPolicyTests`.
    - Host full suite OK.
  - Follow-ups:
    - The allowlist is POSIX-only. On Windows it drops SystemRoot, PATHEXT, APPDATA and similar; Windows is untested anyway.
    - `techdraw.page` builds its template path from `size` without a `..` check.
- L7: Independent verify of T2/T3/T3b (`gentle-ai-verify`).
  - Verdicts: S3 unmet; S3a, S4, S4a, S4b and T3b met. Host: 767 OK.
  - The verifier's FreeCAD run crashed in an env with no `LANG` (an ASCII stdout crash in `run_tests.py`; `freecadcmd` still exited 0).
  - Blockers:
    - B1: `expression.set` could bind `<<outside path>>` to a file property.
    - B2: `techdraw.page` `size` with `..` read an outside SVG.
  - Should-fix: an in-place `document.save` of a non-active outside document.
  - Fixed in `ff64cfd`, test-first:
    - `expression.set` takes only a `<<literal>>` inside path on file properties.
    - `techdraw.page` takes only the template sizes FreeCAD ships.
    - An in-place save is checked.
    - FreeCAD `LANG=C.UTF-8`: 1742 OK, skipped=0. Host: 767 OK.
  - Note applied (T3b hardening): `set_session_folder(None)` now runs first in `_drop_process`. RED then GREEN with `test_a_failing_shutdown_still_drops_the_session_folder`, plus the verifier's crash and failed-New-chat tests.
  - Residual: string properties read as paths under other names, and objects that write a file property in their own `execute`, are not covered by `_is_file_property`.
- L8: T4/T5 worker results (`703eecb`).
  - Real `claude-agent-acp` 0.100.0 probe:
    - Outside the sandbox, Claude lists only Glob, Grep, Read, WebFetch, WebSearch and `mcp__probe__ping`.
    - Inside the sandbox the list is the same, and the API and DNS are reached.
    - Inside the sandbox `~/.claude.json` is not updated: its atomic write through a temp file in the read-only home fails, and the session still works.
    - The pnpm store needed no bind.
  - Masked: `~/.ssh`, `~/.gnupg`, `~/.config/gh`, `~/.local/share/keyrings` (the ones that exist here). Files bound to `/dev/null` cannot be opened.
  - Codex read-only, and the Gemini and Antigravity state dirs, are not run.
  - The parent:
    - translated the 4 new strings (141 in total);
    - added a CI step that installs bubblewrap and sets `kernel.apparmor_restrict_unprivileged_userns=0`, so `RealBwrapTests` run rather than skip (CI fails on any host skip).
- L9: GUI check, run with `tools/freecad-dev.py` and `/tmp/sec-gui/check.FCMacro` with the real HOME.
  - The chat started Claude 0.100.0 under bwrap in `~/MaxFCAgent/2026-12-20_14-00-14`. The sandbox info line was shown in Spanish, followed by "Sesión lista.".
  - Asked for its tools, the agent answered: "Glob, Grep, Read, WebFetch, WebSearch, mcp__maxfcagent__call_command, mcp__maxfcagent__find_commands, mcp__maxfcagent__inspect_document, mcp__maxfcagent__screenshot".
  - No permission prompts.
  - The test session folders were removed afterwards.
- L10: Escalated native review of `9149f53..90cefa3` (lenses risk, reliability and resilience, item 2): `review-3fb4f13a4385cb81`.
  - It asked for one correction, R3-001/R4-001: missing agent state folders could not be created in the read-only home.
  - Fixed in `3f3b443`. The validator approved it.
- L11: Second verify of T4/T5/V1:
  - S1a, S2, S2a, S2b and S3 met.
  - S1 met, with two should-fixes: F1, a symlinked cwd breaks bwrap; F2, the system D-Bus and libvirt sockets are reachable.
  - Notes: a home-wide cwd; the session folder is left on refusal; other notes in its report.
- L12: Hardening round `6459e96`, from the review advisories and the verifier findings:
  - realpath of the cwd;
  - hides `/run/dbus`, `/run/libvirt`, `/run/podman`, `/run/containerd` and the docker sockets (real bwrap: hidden, and DNS still works);
  - refuses a project folder that is `$HOME` or above it, and does not bind such an allowed folder;
  - a user-namespace preflight with a clear error;
  - the empty session folder is removed on refusal;
  - system font folders are readable for `draft.shape_string`;
  - preference-page tests and a pathsep guard;
  - provider-lock test; `object.set ExpressionEngine` is already refused (tested);
  - a "Known limits" section in `docs/security.md`.
  - Suites: host 823 OK; FreeCAD 1744 OK, skipped=0.
  - Review `review-fda29510323bd59f` approved. Its 7 advisories are follow-ups:
    - other root-equivalent sockets (LXD/Incus) are not hidden;
    - the real-bwrap symlink test lacks the userns skip guard;
    - the preflight runs on the GUI thread for each New chat (cache it per process);
    - the dock's `_shown_folder` is not reset by a later document-folder start;
    - a silently dropped pathsep folder in the preference page;
    - the system-font acceptance test is conditional.
- L6: The user said "cuando termines apaga la pc": when the work is finished, shut down the PC. This happens after delivery, a session summary and a final report.
- L3: Design decisions (ask_user_question), recorded as S3a, S4a and S4b.
  - Open: there is no MaxFCAgent preference page today. Decide between a FreeCAD Python preference page and a parameter only.
