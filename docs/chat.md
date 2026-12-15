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

The top bar's first selector picks the provider. It offers only the providers whose command is found on this machine:

- **Claude**: `claude-agent-acp` if it is on `PATH`, else `npx -y @agentclientprotocol/claude-agent-acp`;
- **Codex**: `codex-acp` on `PATH`;
- **Antigravity**: `agy acp` (Antigravity's CLI, `agy`, on `PATH`);
- **Custom**: the string preference `AgentCommand` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, offered only when it is set. The string is split like a shell command line (`shlex`); its first word must be a program on `PATH` or a path to one. You can set it in FreeCAD's Python console:

```python
App.ParamGet("User parameter:BaseApp/Preferences/Mod/MaxFCAgent").SetString("AgentCommand", "claude-agent-acp")
```

Changing the provider ends the current chat and starts a new one with it. The choice is saved as the `Provider` string in the same preference group; without a saved choice the chat uses **Custom** when it is set, else the first provider found.

The **model** and **effort** selectors show what the running agent offers (ACP session config options: the option with category `model`, and the one with category `thought_level`). A selector is hidden when the agent offers no such option. A pick is sent to the agent at once (`session/set_config_option`) and is applied again after **New chat** while the agent still offers it. The header above the agent's replies shows the provider and the model, for example "Claude · Opus".

Only Claude through `claude-agent-acp` is tested end to end. The chat speaks ACP protocol version 1 only: if the agent answers with another version, the chat stops it and says so.

## Use the chat

The panel has three parts:

- **Top bar**: the provider, model and effort selectors; below them the active document and the session's folder (for example "Placa.FCStd · /home/max/Documentos/placas"), **New chat** and **Deshacer turno**.
- **Conversation**: your messages and the agent's replies as bubbles. Replies are Markdown (bold, lists, tables, code). The agent's tool calls in a row fold into one line such as "⚙ 5 steps ✓"; click it (or press Space or Enter on it) to see each step, with the FreeCAD command it ran (for example `partdesign.pad`). While a turn runs, "working… 12 s · Esc stops" shows how long it has taken. Info lines and errors (in the error color) appear in between. If the agent exits, the last lines it wrote to stderr are shown.
- **Composer**: the command bar (Screenshot, Mark up, Attach file, Add note) with the selection chip, then the message box with the pending attachments and one round button that sends, or stops while a turn runs, then a hint line.

Keys and actions:

- **Enter** sends what you typed; **Shift+Enter** starts a new line. Sending is possible once the session is ready and while no turn runs.
- **Esc**, anywhere in the dock, or the round button while a turn runs, asks the agent to cancel the turn (`session/cancel`).
- **New chat** stops the current agent and starts a fresh agent and session.
- **Deshacer turno**, or "↶ undo" under the last reply, undoes the last finished turn (see below).
- **Add note** runs the MaxFCAgent **Add note** command on the current selection.

The panel takes its colors from FreeCAD's theme and repaints when you switch themes (Preferences > General > Theme), without a restart.

### Selection

Every message carries the current FreeCAD selection as context: each selected object's document, name and label, plus any selected subelements (faces, edges, vertices). So "make this face 5 mm thicker" works on the face you selected. Nothing is attached when nothing is selected. The selection chip in the command bar shows what the next message carries, for example "Selection: Pad001 · Face6" (and "+2" for two more objects); it follows the selection as you change it, and your message bubble keeps the selection it was sent with.

### Permissions

When the agent asks permission for a tool call, the conversation shows a card, "<agent> asks permission", with the tool call's title and one button for each option the agent offers (for example allow once, always allow, reject). Only your click answers the request; nothing is approved for you. Stopping the turn (Esc or the round button) answers every pending request as cancelled. A request still pending when the turn ends is answered as cancelled too, and a request that arrives while no turn is running is cancelled at once, with a note in the chat. If the agent withdraws a request, its card disappears. The title is shown as plain text, exactly as the agent sent it.

## Attachments

The command bar attaches images and files to your next message. Its attach commands are enabled once the agent's session is ready, because the agent says then which content it accepts (`promptCapabilities` in ACP).

- **Screenshot** attaches the active 3D view exactly as you see it (no refit, no camera change) as a PNG named `Screenshot`.
- **Mark up** lets you draw on a capture of the view first (see below).
- **Attach file** opens a file dialog; you can pick several PDF, PNG or JPEG files (`.pdf`, `.png`, `.jpg`, `.jpeg`).
- **Paste** (Ctrl+V in the message box) attaches a copied image as `pasted-1.png`, `pasted-2.png`, ..., or copied PDF, PNG and JPEG files.
- **Drop** PDF, PNG or JPEG files anywhere on the panel; while you drag them over it, the composer shows where they go.

| Kind | Size limit | Sent as | Agent must advertise |
|---|---|---|---|
| PNG or JPEG image (screenshot, markup or file) | 3.75 MB | an ACP `image` block | `promptCapabilities.image` |
| PDF | 20 MB | an embedded `resource` block (`application/pdf`) | `promptCapabilities.embeddedContext` |

(1 MB is 1024 × 1024 bytes. The image limit keeps the base64 data under Claude's 5 MB per image.)

An attachment is refused, with the reason in the chat ("Cannot attach ..."), when the agent did not advertise the capability it needs, when it is over its size limit, when an image file is not really a PNG or JPEG, or when the file cannot be read. Claude through `claude-agent-acp` advertises both capabilities.

Pending attachments show in the message box: images as thumbnails, PDFs as named chips with their size. Each has an ✕ that removes it. Click a thumbnail to open that image in **Mark up**: **Attach** there puts the marked image in its place. They go with your next message, which shows them as small thumbnails and chips, and the box is then cleared; if the message could not be written to the agent, they stay for the next try. If an agent that does not accept a pending attachment is running when you send (for example after **New chat** with another provider), nothing is sent and the chat names the attachments to remove.

### Screenshot

The capture needs an open document with its 3D view active. If there is none, the chat says "Cannot capture the 3D view: ..." and attaches nothing.

### Mark up

**Mark up** captures the view as **Screenshot** does and opens it in the **Mark up the 3D view** window:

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
