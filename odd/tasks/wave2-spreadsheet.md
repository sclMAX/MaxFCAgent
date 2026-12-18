# Wave 2: Spreadsheet + expressions, exhaustive

Wave 2 of `odd/tasks/workbench-coverage.md` covers every Spreadsheet command of FreeCAD 26.3, plus binding any property to an expression, with MaxFCAgent core tools (`spreadsheet.<feature>`). Branch `feat/wave2-spreadsheet` starts from `main` at `f85a046`. Each slice of about 400 lines is its own commit and PR.

## Specs

S1. **Verbatim, the user (2026-12-18):** "wave 2". The user chose it in reply to: "Lo que sigue lo elegís vos: la **wave 2 (Spreadsheet)**, o primero **probar desde el chat** las herramientas nuevas."

S2. **Scope (`workbench-coverage.md`, wave 2 row and S3):** "Sheets, cells (values, units, formulas), aliases, ranges, merge, styles, import/export CSV, and binding any property to an expression (`setExpression`)". The scope is "Exhaustivo": every Spreadsheet command of 26.3 from the T1 inventory is covered before wave 3.

S3. **Conventions (`workbench-coverage.md`):**
- **Core tools:** they live under `freecad/maxfcagent/tools/`, with ids `spreadsheet.<feature>`.
- **Transactions:** every mutating call is one transaction, rolled back as a whole on error.
- **Results:** results are checked against the document, and refs are stable.
- **Each tool:** it has a `describe` entry, an example, and errors that tell the agent how to fix the call.
- **Checks:** test-first, then the host suite, the FreeCAD suite, and a GUI macro through `tools/freecad-dev.py`.
- **Skill:** the wave ends with `freecad/maxfcagent/skills/spreadsheet.md`, which has a frontmatter `Trigger:` and is listed in the skill index, plus a real try from the chat. The try is done by the user.

S4. **VarSet.** The user asked, verbatim: "Cual es la diferencia, pros y contras entre spreadsheets y Varset?". The user then chose "Sí, Spreadsheet + VarSet + expresiones". That option read: "Crear VarSet, agregar/editar/quitar propiedades tipadas, y el skill enseña cuándo usar cada uno (VarSet por defecto para parámetros)". So wave 2 also covers `App::VarSet`:
- create one;
- add typed properties, with a unit, group, tooltip and enumeration values;
- set, rename and remove them;
- the skill teaches when to use a VarSet (the default for model parameters) and when to use a Spreadsheet (tables, chained calculations, CSV, variants).

S5. **Expressions on any property (S2).** Any property of any object can be bound to an expression, the binding can be cleared, and the bindings can be listed. A reference to something that does not exist is reported as an error, even though 26.3 accepts it until the recompute (L2).

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2 | Read-only explorer. It inventories the Spreadsheet commands and the Python API of 26.3, and how the repo handles properties and expressions today. The result goes into the Log, and the later tasks are derived from it | (L2) |
| T2 | S2, S3 | Worker, test-first: `spreadsheet.create` (sheet), `spreadsheet.set` (cells and ranges: values, quantities, text, formulas pre-validated so a syntax error is not stored as text), `spreadsheet.get` (values after recompute, error cells as errors), `spreadsheet.clear`. Module `tools/spreadsheet.py` | |
| T3 | S2, S3 | Worker, test-first, after T2: `spreadsheet.alias` (set/clear), `spreadsheet.structure` (insert/remove rows and columns, column width, row height; references are rewritten) | |
| T4 | S2, S3 | Worker, test-first, after T2: `spreadsheet.format` (bold/italic/underline, alignment, display unit, colors), merge and split. Calls that 26.3 ignores without a word are refused. The exit-139 crash order (L2) is isolated | |
| T5 | S2, S3 | Worker, test-first, after T2: CSV import and export with an explicit delimiter. Path rules as in `techdraw_export._check_path`. XLSX import only if T1 shows it works headless | |
| T6 | S5, S3 | Worker, test-first: `expression.set`, `expression.clear`, `expression.list` on any property, including sub-paths like `Placement.Base.x`. ParserError, cycles and an unknown target are invalid params. A dangling reference after the recompute is an error that rolls back. Module `tools/expressions.py`. `object.set` stays as it is | |
| T7 | S4, S3 | Worker, test-first: `varset.create` and `varset.property` (add with type, value, group, tooltip and enumeration; set; rename; remove). A remove or rename that would leave an expression pointing at nothing is refused or reported (L3). Module `tools/varset.py` | |
| T8 | S3, S4 | Inline: `freecad/maxfcagent/skills/spreadsheet.md` (Spreadsheet vs VarSet, expressions, worked examples), the skill index, and a GUI macro check. Then the user tries it from the chat | |

## Log

L1: 2026-12-18. The user, verbatim: "wave 2".

L2: T1 inventory (read-only explorer, 26.3). The module is in `usr/Mod/Spreadsheet`; its commands are compiled into `SpreadsheetGui.so`.
- **17 commands:**
  - CreateSheet, Open, Import, Export;
  - MergeCells, SplitCell, SetAlias;
  - StyleBold, StyleItalic, StyleUnderline;
  - AlignLeft, AlignCenter, AlignRight, AlignTop, AlignVCenter, AlignBottom.
- **Python API used in place of a GUI command:**
  - colors, display unit, column width and row height;
  - insert and remove rows and columns;
  - getUsedCells and getNonEmptyRange;
  - recomputeCells.
- **`importXLSX.py`:** a Python XLSX import, not yet exercised.
- **Traps:**
  - `set` takes only a str. `"10 mm"` is stored as `=10 mm`, and `"hello"` as `'hello`.
  - `get` raises until the document recomputes.
  - A cell error reads as `"ERR: …"`, and the sheet becomes Invalid.
  - **A formula with a syntax error (`=A1*`) is stored silently as text.**
  - A bad alias (cell-like, starting with a digit, or a duplicate) raises ValueError.
  - These are silent no-ops: an overlapping or one-cell merge, splitting a cell that is not merged, `set` on a range, an unknown style, inserting 0 rows, and a 3-tuple color.
  - `setAlignment` takes only replace|keep.
  - The display unit changes only how the cell is shown.
  - The CSV import does not split on commas by default, so always pass the delimiter. A missing file returns False.
  - One scripted order crashed with exit 139: merge, split, then `clear(all)`, then an invalid style option. It was not reproduced in isolation.
- **Expressions:**
  - A syntax error raises ParserError at set time.
  - A cycle raises RuntimeError at set time. A direct self-reference was accepted.
  - An unknown target property raises RuntimeError.
  - **An unknown object or property inside the expression is accepted, and the object is Invalid only after the recompute.**
  - `<<Label>>.alias` works.
  - A sheet named like a unit (`S`) fails to parse.
  - `"1 s"` on a Length was accepted.
- **Repo:**
  - `object.set` schema: number, boolean or string.
  - `run_transaction` aborts the transaction on any exception.
  - `verify` reports `invalid_objects` without raising.
  - The template is `partdesign_primitives.py`; the tests use `DocTestCase`.

L3: VarSet spike (parent, 26.3).
- **API:**
  - `App::VarSet` has `addProperty(type, name, group, tooltip)` and `removeProperty` (False for a static property).
  - It also has `renameProperty`, `moveProperty`, `setGroupOfProperty`, `setDocumentationOfProperty`, `getEnumerationsOfProperty`, `supportedProperties`, and `setExpression` on its own properties.
- **Errors:**
  - A duplicate name raises NameError.
  - A bad name (`1bad`) raises NameError.
  - An unknown type raises TypeError.
- **Working:** `Box.Length = VarSet.Width * 2` gives 100 mm, and an enumeration works.
- **Trap:** after `removeProperty("Width")`, the Box whose expression used it stays Up-to-date and Valid, with no error. T7 must not let that pass silently.

L4: The parent created empty `register()` stubs in `tools/spreadsheet.py`, `tools/expressions.py` and `tools/varset.py` and wired them into `tools/__init__.py`. Parallel workers then never touch the same file. T2, T6 and T7 are independent and run in parallel. T3, T4 and T5 follow T2.

L5: T6 was done by a worker.
- **Tools:** `expression.set`, `expression.clear` and `expression.list`.
- **Behaviour:**
  - Every target is checked before anything is set. Unknown properties and sub-paths are refused with the closest names.
  - A ParserError or a cycle is an invalid param.
  - A dangling reference after the recompute fails the call and names the binding, using `evalExpression`.
  - Before the error is raised, the previous expressions are put back and the document recomputes. abortTransaction alone leaves the object Touched/Invalid in 26.3.
- **Tests:** RED with 6 failures and 8 errors, then GREEN with 14 tests. FreeCAD 624 OK, host 647 OK.
- **Untested:**
  - a stored dangling binding in `list`;
  - an object that was already Invalid before the call.
- **Note:** 26.3 detects cycles per object. `Length = Length + 1` is refused.

L6: T2 was done by a worker. It wrote `spreadsheet.create`, `set`, `get` and `clear`.
- **Quantities:** a quantity reads back as `{value, unit}` in internal units. The display string follows the locale (`6,00 mm^2`), so it is not used.
- **`get`:** each cell is `{cell, value, contents}`, with `alias` and `error` only when there is one.
- **Error cells:** an error cell that the call introduces (ERR, a cycle, the sheet Invalid) refuses the call. The cells are restored and the sheet recomputes before the error is raised. Errors that were already in the sheet do not block unrelated edits.
- **Syntax errors:** a formula that 26.3 stored as text is refused before the recompute.
- **Addresses:** A1 to ZZ16384, upper case only, because `a1` is a valid alias in 26.3.
- **Limits:** at most 10,000 cells per range. An empty string is refused, and the error points to `spreadsheet.clear`.
- **Tests:** RED with 22 errors, then GREEN with 22 tests. Host 647 OK. The FreeCAD suite then had 27 failures, all in the in-progress `test_varset`.
- **Open for T4:** clearing only the contents of a merged cell splits the merge. 26.3 deletes the whole cell, and the Python API cannot read merge spans.
- **Helpers for T3-T5:**
  - `find_sheet`, `parse_cell`, `cell_name`, `column_letters`;
  - `parse_range`, `range_rows`, `sized_rows`, `expand`;
  - `read_cell`, `error_cells`, `snapshot`, `check_recompute`.

L7: The parent created empty stubs, wired into `tools/__init__.py`, for T3, T4 and T5:
- T3 in `tools/spreadsheet_structure.py`;
- T4 in `tools/spreadsheet_format.py`;
- T5 in `tools/spreadsheet_io.py`.
Only T4 may also edit `tools/spreadsheet.py`, for the merge-aware clear.

L8: 2026-12-18. The user, verbatim: "Me voy a la oficina, cuando termines commit push y merge , cierra la sesion en engram, corre "engram export /home/max/GoogleDrive/PERSONAL/DESARROLLO/engram/max-pc_export.json --all" espera 5minutos y apaga la pc, asi puedo seguir desde la pc."
- **Plan:** finish wave 2 through T8, including the GUI macro check, and ship every slice with a push, a PR and a merge when CI is green.
- **Then:**
  1. run `mem_session_summary`;
  2. run the engram export with exactly that command;
  3. wait 5 minutes;
  4. shut the PC down.
- **Left for the user:** the try from the chat (S3).

L9: T7 worker, first pass. It wrote `varset.create`, `varset.property` (add, set, rename, remove) and a read-only `varset.get`.
- **Dry run:** every operation list runs first on a copy in a hidden scratch document. 26.3 abortTransaction does not restore a rename, a set after a rename, or a setGroupOfProperty.
- **Value check:** values are compared after they are set, because 26.3 clamps some of them silently (length -5 becomes 0, percent 150 becomes 100, angle 400 becomes 360).
- **Rename:** 26.3 renameProperty rewrites every reference, including sheet cells and other documents.
- **Remove:** a property that is still in use is refused with `referenced_by`.
- **26.3 bug:** inside a transaction, with the property used by a sheet cell and another expression, renameProperty sometimes raises TypeError. It does so in 0.1-5.5% of 3000 trials. It leaves the document half-renamed, and abort does not repair it.
- **Parent decision, option B:** refuse a rename in exactly that trigger case. The error gives the safe route with the existing tools: add the new property, repoint each reference with expression.set or spreadsheet.set, then remove the old one. Any other TypeError that leaves references to the old name is an execution_error.
- **Rejected options:** a reimplemented rename by text rewriting (A) is larger and has no spike. Documenting the corruption (C) is unsafe.

L10: T7 finished with option B.
- **Trigger refusal:** `_check_rename` refuses the trigger case in the dry run, so the document is never touched. The reference scanner now flags sheet cells apart from expressions.
- **TypeError guard:** after a TypeError, the document is scanned again. If uses of the old name remain, the call raises execution_error. This guard cannot be tested on demand, because the 26.3 bug is random.
- **Tests:** 29 tests, which pass 5 runs out of 5. The flaky test was replaced by three deterministic ones: the trigger case is refused, and a rename through expressions only and through sheet cells only is rewritten. Host 647 OK.
- **RED evidence:** a stand-in. With `_check_rename` stubbed out, the refusal test fails.

L11: T5 was done by a worker. It wrote `spreadsheet.import` (.csv, .tsv, .xlsx) and `spreadsheet.export` (CSV/TSV, read-only).
- **CSV parsing:** done with Python's csv module plus `sheet.set` per field, not with 26.3 importFile/exportFile. In 26.3:
  - `importFile` empties the sheet, aliases included;
  - `importFile` breaks `""` quoting;
  - `importFile` returns True for a directory;
  - `exportFile` writes computed values, so units and formulas are lost.
- **Import into an existing sheet:** the fields are laid over the sheet, and empty fields leave their cells as they are.
- **Errors:** error cells follow the T2 rule.
- **XLSX:** it works headless through `importXLSX.insert`, with one new sheet per worksheet. It brings no units. Shared formulas are left empty.
- **Export paths:** follow `techdraw_export._check_path`.
- **Tests:** RED with 22 failures and 12 errors, then GREEN with 34 tests.

L12: T4 was done by a worker. It wrote `spreadsheet.format`, `spreadsheet.merge` and `spreadsheet.split`.
- **Merge detection:** a merge is detected through the `sheet.Content` XML (`rowSpan`/`colSpan`) with the new helper `merged_ranges`. 26.3 has no Python call for it.
- **Clear:** a contents-only `spreadsheet.clear` now merges the cell again (fixes the L6 issue).
- **Refused:**
  - every case 26.3 ignores silently;
  - a merge over cells with content, which 26.3 deletes without a word;
  - a reversed range, which 26.3 stores as a broken span 0 cell.
- **Colors:** an `[r,g,b]` color is accepted with alpha 1. L2's "ignored" note did not reproduce.
- **Crash (exit 139):** not reproduced in 15 processes. The reversed merge, the likeliest cause, is now refused.
- **Tests:** 22 new and 2 PRESERVE clear tests.
- **Open:** `spreadsheet.set` on a hidden cell of a merge writes the anchor silently.

L13: The escalated review `review-2f0ca7ddfa161fb6` of T7 (item 1, parent judgment; native assess did not mark it due) was approved with 8 advisories. They are fixed before T7 ships:
- R3-001: errors name the scratch label, not the real VarSet's label.
- R3-002: the in-use guard sees only open documents. Document this, or report it.
- R3-003: the TypeError guard needs a stand-in test.
- R3-004: force, pressure and time have no test cases.
- R3-005: no test of a cross-document reference.
- R3-006: removing a property that is bound by the VarSet's own expression is neither guarded nor tested.
- R4-001: the dry-run copy leaves out property status (locked or read-only) and constraints, so a call can pass on the copy and fail halfway on the real VarSet, which abort cannot undo.
- R4-002: a swallowed TypeError must be recorded in the result.

L14: T3 was done by a worker. It wrote `spreadsheet.alias` and `spreadsheet.structure`.
- **Alias names:** 26.3 already refuses unit and constant names as aliases. The tool also refuses object names and labels, because `=Box.Length` breaks in the sheet. An empty string is refused, and clears run before sets.
- **The 26.3 trap:** removing rows silently retargets references (`=A2` becomes `=A1`, with a wrong value). Bindings in other objects keep the old address.
- **What `spreadsheet.structure` does:** before a remove, it scans this sheet, the other sheets and every object's bindings, and refuses with their names when anything references the removed lines. It recomputes after each operation and returns `rewritten` (before, after, was).
- **Rollback:** a refusal aborts the transaction itself, recomputes, and reopens one for the registry.
- **Tests:** RED with 15 failures and 12 errors, then GREEN with 27 tests. FreeCAD 763 OK, host 647 OK.
- **Untested:** the `_apply` mid-change exception catch, and renaming an alias in place.

L15: T7's advisories were fixed in 36d9a36, which went into PR #45 as cherry-pick 90b181b.
- **Fixes:**
  - errors use the real label;
  - results include `scanned_documents`;
  - the dry run copies property status, so locked, read-only and immutable properties are refused up front;
  - types that cannot be copied are refused;
  - a TypeError that the rename survived is recorded in `warnings` and on the console.
- **Tests:** cross-document, force, pressure and time, and the TypeError stand-ins. 39 tests; FreeCAD 774 OK.

L16: T8 was done by a worker.
- **Skill:** `freecad/maxfcagent/skills/spreadsheet.md` (VarSet vs Spreadsheet, every tool, errors and fixes, 2 worked examples that run in test_skills).
- **GUI check:** a macro run through `tools/freecad-dev.py` passed. A box bound to a VarSet and a sheet changed from 36000 to 63000 mm³ when the parameter changed. Merge and format show in the sheet view, and the CSV export keeps formulas. Removing an in-use property and removing a referenced row were both refused.
- **Bug found in the check:** a failing `expression.set` binding named the wrong property. When the second binding of one object failed, the message named the first one's property. The parent fixed it inline: RED in `test_dangling_reference_rolls_the_whole_call_back`, then GREEN with 14 tests.

L17: T3's review advisories were fixed in d774a88, and the fix went into the structure PR as cherry-pick fc2adbb.
- **Spike, which corrects L14:** in 26.3, references in the sheet's own document follow their cell on insert and remove, by cell and by alias. A reference in another document by cell address (`Doc#Sheet.A5`) keeps its old address and reads a wrong value. One by alias follows.
- **Decision, refuse rather than rewrite:** a rewrite in another document falls outside this document's undo, so the tool refuses and tells the agent to reference an alias.
- **Other fixes:**
  - every open document is scanned;
  - column letters are strict;
  - an alias move keeps references on the alias;
  - clearing or renaming an alias that another document uses is refused;
  - each refusal checks that the rollback restored the sheet and its bindings, and raises execution_error if not.
- **Tests:** 17 new tests, 44 in the file. FreeCAD 791 OK, host 647 OK.
- **Skill:** the parent updated the alias and structure paragraphs in `skills/spreadsheet.md` to match.

L18: Independent verify of T3 and T7 (risk item 1, parent escalation) at f2cc2d6. FreeCAD 791 OK, host 647 OK.
- **T3 / S2: met.** Alias rules, alias move, cross-document refusals, references into removed bands, multi-operation rollback and strict column letters all held under adversarial probes.
- **T7 / S4: not met, BLOCKER.** In a SAVED document, a rename of a VarSet property that a cell written by `spreadsheet.set` uses fails 5 out of 5 times. 26.3 renameProperty raises TypeError. The VarSet keeps the new name, the cell dangles (`=<<Params>>.Width`), the sheet stays Up-to-date, and no undo step exists.
- **Why the tests missed it:** they used an unsaved document and a raw `sheet.set`. T7 is already merged (PR #45), so the fix ships in the final PR.
- **Advisories:**
  - the scratch document name leaks into enumeration errors;
  - the dry run prints a misleading console warning;
  - duplicate enumeration options are accepted;
  - unicode names do not match `_NAME_RULE`;
  - an empty `operations` list is accepted;
  - FreeCAD's raw "Invalid cell address 'A0'" error reaches the agent;
  - removing a row inside `=sum(A1:A5)` shrinks the range.
- **L14 correction:** a row inside a referenced range is accepted, and the range shrinks. That is standard spreadsheet behaviour, listed in `rewritten`. Only references to the removed cells themselves, or to a range endpoint, are refused.
- **Next:** a worker fixes the blocker and the advisories. T3 ships as PR #48.

L19: The worker fixed the L18 blocker and the advisories.
- **Spike: the real 26.3 cause.** renameProperty raises TypeError whenever an undo or redo step of ANY open document holds changed spreadsheet cells, which is always true once `spreadsheet.set` has run. It stops before rewriting the remaining expressions. Renaming back also raises, but it restores the name and every expression, and abort then gives the state from before the call. The dry-run copy hits the same TypeError, so it predicts the failure.
- **The fix, in three layers:**
  1. a rename of a property that a sheet cell uses is refused up front, with the manual route;
  2. a TypeError in the dry run refuses the call before the real document is touched;
  3. a TypeError on the real VarSet is undone by renaming back and rewriting the references back, then verified. If the undo fails, execution_error states exactly what remains.
- **Advisories fixed:**
  - the real label appears in enumeration errors;
  - the dry run prints nothing to the console;
  - duplicate enumeration options are refused;
  - accented names agree in the rule, the schema and the scanner (an in-use `Ñu` could be removed before);
  - an empty `operations` list is refused;
  - `spreadsheet.structure` names the in-range formulas and the fix in place of FreeCAD's raw "Invalid cell address 'A0'";
  - STRUCTURE_DOC states the range shrink.
- **Tests:** RED with 12 failures, then GREEN with 93 focused tests. FreeCAD 801 OK, host 647 OK.
- **Known limit:** while a spreadsheet change sits in the undo history, a property that expressions use cannot be renamed in place. The tool gives the add, repoint, remove route, and notes that closing and reopening the document clears the condition.

L20: Independent re-verify of 5e03e03 (risk item 1): S3 and S4 met, with no corruption in any probe. FreeCAD 801 OK, host 647 OK.
- **Blocker:** the L18 reproduction is refused 80 out of 80 times with nothing changed. The f2cc2d6 baseline corrupted it 4 times out of 5.
- **Expression-only renames after `spreadsheet.set`:** refused cleanly 80 out of 80. This covers the same document, another document, the VarSet's own expression, the redo stack, and the `<<Label>>` and `Doc#` forms.
- **Renames that must work:** a rename with no sheet change in the history, and one after a close and reopen, rewrites the references 80 out of 80.
- **Rollback and advisories:** rollback, enumeration labels, duplicate options, empty operations, accented names, the structure held-cells message and range shrink all behave as L19 says.
- **Skill:** advisory 3 is fixed; the skill now says that closing and reopening clears the condition.
- **Open (minor):**
  - a multi-row refusal says "rows 1" (only `at`);
  - FreeCAD prints its own "Invalid cell address 'A0'" to the console;
  - suggested regression tests are not added: the redo stack, the VarSet's own expression after a sheet set, a rename after reopen, and the held-columns message;
  - the layer-3 undo is reachable only through the stand-in tests.

L21: The final escalated review `review-84543add8f2609aa` (item 1) was approved with 11 advisories, all fixed by a worker.
- **Structure messages:**
  - every message now names the whole band (`rows 1-5`);
  - the held-cells refusal is given only when FreeCAD's text says "Invalid cell address", and `details.freecad_error` is always kept;
  - `_held` and `_users` share `_band`.
- **VarSet:**
  - layer 3 rolls back the whole call, recomputes, and compares every property and expression with the state before the call. It says "nothing was changed" only when that is true; otherwise it raises with `details.remaining`;
  - the sheet-cell restore branch is kept, with a stand-in test;
  - the verifier's 3 regression tests are added.
- **Flaky test fixed (parent):** `test_half_done_rename_is_undone` depended on 26.3 raising at random, and it failed once. Its stand-in now leaves the half-done state itself when 26.3 does not raise, so it passes 5 out of 5.
- **Tests:** RED with 8 failures, then GREEN with 101 focused tests. FreeCAD 809 OK, host 647 OK.

L22: CI on PR #49 failed 2 out of 2 times in `test_half_done_rename_is_undone` ("ToolError not raised"), while it passed locally.
- **Cause:** on the CI runner, 26.3's renameProperty raised TypeError after finishing the rename. The tool correctly took the R4-002 "completed, warning" path, so no error was raised.
- **Fix:** on its first call on the real VarSet, the stand-in now always leaves the half-done state, whatever 26.3 did. The property is renamed and the Box stays on the old name.
- **Tests:** RenameTypeErrorTest passes 5 out of 5; test_varset 54 out of 54.
