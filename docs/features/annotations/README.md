---
title: Feature — annotations (notes in the document)
owner: sclMAX
sources:
  - freecad/maxfcagent/annotations.py
  - freecad/maxfcagent/tools/annotations.py
  - freecad/maxfcagent/commands.py
verified: 6479ff1
status: current
---

# Annotations

Short notes that the user and the agent leave in a FreeCAD document, on an object, on some of its faces, edges or vertices, or loose. They are saved in the `.FCStd` file.

How to use them: [notes user guide](../../notes.md). This page describes the code.

Main uses:

- the user adds a note on the selection with the **Add note** command;
- the agent lists the notes, adds its own, and resolves or deletes them with the `annotation.*` tools.

## Components (C4 level 3)

```mermaid
flowchart LR
    user(["User"])
    agent(["Agent"])
    cmd["Add note command<br/><i>commands.py</i>"]
    tools["annotation.* tools<br/><i>tools/annotations.py</i>"]
    core["make_note, is_note, restore<br/><i>annotations.py</i>"]
    doc[/"FreeCAD document<br/><i>App::FeaturePython</i>"/]
    user -->|"menu or chat button"| cmd
    agent -->|"tool registry"| tools
    cmd -->|"author user"| core
    tools -->|"author agent"| core
    core --> doc
```

| Component | Responsibility | Code |
|---|---|---|
| `make_note` | The only way a note is made; checks everything before it changes the document | `freecad/maxfcagent/annotations.py` |
| `is_note` | Tells a note from an object that only looks like one | `freecad/maxfcagent/annotations.py` |
| `restore` | Gives a note its marker and proxies back | `freecad/maxfcagent/annotations.py` |
| `Note`, `ViewProviderNote` | Proxies of the object and of its tree icon; they store no state | `freecad/maxfcagent/annotations.py` |
| `annotation.list`, `.create`, `.resolve`, `.delete` | The agent's tools; the last three change the document, one undo step each | `freecad/maxfcagent/tools/annotations.py` |
| `add_note`, `AddNote` | The user's command: anchor from the selection, one undo step | `freecad/maxfcagent/commands.py` |

The chat's **Add note** button runs the same command (`chat/dock.py`).

## Rules in the code

- **Module path and class names are part of the file format.** `.FCStd` files name `freecad.maxfcagent.annotations`, `Note` and `ViewProviderNote`. Renaming or moving them breaks existing files.
- **The author is set by the route**, not by a parameter: `user` from the command, `agent` from `annotation.create`.
- **`commands.py` imports `annotations` at GUI start**, so that FreeCAD can restore the proxies of a file opened later.
- **The author and text are not proof of anything.** Anybody who edits the file can write them; see the [user guide](../../notes.md) for how the agent treats them.

## Depends on / used by

- Uses: [tool registry](../tool-registry/README.md) (transaction and undo for the tools), `refs.py`, and `tools/describe.py` for global positions.
- Used by: the [chat](../chat/README.md), and the agent guidance in `freecad/maxfcagent/skills/partdesign.md`.
- Tests: `tests/freecad/test_annotations.py`, `tests/host/test_annotation_commands.py`.
- Record: S6 of [phase4-context.md](../../../odd/tasks/phase4-context.md).

## See also

[Data](data.md) · [States](states.md) · [User guide](../../notes.md)
