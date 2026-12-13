# SPDX-License-Identifier: LGPL-3.0-only
"""Run mutating tools as one undo step, recompute, and verify the result (S7)."""

from . import refs


def run_mutating(title, func, params):
    """``func(params)`` inside one transaction of the target document.

    The transaction is aborted if ``func`` or the recompute raises, so a failed
    call leaves the document as it was. The result gets ``verification``.
    """
    doc = refs.find_document(params.get("document"))
    if doc.UndoMode == 0:
        # Without undo, abortTransaction cannot roll back and no undo step is recorded.
        doc.UndoMode = 1
    doc.openTransaction(title)
    try:
        result = func(params)
        # New or edited sketches are still marked Touched before the recompute.
        sketches = [o.Name for o in doc.Objects if o.isDerivedFrom(refs.SKETCH) and "Touched" in o.State]
        doc.recompute()
    except BaseException:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    result = dict(result)
    result["verification"] = verify(doc, sketches)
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
