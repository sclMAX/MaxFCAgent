# Undo turn: whole turns, link only

This change makes every agent turn undoable as a whole, however many steps it has. The top bar loses its undo button; the "↶ undo" link under the last reply stays. It is on branch `fix/undo-turn-label`, which starts from `main` at `6110785`. Commit `b570dd8` already relabels the button "Undo turn".

## Specs

S1. **User report, verbatim:** "El boton deshacer turno  se ve en español en freecad en ingles". Fixed in `b570dd8`.

S2. **User question, verbatim:** "Una duda, necesitamos ese boton, seria mejor que lo que hace el agente en un turno quede como un paso de deshacer de freecad? pros contras=".

S3. **User choice, verbatim:** "Recomendado: por llamada + límite + solo link". That option read: "Arreglar que turnos largos se puedan deshacer enteros y quitar el botón de la barra (queda "↶ undo")".
- Each tool call stays its own FreeCAD transaction, so a failed call still rolls back alone.
- A turn with more undo steps than FreeCAD's undo limit (20 by default) can still be undone as a whole: no step of the last turn may be dropped by the limit.
- The top bar's undo button is removed. The transcript's "↶ undo" link under the last reply is the way to undo a turn.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T0 | S1 | Inline, test-first | b570dd8 |
| T1 | S2, S3 | Worker: spike the undo limit, then test-first | |

## Log

L1: The parent's pros and cons for one transaction per turn:
- **Against:** FreeCAD has no nested transactions, so it would lose per-call rollback. A user's edits made during a turn would merge into the agent's transaction. A cut turn would leave a transaction open.
- **For:** native Ctrl+Z, and one undo entry.
- **Found while answering:** nothing raises the document's undo limit today. A 44-step turn therefore loses its oldest steps, and Undo turn cannot undo it whole.
