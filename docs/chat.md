# Chat inside FreeCAD

The MaxFCAgent chat is a dock inside the FreeCAD GUI. It starts an external agent over the Agent Client Protocol (ACP) and the agent drives this FreeCAD through the MaxFCAgent tools. By default the agent is Claude, through `claude-agent-acp`.

## Prerequisites

- FreeCAD 26.3 or later, with the MaxFCAgent addon installed (or `python3 tools/freecad-dev.py`, see the README).
- Host `python3` on `PATH`. The chat registers the MaxFCAgent MCP server (`mcp/maxfcagent_mcp.py`) with the agent, and that server runs on the host `python3`, not on FreeCAD's interpreter.
- The agent. For the default, either:
  - `claude-agent-acp` on `PATH`: `npm install -g @agentclientprotocol/claude-agent-acp`; or
  - Node.js with `npx` on `PATH`, which runs `npx -y @agentclientprotocol/claude-agent-acp`.
- The agent logged in to Claude.

## Open the chat

- Switch to the **MaxFCAgent** workbench and choose **MaxFCAgent > Agent chat**.
- New installs also get an **Agent chat** button on the MaxFCAgent toolbar, shown in every workbench. Installs that already had that toolbar get no new button; use the menu.

Opening the chat starts the agent bridge if it is not running, then starts the agent and a session. The session's working directory is the folder of the active document if it was saved, else your home directory. The agent uses its own file and terminal tools there.

Closing the dock or quitting FreeCAD stops the agent.

## Choose the agent

The launch command is the string preference `AgentCommand` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`. You can set it in FreeCAD's Python console:

```python
App.ParamGet("User parameter:BaseApp/Preferences/Mod/MaxFCAgent").SetString("AgentCommand", "claude-agent-acp")
```

- Empty (the default): `claude-agent-acp` if it is on `PATH`, else `npx -y @agentclientprotocol/claude-agent-acp`.
- Otherwise the string is split like a shell command line (`shlex`); its first word must be a program on `PATH` or a path to one.

The preference is read each time an agent starts (opening the chat or **New chat**).

Only Claude through `claude-agent-acp` is tested. Other ACP agents can be configured this way, but they are not tested. The chat speaks ACP protocol version 1 only: if the agent answers with another version, the chat stops it and says so.

## Use the chat

The dock shows your messages, the agent's replies as they stream, each tool call with its status, and errors. If the agent exits, the last lines it wrote to stderr are shown.

- **Send** sends what you typed. It is disabled until the session is ready and while a turn is running.
- **Stop** asks the agent to cancel the running turn (`session/cancel`).
- **New chat** stops the current agent and starts a fresh agent and session.
- **Deshacer turno** undoes the last finished turn (see below).

### Selection

Every message carries the current FreeCAD selection as context: each selected object's document, name and label, plus any selected subelements (faces, edges, vertices). So "make this face 5 mm thicker" works on the face you selected. Nothing is attached when nothing is selected.

### Permissions

When the agent asks permission for a tool call, the dock shows "The agent asks permission for: ..." with one button for each option the agent offers (for example allow once, always allow, reject). Only your click answers the request; nothing is approved for you. **Stop** answers every pending request as cancelled. A request still pending when the turn ends is answered as cancelled too, and a request that arrives while no turn is running is cancelled at once, with a note in the chat. If the agent withdraws a request, its buttons disappear. The title is shown as plain text, exactly as the agent sent it.

## Undo a turn

A turn is everything the agent did for one message. Each tool call is still its own undo step, so Ctrl+Z still undoes one call at a time. **Deshacer turno** undoes, together, every undo step the last finished turn left, in every document it touched. The transcript then lists how many steps it undid in each document.

It refuses, changes nothing and says why when:

- you edited a document by hand during the turn;
- a document changed after the turn (your edit, an undo or redo, or another tool call);
- the turn undid steps you had made before it;
- a document the turn touched was closed;
- the turn left more steps than FreeCAD keeps. FreeCAD keeps 20 undo steps by default (Preferences > General > Document, "Maximum Undo/Redo steps").

When it refuses, undo step by step with Ctrl+Z instead.
