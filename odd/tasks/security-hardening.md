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

Each spec is refined after T1 research and the user's design decisions; the quoted option text stays verbatim.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2 | explore (web + local): ACP agents' tool/sandbox controls; bwrap recipe for node/binary agents | |
| T2 | S3 | (after decisions) path policy: allowed folders, one checker for every MCP file read/write | |
| T3 | S4 | (after decisions) session folder, environment filter, pinned npx Claude | |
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
- L3: Design decisions (ask_user_question), recorded as S3a, S4a and S4b.
  - Open: there is no MaxFCAgent preference page today. Decide between a FreeCAD Python preference page and a parameter only.
