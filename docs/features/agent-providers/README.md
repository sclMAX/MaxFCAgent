---
title: Agent providers
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/custom_agents.py
  - freecad/maxfcagent/chat/custom_dialog.py
  - freecad/maxfcagent/chat/install_dialog.py
  - freecad/maxfcagent/chat/agent_env.py
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/web_switch.py
  - freecad/maxfcagent/chat/gemini-no-web.toml
verified: 6479ff1
status: current
---

# Agent providers

This feature decides which agents the chat can run and how each one is started. An agent here is an external program that speaks the Agent Client Protocol (ACP) over its standard input and output: Claude, Codex, Gemini, Antigravity, or a command of the user's.

Use cases:

- Offer the agents found on this machine, and remember the chosen one.
- Install, update and uninstall Claude, Codex, Gemini and Antigravity from the ACP registry.
- Add agents with a command of the user's, and take any agent out of the chat.
- Start an agent with a filtered environment, inside a sandbox on Linux, and with its web tools off when the user says so.

How to use all this is in [Chat inside FreeCAD](../../chat.md#choose-the-agent). What each agent may do is in [Security](../../security.md#the-agents-own-tools).

Models reached through an API key are offered in the same list, but they run without a process. They are the [api-agent](../api-agent/README.md) feature.

## Components (C4 level 3)

```mermaid
flowchart TB
    subgraph ui["Qt dialogs"]
        install["InstallDialog"]
        custom["CustomDialog"]
    end
    subgraph logic["Qt-free logic"]
        prov["providers"]
        cust["custom_agents"]
        ag["agents"]
        env["agent_env"]
        web["web_switch"]
        sb["sandbox"]
    end
    ctrl["ChatController (chat feature)"]
    reg["ACP registry (external)"]
    npm["npm registry (external)"]
    proc["Agent process"]
    custom --> cust
    install --> ag
    ag -->|"HTTPS"| reg
    ag -->|"HTTPS"| npm
    prov --> ag
    prov --> cust
    ctrl --> prov
    ctrl --> env
    ctrl --> web
    ctrl --> sb
    ctrl -->|"starts"| proc
```

| Component | Responsibility | Code |
|---|---|---|
| `providers` | Offered providers and their launch commands, the saved choice and picks, Claude's session options, the modes the chat allows | `freecad/maxfcagent/chat/providers.py` |
| `agents` | Read the registry, plan, download, check, unpack, find, update and remove the installed agents | `freecad/maxfcagent/chat/agents.py` |
| `custom_agents` | The list of the user's own commands | `freecad/maxfcagent/chat/custom_agents.py` |
| `CustomDialog` | Add or edit one of those commands | `freecad/maxfcagent/chat/custom_dialog.py` |
| `InstallDialog`, `Job` | Show the plan, run the install on a worker thread, report progress and errors | `freecad/maxfcagent/chat/install_dialog.py` |
| `agent_env` | The allowlist of environment variables, and Codex's fixed ones | `freecad/maxfcagent/chat/agent_env.py` |
| `sandbox` | The `bwrap` command line on Linux, and Antigravity's keyring proxy | `freecad/maxfcagent/chat/sandbox.py` |
| `web_switch` | How Codex and Gemini start with their web tools off | `freecad/maxfcagent/chat/web_switch.py`, `freecad/maxfcagent/chat/gemini-no-web.toml` |

The settings dialog that lists the agents (`config_dialog.py`) and the code that joins these parts (`controller.py`, `dock.py`) belong to the [chat](../chat/README.md) feature.

## Where each agent comes from

`providers.available_providers` tries the sources in this order and offers a provider only when one of them resolves:

| Provider id | First | Then | Last |
|---|---|---|---|
| `claude` | `claude-agent-acp` on `PATH` | installed by MaxFCAgent | `npx` with the pinned `DEFAULT_PACKAGE` |
| `codex` | `codex-acp` on `PATH` | installed by MaxFCAgent | |
| `gemini` | installed by MaxFCAgent | | |
| `antigravity` | `agy acp`, with `agy` on `PATH` | installed by MaxFCAgent | |
| `custom` | the `AgentCommand` preference | | |
| `custom:<uuid>` | the command in `CustomAgents` | | |

- An id in `HiddenAgents` is not offered.
- The API providers come last.
- `choose_provider` takes the saved choice when it is offered, else `custom`, which the user set. Otherwise none: the user has to pick one, and **Connect** opens the list.
- Picking one starts nothing: the [chat](../chat/README.md) starts it on **Connect**, once the user accepted its service.
- With nothing to offer, `available_providers` raises a `ChatError`: the problem of the `AgentCommand` command if there is one, else that an agent can be added in the settings.

## What limits each agent

| Provider | Session options | Environment | Web switch |
|---|---|---|---|
| Claude | `providers.session_meta`: a fixed tool list, no user settings, only the session's MCP server | `ANTHROPIC_*`, `CLAUDE_*` | The two web tools leave both lists |
| Codex | None | `OPENAI_*`, `CODEX_*`, plus `INITIAL_AGENT_MODE=read-only` and a `CODEX_CONFIG` with the ChatGPT apps off | `web_search: "disabled"` in `CODEX_CONFIG` |
| Gemini | None | `GEMINI_*`, `GOOGLE_*` | `--admin-policy` with `gemini-no-web.toml` |
| Antigravity | None | `GOOGLE_*`, `ANTIGRAVITY_*` | None |
| Custom command | None | The variables of every provider, since the program is unknown | None |

Every agent also gets the common variables (`agent_env.COMMON_NAMES` and `COMMON_PREFIXES`). `providers.ALLOWED_MODES` lists the session modes the chat accepts for Codex and Claude. The reasons behind these limits, and what they do not cover, are in [Security](../../security.md#the-agents-own-tools).

## On each operating system

Linux, Windows and macOS are supported. The protection is not the same on the three, and CI runs the addon inside FreeCAD only on Linux x86_64; on Windows and macOS it runs the host tests.

| | Linux | macOS | Windows |
|---|---|---|---|
| Sandbox | `bwrap`, on by default. The agent does not start when it is on and cannot work | **None** | **None** |
| Message about the sandbox | The chat says what the agent may write, or that the sandbox is off | Before the first connection and at the start of every chat, the chat says that there is none | As on macOS |
| `AgentSandbox` preference | Decides | Shown in the settings, no effect | Shown in the settings, no effect |
| Environment | Common variables and the provider's, names match exactly | As on Linux | The system's own variables pass too (`WINDOWS_NAMES`, `WINDOWS_PREFIXES`), names match in any case |
| Registry build (`platform_key`) | `linux-x86_64` or `linux-aarch64`, with `-musl` on a musl system | `darwin-x86_64` or `darwin-aarch64` | `windows-x86_64` or `windows-aarch64` |
| Custom command line (`_split`) | Shell rules (`shlex`) | As on Linux | A backslash is a path separator, and only double quotes group words |
| Gemini's own policy folder | `/etc/gemini-cli/policies` | `/Library/Application Support/GeminiCli/policies` | `C:\ProgramData\gemini-cli\policies` |

## Known gaps

- **No sandbox on Windows and macOS.** `sandbox.prepare` returns the command unchanged when the platform is not Linux. The agent runs with all the permissions of the user, limited only by its own tools. For Gemini, Antigravity and a custom command that means MaxFCAgent sets no limit on what they read, write or run.
- **No FreeCAD in the CI of Windows and macOS.** It runs the host tests there, without starting a real agent. Tests that name a system run on all of them, for example `test_off_linux_the_agent_starts_as_it_is_and_the_line_says_there_is_no_sandbox` in `tests/host/test_sandbox.py`.

The other limits are in [Security](../../security.md#known-limits).

## Depends on / used by

- Uses: the ACP registry and the npm registry, over HTTPS only.
- Uses: programs of the system: `npx` and `node` for npx agents, `bwrap` and `xdg-dbus-proxy` on Linux.
- Uses: `path_policy`, for the allowed and read-only folders the sandbox binds.
- Used by: the [chat](../chat/README.md), which starts the agent and shows the dialogs.
- Used by: the [api-agent](../api-agent/README.md), which shares the preference group, `Job` and the dialog style.

## Open questions

- Is a sandbox planned for Windows and macOS? TBD (owner: sclMAX)
- Who updates the pinned version in `providers.DEFAULT_PACKAGE`, and when? TBD (owner: sclMAX)

## See also

[Data](data.md) · [States](states.md) · [Flows](flows.md) · ADR: [0003 Sandbox the agent process](../../adr/0003-sandbox-the-agent-process.md)
