# Spike: HTTP MCP through ACP `session/new` (Phase 5, T1)

Date: 2026-12-15. Task T1 (S1, S4) in `odd/tasks/phase5-install.md`.

**Result: all three agents connect to an HTTP MCP server passed in `session/new` `mcpServers`, send the configured `Authorization` header, call the tool and return its output.** None of them needs a stdio server or host `python3`.

## Method

All code ran from a scratch `mktemp -d` directory in `/tmp`. None of it is in the repo.

- **Server:** `server.py`, a stdlib Streamable HTTP MCP server (`http.server.ThreadingHTTPServer`) on `127.0.0.1` with a random port. It exposes one tool, `spike_echo(text)`, which returns `SPIKE-OK:<text>`. It requires `Authorization: Bearer <random 48-hex token>` and answers 401 otherwise. Its shapes (`SUPPORTED_PROTOCOLS`, the `initialize` result, the `content`/`isError` tool result) come from `mcp/maxfcagent_mcp.py`. It logs each request's method, headers and JSON-RPC method. The code is below.
- **Client:** `client.py`, a raw ACP client over stdio (newline-delimited JSON-RPC, stdlib). For each agent it:
  1. sends `initialize` with `protocolVersion: 1` and `fs`/`terminal` set to false;
  2. calls `session/new` with `cwd` set to a scratch dir and with the entry below;
  3. calls `session/prompt` with "Call the spike_echo tool with text hello, then reply with exactly what it returned."
  The client was ready to answer `session/request_permission` with an allow option and to answer any other agent request with -32601. Every step had a timeout, with 180 s for the prompt.
- **Runs:** one run per agent, with no retries. The negative case (wrong token) ran once, on Claude.

Exact working `session/new` entry:

```json
{"type": "http", "name": "spike", "url": "http://127.0.0.1:<port>/mcp",
 "headers": [{"name": "Authorization", "value": "Bearer <token>"}]}
```

## Per-agent results

| | claude-agent-acp | codex-acp | agy acp |
|---|---|---|---|
| `mcpCapabilities` | `{http:true, sse:true}` | `{acp:false, http:true, sse:false}` | `{http:true}` |
| Connected (server log) | yes | yes | yes |
| `tools/call` reached server | yes, `{text:"hello"}` | yes, `{text:"hello"}` | yes, `{text:"hello"}` |
| Final answer | `SPIKE-OK:hello` | `SPIKE-OK:hello` | `SPIKE-OK:hello` |
| `session/prompt` time | 7.1 s | 18.1 s | 25.8 s |
| MCP client / UA | `claude-code/2.1.316` | `codex-mcp-client/0.165.0` | `antigravity-client/1.5.31` |
| First request | `server/discover` with `MCP-Protocol-Version: 2026-07-28`; falls back after our -32601 | `initialize` | `server/discover` with `2026-07-28`; falls back after our -32601 |
| `initialize.protocolVersion` asked | `2025-11-25` | `2025-06-18` | `2025-11-25` |
| Version used after negotiation (we answered `2025-06-18`) | `2025-06-18` | `2025-06-18` | `2025-06-18` |
| Auth header honored (sent on every request) | yes | yes | yes |
| `Mcp-Session-Id` echoed after initialize | yes | yes | yes |
| `Accept` | `application/json, text/event-stream` | `text/event-stream, application/json` | `application/json, text/event-stream` |
| `Origin` header | none | none | none |
| GET SSE stream attempted | yes; accepted our 405 | yes; accepted our 405 | no |
| DELETE at session end | not observed (process closed) | yes | yes |
| `session/request_permission` sent | no (session mode `bypassPermissions`) | no (the built-in "Guardian Review" auto-approved it) | no |
| Other errors | none | none | none |

### ACP `tool_call` shapes for the MCP tool

This is what the panel receives and can use to show the real command name.

- **Claude:**
  - The `tool_call` has `title: "mcp__spike__spike_echo"`, `kind: "other"`, `rawInput: {}` and `_meta.claudeCode.toolName: "mcp__spike__spike_echo"`.
  - The arguments arrive later, in a `tool_call_update` with `rawInput: {"text":"hello"}`.
  - On completion it sends `rawOutput: [{type:"text", text:"SPIKE-OK:hello"}]` and `content[].content.text`.
  - Before the call, Claude ran a `ToolSearch` tool call with `rawInput.query: "select:mcp__spike__spike_echo"`. MCP tools are deferred.
  - Name pattern: `mcp__<server>__<tool>`.
- **Codex:**
  - The `tool_call` has `title: "mcp.spike.spike_echo"`, `kind: "execute"`, `rawInput: {"server":"spike","tool":"spike_echo","arguments":{"text":"hello"}}` and `_meta.is_mcp_tool_call: true`.
  - The completed update has `rawOutput.result.content[]`.
  - A separate `tool_call` titled "Guardian Review" (`kind: "think"`) also appears, with `rawInput.action: {type:"mcpToolCall", server, toolName}`.
  - Name pattern: `mcp.<server>.<tool>`.
- **Antigravity:**
  - The `tool_call` has `name: "call_mcp_tool"`, `title: "MCP Tool spike_echo"`, `kind: "execute"` and `rawInput: {"ServerName":"spike","ToolName":"spike_echo","Arguments":{"text":"hello"}}`.
  - It sends `rawOutput: "SPIKE-OK:hello"` as a plain string.
  - First it ran a `read_file` on `~/.gemini/antigravity-cli/mcp/spike/spike_echo.json`. agy writes each MCP tool's schema to a file in that directory and reads it before calling the tool.

### Side effects observed outside the scratch dir

- **Codex** also loaded the user's globally configured MCP servers and called `mcp.engram.mem_current_project`. Servers passed in `session/new` are added to the user's config; they do not replace it.
- **agy** left `~/.gemini/antigravity-cli/mcp/spike/` (the tool schema cache) in the user's home. It is not removed. A `maxfcagent/` directory is already there from the stdio server.

## Negative case: wrong bearer token (Claude)

- The server answered 401 to `server/discover` and to `initialize`.
- `session/new` still **succeeded**.
- The agent streamed `**MCP server "spike" failed to start:** Its tools are unavailable in this session. Run /mcp for the error.` as an `agent_message_chunk`.
- The model then explained that the server rejected the Authorization header with HTTP 401 (`AUTH_HEADER_REJECTED`) and that OAuth fallback is off while `headers.Authorization` is set. The turn ended with `end_turn` after 5.3 s.
- There was no JSON-RPC error and no OAuth prompt. A bad secret is only visible in the chat text, so the client cannot detect it from the protocol.

## Server-side requirements discovered

1. **Transport:** one endpoint (`/mcp`) taking POST with a single JSON-RPC message. Plain `application/json` responses worked for all three agents, so SSE is not needed. Batches were never sent.
2. **Notifications and responses** (messages with no `id`) get `202 Accepted` with an empty body. Seen: `notifications/initialized`, and from agy `notifications/roots/list_changed`.
3. **`server/discover` probe (MCP `2026-07-28`)** from Claude and agy: answering HTTP 200 with JSON-RPC error `-32601` made both fall back to `initialize`. The 2026-07-28 spec says HTTP clients inspect a `400` body before falling back. Do not answer with a recognised modern error such as `UnsupportedProtocolVersionError`. That marks the server as modern and stops the fallback.
4. **Version negotiation:** clients ask for `2025-11-25` (Claude, agy) or `2025-06-18` (Codex). Answering with our existing `SUPPORTED_PROTOCOLS[0]` (`2025-06-18`) was accepted, and all clients then sent `MCP-Protocol-Version: 2025-06-18`. Our current `initialize` logic can be reused as-is.
5. **`Mcp-Session-Id`:** a header issued on the `initialize` response. All clients echoed it. The spike did not check it, but T3 may.
6. **GET** (a server-to-client SSE stream): answering `405` is accepted. **DELETE** (end of session): answering `200` is fine. Both requests carry the bearer token.
7. **Auth:** the header is sent on every request, including `server/discover`, GET and DELETE. A 401 with `WWW-Authenticate: Bearer` makes the agent drop the server for the session. It does not retry.
8. **Origin:** no agent sent `Origin`. Following the MCP spec, T3 should return 403 when `Origin` is *present* and not allowed. Agents still work, and a browser (DNS rebinding) is blocked.
9. **Concurrency:** `ThreadingHTTPServer` was enough. Tool execution in FreeCAD must still be marshalled to the GUI thread, as the existing bridge does.

## Recommendation for T3

- In the bridge, serve MCP Streamable HTTP on `127.0.0.1` with an ephemeral port at path `/mcp`. Implement:
  - POST JSON-RPC with JSON responses (no SSE);
  - 202 for notifications;
  - `initialize`, `ping`, `tools/list` and `tools/call`, reusing `handle_message` shapes from `mcp/maxfcagent_mcp.py`;
  - -32601 for unknown methods, including `server/discover`;
  - an `Mcp-Session-Id` header on initialize;
  - 405 for GET and 200 for DELETE;
  - 401 when `Authorization: Bearer <per-session secret>` is wrong;
  - 403 when an `Origin` is present.
  Compare the secret in constant time.
- Pass the server as `{"type":"http","name":"maxfcagent","url":...,"headers":[{"name":"Authorization","value":"Bearer <secret>"}]}` when `agentCapabilities.mcpCapabilities.http` is true. All three installed agents advertise it.
- **Fall back to stdio** (host `python3` + `mcp/maxfcagent_mcp.py`) only when the agent does not advertise `mcpCapabilities.http`, or when the HTTP server fails to bind.
  - A wrong secret or a server failure after `session/new` is not reported over ACP; it appears only as chat text. Fallback cannot be decided at runtime from protocol errors. The server can log a 401 locally and the panel can surface it.
- **Panel display of the real command:** parse per agent.
  - Claude: title `mcp__maxfcagent__<tool>`; args arrive in a later `tool_call_update.rawInput`.
  - Codex: `rawInput.{server,tool,arguments}`.
  - agy: `rawInput.{ServerName,ToolName,Arguments}`.
  - Ignore the helper calls: Claude `ToolSearch`, Codex "Guardian Review", agy `read_file` of its MCP schema cache.
- **Permission:** none of the agents sent `session/request_permission` for the MCP call in these runs. Claude defaulted to `bypassPermissions`; Codex's Guardian auto-approved. Any confirmation for destructive tools must therefore be enforced by MaxFCAgent itself, not relied on from the agent.

## Scratch server (stdlib, 65 lines)

```python
import json, sys, secrets, time, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
TOKEN = sys.argv[1]; LOG = sys.argv[2]; PORTFILE = sys.argv[3]
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
lock = threading.Lock()
def log(rec):
    rec["t"] = round(time.time(), 3)
    with lock, open(LOG, "a") as f: f.write(json.dumps(rec) + "\n")
TOOL = {"name": "spike_echo", "description": "Echo text back, prefixed with SPIKE-OK:",
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _hdrs(self):
        return {k: self.headers.get(k) for k in ("Authorization", "Accept", "Content-Type", "Mcp-Session-Id",
                "MCP-Protocol-Version", "Origin", "User-Agent", "Host")}
    def _send(self, code, body=None, extra=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        if body is not None: self.send_header("Content-Type", "application/json")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def _auth(self):
        h = self.headers.get("Authorization", "")
        if h != "Bearer " + TOKEN:
            self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": "Bearer"}); return False
        return True
    def do_GET(self):
        log({"http": "GET", "path": self.path, "h": self._hdrs()})
        if not self._auth(): log({"auth": "rejected"}); return
        self._send(405, None, {"Allow": "POST, DELETE"})
    def do_DELETE(self):
        log({"http": "DELETE", "path": self.path, "h": self._hdrs()})
        if not self._auth(): return
        self._send(200)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); raw = self.rfile.read(n)
        try: msg = json.loads(raw)
        except Exception: msg = None
        methods = [m.get("method") for m in msg] if isinstance(msg, list) else [msg.get("method") if isinstance(msg, dict) else None]
        rec = {"http": "POST", "path": self.path, "h": self._hdrs(), "rpc": methods}
        if isinstance(msg, dict) and msg.get("method") == "tools/call": rec["params"] = msg.get("params")
        if isinstance(msg, dict) and msg.get("method") == "initialize": rec["params"] = msg.get("params")
        log(rec)
        if not self._auth(): log({"auth": "rejected", "rpc": methods}); return
        if self.path != "/mcp": self._send(404, {"error": "not found"}); return
        if not isinstance(msg, dict): self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "batch/invalid unsupported"}}); return
        if "id" not in msg: self._send(202); return  # notification or response
        rid, m, p = msg["id"], msg.get("method"), msg.get("params") or {}
        extra = {}
        if m == "initialize":
            v = p.get("protocolVersion"); v = v if v in SUPPORTED else SUPPORTED[0]
            res = {"protocolVersion": v, "capabilities": {"tools": {}}, "serverInfo": {"name": "spike", "version": "0"}}
            extra["Mcp-Session-Id"] = secrets.token_hex(16)
        elif m == "ping": res = {}
        elif m == "tools/list": res = {"tools": [TOOL]}
        elif m == "tools/call":
            text = (p.get("arguments") or {}).get("text", "")
            res = {"content": [{"type": "text", "text": "SPIKE-OK:" + str(text)}], "isError": False}
        else:
            self._send(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found: %s" % m}}); return
        self._send(200, {"jsonrpc": "2.0", "id": rid, "result": res}, extra)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
open(PORTFILE, "w").write(str(srv.server_address[1]))
srv.serve_forever()
```

The ACP client (`client.py`, 53 lines) spawns the agent and does the following:
- writes JSON-RPC lines to its stdin;
- reads its stdout on a thread;
- answers `session/request_permission` with the first `allow_once` (else any `allow*`) option;
- answers other agent requests with -32601;
- logs every message to JSONL.
