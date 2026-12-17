# Wave 1: PartDesign + Sketcher, exhaustive

Wave 1 of `odd/tasks/workbench-coverage.md` covers every PartDesign and Sketcher feature of FreeCAD 26.3 with MaxFCAgent tools. It starts with what organic shapes need: revolution, groove, loft, pipe (sweep) and B-spline curves. Branch `feat/wave1-partdesign-sketcher` starts from `main` at `89b5c45`; each slice of about 400 lines is its own commit and PR.

## Specs

S1. **Verbatim, from the chat agent (2026-12-16):** "Te soy 100% honesto con lo técnico: con las herramientas que tengo expuestas en maxfcagent hoy (solo pad, pocket, fillet, chamfer y sketches de líneas/arcos/círculos — sin Revolution, AdditiveLoft, AdditivePipe/Sweep, ni B-Splines/superficies), no se puede modelar una forma realmente orgánica ni realista (curvatura natural, asimetrías suaves, transición anatómica continua)." The user's reply, verbatim: "anotalo para encararlo mañana".

S2. **Verbatim user decisions (`workbench-coverage.md` S3):**
- The scope is "Exhaustivo": every PartDesign and Sketcher command of 26.3 is covered before wave 2.
- Wave 1 started with "vamos con eso", in reply to "Lo que sigue es la ola 1, PartDesign + Sketcher, que empieza por revolución, loft, barrido y B-splines para las piezas orgánicas."

S3. **Organic slice.** The agent must be able to:
- **Revolve and groove:** revolve a sketch into a solid (`partdesign.revolution`) and cut by revolving (`partdesign.groove`), about a sketch axis, a body origin axis or an edge, with an angle, symmetric or reversed.
- **Loft:** loft through two or more sketches at different heights, additively and subtractively (`partdesign.loft`), with ruled or smooth sections, open or closed.
- **Pipe:** sweep a profile along a path, additively and subtractively (`partdesign.pipe`), with the path given as a sketch or edges, and a transition and orientation mode.
- **Curves in `sketch.create`:** draw smooth curves with B-splines, through control points or interpolated through points, open or periodic, plus ellipses, points and construction geometry, so profiles and paths can be smooth.

These follow the same contract as the existing tools:
- Each call is one transaction.
- Results are checked against the shape: a feature that produces no valid solid is an error that tells the agent how to fix the call.
- Refs and maps are returned as `pad` and `sketch.create` return them.
- Each tool has a `describe` entry and an example.

S4. **Exhaustive remainder.** Every other PartDesign and Sketcher command from the T1 inventory becomes a later task of this wave, sliced into PRs.

S5. **Skill.** `skills/partdesign.md` teaches the organic workflow: offset sketches, then a loft or pipe with B-splines, then fillets. It ends with a real try from the chat.

## Tasks

| Task | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2, S4 | Read-only explorer: inventory the PartDesign and Sketcher commands of 26.3; the result goes into the Log | |
| T2 | S3 (revolution, groove, loft, pipe) | Worker A, test-first | |
| T3 | S3 (sketch curves) | Worker B, test-first | |
| T4 | S5 | Inline: skill, GUI check, chat try | |
| T5+ | S4 | Planned from T1 | |

## Log

L1: The user: "vamos con eso".
- Context: `sketch.create` already supports `offset` on an origin plane, so lofts can use offset sketches.
- Today `partdesign.*` has body, pad, pocket, fillet, chamfer, linear_pattern and polar_pattern.
- Today `sketch.create` has line, circle, arc and rectangle, plus 15 constraint types and lock.
