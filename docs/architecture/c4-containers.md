---
title: Containers (C4 level 2)
owner: sclMAX
sources:
  - freecad/maxfcagent/init_gui.py
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/gui_bridge.py
  - freecad/maxfcagent/headless_serve.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_tools.py
  - mcp/maxfcagent_mcp.py
  - tools/freecadcmd-locked
verified: 176e049
status: current
---

# Containers

MaxFCAgent ships as one addon folder, but it runs as several processes. There is no server and no database of its own: models stay in FreeCAD documents and settings in FreeCAD's preferences.

## Chat inside FreeCAD

```mermaid
flowchart LR
    user(["CAD user"])
    subgraph gui["FreeCAD GUI process"]
        dock["Chat dock<br/><i>PySide</i>"]
        own["Own API agent<br/><i>chat/api_agent.py</i>"]
        http["MCP over HTTP<br/><i>127.0.0.1, daemon threads</i>"]
        bridge["Bridge<br/><i>127.0.0.1, JSON lines</i>"]
        reg["Tool registry"]
    end
    agent["Agent process<br/><i>ACP agent, in bwrap on Linux</i>"]
    model["Model API (external)"]

    user --> dock
    dock <-->|"ACP over stdio"| agent
    dock --> own
    own -->|"HTTPS"| model
    agent -->|"MCP, Bearer secret"| http
    http -->|"Token"| bridge
    own -->|"In-process calls"| reg
    bridge -->|"GUI main thread"| reg
```

MaxFCAgent's own API agent has no process: it calls the tools inside FreeCAD (`chat/api_tools.py`), without the socket, over a registry of its own. Only its HTTPS requests run in other threads.

If the agent does not advertise MCP over HTTP, or the HTTP server cannot start, the agent starts the stdio MCP server below instead.

## Agent outside FreeCAD

```mermaid
flowchart LR
    client["MCP client<br/><i>Claude Code, Codex, ...</i>"]
    stdio["MCP server<br/><i>host python3, stdio</i>"]
    file[/"Bridge file<br/><i>JSON, mode 0600</i>"/]
    subgraph fc["FreeCAD, GUI or headless"]
        bridge["Bridge"]
        reg["Tool registry"]
    end
    client -->|"JSON-RPC over stdio"| stdio
    stdio -->|"Reads address and token"| file
    bridge -->|"Writes at start"| file
    stdio -->|"JSON lines over 127.0.0.1"| bridge --> reg
```

With `--headless <FreeCADCmd>` the MCP server starts a private FreeCAD that runs `headless_serve.py`. Without it, it uses the bridge of a FreeCAD that is already open.

| Container | Technology | Responsibility | Code | Runs when |
|---|---|---|---|---|
| Addon in the FreeCAD GUI | FreeCAD's Python, PySide | Chat, bridge, tools, preferences | `freecad/maxfcagent/` | FreeCAD loads the addon |
| MCP over HTTP | `http.server`, standard library | Serves the MCP tools to the chat's agent | `freecad/maxfcagent/mcp_http.py` | A chat session starts with an agent that supports it |
| MCP server over stdio | Host `python3` 3.10 or later, standard library | Serves the MCP tools to any MCP client | `mcp/maxfcagent_mcp.py` | An MCP client starts it |
| Headless FreeCAD | `FreeCADCmd` | Bridge and tools without a GUI: no screenshots, no selection | `freecad/maxfcagent/headless_serve.py` | The MCP server runs with `--headless` |
| Agent process | Third-party program | Holds the conversation with its model and asks for tools | started from `freecad/maxfcagent/chat/` | The user connects the chat |

## Where data lives

| Data | Place |
|---|---|
| Models and [notes](../features/annotations/README.md) | The user's FreeCAD documents |
| Settings | FreeCAD preferences, see [config](../operations/config.md) |
| API keys | System keyring, see [Security](../security.md#api-keys) |
| Installed agents | `<FreeCAD user data dir>/MaxFCAgent` (`providers.install_root`) |
| Chat folder of an unsaved document | `~/MaxFCAgent/<date-time>` |
| Bridge address and token | Bridge file, removed when the bridge stops |

## Rules that hold everywhere

- **One thread touches FreeCAD.** The bridge has no thread of its own: a Qt timer in the GUI, or the main loop when headless, calls `Bridge.poll()`. The own API agent is polled from the GUI thread too. Tools run there, one at a time.
- **Nothing listens beyond this computer.** The bridge and the HTTP server bind `127.0.0.1` (`bridge.HOST`), and both ask for a secret on every connection or request.
- **One tool surface.** `mcp_http.py` loads `mcp/maxfcagent_mcp.py` as a module, so HTTP and stdio offer the same tools.

The details are in [bridge-mcp](../features/bridge-mcp/README.md) and [chat](../features/chat/README.md).
