---
title: Feature — tool registry
owner: sclMAX
sources:
  - freecad/maxfcagent/registry.py
  - freecad/maxfcagent/schema.py
  - freecad/maxfcagent/executor.py
  - freecad/maxfcagent/errors.py
  - freecad/maxfcagent/context.py
  - freecad/maxfcagent/refs.py
  - freecad/maxfcagent/fmt.py
  - freecad/maxfcagent/skill_index.py
  - freecad/maxfcagent/path_policy.py
  - freecad/maxfcagent/approval.py
  - freecad/maxfcagent/tools/__init__.py
  - freecad/maxfcagent/tools/batch.py
  - freecad/maxfcagent/tools/document.py
  - freecad/maxfcagent/tools/limits.py
  - freecad/maxfcagent/tools/safe_write.py
verified: 6479ff1
status: current
---

# Tool registry

The registry is the one list of typed operations an agent can run in FreeCAD. It finds tools by words, checks their params against a schema, runs them, and verifies the document afterwards. It knows nothing about agents or transports (`registry.py`): the [bridge](../bridge-mcp/README.md) and the [API agent](../api-agent/README.md) call it.

Main uses:

- **Find:** an agent describes what it wants and gets matching tools with their schemas (`Registry.find`).
- **Call:** an agent runs one tool. A mutating tool is one transaction and one undo step (`Registry.call`).
- **Batch:** an agent runs several tools as one undo step (the `batch` tool).
- **Extend:** core modules and workbench adapters add tools (`Registry.register`).

The tools themselves are in the [tool catalog](../../api/tools.md).

## Components

```mermaid
flowchart TB
    callers["Bridge or API agent"]
    subgraph reg["Registry package, inside FreeCAD"]
        build["tools.build_registry"]
        registry["Registry"]
        schema["schema.validate"]
        executor["executor.run_transaction"]
        batch["batch tool"]
        tools["Tool functions"]
        context["context observer"]
        helpers["refs, fmt, limits"]
        files["path_policy, safe_write"]
    end
    doc["FreeCAD document"]
    build --> registry
    callers --> registry
    registry --> schema
    registry -->|"mutating"| executor
    registry -->|"not mutating"| tools
    registry --> batch
    batch --> executor
    executor --> tools
    executor --> context
    tools --> helpers
    tools --> files
    tools --> doc
    doc -->|"change events"| context
```

| Component | Responsibility | Code |
|---|---|---|
| `build_registry` | Installs the document observer, registers every core module, then the adapters, `describe` and `skill_reference` | `freecad/maxfcagent/tools/__init__.py` |
| `Registry` | Registers, finds, validates and calls tools | `freecad/maxfcagent/registry.py` |
| `validate` | Checks params against a subset of JSON schema, standard library only | `freecad/maxfcagent/schema.py` |
| `run_mutating`, `run_transaction`, `verify` | Transaction, recompute, rollback and verification | `freecad/maxfcagent/executor.py` |
| `ToolError`, `closest` | Structured errors and suggestions of similar names | `freecad/maxfcagent/errors.py` |
| `registry_call`, `report`, `current_call` | Tell the registry's changes from the user's, count revisions, and keep what lasts for one call | `freecad/maxfcagent/context.py` |
| `find_document`, `find_object`, `subelement` | Resolve names, labels and `Face6`-style references | `freecad/maxfcagent/refs.py` |
| `num`, `vec`, `placement`, `bbox` | Turn FreeCAD values into JSON, in mm and degrees, rounded to 6 decimals | `freecad/maxfcagent/fmt.py` |
| `batch` | Several calls as one transaction | `freecad/maxfcagent/tools/batch.py` |
| `document.*` tools | Create, inspect, save and undo | `freecad/maxfcagent/tools/document.py` |
| `within` and the limit constants | Refuse counts that would freeze FreeCAD | `freecad/maxfcagent/tools/limits.py` |
| `check`, `ask` | The folder rules, and the dialog that asks the user before a tool uses a folder | `freecad/maxfcagent/path_policy.py`, `freecad/maxfcagent/approval.py` |
| `check_target`, `write_atomic`, `open_folder` | Shared rules for writing files | `freecad/maxfcagent/tools/safe_write.py` |
| `index_text`, `summary` | The index of modelling guides told to agents | `freecad/maxfcagent/skill_index.py` |

## How a tool is registered

Each core module has a `register(registry)` function that calls `Registry.register(tool_id, doc, input_schema, func, mutating=False)`. `build_registry` calls them in a fixed order. A repeated id raises `ValueError`.

`func` takes the params dict and returns a dict. A tool is **not** mutating unless it says so. Workbench adapters go through the same method, but their entries are mutating by default: see [workbench adapters](../workbench-adapters/README.md).

Each call of `build_registry` makes a new `Registry`. The document observer is installed once per process, so all registries share revisions and change logs (`context.install`).

## How a tool is found

`Registry.find(query, limit=10)` splits the query into lower-case words and removes a final "s" from words longer than three letters. For each word it takes the best match in a tool: 3 points in the id, 2 in a parameter name (nested ones included), 1 in the documentation.

Tools that match more words come first, then those with more points, then by id. A tool that matches no word is left out. An empty query lists every tool by id, up to `limit`.

## Rules every call follows

1. **Validation first.** `Registry.resolve` rejects an unknown id or bad params before the tool runs.
2. **One undo step.** A mutating tool runs in one transaction, followed by a recompute. If either raises, the transaction is aborted.
3. **Invalid is not an exception.** If the recompute ends with invalid objects, the change stays and the result says `"recompute": "failed"`. The caller must read `verification`.
4. **Structured errors.** Any `Exception` that is not a `ToolError` becomes `execution_error` with the tool id and the exception type (`registry.failure`).

`batch`, `fem.solve`, `fem.write_input`, `fem.status`, `bim.profile` and `bim.ifc_properties` are registered as not mutating and open their own transaction through the executor when they change something.

## How tools use files and limits

- **Paths.** Before a tool opens a file at a path the agent gave, it calls `path_policy.check(path, write=...)`. It applies the allowed folders and read-only marks and then, with the FreeCAD window, asks the user unless they already allowed the folder. A path that FreeCAD may write later, such as a file property, goes through `check_later_write`. See [Security](../../security.md#folders-the-tools-may-use).
- **Writes.** Exporters call `check_target` first: absolute path, right extension, allowed folder, no symbolic link, and no existing file without `overwrite`. Then `write_atomic` writes the whole file in a private temporary folder, copies it to a hidden file beside the target, and puts it in place. A failure leaves the target as it was.
- **`document.save` is different.** FreeCAD writes the `.FCStd` file itself, so only the checks before the write apply.
- **Limits.** A limit on one number is the `maximum` in the schema. A limit on a product or ratio is checked by `limits.within`, which raises `invalid_params` with the limit and what to change. What stays unbounded is in [Security, known limits](../../security.md#known-limits).

## Depends on / used by

- **Uses:** FreeCAD's document, transaction and observer API; the [workbench adapters](../workbench-adapters/README.md).
- **Used by:** the [bridge and MCP](../bridge-mcp/README.md); the [API agent](../api-agent/README.md), which builds its own registry in the same process; and undo per chat turn in the [chat](../chat/README.md), which reads revisions and user edits from `context`.
- **Tools:** the [workbench tools](../workbench-tools/README.md) and the [annotations](../annotations/README.md).

## Findings

- > Inferred: `bim.profile` (with `preset`) and `bim.ifc_properties` (with changes) can break the single undo step of a `batch`. They call `executor.run_mutating` inside the batch's open transaction, `_NOT_IN_BATCH` does not list them, and they do not check for an open transaction as `fem.solve` does (`_no_open_transaction` in `fem_run.py`). No test covers it and it was not reproduced.
- > Inferred: a mutating adapter tool that takes no `doc` works on the active document. As a step of a `batch` on another document it is not checked, because `_prepare` only compares documents when the schema has a `document` property.
- The log of user changes is kept per document, not per client. When two clients drive one FreeCAD, the first result that reports the changes clears them for both (`context.report`).

## Open questions

- Should `batch` refuse or support the tools that open their own transaction? TBD (owner: sclMAX)

## See also

[Data](data.md) · [Flows](flows.md) · [Tool catalog](../../api/tools.md) · ADR: [0001, AGENT_API v1](../../adr/0001-agent-api-v1.md)

There is no `states.md`: a tool has no lifecycle, and the only state is a transaction that lives within one call, shown in [Flows](flows.md).
