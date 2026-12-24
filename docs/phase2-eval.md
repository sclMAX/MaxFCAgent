---
title: Phase 2 evaluation
owner: sclMAX
sources:
verified: 1f224b4
status: current
---

# Phase 2 evaluation: MaxProFrame pilot (P4 welded frame)

Claude Code built a welded frame with mitered corners and its BOM through MaxProFrame's `agent_tools.py`, and the strict checker passed every run. That meets the Phase 2 exit criterion in odd/tasks/phase2-maxproframe.md S1, pending the user's visual check.

## Setup

- **FreeCAD:** 26.3, headless, through the MCP server's `--headless` mode and `tools/freecadcmd-locked`.
- **Adapter:** MaxProFrame `feat/headless-factories`, installed as a user Mod. Its adapter commit is `d4c1a4d`, plus `b4789b4`.
- **Agent:** Claude Code with `claude-opus-5-5`. It had only the maxfcagent MCP tools and none of the built-in tools.
- **Prompt (P4, plain language, no tool names):**
  > Welded rectangular frame: 600 x 400 mm measured on the centreline of the tubes, made of 40x40x3 square hollow tube, with all four corners mitered at 45°; then create its bill of materials and cut list.
- **Checker:** `tools/check_part.py P4`. It finds the pieces through MaxProFrame's describe hook and finds the sheets by their Length and Quantity titles. It checks:
  - 4 pieces;
  - one 45° ±0.1 miter at end A and at end B of each piece, with no unresolved treatment;
  - lengths {640, 640, 440, 440} ±0.05 mm;
  - BOM and cut-list rows that match those lengths.

## Results

| Run | Pass | Tool calls | Errors | Wall | Cost |
|---|---|---|---|---|---|
| P4-20261213-094437 | yes | 12 | 1 bad_reference | 62 s | USD 0.57 |
| P4-20261213-105605 | yes | 12 | 1 bad_reference | 32 s | USD 0.59 |
| P4-20261213-105644 | yes | 12 | 1 bad_reference | 31 s | USD 0.54 |

All three runs passed every check: file, maxproframe, describe, pieces, miters, lengths, bom and cut_list. No FreeCAD process was left running.

Two earlier attempts, at 09:46, never reached the model because they hit the Claude Code 5-hour quota. They are kept in `.eval/invalid/` and are not counted.

## What the agent did

All three runs took the same path:
1. `find_commands`.
2. `maxproframe.find_profiles` twice, to narrow the search down to `Square Hollow 40x3.0`.
3. `document.create`.
4. A **standalone** `sketch.create` (new in Phase 2, T2): a 600x400 rectangle on XY at document level, fully constrained.
5. `maxproframe.make_profile` on every edge.
6. One `batch` with the four `maxproframe.end_miter` calls, as one undo step.
7. `maxproframe.make_bom` with `cut_list: true`.
8. `inspect_document`, then `document.save`.

The only error, the same in every run, came from calling `inspect_document` before any document existed. The message says to call `document.create` first, and the agent did.

## Follow-ups

- `inspect_document` with no open document could return an empty listing instead of `bad_reference`. Every run hits this first error, although it costs nothing.
- The checker does not check the tube's family or wall thickness. A wrong width still fails `lengths`.
