# i18n: Spanish and Portuguese UI

Translate MaxFCAgent's own UI (commands, workbench, chat dock) with Qt translations, the FreeCAD way.
English stays the source language. Branch `feat/i18n-es-pt` from main `9a480fc`.

## Specs

- S1: The user asked for "Español y portugues". MaxFCAgent's UI text follows FreeCAD's language setting:
  - Spanish when it is Spanish (`es-ES`) or Spanish (Argentina) (`es-AR`).
  - Portuguese when it is Portuguese (`pt-PT`) or Portuguese (Brazilian) (`pt-BR`).
  - English otherwise.
  - Covered: command menu texts and tooltips, the workbench menu, and the chat dock (top bar, composer, transcript, markup editor, install dialog and the chat's own status messages).
- S2: Some text stays English because it is not UI chrome:
  - text sent to the agent (agent context, selection blocks), skills, and `tools/` with its `ToolError` messages;
  - protocol keys, persisted parameter names and command ids;
  - brand and provider names (MaxFCAgent, Claude, Codex, Gemini, Antigravity);
  - technical error texts raised in `turns.py`, `chat/agents.py` and `acp/client.py`.
- S3: Sources and compiled files live in `freecad/maxfcagent/translations/`:
  - The sources are Qt `.ts` files.
  - The compiled `.qm` files are committed, because the Addon Manager installs from git with no build step.
  - FreeCAD loads `*_<locale>.qm`, so each language ships one `.qm` per locale it covers.
  - `tools/update-translations.sh` regenerates them with `lupdate6` and `lrelease6`.
- S4: Checks:
  - The existing English UI tests still pass unchanged.
  - A host test proves every translatable string in the source is in each `.ts` with a finished translation.
  - A FreeCAD test proves each committed `.qm` translates every `.ts` message, which catches a stale `.qm`.
- S5: `docs/chat.md` says how the language is chosen and how to update the translations.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2 | inline + worker: `i18n.py` helper, mark every UI string, host test that labels go through the translator | 7aea9ad |
| T2 | S1, S3, S4 | inline + 2 workers (es, pt): `.ts`/`.qm` for es and pt, `addLanguagePath`, update script, catalog and `.qm` tests | next commit |
| T3 | S1, S5 | inline: docs, GUI check in Spanish and Portuguese | next commit |

## Log

- L1: Request. I asked whether to add i18n starting with Spanish as the first language or leave the UI in English. The user's verbatim answer: "Español y portugues".
- L2: Findings:
  - `lupdate6`/`lrelease6` 6.12.1 are on the host, and `lupdate6` extracts `translate(...)` and `QT_TRANSLATE_NOOP(...)` from Python. The AppImage and CI have no lrelease.
  - In freecadcmd 26.3, `FreeCAD.Qt` provides `translate` and `QT_TRANSLATE_NOOP`.
  - FreeCAD's language table holds `es-ES`, `es-AR`, `pt-PT` and `pt-BR`, and its `Translator::installQMFiles` loads `*_<locale>.qm`.
  - Command strings use the command id as the context, as Draft does with `QT_TRANSLATE_NOOP("Draft_Line", "Line")`.
  - The host tests stub `FreeCAD` and `PySide` without `Qt`, so the helper must fall back to identity.
- L3: T1 decisions and evidence.
  - Chat modules translate their constants at import. They are imported when the chat opens, after `init_gui` has loaded the `.qm`.
  - Controller messages translate when they are called.
  - The dict values (`ATTACHMENT_KINDS`, `CAPABILITY_NAMES`) are marked with `QT_TRANSLATE_NOOP` and translated where they are used.
  - English plurals become singular and plural strings, chosen by the count.
  - The width tooltips are whole phrases.
  - Stays English (S2): `format_elapsed` units, the "PDF " badge, the SHA-256 and Node.js labels, `openTransaction("Add note")` and the `_tool_call` "tool call" default, which is stored state.
  - RED: `test_i18n` failed because `i18n` was missing. GREEN: 9 OK.
  - Host suite: 729 tests. The only failures were `test_translations`, because the catalogs did not exist yet.
  - `lupdate6` 6.12 skips `.py` files when it is given a directory, so `tools/update-translations.sh` passes the file list. That finds 131 strings.
  - `init_gui` now calls `addLanguagePath` and `updateLocale` before `commands.register()`. This is pinned by `test_chat_dock.GlobalToolbarTest`.
- L4: T2 translations.
  - Spanish is neutral, with no voseo and no vosotros, and one `.ts` covers `es-ES` and `es-AR`.
  - Portuguese uses Brazilian spelling, and one `.ts` covers `pt-BR` and `pt-PT`.
  - Two workers translate in parallel, one `.ts` each.
  - The parent made three wording fixes (four strings):
    - Portuguese "Esc para" became "Esc interrompe" in both strings, because "para" can read as a preposition.
    - Spanish "You" became "Tú" (it was "Usuario").
    - Spanish "Quitarlos para enviar" became "Hay que quitarlos para enviar".
  - `test_chat_dock.GlobalToolbarTest` depended on test order: a `freecad.maxfcagent.commands` attribute left on the package by an earlier test was reused. `setUp` now pops that attribute too, which fixes the failure in the full run.
  - Results: host 729 OK. FreeCAD `ran=1719 failures=0 errors=0 skipped=0 -> OK`, including `test_translations`.
- L5: T3 GUI check.
  - Method: `/tmp/i18n-gui/check.FCMacro` with `Gui.setLocale`, run through `tools/freecad-dev.py`.
  - `es-AR`: `Gui.getLocale()` reported "Spanish (Argentina)".
    - Command "Chat del agente", dock "Chat de MaxFCAgent", "Nuevo chat", "Sesión lista.".
    - Composer placeholder and hint in Spanish.
    - Markup editor "Marcar la vista 3D" with Spanish tooltips, Cancelar/Adjuntar.
  - `pt-BR`: "Chat do agente", "Chat do MaxFCAgent", "Novo chat", "Sessão pronta.", "Marcar a vista 3D", Cancelar/Anexar.
  - The check found the provider name "Custom" (`chat/providers.py`) still in English. It is now marked and translated as "Personalizado" in both languages, for 132 strings in total.
  - Model and effort names such as "Default (recommended)" come from the agent, so they stay as the agent sends them.
- L6: Native review of `52a672b` (base `7aea9ad`, lenses reliability and readability). Approved; lineage `review-684f55cb7dd7b188`, authority burned.
  - Eight advisories, all non-blocking. One round of fixes:
    - Docs: the FreeCAD test now reads as "translates differently from its `.ts`", not "older", and the docs list the host test's three failure cases (R2-doc-qm-staleness, R3-003).
    - The language-to-locales map is cross-referenced in the script and both tests (R2-locale-map-triplicated).
    - The no-op test is renamed and its docstring says it checks the comment convention, which `i18n.py` now documents (R2-noop-test-name-overclaims, R3-001).
    - The task-log count is fixed (R2-task-log-count-mismatch).
    - `test_chat_dock` restores the package attributes it pops (R3-004).
  - Follow-up, left open (R3-002): no automated test proves that FreeCAD resolves the locale to `MaxFCAgent_<locale>.qm`. Only the L5 GUI check proves it.
