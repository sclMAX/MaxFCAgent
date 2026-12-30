---
title: Configuration
owner: sclMAX
sources:
  - freecad/maxfcagent/path_policy.py
  - freecad/maxfcagent/init_gui.py
  - freecad/maxfcagent/bridge.py
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/custom_agents.py
  - freecad/maxfcagent/chat/consent.py
  - freecad/maxfcagent/chat/api_providers.py
  - freecad/maxfcagent/chat/api_client.py
  - freecad/maxfcagent/chat/keyring_store.py
  - freecad/maxfcagent/chat/sandbox.py
  - freecad/maxfcagent/chat/agent_env.py
  - freecad/maxfcagent/tools/fem_common.py
  - freecad/maxfcagent/tools/fem_solver.py
  - freecad/maxfcagent/tools/mesh.py
  - mcp/maxfcagent_mcp.py
  - tools/freecad-dev.py
  - tools/freecadcmd-locked
  - tools/update-translations.sh
verified: 6479ff1
status: current
---

# Configuration

MaxFCAgent has no configuration file. Its settings are FreeCAD preferences, a few environment variables and one command-line option. No setting is required to start.

**API keys are not settings.** They are in the system keyring, never in a preference or in an environment variable that MaxFCAgent sets: see [API keys](../security.md#api-keys).

## MaxFCAgent's preferences

All are in the group `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`. "Read in" is relative to `freecad/maxfcagent/`. None is required, and none is meant to hold a secret.

### Folders and sandbox

| Preference | Type | Default | Effect | Set by | Read in |
|---|---|---|---|---|---|
| `AllowedFolders` | String: folders separated by `:` (`;` on Windows) | Empty | Folders the tools may read and write, besides the document's and the session's | The user: **Edit > Preferences > MaxFCAgent**, or **Folders** in the chat's settings | `path_policy.py` |
| `ReadOnlyFolders` | String, same format | Empty | Folders the tools may read but not write. A folder in both lists is read-only | The same page, with the **Read only** switch | `path_policy.py` |
| `AgentSandbox` | Bool | `true` | Runs the chat's agent inside `bwrap`. Only Linux looks at it | The same page | `chat/sandbox.py` |

The tools follow a change in the folders at once. The sandbox takes it from the next **New chat**. The rules are in [Folders the tools may use](../security.md#folders-the-tools-may-use) and [The agent's sandbox](../security.md#the-agents-sandbox-linux).

### Agents

| Preference | Type | Default | Effect | Set by | Read in |
|---|---|---|---|---|---|
| `Provider` | String: a provider id | Empty: `custom` if offered, else the first one offered | The agent the chat shows when it opens | The chat, when the user connects | `chat/providers.py` |
| `ConfigPicks` | JSON object: provider id → option → value | None | The model and effort sent to a new session | The chat, once the agent confirms a pick | `chat/providers.py` |
| `WebClaude`, `WebCodex`, `WebGemini` | Bool | `true` | Keeps that agent's own web tools on | The user: the **Web** switch in the chat's settings | `chat/providers.py` |
| `Consents` | JSON list of strings | None | The services the user accepted. Empty it to be asked again | The chat, on **Connect** | `chat/consent.py` |
| `HiddenAgents` | JSON list of provider ids | None | Agents of the list that the user took out of the chat | The user: **Remove** and **Add back** in the settings | `chat/providers.py` |
| `CustomAgents` | JSON list of `{"id", "name", "command"}` | None | The agents the user added | The user: **Add agent…** in the settings | `chat/custom_agents.py` |
| `AgentCommand` | String: a command line | Empty | One custom agent, from before `CustomAgents` | The user, by hand. MaxFCAgent empties it when that agent is edited or removed | `chat/providers.py` |

> Inferred: do not write a key or a token in a custom command. The command is kept as plain text, and the chat shows it when it starts the agent ("Starting the agent: ...").

What is written, validated and forgotten, and when, is in the [data of the agent providers](../features/agent-providers/data.md#preferences).

### Providers with an API key

| Preference | Type | Default | Effect | Set by | Read in |
|---|---|---|---|---|---|
| `ApiProviders` | JSON list of `{"id", "name", "url", "models", "images"}` | None | The providers of the **API** tab, without their keys | The user: the **API** tab | `chat/api_providers.py` |
| `ApiProvidersDamaged` | String | Empty | A copy of the first `ApiProviders` text that was not a list, for the user to recover | MaxFCAgent | `chat/api_providers.py`, only to know if there is a copy |
| `ApiKeysToRemove` | JSON list of provider ids | None | Keys still to delete from the keyring, tried again when the chat or its settings open after a restart | MaxFCAgent | `chat/api_providers.py` |

The fields and their limits are in the [data of the API agent](../features/api-agent/data.md#provider-record).

### Toolbar

| Preference | Type | Default | Effect | Set by | Read in |
|---|---|---|---|---|---|
| `ToolbarSetUp` | Bool | None | `true`: a version before 0.3.0 wrote its global toolbar. `false`: this version has dealt with that toolbar, and does not look at it again. A new installation has none | MaxFCAgent, on the first start after an update | `init_gui.py` |

On that start `init_gui.py` removes FreeCAD's group `User parameter:BaseApp/Workbench/Global/Toolbar/MaxFCAgent`, which those versions wrote, if it has one of their default sets of commands. If the toolbar was hidden or deleted, it writes `MaxFCAgent` as `false` in `User parameter:BaseApp/MainWindow/Toolbars`, where FreeCAD keeps which toolbars are shown. The toolbar of this version is not in the parameters: see [ADR 0006](../adr/0006-no-workbench.md).

### Change one by hand

Use the interface when it has the setting. For `AgentCommand` there is no other way than FreeCAD's Python console:

```python
group = App.ParamGet("User parameter:BaseApp/Preferences/Mod/MaxFCAgent")
group.SetString("AgentCommand", "claude-agent-acp")
```

A damaged JSON preference does not stop the chat: it counts as empty.

## Preferences of other workbenches

The tools read these to find external programs. MaxFCAgent never sets them, and it reads them without creating missing groups.

| Preference, under `BaseApp/Preferences/Mod/` | Default when unset | Used for | Read in |
|---|---|---|---|
| `Fem/Ccx/ccxBinaryPath` | FreeCAD's `bin`, then `PATH` | CalculiX | `tools/fem_common.py` |
| `Fem/Gmsh/gmshBinaryPath` | The same | Gmsh, in the FEM tools | `tools/fem_common.py` |
| `Fem/Elmer/elmerBinaryPath`, `Fem/Elmer/gridBinaryPath` | The same | ElmerSolver and ElmerGrid | `tools/fem_common.py` |
| `Fem/Z88/z88BinaryPath` | The same | Z88 | `tools/fem_common.py` |
| `Fem/Mystran/mystranBinaryPath` | The same | MYSTRAN | `tools/fem_common.py` |
| `Fem/Netgen/NetgenPythonPath` | FreeCAD's own Python, then `python3` on `PATH` | The Python that imports `netgen` | `tools/fem_common.py` |
| `Fem/Ccx/AnalysisNumCPUs` | The number of CPUs | Threads of CalculiX | `tools/fem_solver.py` |
| `Fem/Elmer/ThreadsPerTask` | 1 | Threads of Elmer | `tools/fem_solver.py` |
| `Mesh/gmshExe` | `gmsh` on `PATH`, then FreeCAD's `bin` | `mesh.remesh_gmsh` | `tools/mesh.py` |

FreeCAD's own workbench code, which the tools call, reads its own preferences too. They are not listed here.

## Environment variables

### Read by MaxFCAgent

| Variable | Default when unset | Effect | Set by | Secret? | Read in |
|---|---|---|---|---|---|
| `MAXFCAGENT_BRIDGE_FILE` | The next row | Path of the [bridge file](../features/bridge-mcp/data.md#bridge-file). FreeCAD and the MCP server must agree on it. On Windows, use only a folder that other users cannot read: MaxFCAgent cannot check it | The user; `--headless` and the chat, for the MCP server they start | The path no, the file's token **yes** | `freecad/maxfcagent/bridge.py`, `mcp/maxfcagent_mcp.py` |
| `XDG_RUNTIME_DIR` | `maxfcagent-<uid>` in the temporary folder (on Windows, `maxfcagent` in `%LOCALAPPDATA%`) for the bridge file, `/tmp/freecad-agents-<uid>` for the lock | Folder of the bridge file (not on Windows) and of the shared FreeCAD lock. The sandbox hides it from the agent | The desktop session | No | The same two, `chat/sandbox.py`, `tools/freecadcmd-locked`, `tools/freecad-dev.py` |
| `MAXFCAGENT_LOCK_STATE_FILE` | No state is written | File where the launcher says `waiting` or `locked` | The MCP server with `--headless`. Not for users | No | `tools/freecadcmd-locked` |
| `PATH` | — | Where the agents, `npx`, `node`, `bwrap`, `xdg-dbus-proxy`, `secret-tool` and `python3` are looked for | The system | No | `shutil.which`, in several modules |
| `HOME` | The user's home | Which folders the sandbox opens and hides. The session folders go in `~/MaxFCAgent` | The system | No | `chat/sandbox.py`, `chat/controller.py` |
| `TMPDIR` and the others Python's `tempfile` takes | The system's temporary folder | Temporary files of the exports, FEM runs and captures, and the bridge file without `XDG_RUNTIME_DIR`, except on Windows | The system | No | `tempfile`, in several modules |
| `DBUS_SESSION_BUS_ADDRESS` | `$XDG_RUNTIME_DIR/bus` | Session bus for Antigravity's keyring proxy, and for `secret-tool` | The desktop session | No | `chat/sandbox.py`, `chat/keyring_store.py` |
| `XAUTHORITY` | None | The X cookie file, hidden from the agent | The desktop session | The file **yes** | `chat/sandbox.py` |
| `CODEX_CONFIG` | None | JSON settings for Codex. The chat keeps them and turns the ChatGPT apps off | The user | It may hold secrets | `chat/agent_env.py` |
| `https_proxy`, `no_proxy` and the like | The system's proxy settings | Proxy for the model APIs and for installing agents | The user | **Yes**, with a password | `chat/api_client.py`, and Python's `urllib` in `chat/agents.py` |

The keyring program gets only the variables of `ENVIRONMENT` in `chat/keyring_store.py` and `LC_*`.

### Given to an agent of the chat

The agent process gets an allowlist and nothing else: some common variables, and those that start with its provider's prefixes, for example `ANTHROPIC_` or `OPENAI_`. The full list is in [Open the chat](../chat.md#open-the-chat), and the code is `chat/agent_env.py`. **These may be secrets**, for example an API key of the provider in the user's environment.

MaxFCAgent sets these itself:

| Variable | Value | For |
|---|---|---|
| `INITIAL_AGENT_MODE` | `read-only` | Codex |
| `CODEX_CONFIG` | The user's, with `features.apps` false. Also `"web_search": "disabled"` with the web switch off | Codex |
| `MAXFCAGENT_BRIDGE_FILE` | The path of the bridge file | The stdio MCP server, through ACP `session/new` |

### Given to FEM solvers

A solver gets FreeCAD's whole environment, plus `OMP_NUM_THREADS` for CalculiX and Elmer and `PASTIX_MIXED_PRECISION` for CalculiX (`_commands` in `tools/fem_solver.py`, `tools/fem_run.py`).

### Only for development

| Variable | Default | Effect | Read or set in |
|---|---|---|---|
| `LUPDATE`, `LRELEASE` | `lupdate6`, `lrelease6` | The Qt translation programs | `tools/update-translations.sh` |
| `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `FREECAD_USER_HOME`, `FREECAD_USER_DATA`, `FREECAD_USER_TEMP`, `TMPDIR` | — | Set to folders of the test profile. `PYTHONHOME` and `PYTHONPATH` are removed | `tools/freecad-dev.py` |

## Options of the MCP server

`mcp/maxfcagent_mcp.py`, the stdio server, has one option besides `--help`:

| Option | Default | Effect | Set by | Secret? |
|---|---|---|---|---|
| `--headless FREECADCMD` | Not used: it connects to a running FreeCAD | Starts a private FreeCAD without a window, with this `FreeCADCmd` program. It ignores `MAXFCAGENT_BRIDGE_FILE` and makes its own | Whoever registers the server in the agent: see [Without a GUI](../development.md#without-a-gui) | No |

The time limits are constants, not settings: see [Timeouts](../features/bridge-mcp/flows.md#timeouts) and [Limits in the code](../architecture/nfr.md#limits-in-the-code).

## Options of the development launcher

`tools/freecad-dev.py` takes the files to open and `--mod PATH`, which can be repeated: see [Local setup](local-setup.md#4-start-freecad-with-the-addon).
