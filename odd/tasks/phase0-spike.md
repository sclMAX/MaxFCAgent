# Phase 0 spike: FreeCAD tool registry over MCP

Find out, as cheaply as possible, whether an external agent (Claude Code) can model acceptable parts in FreeCAD through a small typed tool registry exposed over MCP.
This is the riskiest assumption of MaxFCAgent. If the spike fails, the project is rethought before any chat UI is built.

## Specs

S1. Scope as approved by the user ("dale"): "Registro mínimo + MCP + ~5 herramientas de Sketcher/PartDesign + captura, manejado desde Claude Code externo".

S2. Exit criterion, verbatim: "El modelo construye 3 piezas de referencia aceptables". "Acceptable" is checked by a deterministic geometry checker (volume, bounding box, solid count, validity) against the reference parts in S9, plus a screenshot for the human.

S3. Agnostic: "que sea los mas agnostico y escalable posible".
- The registry lives inside FreeCAD and knows nothing about any model or agent.
- The MCP server is a separate host-Python process that uses the stdlib only, so any MCP client (Claude Code, Codex, Gemini, agy) can use it.
- The FreeCAD-side code uses only FreeCAD, its bundled Python stdlib and Qt via FreeCAD's `PySide` shim. No pip dependencies on either side.

S4. FreeCAD version: "La ultima release en adelante 26.3". Code targets FreeCAD 26.3+ (`AttachmentSupport`, not the old `Support`). Tests run on the 26.3 binary agreed with the MaxProFrame session.

S5. License: LGPL ("SI"). LGPL-3.0-only, the same as MaxProFrame.

S6. "Solidcraft solo como inspiracion": no SolidCraft code is copied. Ideas reused: a single command registry, `find_commands` + `call_command` with schema validation before execution, results that carry verification, a per-launch token on loopback.

S7. Tool registry (FreeCAD side, package `freecad/maxfcagent/`).
- A tool has an `id` (dotted, e.g. `partdesign.pad`), a `doc`, an `input` JSON schema (subset: type, properties, required, items, enum, minimum, maximum, additionalProperties) and a Python function.
- `find(query, limit)` ranks tools by matching tokens in id, doc and parameter names. It returns `{id, doc, input}`.
- `call(id, params)` validates `params` against the schema first. On mismatch it returns an error that names the offending field and runs nothing.
- Every mutating call runs inside one document transaction (`openTransaction`/`commitTransaction`; `abortTransaction` on exception), then recomputes. The result carries verification:
  - recompute status;
  - objects that are invalid or in error, with their status string;
  - for each sketch touched: DoF, conflicting, redundant and malformed constraints.
- Unknown tool ids and bad references (object or sub-element not found) return errors that list the valid options or the closest matches.
- Spike tools, at least:
  - `document.create`, `document.inspect` (tree with type, label, placement, bounding box, validity; sketches with DoF), `document.save`, `document.undo`;
  - `partdesign.body`;
  - `sketch.create`: on plane XY/XZ/YZ of a body, or attached to a face `{object, sub}`, with an optional offset. Geometry: line, circle, arc, rectangle helper. Constraints: coincident, horizontal, vertical, distance, distance_x, distance_y, radius, diameter, equal, parallel, perpendicular, tangent, symmetric, fix/lock;
  - `partdesign.pad` and `partdesign.pocket` (length, through-all, reversed, midplane);
  - `partdesign.fillet` and `partdesign.chamfer` on edges;
  - `shape.topology`: faces with surface type, normal, center, area; edges with curve type, length, endpoints, radius for circles. This lets the agent pick faces and edges by geometry;
  - `object.set` (numeric, bool or string property) and `object.delete`;
  - `selection.get`: object, sub-elements, picked points; GUI only, empty headless;
  - `view.screenshot`: iso/front/top/right/...; fit all; PNG returned as base64; GUI only, clear error headless.
- Documents created by the registry have undo enabled (`UndoMode = 1`).

S8. Bridge and MCP.
- The FreeCAD side listens on 127.0.0.1 on an ephemeral port and speaks JSON lines.
- On start it writes `{port, token, pid, version}` to `$XDG_RUNTIME_DIR/maxfcagent/bridge.json` (dir 0700, file 0600). Without `XDG_RUNTIME_DIR` it falls back to a per-user temp dir.
- Every request carries the token, compared with `hmac.compare_digest`. A wrong token gets an error and nothing runs.
- In the GUI, requests run on the Qt main thread, serialized in FIFO order. Headless (FreeCADCmd), the server runs in the main thread.
- The MCP server (`mcp/maxfcagent_mcp.py`, host `python3`, stdlib) speaks MCP stdio JSON-RPC 2.0 (`initialize`, `notifications/initialized`, `tools/list`, `tools/call`, `ping`) and forwards to the bridge. It exposes `find_commands`, `call_command`, `inspect_document` and `screenshot`. `screenshot` returns MCP image content.
- `--headless <FreeCADCmd>` makes the MCP server spawn its own headless FreeCAD bridge, with a private bridge file, for tests and evaluations without a GUI.

S9. Reference parts for S2 (dimensions in mm):
- P1, mounting plate: 100x60x8; four Ø6 through holes centred 10 from both edges at each corner; vertical corner edges filleted R5.
- P2, L-bracket: L profile with legs 50 (vertical) and 40 (horizontal), thickness 5, extruded 80; one Ø8 through hole centred on each leg face (at mid-length, centred on the leg); inner bend edge filleted R3.
- P3, flanged bushing: flange Ø60x8; hub Ø30, 25 tall on top of the flange; Ø16 bore through everything; four Ø6 holes on a Ø45 bolt circle through the flange.

S10. Resources: "coordinen el uso de recursos para no matar la pc si lanzan varias instancias de freecad".
- Every command that launches FreeCAD runs under `flock -w 1800 /run/user/1000/freecad-agents.lock nice -n 10 <command>`, held for the whole command.
- At most 2 FreeCAD processes run at a time.
- The lock is never held while idle or waiting for the user.
- The convention is shared with the MaxProFrame session.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 Repo scaffolding: git, LICENSE, README, package.xml, this document | S4-S6 | inline | |
| T2 Registry + executor + core tools, headless tests under FreeCADCmd | S3, S4, S7, S10 | worker | |
| T3 MCP stdio server (host python) + tests against a fake bridge | S3, S8 | worker | |
| T4 Bridge (token file, Qt dispatch, headless mode) + GUI command + dev launcher + e2e MCP to headless FreeCAD test | S8, S10 | worker | |
| T5 Evaluation: reference-part checker, Claude Code runs for P1-P3, results report | S2, S9, S10 | inline/worker | |

## Log

L1 (user, original request): "Quiero analizar y hablar la posibilidad de crear un Agente (un chat) para freecad que permita conectar modelos como claude, codex, gemini, etc. y permita que el agente maneje freecad y sus workbench para dibujar, que el usuario puede modificar lo que hizo el agente y vicebersa, tener la posibilidad de seleccionar cosas y que el agente sepa que es lo que esta seleccionado, poder hacer anotaciones en pantalla (dibujos a mano alsada) para explicar al agente por ejemplo que quiero modificar y como, poder adjuntar pdfs con planos, pegar capturas de pantalla, etc."

L2 (user): "recapitulemos como seria la forma optima de encarar este proyecto, para que sea los mas agnostico y escalable posible?" The answer was the layered plan with phases 0-5 (Engram #9077).

L3 (user decisions): "La ultima release en adelante 26.3" / "SI" (LGPL) / "Solidcraft solo como inspiracion".

L4 (user): "dale" (start Phase 0).

L5 (user): "lo que si coordinen el uso de recursos para no matar la pc si lanzan varias instancias de freecad". The flock convention was sent to the MaxProFrame session; its confirmation and the 26.3 binary path are pending.

L6: License version chosen as LGPL-3.0-only to match MaxProFrame (`package.xml`, `LICENSE-Code`).
