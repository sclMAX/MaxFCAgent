---
title: Workbench adapters — flows
owner: sclMAX
sources:
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/registry.py
  - freecad/maxfcagent/executor.py
verified: e2ad000
status: current
---

# Flows

## Discovery with a broken adapter

One workbench has a valid adapter and another has a broken one. The broken one is skipped with its reason, and the rest works.

```mermaid
sequenceDiagram
    autonumber
    participant B as build_registry
    participant R as adapters.register
    participant D as discover
    participant G as Valid agent_tools
    participant X as Broken agent_tools
    participant T as Registry
    B->>T: register the core tools
    B->>R: register(registry)
    R->>D: discover()
    D->>G: import and validate
    G-->>D: Adapter
    D->>X: import and validate
    X--xD: import error or AdapterError
    D-->>R: one adapter, one skipped with its reason
    R->>T: register the valid adapter's tools
    R->>T: register adapters.list
    R-->>B: loaded adapters
    B->>T: register describe and skill_reference
```

- `discover` follows the order of `freecad.__path__` and takes the first directory with each name. It skips `maxfcagent`.
- An `AdapterError` gives its message as the reason, with the place of the problem, such as `TOOLS[0].input`. Any other exception gives its type and message.
- One invalid entry skips the whole adapter.
- `register` also skips an adapter when one of its tool ids is already registered.
- The agent reads the result with `adapters.list`: `loaded` and `skipped`.

The full list of checks is in [ADR 0001](../../adr/0001-agent-api-v1.md).

## An adapter tool call

The example is a mutating tool whose function accepts `doc`.

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent
    participant R as Registry.call
    participant E as executor
    participant W as run (_tool_function)
    participant F as Workbench function
    A->>R: tool id and params
    R->>R: validate params against input
    R->>E: run_mutating
    E->>E: open the transaction
    E->>W: run(params)
    W->>W: resolve document into doc
    W->>F: function(**params, doc, warnings)
    alt returns
        F-->>W: dict or value
        W->>W: to_json, add warnings
        W-->>E: result
        E->>E: recompute and commit
        E-->>A: result, verification, revision
    else ValueError
        W-->>E: invalid_params
        E->>E: abort the transaction
        E-->>A: invalid_params
    else any other exception
        E->>E: abort the transaction
        R-->>A: execution_error
    end
```

- Params that do not match the schema fail before the transaction opens.
- `warnings` is passed only to a function that accepts it.
- A result with a value that has no JSON form is an `execution_error`, and the change is rolled back.
- A tool with `mutating: false` skips the executor: no transaction, no recompute and no `verification`.
- There are no retries and no time limit: the function runs in FreeCAD's thread until it returns.
