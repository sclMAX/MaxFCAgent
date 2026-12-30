---
title: Feature — bridge and MCP data
owner: sclMAX
sources:
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/bridge_core.py
  - freecad/maxfcagent/mcp_http.py
  - mcp/maxfcagent_mcp.py
  - tools/freecadcmd-locked
verified: 6479ff1
status: current
---

# Bridge and MCP data

```mermaid
classDiagram
    class BridgeFile {
        port
        token
        pid
        version
    }
    class Request {
        id
        token
        method
        params
    }
    class Response {
        id
        ok
        result
        error
    }
    class Error {
        code
        message
        details
    }
    BridgeFile ..> Request : gives port and token
    Request --> Response : same id
    Response o-- Error : when ok is false
```

## Bridge file

A JSON file that tells clients where the bridge is. Its path is the first of these that applies (`bridge_file_path`, the same in both programs):

1. `MAXFCAGENT_BRIDGE_FILE`
2. `$XDG_RUNTIME_DIR/maxfcagent/bridge.json`, except on Windows
3. `maxfcagent-<uid>/bridge.json` in the system's temporary folder; on Windows, `maxfcagent\bridge.json` in `%LOCALAPPDATA%`

| Field | Type | Meaning |
|---|---|---|
| `port` | integer | Port on 127.0.0.1, picked by the system |
| `token` | string | 64 hexadecimal characters, new on every start |
| `pid` | integer | The FreeCAD process |
| `version` | string | The addon's `__version__` |

- **Permissions.** The file is 0600 and replaced atomically. A missing folder is created 0700. An existing one must be a real folder owned by the user. On Windows these modes and the owner say nothing: the file gets the permissions of its folder.
- **Trust.** For path 3, which other users could create, the client also checks the owner of the folder and the file, and that the folder is 0700 (`_check_private`). Not on Windows, where path 3 is a folder of the user.
- **Removal.** `stop()` deletes the file only if it still holds its own token. A crash leaves a stale file behind.

## Bridge request and response

One JSON object per line, in UTF-8, each way. A connection can carry several requests. The MCP client opens one connection per request.

```json
{"id": 1, "token": "<hex>", "method": "call", "params": {"tool": "partdesign.body", "params": {}}}
{"id": 1, "ok": true, "result": {"name": "Body"}}
{"id": 1, "ok": false, "error": {"code": "bad_reference", "message": "..."}}
```

`id` is an integer or a string. `params` must be an object. The example results are shortened.

| Method | Params | Result |
|---|---|---|
| `ping` | `{}` | `{version}` |
| `find` | `{query, limit?}`; `limit` is 1 or more, default 10 | `{tools: [{id, doc, input}]}` |
| `call` | `{tool, params}` | The tool's result |
| `inspect` | `{}` | The result of `document.inspect` on the active document |
| `screenshot` | The params of `view.screenshot` | `{mime, data, width, height}`, with `data` in base64 |

## Bridge error codes

These are added to the [registry's codes](../tool-registry/README.md), which pass through unchanged.

| Code | Meaning | Connection |
|---|---|---|
| `unauthorized` | Missing or wrong token, or no valid token within the deadline | Stays open for a wrong token; closed at the deadline |
| `bad_request` | Not JSON, a wrong field, a line that is too long, or too many connections | Closed for the last two |
| `unknown_method` | The method does not exist | Stays open |
| `timeout` | The peer stopped reading its response | Closed |
| `execution_error` | An unexpected exception, or a result that is not JSON | Stays open |

The token is checked before the method and its params, so an unauthorized request learns nothing about them.

## Bridge limits

Constants in `bridge.py`:

| Constant | Value | Applies to |
|---|---|---|
| `MAX_CONNECTIONS` | 16 | Open connections |
| `AUTH_DEADLINE` | 5 s | Time to send a line with a valid token |
| `MAX_UNAUTH_LINE` | 64 KiB | A line with no valid token near its start |
| `MAX_LINE` | 16 MiB | Any line |
| `MAX_UNAUTH_PENDING_OUTPUT` | 64 KiB | Unread output before a valid token |
| `READ_PAUSE_OUTPUT` | 1 MiB | Unread output above which the bridge stops reading more requests |
| `OUTPUT_STALL_TIMEOUT` | 30 s | Time without writing any pending byte |
| `REFUSAL_LINGER` | 1 s | Time a refused connection is drained before closing |

A single response has no size limit.

## MCP messages

Both transports carry JSON-RPC 2.0. The server accepts the protocol versions `2025-06-18`, `2025-03-26` and `2024-11-05`, and answers `2025-06-18` to any other. It handles `initialize`, `ping`, `tools/list` and `tools/call`, and never answers notifications.

`tools/list` gives each tool its MCP annotations. They are hints for the client, which decides whether to ask the user; MaxFCAgent does not rely on them.

| Tool | `readOnlyHint` | `destructiveHint` | `idempotentHint` | `openWorldHint` |
|---|---|---|---|---|
| `find_commands`, `inspect_document` | true | false | true | false |
| `screenshot`, which moves the user's camera | false | false | true | false |
| `call_command`, since some commands delete or overwrite | false | true | false | false |

| JSON-RPC code | Meaning |
|---|---|
| -32700 | The message is not JSON |
| -32600 | Not a valid request |
| -32601 | Unknown method |
| -32602 | Unknown MCP tool, or `params` or `arguments` is not an object |
| -32603 | Internal error |

A tool that fails is **not** a JSON-RPC error. The result has `isError: true`: the bridge's error as JSON text, or a plain sentence when the arguments are wrong or the bridge cannot be reached.

## HTTP transport

The URL is `http://127.0.0.1:<port>/mcp`. The secret comes from `secrets.token_urlsafe(32)`, lives only in memory and is given to the agent in ACP `session/new`.

| Status | When |
|---|---|
| 200 | A JSON-RPC answer, errors included; also any admitted `DELETE` |
| 202 | A notification or a response, with no body |
| 400 | The body is not JSON (-32700) |
| 401 | Missing or wrong `Authorization: Bearer` |
| 403 | `Host` is not 127.0.0.1 or localhost with the right port, or there is an `Origin` header |
| 404 | A path other than `/mcp` |
| 405 | `GET`: there is no event stream |
| 411 | No valid `Content-Length` |
| 413 | A body over 4 MiB (`MAX_BODY`) |
| 503 | The server was stopped because its chat session ended |

An idle connection is closed after 120 s (`IDLE_TIMEOUT`). Requests are not logged.

## Lock state file

With `--headless`, the MCP server sets `MAXFCAGENT_LOCK_STATE_FILE` to a file in its private folder. `tools/freecadcmd-locked` writes `waiting` there while it queues for the shared lock, and `locked` when FreeCAD starts. If it cannot write, it exits with code 3. Another launcher writes nothing, which is also valid.
