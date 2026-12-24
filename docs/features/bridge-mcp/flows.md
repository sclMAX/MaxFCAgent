---
title: Feature — bridge and MCP flows
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/bridge_core.py
  - freecad/maxfcagent/gui_bridge.py
  - freecad/maxfcagent/headless_serve.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/chat/controller.py
  - mcp/maxfcagent_mcp.py
  - tools/freecadcmd-locked
verified: e2ad000
status: current
---

# Bridge and MCP flows

## A tool call over stdio

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent
    participant M as stdio MCP server
    participant F as Bridge file
    participant B as Bridge
    participant R as Registry
    A->>M: tools/call call_command
    M->>M: check the arguments
    M->>F: read port and token
    M->>B: connect to 127.0.0.1
    M->>B: request line with the token
    Note over B: next poll, on FreeCAD's main thread
    B->>B: check the token
    B->>R: call(tool, params)
    R-->>B: result or ToolError
    B-->>M: response line with the same id
    M-->>A: result, isError true on failure
```

- **Order.** Tool calls run one at a time on a worker thread. `ping`, `initialize` and `tools/list` are answered at once, also during a call (`serve`).
- **Reading the file each time.** A bridge started later, or restarted, is found without restarting the MCP server.
- **End of input.** When the agent closes stdin, the server answers the calls it already received and exits.

## Starting without a window

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent
    participant M as stdio MCP server
    participant L as freecadcmd-locked
    participant H as headless_serve.py
    A->>M: start with --headless
    M->>M: make a private 0700 folder
    M->>L: run with the bridge file and lock state paths
    L->>L: write waiting, then queue for the lock
    A->>M: initialize, tools/list
    M-->>A: answered at once
    A->>M: first tools/call
    M->>M: wait for the bridge file
    L->>H: write locked, run FreeCADCmd
    H->>H: start the bridge, write the bridge file
    M->>H: request line
    H-->>M: response line
    M-->>A: result
    A->>M: close stdin
    M->>L: SIGTERM, then SIGKILL after 5 s
    H->>H: stops when its launcher dies
```

- **Output.** FreeCAD's console goes to the server's stderr, because stdout carries only MCP.
- **Stopping.** `flock` does not pass `SIGTERM` on. On Linux the bridge asks for its own `SIGTERM` when its parent dies (`_term_on_parent_death`). This server gives it `/dev/null` as stdin, so the end of stdin does not apply here.
- **No document is open.** The agent has to call `document.create`. Screenshots answer `gui_required`.

## A tool call from the chat over HTTP

```mermaid
sequenceDiagram
    autonumber
    participant C as Chat controller
    participant G as Agent
    participant H as HTTP MCP server
    participant B as Bridge
    C->>B: start if not running
    C->>G: ACP initialize
    G-->>C: mcpCapabilities
    alt the agent takes HTTP and the server starts
        C->>H: start(bridge_file)
        C->>G: session/new with URL and secret
        G->>H: POST /mcp tools/call
        H->>H: check host, origin and secret
        H->>B: request line, from an HTTP thread
        B-->>H: response line, from the main thread
        H-->>G: 200 with the JSON-RPC answer
    else otherwise
        C->>G: session/new with the stdio server
    end
    C->>H: stop() when the session ends
```

- **Fallback.** Any failure to start the HTTP server leads to the stdio server, with a line in the chat. It needs a host `python3`; without one the session does not start.
- **Order.** `McpHttpServer.respond` holds a lock during `tools/call`, so calls run one at a time.
- **No deadlock.** The HTTP thread waits on a socket while the main thread keeps polling the bridge.

## When something fails

| Failure | What the agent gets | Code |
|---|---|---|
| No bridge file, or nothing listens | `isError` with how to start the bridge | `BridgeClient.unavailable` |
| Bridge file in a folder others can use | `isError`, "refusing to trust bridge file" | `_check_private` |
| Headless FreeCAD exited | `isError` with its exit code | `_check_child` |
| The launcher could not write its state | `isError` naming the state file | `_wait_for_child_file` |
| Wrong token | `isError` with `unauthorized`, and nothing runs | `BridgeProtocol._handle` |
| The tool failed | `isError` with the registry's error | `run_tool` |
| No answer in time | `isError`: the outcome is unknown, inspect before retrying | `BridgeClient.request` |

**A timeout does not cancel the tool.** FreeCAD keeps working, and the change may still be committed. That is why the message asks for `inspect_document` first.

**Retries.** The client tries the bridge file and the connection twice, 0.5 s apart. It never sends a request twice, so a call cannot run twice because of a retry.

## Timeouts

| Wait | Value | Where |
|---|---|---|
| Connect to the bridge | 5 s | `CONNECT_TIMEOUT` |
| Answer from the bridge | 120 s without receiving data | `CALL_TIMEOUT` |
| Headless FreeCAD start | 90 s after it leaves the lock queue | `HEADLESS_START_TIMEOUT` |
| Shared lock | 1800 s | `flock -w` in `tools/freecadcmd-locked` and `LOCK_WAIT_TIMEOUT` |
| Exit code of a FreeCAD that just dropped the connection | 2 s | `CHILD_EXIT_GRACE` |
| Headless process to end after `SIGTERM` | 5 s | `CHILD_GRACE` |

`tests/host/test_lock_path.py` fails if the two lock values differ. The limits on the bridge's side are in [Data](data.md#bridge-limits).
