# Follow-ups 3: the open items left by security-followups, antigravity-keyring and i18n

Close the optional follow-ups listed on 2026-12-21. Branch `fix/followups-3` from main `846b27a`.

## Specs

L1 lists the items the user kept. Each spec names its source.

- S1 (Claude `auto` mode): Claude offers `auto` ("Claude handles permission decisions") and `acceptEdits`, which would approve calls without asking, against S10 of security-followups ("Cualquier otra cosa que aparezca pide permiso en el chat."). The controller refuses any Claude mode other than `default`, `plan` and `dontAsk` (the modes that never approve beyond the pre-approved tools), as it refuses Codex modes.
- S2 (Codex lock by id): the Codex lock matches an option whose category is `mode` or whose id is `mode`.
- S3 (temp space, review advisories R3-102/R4-S1): when staging in the system's temporary folder fails, the error names that folder, so the user knows which file system to free.
- S4 (proxy sweep race, review advisories R3-001/R4-001 of antigravity-keyring): the leftover sweep removes only empty `maxfcagent-dbus-*` folders older than 30 seconds.
- S5 (proxy tests, review advisories R3-003..R3-005): the fd-holder kill test waits up to 10 s; the refusal test asserts the D-Bus error names; `_unix_path` has tests for a `%`-escaped path and a multi-address value.
- S6 (i18n follow-up R3-002): an automated FreeCAD test proves FreeCAD resolves its locale to `MaxFCAgent_<locale>.qm` and translates a MaxFCAgent string (es-AR, pt-BR).
- S8: The user, verbatim: "Tambien me gustaria que guarde la ultima configuraion de Modelo-esfuerzo seleccionado." The model and effort (thought level) picked in the chat's top bar are saved per provider in MaxFCAgent's preferences and re-applied when a later session (also after a FreeCAD restart) offers them. Other options (modes) stay remembered only for the dock's lifetime, as today.
- S7: `tests/freecad/run_tests.py` no longer crashes without `LANG` (ASCII stdout).

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1, S2, S8 | inline: `chat/controller.py`, `chat/providers.py`, host tests, docs | 0025f48 |
| T2 | S3, S4, S5 | worker A: `chat/sandbox.py`, `tools/safe_write.py`, their tests | d998498 |
| T3 | S6, S7 | worker B: `tests/freecad/run_tests.py`, a FreeCAD translations test | next commit |
| T4 | all | inline: docs, suites, verify, review, PR | |

## Log

- L1: User, verbatim: "- probar Elmer, Z88 y Mystran de verdad. dejemoslo fuera. - camos con el resto" (the rest of the follow-ups listed in the previous reply: Claude `auto` mode, the Codex lock by id, the temp-space message, the proxy sweep race and test flake, the FreeCAD translation-loading test, run_tests.py without LANG).
- L2: User, verbatim: "Tambien me gustaria que guarde la ultima configuraion de Modelo-esfuerzo seleccionado." (S8).
- L3: T2 (worker A): staging failures name `tempfile.gettempdir()`; sweep keeps empty proxy folders younger than 30 s; refusal test asserts "Call failed: Access denied" / ServiceUnknown; UpdateActivationEnvironment probe sends an empty dict; kill wait 10 s. Host 867 OK.
- L4: T3 (worker B): run_tests.py reconfigures stdout/stderr with errors="backslashreplace" (without LANG the run used to crash on "…"); with LANG unset: ran=1760, skipped=1 (an existing UTF-8-only CAM case). S6 proves headless: the `*_<locale>.qm` lookup in the folder init_gui registers finds exactly MaxFCAgent_<locale>.qm, FreeCAD.Qt.installTranslator loads it, i18n.translate returns the es/pt texts, removeTranslators restores English. Not proven headless: FreeCAD's language-name-to-locale table and that GUI start-up calls installQMFiles (covered by the i18n GUI check). FreeCAD suite with LANG=C.UTF-8: 1760 OK, skipped=0.
- L5: Native review review-b80b245ee21f8764 approved with advisories; verify found blocker B1: a saved pick in ConfigPicks (hand-edited preference) re-applied on session_created skipped the mode lock (`{"claude":{"mode":"bypassPermissions"}}` was sent). Fixed: one `_mode_allowed` check for set_config and the replay; the replay also sends the model before the effort (review R4-001: the sorted JSON read back effort first). The FakeProviders edit had moved `saved_id` into `save_pick` (review R3-001); fixed. Worker round for R3-002..R3-005, R3-007, A1 and the verify's S4 edge cases.
- L6: Advisory round (worker): exporter OSError while staging gets the temp-folder suffix (reason never names the staged file); tests for the O_EXCL and reopen staging failures; young proxy folder 1 s old, future-dated and symlinked leftovers kept; refusal test runs busctl with LC_ALL=C (no RED here: es_AR busctl output is not translated); run_tests.py guards reconfigure. Host 869 OK; FreeCAD 1762 OK, skipped=0.
- L7: Review review-40a42dc19dde765e of c23655e..ed73c91 approved. Open follow-ups: R3-001 the saved effort is checked against the initial model's effort levels (send it after the agent answers the model switch); R3-002 model-first ordering only by category; R4-001/R3-003 the staging suffix is added to every exporter OSError, not only ENOSPC/EDQUOT; R4-002 (first review) a pick is saved before the agent confirms it.
