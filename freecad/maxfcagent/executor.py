# SPDX-License-Identifier: LGPL-3.0-only
"""Run mutating tools as one undo step, recompute, and verify the result (S7, S9)."""

from . import context, refs


def run_mutating(title, func, params):
    """``func(params)`` inside one transaction of the target document.

    The transaction is aborted if ``func`` or the recompute raises, so a failed
    call leaves the document as it was. The result gets ``verification``,
    ``revision`` and ``user_changes_since_last_call``.
    """
    doc = refs.find_document(params.get("document"))
    return run_transaction(doc, title, lambda tx: func(params))


class Transaction:
    """The open transaction of ``run_transaction``; collects the sketches each recompute solves."""

    def __init__(self, doc):
        self.doc = doc
        self.sketches = []

    def recompute(self):
        # New or edited sketches are still marked Touched before the recompute.
        for obj in self.doc.Objects:
            if obj.isDerivedFrom(refs.SKETCH) and "Touched" in obj.State and obj.Name not in self.sketches:
                self.sketches.append(obj.Name)
        self.doc.recompute()


def run_transaction(doc, title, body):
    """``body(tx)`` and a recompute as one undo step of ``doc``, then verify.

    ``body`` may call ``tx.recompute()`` between its own steps; everything stays
    one transaction, aborted if anything raises.
    """
    if doc.UndoMode == 0:
        # Without undo, abortTransaction cannot roll back and no undo step is recorded.
        doc.UndoMode = 1
    tx = Transaction(doc)
    doc.openTransaction(title)
    try:
        result = body(tx)
        tx.recompute()
    except BaseException:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    result = dict(result)
    result["verification"] = verify(doc, tx.sketches)
    result.update(context.report(doc))
    return result


def verify(doc, sketch_names=()):
    """Recompute status, invalid objects and the solver state of the given sketches.

    ``recompute`` is "ok" when no object is invalid or in error.
    """
    invalid = []
    for obj in doc.Objects:
        state = list(obj.State)
        if "Invalid" in state or "Error" in state or not obj.isValid():
            invalid.append(
                {
                    "name": obj.Name,
                    "label": obj.Label,
                    "type": obj.TypeId,
                    "state": state,
                    "status": obj.getStatusString(),
                }
            )
    sketches = [sketch_info(doc.getObject(n)) for n in sketch_names if doc.getObject(n) is not None]
    return {
        "recompute": "failed" if invalid else "ok",
        "invalid_objects": invalid,
        "sketches": sketches,
    }


def sketch_info(sketch):
    """DoF and problem constraints; indices are 0-based into ``sketch.Constraints``."""

    def zero_based(indices):
        # The Sketcher solver reports 1-based constraint numbers.
        return [i - 1 for i in indices]

    return {
        "name": sketch.Name,
        "label": sketch.Label,
        "dof": sketch.DoF,
        "conflicting": zero_based(sketch.ConflictingConstraints),
        "redundant": zero_based(sketch.RedundantConstraints),
        "partially_redundant": zero_based(sketch.PartiallyRedundantConstraints),
        "malformed": zero_based(sketch.MalformedConstraints),
    }
