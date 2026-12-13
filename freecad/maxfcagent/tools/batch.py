# SPDX-License-Identifier: LGPL-3.0-only
"""batch: several tool calls as one transaction and one undo step (S9)."""

from .. import executor, refs
from ..errors import INVALID_PARAMS, ToolError
from ..registry import failure
from .document import DOCUMENT_PARAM

# Tools whose effect the batch transaction cannot roll back (or a nested batch).
_NOT_IN_BATCH = {
    "batch": "batch cannot be nested",
    "document.create": "document.create cannot run inside a batch",
    "document.save": "document.save cannot run inside a batch",
    "document.undo": "document.undo cannot run inside a batch",
}


def _step_error(index, command, err, ran):
    outcome = "the batch was rolled back" if ran else "nothing ran"
    return ToolError(
        err.code,
        "steps[%d] (%s): %s; %s" % (index, command, err.message, outcome),
        {"step": index, "command": command, "details": err.details},
    )


def _prepare(registry, doc, steps):
    """Every step's tool and validated params, before anything runs."""
    prepared = []
    for index, step in enumerate(steps):
        command = step["command"]
        try:
            if command in _NOT_IN_BATCH:
                raise ToolError(INVALID_PARAMS, _NOT_IN_BATCH[command], {"path": "params.steps[%d].command" % index})
            tool, params = registry.resolve(command, dict(step.get("params", {})))
            if "document" in tool.input.get("properties", {}):
                if refs.find_document(params.setdefault("document", doc.Name)) is not doc:
                    raise ToolError(
                        INVALID_PARAMS,
                        "params.document: every step must work on the batch document %r" % doc.Name,
                        {"path": "params.document"},
                    )
        except ToolError as err:
            raise _step_error(index, command, err, ran=False) from err
        prepared.append((tool, params))
    return prepared


def make_batch(registry):
    def batch(params):
        doc = refs.find_document(params.get("document"))
        prepared = _prepare(registry, doc, params["steps"])

        def run_steps(tx):
            results = []
            for index, (tool, step_params) in enumerate(prepared):
                if index and prepared[index - 1][0].mutating:
                    tx.recompute()  # later steps may use the geometry of earlier ones
                try:
                    results.append(tool.func(step_params))
                except ToolError as err:
                    raise _step_error(index, tool.id, err, ran=True) from err
                except Exception as exc:
                    raise _step_error(index, tool.id, failure(tool.id, exc), ran=True) from exc
            return {"steps": results}

        return executor.run_transaction(doc, "batch", run_steps)

    return batch


def register(registry):
    registry.register(
        "batch",
        "Run several tool calls in order as ONE transaction and ONE undo step, then one recompute and one "
        "verification. Every step is validated before any runs; if a step fails, the whole batch is rolled back "
        "and the error names the step index. Steps may use objects and geometry made by earlier steps. Not "
        "allowed inside: batch, document.create, document.save, document.undo.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["steps"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "steps": {
                    "type": "array",
                    "description": "Tool calls in order; a step without document works on the batch document.",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["command"],
                        "properties": {
                            "command": {"type": "string", "description": "Tool id, e.g. partdesign.pad."},
                            "params": {"type": "object", "description": "The tool's params."},
                        },
                    },
                },
            },
        },
        make_batch(registry),
    )
