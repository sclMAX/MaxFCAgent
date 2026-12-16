# Phase 5 review advisories

This pass is on branch `fix/phase5-advisories`, which starts from `feat/phase5-install` at `3ea4aee` (PR #12). It fixes the non-blocking advisories from the native review of PR #12's range (lineage `review-f5abdafab82eaa22`).

## Specs

S1. **User approval, verbatim:** "ok". It answered the parent's proposal: "Propongo resolverlas en una pasada corta después de este merge, como hicimos con las observaciones de las fases anteriores."

S2. **Advisories,** as the reviewers stated them, condensed:
- **R1-001:** hard-link copies are not counted toward EXTRACT_MAX. Count `os.path.getsize(source)` before each copy and enforce the cap.
- **R1-002:** a zip symlink target is read with `archive.read(info)`, which has no cap. Read through `archive.open(info)` with a small cap (4 KiB) and refuse longer targets.
- **R3-001:** `probe()` and `fetch_registry()` do not catch `http.client.HTTPException` (IncompleteRead, BadStatusLine). `probe` should leave the size unknown; `fetch_registry` should say "Cannot read the ACP registry". Add tests for truncated or malformed responses.
- **R3-002:** a cancel after the last check but before the final rename still installs, unreported. Check cancel right before the rename. If the install completed anyway, report it, so the dock reconciles; at least test that a cancel landing at the end leaves nothing, or that the agent is selected.
- **R3-003:** `test_this_machine_has_a_key` fails on hosts outside the mapped platforms. Skip it there.
- **R3-004:** `size_text` divides by 1024 but labels MB and KB. Use correct units (MiB/KiB, or divide by 1000) and fix the test to the correct value.
- **R4-001:** a concurrent install of the same version fails falsely with ENOTEMPTY. When the rename fails, re-read the target manifest and return it if it is valid.

## Tasks

| Task | Specs | Route | Allowed edit surfaces | Commit |
|---|---|---|---|---|
| T1 | S1, S2 | Writer, test-first, one regression per advisory | `freecad/maxfcagent/chat/agents.py`, `freecad/maxfcagent/chat/install_dialog.py`, `tests/host/test_agents.py`, `tests/host/test_chat_dock.py` | 502fcf2 |

## Log

L1: The native review of PR #12's range approved with 7 advisories (S2). The user agreed to a follow-up pass: "ok".

L2: T1 is done (`502fcf2`). All 7 advisories are fixed test-first, each with a regression test that failed first.
- **R1-001:** each hard-link copy counts toward EXTRACT_MAX, through the shared `_Unpacker.count()`.
- **R1-002:** a zip symlink target is read through `archive.open`, capped at `LINK_MAX`=4096.
- **R3-001:** `HTTPException` is caught in `probe` and `fetch_registry`.
- **R3-002:** cancel is checked right before the rename. A late completion is still reported, so the dock selects the agent.
- **R3-003:** the machine test is skipped on unmapped hosts.
- **R3-004:** `size_text` is 1000-based (KB, MB).
- **R4-001:** when the rename fails, a valid manifest left by a concurrent install is returned.
- **Results:** host suite 631 OK; FreeCAD suite 240 OK. The parent re-ran both.
- **Note:** `composer.size_label` (attachment chips) is still 1024-based with KB/MB labels. It is outside this pass and left unchanged.
