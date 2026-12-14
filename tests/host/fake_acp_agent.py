"""Fake ACP v1 agent over stdio (newline-delimited JSON-RPC 2.0), for host tests.

Run as a script: ``python3 fake_acp_agent.py [--protocol-version N] [--exit-on-prompt] [--system-prompt]``.

- ``initialize`` answers ``--protocol-version`` (default 1); it rejects with -32602 a request that is
  not v1 or that advertises ``fs`` or ``terminal`` support.
- ``session/new`` answers ``sess_fake_1`` and checks the MaxFCAgent stdio MCP server entry. It rejects with
  -32602 a ``systemPrompt`` it did not advertise or one that is not append mode with text blocks.
- ``--system-prompt`` advertises ``agentCapabilities.sessionCapabilities.systemPrompt`` (``{}``); the prompt
  turn then starts with an ``agent_message_chunk`` "system prompt: <text>" echoing the one it received.
- ``session/prompt`` streams ``agent_message_chunk`` ("echo: <text>") and a ``tool_call``, asks
  ``session/request_permission``, then sends a ``tool_call_update`` and an ``agent_message_chunk``
  with the MCP check ("mcp: maxfcagent ok" or the problem) and ends with ``end_turn``. A
  ``cancelled`` outcome (after ``session/cancel``) ends the turn with ``cancelled``.
- ``--exit-on-prompt`` exits with code 3 when the prompt arrives, like a crashed agent.
"""

import argparse
import json
import os
import sys

SESSION_ID = "sess_fake_1"
PERMISSION_ID = 100
OPTIONS = [
    {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
    {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"},
]


def send(obj):
    sys.stdout.buffer.write(json.dumps(obj).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


def update(payload):
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": SESSION_ID, "update": payload}})


def messages():
    for raw in sys.stdin.buffer:
        raw = raw.strip()
        if raw:
            yield json.loads(raw.decode("utf-8"))


def check_initialize(params):
    caps = params.get("clientCapabilities", {})
    fs = caps.get("fs", {})
    if params.get("protocolVersion") != 1:
        return "protocolVersion must be 1"
    if fs.get("readTextFile") or fs.get("writeTextFile") or caps.get("terminal"):
        return "client must not advertise fs or terminal"
    return None


def check_session_new(params):
    if not os.path.isabs(params.get("cwd", "")):
        return "cwd must be absolute"
    servers = params.get("mcpServers")
    if not isinstance(servers, list) or len(servers) != 1:
        return "expected one MCP server"
    server = servers[0]
    if set(server) != {"name", "command", "args", "env"} or server["name"] != "maxfcagent":
        return "bad stdio entry keys: %s" % sorted(server)
    if not os.path.isabs(server["command"]) or not server["args"] or not os.path.isabs(server["args"][-1]):
        return "command and script must be absolute"
    if not server["args"][-1].endswith("maxfcagent_mcp.py"):
        return "args must run maxfcagent_mcp.py"
    env = {e["name"]: e["value"] for e in server["env"] if set(e) == {"name", "value"}}
    if "MAXFCAGENT_BRIDGE_FILE" not in env or len(env) != len(server["env"]):
        return "env must be [{name, value}] with MAXFCAGENT_BRIDGE_FILE"
    return None


def check_system_prompt(params, advertised):
    """(problem, text): the ``systemPrompt`` text of ``session/new`` params, or None if there is none."""
    system_prompt = params.get("systemPrompt")
    if system_prompt is None:
        return None, None
    if not advertised:
        return "systemPrompt was not advertised", None
    content = system_prompt.get("content") if isinstance(system_prompt, dict) else None
    if (not isinstance(content, list) or system_prompt.get("mode") != "append" or not content
            or any(not isinstance(b, dict) or b.get("type") != "text" for b in content)):
        return "systemPrompt must be append mode with text blocks", None
    return None, " ".join(b.get("text", "") for b in content)


def run_prompt(msg, stream, mcp_status, system_text):
    if system_text is not None:
        update({"sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "system prompt: %s\n" % system_text}})
    text = " ".join(b.get("text", "") for b in msg["params"]["prompt"] if b.get("type") == "text")
    update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "echo: " + text}})
    update({"sessionUpdate": "tool_call", "toolCallId": "call_1", "title": "Pad the sketch",
            "kind": "edit", "status": "pending"})
    send({"jsonrpc": "2.0", "id": PERMISSION_ID, "method": "session/request_permission",
          "params": {"sessionId": SESSION_ID, "toolCall": {"toolCallId": "call_1"}, "options": OPTIONS}})
    cancelled = False
    for incoming in stream:
        if incoming.get("method") == "session/cancel":
            cancelled = True
            continue
        if incoming.get("id") == PERMISSION_ID and "method" not in incoming:
            outcome = incoming["result"]["outcome"]
            break
    else:
        return
    if outcome["outcome"] == "cancelled" or cancelled:
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "cancelled"}})
        return
    status = "completed" if outcome.get("optionId") == "allow-once" else "failed"
    update({"sessionUpdate": "tool_call_update", "toolCallId": "call_1", "status": status})
    update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "mcp: " + mcp_status}})
    send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn"}})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--protocol-version", type=int, default=1)
    parser.add_argument("--exit-on-prompt", action="store_true")
    parser.add_argument("--system-prompt", action="store_true")
    args = parser.parse_args()
    mcp_status = "no session"
    system_text = None
    agent_capabilities = {"loadSession": False}
    if args.system_prompt:
        agent_capabilities["sessionCapabilities"] = {"systemPrompt": {}}
    stream = messages()
    for msg in stream:
        method, msg_id = msg.get("method"), msg.get("id")
        if method == "initialize":
            problem = check_initialize(msg.get("params", {}))
            if problem:
                send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": problem}})
                continue
            send({"jsonrpc": "2.0", "id": msg_id, "result": {
                "protocolVersion": args.protocol_version, "agentCapabilities": agent_capabilities,
                "agentInfo": {"name": "fake-acp-agent", "version": "0"}, "authMethods": []}})
        elif method == "session/new":
            problem, system_text = check_system_prompt(msg.get("params", {}), args.system_prompt)
            if problem:
                send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": problem}})
                continue
            mcp_status = check_session_new(msg.get("params", {})) or "maxfcagent ok"
            send({"jsonrpc": "2.0", "id": msg_id, "result": {"sessionId": SESSION_ID}})
        elif method == "session/prompt":
            if args.exit_on_prompt:
                sys.exit(3)
            run_prompt(msg, stream, mcp_status, system_text)
        elif method is not None and msg_id is not None:
            send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "Method not found"}})


if __name__ == "__main__":
    main()
