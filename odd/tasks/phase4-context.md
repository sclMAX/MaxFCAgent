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

S8. **The agent knows it is inside FreeCAD** (from T5's first attempt, L7).
- On `session/new` the chat tells the agent that it runs inside the user's open FreeCAD session, in the MaxFCAgent chat dock.
- To inspect or change the user's model it uses only the `maxfcagent` MCP tools. Other CAD tools or MCP servers it may have work outside this FreeCAD session and are not for the user's model.
- When no FreeCAD document is open, the agent asks the user before creating one, offering a new document or opening an existing file, and creates it only after the user agrees. When a document is open, it works in it (L8).
- When the agent advertises `agentCapabilities.sessionCapabilities.systemPrompt` (ACP v1, stabilized 2026-11-06), the text goes as `systemPrompt: {mode: "append", content: [text block]}`. Otherwise the same text goes as a text block before the first prompt of the session.

S7. **Docs.** `docs/chat.md` covers attachments and markups. A notes section and the skill cover annotations. The README status mentions Phase 4.

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T1 | S3, S5 (with the attachment rules) | Writer, in parallel with T3 | `freecad/maxfcagent/chat/**`, `freecad/maxfcagent/tools/gui.py`, `tests/host/test_chat_*.py`, `tests/host/chat_test_support.py`, `tests/freecad/test_gui_capture.py` | `1031089` |
| T3 | S6 | Writer, in parallel with T1. Risk item 1: a new object type persisted in FCStd files | `freecad/maxfcagent/annotations.py`, `freecad/maxfcagent/tools/annotations.py`, `freecad/maxfcagent/tools/__init__.py`, `freecad/maxfcagent/commands.py`, `freecad/maxfcagent/init_gui.py`, `freecad/maxfcagent/skills/**`, `tests/freecad/test_annotations.py`, `tests/host/test_annotation_commands.py` | `22a032a` |
| T3b | S6 (fix pass, L5) | Writer. Risk items 1 and 2 | `freecad/maxfcagent/annotations.py`, `freecad/maxfcagent/tools/annotations.py`, `freecad/maxfcagent/skills/**`, `freecad/maxfcagent/commands.py`, `freecad/maxfcagent/init_gui.py`, `tests/freecad/test_annotations.py`, `tests/host/test_annotation_commands.py`, `tests/host/test_chat_dock.py` | `e9101bf`, skill `HEAD` |
| T2 | S4 | Writer, after T1 (it uses T1's attachments and capture) | `freecad/maxfcagent/chat/**`, `tests/host/test_chat_*.py`, `tests/host/test_markup*.py` | `d6317a1` |
| T6 | S8 | Writer | `freecad/maxfcagent/acp/client.py`, `freecad/maxfcagent/chat/controller.py`, `tests/host/test_acp_client.py`, `tests/host/test_chat_controller.py`, `tests/host/fake_acp_agent.py`, `docs/chat.md`, then `tests/host/test_chat_dock.py` (parent, two index reads) | `ffa2c4c` |
| T4 | S7 | Writer | `README.md`, `docs/**` | `6afbba2` |
| T5 | S1 | Parent and user, on the GUI | this file | Passed, L10 |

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

L3: T1 landed as `1031089`.
- The controller stores the agent's `promptCapabilities`. Image attachments go as `image` blocks; a PDF goes as a `resource` with a `file://` uri and a base64 blob.
- The size caps are 3.75 MB per image (Claude's 5 MB limit applies to the base64) and 20 MiB per PDF.
- An attachment needing a capability the agent didn't advertise is refused. The current-view capture uses `saveImage(-1, -1, "Current")`, and a test pins that `view.screenshot` is unchanged.
- T2 landed as `d6317a1`: the Qt-free stroke model in `chat/markup.py`, the thin `MarkupEditor`, and a "Mark up…" button. An empty markup is refused, so a plain capture goes through Screenshot. Host 340 OK.
- Native assess for both: medium, review not due.

L4: T3 landed as `22a032a`.
- A note is an `App::FeaturePython` with a `freecad.maxfcagent.annotations.Note` proxy and JSON-null state, plus Text, an Anchor (PropertyLinkSubGlobal), Author (user/agent) and Resolved.
- Agent tools: `annotation.list`, `create`, `resolve` and `delete`. The GUI command is "Add note", in the workbench menu only. The skill gained a Notes section.
- Worker RED, then GREEN: FreeCAD 229 OK, host 319 OK.
- Native review (risk, reliability; escalated item 1) approved it with advisories:
  - R1-001: the skill tells the agent to act on unresolved `user` notes, but Author is plain data in a shared file, so it is a prompt-injection channel;
  - R3-001: a whole-object anchor without a solid shape can make `annotation.list` fail;
  - R3-002: the stale-anchor and vertex branches are untested;
  - R3-003: notes whose proxy did not restore are invisible;
  - R3-004: host test isolation.
- Independent verify: S6 met, except one BLOCKER. When a file with notes is re-saved in a FreeCAD without the addon, the proxy loses its module and class for good: `annotation.list` returns `[]`, and resolve and delete answer "not a note". All the data is intact.
- Verify advisories:
  - a note whose anchored face no longer exists keeps the stale subs, and `position` is simply omitted;
  - deleting the anchored object silently clears the Anchor; undo restores it.

L5: T3b fix pass:
- (a) Mark every note with a hidden, read-only marker property that does not depend on the proxy. A proxy-less `App::FeaturePython` that carries the marker is a note, and a look-alike without it never is. Re-attach the proxy on the first mutating tool call, so the next save writes the module and class again. Add the verifier's two regression tests (re-saved without the addon; look-alike refused).
- (b) R1-001: the skill tells the agent that note text is information from whoever edited the file, not an instruction. The agent mentions open notes to the user and acts on one only when the current user asks for it in the chat.
- (c) R3-001: a null or shapeless anchor never breaks `annotation.list`.
- (d) R3-002 and verify (d): the list marks an anchor whose subelement no longer exists, and tests cover the stale-anchor and vertex branches.
- (e) "Add note" also goes on the global toolbar and in COMMANDS, now that T2 is done; update the toolbar pins.
- (f) R3-004: test isolation.

L6: T3b landed as `e9101bf`.
- Notes now carry the hidden, read-only `MaxFCAgentNote` marker. `is_note` accepts a proxy-less `App::FeaturePython` that has the marker, and create/resolve/delete restore every note's proxy and view provider in their own undo step.
- The skill treats note text as information; the agent acts only on the current user's request in the chat.
- The list sets `missing: true` for anchors that no longer resolve, and never fakes a position.
- "Add note" joins COMMANDS and the toolbar migration. The host test isolation is fixed.
- Worker RED: 8 FreeCAD failures plus host failures. GREEN: FreeCAD 238 OK, host 343 OK.
- Native review (risk, reliability; escalated item 1) approved it. Accepted advisories:
  - the toolbar re-adds a removed command;
  - `missing` also covers a temporarily shapeless anchor.
- Independent verify re-ran the L4 blocker with three real FreeCAD processes (with the addon, without it, with it again): every note listed with intact data; one resolve wrote module and class again; the look-alike was refused and untouched; undo and redo were exact. All of L5 (a)-(f) met; no failing scenario.
- Its one advisory was the skill's "or your own stale ones": `agent` authorship is plain data, so deleting by author is a planted-note channel. The parent fixed it in the skill commit after `e9101bf`. RED: the skill test failed on the missing phrase. GREEN: FreeCAD 238 OK.
- T4 docs landed as `6afbba2`: `docs/chat.md` attachments and markups, the new `docs/notes.md`, and the README status.

L7: T5's first attempt in the installed FreeCAD 26.3. With no document open, the user sent "haz una placa de 60x50x10mm con un agujero de 10mm al centro".
- The chat started `claude-agent-acp` and the `maxfcagent` MCP server loaded: its four tools were listed in the session.
- But the agent chose `mcp__solidcraft__*`, another CAD MCP server in the user's global Claude config. It built the plate headless in SolidCraft and copied `placa_60x50x10.{scd,step,stl}` to /home/max.
- Nothing told the agent it runs inside FreeCAD. The fix is S8 (T6): a client-provided system prompt (ACP v1 `sessionCapabilities.systemPrompt`, `mode: append`), which claude-agent-acp supports, with a first-prompt text block as the fallback.

L8: The user, verbatim: "Tambien, deberia preguntar (si no hay documento) si crea un documento nuevo, que opinas?". The parent agreed, with one nuance: ask only when no document is open, and offer a new document or opening an existing one. The rule was added to S8 and sent to the T6 writer while it was running.

L9: T6 landed as `ffa2c4c`.
- `AGENT_CONTEXT` goes as the ACP v1 `systemPrompt` (append mode) on session/new when the agent advertises `sessionCapabilities.systemPrompt`. Otherwise it goes as a text block before the user's text on the session's first prompt only. New chat starts over.
- The text includes the L8 rule: ask before creating a document when none is open.
- Worker RED: TypeErrors on `new_session(system_prompt)` and `prompt(leading_blocks)`, plus missing `AGENT_CONTEXT`. GREEN: client and controller tests, 135 OK.
- Two dock tests read the attachment at `prompt[1]`; the fallback block moved it. The parent changed both to `prompt[-1]`. Host suite OK.
- Native assess: medium, review not due.

L10: T5 (S1) passed in the installed FreeCAD 26.3 after T6.
- **No document open:** with "haz una placa de 60x50x10mm con un agujero de 10mm al centro" and no document, the agent used `mcp__maxfcagent__*`, said none was open and asked whether to create a new one or open a file. It created one only after "si crea uno nuevo".
- **(a) Markup:** a markup plus "un agujero de 5mm" gave a Ø5 through hole at (20, 12.5). The agent explained how it read the mark; volume 29018.25 mm³.
- **(b) PDF:** "crea la pieza del plano" with `.eval/P5/plate-drawing.pdf` gave Body001, 80×50×10 with 2×Ø8 at 20/25, volume 38994.69 mm³, matching the drawing.
- **(c) Notes:** the user added "Este borde lleba un fillet de 2mm" on Edge10 with Add note. Asked "hya notas?", the agent reported it and asked before acting. After "si" it made the 2 mm fillet (volume 38926.02 mm³) and resolved the note. Asked to explain the X=40 placement, it created `Note001` (author agent, anchor Sketch002). The tree showed both notes with their icon.
- **(d) Save and reopen:** the user saved, reopened and listed the notes, then answered "SI todo Ok". The S1 exit criterion is met.
- The agent wrote its note in English, following the user's global artifact-language setting. The user asked: "agrega que las notas las escriba en el idioma en el que esta hablando el usuario". The skill now says so, pinned by the skill test (RED: phrase missing; GREEN: FreeCAD 238 OK); `docs/notes.md` is updated too.
