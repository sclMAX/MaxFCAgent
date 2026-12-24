---
title: Feature — workbench adapters (AGENT_API v1)
owner: sclMAX
sources:
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/tools/__init__.py
  - freecad/maxfcagent/tools/describe.py
  - freecad/maxfcagent/tools/skills.py
verified: e2ad000
status: current
---

# Workbench adapters (AGENT_API v1)

Lets a third-party FreeCAD workbench offer its own tools to the agent, without importing MaxFCAgent. The workbench ships one module, `freecad/<wb>/agent_tools.py`. MaxFCAgent finds it and registers its tools as `<wb>.<id>`.

The contract for workbench authors (module fields, calling convention, results, errors) is [ADR 0001](../../adr/0001-agent-api-v1.md). This page describes only the code that implements it.

Main uses:

- a workbench publishes tools, a `describe` function and a skill guide;
- an agent sees which adapters loaded, and why others did not, with `adapters.list`.

## Components (C4 level 3)

```mermaid
flowchart LR
    subgraph addon["Workbench addon"]
        at["freecad/&lt;wb&gt;/agent_tools.py"]
    end
    subgraph core["MaxFCAgent"]
        build["build_registry"]
        reg["adapters.register"]
        disc["discover and _load"]
        run["_tool_function"]
        desc["describe tool"]
        skill["skill_reference tool"]
        registry["Registry and executor"]
    end
    build --> reg --> disc
    disc -->|"imports and validates"| at
    reg -->|"registers tools"| registry
    registry -->|"calls"| run
    run -->|"plain keyword arguments"| at
    build --> desc -->|"objects the workbench owns"| at
    build --> skill -->|"SKILL file"| at
```

| Component | Responsibility | Code |
|---|---|---|
| `register` | Registers the tools of each valid adapter, and `adapters.list` | `freecad/maxfcagent/adapters.py` |
| `discover` | Scans `freecad.__path__`; turns a failure into a reason | `freecad/maxfcagent/adapters.py` |
| `_load`, `_tool`, `_check_schema`, `_resolve` | Validate the whole module: all of it loads, or none | `freecad/maxfcagent/adapters.py` |
| `_tool_function` | Wraps a workbench function as a registry tool: passes `doc` and `warnings`, converts the result | `freecad/maxfcagent/adapters.py` |
| `to_json` | Converts FreeCAD objects, vectors, placements and quantities | `freecad/maxfcagent/adapters.py` |
| `Adapter.owns` | Decides which adapter describes an object, by the module of its Proxy | `freecad/maxfcagent/adapters.py` |
| `describe` | Asks the owner adapter, or gives the generic description | `freecad/maxfcagent/tools/describe.py` |

Adapters are discovered each time `build_registry` runs: when the bridge starts, and when the API agent builds its own registry (`chat/api_tools.py`).

An adapter's code runs inside FreeCAD's process, when it is discovered and when its tools are called.

> Inferred: an adapter is as trusted as any other installed addon, since nothing in `adapters.py` isolates it.

## Depends on / used by

- Uses: [tool registry](../tool-registry/README.md) (schema validation, transaction, verification), `refs.py`, `schema.py`.
- Used by: agents, through `<wb>.*` tools, `describe` and `skill_reference`. MaxProFrame is the first workbench with an adapter ([phase2-maxproframe.md](../../../odd/tasks/phase2-maxproframe.md)).
- Tests: `tests/freecad/test_adapters.py`, with good and broken example workbenches in `tests/freecad/fixtures/freecad/`.

## Findings

Read in the code, not reproduced:

- `discover` catches `Exception`. An adapter that raises `SystemExit` when imported is not skipped: it stops `build_registry`.
- An adapter whose workbench has the name of a core guide (for example `cam`) loads its tools, but `skill_reference` returns the core guide. `adapters.list` still shows the skill as available.
- A function without `doc` works on the active document. In a `batch` on another document, `batch.py` has no `document` parameter to check for that step, so the change falls outside the batch's transaction.

## See also

[Flows](flows.md) · ADR: [0001](../../adr/0001-agent-api-v1.md) · [Workbench tools](../workbench-tools/README.md)
