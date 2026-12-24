---
title: Feature — bridge and MCP states
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/gui_bridge.py
  - freecad/maxfcagent/headless_serve.py
  - freecad/maxfcagent/mcp_http.py
  - mcp/maxfcagent_mcp.py
verified: e2ad000
status: current
---

# Bridge and MCP states

## The bridge in the FreeCAD window

```mermaid
stateDiagram-v2
    [*] --> Stopped
    Stopped --> Idle: start()
    Idle --> Busy: timer poll begins
    Busy --> Idle: poll ends
    Busy --> StopPending: stop() during a request
    Busy --> StopPending: 100 failed polls in a row
    StopPending --> Stopped: poll ends
    Idle --> Stopped: stop() or FreeCAD quits
```

These are the values of `_state` in `gui_bridge.py`. The names are descriptive; the code keeps `bridge`, `busy` and `stop_requested`.

| From | To | Trigger | Code |
|---|---|---|---|
| Stopped | Idle | **Start agent bridge**, or the chat needs the bridge | `start` |
| Idle | Busy | The timer fires, every 50 ms (`POLL_MS`) | `_poll` |
| Busy | StopPending | A stop asked from an event loop that a tool started | `stop` |
| Busy | StopPending | `MAX_CONSECUTIVE_FAILURES` (100) failed polls in a row | `_poll_failed` |
| StopPending | Stopped | The current poll ends | `_poll` |
| Idle | Stopped | **Stop agent bridge**, or `aboutToQuit` | `stop` |

- **Busy protects FreeCAD.** A tool may run a nested event loop, in which the timer fires again. The poll then returns at once, so a second request never starts inside the first.
- **The API agent shares the mark.** `PollTransport` in `chat/dock.py` sets the same `busy` value, so its tools and the bridge's never overlap.
- **`start()` is safe to repeat.** With the bridge running, it only prints the address again.

## The headless bridge

It is running from `Bridge().start()` until one of these asks it to stop: `SIGTERM`, the end of stdin when stdin is a pipe or a socket, or the death of the launcher on Linux. It then kills the FEM solvers still running, removes the bridge file and exits. If the launcher is already gone at start, it exits without serving.

## A bridge connection

```mermaid
stateDiagram-v2
    [*] --> Refused: 16 connections open
    [*] --> Unauthenticated: accepted
    Unauthenticated --> Authenticated: line with a valid token
    Unauthenticated --> Closed: 5 s deadline or a limit
    Authenticated --> Paused: over 1 MiB unread
    Paused --> Authenticated: output drains
    Paused --> Closed: 30 s with no byte written
    Authenticated --> Closing: peer ends or line too long
    Closing --> Closed: output written
    Refused --> Closed: peer ends or 1 s
    Closed --> [*]
```

- **Authenticated** only lifts the deadline. Every request still has to carry the token.
- **A slow tool does not expire a waiting client.** A connection with data ready is checked after its data is read, so a token that arrived in time counts.
- **The 30 s limit** also applies outside Paused, whenever output is waiting.
- A connection error closes the connection from any state.

## The private headless FreeCAD, seen by the MCP server

```mermaid
stateDiagram-v2
    [*] --> Starting: --headless
    Starting --> WaitingForLock: launcher says waiting
    WaitingForLock --> Starting: launcher says locked
    Starting --> Ready: bridge file appears
    Starting --> Unavailable: 90 s or the process exits
    WaitingForLock --> Unavailable: 1890 s or the process exits
    Ready --> Unavailable: the process exits
```

The 90 s (`HEADLESS_START_TIMEOUT`) count from the moment FreeCAD starts, not from the wait for the lock. The limit on the wait is `LOCK_WAIT_TIMEOUT` (1800 s) plus those 90 s, although the launcher normally gives up first, at 1800 s.

The states are checked only when a tool is called (`BridgeClient._wait_for_child_file`). The server does not start a new FreeCAD after a failure: the MCP server has to be restarted.

## The HTTP MCP server

It is created running (`mcp_http.start`) and `stop()` ends it for good. The chat makes one per session and stops it when the session's process is dropped (`ChatController._drop_process`). After the stop, a connection still open gets 503. A request already running ends on its own.

## Findings

- `Bridge.stop()` closes sockets without waiting for unread output, so a client may lose the end of its last response.
- A stale bridge file after a crash is normal. The client reports "nothing answers" and the next start replaces the file.
