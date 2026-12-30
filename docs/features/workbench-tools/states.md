---
title: Workbench tools — states
owner: sclMAX
sources:
  - freecad/maxfcagent/tools/fem_run.py
  - freecad/maxfcagent/tools/fem_solver.py
  - freecad/maxfcagent/headless_serve.py
verified: 6479ff1
status: current
---

# States

Only the FEM solver run has a lifecycle that outlives a call. The sequence of calls is in [flows](flows.md#fem-solver-run).

## FEM run

A run is a `_Run` object in the `_RUNS` dictionary of `fem_run.py`. It exists only in memory: after FreeCAD restarts, its id is unknown.

No thread watches the solver. A run moves only when somebody calls `fem.solve`, `fem.status` or `fem.cancel`; each of them calls `_advance_all`.

```mermaid
stateDiagram-v2
    [*] --> running: fem.solve
    running --> running: exit 0, next command
    running --> finished: last command, exit 0
    running --> failed: exit not 0, or cannot start
    running --> cancelled: fem.cancel, or FreeCAD exits
    running --> orphaned: its objects are gone
    finished --> done: fem.status loads the results
    finished --> failed: the load fails
    finished --> orphaned: its objects are gone
    done --> [*]: forgotten
    failed --> [*]: forgotten
    cancelled --> [*]: forgotten
    orphaned --> [*]: forgotten
```

| From | To | Trigger | Code |
|---|---|---|---|
| — | running | `fem.solve` started the first command and its transaction committed | `solve` |
| running | running | A command exited with 0 and another follows (Elmer, Z88) | `_Run.advance` |
| running | finished | The last command exited with 0 | `_Run.advance` |
| running | failed | A command exited with another code, or the next one could not start | `_Run.advance` |
| running | cancelled | `fem.cancel`; or FreeCAD exits normally | `cancel`, `_kill_all` |
| running, finished | orphaned | The document was closed, the solver or analysis was deleted, or the solver left the analysis | `_Run.gone`, `_Run.advance` |
| finished | done | `fem.status` loaded the results, as one undo step | `status`, `_load` |
| finished | failed | Loading raised an error; the transaction is aborted | `status` |

`finished` is internal. `_Run.report` shows it as `running`, because the results are not in the document yet. Only error messages name it: `fem.cancel` and a second `fem.solve` say that the run finished and that `fem.status` reads it.

## When a run is forgotten

A forgotten run leaves `_RUNS` and its working directory is removed.

| Case | When |
|---|---|
| Its solver gets a new input | After the next `fem.solve` or `fem.write_input` of that solver commits (`release`); an active run is kept |
| Its objects are gone | After the next `fem.status` reports it once, or `_DETACHED_GRACE` (300 s) later at the next run call |

A run that was already done, failed or cancelled keeps that state when its objects go away. It is then forgotten in the same way as an orphaned one.

A directory is removed only if this FreeCAD process made it (`fem_solver._MADE`) and no active run uses it.

## Findings

- **No time limit.** A solver runs until it ends or `fem.cancel` stops it. Nothing in `fem_run.py` stops a solver that hangs.
- **Directories left behind.** `_kill_all` stops the solvers at exit but does not remove working directories, so the last run of each solver stays in the system's temporary folder.
- **A killed FreeCAD leaves its solvers running.** The exit handler does not run then (module docstring of `fem_run.py`).
- **Child processes on Windows.** Killing the whole process group needs `os.killpg`. Where Python does not have it, `_kill_group` kills only the solver process.

## Open questions

- Should a run have a time limit? TBD (owner: sclMAX)
- Should finished working directories be removed when FreeCAD exits? TBD (owner: sclMAX)
