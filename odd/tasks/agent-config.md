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
| T1 | S1, S2, S4 | worker: `chat/topbar.py`, new `chat/config_dialog.py`, `chat/dock.py`, `chat/providers.py`, host tests, docs | `feat/agent-config`, 94c61da, PR #119 (0b1abbc) |
| T2 | S3 | worker: `chat/agents.py`, `chat/config_dialog.py`, `chat/install_dialog.py`, `chat/dock.py`, tests, docs | `feat/agent-update-uninstall`, 246f567 |
| T3 | S5 | worker, after T4; Risk item 2: verify and escalated review | `feat/folder-access` |
| T4 | S6 | worker, before T3; Risk item 2: verify and escalated review | `feat/folder-access` |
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
- L8: Slice boundary: T1 alone is PR 1 (636 changed lines with tests, translations and docs). Native review of 94c61da (readability, reliability): approved, 5 suggestions, none blocking. Taken into T2: `set_agents` rebuilds the rows only when they differ (R3-001, R2-refresh-broader-than-comment), and an agent MaxFCAgent installed that cannot run now (an npx one without Node.js) is not shown as "Not installed" (R2-state-conflates-unrunnable). The npx argument shape stays matched in `config_dialog._state`, pinned by a host test (R2-npx-shape-duplicated).
- L9: T2 design (parent). "Update…" opens the existing Install dialog, which reads the registry only then; it offers the install only when the registry's version is newer than the installed one, else it says the agent is up to date. After a successful update the older versions MaxFCAgent installed are removed. "Uninstall" asks first, stops the chat's agent when it is the one in use, removes only that agent's folder under `<user data>/MaxFCAgent/agents`, and then starts a chat with the next provider found. Sign-ins (`~/.claude`...) are never touched.
- L10: T2 (S3) implemented, uncommitted. RED: 42 failures or errors (subtests counted) in the 187 tests of `test_agents`, `test_config_dialog`, `test_chat_dock` and `test_i18n` before the code. GREEN: host suite 912 OK; in-FreeCAD suite 1762 OK. `agents.is_newer` reuses `_version_tuple` (first three numbers, nothing after a "-"): it does not offer `1.0.0-beta` over `1.0.0`, and it misses `1.0.0` over `1.0.0-beta`, `-preview.2` over `-preview.1` and a fourth number. Not checked: the dialogs on real Qt, a real update or uninstall from the GUI, Windows (a running program's files are locked; junctions are not seen as links), and a second FreeCAD still running a removed version.
- L11: Keyring design for T5 (exploration, 2026-12-23): no new dependency. Linux `secret-tool` (key on stdin), macOS `security -i`, Windows Credential Manager through ctypes. Without a keyring the key stays in memory for the FreeCAD session and the config says so. The native agent (T6) runs inside FreeCAD's process, so the key is never handed to another program. Antigravity can read the whole unlocked keyring through its proxy, these keys included: kept as a known limit, stated in the config and in `docs/security.md`.
- L12: T4 rule (parent), refining L7. Only the preference lists decide the mark: the deepest folder listed in `AllowedFolders` or `ReadOnlyFolders` that contains the path decides, and read-only wins a tie on the same real path. A write needs an allowed folder that contains it and no deciding read-only mark. The document's folder, the session's folder and a session grant give access but never lift a mark, also when they are deeper than the marked folder (a document opened from a subfolder of a read-only library stays read-only). A read-only folder gives read access. To write below a marked folder, the user lists the subfolder as an allowed folder.
- L13: T4 (S6) implemented, uncommitted. RED: 33 failures or errors (subtests counted) in the 115 tests of `test_path_policy`, `test_preferences`, `test_config_dialog` and `test_sandbox`, and 7 in the in-FreeCAD suite (writes in a marked folder went through), before the code. GREEN: host suite 936 OK; in-FreeCAD suite 1770 OK; real bwrap runs for a marked cwd, marked inside writable, allowed inside marked and a marked folder under /tmp. Marks are matched by folder identity (device and inode), not by the path's text, since on a file system that ignores case another spelling would lift one; `open_folder` checks the folder it opened, through its descriptor. The agent's state folders stay writable inside a marked home. A mark on the User materials library refuses its cards, though FreeCAD first writes and removes a temporary folder there. The page's check boxes were checked on real Qt (offscreen, stubbed preferences). Not checked: a FreeCAD GUI session, a real agent in a marked folder, macOS and Windows.
- L14: Independent verification of T4 (24af111) reproduced writes into a marked folder: F1 (blocker) renaming a folder above a mark, or replacing a link the mark names, lifts it; F2 (blocker) `object.set` and `expression.set` let a file property FreeCAD writes later (`IfcFilePath`) name a marked file; F3 (blocker) a folder name starting or ending with white space loses it, so its mark falls elsewhere; F4 `material.*` left a temporary card in a marked library for a moment; (b) a mark missing at the chat's start was silently unprotected; (c) refusal labels computed on every read. Fixed, uncommitted. The sandbox pins the folders between a writable bind and a listed folder inside it (while anything is marked), marks are saved by real path, file properties fail closed except the inputs in `objects._INPUTS` and `App::PropertyFileIncluded`, **Add…** refuses such names, `material._write` checks first, the start line names unbound marks. RED: 8 failures in 108 host tests plus 1 for the pins above a writable folder; 4 in FreeCAD. GREEN: host suite 943 OK, in-FreeCAD suite 1774 OK, the rename test on real bwrap; each non-Python-proxy input set, recomputed and saved with the marked folder unchanged. Existing test changed: `test_a_card_in_a_user_library_marked_read_only_is_refused` now also covers overwrite and edit and expects `invalid_params` with nothing written, since the check comes before FreeCAD's save; the `ReadOnlyFoldersTest` fixture moved to a shared base class. Found and not fixed, outside S6: an agent can rename `~/.gemini/antigravity-cli` and so replace its read-only `settings.json` (S1a). Not checked: a FreeCAD GUI session, a real agent, macOS and Windows, a real NativeIFC project after the fix.
- L15: Parent: `AllowedFolders` is saved by real path too, since a listed link inside a writable folder could be repointed below a mark (reproduced by the worker; test first). The rename of `~/.gemini/antigravity-cli` (S1a) is a separate follow-up, stated in `docs/security.md` "Known limits".
