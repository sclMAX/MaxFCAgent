---
title: Feature — bridge and MCP
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/bridge_core.py
  - freecad/maxfcagent/gui_bridge.py
  - freecad/maxfcagent/headless_serve.py
  - freecad/maxfcagent/mcp_http.py
  - mcp/maxfcagent_mcp.py
  - tools/freecadcmd-locked
verified: 6479ff1
status: current
---

# Bridge and MCP

The bridge is a small server inside FreeCAD that runs [registry](../tool-registry/README.md) calls on the thread that may touch FreeCAD. The MCP servers translate the Model Context Protocol (MCP), which agents speak, into bridge requests.

Main uses:

- **An agent outside FreeCAD** (Claude Code, Codex and others) starts the stdio MCP server, which talks to a running FreeCAD.
- **The same without a window:** with `--headless`, the stdio server starts its own private FreeCAD.
- **An agent in the chat** connects to an MCP server over HTTP inside FreeCAD, so it needs no host `python3`.

Setup commands are in the [project README](../../../README.md#use-it-from-outside-freecad) and, for `--headless`, in [Development](../../development.md#without-a-gui).

## Components

```mermaid
flowchart LR
    ext["Agent outside FreeCAD"]
    chat["Agent started by the chat"]
    stdio["maxfcagent_mcp.py<br/>stdio MCP server"]
    file["Bridge file"]
    subgraph fc["FreeCAD process"]
        http["mcp_http<br/>HTTP MCP server"]
        bridge["Bridge"]
        core["BridgeProtocol"]
        registry["Tool registry"]
    end
    ext -->|"JSON-RPC on stdio"| stdio
    chat -->|"HTTP on 127.0.0.1"| http
    chat -.->|"fallback, stdio"| stdio
    stdio -->|"JSON lines on 127.0.0.1"| bridge
    http -->|"JSON lines on 127.0.0.1"| bridge
    bridge -->|"writes"| file
    stdio -->|"reads port and token"| file
    http -->|"reads port and token"| file
    bridge --> core --> registry
```

| Component | Responsibility | Code |
|---|---|---|
| `Bridge` | Socket on 127.0.0.1, bridge file, connection limits and deadlines | `freecad/maxfcagent/bridge.py` |
| `BridgeProtocol`, `make_methods` | Parse a line, check the token, dispatch, answer; no sockets, no FreeCAD | `freecad/maxfcagent/bridge_core.py` |
| GUI bridge | Polls the bridge from a Qt timer on the main thread | `freecad/maxfcagent/gui_bridge.py` |
| Headless bridge | Polls the bridge from the main loop of `FreeCADCmd` | `freecad/maxfcagent/headless_serve.py` |
| stdio MCP server | MCP tools, bridge client, headless child process | `mcp/maxfcagent_mcp.py` |
| `McpHttpServer` | The same MCP tools over HTTP, in threads of the FreeCAD process | `freecad/maxfcagent/mcp_http.py` |
| Launcher | Runs the test copy of `FreeCADCmd` 26.3 under a lock shared by all agent sessions | `tools/freecadcmd-locked` |

## Design rules

- **The bridge has no thread.** Its owner calls `poll()`. Requests run one at a time, in arrival order, so FreeCAD is touched only from its own thread.
- **The HTTP server never touches FreeCAD.** Its threads send each tool call through the bridge socket, as the stdio server does.
- **One MCP implementation.** `mcp_http.mcp_module()` loads `mcp/maxfcagent_mcp.py` as a module, so both transports share tools, schemas and version negotiation.
- **Loopback and a token.** Both servers bind only 127.0.0.1 on a port the system picks. The bridge needs a new token per start; the HTTP server, a secret per server.
- **The bridge does not start on its own.** The user runs **Start agent bridge**, or connects the chat to an agent (`ChatController.start`). The command first says what a program that connects can do and asks whether to start it (No by default). The report view says the same at every start.
- **A dialog holds the queue.** While FreeCAD asks the user about a [folder](../../security.md#folders-the-tools-may-use), no other request runs. The dialog closes as a refusal 50 seconds after its call began: below the usual 60 seconds of MCP clients and the MCP server's own 120. It also closes when the client connected to the bridge leaves (`Bridge.client_gone`). For an agent of the chat that client is the HTTP server inside FreeCAD, so the agent's own leaving is not seen.

## MCP tools

An agent sees four MCP tools, not the whole registry:

| MCP tool | Bridge method | Registry call |
|---|---|---|
| `find_commands` | `find` | `Registry.find` |
| `call_command` | `call` | `Registry.call` |
| `inspect_document` | `inspect` | `document.inspect` |
| `screenshot` | `screenshot` | `view.screenshot` |

The `initialize` answer also carries instructions: how to use these tools, and the index of modelling guides from `skill_index.py`. If the index cannot be loaded, the server still starts.

## Depends on / used by

- **Uses:** the [tool registry](../tool-registry/README.md); for the stdio server, a host `python3` 3.10 or later.
- **Used by:** agents outside FreeCAD, the [chat](../chat/README.md) and its [providers](../agent-providers/README.md), and `tools/run_eval.py`.
- **Related:** the [API agent](../api-agent/README.md) does not use the socket. It gives the same request lines to a `BridgeProtocol` in its own process.

## Platforms

CI runs the host tests on Linux, Windows and macOS, and those inside FreeCAD on Linux only.

- **Windows** has no `os.getuid()`. The bridge file is in `%LOCALAPPDATA%\maxfcagent`, a folder of the user, and no owner is checked, so `XDG_RUNTIME_DIR` is ignored. A headless bridge does not stop on the end of a piped stdin there, because `select` takes only sockets: started by hand with one, it exits. Ending the MCP server ends its headless FreeCAD at once, and FEM solvers it started go on. CI runs the host tests on Windows, without FreeCAD; nobody has run the addon on a real one.
- **macOS and other systems without Linux's `prctl`.** A headless bridge does not get the signal sent when its launcher dies. `SIGTERM` and the end of a piped stdin still stop it (`_term_on_parent_death`).
- **`tools/freecadcmd-locked`** needs `flock` and an extracted Linux copy of FreeCAD in `.freecad-test/26.3/`. `--headless` accepts any other `FreeCADCmd` path.

## Findings

- The MCP `screenshot` tool offers the view `back`, but `view.screenshot` accepts `rear`. An agent that asks for `back` gets `invalid_params`. The tool also declares a minimum size of 1 pixel, and the registry needs at least 16.
- The MCP server has a version of its own (`SERVER_VERSION`), apart from `__version__`. Both are `1.0.1` today, and no test compares them.
- Two FreeCAD processes that use the same bridge file path do not stop each other. The last one to start replaces the file, so new clients reach only that one.
- `Mcp-Session-Id` is only sent. The HTTP server does not check it, and `DELETE` answers 200 without ending anything. The secret is what controls access.

## Open questions

- Which version should the MCP server report? TBD (owner: sclMAX)

## See also

[Data](data.md) · [States](states.md) · [Flows](flows.md) · ADR: [0002, MCP over HTTP inside FreeCAD](../../adr/0002-mcp-over-http-inside-freecad.md) · [Runbook: bridge unreachable](../../operations/runbooks/bridge-unreachable.md)
