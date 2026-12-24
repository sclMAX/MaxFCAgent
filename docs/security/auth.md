---
title: Authentication and authorization
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/bridge_core.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/path_policy.py
  - freecad/maxfcagent/approval.py
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/agent_env.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/api_tools.py
  - freecad/maxfcagent/chat/keyring_store.py
  - mcp/maxfcagent_mcp.py
verified: 578f314
status: current
---

# Authentication and authorization

MaxFCAgent has no users, accounts or roles. Programs prove that they were given a secret, and what each one may do depends on what kind of program it is.

```mermaid
flowchart LR
    user(["User"])
    client["MCP client outside FreeCAD"]
    agent["Chat agent"]
    subgraph fc["FreeCAD process"]
        http["HTTP MCP server"]
        bridge["Bridge"]
        api["Own API agent"]
        tools["Tools"]
    end
    file[/"Bridge file, 0600"/]
    keyring["System keyring"]
    model["Model server"]
    user -->|"answers permission requests"| agent
    client -->|"reads the token"| file
    client -->|"bridge token"| bridge
    agent -->|"Bearer secret"| http
    http -->|"bridge token"| bridge
    bridge --> tools
    api -->|"same process, no secret"| tools
    keyring -->|"key, for one origin only"| api
    api -->|"API key over TLS"| model
```

## Who proves what

| Who | To whom | Proof | Checked in |
|---|---|---|---|
| Any program that wants tools | Bridge | The bridge token, in every request | `bridge_core.py:BridgeProtocol._handle` |
| Chat agent | HTTP MCP server | The session's secret, in every request | `mcp_http.py:_Handler._admitted` |
| Bridge file in the shared temporary folder | MCP server | It and its 0700 folder belong to this user | `maxfcagent_mcp.py:BridgeClient._check_private` |
| Own API agent | Model server | The API key | The server |
| Model server | Own API agent | Its TLS certificate, except on this computer | `api_client.py:_Exchange.start` |
| Chat agent | Its own service | Its own sign-in | The agent; MaxFCAgent takes no part |

The proof says that a program was given a secret, not which program it is.

### The bridge

- The token is new on every start (`bridge.py:Bridge.start`) and is compared in constant time.
- It is written to the bridge file, which is 0600 (`bridge.py:write_bridge_file`). Any program of the same user can read it.
- The token is checked before the method and its parameters.
- A connection without a valid token is closed after 5 seconds (`AUTH_DEADLINE`).

The file's place and format are in [Bridge file](../features/bridge-mcp/data.md#bridge-file).

### The HTTP server

`_Handler._admitted` checks each request in this order:

1. The server still runs, else 503.
2. `Host` is `127.0.0.1` or `localhost` with the right port, else 403.
3. There is no `Origin` header, else 403. This and the check before it stop a web page in the user's browser.
4. `Authorization` is `Bearer <secret>`, compared in constant time, else 401.
5. The path is `/mcp`, else 404.

The secret is given to the agent in ACP `session/new` (`acp/client.py:maxfcagent_mcp_http_server`).

## Permission requests

An ACP agent may ask before a tool call. The chat shows its question, and only the user's click approves it (`controller.py:ChatController.choose_permission`). A request outside a turn is cancelled at once (`ChatController.on_permission_request`).

**MaxFCAgent asks on its own only about folders.** With the FreeCAD window, the user is asked before a tool reads or writes in a folder, whichever agent calls it (`path_policy.py:check`; see [Security](../security.md#folders-the-tools-may-use)). For everything else the agent decides when to ask:

| Agent | What runs without asking |
|---|---|
| Claude | `providers.CLAUDE_PREAPPROVED`: every MaxFCAgent tool. By its own default, reading and searching in the session's folder. A file outside it, each web site and anything else asks |
| Codex | Codex decides. In the [spike](../../odd/spikes/phase5-http-mcp.md) it approved the MCP call by itself |
| Gemini, Antigravity, custom command | The agent decides. In the same spike Antigravity did not ask |
| Own API agent | Everything it can do: it has only MaxFCAgent's tools |
| MCP client outside FreeCAD | That client decides. Before **Start agent bridge** starts the bridge, the user is told what a client can do (`commands.py:StartBridge`) |

`providers.ALLOWED_MODES` keeps an agent from being switched to a mode that approves more: Codex only `read-only`; Claude only `default`, `plan` and `dontAsk`. It is enforced in `controller.py:ChatController._mode_allowed`.

The decisions are L4 and L5 of [release-0.1.md](../../odd/tasks/release-0.1.md) for Claude and the folders and L23 of [agent-config.md](../../odd/tasks/agent-config.md) for the API agent.

## Actor and capability

| Capability | Claude | Codex | Gemini, Antigravity, custom | MCP client outside | Own API agent | Workbench adapter | Other local program |
|---|---|---|---|---|---|---|---|
| Call MaxFCAgent's tools | yes | yes | yes | with the token | yes | runs inside FreeCAD | same user: yes, with the token. Other user: no |
| Own shell | no | read-only | yes | its own rules | no | any code | its own rules |
| Read files by itself | yes | yes | yes | its own rules | no | yes | its own rules |
| Write files by itself | no | no | yes, within the sandbox | its own rules | no | yes | its own rules |
| Own web tools | yes, can be switched off | yes, can be switched off | Gemini's can be switched off | its own rules | no | any code | its own rules |
| Get pictures of the 3D view | yes | yes | yes | yes | only if the provider accepts images | yes | with the token |
| Add an allowed folder | no | no | no | no | no | not limited | its own rules |
| Get an API key from MaxFCAgent | no | no | no | no | its client does, the model does not | not limited | no |

- **MaxFCAgent's tools** write only in the [allowed folders](../security.md#folders-the-tools-may-use), whoever calls them.
- **The sandbox** exists only on Linux. Elsewhere "within the sandbox" means no limit.
- **An adapter** is Python code inside FreeCAD. Nothing isolates it.
- **"No" for API keys** means that MaxFCAgent does not give them. A program can still ask the unlocked keyring: see [Known limits](../security.md#known-limits).

Where each limit is enforced:

| Limit | Enforced in |
|---|---|
| Claude's own tools, settings and connectors | `providers.py:session_meta`, applied by `claude-agent-acp` |
| Codex read-only, its apps off | `agent_env.py:agent_environment`, applied by `codex-acp` |
| The web switch | `web_switch.py:turn_off` and `providers.py:session_meta` |
| What an agent program may write and see | `sandbox.py:prepare` |
| The environment of an agent program | `agent_env.py:agent_environment` |
| Files a tool may read or write | `path_policy.py:check` |
| The question before a tool uses a folder | `path_policy.py:approve`, `approval.py:ask` |
| Folders for one chat | `path_policy.py:grant_session_folder`, called only from `ChatController.grant_folder` |
| Tools and pictures of the own API agent | `api_tools.py:agent_tools` |
| No file or terminal access through ACP | `acp/client.py:CLIENT_CAPABILITIES` |

## Secrets

| Secret | Lives in | Renewed |
|---|---|---|
| Bridge token | FreeCAD's memory and the bridge file | On every bridge start |
| HTTP secret | FreeCAD's memory, and the agent that got it | For each chat session |
| API key | System keyring; memory after the first use | When the user saves another one |
| An agent's sign-in | The agent's own folder, or the keyring for Antigravity | By the agent |

An API key is bound to one origin:

- `keyring_store.py:KeyStore.read` gives it only for the scheme, host and port it was saved for.
- `api_client.py:ApiClient` refuses `http://` except on this computer, and follows no redirect.
- `ApiClient.shown` removes it from the errors.

MaxFCAgent never gives an API key to an agent program. An agent does get the variables of its own provider, for example `ANTHROPIC_*`, if the user has them set.

## Windows

Windows has no `os.getuid()`, so there the bridge file's owner is not checked. The file is in `%LOCALAPPDATA%` instead of a shared temporary folder (`bridge.py:bridge_file_path`, `maxfcagent_mcp.py:fallback_bridge_file`).

> Inferred: other users cannot write there, because Windows gives that folder only to its user and the administrators. Not checked on a real Windows. `XDG_RUNTIME_DIR` is ignored there. With `MAXFCAGENT_BRIDGE_FILE` the user picks the folder and answers for it: in a shared one, another user could read the token.

## Open questions

- Who will check the permissions of the bridge file on a real Windows? TBD (owner: sclMAX)

## See also

[Data classification](data-classification.md) · [Threat model](threat-model.md) · [Security guide](../security.md) · ADRs: [0002](../adr/0002-mcp-over-http-inside-freecad.md), [0003](../adr/0003-sandbox-the-agent-process.md), [0004](../adr/0004-api-keys-in-the-system-keyring.md)
