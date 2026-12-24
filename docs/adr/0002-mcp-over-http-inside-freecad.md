---
title: 0002 — Serve MCP over HTTP from inside FreeCAD
owner: sclMAX
sources:
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/chat/controller.py
  - mcp/maxfcagent_mcp.py
verified: 176e049
status: current
---

# 0002. Serve MCP over HTTP from inside FreeCAD

- **Status:** accepted
- **Date:** 2026-12-15
- **Deciders:** sclMAX, project owner
- **Affects:** [bridge-mcp](../features/bridge-mcp/README.md), [chat](../features/chat/README.md)
- **Record:** [phase5-install.md](../../odd/tasks/phase5-install.md) (S1, L3, L5 to L7) and the spike [phase5-http-mcp.md](../../odd/spikes/phase5-http-mcp.md)

## Context

The chat's agent reaches FreeCAD's tools through an MCP server. The only one was the stdio server, which runs on the host's `python3` 3.10 or later. FreeCAD's own interpreter cannot run it (`acp/client.py:maxfcagent_mcp_server`). So a user had to install Python besides the addon and the agent (S3).

A spike gave Claude, Codex and Antigravity an HTTP MCP server through ACP `session/new`. All three connected, sent the `Authorization` header on every request and called the tool (L3). None sent an `Origin` header.

## Decision

The owner chose "MCP por HTTP dentro de FreeCAD (sin python3)": "Servir las herramientas desde el bridge; el usuario no necesita Python del sistema" (S1; serve the tools from the bridge, so the user needs no system Python).

- The chat serves MCP from FreeCAD's process, on 127.0.0.1, a port the system picks and the path `/mcp`.
- Each server has a secret of its own, which every request must carry. Requests with an `Origin` or a foreign `Host` are refused. See [Authentication](../security/auth.md#the-http-server).
- It is used only for an agent that advertises `mcpCapabilities.http`. For any other agent, or if the server cannot start, the chat uses the stdio server and a host `python3`.
- Both transports share one implementation: `mcp_http.py` loads `mcp/maxfcagent_mcp.py` as a module, and its tool calls still go through the bridge.
- Answers are plain JSON, without an event stream.

## Alternatives considered

| Option | Why not |
|---|---|
| Only the stdio server | It needs a host `python3` (S3). It stays as the fallback, and for agents outside FreeCAD |
| Streaming answers (SSE) | The three agents accepted plain JSON and a 405 to `GET` (L3) |

L1 also looked at how other FreeCAD addons connect, but records no reason against each one.

## Consequences

- **Good:** with Claude, Codex or Antigravity the chat needs no host Python.
- **Good:** tools, schemas and version negotiation are the same on both transports.
- **Bad:** FreeCAD opens one more local port while a chat is open. The [threat model](../security/threat-model.md#other-local-programs-to-the-bridge-and-the-http-server) covers it.
- **Bad:** an agent that gets a wrong secret still opens its session. The failure shows only as text in the chat, so the chat cannot fall back after `session/new` (spike, "Negative case").
- **Bad:** none of the three agents asked permission before the MCP call in the spike. What runs without asking is in [Authentication](../security/auth.md#permission-requests).
- **Follow-up:** HTTP with Gemini has not been checked (L15).
