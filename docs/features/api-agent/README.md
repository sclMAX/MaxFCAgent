---
title: API agent
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/api_tools.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/api_dialog.py
  - freecad/maxfcagent/chat/keyring_store.py
verified: 6479ff1
status: current
---

# API agent

MaxFCAgent's own agent lets the chat use any model behind an OpenAI-compatible Chat Completions API. It runs inside FreeCAD: no agent program, no bridge and no MCP server.

Use cases:

- Add a provider with an address, a key and its models, or a server on this computer without a key.
- Chat with the model, which works through MaxFCAgent's tools and nothing else.
- Keep each key in the system keyring, bound to one server.

How to use it is in [Use a model through an API key](../../chat.md#use-a-model-through-an-api-key). What it sends and where the keys are is in [Security](../../security.md#api-keys).

## Components (C4 level 3)

```mermaid
flowchart TB
    ctrl["ChatController (chat feature)"]
    subgraph main["FreeCAD's main thread"]
        poll["PollTransport (timer)"]
        agent["ApiAgent"]
        tools["InProcessBridge"]
        dialog["ApiDialog"]
    end
    subgraph worker["Worker threads"]
        keyed["KeyedClient"]
        client["ApiClient"]
        keys["Keys"]
        store["KeyStore"]
    end
    registry["Tool registry"]
    server["Model server (external)"]
    keyring["System keyring (external)"]
    ctrl --> agent
    poll --> agent
    agent --> tools --> registry
    agent -->|"queue"| keyed
    dialog --> keys
    dialog -->|"Fetch list"| keyed
    keyed --> keys --> store --> keyring
    keyed --> client -->|"HTTPS"| server
```

| Component | Responsibility | Code |
|---|---|---|
| `ApiAgent` | The conversation, and the loop of one prompt: request, tool calls, request | `freecad/maxfcagent/chat/api_agent.py` |
| `ApiClient`, `Cancel` | One streamed HTTP request, with its limits, retries, proxy and cancel | `freecad/maxfcagent/chat/api_client.py` |
| `agent_tools`, `InProcessBridge` | The MCP server's tools over a registry in this process | `freecad/maxfcagent/chat/api_tools.py` |
| Preference functions (`entries`, `put`, `remove`) | The saved providers | `freecad/maxfcagent/chat/api_providers.py` |
| `Keys`, `KeyedClient`, `make_agent` | Keys in memory, the client of one chat, the agent of a new chat | `freecad/maxfcagent/chat/api_providers.py` |
| `ApiDialog` | Add or edit a provider | `freecad/maxfcagent/chat/api_dialog.py` |
| `KeyStore` | One key per provider in the system keyring, or in memory when that fails | `freecad/maxfcagent/chat/keyring_store.py` |

`PollTransport` is in `freecad/maxfcagent/chat/dock.py`, of the [chat](../chat/README.md) feature.

## How it fits in the chat

`ApiAgent` has the part of `AcpClient` that `ChatController` uses, and reports to the same listener. The controller sees one more agent, with these differences:

- `ChatController.start` skips the bridge, the environment, the sandbox and the MCP server for a provider with `kind: "api"`.
- It asks for no permissions. The tools write only in the [allowed folders](../../security.md#folders-the-tools-may-use), and FreeCAD asks the user before a tool uses one.
- Its only session option is the model.

## Tools

The model gets the MCP server's four tools: `find_commands`, `call_command`, `inspect_document` and `screenshot`. `call_command` reaches every command of the [tool registry](../tool-registry/README.md).

Without **This model accepts images**, `agent_tools` removes the `screenshot` tool and also the `view.screenshot` command. Otherwise `call_command` would return the picture as text.

## Threads

- A request, and any read of the keyring, runs on a worker thread. It only fills a queue.
- `ApiAgent.poll` runs on FreeCAD's main thread. It alone calls the listener and runs the tools, at most one in each call.
- The timer polls every 40 ms while there is work and every 250 ms otherwise (`API_POLL_MS`, `API_IDLE_MS`).
- The timer shares `gui_bridge`'s busy mark, so a tool of this agent never starts inside a call of the bridge, nor the other way round.

## On each operating system

The agent is the same on the three systems. Only the keyring changes:

| System | Keyring | How |
|---|---|---|
| Linux | Secret Service | The program `secret-tool`, which may need installing |
| macOS | Login Keychain | The system's `security` program |
| Windows | Credential Manager | `advapi32` through `ctypes` |

The sandbox is not a gap here, on any system: this agent has no process and no tools of its own.

CI runs the host tests on Linux, Windows and macOS. They use fakes for the three keyrings (`tests/host/test_keyring_store.py`).

## Depends on / used by

- Uses: the model server, and the system keyring.
- Uses: the [tool registry](../tool-registry/README.md), and the tool definitions and `run_tool` of the [MCP server](../bridge-mcp/README.md).
- Uses: `providers` and `install_dialog.Job` of [agent-providers](../agent-providers/README.md).
- Used by: the [chat](../chat/README.md).

## Open questions

- Which real providers besides OpenRouter have been tried? `odd/tasks/agent-config.md` (L40) records only that one. TBD (owner: sclMAX)
- Has a real macOS Keychain or Windows Credential Manager been tried? The same record says that only fakes were (L25). TBD (owner: sclMAX)

## See also

[Data](data.md) · [States](states.md) · [Flows](flows.md) · ADRs: [0004 API keys in the system keyring](../../adr/0004-api-keys-in-the-system-keyring.md), [0005 Own agent for API models](../../adr/0005-own-agent-for-api-models.md)
