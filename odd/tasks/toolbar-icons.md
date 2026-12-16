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
