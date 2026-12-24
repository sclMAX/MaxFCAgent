---
title: Agent providers, flows
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/install_dialog.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/agent_env.py
  - freecad/maxfcagent/chat/web_switch.py
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/controller.py
  - freecad/maxfcagent/chat/dock.py
verified: 176e049
status: current
---

# Flows

## Install an agent

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant D as InstallDialog
    participant A as agents (worker thread)
    participant R as ACP registry
    participant H as Download host
    U->>D: Install…
    D->>A: build_plan
    A->>R: GET registry.json
    A->>H: HEAD archive (its size)
    A-->>D: plan
    D-->>U: version, URL, size, sha256, folder
    U->>D: Install
    D->>A: install(plan)
    A->>H: GET archive into .partial-*
    alt sha256 matches
        A->>A: unpack, check each entry
        A->>A: write the manifest, rename into place
        A-->>D: done
        D-->>U: the agent is shown, ready to connect
    else wrong sha256, error or cancel
        A->>A: delete .partial-*
        A-->>D: failed or cancelled
        D-->>U: the reason and Try again, or closed if cancelled
    end
```

The diagram shows a binary. For an npx agent the probe asks the npm registry for the size and the minimum Node.js. The install then writes only the manifest: there is nothing to download or check.

How `agents.plan` chooses:

1. The binary for this platform, when the registry gives a sha256 and an archive MaxFCAgent can unpack.
2. Else the npx package. It must have a concrete version, and needs `npx` and `node` on `PATH`.
3. Else nothing, with the reason in `problem`.

Every value from the registry is checked first. A bad version, URL, sha256, command or package makes the entry "not valid", and nothing is offered.

### Failures

In each of these cases nothing is installed.

| What happens | Limit | Result |
|---|---|---|
| The registry cannot be read, is not JSON or is too large | 30 s for each network operation, 4 MiB | Error, **Install** stays disabled |
| A URL or a redirect is not `https://` | | Refused |
| Node.js is missing or too old | The package's `engines.node` | Explanation, no **Install** button |
| The download is too large | 1 GiB | Error |
| The download is too slow | 600 s, plus 1 s for each 32 KiB | Error |
| The download is cut short | | Error with the bytes received |
| The sha256 does not match | | Error with both values. The archive is never opened |
| An entry leaves the folder, appears twice, is a device, or links outside | | Error that names the entry |
| The unpacked files are too large | 3 GiB | Error |
| The program is not in the archive | | Error |
| The folder cannot be written | | Error |

Nothing is retried by itself: **Try again** repeats the install with the same plan. MaxFCAgent never runs what it downloads during the install.

### Cancel, repeat and concurrency

- `install` checks the cancel between pieces of the download, between archive entries, and just before the final rename. After that rename the agent is installed. If the cancel came in that instant, `_finish_after_cancel` treats the install as done: the agent is shown, ready to connect.
- Installing a version that is already there and valid returns at once and downloads nothing.
- Two installs of the same version use separate staging folders. The second to finish uses the first one's result.

### On Windows

> Inferred: an archive with symbolic links fails to unpack where the user may not create them. `os.symlink` raises an `OSError` then, and `agents._extract` turns it into "Cannot unpack the … archive". No test covers it.

## Update and uninstall

- **Update** is the install flow with one more check: the version must be higher than the installed one (`agents.is_newer`). After it, `agents.remove_older` removes the older versions. One that is in use may stay, and the highest version is the one used.
- **Uninstall** asks first. If the agent is in use its chat is closed before the removal. `agents.uninstall` moves the folder into a `.partial-*` one with a single rename and then deletes it, so the agent is never left half removed in its place. If the rename fails, nothing changes and the reason is shown. A new chat then starts with the next provider.

## Start an agent

```mermaid
sequenceDiagram
    autonumber
    participant C as ChatController
    participant P as providers
    participant E as agent_env
    participant W as web_switch
    participant S as sandbox
    participant X as Agent process
    C->>P: available()
    P-->>C: the offered providers with their argv
    C->>E: agent_environment(os.environ, id)
    E-->>C: env
    opt the web switch is off
        C->>W: turn_off(id, argv, env)
        W-->>C: argv, env and a line for the chat
    end
    C->>S: for_chat(argv, cwd, bridge file, id)
    alt cannot make the sandbox
        S-->>C: ChatError
        C->>C: show it, remove the empty session folder
    else ready
        S-->>C: argv, line and stop
        C->>X: start with exactly env, in cwd
        C->>X: ACP initialize, then session/new
    end
```

The order matters: the web switch adds Gemini's policy file to the command, and the sandbox then sees it there and binds it, so that Gemini can read it.

### Environment

`agent_env.agent_environment` copies only the allowed variables. The process inherits nothing else. The lists are in [Chat inside FreeCAD](../../chat.md#open-the-chat). For Codex it also:

- sets `INITIAL_AGENT_MODE` to `read-only`;
- rewrites `CODEX_CONFIG` so that `features.apps` is false. The other settings in it are kept. If it is not a JSON object it is replaced, and the chat says so.

### Web switch off

| Agent | What changes | When it cannot be done |
|---|---|---|
| Claude | `session_meta` leaves out `WebSearch` and `WebFetch` | |
| Codex | `CODEX_CONFIG` gets `"web_search": "disabled"` | |
| Gemini | `--admin-policy <gemini-no-web.toml>` | The system has its own policies, or the file cannot be used. The agent starts anyway **with its web on**, and the chat shows an error |

The chat looks for the system's Gemini policies before the start, and also watches Gemini's stderr for its own warning (`GEMINI_IGNORES`). Off does not mean without network: see [The web of an agent](../../security.md#the-web-of-an-agent).

### Sandbox, on Linux

`sandbox.prepare` decides:

1. With the `AgentSandbox` preference off, the agent runs as it is, and the chat says so.
2. If the session's folder is the home folder or above it, it refuses.
3. If `bwrap` is missing, it refuses.
4. It runs `bwrap` once, for at most 10 seconds, to see that it can make a user namespace. If not, it refuses. A pass is remembered until FreeCAD closes, a failure is not.
5. It creates the agent's missing state folders, so that a first sign-in can be saved. It creates none for a custom command.
6. It builds the command line with `sandbox_argv`. What is writable, read-only and hidden is in [The agent's sandbox](../../security.md#the-agents-sandbox-linux).

A refusal never falls back to running without the sandbox: the user has to turn it off.

For Antigravity alone, step 6 first starts `xdg-dbus-proxy` outside the sandbox. It lets only the keyring service through.

- The proxy has 5 seconds to be ready. If it fails, the agent does not start.
- Without the program, or without a session D-Bus, Antigravity starts without it and the chat says it may not sign in.
- The proxy is stopped after the agent, when the chat drops it.

### Sandbox, on Windows and macOS

There is none (`sandbox.exists`). `prepare` returns the command as it is, with a line for the chat: "The agent runs without a sandbox: there is none on this system. It can write wherever your user can." `consent.question` says it too, before the first connection. See [Known gaps](README.md#known-gaps).
