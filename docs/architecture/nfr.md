---
title: Non-functional requirements
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/tools/limits.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/agents.py
  - mcp/maxfcagent_mcp.py
  - package.xml
verified: 176e049
status: current
---

# Non-functional requirements

Nobody has set performance or availability targets. What exists are limits in the code, listed here with the constant that holds each one.

## Targets

| Area | Target | Source |
|---|---|---|
| FreeCAD version | 26.3 or later | `package.xml` |
| Host Python for the stdio MCP server | 3.10 or later | `mcp/maxfcagent_mcp.py` |
| Response time of a tool | TBD (owner: sclMAX) | none |
| Largest model supported | TBD (owner: sclMAX) | none |
| How long local chat folders are kept | TBD (owner: sclMAX) | none |

## Limits in the code

| What | Limit | Constant |
|---|---|---|
| One tool call from the MCP server | 120 s | `CALL_TIMEOUT` in `mcp/maxfcagent_mcp.py` |
| Start of a headless FreeCAD | 90 s, plus up to 1800 s waiting for the shared lock | `HEADLESS_START_TIMEOUT`, `LOCK_WAIT_TIMEOUT` |
| Bridge connections at once | 16 | `MAX_CONNECTIONS` in `bridge.py` |
| Time to authenticate on the bridge | 5 s | `AUTH_DEADLINE` in `bridge.py` |
| One bridge request | 16 MiB; 64 KiB before the token is seen | `MAX_LINE`, `MAX_UNAUTH_LINE` |
| One MCP over HTTP request | 4 MiB | `MAX_BODY` in `mcp_http.py` |
| Rounds of tool calls in one prompt of the own API agent | 50 | `MAX_ROUNDS` in `chat/api_agent.py` |
| Silence of a model API | 300 s | `READ_TIMEOUT` in `chat/api_client.py` |
| Attached PDF | 20 MiB | `PDF_MAX_BYTES` in `chat/controller.py` |
| Download of an agent | 1 GiB, 3 GiB unpacked | `DOWNLOAD_MAX`, `EXTRACT_MAX` in `chat/agents.py` |

**What one call may ask FreeCAD to make** is limited in `freecad/maxfcagent/tools/limits.py`: copies, facets, mesh cells and so on. FreeCAD runs a call in its own thread and nothing can stop it, so a count with too many digits would freeze it. Each constant there carries the cost measured near it. What these limits cannot bound is in [Known limits](../security.md#known-limits).

## Reliability rules

- A tool that changes the document runs as one transaction and is undone as a whole when it fails: see [tool-registry](../features/tool-registry/README.md).
- A whole agent turn can be undone from the chat: see [Undo a turn](../chat.md#undo-a-turn).
- A broken workbench adapter never breaks the core: see [ADR 0001](../adr/0001-agent-api-v1.md).

## Open questions

- Should a tool have a target response time, and on which hardware? (owner: sclMAX)
- Should old folders in `~/MaxFCAgent` be cleaned up, and after how long? (owner: sclMAX)
