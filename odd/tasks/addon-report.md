# Pass the FreeCAD Addon Report

The analyzer behind the public Addon Report gives 0.2.0 a score of 28.8 of 100: 1 high, 59 medium and 92 low findings, most of them in tests. Branch `chore/addon-report`, from `main` e2b7703.

## Specs

- S1: no source file has bidirectional control characters. `tests/host/test_approval.py:365` writes them as escapes (`\u202e`) and still tests the same string.
- S2: every Bandit finding in `freecad/`, `mcp/`, `tests/` and `tools/` is read. If the code has a real problem or a simple, better form, it is fixed. If it is a false positive or safe in its context, it is marked as the [official guide](https://www.freecad.org/dev/academy/guides/security/) asks: `# nosec <IDs>` on the reported line, always with the IDs, never bare, and a comment that says why it is safe (`# Audited: <reason> (added nosec <IDs>)`). In a test file with many alike, one `Audited:` comment near the top may explain them all, and each line keeps its own `# nosec <IDs>`.
- S3: the behavior of the addon does not change, no test is weakened or removed, and no dependency is added (not `defusedxml` either: the addon has none, on purpose). Names are not twisted to hide from Bandit.
- S4: `bandit.yaml` in the root has the settings of the report (`exclude_dirs: ["./.venv"]`, `skips: ["B101", "B110"]`; also the local `.freecad-test` and `.worktrees`), and `bandit -c bandit.yaml -r .` gives no findings, with the version the report uses, 1.9.4.
- S5: CI has a job that runs S4 with Bandit pinned to 1.9.4, in the style of the others (actions pinned by commit, no credentials kept). `docs/development.md` says how to run it.
- S6: the official analyzer, run on the pushed branch, gives a score close to 100.

## Tasks

- [x] T1 (S1-S5): findings, configuration, CI and docs. Worker.
- [x] T2 (S6): official analyzer on the branch, pull request. Inline.

## Log

- L1 (2026-12-24): the user, asked "¿Los corro sobre la rama `release`? Así corregimos lo que salga antes de que lo miren ellos.": "si". Told the result and the plan (fix the high one and what has a real fix, mark the false positives with their reason, Bandit in CI, tests stay in `release`), and asked "¿Armo el PR? El merge y la release los aprobás vos.": "dale".
- L2 (2026-12-24): T1. Of the 152 findings, 8 fixed (the bidirectional character, and seven permissions of test files that were wider than needed) and 144 marked, each with its reason: 26 in `freecad/`, 2 in `mcp/`, 100 in `tests/`, 16 in `tools/`. No security problem was found. The code of the addon is the same but for comments and line breaks: its syntax trees are equal to those of `main`. Host suite: 1419 passed. FreeCAD suite: 1833 run, 5 skipped (no MaxProFrame in the empty profile). Left: without `XDG_RUNTIME_DIR` the developer tools do not check who owns the folder of their lock in `/tmp`.
- L3 (2026-12-24): T2, PR #143. The official analyzer gives the branch 97: its only finding is that `package.xml` names `main` and not the test branch, which cannot happen on `release`. The user chose "Merge y publicar la 0.2.1 (recomendado)".
