---
title: Feature — tool registry flows
owner: sclMAX
sources:
  - freecad/maxfcagent/registry.py
  - freecad/maxfcagent/executor.py
  - freecad/maxfcagent/context.py
  - freecad/maxfcagent/tools/batch.py
verified: e2ad000
status: current
---

# Tool registry flows

## A mutating call

```mermaid
sequenceDiagram
    autonumber
    participant C as Caller
    participant R as Registry
    participant E as Executor
    participant T as Tool function
    participant D as FreeCAD document
    C->>R: call(tool_id, params)
    R->>R: resolve: id and schema
    alt unknown id or bad params
        R-->>C: unknown_tool or invalid_params
    else valid
        R->>E: run_mutating
        E->>D: openTransaction
        E->>T: func(params)
        T->>D: change objects
        alt the tool or the recompute raises
            E->>D: abortTransaction
            E-->>R: exception
            R-->>C: ToolError
        else no exception
            E->>D: recompute
            E->>D: commitTransaction
            E->>E: verify and context.report
            E-->>C: result with verification
        end
    end
```

- **Target.** The document is `params.document` (name or label) or the active one. With none open, the call fails with `bad_reference` and tells the agent to call `document.create`.
- **Undo.** If the document has undo off, the executor turns it on, because a rollback needs it.
- **Rollback.** `abortTransaction` returns the document to its state before the call. `tests/freecad/test_executor.py` checks this for an exception, a schema error and a tool's own validation error.
- **What a rollback does not cover.** It restores the document only. Files and processes are each tool's responsibility.
- **A failed recompute.** Objects left invalid do not raise. The transaction is committed, and `verification.recompute` is `failed`. The agent can fix the model or call `document.undo`.
- **Retries and time.** The registry does not retry and has no timeout. Repeating a successful call repeats its effect.

## A batch

```mermaid
sequenceDiagram
    autonumber
    participant C as Caller
    participant B as batch tool
    participant R as Registry
    participant E as Executor
    participant D as FreeCAD document
    C->>B: steps
    loop every step
        B->>R: resolve(command, params)
    end
    alt a step is not valid
        B-->>C: error with the step index, nothing ran
    else all valid
        B->>E: run_transaction
        E->>D: openTransaction
        loop every step
            opt the step before was mutating
                B->>D: recompute
            end
            B->>D: run the step's function
        end
        alt a step or the last recompute raises
            E->>D: abortTransaction
            E-->>C: error, the batch was rolled back
        else no exception
            E->>D: recompute
            E->>D: commitTransaction
            E-->>C: steps and one verification
        end
    end
```

- **Checked first.** Every step's id and schema are checked before any step runs. References to objects are not, because an earlier step may create them.
- **Not allowed inside.** `batch`, `document.create`, `document.save` and `document.undo` (`_NOT_IN_BATCH`). `fem.solve`, `fem.write_input` and `fem.status` refuse on their own when a transaction is open.
- **One document.** A step without `document` gets the batch's document. A step that names another one is refused.
- **Recompute between steps.** It happens only after a mutating step, so later steps can use new geometry.
- **Sketches.** The final verification covers the sketches touched in any step.

A gap with tools that open their own transaction is in the [findings](README.md#findings).
