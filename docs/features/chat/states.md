---
title: Chat — states
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
  - freecad/maxfcagent/chat/topbar.py
  - freecad/maxfcagent/chat/transcript.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/turns.py
verified: 176e049
status: current
---

# States

No class holds a state field. The states come from a few attributes: `_transport`, `_client`, `client.session_id`, `client.closed` and `_turn_running`. Unless a table says otherwise, the code is in `ChatController`.

## Session

One agent (a process, or MaxFCAgent's own agent) has at most one session.

```mermaid
stateDiagram-v2
    [*] --> stopped
    stopped --> initializing: start()
    initializing --> opening: protocol v1 accepted
    opening --> ready: session created
    ready --> working: send()
    working --> ready: turn ends
    initializing --> unusable: request or write fails
    opening --> unusable: request or write fails
    ready --> unusable: write fails
    working --> unusable: write fails
    initializing --> stopped: other protocol version
    ready --> stopped: exit or close()
    working --> stopped: exit or close()
    unusable --> stopped: exit or close()
```

The agent can also exit, or `close()` be called, while initializing or opening: both lead to stopped. `start()` works from every state; it drops the current agent first.

`session_state` (`topbar.py`) reduces them to the four states of the dot. The dot is about the provider the selector shows: with another one picked and not connected yet, it also says "Not connected", and the chat that runs goes on.

| State here | Condition | Dot |
|---|---|---|
| stopped | `running` is false | Not connected |
| initializing, opening, unusable | `running`, but `can_attach` is false | Starting… |
| ready | `can_attach` and no turn | Ready |
| working | `_turn_running` | Working… |

| From | To | Trigger | Guard | Code |
|---|---|---|---|---|
| any | initializing | Connect, New chat, a message sent without a connection, or the agent in use was installed again or updated | The service is accepted (`may_start`), and the provider, bridge, folder and sandbox steps all work; else the state is stopped and an error is shown | `start`, `ChatDock._connect` in `dock.py` |
| initializing | opening | `initialize` answered with version 1 | An MCP server entry can be made | `AcpClient._handle_response`, `on_initialized` |
| initializing | stopped | Another protocol version, or no MCP server entry | — | `on_version_mismatch`, `on_initialized` |
| opening | ready | `session/new` answered with a `sessionId` | A non-empty string | `AcpClient._handle_response`, `on_session_created` |
| initializing, opening | unusable | The agent answers the request with an error, or a write fails | — | `on_error` |
| ready | working | The user sends a message | `can_send`, text not blank, every attachment accepted, `turns.begin` works | `send` |
| working | ready | Any end of the turn | — | `_end_turn` |
| ready, working | unusable | A write to the agent fails | — | `AcpClient._send`, `connection_closed` |
| any but stopped | stopped | The process exits, crashes or cannot start | Callback of the current `_generation` | `_on_exit`, `_drop_process` |
| any but stopped | stopped | Disconnect, the dock closes or FreeCAD quits | — | `close`, `ChatDock._disconnect`, `ChatDock.closeEvent`, `_quit` in `dock.py` |

Every way out goes through `_drop_process`. In this order it takes back the session's folders, cancels the pending permission requests, ends the turn, terminates the transport, stops what the sandbox started and stops the HTTP MCP server.

## Turn

A turn is everything the agent does for one message. The controller has the flags; `turns.py` has the undo records (see [Data](data.md#turn-and-undo-records)).

```mermaid
stateDiagram-v2
    [*] --> none
    none --> running: send()
    running --> cancelling: stop()
    cancelling --> finished: agent answers the prompt
    running --> finished: agent answers, error or exit
    cancelling --> finished: error or exit
    finished --> undone: undo_turn()
    finished --> finished: undo refused
    finished --> running: send()
    undone --> running: send()
```

| From | To | Trigger | Guard | Code |
|---|---|---|---|---|
| none, finished, undone | running | `send` | No turn is running | `send`, `turns.begin` |
| running | cancelling | Esc or the round button | The connection is open | `stop`, `AcpClient.cancel` |
| running, cancelling | finished | `session/prompt` answered, with any `stopReason` | — | `on_prompt_finished`, `_end_turn` |
| running, cancelling | finished | `session/prompt` fails, or the connection closes | `method == "session/prompt"` | `on_error`, `_end_turn` |
| running, cancelling | finished | The agent is dropped | — | `_drop_process`, `_end_turn` |
| finished | undone | The user clicks **↶ undo** | `can_undo`, and `turns._check` accepts every document | `undo_turn`, `turns.undo_turn` |

"cancelling" is not stored: `_turn_running` stays true until the agent answers. `_end_turn` is the only place that ends a turn, so each `turns.begin` has one `turns.end`.

`turns.undo_turn` refuses, and changes nothing, when a document was closed, was edited by hand during the turn or changed after it, when the turn undid older steps, or when FreeCAD no longer has the turn's steps. The user guide explains the cases in [Undo a turn](../../chat.md#undo-a-turn).

## Permission request

```mermaid
stateDiagram-v2
    [*] --> pending: request during a turn
    [*] --> cancelled: request outside a turn
    [*] --> rejected: malformed or repeated id
    pending --> selected: the user clicks an option
    pending --> cancelled: stop, turn end, agent dropped
    pending --> cancelled: the agent withdraws it
    pending --> lost: connection closed
    selected --> [*]
    cancelled --> [*]
    rejected --> [*]
    lost --> [*]
```

| From | To | Trigger | Code |
|---|---|---|---|
| — | pending | `session/request_permission` while a turn runs | `AcpClient._handle_request`, `on_permission_request` |
| — | cancelled | The same request with no turn running | `on_permission_request` |
| — | rejected | An id already pending (-32600), or no `options` list (-32602) | `AcpClient._handle_request` |
| pending | selected | A click on an offered option | `choose_permission`, `AcpClient.respond_permission` |
| pending | cancelled | Stop | `stop`, `AcpClient.cancel` |
| pending | cancelled | The turn ends or the agent is dropped | `_end_turn`, `_drop_process`, `AcpClient.cancel_permissions` |
| pending | cancelled | `$/cancel_request` from the agent | `AcpClient._handle_cancel_request`, `on_permission_cancelled` |
| pending | lost | The connection closed, so nothing can be answered | `AcpClient.connection_closed` |

Only `choose_permission` sends a `selected` answer, and only a click calls it. The class `PermissionSafetyProbes` in `tests/host/test_chat_controller.py` guards this.

## Tool call

The agent owns this state. `_tool_call` stores whatever `status` it sends, without checking the order or the value. `step_symbol` (`transcript.py`) shows it:

| Status | Shown as |
|---|---|
| `completed` | ✓ done |
| `failed` | ✗ failed |
| `pending`, `in_progress` or any other | ◌ running |

A tool call the agent reports for the first time starts as `pending`. A group shows "◌ running" while any of its steps does (`group_summary`).

## Findings

Seen in the code at `e2ad000`, before Connect was added. The main case of the first five was also reproduced with the fake agent of the host tests.

1. **A step can say "running" for ever.** When the agent exits, or a turn is cancelled without a last update from the agent, the tool entry keeps `pending` or `in_progress`. `_end_turn` does not touch it, and `_drop_process` forgets the entry without closing it.
2. **A dead session shows "Starting…".** In the unusable state the process still runs, so `session_state` returns `starting`. The error is in the transcript, but only New chat, Disconnect or the agent's exit ends that state.
3. **The undo link stays after a refusal.** `undo_turn` clears `_finished_turn` only on success. The link is also shown after a turn that left no steps. After FreeCAD's own undo fails midway, `turns` has already forgotten the turn, but the link is still there.
4. **Undo outlives the session.** New chat does not reset `_finished_turn`, so the last turn of the earlier agent can still be undone.
   > Inferred: this is harmless, since `turns` checks the documents again.
5. **A permission card can have no buttons.** The client only checks that `options` is a list. With an empty list, or one without usable options, the card has nothing to click and only Stop ends the wait.
6. **No time limit on the agent.** Nothing limits how long `initialize`, `session/new` or a prompt may take, nor how long an agent may ignore `session/cancel`. New chat or Disconnect is the way out.
7. **A failed send forgets the undo of the turn before it.** `send` calls `turns.begin` before it writes. If the write fails, `_end_turn` stores an empty turn as the last one.
8. **Another MCP client's calls count as the turn's.** `turns` counts every registry call made while a turn runs, and does not know who made it.
   > Inferred: if another program uses the bridge at the same time, **↶ undo** also undoes its steps.

A permission request that arrives after Stop, before the turn ends, gets a card again. This is intended: see `test_request_after_stop_stays_answerable_and_a_second_stop_cancels_it`.
