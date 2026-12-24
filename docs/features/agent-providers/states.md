---
title: Agent providers, states
owner: sclMAX
sources:
  - freecad/maxfcagent/chat/agents.py
  - freecad/maxfcagent/chat/install_dialog.py
verified: e2ad000
status: current
---

# States

## An installed version on disk

No field holds this state. `agents` reads it from the folders each time (see [the layout](data.md#installed-agent-disk)).

```mermaid
stateDiagram-v2
    [*] --> Absent
    Absent --> Staging: install
    Staging --> Installed: one rename
    Staging --> Absent: failure or cancel
    Staging --> Leftover: FreeCAD ends
    Installed --> Damaged: files changed outside
    Damaged --> Installed: install again
    Installed --> Absent: uninstall or newer version
    Damaged --> Absent: uninstall
    Leftover --> Absent: next install, after 24 hours
```

| From | To | Trigger | Guard | Code |
|---|---|---|---|---|
| Absent | Staging | **Install** or **Update** | The plan is ready | `agents.install` |
| Staging | Installed | The rename of `tree` to `<id>/<version>` | sha256 correct, archive safe, program present, not cancelled | `agents.install` |
| Staging | Absent | Any error, or a cancel | | `agents.install`, its `finally` |
| Staging | Leftover | FreeCAD ends in the middle | | None: the `finally` does not run |
| Installed | Damaged | A missing program or an unreadable manifest | | Seen by `agents._read_manifest` |
| Damaged | Installed | The same version is installed again | | `agents.install` moves the damaged folder away |
| Installed, Damaged | Absent | **Uninstall** | No symbolic link at the agent's folder or above it in `agents` | `agents.uninstall` |
| Installed | Absent | An update to a higher version | Valid manifest, lower version | `agents.remove_older` |
| Leftover | Absent | The next install | No change for 24 hours | `agents._remove_leftovers` |

## Findings

- A damaged version is ignored. When it is the only one, the settings have no **Uninstall** button for the agent. `remove_older` leaves the folder on disk. An install of that same version replaces it, and an uninstall after installing any version removes it.
- When a removal cannot delete every file, the agent is already gone from its place. The rest stays in a `.partial-*` folder for the next install to sweep.
- A cancel that comes after the last check does not stop the install: see [Install an agent](flows.md#install-an-agent).
