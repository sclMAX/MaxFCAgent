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

L2: T1 was done by a worker.
- **Spike:** FreeCAD drops a document's oldest undo step when its stack is over its own limit. `Gui::Document` sets that limit when a document opens, from `MaxUndoSize` (20 by default), and Python cannot reach it.
- **Fix in `turns.py`:** before step k of a turn in a document, the limit is raised to (limit before the turn + k), and `end()` restores it. This goes through `ctypes` into `libFreeCADApp` (`get/setMaxUndoStackSize`). Where the symbols are missing (e.g. Windows mangling), nothing is raised and long turns are refused as before.
- The top bar button is removed; the "↶ undo" link stays.
- **RED:** "the turn left 25 steps ... keeps only the last 20", then GREEN.
- **Independent verify (Risk items 1 and 6):** all items met.
  - The symbols match the 26.3 binary and the sources; the Document* is looked up by name on every call and never cached.
  - The fallback works without a crash.
  - Failed, closed and recreated documents restore the limit.
  - GUI macros undo a 28-step turn exactly, and a preference of 7 is respected.
- **Parent, from the advisories:**
  - The restore in `end()` tolerates a vanished document.
  - The `docs/chat.md` wording is made precise.
  - A missing-symbols fallback test is added; it covers code that already worked.
- **Suites:** host 636 OK; `test_turns` 18 OK.

L3: The escalated native review of `6110785..f1d6936` (Risk item 1) was approved, and its authority burned.
- **Lineage:** `review-dc0595046648071e`.
- **Advisories:** six non-blocking findings.
- **Fixed:** R3-test-leaves-turn-running. The fallback test ends a still-running turn in `finally`.
- **Left for later:**
  - **R3-stack-stays-oversized and R4-001:** after a long turn, the stack stays at the user's limit plus the turn's steps until the document closes. FreeCAD drops only one step per commit, and Python has no trim API. This costs memory, not correctness.
  - **R1-001:** there is no ceiling on the raise. A runaway turn holds every step.
  - **R3-raise-without-end:** if `end()` never ran, the raises would compound. Every controller path calls it, as the verify confirmed.
  - **R3-limit-restore-untested:** the restore over several documents, closed ones included, has no automated test. The verify checked it manually.
