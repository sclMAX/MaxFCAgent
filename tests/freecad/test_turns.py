# SPDX-License-Identifier: LGPL-3.0-only
"""S7 undo per turn: the turn's undo steps are counted per document and undone together, or refused."""

import contextlib
import itertools
from unittest import mock

import FreeCAD as App

import test_batch
from _support import DocTestCase, rectangle_sketch
from freecad.maxfcagent import turns


def state(doc):
    """Objects (name, label, solid volume) and the undo count: what an undo must restore."""
    objects = []
    for obj in doc.Objects:
        shape = getattr(obj, "Shape", None)
        volume = round(shape.Volume, 6) if getattr(shape, "Solids", None) else None
        objects.append((obj.Name, obj.Label, volume))
    return sorted(objects), doc.UndoCount


class TurnTest(DocTestCase):
    def tearDown(self):
        with contextlib.suppress(turns.TurnError):
            turns.end()
        super().tearDown()

    def state(self):
        return state(self.doc)

    def body(self, document=None):
        return self.call("partdesign.body", {"document": document or self.doc_name})["name"]

    def assertRefused(self, fragment):
        """``undo_turn`` raises a TurnError naming ``fragment`` and leaves the document as it was."""
        before = self.state()
        with self.assertRaises(turns.TurnError) as cm:
            turns.undo_turn()
        self.assertIn(fragment, str(cm.exception))
        self.assertEqual(self.state(), before)
        return str(cm.exception)

    def test_undo_turn_undoes_the_turns_calls_and_keeps_redo(self):
        body = self.body()
        before = self.state()
        turns.begin()
        params = {"body": body, "plane": "XY"}
        params.update(rectangle_sketch(100, 60))
        sketch = self.call("sketch.create", params)["name"]
        self.call("document.inspect", {})
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 8})["name"]
        self.call("object.set", {"object": pad, "property": "Length", "value": 10})
        self.assertEqual(turns.end(), {self.doc_name: 3})
        after = self.state()
        self.assertEqual(after[1], before[1] + 3)

        self.assertEqual(turns.undo_turn(), {self.doc_name: 3})
        self.assertEqual(self.state(), before)
        self.assertEqual(self.doc.RedoCount, 3)

        self.doc.redo()
        self.assertIsNotNone(self.doc.getObject(sketch))
        self.assertIsNone(self.doc.getObject(pad))
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.doc.redo()
        self.doc.redo()
        self.assertEqual(self.state(), after)

    def test_ctrl_z_still_undoes_one_call_at_a_time(self):
        turns.begin()
        first = self.body()
        second = self.body()
        turns.end()
        count = self.doc.UndoCount
        self.doc.undo()
        self.assertEqual(self.doc.UndoCount, count - 1)
        self.assertIsNone(self.doc.getObject(second))
        self.assertIsNotNone(self.doc.getObject(first))

    def test_turn_over_several_documents_undoes_each_documents_steps(self):
        other = self.call("document.create", {"name": "Other"})["document"]
        created = None
        try:
            other_doc = App.getDocument(other)
            self.body(other)
            before = (self.state(), state(other_doc))
            turns.begin()
            self.body()
            self.body()
            self.call("object.set", {"document": other, "object": "Body", "property": "Label", "value": "Frame"})
            created = self.call("document.create", {"name": "Created"})["document"]
            self.body(created)
            self.assertEqual(turns.end(), {self.doc_name: 2, other: 1, created: 1})

            self.assertEqual(turns.undo_turn(), {self.doc_name: 2, other: 1, created: 1})
            self.assertEqual((self.state(), state(other_doc)), before)
            self.assertEqual(state(App.getDocument(created)), ([], 0))
        finally:
            for name in (other, created):
                if name in App.listDocuments():
                    App.closeDocument(name)

    def test_refuses_when_the_user_edited_by_hand_during_the_turn(self):
        body = self.body()

        def add_in_a_transaction():
            self.doc.openTransaction("Edit")
            self.doc.addObject("Part::Box", "UserBox")
            self.doc.commitTransaction()

        edits = {
            "property": lambda: setattr(self.doc.getObject(body), "Label", "Mine"),
            "transaction": add_in_a_transaction,
            "ctrl+z": self.doc.undo,
        }
        for what, edit in edits.items():
            with self.subTest(what):
                turns.begin()
                self.body()
                edit()
                # The turn reads the edit without taking it from the per-call log of the agent's next call.
                result = self.call("partdesign.body", {})
                self.assertTrue(result["user_changes_since_last_call"])
                self.assertEqual(turns.end(), {self.doc_name: 2})
                message = self.assertRefused("by hand during the turn")
                self.assertIn(self.doc_name, message)

    def test_refuses_when_the_document_changed_after_the_turn(self):
        body = self.body()

        def undo_and_redo():
            self.doc.undo()
            self.doc.redo()

        changes = {
            "property": lambda: setattr(self.doc.getObject(body), "Label", "Mine"),
            "ctrl+z": self.doc.undo,
            "ctrl+z then redo": undo_and_redo,
            "another tool call": self.body,
        }
        for what, change in changes.items():
            with self.subTest(what):
                turns.begin()
                self.body()
                self.body()
                turns.end()
                change()
                message = self.assertRefused("changed after the turn")
                self.assertIn(self.doc_name, message)

    # The closed documents' names sort after the test document's, so undo_turn() reaches the open document
    # first: it must still refuse before undoing anything there.

    def test_refuses_when_a_document_of_the_turn_was_closed(self):
        turns.begin()
        self.body()
        created = self.call("document.create", {"name": "TurnClosed"})["document"]
        self.body(created)
        self.assertEqual(turns.end(), {self.doc_name: 1, created: 1})
        after = self.state()
        App.closeDocument(created)
        message = self.assertRefused("was closed")
        self.assertIn(created, message)
        self.assertEqual((self.state(), self.doc.RedoCount), (after, 0), "the open document is untouched")

    def test_refuses_when_a_document_of_the_turn_was_closed_during_the_turn(self):
        turns.begin()
        self.body()
        created = self.call("document.create", {"name": "TurnClosedDuring"})["document"]
        self.body(created)
        App.closeDocument(created)
        self.assertEqual(turns.end(), {self.doc_name: 1, created: 1})
        after = self.state()
        message = self.assertRefused("was closed")
        self.assertIn(created, message)
        self.assertEqual((self.state(), self.doc.RedoCount), (after, 0), "the open document is untouched")

    def test_hand_edit_in_a_document_the_turn_never_touched_does_not_block_undo(self):
        other = self.call("document.create", {"name": "Untouched"})["document"]
        try:
            other_doc = App.getDocument(other)
            other_body = self.body(other)
            before = self.state()
            turns.begin()
            self.body()
            other_doc.getObject(other_body).Label = "Mine"  # by hand, during the turn
            self.assertEqual(turns.end(), {self.doc_name: 1})
            other_doc.openTransaction("Edit")  # by hand, after the turn
            other_doc.addObject("Part::Box", "UserBox")
            other_doc.commitTransaction()
            hand_edited = state(other_doc)

            self.assertEqual(turns.undo_turn(), {self.doc_name: 1})
            self.assertEqual(self.state(), before)
            self.assertEqual(state(other_doc), hand_edited)
        finally:
            if other in App.listDocuments():
                App.closeDocument(other)

    def test_failing_undo_names_the_documents_undone_and_the_one_that_failed(self):
        other = self.call("document.create", {"name": "TurnOther"})["document"]  # sorts after the test document
        real_list = App.listDocuments

        class FailingUndo:
            """``doc`` whose undo() raises once ``works`` undos have run."""

            def __init__(self, doc, works):
                self._doc, self._works = doc, works

            def __getattr__(self, name):
                return getattr(self._doc, name)

            def undo(self):
                if self._works == 0:
                    raise RuntimeError("undo failed")
                self._works -= 1
                self._doc.undo()

        try:
            other_doc = App.getDocument(other)
            cases = {  # failing document, undos that work there, expected message
                "second document": (other, 0, "undoing the turn failed in document %r after 0 of 1 steps "
                                    "(RuntimeError: undo failed); already undone: %r (2 steps); check the documents "
                                    "and undo step by step with Ctrl+Z" % (other, self.doc_name)),
                "first document, midway": (self.doc_name, 1, "undoing the turn failed in document %r after 1 of 2 "
                                           "steps (RuntimeError: undo failed); already undone: none; check the "
                                           "documents and undo step by step with Ctrl+Z" % self.doc_name),
            }
            for what, (failing, works, expected) in cases.items():
                with self.subTest(what):
                    turns.begin()
                    self.body()
                    self.body()
                    self.body(other)
                    self.assertEqual(turns.end(), {self.doc_name: 2, other: 1})
                    counts = (self.doc.UndoCount, other_doc.UndoCount)

                    def listing(failing=failing, works=works):
                        docs = real_list()
                        docs[failing] = FailingUndo(docs[failing], works)
                        return docs

                    with mock.patch.object(turns.App, "listDocuments", listing), \
                            self.assertRaises(turns.TurnError) as cm:
                        turns.undo_turn()
                    self.assertEqual(str(cm.exception), expected)
                    undone = 2 if failing == other else works
                    self.assertEqual((self.doc.UndoCount, other_doc.UndoCount), (counts[0] - undone, counts[1]))
                    self.assertRefused("no finished turn")  # the same turn is never undone twice
        finally:
            if other in App.listDocuments():
                App.closeDocument(other)

    def test_refuses_while_a_turn_runs_and_without_a_finished_turn(self):
        before = self.state()
        turns.begin()
        self.body()
        self.assertRefused("a turn is running")
        turns.end()
        self.assertEqual(turns.undo_turn(), {self.doc_name: 1})
        self.assertEqual(self.state(), before)
        self.assertRefused("no finished turn")

    def test_turn_without_steps_is_reported_and_nothing_is_undone(self):
        self.body()
        turns.begin()
        self.call("document.inspect", {})
        self.call_error("partdesign.pad", {"sketch": "NoSuchSketch", "length": 1})
        self.assertEqual(turns.end(), {})
        self.assertRefused("left no undo steps")

    def test_failed_call_adds_no_step_and_is_not_counted(self):
        before = self.state()
        turns.begin()
        self.body()
        # The batch creates a body and a sketch before its pad fails, so the executor rolls back real changes.
        self.call_error("batch", {"steps": test_batch.plate_steps({"sketch": "NoSuchSketch"})})
        self.call_error("partdesign.pad", {"sketch": "NoSuchSketch", "length": 1})
        self.body()
        self.assertEqual(turns.end(), {self.doc_name: 2})
        self.assertEqual(self.doc.UndoCount, before[1] + 2)

        self.assertEqual(turns.undo_turn(), {self.doc_name: 2})
        self.assertEqual(self.state(), before)

    def test_batch_counts_as_one_step(self):
        before = self.state()
        turns.begin()
        self.call("batch", {"steps": test_batch.plate_steps()})
        self.call("object.set", {"object": "Pad", "property": "Length", "value": 10})
        self.assertEqual(turns.end(), {self.doc_name: 2})

        self.assertEqual(turns.undo_turn(), {self.doc_name: 2})
        self.assertEqual(self.state(), before)

    def test_agent_undo_during_the_turn(self):
        self.body()
        before = self.state()
        turns.begin()
        self.body()
        self.body()
        self.call("document.undo", {})
        self.assertEqual(turns.end(), {self.doc_name: 1})
        self.assertEqual(turns.undo_turn(), {self.doc_name: 1})
        self.assertEqual(self.state(), before)

        # Undoing a step made before the turn cannot be undone by undoing the turn's own steps.
        turns.begin()
        self.call("document.undo", {})
        self.body()
        turns.end()
        self.assertRefused("made before the turn")

    def test_refuses_when_the_agent_undid_a_pending_user_transaction(self):
        self.body()
        self.doc.openTransaction("UserEdit")
        self.doc.addObject("Part::Box", "UserBox")  # uncommitted, before the turn
        turns.begin()
        self.call("document.undo", {})
        self.body()
        turns.end()
        self.assertRefused("made before the turn")

    def test_pending_user_transaction_committed_by_the_agent_is_not_the_turns(self):
        self.body()
        self.doc.openTransaction("UserEdit")
        self.doc.addObject("Part::Box", "UserBox")  # uncommitted, before the turn
        objects_before = self.state()[0]
        turns.begin()
        self.body()  # FreeCAD commits the user's transaction before opening the agent's
        self.assertEqual(turns.end(), {self.doc_name: 1})
        self.assertEqual(turns.undo_turn(), {self.doc_name: 1})
        self.assertEqual(self.state()[0], objects_before)
        self.assertIsNotNone(self.doc.getObject("UserBox"))

    def undo_limit(self, body):
        """The document's real undo limit (FreeCAD's MaxUndoSize): steps are added until UndoCount stops growing."""
        count = self.doc.UndoCount
        for index in itertools.count():
            self.call("object.set", {"object": body, "property": "Label", "value": "Probe%d" % index})
            if self.doc.UndoCount == count:
                return count
            count = self.doc.UndoCount
            if index > 10000:
                self.fail("the undo stack kept growing past 10000 steps")

    def test_without_the_undo_limit_symbols_a_long_turn_is_refused_not_crashed(self):
        # Where FreeCAD's library does not export the limit (another platform or version), turns keep FreeCAD's limit.
        body = self.body()
        limit = self.undo_limit(body)
        saved = turns._UndoLimit._loaded, turns._UndoLimit._instance
        turns._UndoLimit._loaded, turns._UndoLimit._instance = True, None
        try:
            turns.begin()
            for _ in range(limit + 5):
                self.body()
            turns.end()
            before = self.state()
            with self.assertRaises(turns.TurnError) as cm:
                turns.undo_turn()
            self.assertIn("keeps only the last %d undo steps" % limit, str(cm.exception))
            self.assertEqual(self.state(), before, "a refused undo changes nothing")
        finally:
            if turns._running is not None:  # a failure above must not leave a turn running for the next tests
                turns.end()
            turns._UndoLimit._loaded, turns._UndoLimit._instance = saved

    def test_turn_longer_than_the_undo_limit_is_undone_whole_and_the_limit_is_restored(self):
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/Document")
        preference = preferences.GetInt("MaxUndoSize", -1)
        body = self.body()
        limit = self.undo_limit(body)  # the stack is full: the user's own earlier steps
        before = self.state()
        turns.begin()
        for _ in range(limit + 5):
            self.body()
        self.assertEqual(turns.end(), {self.doc_name: limit + 5})

        self.assertEqual(turns.undo_turn(), {self.doc_name: limit + 5})
        self.assertEqual(self.state(), before, "the turn is undone whole and the user's steps are kept")
        self.assertEqual(preferences.GetInt("MaxUndoSize", -1), preference)
        self.assertEqual(self.undo_limit(body), limit, "the document's undo limit is back to what it was")
