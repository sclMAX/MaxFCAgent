---
title: System context (C4 level 1)
owner: sclMAX
sources:
  - package.xml
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/keyring_store.py
  - freecad/maxfcagent/adapters.py
  - mcp/maxfcagent_mcp.py
verified: ad6c96c
status: current
---

# System context

MaxFCAgent is a FreeCAD addon that lets an AI agent inspect and change CAD models. The agent works through one typed tool registry (`freecad/maxfcagent/registry.py`), either from a chat inside FreeCAD or from a program outside it that speaks MCP.

```mermaid
flowchart LR
    user(["CAD user"])
    dev(["Workbench developer"])
    system["<b>MaxFCAgent</b><br/>FreeCAD addon"]
    freecad["FreeCAD 26.3+"]
    chatagent["Chat agents<br/>Claude, Codex, Gemini,<br/>Antigravity, custom"]
    mcpagent["Agents outside FreeCAD<br/>any MCP client"]
    api["Model APIs<br/>OpenAI-compatible"]
    registry["ACP registry"]
    keyring["System keyring"]
    solvers["FEM solvers, Gmsh"]
    wb["Other workbenches"]

    user -->|"Chats, attaches, undoes turns"| system
    system -->|"Reads and changes documents"| freecad
    system <-->|"ACP over stdio, tools over MCP"| chatagent
    mcpagent -->|"Calls tools over MCP"| system
    system -->|"Sends the conversation over HTTPS"| api
    system -->|"Downloads agents the user installs"| registry
    system -->|"Stores API keys"| keyring
    system -->|"Runs as external programs"| solvers
    dev -->|"Writes agent_tools.py"| wb
    wb -->|"Adds tools through AGENT_API v1"| system
```

| Actor or system | Role | Integration | More |
|---|---|---|---|
| CAD user | Talks to the agent and owns the model | Chat dock, preferences page | [Chat guide](../chat.md) |
| FreeCAD 26.3+ | Host process and the CAD engine (`package.xml`: `freecadmin`) | Python API, on the thread that polls the bridge | [Containers](c4-containers.md) |
| Chat agents | Third-party programs the chat starts | Agent Client Protocol (ACP) over standard input and output | [agent-providers](../features/agent-providers/README.md) |
| Agents outside FreeCAD | For example Claude Code or Codex, started by the user | MCP over standard input and output (`mcp/maxfcagent_mcp.py`) | [bridge-mcp](../features/bridge-mcp/README.md) |
| Model APIs | Models that MaxFCAgent's own agent calls | Chat Completions API (`chat/api_client.py`) | [api-agent](../features/api-agent/README.md) |
| ACP registry | Official list of agents and their downloads | HTTPS, only when the user opens an install dialog | [agent-providers](../features/agent-providers/README.md) |
| System keyring | Keeps the API keys | `secret-tool`, `security` or the Windows Credential Manager (`chat/keyring_store.py`) | [Security](../security.md#api-keys) |
| FEM solvers, Gmsh | CalculiX, Elmer, Z88, Mystran and Gmsh | Child processes | [workbench-tools](../features/workbench-tools/README.md) |
| Other workbenches | Add tools of their own, for example MaxProFrame | A module `freecad/<wb>/agent_tools.py` | [ADR 0001](../adr/0001-agent-api-v1.md) |

## Supported platforms

Linux, Windows and macOS are supported platforms (decision of the project owner, 2026-12-24). The project README calls the addon a beta that has not been tried on real Windows or macOS machines. What backs that support today is not equal:

| | Linux | Windows | macOS |
|---|---|---|---|
| Tested in CI | x86_64 only (`ci/targets.json`) | no | no |
| Sandbox for chat agents | yes, bubblewrap | no | no |
| Bridge with default settings | yes | **no, see below** | not tested |

**Windows gap.** The bridge and the MCP server call `os.getuid()`, which Python does not have on Windows:

- `bridge_file_path` in `freecad/maxfcagent/bridge.py`, when neither `MAXFCAGENT_BRIDGE_FILE` nor `XDG_RUNTIME_DIR` is set, so the bridge does not start;
- `fallback_bridge_file` in `mcp/maxfcagent_mcp.py`, on every read of the bridge file, so setting those variables does not help.

The agent programs the chat starts, and the agents outside FreeCAD, need both. MaxFCAgent's own API agent needs neither. This comes from reading the code; nobody has run it on Windows.

## Open questions

- Will the Windows gap be fixed before the first release, or will the release notes exclude Windows? (owner: sclMAX)
- Which Linux architectures are supported besides x86_64? (owner: sclMAX)
