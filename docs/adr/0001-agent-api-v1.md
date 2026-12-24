---
title: 0001 — AGENT_API v1, the workbench adapter contract
owner: sclMAX
sources:
  - freecad/maxfcagent/adapters.py
  - freecad/maxfcagent/schema.py
verified: e2ad000
status: current
---

# ADR 0001: AGENT_API v1, the workbench adapter contract

Status: accepted (Phase 1, S11). Applies to MaxFCAgent 0.0.x and FreeCAD 26.3+.

## Context

MaxFCAgent exposes FreeCAD to any agent as a registry of typed tools (`find`, `call`, `batch`). It covers core
PartDesign modelling. Workbenches such as MaxProFrame have their own objects (profiles, trims, holes) that the core
cannot model or explain. Agents need those objects as tools with the same guarantees as the core tools:

- schema validation before anything runs;
- one transaction and one undo step per call;
- a recompute, then verification and the shared-editing context in the result.

A workbench must be able to opt in without depending on MaxFCAgent. It also has to keep working when MaxFCAgent is
not installed, and the other way round. A broken workbench adapter must never break the core.

## Decision

A workbench opts in with one module, `freecad/<wb>/agent_tools.py`, inside its `freecad.<wb>` namespace package.
The module imports nothing from MaxFCAgent. It holds plain data and plain functions.

### Module contract

| Name | Required | Value |
|---|---|---|
| `AGENT_API` | yes | The integer `1`. |
| `TOOLS` | yes | A list of tool entries (below). It may be empty. |
| `describe` | no | `describe(obj, sub=None, *, doc=None) -> dict`, see [describe](#describe). |
| `SKILL` | no | A markdown file path, relative to the package directory (for example `"skills/frames.md"`). |

A tool entry is a dict with exactly these keys:

| Key | Required | Value |
|---|---|---|
| `id` | yes | Dotted lowercase name, `[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*`, unique in the module. Registered as `<wb>.<id>`. |
| `doc` | yes | Non-empty string. What the tool does, units, and how to pick its references. `find` searches it. |
| `input` | yes | A JSON schema of `"type": "object"`, in the subset of `freecad/maxfcagent/schema.py`: `type` (a name or a list of names from `object`, `array`, `string`, `boolean`, `integer`, `number`, `null`), `properties`, `required`, `items`, `enum`, `minimum`, `maximum`, `additionalProperties` (bool or schema). Other keywords, such as `description`, are documentation only. The property names `document`, `doc` and `warnings` are reserved for the core. |
| `fn` | yes | `"module:function"`. `module` is a dotted path relative to the workbench package (`"agent_tools:make_profile"` is `freecad.<wb>.agent_tools.make_profile`). |
| `mutating` | no | Bool, default `true`. A mutating tool runs inside a transaction; a read-only one runs as is. |
| `example` | no | A params dict that must validate against `input`. It is appended to the doc that `find` shows. |

Any other key, or a wrong type, makes the adapter invalid. New keys need a new `AGENT_API` version.

### Calling convention

The core validates the params against `input` before it calls anything. It then calls
`function(**params, doc=<document>, warnings=<list>)`:

- Every param is a keyword argument with its plain JSON value. Objects are passed as their Name or Label strings
  and sub-elements as strings such as `"Edge3"`. The function resolves references itself, in `doc`.
- `doc=` is passed only when the function accepts a `doc` parameter (or `**kwargs`). Then the core adds an optional
  `document` param (name or label, default: the active document) to the tool's schema. It resolves that param to
  the `App.Document` and passes it as `doc`. A function without `doc` always works on the active document.
- `warnings=` is passed only when the function accepts it. It is an empty list. Strings the function appends to it
  are returned as the result's `"warnings"`.

The function must not open, commit or abort transactions, and must not recompute. For a mutating tool, the core does
all of this:

1. It opens one transaction on the target document.
2. It calls the function.
3. It recomputes and commits. If anything raised, it aborts the transaction instead.
4. It adds `verification` (recompute status, invalid objects, solved sketches), `revision` and
   `user_changes_since_last_call` to the result.

Inside `batch`, adapter tools are steps like any other: one transaction for the whole batch, and a recompute before
each step that follows a mutating step.

The function must not import or start any GUI code. Discovery imports `agent_tools` only, and never the package's
`init_gui.py`. A `fn` module other than `agent_tools` is imported at discovery to check that it resolves. Put the
tool functions in `agent_tools` as thin wrappers, and import heavy modules inside the function bodies.

### Results

A function returns a dict, preferably of JSON values. The core converts what it can, recursively through dicts,
lists and tuples:

| Value | Becomes |
|---|---|
| `App.DocumentObject` | `{"name": Name, "label": Label}` |
| `App.Vector` | `[x, y, z]` in mm |
| `App.Placement` | `{"position": [x, y, z], "axis": [x, y, z], "angle": degrees}` |
| `App.Units.Quantity` | its value in internal units (mm, degrees) |
| tuple | list |

Any other non-JSON value, or a dict key that is not a string, fails the call with `execution_error`. A mutating call
that fails this way is rolled back. A result that is not a dict is returned as `{"result": value}`.

Every name an adapter returns must be accepted as is by the tools that take references, its own and the core's.

### Errors

| The function raises | The agent gets |
|---|---|
| `ValueError` (and subclasses) | `invalid_params`, with the message `"<wb>.<id>: <exception message>"`. |
| anything else | `execution_error`, with the message `"<wb>.<id> failed: <ExceptionType>: <message>"`. |

`ValueError` covers bad values and references that do not resolve (unknown object, missing edge, unknown catalog
size). The core cannot tell these two apart without importing adapter code, so they share one code. The message must
say which param is wrong and list the valid options or the closest ones, for example:
`"edges[0]: Sketch has no Edge9; valid: Edge1..Edge4"`.

Schema errors are `invalid_params` too, and are raised before the function runs. Every failed mutating call leaves
the document unchanged.

### describe

The core tool `describe {object, sub?, document?}` resolves `object` by name or label. The adapter that owns the
object answers. The owner is the adapter whose package `freecad.<wb>` contains the module of the object's Proxy:
`obj.Proxy.__module__`, or the module of the Proxy's class. The core calls `describe(obj)`, or `describe(obj, sub)`
with `sub` passed through unchanged, plus `doc=` when accepted. It converts the dict as it converts tool results,
maps errors as for tools, and adds `"describer": "<wb>"`.

Any other object gets the core's generic description (`"describer": "core"`), in global coordinates:

- `name`, `label`, `type`;
- `valid`, `state`, and `status` when invalid;
- `placement` (global) and `bbox` (global);
- `body` and `part`: the containing PartDesign Body and App::Part, or null.

A `sub` (`FaceN`, `EdgeN`, `VertexN`) adds `element`:

- a face gives its surface type, area, centre, and normal (planar) or axis and radius;
- an edge gives its curve type, length, start and end points, and radius, centre and axis for circles;
- a vertex gives its point.

Every reference in a describe result is a Name that the core tools accept, or `{name, label}` from the conversion.

### SKILL

`SKILL` is a markdown file for agents. It may start with frontmatter, as the core skills do:

```markdown
---
name: <skill name>
description: "Trigger: <when to load it>. <what it teaches>"
---
```

Its `description` is the skill's one-line summary; without frontmatter, the first non-heading line is. The core
tool `skill_reference` lists it under the workbench name with that summary and returns its markdown on request. The
core's own skills live in `freecad/maxfcagent/skills/`. Their fenced `json` blocks are `batch` calls, and the core
test suite runs them. The index of the core skills (name and description, and how to load one with
`skill_reference`) is told to agents in the chat's agent context and in the MCP server's `initialize`
`instructions`; adapter skills appear in `skill_reference`'s list.

### Discovery and versioning

When the core builds its registry, it scans the directories of the `freecad` namespace package (`freecad.__path__`)
for `<wb>/agent_tools.py`, in path order. It skips `maxfcagent`, and when two directories have the same package name,
the first one wins. It imports `freecad.<wb>.agent_tools` and validates the whole module:

- `AGENT_API`;
- every tool entry, its schema, its example, and its `fn`;
- `describe`, which must be callable;
- `SKILL`, which must be an existing file.

An adapter loads completely or not at all. The core skips an adapter and reports the reason when:

- the import raises;
- `AGENT_API` is missing, or is a version other than 1;
- an entry is invalid or `fn` does not resolve;
- a tool id is already registered.

Neither the registry nor the other adapters are affected. The core tool `adapters.list` returns
`{"loaded": [{name, module, tools, describe, skill}], "skipped": [{name, module, reason}]}`.

`AGENT_API` changes only when the contract changes incompatibly. A future core may support several versions. An
adapter can then export the newest version it supports, and a newer adapter can be installed alongside an older
core: that core skips it and reports the version.

### Example: MaxProFrame

MaxProFrame's factories already take object references, `doc=` and `warnings=`, raise `ValueError` with the valid
options, and neither recompute nor open transactions. Its adapter only translates JSON into those calls:

```python
# freecad/maxproframe/agent_tools.py -- does not import MaxFCAgent
AGENT_API = 1
SKILL = "skills/agent.md"

TOOLS = [
    {
        "id": "profile.create",
        "doc": "Create one profile per edge of a sketch or wire, from the catalog family and size. "
        "Units: mm, degrees. Use maxproframe.catalog.find to list families and sizes.",
        "input": {
            "type": "object",
            "additionalProperties": False,
            "required": ["edges", "family", "size"],
            "properties": {
                "edges": {
                    "type": "array",
                    "description": "Path edges: {object, subs}; empty subs means every edge of a path object.",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["object"],
                        "properties": {"object": {"type": "string"}, "subs": {"type": "array", "items": {"type": "string"}}},
                    },
                },
                "family": {"type": "string"},
                "size": {"type": "string"},
                "rotation": {"type": "number"},
            },
        },
        "fn": "agent_tools:create_profiles",
        "example": {"edges": [{"object": "Sketch", "subs": ["Edge1"]}], "family": "Square Hollow", "size": "40x40x2"},
    },
]


def create_profiles(edges, family, size, rotation=0.0, doc=None, warnings=None):
    from .profile_factory import make_profile  # imported on the first call, not at discovery

    refs = [(e["object"], e.get("subs", [])) for e in edges]  # the factory resolves Names in doc
    profiles = make_profile(refs, family, size, rotation=rotation, doc=doc, warnings=warnings)
    return {"profiles": profiles}  # DocumentObjects become {name, label}


def describe(obj, subelement=None, *, doc=None):
    from .describe import describe as frame_describe

    return frame_describe(obj, subelement, doc=doc)
```

The agent calls `maxproframe.profile.create` and gets one undo step:

```json
{"profiles": [{"name": "Profile", "label": "Profile"}], "verification": {"recompute": "ok", "invalid_objects": [], "sketches": []},
 "revision": 12, "user_changes_since_last_call": []}
```

It can then call `describe {object: "Profile", sub: "Face3"}`, and MaxProFrame's describe answers.

## Consequences

- Workbenches publish agent tools without a dependency on MaxFCAgent, and their tools get validation, undo,
  verification and context for free.
- The core owns the transaction, so a whole agent turn (`batch`) is one undo step even when it mixes core and adapter
  tools. A workbench function that opens its own transaction breaks this, and the contract forbids it.
  In the chat (Phase 3, S7 in `odd/tasks/phase3-acp-chat.md`), a whole chat turn is undone together by the
  "↶ undo" link under the last reply (`turns.py`), which counts the turn's undo steps without changing the executor
  and raises each document's undo limit during the turn, so a turn of any length is undone whole.
- `ValueError` gives one error code for both bad values and bad references. Agents read the message, which names the
  param and the valid options. A workbench that needs `bad_reference` needs a v2 contract.
- Discovery runs adapter code (the `agent_tools` import and `fn` modules) when the registry is built, in FreeCAD's
  process. A slow import slows `build_registry`. Adapters keep heavy imports inside their functions.
- Validation is strict and all-or-nothing, so typos such as `mutable` surface in `adapters.list` instead of
  silently changing behaviour.
- Skill examples are executable, so the core's CI catches skills that no longer match the tools.

## Alternatives considered

- **Adapters import MaxFCAgent and call `registry.register`.** This gives full access to `ToolError` codes. It was
  rejected: it couples every workbench to a MaxFCAgent version, breaks the workbench when MaxFCAgent is missing, and
  lets an adapter bypass the executor.
- **FreeCAD entry points or `package.xml` metadata for discovery.** FreeCAD addons are not installed with pip, so
  entry points do not exist for them. Reading `package.xml` would add a second file to keep in sync. A fixed module
  name in the namespace package needs nothing else.
- **The adapter function receives `params` as one dict.** This is closer to the core's internal tools. Keyword
  arguments map directly onto existing factory signatures such as `make_profile(edges, family, size, *, doc,
  warnings)`, and Python itself rejects unknown names.
- **The core resolves references declared in the schema (for example `"format": "object"`).** This is not in the
  schema subset, and workbenches need their own lookups anyway (link paths, labels, sub-element paths). It may come
  in a later version.
- **Map `LookupError` to `bad_reference`.** A plain `KeyError` or `IndexError` from an adapter bug would then look
  like the agent's mistake. One clear mapping (`ValueError` to `invalid_params`) is safer.
- **Load valid tools of a partly broken adapter.** It would make the visible tool set depend on which entries
  happen to be valid. All-or-nothing with a reason is easier to diagnose.
