---
title: Agent providers, data model
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/providers.py
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/custom_agents.py
  - freecad/maxfcagent/chat/sandbox.py
verified: 6479ff1
status: current
---

# Data model

There is no database. The data lives in three places: FreeCAD's preferences, the folder of installed agents, and memory.

```mermaid
erDiagram
    CURATED ||--o{ MANIFEST : "installed as"
    CURATED ||--o| PROVIDER : "offered as"
    CUSTOM_AGENT ||--o| PROVIDER : "offered as"
    CURATED ||--o{ PLAN : "planned as"
    PLAN ||--o| MANIFEST : "writes"
    CURATED {
        string id
        string provider
        string name
    }
    CUSTOM_AGENT {
        string id
        string name
        string command
    }
    PROVIDER {
        string id
        string name
        list argv
    }
    PLAN {
        string id
        string version
        string kind
        bool ready
        string problem
    }
    MANIFEST {
        string id
        string version
        string kind
        list args
    }
```

## Provider entry (memory)

`providers.available_providers` makes one for each offered provider. They are made again at each chat start.

| Field | Type | Meaning | Valid values |
|---|---|---|---|
| `id` | string | The provider id | `claude`, `codex`, `gemini`, `antigravity`, `custom`, `custom:<uuid>`; `api:<uuid>` for an [API provider](../api-agent/README.md) |
| `name` | string | The name in the selector | Not empty |
| `argv` | list of strings | The launch command | The first item is an absolute path. An API provider has no `argv` but `kind: "api"` |

A curated agent has two ids. The registry id (`claude-acp`, `codex-acp`, `gemini`, `antigravity-acp`) names its folder on disk. The provider id (`claude`, `codex`, `gemini`, `antigravity`) is used everywhere else. `agents.CURATED` pairs them.

## Preferences

All are in the group `User parameter:BaseApp/Preferences/Mod/MaxFCAgent` (`providers.PREF_GROUP`).

| Name | Type | Meaning | When unset or damaged | Written by |
|---|---|---|---|---|
| `Provider` | string | The provider chosen last | Empty: `choose_provider` decides | `providers.save`, `providers.forget` |
| `AgentCommand` | string | The user's single command, from before `CustomAgents` | Empty: not offered | The user by hand; `custom_agents` empties it when that agent is edited or removed |
| `CustomAgents` | JSON list | The user's agents: `{"id", "name", "command"}` | None | `custom_agents.save`, `custom_agents.remove` |
| `HiddenAgents` | JSON list of provider ids | Curated agents taken out of the chat | None | `providers.set_hidden` |
| `Consents` | JSON list | The services the user accepted before connecting | None | `consent.give`, of the [chat](../chat/README.md) |
| `ConfigPicks` | JSON object | `{provider id: {config id: value}}`, the model and effort picks | None | `providers.save_pick`, `providers.forget` |
| `WebClaude`, `WebCodex`, `WebGemini` | bool | Whether the agent's web tools are on | On | `providers.save_web` |
| `AgentSandbox` | bool | Whether to use the sandbox (Linux) | On | `sandbox.set_enabled` |

The rest of the settings are in [Configuration](../../operations/config.md).

### Rules of a custom agent

`custom_agents.save` refuses the entry, with a message, and saves nothing when:

- the name or the command is empty, or has a character that cannot be shown;
- another custom agent, or a curated one, has that name (in any case);
- the program is not found.

A name is cut at 60 characters (`NAME_LENGTH`). An entry that is not valid, because someone edited the preference by hand, is not offered, and stays in the list as it was.

## Install plan (memory)

`agents.plan` makes it from the registry and `agents.probe` completes it. The Install dialog shows it before anything is downloaded.

| Field | Kind | Meaning |
|---|---|---|
| `id`, `provider`, `name`, `title`, `version` | All | Which agent, and the registry's version |
| `kind` | All | `binary`, `npx`, or `None` when it cannot be installed here |
| `ready`, `problem` | All | Whether **Install** is offered, else why not |
| `url`, `sha256`, `archive`, `cmd`, `args`, `platform` | `binary` | What to download and run. `archive` is `tar.gz`, `tar.bz2`, `zip` or `raw` |
| `package`, `args`, `npx`, `node`, `node_min` | `npx` | The pinned npm package, and the Node.js found and needed |
| `size` | Both | Bytes, or `None` when unknown. For npx, the package without its dependencies |

## Installed agent (disk)

The root is `<FreeCAD user data dir>/MaxFCAgent` (`providers.install_root`).

```text
<root>/agents/
  <registry id>/<version>/
    maxfcagent-install.json    the manifest
    ...                        the unpacked archive (binary only)
  .partial-*/                  staging: an install or a removal in progress, or what a crash left
```

| Manifest field | Kind | Meaning |
|---|---|---|
| `id`, `version` | Both | Must match the names of the two folders |
| `kind` | Both | `binary` or `npx` |
| `args` | Both | The arguments after the program |
| `sha256`, `url` | `binary` | What was downloaded and checked |
| `cmd` | `binary` | The program, relative to the version folder |
| `package` | `npx` | The npm package with its exact version |

`agents.installed` trusts a folder only when its manifest is valid: the ids match, the program exists inside the folder and can be run, or the package has a concrete version. It ignores any other folder. With several versions it takes the highest one, by its first three numbers.

An npx agent has only the manifest. npx downloads the package into npm's cache when the agent first starts.

## Retention

- An installed agent stays until the user uninstalls it. An update removes the older versions (`agents.remove_older`).
- An uninstall keeps the agent's own files, for example `~/.claude`, npm's cache, and the web switch.
- Removing a custom agent also drops its saved picks, and the saved choice when it was that one (`providers.forget`).
- A `.partial-*` folder with no change for 24 hours is removed by the next install (`STALE_PARTIAL_SECONDS`).
