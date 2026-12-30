# Changelog

## 1.0.1 (2026-12-30)

- **Windows**: a program connected to the agent bridge that stopped reading a large answer was never disconnected, and kept one of its 16 connections. Now it is, as on Linux.
- **Windows**: with a model behind an API key, stopping the agent while a long message was still being sent could take up to 15 seconds. Now it stops at once.
- The tests that do not need FreeCAD now run on real Windows and macOS machines for each change to the code. Nobody has reported trying the addon itself there yet: it is still experimental on both.

## 1.0.0 (2026-12-30)

The first stable version, on Linux. On Windows and macOS MaxFCAgent is still experimental: it has not been tried on real machines, and the agent has no sandbox there.

- **You pick the agent**: the chat no longer shows the first one it finds. If you update and never picked one, you pick it once; the one you used last is still shown.
- **See any FEM result in colour**: ask for the von Mises stress, a displacement along Z or a cut, and the agent shows that field in the 3D view, without the part and the mesh that cover it.
- **For other MCP clients**: the tools say which ones only read and which can change or delete, so a client can ask you when it matters.

## 0.3.0 (2026-12-25), beta

- **MaxFCAgent is no longer a workbench**: the button of the chat is on a toolbar in every workbench, and all the commands are in **Tools > MaxFCAgent**. Shortcuts keep working.
- If you update, you see one button, not two. If you had hidden or deleted the MaxFCAgent toolbar, it stays hidden. If you had changed its buttons, it is left as it is.
- **Settings…** in that menu opens the settings without opening the chat.
- When the addon is removed, its button and its menu go too.

## 0.2.1 (2026-12-24), beta

The addon works the same as 0.2.0.

- **Checked against the FreeCAD Addon Report**: every finding of its security analyzer was read, and fixed or marked with the reason why it is safe. None was a security problem.
- The same check now runs on every change.

## 0.2.0 (2026-12-24), beta

- **FreeCAD asks before a tool uses a folder**: the first time an agent reads or writes in one, you allow it once, for the whole chat, or not at all. It applies to every agent, on top of the allowed folders. Material cards are asked for too.
- **Claude asks** before it reads a file outside the project's folder and before it opens each web site.
- **The bridge warns** what a program that connects can do before you start it by hand.
- If another document becomes active while FreeCAD asks, the change goes to the one the call began with.

Known limits:

- An agent that insists after a "no" makes FreeCAD ask again.
- Not tried on real Windows or macOS machines yet.

## 0.1.0 (2026-12-24), beta

The first release. Developed and tested on Linux with FreeCAD 26.3; not tried on real Windows or macOS machines, where there is no sandbox.

- **Chat inside FreeCAD** with Claude, Codex, Gemini, Antigravity, any other ACP agent, or a model behind an OpenAI-compatible API key (DeepSeek, OpenRouter, Ollama...). A missing agent can be installed from the settings.
- **More than 380 typed tools** for PartDesign, Sketcher, Part, Draft, Surface, Assembly, Spreadsheet and VarSet, TechDraw, CAM, FEM, BIM, Mesh, Material, Measure and import and export. None runs code the model writes.
- **You decide when to connect**: nothing starts until you click Connect, and the first time with each service the chat says what is sent and asks.
- **Undo of a whole request**, however many steps it took.
- **Attachments**: files, PDFs, screenshots and captures you can draw on; the selection goes with each message.
- **Notes** saved in the document, on objects and faces.
- **Folders** the tools may use, read-only ones included, and a bwrap sandbox for the agent on Linux.
- **MCP server** for agents that run outside FreeCAD, also without a window.
- English, Spanish and Portuguese.

Known limits:

- The agent cannot choose which field of a FEM result the 3D view shows.
- The rest are in [Security](docs/security.md#known-limits).
