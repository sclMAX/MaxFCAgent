# Phase 4: annotations, PDFs and markups

This phase is built on branch `feat/phase4-context`, which starts from `main` at `285c5ef`. It gives the in-FreeCAD chat visual and document context:
- screenshots of the 3D view;
- freehand markups on a screenshot;
- PDF and image attachments;
- persistent annotations in the document that the agent can read and create.

## Specs

S1. **Scope and exit criterion.**
- Phase 4 as agreed in the roadmap: "4 annotations/PDF/markups". The user started it with "vamos con la fase 4" and selected all four parts (S3-S6).
- Exit (proposed by the parent, L2): on the installed FreeCAD 26.3 GUI, through the chat with Claude (`claude-agent-acp`):
  - (a) the user captures the view, marks a spot on a part and asks for a change there, and the agent makes it at the marked place;
  - (b) the user attaches a PDF drawing of a simple part, and the agent builds it to the drawing's dimensions;
  - (c) the user adds a note to a face, the agent lists it and acts on it, and the agent adds a note of its own;
  - (d) the notes survive a save and reopen.
- The user accepts the results visually.

S2. **Constraints carried over:**
- stdlib only, plus FreeCAD's PySide;
- FreeCAD 26.3+;
- LGPL-3.0-only;
- nothing touches FreeCAD off the Qt main thread;
- FreeCAD is launched only through `tools/freecadcmd-locked` or `tools/freecad-dev.py`;
- every rule is test-first, with RED evidence;
- ACP v1 only.

S3. **Screenshot in the message.** The user chose "Captura de la vista en el mensaje": "Un botón en el chat adjunta una captura de la vista 3D actual como imagen, para que el agente vea lo mismo que vos."
- The capture is the current view as the user sees it: no refit and no camera change.
- It is sent as an ACP v1 `image` block (`image/png`).

S4. **Freehand markups.** The user chose "Marcas a mano alzada": "Dibujás flechas, círculos o garabatos sobre esa captura (\"agrandá esto\", \"agujero acá\") y se manda marcada." For where to draw, they chose "Sobre una captura, en una ventanita (Recomendado)": "Se congela la vista en una imagen y dibujás encima en un editor simple; más robusto y fácil de probar."
- The editor opens on a fresh capture.
- It offers freehand strokes, undo of the last stroke, clear, attach and cancel.
- The marked image is attached as in S3.

S5. **PDF and image attachments.** The user chose "Adjuntar PDFs e imágenes": "Adjuntás un plano, croquis o especificación (PDF, PNG, JPG) para que el agente construya a partir de él."
- PNG and JPEG are sent as `image` blocks. PDF is sent as an embedded `resource` block with a base64 `blob` and `mimeType` `application/pdf`.
- **Attachment rules (S3-S5):**
  - pending attachments are listed in the dock and can be removed before sending;
  - they go with the next prompt and are then cleared;
  - an attachment whose block type the agent did not advertise in `promptCapabilities` (`image`, `embeddedContext`) is refused with a clear message instead of being sent.

S6. **Annotations in the document.** The user chose "Anotaciones en el documento": "Notas ancladas a objetos o caras que se guardan en el FCStd; el agente las puede leer y crear con herramientas."
- **Storage:** a note is a document object holding its text, an optional anchor (an object, or an object plus subelements such as `Face6`), its author (`user` or `agent`) and a resolved flag. It is saved in the FCStd and survives a reopen.
- **Agent tools:** to list, create and resolve or delete notes. A tool that creates or changes notes is one undo step.
- **User side:** a GUI command creates a note on the current selection.
- **Agent guidance:** the skill tells the agent to read the notes when it starts working on a document.

S7. **Docs.** `docs/chat.md` covers attachments and markups. A notes section and the skill cover annotations. The README status mentions Phase 4.

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T1 | S3, S5 (with the attachment rules) | Writer, in parallel with T3 | `freecad/maxfcagent/chat/**`, `freecad/maxfcagent/tools/gui.py`, `tests/host/test_chat_*.py`, `tests/host/chat_test_support.py`, `tests/freecad/test_gui_capture.py` | |
| T3 | S6 | Writer, in parallel with T1. Risk item 1: a new object type persisted in FCStd files | `freecad/maxfcagent/annotations.py`, `freecad/maxfcagent/tools/annotations.py`, `freecad/maxfcagent/tools/__init__.py`, `freecad/maxfcagent/commands.py`, `freecad/maxfcagent/init_gui.py`, `freecad/maxfcagent/skills/**`, `tests/freecad/test_annotations.py`, `tests/host/test_annotation_commands.py` | |
| T2 | S4 | Writer, after T1 (it uses T1's attachments and capture) | `freecad/maxfcagent/chat/**`, `tests/host/test_chat_*.py`, `tests/host/test_markup*.py` | |
| T4 | S7 | Parent | `README.md`, `docs/**` | |
| T5 | S1 | Parent and user, on the GUI | this file | |

## Log

L1: The user's request, verbatim: "vamos con la fase 4". Asked what goes in, they selected "Captura de la vista en el mensaje", "Marcas a mano alzada", "Adjuntar PDFs e imágenes" and "Anotaciones en el documento". For markups they chose "Sobre una captura, en una ventanita (Recomendado)". The S3-S6 quotes are those options' descriptions.

L2: Research and map from 2026-12-14.
- **ACP v1 content blocks:** a prompt may carry `image` blocks (`{type, mimeType, data}`, gated by `promptCapabilities.image`) and embedded `resource` blocks (`{type: "resource", resource: {uri, mimeType, blob}}`, gated by `embeddedContext`). `claude-agent-acp` advertises both. Its issue #935, "Deliver PDF blob resources as Anthropic document blocks", was closed as completed on 2026-11-06.
- **Repo map:**
  - `view.screenshot` (`tools/gui.py`) always calls `fitAll()`, so the chat needs a current-view, no-fit capture.
  - `AcpClient.prompt(text, extra_blocks)` already sends any blocks.
  - The controller does not store the agent's `promptCapabilities`.
  - No FeaturePython object exists in the repo yet.
  - New registry tools reach the agent through `call_command`, so the MCP server needs no change.
  - Core skills are every `skills/*.md`.
- The S1 exit criterion is the parent's proposal.
