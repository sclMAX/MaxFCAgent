---
title: Phase 0 evaluation
owner: sclMAX
sources:
verified: 443fd17
status: current
---

# Phase 0 evaluation: Claude Code builds the S9 reference parts over MCP

Task T5 of `odd/tasks/phase0-spike.md` (S2, S9, S10). Run on 2026-12-12 on branch `feat/phase0-spike`.

## Setup

- **Agent:** Claude Code 2.1.346 in print mode, with the user's default model. The model was `claude-opus-5-5` in all three runs, according to the stream-json `init` event.
- **Tools the agent had:** only our MCP server: `find_commands`, `call_command`, `inspect_document` and `screenshot`. The `init` event lists exactly these four. The flags were:
  - `--strict-mcp-config` with a config that holds only `maxfcagent --headless tools/freecadcmd-locked`;
  - `--tools ""`, which removes every built-in tool (Bash, Edit, Write, Read, ...);
  - `--allowedTools mcp__maxfcagent`.
- **Run directory:** each run had its own fresh cwd under `.eval/<run-id>/`, which is gitignored.
- **Prompt:** the same template for every part (`tools/eval_prompts.json`): the S9 description word for word, then "Dimensions in mm." and the fixed instruction to build with the maxfcagent tools, verify with inspect_document, and save to `.eval/<run-id>/part.FCStd`. The prompt names no other tool and no FreeCAD API.
- **Driver:** `python3 tools/run_eval.py <part>`. For each run it:
  1. waits until the S10 lock is free;
  2. runs `timeout 1500 claude -p ...`;
  3. checks that no FreeCAD process from this checkout is left;
  4. runs the checker;
  5. writes `summary.json` from the transcript.
- **Checker:** `tools/freecadcmd-locked tools/check_part.py <P1|P2|P3> <file.FCStd>`. It takes the shape of the single PartDesign Body (the Tip) and checks:
  - the shape is valid and has exactly 1 solid;
  - the volume is within 0.5 %;
  - the sorted bounding box is within 0.1 mm;
  - the cylinders: there are at least N distinct axes of each required radius;
  - for P3 only, the bolt-circle radius of the holes (22.5 ± 0.05 from the bore axis).
- **Budget:** 3 Claude runs, one per part. No reruns. No run had to wait for the lock, and no FreeCAD process was left over after any run.

## Results

| Part | Verdict | Failing checks | Tool calls | Errors (by code) | Wall time | Cost (USD) | Model |
|---|---|---|---|---|---|---|---|
| P1 mounting plate | **pass** | none | 11 | 0 | 29.5 s | 0.51 | claude-opus-5-5 |
| P2 L-bracket | **pass** | none | 14 | 0 | 35.7 s | 0.56 | claude-opus-5-5 |
| P3 flanged bushing | **pass** | none | 12 | 1 (`invalid_params`: 1) | 35.2 s | 0.48 | claude-opus-5-5 |

The tool-call counts include every MCP call: `find_commands`, `call_command` and `inspect_document`. The cost and time come from the stream-json `result` event and the driver's wall clock.

The checker's actual values:

| Part | Volume (expected / actual) | Sorted bbox | Cylinder axes by radius |
|---|---|---|---|
| P1 | 46923.54 / 46923.54 | [8, 60, 100] | R3: 4, R5: 4 |
| P2 | 33651.86 / 33651.86 | [40, 50, 80] | R4: 2, R3: 1 |
| P3 | 32751.10 / 32751.10 | [33, 60, 60] | R8: 1, R3: 4, R30: 1, R15: 1; bolt circle [22.5, 22.5, 22.5, 22.5] |

The transcripts are not committed. They are in:

- `.eval/P1-20261212-210101/`
- `.eval/P2-20261212-210142/`
- `.eval/P3-20261212-210224/`

Each directory has `transcript.jsonl`, `stderr.log` (empty in all three runs), `summary.json`, `mcp.json`, `command.json` and `part.FCStd`.

## What happened

All three runs followed the same pattern:

1. One broad `find_commands` query, which returned the whole catalogue.
2. `document.create` and then `partdesign.body`.
3. Fully constrained sketches (every sketch at 0 DoF).
4. Pad and pocket.
5. `shape.topology` to pick the edges to fillet.
6. `inspect_document`, with the agent comparing the volume against its own hand calculation.
7. `document.save`.

No run used `screenshot`: it is headless, and the agent said "I didn't take a screenshot".

**P1.** The agent padded the plate, read the topology, filleted `Edge1, Edge2, Edge5, Edge8`, then pocketed four circles sketched on XY at offset 8, at (10,10), (90,10), (90,50) and (10,50). It made no errors.

```text
CALL call_command {"command": "shape.topology", "params": {"object": "Pad"}}
TEXT Plate padded (100×60×8). Now filleting the four vertical edges (Edge1, 2, 5, 8), then the holes.
CALL call_command {"command": "partdesign.fillet", "params": {"object": "Pad", "edges": ["Edge1", "Edge2", "Edge5", "Edge8"], "radius": 5}}
  -> {"name": "Fillet", ..., "verification": {"recompute": "ok", "invalid_objects": [], "sketches": []}}
```

**P2.** The agent drew the L profile from 6 lines on XY and padded it 80 along Z. It found the bend edge in the topology ("Edge8 at x=5, y=5") and filleted it R3. It then cut each hole with a through-all, midplane pocket from a sketch on an origin plane. It made no errors.

It also stated an interpretation of the spec on its own: "I read 'centred on the leg' as the middle of each leg's full outside length (25 of 50, 20 of 40)". The other reading is the centre of the flat inner face, which the bend and fillet shorten. S9 allows both readings.

```text
CALL call_command {"command": "sketch.create", "params": {"plane": "YZ", "geometry": [{"type": "circle", "center": [25, 40], "radius": 4}], "constraints": [{"type": "diameter", "geo1": 0, "value": 8}, ...]}}
CALL call_command {"command": "partdesign.pocket", "params": {"sketch": "Sketch001", "through_all": true, "midplane": true}}
```

**P3.** The agent built the part as two ring pads, Ø60/Ø16 × 8 and then Ø30/Ø16 × 25 at offset 8, so the bore came from both sketches. It then cut the four Ø6 holes on ±22.5 X/Y with a reversed 8 mm pocket from z=0.

The one error came from the hole sketch. The agent tried to put each hole centre on an origin axis with `coincident` and `pos2: "edge"`, which is point-on-object. The registry rejected it with a misleading message: it says `pos2` "is required" even though the agent passed `"edge"`. The agent recovered on the next call by locking the centres instead. In its summary it reported the trade-off: "changing the bolt circle diameter later means moving each hole by hand".

It had also searched for a pattern tool ("polar pattern" in its `find_commands` query), which does not exist, so it placed the four circles by hand.

```text
CALL call_command {"command": "sketch.create", "params": {... {"type": "coincident", "geo1": 0, "pos1": "center", "geo2": -1, "pos2": "edge"}, ...}}
  -> isError {"code": "invalid_params", "message": "params.constraints[4].pos2: is required for coincident (forms: geo1+pos1+geo2+pos2)", "details": {"path": "params.constraints[4].pos2"}}
CALL call_command {"command": "sketch.create", "params": {... {"type": "lock", "geo1": 0, "pos1": "center"}, ...}}
  -> {"name": "Sketch002", ...}
```

## Checker notes

- **A single missing Ø6 hole on P1 passes the volume check.** It removes 226 mm³, which is 0.48 % of 46923.54 and so inside the 0.5 % tolerance. Only the R3 axis count catches it. `tests/freecad/test_check_part.py::test_p1_missing_a_hole_fails_hole_count` pins this.
- **The checker does not check hole positions on P1 and P2.** It counts the holes and their radii, but checks no position. P3's bolt circle is the only position it checks. The positions in this report come from the transcripts (P1: exact corner offsets of 10; P2: 25 / 20 and 40, per the agent's stated reading).
- **The expected values match the task's derivation.** The one difference is P3: 10425π = 32751.10, not 32751.11. This is rounding only and changes no verdict.
- **The checker tests pass under FreeCADCmd 26.3 with the lock** (`tools/freecadcmd-locked tests/freecad/run_tests.py`). They build known-good P1, P2 and P3 through `build_registry().call(...)` and check that each passes. They also check that these cases fail on the right check:
  - P1 with a hole missing fails `radius_3`;
  - P1 with no holes fails through `run()`;
  - P3 with holes on a Ø40 circle fails only `bolt_circle`;
  - a missing file fails `file`.

## Suggested registry and tool fixes (not implemented)

1. `sketch.create`: support point-on-object, the point-on-axis or point-on-edge that the agent asked for in P3. Either add a `point_on_object` constraint, or map `coincident` with `pos2: "edge"` to Sketcher `PointOnObject`.
2. `sketch.create`: when a position is given as `"edge"` but the constraint form needs a point, say so ("pos2 \"edge\" is not valid for coincident; use start/end/center"). The current message claims the field is missing, because `build_constraints` drops `"edge"` values before matching forms (`freecad/maxfcagent/tools/sketch.py`, `given = {...}`).
3. Add `partdesign.polar_pattern` and `partdesign.linear_pattern`. The agent searched for a polar pattern in P3, and the patterns keep bolt circles parametric.
4. Headless screenshot: S2 wants a screenshot for the human, but headless `view.screenshot` returns `gui_required`. Add an evaluation path that renders the saved parts in a GUI session, or an offscreen render.
5. Checker (eval tooling, not the registry): add hole-position checks for P1 and P2 so they do not rely on transcript reading. For P2, S9 first has to say which "centred on the leg" is meant.

## Verdict against S2

S2: "El modelo construye 3 piezas de referencia aceptables". **The deterministic half is met.** Claude Code (claude-opus-5-5) built all three S9 parts using only our four MCP tools:

- **First try:** one run per part, no reruns.
- **Checker:** every check passed: volume, bounding box, solid count, validity, the required radii, and the P3 bolt circle.
- **Effort and cost:** 11 to 14 tool calls, about 30 to 36 s, and about USD 0.48 to 0.56 per part.
- **Errors:** one recoverable parameter error in total.

So the riskiest assumption holds for these parts. An agent with no knowledge of FreeCAD beyond the registry can model them.

**Still open:**

- **Screenshot for the human.** S2 also asks for a screenshot for the human, and the headless runs could not produce one. A person still needs to open the three `part.FCStd` files, or render them in the GUI, before S2 counts as fully accepted.
- **Limits of the evidence.** The sample is one run per part on one model, so it says nothing about run-to-run variance or other MCP clients (S3).

## Phase 1 re-run (2026-12-13)

These are the same three prompts, run with the same driver, after the Phase 1 changes. The registry now has `batch`, the polar and linear patterns, `point_on_object` and the skill. The checker is stricter: it checks exact counts and the P1/P2 hole positions in the part's own frame. Each part got one run, all with claude-opus-5-5.

| Part | Verdict | Checks | Tool calls (Phase 0) | Errors | Wall time | Cost (USD) | Commands used |
|---|---|---|---|---|---|---|---|
| P1 | **pass** | 8/8 | 8 (11) | 0 | 50.8 s | 0.50 | document.create, batch, shape.topology, partdesign.fillet, document.save |
| P2 | **pass** | 8/8 | 8 (14) | 0 | 45.6 s | 0.53 | document.create, batch ×2, shape.topology ×2, document.save |
| P3 | **pass** | 10/10 | 5 (12) | 0 | 71.1 s | 0.42 | document.create, one batch (with point_on_object and partdesign.polar_pattern), document.save |

Compared with Phase 0:
- No regressions. All three parts pass the stricter checker, and no call returned an error.
- Fewer tool calls: the agent grouped each part's work into `batch` calls, so each part is a few undo steps.
- P3 now uses a parametric bolt circle (`point_on_object` + `partdesign.polar_pattern`) instead of four hand-placed holes, which was the trade-off the Phase 0 agent reported.
- Wall time rose (46-71 s vs 30-36 s), because batches do more work per call. Cost stayed about the same.
