---
title: Chat — flows
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
  - freecad/maxfcagent/chat/consent.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/turns.py
verified: 176e049
status: current
---

# Flows

The diagrams show an agent that runs as a process. With MaxFCAgent's own agent the controller calls are the same, but there is no process, no bridge and no MCP server: see [api-agent](../api-agent/README.md).

## Start and first message

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant D as ChatDock
    participant C as ChatController
    participant A as Agent process
    participant T as turns
    U->>D: Agent chat command
    D->>C: look()
    Note over D: shows the last agent, nothing starts
    U->>D: Connect
    opt service not accepted yet
        D-->>U: what it gets, and whether to connect
        U->>D: Yes
    end
    D->>C: start()
    C->>C: choose the provider, start the bridge
    C->>C: session folder, environment, sandbox
    C->>A: start the process
    C->>A: initialize (protocol 1)
    A-->>C: capabilities
    C->>C: start the HTTP MCP server, or use stdio
    C->>A: session/new (folder, MCP server)
    A-->>C: sessionId, config options
    C->>A: session/set_config_option (saved picks)
    C-->>D: state ready
    U->>D: types and presses Enter
    D->>C: send(text)
    C->>T: begin()
    C->>A: session/prompt (text, selection, attachments)
```

- **Consent.** `consent.question` names the service and every kind of data it gets. It is asked once per service, again when `consent.VERSION` rises, and not for a model server on this computer. No answer, or No, starts nothing.
- **A message before connecting** stays in the composer, connects, and is sent once the session is ready (`_send_when_ready`).
- **Order.** `start` drops the old agent first. The bridge starts even when no provider is found, because other programs use it too.
- **Folder.** The session works in the folder of the saved active document, else in a new session folder (see [Data](data.md#what-is-written-to-disk)).
- **Context for the agent.** `AGENT_CONTEXT` tells the agent where it runs and which tools to use. It goes as the system prompt when the agent advertises `sessionCapabilities.systemPrompt`, else before the first message.
- **MCP server.** HTTP is used when the agent advertises `mcpCapabilities.http` and the server starts. Otherwise the chat uses the stdio server, which needs host `python3`; if that is missing too, the agent is stopped with an error.
- **Saved picks.** The model goes first. The effort waits for the answer, because its levels depend on the model (`_send_picks`).
- **Order of a prompt.** Context and new folders, then the user's text, the selection and the attachments (`AcpClient.prompt`).
- **Failure.** If a step before the process fails, the error is shown, nothing starts and a new empty folder is removed. The start of the process may block the window for up to 10 s (`START_WAIT_MS`). There is no retry.

## A turn with a tool call and a permission request

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant C as ChatController
    participant A as Agent process
    participant B as MCP server and bridge
    participant F as FreeCAD document
    participant T as turns
    A->>C: session/update tool_call (pending)
    A->>C: session/request_permission
    C-->>U: permission card
    U->>C: clicks an option
    C->>A: outcome selected (optionId)
    A->>B: call_command over MCP
    B->>F: registry call, one transaction
    F-->>T: transaction opened, committed
    T->>T: count one undo step
    B-->>A: result
    A->>C: session/update tool_call_update (completed)
    A->>C: session/update agent_message_chunk
    A-->>C: session/prompt result (end_turn)
    C->>T: end()
    C-->>U: reply with the undo link
```

- **Two channels.** What the user sees comes over ACP. The change in FreeCAD comes over MCP. The controller does not link them: a permission answer goes to the agent, and the agent decides whether to call the tool.
- **The bridge approves no calls.** Asking permission for a call is up to the agent, and the bridge runs any call it receives. While a tool runs, FreeCAD itself asks the user before it uses a [folder](../../security.md#folders-the-tools-may-use) (`path_policy.approve`).
- **Undo steps.** `turns` listens to FreeCAD's transactions. A failed call is aborted and leaves no step; a batch leaves one.
- **Undo limit.** Before each step `turns` raises the document's undo limit, so a long turn can be undone whole. `end` puts it back.
- **Double click.** `choose_permission` removes the request before it answers, so a second click does nothing. If the write fails, the chat does not say that the option was chosen.

## Cancel

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant C as ChatController
    participant A as Agent process
    participant T as turns
    U->>C: Esc or the round button
    C->>A: session/cancel
    C->>A: outcome cancelled, for each pending request
    C-->>U: permission cards go away
    Note over C,A: the turn still runs
    A-->>C: session/prompt result (cancelled)
    C->>T: end()
    C-->>U: "Turn ended: cancelled"
```

- The chat keeps showing "working…" until the agent answers; there is no time limit. New chat or Disconnect ends the turn at once.
- What the agent did before the cancel stays in the document. **↶ undo** then undoes it.
- A second Stop sends `session/cancel` again and cancels any request that arrived in between.
- If the write fails, the connection closes and the turn ends with an error.

## Undo a turn

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant C as ChatController
    participant T as turns
    participant F as FreeCAD documents
    U->>C: clicks undo
    C->>T: undo_turn()
    T->>T: check every document of the turn
    alt every check passes
        loop each document, each step
            T->>F: undo()
        end
        T-->>C: steps undone per document
        C-->>U: "Turn undone: ..."
    else a check fails
        T-->>C: TurnError, nothing changed
        C-->>U: the reason
    else FreeCAD's undo fails midway
        T-->>C: TurnError, says how far it got
        C-->>U: the reason
    end
```

- All documents are checked before the first undo, so a refusal changes nothing.
- A turn can be undone once: `turns` forgets it before the first undo. After a failure midway the user goes on with Ctrl+Z.
- The agent is not told that its turn was undone: `undo_turn` sends nothing.
  > Inferred: it finds out when it next reads the document.

## The agent process dies

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent process
    participant Q as QProcessTransport
    participant C as ChatController
    participant L as AcpClient
    participant T as turns
    actor U as User
    A--xQ: exits or crashes
    Q->>C: remaining stderr and stdout
    Q->>C: on_exit(reason)
    C->>L: connection_closed(reason)
    L-->>C: on_error(reason)
    L-->>C: on_error for each pending request
    opt a turn was running
        C->>T: end()
    end
    C-->>U: errors and the last stderr lines
    C->>C: _drop_process()
    C-->>U: state stopped
```

- The chat does not restart the agent. The user clicks **Connect**, or sends a message, which connects first.
- The conversation stays on screen, but the new agent starts without it.
- The finished steps of the interrupted turn stay in the document and can be undone with **↶ undo**.
- The folders given to the chat are taken back, and the HTTP MCP server stops and frees its port.
- A program that cannot start takes the same path: `QProcessTransport._error` calls `on_exit` with the reason.
- When the chat itself stops the agent, it closes its stdin and terminates it. After 3 s (`TERMINATE_WAIT_MS`) it kills it. Late output is ignored through `_generation`.
