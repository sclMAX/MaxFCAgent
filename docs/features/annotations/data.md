---
title: Annotations — data model
owner: sclMAX
sources:
  - freecad/maxfcagent/annotations.py
  - freecad/maxfcagent/tools/annotations.py
verified: e2ad000
status: current
---

# Data model

A note is one `App::FeaturePython` object in the document, named `Note`, `Note001` and so on.

```mermaid
erDiagram
    DOCUMENT ||--o{ NOTE : contains
    OBJECT |o--o{ NOTE : "anchors"
    DOCUMENT ||--o{ OBJECT : contains
    NOTE {
        string Text
        link Anchor "object and sub-elements"
        enum Author "user or agent"
        bool Resolved
        string MaxFCAgentNote "hidden marker"
    }
```

## Data dictionary

| Property | FreeCAD type | Meaning | Valid values | Written by |
|---|---|---|---|---|
| `Text` | `App::PropertyString` | The note's text | Not blank | `make_note` |
| `Anchor` | `App::PropertyLinkSubGlobal` | The object, and optionally its elements, the note is about | Empty, or an object of the same document with names such as `Face6` | `make_note` |
| `Author` | `App::PropertyEnumeration` | Who wrote the note | `user`, `agent` | `make_note` |
| `Resolved` | `App::PropertyBool` | Whether the note was acted on, see [states](states.md) | `false` when new | `make_note`, `annotation.resolve` |
| `MaxFCAgentNote` | `App::PropertyString` | Marks the object as a note without needing the proxy | Empty; hidden and read-only | `make_note`, `restore` |

`make_note` checks these values when it makes the note. The visible properties can then be edited in FreeCAD's property editor, where those checks do not run.

## What `annotation.list` returns

For each note: `name`, `label`, `text`, `author`, `resolved` and `anchor`. `anchor` is `null`, or `object`, `label` and `subs` plus one of these:

| Field | Meaning | Units |
|---|---|---|
| `position` | Global point of the first element (a vertex's point, else its centre of mass), or the centre of the object's bounding box. Left out when unknown | mm |
| `missing: true` | One of the elements no longer exists, so there is no position | — |

Neither is stored: `note_info` works them out on each call.

## How a note is recognised

`is_note` accepts an object with the `Note` proxy, or one that has no proxy, is an `App::FeaturePython` and has the marker. An object with the same properties but neither of those is not a note, and the tools never touch it.

The marker exists because a FreeCAD without the addon drops the proxy when it saves the file. The next `annotation.create`, `.resolve` or `.delete` restores every note of the document in the same undo step (`_restore_notes`). `annotation.list` changes nothing.

## Retention

A note lives in the `.FCStd` file until somebody deletes it. Resolving a note does not remove it.
