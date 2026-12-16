# Toolbar: chat only, with icons

This change leaves only the chat on the global MaxFCAgent toolbar, and gives every MaxFCAgent command an icon. It is on branch `feat/toolbar-icons`, which starts from `main` at `ad1c7f0`.

## Specs

S1. **User question, verbatim:** "seria mejor usar iconos? necesitamos todos esos comandos o solo el del chat?". The screenshot showed the toolbar as text: "Agent chat", "Start agent bridge", "Stop agent bridge", "Add note".

S2. **Toolbar, as the user chose it:** "Solo Agent chat".
- A new profile's MaxFCAgent toolbar holds only `MaxFCAgent_OpenChat`.
- Add note, Start agent bridge and Stop agent bridge stay available in the MaxFCAgent workbench menu.
- An existing toolbar that still holds exactly the old default set is reduced to the chat command. That set is the four commands: OpenChat, StartBridge, StopBridge and AddNote.
- A toolbar the user customized is left alone.
- No command is re-added on every start, so a user who removes a command keeps it removed.

S3. **Icons, as the user chose them:** "Sí, iconos con tooltip (Recomendado)".
- Every MaxFCAgent command has a `Pixmap` icon, readable on both light and dark FreeCAD themes. Use explicit colours, not `currentColor`.
- The text stays in `MenuText` and `ToolTip`.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S3 | Worker, test-first | |

## Log

L1: The user asked "seria mejor usar iconos? necesitamos todos esos comandos o solo el del chat?".
- The parent explained that the bridge is only for agents outside FreeCAD. Since PR #11 the chat uses its own MCP server over HTTP.
- The parent asked two questions. The user chose "Solo Agent chat" and "Sí, iconos con tooltip (Recomendado)".

L2: T1 was done by a worker, test-first.
- **RED:** 10 failures and 4 errors. **GREEN.**
- **Toolbar:** a new profile gets only the chat. These old default sets are reduced to the chat once: the four-command set, {StartBridge, StopBridge}, and {StartBridge, StopBridge, OpenChat}. Customized toolbars are left alone, and nothing is re-added.
- **Icons:** four SVGs in `freecad/maxfcagent/icons/`. The parent looked at them rendered on light and dark backgrounds and found them legible.
- **Docs:** README, `docs/chat.md` and `docs/notes.md` updated. The parent also fixed `docs/notes.md` and the `tools/freecad-dev.py` docstring, which still pointed at the toolbar.
- **Suites:** host 634 OK, FreeCAD 311 OK.

L3: The native review of `ad1c7f0..a5c9252` was approved, and its authority burned. Lineage: `review-ada5c73bdaed6610`. Lenses: risk, readability and reliability.
- **R3-toolbar-migration-not-one-shot** was valid against S2: the migration ran on every start.
  - The parent added a once-only marker, `ToolbarSetUp` in `BaseApp/Preferences/Mod/MaxFCAgent`.
  - Tests: a user who rebuilds an old set keeps it, and a deleted toolbar is not recreated. RED: 3 failures, then GREEN.
- **R2-001:** the second-start test is renamed and asserts a literal list.
- **R2-002:** the old-default sets are built from `commands.COMMANDS`.
- **Suites:** host 634 OK.
