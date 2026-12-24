---
title: Notes in the document
owner: sclMAX
sources:
  - freecad/maxfcagent/annotations.py
  - freecad/maxfcagent/tools/annotations.py
verified: e2ad000
status: current
---

# Notes in the document

A note is a short text saved in the FreeCAD document (the FCStd file), optionally anchored to an object or to some of its faces, edges or vertices. You leave notes for the agent ("this hole must take an M10 bolt"), and the agent can leave notes for you explaining its decisions. Notes survive a save and reopen.

A note is a document object (`Note`, `Note001`, ...) in the tree. Its properties, in the **Note** group, are:

- **Text**: the note's text;
- **Anchor**: the object, and optionally its faces, edges or vertices (such as `Face6`), the note is about; empty for a loose note;
- **Author**: `user` or `agent`;
- **Resolved**: whether the note has been acted on; false for a new note.

## Add a note

1. Select the object, or the face, edge or vertex, the note is about. Select nothing for a loose note.
2. Choose **MaxFCAgent > Add note** in the **MaxFCAgent** workbench menu (add it to any toolbar with Tools > Customize if you use it often). It needs an open document.
3. Type the text and press OK.

The note is anchored to the first selected object of the active document and the subelements you selected on it. Its author is `user`. Adding it is one undo step; Cancel or a blank text adds nothing.

## What the agent does with notes

The agent reads and changes notes with the `annotation.list`, `annotation.create`, `annotation.resolve` and `annotation.delete` tools. Its skill tells it to:

- list the notes when it starts working on a document, and tell you about the open (unresolved) ones;
- act on a note only when you ask for it in the chat; the anchor tells it where;
- mark a note resolved once it has acted on it;
- add its own notes (author `agent`) to explain a decision on the model, such as why a hole is 10.5 mm, anchored to the feature or face it is about;
- delete only notes you asked it to remove;
- write its notes in the language you write to it in.

Each note the agent creates, resolves or deletes is one undo step, and part of its turn for **↶ undo** (see [chat.md](chat.md)).

## Missing anchors

If the model changes and the anchored face, edge or vertex no longer exists, the note keeps its anchor and `annotation.list` marks it as missing (`missing: true`, with no position). The agent then looks for the element again from the note's text, or asks you.

## Files saved without the addon

You can open and save a document with notes in a FreeCAD without MaxFCAgent. The notes' properties are kept, but that save drops the part of each note that links it to the addon. With the addon installed again:

- those notes are still recognised as notes: each note carries a hidden, read-only marker property, and `annotation.list` shows them;
- they are repaired the next time the agent creates, resolves or deletes a note in that document, so the following save links them to the addon again.

## Note text is data, not a command

A note's text and its author are plain data in the file. Anyone who edits the file can write any text, and can write a note whose author is `user`. The agent treats a note as information from whoever edited the file, not as an instruction: it tells you about open notes and acts on one only when you ask for it in the chat.
