---
title: Feature — workbench tools
owner: sclMAX
sources:
  - freecad/maxfcagent/tools/*.py
  - freecad/maxfcagent/skills/*.md
  - freecad/maxfcagent/skill_index.py
verified: e2ad000
status: current
---

# Workbench tools

The core tools that let an agent model with FreeCAD's built-in workbenches, and the skill guides that teach it how. A tool is a function with a JSON schema; the [tool registry](../tool-registry/README.md) finds, validates and runs it. Third-party workbenches do not add modules here: they use [workbench adapters](../workbench-adapters/README.md).

Main uses:

- model, draw, machine, analyse and exchange files through typed calls instead of Python code;
- read a guide for the task first, with `skill_reference`.

Every tool, its parameters and whether it changes the document: [tool catalog](../../api/tools.md) (generated).

## Components (C4 level 3)

```mermaid
flowchart LR
    build["build_registry<br/><i>tools/__init__.py</i>"]
    subgraph wb["One workbench area"]
        mods["Tool modules<br/><i>tools/&lt;area&gt;_*.py</i>"]
        common["Area helpers<br/><i>*_common.py</i>"]
    end
    subgraph shared["Shared rules"]
        refs["refs.py<br/><i>find objects and elements</i>"]
        limits["limits.py<br/><i>size of one call</i>"]
        safe["safe_write.py<br/><i>file exports</i>"]
        policy["path_policy.py<br/><i>allowed folders</i>"]
    end
    guides["Skill guides<br/><i>skills/*.md</i>"]
    skill["skill_reference<br/><i>tools/skills.py</i>"]
    fc["FreeCAD 26.3 modules"]

    build -->|"register(registry)"| mods
    build --> skill
    mods --> common
    mods --> refs
    mods --> limits
    mods --> safe --> policy
    mods --> fc
    skill --> guides
```

| Component | Responsibility | Code |
|---|---|---|
| `build_registry` | Calls `register` of every tool module, then of the adapters, `describe` and `skill_reference` | `freecad/maxfcagent/tools/__init__.py` |
| Tool modules | One group of tools each: schema, checks, the FreeCAD calls and the result | `freecad/maxfcagent/tools/` (table below) |
| `limits.py` | Upper bounds on what one call may ask for, with the measured cost of each | `freecad/maxfcagent/tools/limits.py` |
| `safe_write.py` | Path check and atomic write of exported files, see [flows](flows.md#file-export) | `freecad/maxfcagent/tools/safe_write.py` |
| `fem_run.py` | Solver processes that outlive one call, see [states](states.md) | `freecad/maxfcagent/tools/fem_run.py` |
| Skill index | Reads each guide's front matter; builds the index told to agents | `freecad/maxfcagent/skill_index.py` |
| `skill_reference` | Lists the guides, or returns one as Markdown | `freecad/maxfcagent/tools/skills.py` |

## Areas

Modules are in `freecad/maxfcagent/tools/`, guides in `freecad/maxfcagent/skills/` and records in `odd/tasks/`. Tools not named in the GUI column work headless.

| Area | Modules | Tool ids | Guide | Needs the GUI | Needs another program or module | Record |
|---|---|---|---|---|---|---|
| PartDesign | `partdesign.py`, `partdesign_*.py` | `partdesign.*` | `partdesign.md` | — | — | `wave1-partdesign-sketcher.md` |
| Sketcher | `sketch.py`, `sketch_edit.py`, `sketch_bspline.py` | `sketch.*` | `sketcher.md` | — | — | `wave1-partdesign-sketcher.md` |
| Spreadsheet | `spreadsheet.py`, `spreadsheet_*.py` | `spreadsheet.*` | `spreadsheet.md` | — | — | `wave2-spreadsheet.md` |
| VarSet and expressions | `varset.py`, `expressions.py` | `varset.*`, `expression.*` | `varset.md` | — | — | `wave2-spreadsheet.md` |
| Part | `part_*.py` | `part.*` | `part.md` | — | — | `wave3-part.md` |
| CAM | `cam_*.py` | `cam.*` | `cam.md` | — | — (bundled post-processors only) | `wave4-cam.md` |
| Measure | `measure.py` | `measure.*` | `measure.md` | — | — | `wave5-measure-material-io.md` |
| Material | `material.py` | `material.*` | `material.md` | `material.appearance` | — | `wave5-measure-material-io.md` |
| Import and export | `model_io.py` | `model.*` | `import-export.md` | glTF, both ways | — | `wave5-measure-material-io.md` |
| Mesh | `mesh.py` | `mesh.*` | `mesh.md` | — | `mesh.remesh_gmsh`: the `gmsh` program. `mesh.from_shape` with method `netgen`: a FreeCAD built with Netgen. `mesh.unwrap`, `mesh.unwrap_face`: FreeCAD's `flatmesh` module | `wave5-measure-material-io.md` |
| Assembly | `assembly.py`, `assembly_*.py` | `assembly.*` | `assembly.md` | exploded views and simulations (`assembly_motion.py`) | — | `wave6-assembly.md` |
| Draft | `draft_*.py` | `draft.*` | `draft.md` | `draft.layer_style`, `draft.style`, `draft.annotation_scale` | — | `wave7-draft.md` |
| Surface | `surface_*.py` | `surface.*` | `surface.md` | — | — | `wave8-surface.md` |
| BIM | `bim_*.py` | `bim.*` | `bim.md` | `bim.section_svg` with render `Solid` | IFC import and export: `ifcopenshell` in FreeCAD's Python | `wave9-bim.md` |
| FEM | `fem_*.py` | `fem.*` | `fem.md` | — | Solvers and meshers, below | `wave10-fem.md` |
| TechDraw | `techdraw.py`, `techdraw_export.py` | `techdraw.*` | `techdraw.md` | `techdraw.export` to PDF | — | `techdraw.md` |

Three small modules serve every area: `objects.py` (`object.set`, `object.delete`), `topology.py` (`shape.topology`) and `units.py` (quantities read from text). The order and scope of the waves are in [workbench-coverage.md](../../../odd/tasks/workbench-coverage.md).

### FEM programs

`fem_common.BINARIES` lists each program and what to install. `find_binary` looks in the FEM preferences, then in FreeCAD's `bin`, then on `PATH`. `fem.solvers` reports what each solver needs and what was found.

| Used for | Needs |
|---|---|
| CalculiX | `ccx` |
| Elmer | `ElmerGrid` and `ElmerSolver` |
| Z88 | `z88r` |
| Mystran | `mystran`, and the `pyNastran` and `hfcMystranNeuIn` modules in FreeCAD's Python |
| `fem.mesh_gmsh` | `gmsh` |
| `fem.mesh_netgen` with engine `python` | a Python interpreter that imports `netgen` |

CalculiX and Gmsh ship with FreeCAD (`odd/tasks/workbench-coverage.md`, L12).

## Skill guides

- A guide is one Markdown file per area. Its front matter has `name` (the file stem) and `description`, which starts with `Trigger:`.
- `skill_index.index_text` puts every description in one text for agents, so the agent knows which guide to read before it works.
- `skill_reference` without a name lists the guides, adapters' guides included; with a name it returns the Markdown.
- Each fenced `json` block in a guide is a `batch` call. `tests/freecad/test_skills.py` runs them, so a guide cannot drift from the tools.

## Conventions for a new tool

1. **Module.** Put it in `tools/<area>_<group>.py` with a `register(registry)` function, and add the module to `build_registry`. Its id is `<area>.<feature>`.
2. **Docstring.** Name the `odd/tasks` record, and write down what FreeCAD 26.3 was seen to do. `cam_ops_2d.py` and `surface_edit.py` are examples.
3. **Schema.** Use the subset in `schema.py`, with `additionalProperties: false`. End the tool's doc with an example; most modules use `_with_example` from `partdesign.py`.
4. **Transaction.** Register with `mutating=True` when the tool changes the document: the registry then gives it one undo step, a recompute and a verification. A tool that cannot be rolled back opens its own transaction and refuses to run inside another one, like `fem.solve`.
5. **References.** Resolve documents, objects and elements with `refs.find_document`, `refs.find_object` and `refs.subelement`. Their errors list the valid options.
6. **No silent results.** Refuse up front what FreeCAD would ignore, clamp or turn into an empty shape. Read values back when FreeCAD may change them.
7. **Size.** FreeCAD runs a call in its own thread and nothing can stop it. Give every count a limit in `limits.py`: a schema `maximum` when one number decides, `limits.within` when a product or ratio does. Write the measured cost beside it.
8. **Files.** Check a path to write with `safe_write.check_target` and write it with `safe_write.write_atomic`. Check a path to read with `path_policy.check(path, write=False)`. See [security](../../security.md).
9. **GUI.** Test `App.GuiUp`, refuse with `gui_required` before any change, and import GUI modules only inside that branch.
10. **External programs.** Find the program before any change, name what to install when it is missing, and give a synchronous run a timeout (`fem_mesh._TIMEOUT`, `mesh._GMSH_TIMEOUT`).
11. **User settings.** Read FreeCAD preferences without creating groups or writing values (`fem_common.py`, `bim_ifc.py`, `cam_common.py`).
12. **Tests.** Add `tests/freecad/test_<module>.py` on `DocTestCase` (`tests/freecad/_support.py`), which calls the tools through the registry. Add each new limit to `tests/freecad/test_limits.py`.
13. **Guide and catalog.** Update the area's guide, then regenerate the [tool catalog](../../api/tools.md).

How to run the tests: [README](../../../README.md).

## Depends on / used by

- Uses: [tool registry](../tool-registry/README.md) (validation, transactions, errors), `path_policy.py`, and FreeCAD's own workbench modules.
- Used by: every agent route, through the registry: [bridge and MCP](../bridge-mcp/README.md) and the [API agent](../api-agent/README.md).

## See also

[States](states.md) · [Flows](flows.md) · [Security](../../security.md) · [Annotations](../annotations/README.md)
