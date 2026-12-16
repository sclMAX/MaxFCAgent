# Direct-API mode: design note (Phase 5, T2, S2)

This is research only; nothing was implemented. An explorer read freecad-ai's sources (ghbalf/freecad-ai at HEAD, files under `freecad_ai/`) and our seams. The parent summarises its findings here.

## How freecad-ai does it

**Providers:** 27, in `llm/providers.py`, each with `base_url`, `default_model`, `api_style` and `supports_tools`. There are only two wire styles:
- `anthropic`: the Messages API, used by Anthropic only.
- `openai`: chat/completions, used by the other 26, including Ollama `/v1` and Gemini's OpenAI-compatible endpoint.

**Client:** `llm/client.py`, about 66 KB.
- It streams SSE through `urllib` and assembles tool-call deltas.
- It retries with a delay.
- It probes Ollama's tool, vision and thinking capabilities with `/api/show`.
- It uses Anthropic prompt caching.
- It logs usage.

**Agent loop:** `_LLMWorker(QThread)` in `ui/chat_widget.py`.
1. It streams a response.
2. If the response has no tool calls, it stops. Otherwise it asks the main thread to run the tools and waits.
3. It loops, bounded by `max_turns`.
4. It stops when a response is truncated, instead of running half-formed tool calls.

Tools run on the main thread, so the GUI never freezes on network calls.

**Keys** (`utils/secret_source.py`): a literal, `file:/path`, or `cmd:<shell>` (10 s timeout). `cmd:` reaches `secret-tool`, macOS `security` and the PowerShell credential manager. A literal key is stored in plain text in config.

**Attachments:** images go as vision blocks; PDFs are not built in.

**License:** LGPL-2.1 code, so no copying; reimplement from the public API docs.

## Our seams

**Tools:** the MCP server exposes 4 meta-tools: `find_commands`, `call_command`, `inspect_document`, `screenshot`.
- They map to `registry.find` and `registry.call`.
- Each `Tool` has a JSON-schema `input`, a `doc` and a `mutating` flag.
- So the direct mode can reuse those 4 schemas, or expose top-N registry tools as functions.

**Integration:** an in-process fake ACP agent.
- It is a transport whose `write()` takes JSON-RPC and replies through the same callback.
- It implements initialize, session/new, session/prompt, session/cancel, and session/request_permission before mutating tools.
- `ChatController`, transcript, undo and turns stay unchanged.

**Threading:** a short-lived thread does one streaming HTTP request into a `queue.Queue`.
- A main-thread QTimer drains the queue and runs `registry.call`; the GUI bridge already runs registry calls on the main thread.
- No Qt types are used in the thread, and there are no cross-thread waits.

**Context:** `AGENT_CONTEXT` becomes the system prompt, and the skills are reached through `skill_reference`.

## Options

| Choice | Recommended | Alternatives |
|---|---|---|
| Wire format | OpenAI-compatible chat/completions first: OpenAI, OpenRouter, Ollama, LM Studio, Gemini compat (~250 lines) | Anthropic Messages second (~250 lines); native Gemini not needed |
| Integration | In-process fake ACP transport (~150 lines of shim, zero controller change) | A separate listener: more parts, no gain |
| Tool surface | 4 meta-tools first | Top-N registry tools as functions, for weak or local models |
| Credentials | `env:`, `file:`, `cmd:` prefixes, plus a literal as the last resort (plain text in `user.cfg`) | A keyring library (not stdlib) |

## Risks
- **Keys:** never log headers; a `cmd:` string is itself executable.
- **Prompt injection:** notes, PDFs and document text can steer a model that holds mutating tools. Mitigations: permission prompts, and treating tool output as data.
- **GUI freeze:** keep network work off the main thread, with timeouts and cancellation mid-stream.
- **Provider drift:** `max_tokens` vs `max_completion_tokens`, `tool_choice`, usage fields. Keep a small override table.
- **Local models (Ollama), unverified general knowledge:** malformed tool calls, loops, small default context. Gate on `/api/show` and cap the steps.

## Size

About 1,000 to 1,400 lines plus tests, in ~6 tasks:
1. OpenAI client and SSE.
2. Loop plus fake ACP transport.
3. Wiring plus profile and key UI.
4. Credential resolver.
5. Anthropic client.
6. Docs and a real-model GUI test.

## Open questions for the user
1. Anthropic native in the first cut, or OpenAI-compatible only?
2. Should mutating tools always ask for permission in direct mode?
3. Is a plain-text key in FreeCAD parameters acceptable as the default, with `env:`, `file:` and `cmd:` as the safer options?
