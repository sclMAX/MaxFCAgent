---
title: API agent, states
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/keyring_store.py
verified: 6479ff1
status: current
---

# States

## A turn

No field names the state. `ApiAgent._step` reads it from the turn: whether there is a request under way (`inbox`), whether calls are waiting (`calls`), and whether it was cancelled.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Ready: prompt
    Ready --> Requesting: poll starts the thread
    Requesting --> RunningCalls: answer with tool calls
    RunningCalls --> RunningCalls: one call per poll
    RunningCalls --> Ready: no calls left
    Requesting --> Idle: answer, error or cancel
    RunningCalls --> Idle: cancel
    Ready --> Idle: cancel or 50 rounds
```

| From | To | Trigger | What the chat is told |
|---|---|---|---|
| Idle | Ready | `prompt`, with an open session and no other turn | |
| Ready | Requesting | The next `poll` | |
| Requesting | RunningCalls | A whole answer with tool calls | One `tool_call` update for each |
| RunningCalls | Ready | The last call has its result | A `tool_call_update` for each |
| Requesting | Idle | A whole answer without calls | `end_turn` |
| Requesting | Idle | An answer cut by its length or by a filter. Its calls do not run | `max_tokens` or `refusal` |
| Requesting | Idle | An error, or an unknown finish reason | `on_error` |
| Any of a turn | Idle | `cancel`, seen by the next `poll` | `cancelled` |
| Ready | Idle | 50 rounds of calls | `on_error` |

`close` ends everything from any state, and the listener is not called again.

## Where a key is

`KeyStore.where` gives the state: `keyring`, `session` or `None`.

```mermaid
stateDiagram-v2
    [*] --> None
    None --> Keyring: save, read back
    None --> Session: save, keyring failed
    Session --> Keyring: a later save works
    Keyring --> Session: a new key, keyring failed
    Session --> None: FreeCAD closes
    Keyring --> None: delete
    Session --> None: delete
```

## Findings

- After Keyring to Session the older key may still be in the keyring. It is not used while the new one is in memory, but it is used again after FreeCAD restarts.
- A delete that fails has already dropped the key in memory. The key in the keyring may stay, and since the provider is gone nothing in MaxFCAgent uses it.
