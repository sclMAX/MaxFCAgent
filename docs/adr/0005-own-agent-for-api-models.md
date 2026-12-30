---
title: 0005 — Use an agent of our own for models behind an API
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/api_tools.py
  - freecad/maxfcagent/chat/api_providers.py
verified: 6479ff1
status: current
---

# 0005. Use an agent of our own for models behind an API

- **Status:** accepted
- **Date:** 2026-12-23. The research was approved and done on 2026-12-15
- **Deciders:** sclMAX, project owner
- **Affects:** [api-agent](../features/api-agent/README.md), [chat](../features/chat/README.md)
- **Records:** [agent-config.md](../../odd/tasks/agent-config.md) (S7, L2, L4, L23, L24, L32), [phase5-install.md](../../odd/tasks/phase5-install.md) (S2, L2), and the research note [phase5-direct-api.md](../../odd/spikes/phase5-direct-api.md)

## Context

The chat could only run agents that speak ACP. The owner also wanted "Poder cunectar cualquier modelo por api con apikey por ejemplo opencode go, Nan-builders, deepseek, etc." (L2; connect any model through an API with a key).

A model behind an API only writes text. Something has to keep the conversation, run the tool calls and send back their results.

## Decision

The owner chose "Agente nativo de MaxFCAgent" (L2; an agent of MaxFCAgent's own).

- It runs inside FreeCAD, with no process, bridge or MCP server. Requests run on a worker thread and tools on FreeCAD's main thread.
- It speaks one dialect: OpenAI-compatible Chat Completions with streaming.
- Its only tools are MaxFCAgent's: the MCP server's four, over a registry in the same process (`api_tools.py:agent_tools`). It has no shell, no files and no web search.
- `ApiAgent` has the methods of `AcpClient` that the chat uses, so there is one controller (L24).
- It changes the model without asking: "No, igual que Claude hoy" (L23; no, the same as Claude today).
- Pictures go to a model only if the user says that it takes them: "Casilla por proveedor, apagada" (L23; a check box for each provider, off).

## Alternatives considered

| Option | Why not |
|---|---|
| OpenCode, an existing agent, over ACP | The owner preferred an agent of our own (L2). No reason is recorded |
| An ACP server inside the process, which the research note recommended | L24 chose a client with the same methods instead. No reason is recorded |
| A separate listener in the chat | "More parts, no gain" (research note) |
| Anthropic's Messages API as well | Left for a second stage (research note); the first speaks only the OpenAI dialect (L4) |
| Offering registry tools directly as functions | The four tools come first; the note keeps this one for weak or local models |
| Reusing freecad-ai's code | It is LGPL-2.1, so the note decided to write from the public API documents |

## Consequences

- **Good:** any compatible provider or local server works, with nothing to install.
- **Good:** the agent cannot do more than MaxFCAgent's tools, on every platform, so it needs no sandbox.
- **Bad:** the project maintains an HTTP client and an agent loop, and follows the differences between servers.
- **Bad:** the whole conversation goes with each request. See [Data and environment](../security.md#data-and-environment).
- **Bad:** text in a document can steer a model that works without asking. See the [threat model](../security/threat-model.md#model-and-document-content-to-the-agent).
- **Follow-up:** no web search in this stage (L4).
