---
title: Error catalog
owner: sclMAX
sources:
  - freecad/maxfcagent/errors.py
  - freecad/maxfcagent/registry.py
  - freecad/maxfcagent/refs.py
  - freecad/maxfcagent/path_policy.py
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/bridge_core.py
  - freecad/maxfcagent/gui_bridge.py
  - freecad/maxfcagent/mcp_http.py
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/turns.py
  - freecad/maxfcagent/acp/client.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/custom_agents.py
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/api_agent.py
  - freecad/maxfcagent/chat/keyring_store.py
  - mcp/maxfcagent_mcp.py
  - tools/freecadcmd-locked
verified: 6479ff1
status: current
---

# Error catalog

Who sees an error depends on where it happens:

| Where | Seen by | Form |
|---|---|---|
| A tool, the bridge or the MCP server | The agent | A code and a message, in English |
| The chat | The user | A line of text in the conversation or in a dialog, with no code. Most are translated to FreeCAD's language |
| The bridge inside FreeCAD | The user | A line in FreeCAD's report view |

"Retry" means: does the same request, unchanged, have a chance?

## Tool errors

A failed call gives `{code, message, details?}`. Over MCP it is a result with `isError: true` and that object as text. The fields of `details` are in the [data of the tool registry](../features/tool-registry/data.md#error).

| Code | Cause | What the agent sees | Retry | Raised in |
|---|---|---|---|---|
| `unknown_tool` | The command does not exist | `unknown tool '...'; closest: ...` | No: search with `find_commands` | `Registry.resolve` |
| `invalid_params` | A value breaks the schema, a limit of a tool or the rules for folders | The field and what it accepts | No: correct it. For a folder, the user has to allow it | `Registry.resolve`, `path_policy.check`, `limits.within`, the tools |
| `bad_reference` | A document, object, face or edge does not exist | The closest names or the valid ones | No: inspect the document first | `refs.py`, the tools |
| `gui_required` | The tool needs the FreeCAD window, or a 3D view that is active | For example "view.screenshot needs the FreeCAD GUI; headless FreeCADCmd has no 3D view" | Without a window, no. With one, yes after opening a 3D view | `tools/gui.py` |
| `execution_error` | Any other failure: FreeCAD's own error, an external program, a file | `<tool> failed: <type>: <text>`, or the tool's own text | Only after changing something | `registry.failure`, `bridge_core.py`, `adapters.py`, the tools |

- **A folder the user did not allow** is `invalid_params`: `<field>: the user did not allow MaxFCAgent's tools to read|write <path>. Do not try again: ask the user.` Without an answer it is `<field>: <path> was not allowed: <reason>. Ask the user before you try again.`, where the reason is "nobody answered in FreeCAD in time" (also when the call had no time left to ask) or "the question in FreeCAD could not be completed" (the dialog failed, or its chat or client ended). All three come from `path_policy.approve`. See [Security](../security.md#folders-the-tools-may-use).
- **A failed tool leaves the document as it was**: its transaction is aborted. In a `batch` nothing of the batch stays.
- **A bad recompute is not an error.** The call succeeds and its `verification` says `"recompute": "failed"`. See [the registry's rules](../features/tool-registry/README.md#rules-every-call-follows).

## Bridge errors

The bridge adds these codes. The agent normally does not see them, because the MCP server writes correct requests.

| Code | Cause | What the client sees | Retry | Raised in |
|---|---|---|---|---|
| `unauthorized` | A wrong token | "missing or wrong token; read it from the bridge file" | Yes: the MCP server reads the bridge file again for each call | `BridgeProtocol._handle` |
| `unauthorized` | No valid token within 5 seconds | "no line with a valid token within 5 s of connecting; closing the connection" | Yes, sending the token at once | `Bridge._expel_unauthenticated` |
| `bad_request` | Not JSON, or a field of the wrong type | Which field | No | `bridge_core.py` |
| `bad_request` | A line over 16 MiB, or over 64 KiB without a token near its start | "request line longer than ..." | No | `Bridge._reject_oversized` |
| `bad_request` | 16 connections are open | "too many connections (at most 16); retry later" | Yes, later | `Bridge._refuse` |
| `unknown_method` | The method does not exist | The methods that do | No | `BridgeProtocol._handle` |
| `timeout` | The client read nothing of its answer for 30 seconds | "no response byte could be written for 30 s; closing the connection" | **Inspect first**: the command did run | `Bridge._expire` |
| `execution_error` | An unexpected error, or a result that is not JSON | "... failed: ..." or "the result cannot be encoded as JSON: ..." | No | `BridgeProtocol.handle_line` |

Errors sent before a request is parsed have a null `id`. For them the MCP server says "FreeCAD bridge sent a response for another request.", also when the real cause is too many connections.

### In FreeCAD's report view

| Message | Meaning |
|---|---|
| `MaxFCAgent bridge: closing the connection from <peer>: <reason>` | A client was dropped by one of the time limits above |
| `MaxFCAgent bridge: <error>` | Serving failed once. The bridge goes on |
| `MaxFCAgent bridge stopped after 100 consecutive poll failures (last: ...)` | The bridge stopped. Start it again with **Tools > MaxFCAgent > Start agent bridge** |
| `MaxFCAgent: reading <path> was not allowed: <reason>` (or `writing`) | A tool was refused because the question about its folder got no answer: nobody answered in time, or the question could not be completed |
| `Any agent or program of your user that connects to the MaxFCAgent bridge can ...` | Not an error: said each time the bridge starts |
| `MaxFCAgent bridge: stop deferred until the current request ends` | A tool is still running |

## MCP server errors

When the bridge cannot be used, the tool result has `isError: true` and one of these texts instead of a code. All come from `BridgeClient` in `mcp/maxfcagent_mcp.py`. What to do about each is in the [runbook](runbooks/bridge-unreachable.md).

| Text | Cause | Retry |
|---|---|---|
| `FreeCAD bridge is not reachable: <reason>. ...` | No bridge file, a stale one, one that is not trusted, or a connection that failed | Yes, once the bridge runs |
| `The headless FreeCAD bridge is not reachable: <reason>. ...` | The private FreeCAD of `--headless` did not start, or ended | No: restart the MCP server |
| `FreeCAD bridge did not answer within 120 s ...` | FreeCAD is busy, or a dialog is open | **Inspect first**: the command may have finished |
| `FreeCAD bridge sent an invalid response line.` | The other end is not a bridge, or the answer was cut | Inspect first |
| `FreeCAD bridge sent a response for another request.` | See the section above | Yes, later |
| `FreeCAD bridge returned a screenshot without image data.` | An unexpected answer | No |
| `<tool>: missing required argument '...'` and similar | Wrong arguments of an MCP tool (`_check_args`) | No: correct them |

**Exit codes.** The server exits with 2 when Python is older than 3.10 ("python >= 3.10 is required") or when the `--headless` program cannot be run ("cannot start headless FreeCAD ..."). `tools/freecadcmd-locked` exits with 3 when it cannot write its lock state file.

### JSON-RPC codes

The same over stdio and HTTP. A tool that fails is not one of these.

| Code | Cause | Message | Retry | Raised in |
|---|---|---|---|---|
| -32700 | The message is not JSON | `Parse error` | No | `serve`, `_Handler.do_POST` |
| -32600 | Not a valid request | `Invalid Request` | No | `handle_message` |
| -32601 | Unknown method | `Method not found: ...` | No | `handle_message` |
| -32602 | Unknown MCP tool, or `params` or `arguments` is not an object | `Unknown tool: ... (available: ...)`, `params must be an object`, `arguments must be an object` | No | `handle_message` |
| -32603 | An unexpected error in the server | `Internal error: ...` | No | `_respond` |

### HTTP statuses

Only for the server inside FreeCAD that the chat gives to its agent. Except for 400, 405 and the codes of success, the body is `{"error": "<reason>"}` and the connection is closed. All are in `_Handler` of `freecad/maxfcagent/mcp_http.py`.

| Status | Cause | Reason sent | Retry |
|---|---|---|---|
| 200 | A JSON-RPC answer, its errors included; or a `DELETE` | — | — |
| 202 | A notification. Not an error | — | — |
| 400 | The body is not JSON | JSON-RPC -32700 | No |
| 401 | Missing or wrong secret | `missing or wrong bearer token` | No: a new chat gives a new one |
| 403 | A `Host` that is not this server, or any `Origin` header | `Host not allowed`, `Origin not allowed` | No |
| 404 | Another path than `/mcp` | `not found` | No |
| 405 | A `GET`: there is no event stream | — | No |
| 411 | No valid `Content-Length` | `a Content-Length is required` | No |
| 413 | A body over 4 MiB | `the request body is over 4194304 bytes` | No |
| 503 | The chat session ended | `the chat that started this server is closed` | No |

## Adapter errors

An `agent_tools.py` that is not valid is skipped whole, and MaxFCAgent goes on without it. Nobody gets an error: `adapters.list` gives the reason under `skipped`. A retry does not help. The fix is in that workbench, and FreeCAD or the bridge has to be started again.

| Reason | Cause |
|---|---|
| `AGENT_API is missing`, `AGENT_API ... is not supported (supported: 1)` | The contract's version |
| `TOOLS must be a list, ...`, `TOOLS[N]...` | An entry that is not valid. The text names the field |
| `TOOLS[N].fn: cannot import ...`, `... has no function ...` | The function does not exist |
| `describe must be a function`, `SKILL: ... is not a file in the package` | The optional parts |
| `tool ids already registered: ...` | A clash of names |
| `<type>: <text>` | The module failed when it was imported |

When a loaded adapter's tool fails, a `ValueError` becomes `invalid_params`, and a result that cannot be JSON becomes `execution_error`. The contract is in [ADR 0001](../adr/0001-agent-api-v1.md#errors).

## Chat errors

These have a class in the code instead of a code. The user sees only the text.

| Class | Main causes | Where the user sees it | Retry | Raised in |
|---|---|---|---|---|
| `ChatError` | No agent found, a service not accepted yet, a custom command that is not valid, the sandbox cannot start | The conversation, or the dialog that adds an agent | After fixing it, with **New chat** | `chat/providers.py`, `chat/custom_agents.py`, `chat/sandbox.py` |
| `AcpError` | No `python3` for the fallback MCP server; a request without a session or on a closed connection | The conversation | After fixing it, with **New chat** | `acp/client.py`, `chat/api_agent.py` |
| `AgentError` | The registry cannot be read; no build for this platform; a download that fails, is too slow or has a wrong sha256; an archive that is not safe; a removal that fails | The Install or Update dialog, or a message box | Network failures: yes, with **Try again**. A wrong sha256 or an unsafe archive: do not go around it | `chat/agents.py` |
| `InstallCancelled` | The user cancelled | Nothing: the dialog closes | Yes | `chat/agents.py` |
| `KeyStoreError` | The keyring's program is missing, it is locked, it refuses or takes over 120 seconds; a key or an address that is not valid | The API dialog, the conversation, or a message box after a removal | Yes, once the keyring is unlocked | `chat/keyring_store.py` |
| `ApiError` | See the next table | The conversation, or the API dialog | See the next table | `chat/api_client.py`, `chat/api_providers.py` |
| `TurnError` | A turn that cannot be undone, for example because the user edited the document meanwhile | The conversation | No: use Ctrl+Z step by step. See [Undo a turn](../chat.md#undo-a-turn) | `turns.py` |
| Any other | Unexpected | `Cannot start the chat: <type>: <text>` | No: report it | `ChatController.start`, `on_initialized` |

### From the agent's process

These are lines of the conversation without a class. The [runbook](runbooks/agent-does-not-start.md) says what to do.

| Text | Cause | Raised in |
|---|---|---|
| `could not start the agent <program>: <reason>` | The system could not run it | `QProcessTransport._error` in `chat/dock.py` |
| `agent exited with code <N>`, `the agent crashed` | It ended. Its last lines of stderr follow | `QProcessTransport._finished` in `chat/dock.py` |
| `<method> failed: <text> (<code>)` | The agent answered with an error. The text and the code are the agent's | `AcpClient._handle_response` |
| `The agent speaks ACP protocol version <V>; MaxFCAgent needs version 1. The agent was stopped.` | Another version of the protocol | `ChatController.on_version_mismatch` |
| `cannot write to the agent: <reason>` | Its input is closed | `AcpClient._send` |
| `malformed line from the agent: ...`, `malformed message from the agent: ...` | It wrote something that is not ACP on its output | `AcpClient._handle_line` |

MaxFCAgent answers the agent with -32601 for a method it does not offer, -32602 for a permission request without options and -32600 for a repeated one (`AcpClient._handle_request`).

### `ApiError`, from a model's server

| Cause | Main text | Retry |
|---|---|---|
| Status 429, 500, 502 or 503 | `The server answered with error <N>: ...` | MaxFCAgent already tried twice more. Yes, later |
| Status 401 or 403 | The same, and `Check the provider's API key.` | After correcting the key |
| Status 413, or the conversation is too long | The same, and `The conversation may be too long for this model: start a new chat.` | In a new chat |
| A redirect | `The server redirects to <host>, which MaxFCAgent does not follow. ...` | After correcting the address |
| No connection | `Could not connect to ...`, `... did not answer in 15 seconds.`, `No secure connection to ...` | Yes, once the network or the address is right |
| Silence of 300 seconds, or a cut answer | `The server sent nothing for 300 seconds.`, `The connection ended before the answer was complete.` | Yes. The provider may charge for both |
| An answer that is not Chat Completions | `The server's answer is not one MaxFCAgent understands. ...` | After correcting the address |
| No key | `There is no API key for <name>. ...` | After entering it |
| The keyring failed | The keyring's text, and `Your next message asks the keyring again.` | Yes, with the next message |
| A proxy that is not `http://` | `MaxFCAgent cannot use the system's proxy: ...` | After changing the proxy |
| A name, address or model that is not valid | `Enter a name.`, `The provider's address must start with https://; ...` | After correcting it |

On Windows a cut answer can hide a refusal: when a server refuses a request (for example with 413) and closes without reading the rest of it, Windows drops the refusal, and the chat says that the connection ended. A server that keeps the connection open for its answer does not have this problem.

The exact retry rules are in [Retries and time limits](../features/api-agent/flows.md#retries-and-time-limits).

## Findings

- When the bridge refuses a connection because 16 are open, the agent gets "FreeCAD bridge sent a response for another request.", which hides the cause. `BridgeClient.request` compares the `id` before it looks at the error. Reproduced with `Bridge` and `BridgeClient` outside FreeCAD.
