# Changelog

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
