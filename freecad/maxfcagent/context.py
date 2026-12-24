# SPDX-License-Identifier: LGPL-3.0-only
"""Shared-editing context (S10): document revisions and the log of user changes.

One document observer per process counts every object change in a per-document
revision and logs the changes made outside the registry (by the user in the GUI
or by other scripts). The registry marks its own calls with ``registry_call()``;
FreeCAD runs them on the main thread, so every change seen during one is the
registry's. ``report(doc)`` returns the revision and the user changes since the
last report, and clears them. ``user_edits(doc)`` counts the same user changes,
plus user undo and redo, without clearing anything, so undo per turn (turns.py)
can watch them while an MCP client keeps its per-call log.

FreeCAD 26.3 headless fires every slot used here (pinned by tests/freecad/test_context.py).
"""

import contextlib
import time

_revisions = {}  # document name -> revision
_changes = {}  # document name -> {object name: change entry}, in order of first change
_user_edits = {}  # document name -> user changes, undo and redo included; never cleared by report()
_registry_depth = 0
_call = None  # current_call() of the running registry call
_observer = None


@contextlib.contextmanager
def registry_call():
    """Changes made inside this block are the registry's, not the user's."""
    global _registry_depth, _call
    if not _registry_depth:
        _call = _new_call()
    _registry_depth += 1
    try:
        yield
    finally:
        _registry_depth -= 1
        if not _registry_depth:
            _call = None


def _new_call():
    return {"started": time.monotonic(), "approvals": []}


def current_call():
    """What lasts as long as the outermost registry call that runs now: when it ``started`` (``time.monotonic``) and
    the ``approvals`` the user gave for it (path_policy). Outside a call, a new one each time."""
    return _new_call() if _call is None else _call


def in_registry_call():
    """Whether a change seen now is the registry's."""
    return _registry_depth > 0


def revision(doc):
    """Bumped by every object change, undo and redo of ``doc``, by the registry or the user."""
    return _revisions.get(doc.Name, 0)


def user_edits(doc):
    """How many user changes, undos and redos ``doc`` has seen; reading it clears nothing."""
    return _user_edits.get(doc.Name, 0)


def report(doc):
    """``{revision, user_changes_since_last_call}`` of ``doc``; clears its user-change log."""
    changes = _changes.pop(doc.Name, {})
    return {
        "revision": revision(doc),
        "user_changes_since_last_call": [dict(c, properties=sorted(c["properties"])) for c in changes.values()],
    }


def install():
    """Install the document observer once per process."""
    global _observer
    if _observer is None:
        import FreeCAD as App

        _observer = _Observer()
        App.addDocumentObserver(_observer)


def _record(obj, change, prop=None):
    doc_name = obj.Document.Name
    _revisions[doc_name] = _revisions.get(doc_name, 0) + 1
    if _registry_depth:
        return
    _user_edits[doc_name] = _user_edits.get(doc_name, 0) + 1
    log = _changes.setdefault(doc_name, {})
    entry = log.setdefault(obj.Name, {"name": obj.Name, "label": obj.Label, "change": "changed", "properties": set()})
    entry["label"] = obj.Label
    if change != "changed":
        entry["change"] = change
        entry["properties"] = set()
    elif entry["change"] == "changed":
        # Properties of a created object are all new, and a deleted one is gone.
        entry["properties"].add(prop)


def _bump(doc):
    _revisions[doc.Name] = _revisions.get(doc.Name, 0) + 1
    if not _registry_depth:
        _user_edits[doc.Name] = _user_edits.get(doc.Name, 0) + 1


class _Observer:
    """Never raises into FreeCAD: a failing slot is reported on the console and ignored."""

    def slotCreatedObject(self, obj):
        _guard(_record, obj, "created")

    def slotDeletedObject(self, obj):
        _guard(_record, obj, "deleted")

    def slotChangedObject(self, obj, prop):
        _guard(_record, obj, "changed", prop)

    def slotUndoDocument(self, doc):
        _guard(_bump, doc)

    def slotRedoDocument(self, doc):
        _guard(_bump, doc)

    def slotDeletedDocument(self, doc):
        _guard(_forget, doc)


def _forget(doc):
    _revisions.pop(doc.Name, None)
    _changes.pop(doc.Name, None)
    _user_edits.pop(doc.Name, None)


def _guard(func, *args):
    try:
        func(*args)
    except Exception as exc:  # noqa: BLE001 - an observer must never raise into FreeCAD
        try:
            import FreeCAD as App

            App.Console.PrintWarning("MaxFCAgent: document observer failed: %s: %s\n" % (type(exc).__name__, exc))
        except Exception:  # noqa: BLE001
            pass
