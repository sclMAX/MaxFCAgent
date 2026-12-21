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
| T1 | S1, S2, S8 | inline: `chat/controller.py`, `chat/providers.py`, host tests, docs | |
| T2 | S3, S4, S5 | worker A: `chat/sandbox.py`, `tools/safe_write.py`, their tests | |
| T3 | S6, S7 | worker B: `tests/freecad/run_tests.py`, a FreeCAD translations test | |
| T4 | all | inline: docs, suites, verify, review, PR | |

## Log

- L1: User, verbatim: "- probar Elmer, Z88 y Mystran de verdad. dejemoslo fuera. - camos con el resto" (the rest of the follow-ups listed in the previous reply: Claude `auto` mode, the Codex lock by id, the temp-space message, the proxy sweep race and test flake, the FreeCAD translation-loading test, run_tests.py without LANG).
- L2: User, verbatim: "Tambien me gustaria que guarde la ultima configuraion de Modelo-esfuerzo seleccionado." (S8).
