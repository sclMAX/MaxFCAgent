# Agent configuration: config dialog, folders, keyring, native API agent, web toggle

A config dialog for the chat (agents, folders, keys), finer folder grants, a native MaxFCAgent agent for any model
behind an API key, and a per-agent web switch. One branch and PR per slice (see Tasks), each merged once CI is green.

## Specs

- S1 (L1): "Mostrar en el combo solo los agentes intalados y una opcion  "agregar" (que habra la config." The provider
  combo lists only the providers that resolve on this machine, then an "Add…" entry that opens the config dialog on its
  Agents tab; the "<Agent> — install…" entries go away.
- S2 (L1, L3): "Y si agregamos un boton para config?" A ⚙ button in the top bar opens the config dialog. Its Agents tab
  lists each curated agent with its state (on PATH, installed by MaxFCAgent with its version, or not installed) and
  installs a missing one through the existing Install dialog.
- S3 (L3): the Agents tab offers "update" and "uninstall" for an agent MaxFCAgent installed.
- S4 (L1): "En la config tene opciones para agregar carpetas permitidas, por ejemplo si le quiero dar acceso a una
  carpeta especifica fuera de la carpeta del archivo de freecad." The config dialog's Folders tab shows and edits the
  same allowed-folders list as Edit > Preferences > MaxFCAgent (the `AllowedFolders` preference), with no second copy.
- S5 (L2): "Acceso solo por esta sesión": a folder granted to the current chat session only, not saved.
- S6 (L2): "Carpetas de solo lectura": a listed folder the agent and the tools may read but not write.
- S7 (L1, L2): "Poder agregar agentes por Api." / "Poder cunectar cualquier modelo por api con apikey por ejemplo
  opencode go, Nan-builders, deepseek, etc." A native MaxFCAgent agent (L2: "Agente nativo de MaxFCAgent") speaks an
  OpenAI-compatible API (base URL, model, key) and can use only the MaxFCAgent tools: no shell, no files of its own.
  First stage: streaming replies, cancel, per-tool permissions as today; then attachments and undo a turn.
- S8 (L2): "Guardar en el keyring del sistema": API keys are kept in the system keyring (Secret Service on Linux,
  Keychain on macOS, Credential Manager on Windows), never in the preferences; a saved key is not shown again.
- S9 (L1, L2, L4): "Que los agentes tengan una herramienta de websearch para poder buscar info en la web, y que se pueda
  habilitar desde la config." / "Encendida, se puede apagar". A per-agent web switch, on by default. ACP agents keep
  their own search: Claude is controllable (`CLAUDE_TOOLS`), Codex if `codex-acp` takes a `web_search` override,
  Gemini and Antigravity are shown as not controllable. The native agent's first stage has no web search and the
  config says so.

## Tasks

| ID | Specs | Route | Branch / commit |
| --- | --- | --- | --- |
| T1 | S1, S2, S4 | inline: `chat/topbar.py`, new `chat/config_dialog.py`, `chat/dock.py`, `preferences.py`, host tests, docs | `feat/agent-config`, uncommitted |
| T2 | S3 | inline: `chat/agents.py`, `chat/config_dialog.py`, tests, docs | `feat/agent-config` |
| T3 | S5 | explore, then inline; Risk item 2 | next branch |
| T4 | S6 | explore, then inline; Risk item 2 | next branch |
| T5 | S8 | explore, then inline; Risk item 2 | next branch |
| T6 | S7 (core) | explore; split in ~400-line commits | next branch |
| T7 | S7 (attachments, undo) | after T6 | next branch |
| T8 | S9 | explore `codex-acp` overrides, then inline | next branch |

## Log

- L1: User, verbatim, 2026-12-23: "Y si agregamos un boton para config?
  - Mostrar en el combo solo los agentes intalados y una opcion  "agregar" (que habra la config.
  - En la config tene opciones para agregar carpetas permitidas, por ejemplo si le quiero dar acceso a una carpeta especifica fuera de la carpeta del archivo de freecad. 
  - Poder agregar agentes por Api.
  - Que los agentes tengan una herramienta de websearch para poder buscar info en la web, y que se pueda habilitar desde la config.
  Que opinas de estas propuestas? pros contras? algo para aportar o mejorar?"
- L2: User answers, verbatim: API agents: "Poder cunectar cualquier modelo por api con apikey por ejemplo opencode go, Nan-builders, deepseek, etc."; keys: "Guardar en el keyring del sistema"; web default: "Encendida, se puede apagar"; folders: "Acceso solo por esta sesión", "Carpetas de solo lectura"; engine: "Agente nativo de MaxFCAgent" (over OpenCode ACP).
- L3: The recap (gear button, Agents tab with version, source, update and uninstall; PR order config dialog → folders → keyring → native core → native extras → web) was approved: "dale arranquemos".
- L4: Web plan approved ("si"): ACP agents keep their own search plus the switch; the native agent's first stage speaks only the OpenAI-compatible dialect, without web search; Exa/Brave or OpenRouter's web add-on only on real need.
- L5: T1 (S1, S2, S4) implemented, uncommitted. RED: 24 of 887 host tests failed before the code (`test_config_dialog`, `test_chat_dock`, `test_topbar`, `test_i18n`). GREEN: host suite 887 OK; in-FreeCAD suite 1762 OK. A scratch check of TopBar and ConfigDialog on real Qt (FreeCAD, offscreen) found ⚙ stretching over half the row while the model selector is hidden; it now has a fixed size. Not checked: the whole dock in a FreeCAD GUI session, nor a real install from the dialog.
- L6: User decisions on folders, 2026-12-23. "Al dar una carpeta solo por esta sesión, ¿quién puede escribir ahí?": "Solo las herramientas de MaxFCAgent (Recomendado)" (at once, no restart, the conversation is kept; the own shell of Gemini, Antigravity or a custom command cannot write there and the chat says so). "Si la carpeta del documento abierto está marcada como solo lectura, ¿qué manda?": "La marca de solo lectura (Recomendado)" (saving and exporting there is refused with an error that says why; the user still saves from FreeCAD). Parent's choice: a session grant cannot lift a read-only mark.
- L7: Folder design from the exploration: a list of session grants in `path_policy`, added only by a user button and cleared in the controller's `_drop_process`. S6 uses a second preference `ReadOnlyFolders` (same format, disjoint from `AllowedFolders`, so a downgrade never makes one writable); the deepest matching folder decides and read-only wins a tie; `safe_write.open_folder` must require a writable root; sandbox binds go parent-first with settings and hidden paths after them.
