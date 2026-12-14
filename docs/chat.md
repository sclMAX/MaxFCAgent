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
- The MaxFCAgent toolbar, shown in every workbench, has an **Agent chat** button; a toolbar from an earlier version gains it at the next start.

Opening the chat starts the agent bridge if it is not running, then starts the agent and a session. The session's working directory is the folder of the active document if it was saved, else your home directory. The agent uses its own file and terminal tools there.

Each session starts by telling the agent that it runs inside your open FreeCAD session, in this dock, and that it must use only the `maxfcagent` MCP tools to inspect or change your model. With no document open, it asks you before creating one. This matters because the agent loads your own Claude configuration too: another CAD MCP server there would otherwise build the part outside FreeCAD. The text goes as the session's system prompt when the agent supports it (ACP `sessionCapabilities.systemPrompt`; `claude-agent-acp` does), and otherwise before your first message.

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

## Attachments

Three buttons at the bottom of the dock attach images and files to your next message. They are enabled once the agent's session is ready, because the agent says then which content it accepts (`promptCapabilities` in ACP).

- **Screenshot** attaches the active 3D view exactly as you see it (no refit, no camera change) as a PNG named `Screenshot`.
- **Mark up…** lets you draw on a capture of the view first (see below).
- **Attach file…** opens a file dialog; you can pick several PDF, PNG or JPEG files (`.pdf`, `.png`, `.jpg`, `.jpeg`).

| Kind | Size limit | Sent as | Agent must advertise |
|---|---|---|---|
| PNG or JPEG image (screenshot, markup or file) | 3.75 MB | an ACP `image` block | `promptCapabilities.image` |
| PDF | 20 MB | an embedded `resource` block (`application/pdf`) | `promptCapabilities.embeddedContext` |

(1 MB is 1024 × 1024 bytes. The image limit keeps the base64 data under Claude's 5 MB per image.)

An attachment is refused, with the reason in the chat ("Cannot attach ..."), when the agent did not advertise the capability it needs, when it is over its size limit, when an image file is not really a PNG or JPEG, or when the file cannot be read. Claude through `claude-agent-acp` advertises both capabilities.

Pending attachments are listed above the message box, each with a **Remove** button. They go with your next message and the list is then cleared; if the message could not be written to the agent, they stay for the next try. If an agent that does not accept a pending attachment is running when you send (for example after **New chat** with another agent), nothing is sent and the chat names the attachments to remove.

### Screenshot

The capture needs an open document with its 3D view active. If there is none, the chat says "Cannot capture the 3D view: ..." and attaches nothing.

### Mark up…

**Mark up…** captures the view as **Screenshot** does and opens it in the **Mark up the 3D view** window:

- drag with the left mouse button to draw red freehand strokes (circles, arrows, crosses);
- **Undo stroke** removes the last stroke and **Clear** removes them all;
- **Attach** adds the marked image, at the capture's full resolution, to the pending list as `markup-1.png`, `markup-2.png`, ...;
- **Cancel**, or closing the window, attaches nothing.

**Undo stroke**, **Clear** and **Attach** stay disabled until you draw a stroke: an unmarked capture is not a markup, use **Screenshot** for that.

## Undo a turn

A turn is everything the agent did for one message. Each tool call is still its own undo step, so Ctrl+Z still undoes one call at a time. **Deshacer turno** undoes, together, every undo step the last finished turn left, in every document it touched. The transcript then lists how many steps it undid in each document.

It refuses, changes nothing and says why when:

- you edited a document by hand during the turn;
- a document changed after the turn (your edit, an undo or redo, or another tool call);
- the turn undid steps you had made before it;
- a document the turn touched was closed;
- the turn left more steps than FreeCAD keeps. FreeCAD keeps 20 undo steps by default (Preferences > General > Document, "Maximum Undo/Redo steps").

When it refuses, undo step by step with Ctrl+Z instead.
