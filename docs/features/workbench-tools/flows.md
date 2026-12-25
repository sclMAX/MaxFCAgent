---
title: Workbench tools — flows
owner: sclMAX
sources:
  - freecad/maxfcagent/tools/fem_run.py
  - freecad/maxfcagent/tools/fem_solver.py
  - freecad/maxfcagent/tools/safe_write.py
  - freecad/maxfcagent/tools/model_io.py
  - freecad/maxfcagent/path_policy.py
verified: 6479ff1
status: current
---

# Flows

## FEM solver run

A solver can take longer than a call should, so `fem.solve` starts it and returns at once. The agent then asks with `fem.status`.

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent
    participant R as fem_run
    participant S as fem_solver.prepare
    participant D as Document
    participant P as Solver process
    A->>R: fem.solve
    R->>S: check programs and model, write the input
    S->>D: set the solver's WorkingDirectory
    S-->>R: commands to run, in order
    R->>P: start the first command, output to solver.log
    R-->>A: run id, state running
    loop until the state is not running
        A->>R: fem.status with the run id
        R->>P: poll
        alt still running
            R-->>A: running, last lines of the log
        else exit 0, more commands
            R->>P: start the next command
            R-->>A: running
        else exit 0, last command
            R->>D: load the results in one transaction
            R-->>A: done, names of the results
        else other exit code
            R-->>A: failed, exit code and log
        end
    end
```

- **Before anything changes**, `prepare` refuses a missing program, a solver outside an analysis, a mesh with no elements and an incomplete model.
- **One run per solver.** A second `fem.solve` is refused while a run is active; different solvers can run at the same time.
- **Not in a batch.** `fem.solve`, `fem.status` and `fem.write_input` refuse to run inside an open transaction, because a rollback cannot stop a started solver.
- **A failed start** aborts the transaction, kills the process and removes the new directory.
- **Results load once.** Later `fem.status` calls return the stored names. Exit code 0 without a readable result is a failed load, checked for Elmer and Mystran in `_load_elmer` and `_load_mystran`.
- **Undo.** If the user undid `fem.solve`, the load sets the solver's `WorkingDirectory` back to the run's.

The states and the clean-up are in [states](states.md).

## File export

The example is `model.export`. Every export that calls `write_atomic` follows the same steps.

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent
    participant T as model_io.export
    participant W as safe_write
    participant P as path_policy
    participant X as FreeCAD exporter
    participant F as Target folder
    A->>T: model.export with objects and path
    T->>W: check_target
    W->>P: check(path, write=True)
    opt with the window, folder not allowed yet
        P-->>P: ask the user
    end
    alt path refused, or the user says no
        W-->>A: invalid_params, nothing written
    end
    T->>W: write_atomic
    W->>F: open it, following no symbolic link
    W->>F: create a hidden temporary file
    W->>X: write(temp) in a private temporary folder
    X-->>W: exported file
    W->>F: copy the data, set the mode, fsync
    W->>F: put it in place
    W-->>T: size in bytes
    T-->>A: path, format and bytes
```

1. `check_target` wants an absolute path with an allowed extension, inside a writable folder, in a directory that exists, and not a symbolic link. An existing file needs `overwrite: true`. The folder rules are in [security](../../security.md).
2. `open_folder` opens the directory one component at a time from its allowed folder, so a folder swapped for a link after the check makes the write fail. It checks the read-only mark again, and that the folder is one the user allowed.
3. The exporter never writes at the target path. It fills a file in a new folder under the system's temporary folder.
4. With `overwrite`, `os.replace` puts the file in place and it keeps the old file's mode. Without it, `Folder.place_new` never replaces a file, even one created during the export.

**On failure** the temporary files are removed and the target stays as it was. This covers an exporter error, an export with no data, and a full disk. A failure while staging names the temporary folder.

**Not covered by `write_atomic`:**

- `cam.post` can write several files, so `cam_post.py` places them itself through `open_folder` (`_write_all`). `cam.export_template` uses the same function.
- `material.py` places material cards through `open_folder`, after asking the user itself (`_approve`).
- `document.save` lets FreeCAD write the `.FCStd` at its path, after `check_target` (module docstring of `safe_write.py`).
- Where Python cannot open files relative to a folder (Windows), files are placed by path (`safe_write._AT`), so step 2 checks the read-only mark but not links.
