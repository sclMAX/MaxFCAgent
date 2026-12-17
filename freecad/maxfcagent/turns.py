# SPDX-License-Identifier: LGPL-3.0-only
"""Undo per chat turn (S7): count the undo steps an agent turn left, and undo them together.

Every tool call stays its own undo step, so Ctrl+Z still undoes one call at a time, and the
executor is not involved. While a turn runs, an observer counts per document the transactions
the registry commits (a failed call is aborted and leaves none; a batch is one) and the steps
the agent's ``document.undo`` removes. ``undo_turn()`` undoes the last finished turn in every
document it touched, or refuses with ``TurnError`` and touches nothing. Only if FreeCAD's own
undo fails midway is the turn left partly undone; the ``TurnError`` then says how far it got.

FreeCAD keeps only a document's last N undo steps (N is the MaxUndoSize preference, 20 by default)
and drops the oldest at each commit beyond them. So that a turn of any length can be undone whole,
the turn raises a document's limit before each of its steps there to N plus the turn's steps, and
puts N back when it ends; the user's own earlier steps are kept too. Python cannot reach that limit,
so ``_UndoLimit`` calls FreeCAD's ``App::Document`` getter and setter through ctypes.

The chat calls this on FreeCAD's main thread, where the registry runs too.
"""

import ctypes

import FreeCAD as App

from . import context


class TurnError(Exception):
    """The turn operation was refused; the message says why. No document was changed, unless the message
    says that undoing the turn failed midway."""


_running = None  # the running _Turn
_last = None  # the last finished turn: {document name: entry}, see end()
_observer = None


class _Turn:
    def __init__(self):
        self.user_edits = {name: context.user_edits(doc) for name, doc in App.listDocuments().items()}
        self.steps = {}  # document name -> titles of the steps the turn left, oldest first
        self.undid_earlier = set()  # documents where the agent undid a step made before the turn
        self.opening = {}  # document name -> title of the registry transaction being filled
        self.limits = {}  # document name -> its undo limit before the turn raised it


def begin():
    """Start counting a turn's undo steps."""
    global _running
    if _running is not None:
        raise TurnError("a turn is already running; end it first")
    _install()
    _running = _Turn()


def end():
    """Finish the running turn, which becomes the one ``undo_turn()`` undoes.

    Returns ``{document name: undo steps the turn left}`` for every document it left steps in.
    """
    global _running, _last
    if _running is None:
        raise TurnError("no turn is running")
    turn, _running = _running, None
    docs = App.listDocuments()
    limit = _UndoLimit.load()
    for name, before in turn.limits.items():
        if name in docs:
            try:
                limit.set(name, before)
            except RuntimeError:  # the document went away between the two lookups: nothing to restore
                pass
    _last = {}
    for name in sorted(set(turn.steps) | turn.undid_earlier):
        doc = docs.get(name)
        steps = turn.steps.get(name, [])
        if not (steps or name in turn.undid_earlier):
            continue
        if doc is None:  # closed during the turn: undo_turn() refuses it
            _last[name] = {"steps": list(steps)}
            continue
        _last[name] = {
            "steps": list(steps),
            "user_edited": context.user_edits(doc) != turn.user_edits.get(name, 0),
            "undid_earlier": name in turn.undid_earlier,
            "revision": context.revision(doc),
        }
    return {name: len(entry["steps"]) for name, entry in _last.items()}


def undo_turn():
    """Undo every step the last finished turn left; returns ``{document name: steps undone}``.

    Refuses when a turn is running, there is no finished turn, it left no steps, a document it
    touched was closed, edited by hand during the turn, or changed in any way after it.
    """
    global _last
    if _running is not None:
        raise TurnError("a turn is running; wait for it to end before undoing it")
    if _last is None:
        raise TurnError("there is no finished turn to undo")
    if not _last:
        raise TurnError("the last turn left no undo steps; nothing to undo")
    docs = App.listDocuments()
    for name, entry in _last.items():
        _check(name, docs.get(name), entry)
    turn, _last = _last, None  # from here on, however it ends, this turn cannot be undone again
    undone = {}
    for name, entry in turn.items():
        doc, count = docs[name], len(entry["steps"])
        for step in range(count):
            try:
                doc.undo()
            except Exception as exc:
                done = ", ".join("%r (%d step%s)" % (n, c, "" if c == 1 else "s") for n, c in undone.items())
                raise TurnError(
                    "undoing the turn failed in document %r after %d of %d steps (%s: %s); already undone: %s; "
                    "check the documents and undo step by step with Ctrl+Z"
                    % (name, step, count, type(exc).__name__, exc, done or "none")
                ) from exc
        undone[name] = count
    return undone


def _check(name, doc, entry):
    """Raise unless undoing ``entry``'s steps in ``doc`` brings it back to its state before the turn."""
    redo = "; undo step by step with Ctrl+Z instead"
    if doc is None:
        raise TurnError("document %r was closed after the turn; its steps are gone" % name)
    if entry["user_edited"]:
        raise TurnError("you edited document %r by hand during the turn%s" % (name, redo))
    if entry["undid_earlier"]:
        raise TurnError("the turn undid steps of document %r made before the turn%s" % (name, redo))
    if context.revision(doc) != entry["revision"]:
        raise TurnError("document %r changed after the turn (an edit, undo, redo or tool call)%s" % (name, redo))
    count = len(entry["steps"])
    if count > doc.UndoCount:
        raise TurnError(
            "the turn left %d steps in document %r, but FreeCAD keeps only the last %d undo steps%s"
            % (count, name, doc.UndoCount, redo)
        )
    if list(doc.UndoNames[:count]) != entry["steps"][::-1]:
        raise TurnError("the last undo steps of document %r are not the turn's%s" % (name, redo))


def _install():
    global _observer
    if _observer is None:
        _observer = _Observer()
        App.addDocumentObserver(_observer)


def _agent_turn():
    """The running turn while the registry runs a call, else None."""
    return _running if context.in_registry_call() else None


def _opened(doc, title):
    turn = _agent_turn()
    if turn is not None:
        turn.opening[doc.Name] = title
        # Room for every step of the turn in this one's document, on top of the user's own limit.
        limit = _UndoLimit.load()
        if limit is not None:
            before = turn.limits.setdefault(doc.Name, limit.get(doc.Name))
            limit.set(doc.Name, before + len(turn.steps.get(doc.Name, [])) + 1)


def _committed(doc):
    turn = _agent_turn()
    # A commit the registry did not open is someone else's pending transaction, which FreeCAD
    # commits before the agent's transaction opens or before an undo: it is not the turn's step.
    if turn is not None and doc.Name in turn.opening:
        turn.steps.setdefault(doc.Name, []).append(turn.opening.pop(doc.Name))


def _undone(doc):
    turn = _agent_turn()
    if turn is not None:
        steps = turn.steps.get(doc.Name)
        if steps:
            steps.pop()
        else:
            turn.undid_earlier.add(doc.Name)


class _UndoLimit:
    """A document's undo limit (``App::Document::get/setMaxUndoStackSize``), which FreeCAD's Python API
    does not expose, through the symbols FreeCAD exports. ``load()`` is None where they are missing; turns
    then keep FreeCAD's limit and ``undo_turn()`` refuses a turn longer than it."""

    _loaded = False
    _instance = None

    @classmethod
    def load(cls):
        if not cls._loaded:
            cls._loaded = True
            try:
                cls._instance = cls(ctypes.CDLL(None))
            except (OSError, AttributeError, ValueError, TypeError):
                cls._instance = None
        return cls._instance

    def __init__(self, lib):
        self._app = ctypes.c_void_p.in_dll(lib, "_ZN3App11Application12_pcSingletonE")
        self._document = lib._ZNK3App11Application11getDocumentEPKc
        self._document.restype, self._document.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_char_p]
        self._get = lib._ZNK3App8Document19getMaxUndoStackSizeEv
        self._get.restype, self._get.argtypes = ctypes.c_uint, [ctypes.c_void_p]
        self._set = lib._ZN3App8Document19setMaxUndoStackSizeEj
        self._set.restype, self._set.argtypes = None, [ctypes.c_void_p, ctypes.c_uint]

    def _pointer(self, name):
        pointer = self._document(self._app.value, name.encode())
        if not pointer:
            raise RuntimeError("FreeCAD has no document %r" % name)
        return pointer

    def get(self, name):
        return self._get(self._pointer(name))

    def set(self, name, limit):
        self._set(self._pointer(name), limit)


class _Observer:
    """FreeCAD 26.3 opens a transaction (and fires slotOpenTransaction) at its first change, so an
    empty transaction fires nothing and leaves no undo step; an aborted one fires no commit."""

    def slotOpenTransaction(self, doc, title):
        context._guard(_opened, doc, title)

    def slotCommitTransaction(self, doc):
        context._guard(_committed, doc)

    def slotUndoDocument(self, doc):
        context._guard(_undone, doc)
