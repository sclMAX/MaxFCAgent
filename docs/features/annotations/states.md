---
title: Annotations — states
owner: sclMAX
sources:
  - freecad/maxfcagent/annotations.py
  - freecad/maxfcagent/tools/annotations.py
  - freecad/maxfcagent/commands.py
verified: 578f314
status: current
---

# States

A note has two independent states: whether it was acted on, which is stored, and whether its anchor still exists, which is worked out on each read.

## Open and resolved

```mermaid
stateDiagram-v2
    [*] --> open: Add note, or annotation.create
    open --> resolved: annotation.resolve
    resolved --> open: annotation.resolve with resolved false
    open --> [*]: annotation.delete
    resolved --> [*]: annotation.delete
```

| From | To | Trigger | Code |
|---|---|---|---|
| — | open | The user's command, or the agent's tool | `add_note`, `create` |
| open | resolved | `annotation.resolve` (`resolved` defaults to true) | `resolve` |
| resolved | open | `annotation.resolve` with `resolved: false` | `resolve` |
| open, resolved | — | `annotation.delete` | `delete` |

Each change is one undo step. The user can also change `Resolved` in the property editor, or delete the object in the tree.

## Anchor

```mermaid
stateDiagram-v2
    state "loose (no anchor)" as loose
    [*] --> loose: made without an object
    [*] --> anchored: made on an object
    anchored --> missing: an element no longer exists
    missing --> anchored: the element exists again
```

`_position` decides it when `annotation.list` reads the note:

- An anchor to a whole object is never `missing`. If the object has no shape, it only has no position.
- An anchor with elements is `missing` when any one of them is gone, or when the object no longer has a shape.
- The stored anchor does not change, so undoing the model change makes it valid again.

## Findings

- **Renumbered elements are not detected.** `missing` only means that no element has that name in the shape. If the model changes and `Face6` is now another face, `_position` accepts it.
- > Inferred: when the anchor object itself is deleted, FreeCAD empties the link and the note reads as loose, not as missing. `note_info` has no case for it, and no test covers it.
