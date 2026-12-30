---
title: Glossary
owner: sclMAX
sources:
  - freecad/maxfcagent/registry.py
  - freecad/maxfcagent/executor.py
  - freecad/maxfcagent/context.py
  - freecad/maxfcagent/turns.py
  - freecad/maxfcagent/annotations.py
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/chat/providers.py
verified: 578f314
status: current
---

# Glossary

## Agents and the chat

| Term | Meaning | Not to be confused with | More |
|---|---|---|---|
| ACP | Agent Client Protocol: how the chat talks to an agent program over standard input and output | MCP, how an agent reaches tools | [chat](features/chat/README.md) |
| Agent | A program, or MaxFCAgent's own code, that talks to a model and asks for tools | The model, which only writes text | [agent-providers](features/agent-providers/README.md) |
| Provider | One entry of the chat's first selector: an agent program or a model behind an API key | The company behind the model | [agent-providers](features/agent-providers/README.md) |
| Curated agent | One of the four agents MaxFCAgent can install: Claude, Codex, Gemini, Antigravity | Custom agent | [agent-providers](features/agent-providers/README.md) |
| Custom agent | An ACP program the user adds with its own command | API agent | [agent-providers](features/agent-providers/README.md) |
| API agent | MaxFCAgent's own agent, for a model behind an OpenAI-compatible API. It has no process of its own | Curated agents | [api-agent](features/api-agent/README.md) |
| ACP registry | The public list MaxFCAgent installs agents from | Tool registry | [agent-providers](features/agent-providers/README.md) |
| Session | One conversation with one started agent. **New chat** replaces it | Turn | [chat states](features/chat/states.md) |
| Turn | Everything the agent does for one message of the user | Round | [chat states](features/chat/states.md) |
| Round | One answer of the model with tool calls, plus their results. Only the API agent counts them | Turn | [api-agent](features/api-agent/README.md) |
| Session folder | The folder the agent works in: the saved document's, or a new one in `~/MaxFCAgent` | Granted folder | [chat data](features/chat/data.md) |
| Granted folder | A folder the user gives to the tools for one chat only | Allowed folders in the preferences | [chat data](features/chat/data.md) |
| Permission request | The agent's question before a call. Only a click approves it | Allowed folders, which are checked by the tools | [chat states](features/chat/states.md) |
| Pick | The model or effort the user chose for a provider | Provider | [agent-providers](features/agent-providers/README.md) |
| Web switch | The setting that takes away an agent's own search and page tools. It does not cut the network | Sandbox | [Security](security.md#the-web-of-an-agent) |
| Sandbox | The bubblewrap container around the agent process, on Linux only | Allowed folders, which limit MaxFCAgent's tools | [Security](security.md#the-agents-sandbox-linux) |

## Tools and documents

| Term | Meaning | Not to be confused with | More |
|---|---|---|---|
| Tool | One typed operation with an id, a text and a JSON schema, for example `partdesign.pad` | The agent's own tools (shell, web) | [Tool catalog](api/tools.md) |
| Tool registry | The list of tools, and the code that finds, validates and runs them | ACP registry | [tool-registry](features/tool-registry/README.md) |
| Mutating tool | A tool the registry runs in one transaction and one undo step, then recomputes and verifies | A tool that writes a file, which may not be mutating | [tool-registry](features/tool-registry/README.md) |
| Batch | Several tool calls as one transaction and one undo step | Turn | [tool-registry](features/tool-registry/flows.md) |
| Verification | The check after a change: recompute, invalid objects, state of the sketches | The user's own check of the part | [tool-registry](features/tool-registry/data.md) |
| Undo step | One FreeCAD transaction. A turn can leave many, and the chat undoes them together | Turn | [chat data](features/chat/data.md) |
| Revision | A counter per document that goes up with every change | Undo step | [tool-registry](features/tool-registry/data.md) |
| User change | A change made outside a tool call. The agent is told about it | Revision | [tool-registry](features/tool-registry/data.md) |
| DoF | Degrees of freedom a sketch still has. 0 means fully constrained | | [tool-registry](features/tool-registry/data.md) |
| Safe write | Checking the path, writing apart and then putting the file in place, so a failure leaves the old one | Allowed folders | [workbench-tools](features/workbench-tools/flows.md) |
| Skill guide | A Markdown guide on how to model with a workbench, read by the agent | Tool | [workbench-tools](features/workbench-tools/README.md) |
| Adapter | A workbench's `agent_tools.py`, which offers its own tools under AGENT_API v1 | ACP adapter, a program such as `claude-agent-acp` | [workbench-adapters](features/workbench-adapters/README.md) |
| FEM run | A solver started by `fem.solve` and followed by its id | FEM analysis, the object in the document | [workbench-tools](features/workbench-tools/states.md) |
| Note | A text saved in the document by the user or the agent, maybe on an object or a face | A TechDraw or Draft annotation | [annotations](features/annotations/README.md) |
| Anchor | The object, and optionally its faces, edges or vertices, a note is about | Attachment | [annotations](features/annotations/README.md) |

## Processes

| Term | Meaning | Not to be confused with | More |
|---|---|---|---|
| Bridge | The server on 127.0.0.1 that runs tool calls on the thread that may touch FreeCAD | MCP server | [bridge-mcp](features/bridge-mcp/README.md) |
| Bridge file | The JSON file with the bridge's address and token | | [bridge-mcp](features/bridge-mcp/data.md) |
| MCP server | Translates MCP into bridge requests, over standard input and output or over HTTP | Bridge | [bridge-mcp](features/bridge-mcp/README.md) |
| Headless | FreeCAD without its window (`FreeCADCmd`): no screenshots, no selection | | [bridge-mcp](features/bridge-mcp/README.md) |
| Shared FreeCAD lock | The `flock` that lets one FreeCAD started by the development scripts run at a time | A document lock | [bridge-mcp](features/bridge-mcp/README.md) |

## In the project's records

| Term | Meaning |
|---|---|
| Wave | One stage of the workbench coverage plan (`odd/tasks/workbench-coverage.md`) |
| `S1`, `T1`, `L1` in the code's comments | A specification, a task or a log entry of the `odd/tasks` file named nearby |

