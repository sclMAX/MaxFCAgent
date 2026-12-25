---
title: Feature — tool registry data
owner: sclMAX
sources:
  - freecad/maxfcagent/registry.py
  - freecad/maxfcagent/schema.py
  - freecad/maxfcagent/executor.py
  - freecad/maxfcagent/errors.py
  - freecad/maxfcagent/context.py
  - freecad/maxfcagent/refs.py
  - freecad/maxfcagent/tools/batch.py
  - freecad/maxfcagent/tools/limits.py
  - freecad/maxfcagent/path_policy.py
verified: 6479ff1
status: current
---

# Tool registry data

Everything here lives in memory. The registry stores nothing on disk.

```mermaid
classDiagram
    class Registry {
        register(tool_id, doc, input_schema, func, mutating)
        find(query, limit)
        call(tool_id, params)
        resolve(tool_id, params)
        ids()
    }
    class Tool {
        id
        doc
        input
        func
        mutating
    }
    class Transaction {
        doc
        sketches
        recompute()
    }
    class MutatingResult {
        verification
        revision
        user_changes_since_last_call
    }
    class Verification {
        recompute
        invalid_objects
        sketches
    }
    class ToolError {
        code
        message
        details
    }
    Registry "1" o-- "*" Tool
    Registry ..> ToolError : raises
    Registry ..> MutatingResult : returns
    Transaction ..> Verification : sketches to report
    MutatingResult *-- Verification
```

`MutatingResult` and `Verification` are plain dicts, not classes. The others are classes in `registry.py`, `executor.py` and `errors.py`.

## Tool entry

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Unique name, such as `partdesign.pad` |
| `doc` | string | What the tool does; `find` searches it |
| `input` | object | Schema of the params |
| `func` | function | `func(params) -> dict` |
| `mutating` | boolean | Runs in the executor's transaction; default `false` |

`find` returns only `id`, `doc` and `input` (`Tool.describe`). It does not say whether a tool is mutating.

## Input schema

`schema.py` supports `type` (a name or a list of names), `properties`, `required`, `items`, `enum`, `minimum`, `maximum` and `additionalProperties` (a boolean or a schema). Other keywords are only documentation. A boolean is not accepted as an integer or a number.

All the errors found are reported together, each as `{path, message}`, with paths such as `params.geometry[0].radius`.

## Result

A tool that is not mutating returns whatever its function returns. A mutating one also gets three fields from `executor.run_transaction`:

| Field | Type | Meaning |
|---|---|---|
| `verification.recompute` | `ok` or `failed` | `failed` when any object in the document is invalid or in error |
| `verification.invalid_objects` | list | `{name, label, type, state, status}` of each such object |
| `verification.sketches` | list | State of the sketches this call created or changed |
| `revision` | integer | The document's revision, see below |
| `user_changes_since_last_call` | list | `{name, label, change, properties}` of each object changed outside the registry |

A sketch entry has `name`, `label`, `dof` (degrees of freedom), and the lists `conflicting`, `redundant`, `partially_redundant` and `malformed`. Those lists hold constraint indices that start at 0, although FreeCAD's solver counts from 1 (`executor.sketch_info`).

`verification` looks at the whole document, so it also reports objects that were already invalid before the call.

`batch` returns `{"steps": [...]}` with the plain result of each step, plus the same three fields once for the whole batch.

`document.inspect` adds `revision` and `user_changes_since_last_call`. `document.undo` adds those and `verification`, without a sketch list.

## Error

`ToolError.to_dict()` gives `{code, message, details?}`.

| Code | Raised when | Usual `details` |
|---|---|---|
| `unknown_tool` | The id is not registered | `closest`, `tools` (every id) |
| `invalid_params` | The schema, a tool's own check, a limit or a path rule rejects a value | `errors` from the schema, or `path` with `limit`, `allowed` or `read_only` |
| `bad_reference` | A document, object or sub-element does not exist | `path`, `closest`, `options` or `valid` |
| `gui_required` | The tool needs the FreeCAD window | none |
| `execution_error` | Any other failure | none |

`details` varies between tools: the table lists what the shared code sets. `refs.py` names up to 50 options.

An error in a batch keeps the code of the step that failed. Its message starts with `steps[N] (command):` and its details are `{step, command, details}`, where the inner `details` are the step's own. The message ends with "nothing ran" or "the batch was rolled back".

The bridge adds its own codes: see [bridge and MCP](../bridge-mcp/README.md).

## Context and revisions

`context.py` keeps three maps by document name, filled by one document observer per process.

| Data | Meaning | Reset |
|---|---|---|
| Revision | Goes up by one on every object created, deleted or changed, and on every undo and redo, by anyone | When the document closes |
| Change log | Objects changed outside a registry call, one entry per object | When `report` returns it, or the document closes |
| User edit count | Changes, undos and redos outside a registry call | When the document closes; reading does not clear it |

- **Who made a change.** `Registry.call` runs the tool inside `registry_call()`. FreeCAD runs calls on the main thread, so any change seen during one belongs to the registry. Any other change counts as the user's, even if another script made it.
- **`change`** is `created`, `deleted` or `changed`. `properties` is filled only for `changed`.
- **A revision is not a call counter.** One call can raise it many times. Compare revisions only to learn whether something changed.
- **A failed call does not clear the log.** `report` runs only after a successful commit.

`turns.py` uses the user edit count and the revision for undo per turn: see the [chat](../chat/README.md).
