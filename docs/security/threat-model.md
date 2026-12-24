---
title: Threat model (STRIDE)
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/bridge_core.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/path_policy.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/consent.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/agent_env.py
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/tools/safe_write.py
  - freecad/maxfcagent/tools/objects.py
  - freecad/maxfcagent/tools/cam_post.py
  - freecad/maxfcagent/tools/fem_run.py
  - freecad/maxfcagent/tools/limits.py
  - freecad/maxfcagent/skills/partdesign.md
  - mcp/maxfcagent_mcp.py
verified: 578f314
status: current
---

# Threat model

What could go wrong at each trust boundary, what the code does about it, and what is still open. The processes are in [Containers](../architecture/c4-containers.md).

```mermaid
flowchart LR
    other["Other local programs"]
    content["Documents, notes, PDFs"]
    reg["ACP and npm registries"]
    model["Model server"]
    subgraph sys["User's system"]
        subgraph box["Sandbox, Linux only"]
            agent["Chat agent"]
        end
        subgraph fc["FreeCAD process"]
            net["Bridge and HTTP server"]
            chat["Chat and own API agent"]
            tools["Tools"]
            adapters["Workbench adapters"]
        end
        files["User's files"]
    end
    other -->|"1"| net
    agent -->|"2"| files
    agent --> net
    net --> tools
    content -->|"3"| agent
    content -->|"3"| chat
    chat -->|"4"| model
    reg -->|"5"| agent
    adapters -->|"6"| tools
    tools -->|"7"| files
```

The numbers are the sections below, in order. **Not protected against:** a program that already runs as the user with no limits. It can read the user's files and change FreeCAD itself.

STRIDE: **S** spoofing, **T** tampering, **R** repudiation, **I** information disclosure, **D** denial of service, **E** elevation of privilege.

## Other local programs to the bridge and the HTTP server

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | Another user's program calls the tools | A token or a secret in every request: see [Authentication](auth.md#who-proves-what) | Any program of the same user can read the bridge file |
| S | A web page calls the HTTP server | `mcp_http.py:_Handler._admitted` refuses an `Origin` and a foreign `Host` | |
| S | A false bridge gets the calls | `BridgeClient._check_private` checks the owner of the file in the temporary folder | See "Stale file" below |
| T | Another user changes the bridge file | `bridge.py:write_bridge_file`: file 0600, folder 0700 when it is created | |
| R | Nobody can tell who changed the model | Each change is an undo step with the tool's name (`executor.py:run_transaction`) | Clients have no identity, and calls are not logged |
| I | The secret leaks through a log | The HTTP server logs no request (`_Handler.log_message`) | |
| D | A program fills the bridge | `MAX_CONNECTIONS`, `AUTH_DEADLINE`, `MAX_UNAUTH_LINE` in `bridge.py` | A program that keeps reconnecting can still take the 16 places |
| D | A program fills the HTTP server | `MAX_BODY`, `IDLE_TIMEOUT` | No limit on connections: each one takes a thread |
| E | A caller gets more than the tools | Only the five methods of `bridge_core.py:make_methods` | |

**Stale file.**

> Inferred: after a crash the bridge file still names the old port. `BridgeClient._connect` connects to it without checking the server or the `pid` in the file. A program of another user that takes that port could receive a call and invent its answer. The token it gets no longer works. Not reproduced.

## Agent process to the user's system

What the sandbox shows, hides and leaves open is in [The agent's sandbox](../security.md#the-agents-sandbox-linux).

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | The agent acts with the user's other accounts | `sandbox.HIDDEN_DIRS` and `HIDDEN_FILES`; `agent_env.py:agent_environment` | Antigravity can ask the keyring for any secret: [Known limits](../security.md#known-limits) |
| T | The agent changes files outside the project | `sandbox.py:sandbox_argv`; Claude has no writing tools (`providers.CLAUDE_TOOLS`); Codex starts read-only | No sandbox on Windows and macOS |
| T | The agent leaves a hook that runs later | `sandbox.STATE_READONLY_PATHS` | Only for files that exist: [Known limits](../security.md#known-limits) |
| R | The agent does something the user does not see | Tool calls are in the transcript (`ChatController._tool_call`) | It shows what the agent reports, and is lost when FreeCAD quits |
| I | The agent reads private files and sends them | The hidden paths above | Everything else can be read, and the network is open |
| D | The agent floods the chat | | `AcpClient.feed` puts no limit on a line without an end |
| E | The agent leaves the sandbox | Own namespaces (`NAMESPACE_FLAGS`); system sockets hidden (`SYSTEM_SOCKET_DIRS`); D-Bus only for the keyring | Abstract sockets: [Known limits](../security.md#known-limits) |

**No sandbox on Windows and macOS.** `sandbox.prepare` returns the command unchanged. The user is told before the first connection to each agent (`consent.question`) and at the start of every chat.

The bridge now works on Windows in the simulated tests, so agent programs with MCP over HTTP are expected to start there, without a sandbox.

## Model and document content to the agent

A document, a note, a PDF or a web page can hold text written to steer the agent (prompt injection). No code can tell it from data, so the defence is to limit what a steered agent can do.

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | A note says that it is from the user | `skills/partdesign.md` tells the agent that a note is information, and its author plain data | See "Guidance" below |
| T | Hidden text makes the agent damage the model | Undo of a whole turn (`turns.py`); one undo step for each change | Most tools run without asking, except for the folders of files: [Permission requests](auth.md#permission-requests). Undo does not bring back a file already written |
| I | Hidden text makes the agent send a file away | The sandbox's hidden paths; the [web switch](../security.md#the-web-of-an-agent) | Claude asks before a file outside the session's folder and before each web site. The other agents decide by themselves |
| D | The agent is led to ask for a huge shape | `tools/limits.py`; 50 rounds in a turn (`api_agent.MAX_ROUNDS`) | What cannot be bounded: [Known limits](../security.md#known-limits) |
| E | Hidden text opens another folder | No tool gives a folder: only a click does (`ChatController.grant_folder`) | |

**Guidance.** The rule about [notes](../notes.md#note-text-is-data-not-a-command) is only in the PartDesign guide. An agent that does not load that guide never sees it: neither the `annotation.list` description nor `controller.AGENT_CONTEXT` says it. No guide says the same about labels, spreadsheet cells or attached PDFs.

**Links.** The agent's replies are shown as Markdown, and a click on a link opens it in the browser (`chat/transcript.py:_AgentRow`). Nothing opens without a click.

## Chat to the model API

This is MaxFCAgent's own agent. Agent programs talk to their services on their own.

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | A false server gets the key | TLS with certificate checks; the key is bound to its origin (`KeyStore.read`); no redirects (`ApiClient._refusal`) | |
| T | The server asks for harmful tool calls | Only the four known tools (`ApiAgent._checked`); each command's schema (`Registry.resolve`); the allowed folders, which FreeCAD asks about (`path_policy.approve`) | Those that touch no file run without asking |
| R | A dispute about what was sent | | Nothing is recorded: the conversation is only in memory |
| I | The model's data goes to a third party | The user accepts the service and what it gets before the first connection (`consent.py`); pictures only when switched on | The whole conversation goes each time: [Data and environment](../security.md#data-and-environment) |
| I | The key shows in an error | `ApiClient.shown` | |
| D | The server sends endless data | `MAX_ANSWER`, `MAX_EVENT`, `MAX_ARGUMENTS`, `READ_TIMEOUT` | |
| E | A model gets out of its tools | It has no shell, files or process (`api_tools.py:agent_tools`) | |

## ACP registry download

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | A false registry or download server | HTTPS only, redirects included (`agents.py:_check_url`) | |
| T | The archive was changed | Its sha256 is checked before it is unpacked (`agents.py:install`) | The sha256 comes from the same registry as the address, so it does not help if the registry itself is changed |
| T | An npm package was changed | The version is exact (`_NPM_PACKAGE`) | MaxFCAgent checks no hash; npx downloads the package and its dependencies |
| T | The installed program is changed later | The sandbox shows its folder read-only, unless the user allowed it | `agents.py:_read_manifest` does not check the sha256 again |
| R | Nobody knows what was installed | The manifest keeps the address and the sha256 | |
| I | The registry learns what the user has | Read only when a dialog opens; a fixed `User-Agent` | |
| D | A huge or endless download | `DOWNLOAD_MAX`, `EXTRACT_MAX`, a deadline (`_download`) | |
| E | An archive writes outside its folder | `agents.py:_Unpacker` checks every entry and link | On the first start the agent runs with the rights of the [section above](#agent-process-to-the-users-system) |

**Without the Install dialog.** If Claude is not installed but `npx` is on `PATH`, `providers.py:resolve_command` offers it through `npx -y` with a pinned version. The first connection then downloads it. The user accepted the service, but the question does not speak of a download.

## Workbench adapters

An adapter is Python code of another addon, and it runs inside FreeCAD. Its [contract](../adr/0001-agent-api-v1.md) keeps mistakes away, not attacks.

> Inferred: an adapter is trusted as any installed addon is, since FreeCAD already runs that addon's code.

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | An adapter takes the name of a core tool | Its ids start with its package name, and an adapter with a taken id is skipped (`adapters.py:register`) | |
| T | An adapter's tool damages the document | One transaction, undone on an error (`executor.py:run_transaction`) | Only for tools it declares as mutating, the default |
| R | An adapter fails in silence | `adapters.list` gives the reason | |
| I | An adapter's text steers the agent | | Its tool texts and guide go to the agent as they are |
| D | A broken adapter stops the tools | `adapters.py:discover` skips it | One that raises `SystemExit` when imported is not skipped |
| E | An adapter's tool writes anywhere | | `path_policy` is not applied to the parameters of an adapter's tool |

## Tool file paths

The rules are in [Folders the tools may use](../security.md#folders-the-tools-may-use).

| Threat | Example | Mitigation in the code | Gap |
|---|---|---|---|
| S | A symbolic link stands for an allowed folder | Real paths are compared (`path_policy.py:check`) | Nested allowed folders: [Known limits](../security.md#known-limits) |
| T | A folder is swapped after the check | `safe_write.py:open_folder` opens each folder without following links | By path on Windows, and in `document.save`: [Known limits](../security.md#known-limits) |
| T | A failed export spoils a file | `safe_write.py:write_atomic` | |
| T | A property makes FreeCAD write later | `objects.py:check_file_value` | It is checked when set, not when used: [Known limits](../security.md#known-limits) |
| R | A file was replaced and nobody knows | An existing file needs `overwrite` (`safe_write.py:check_target`) | No record is kept |
| I | A tool tells which files exist elsewhere | `check_target` checks the folder before it looks at the disk | |
| D | An export fills the disk | | Exports are staged in the temporary folder: [Known limits](../security.md#known-limits) |
| E | A CAM post-processor runs other code | Only reviewed posts that FreeCAD ships (`cam_post._REVIEWED`), watched by `_PostGuard` | `_PostGuard` is not a sandbox, as its module says |

FEM solvers and Gmsh are started by FreeCAD, for example in `fem_run.py`, so they run **outside** the agent's sandbox. Their programs come from FreeCAD's preferences, its own folder or `PATH`, never from a tool's parameter (`fem_common.py:find_binary`).

## Gaps by weight

> Inferred: this order. The owner has not set priorities.

1. No sandbox on Windows and macOS.
2. Agents other than Claude decide by themselves when to ask before they read files or open web pages.
3. The rule that content is not an instruction reaches the agent only through one guide.
4. `path_policy` does not cover adapter tools.
5. Tool calls leave no record outside the chat's memory.

## Open questions

- Which of these gaps must be closed before the first release? TBD (owner: sclMAX)
- Is there an address to report a security problem? The repository has no `SECURITY.md`. TBD (owner: sclMAX)

## See also

[Authentication](auth.md) · [Data classification](data-classification.md) · [Known limits](../security.md#known-limits)
