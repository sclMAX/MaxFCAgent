# SPDX-License-Identifier: LGPL-3.0-only
"""S10 shared-editing context: revision counter and the log of user changes between agent calls."""

import unittest

import FreeCAD as App

from _support import DocTestCase

# Document-observer slots the context relies on; FreeCAD 26.3 headless must fire each of them.
RELIED_SLOTS = (
    "slotCreatedObject",
    "slotDeletedObject",
    "slotChangedObject",
    "slotUndoDocument",
    "slotRedoDocument",
    "slotDeletedDocument",
)


class ObserverSlotsTest(unittest.TestCase):
    def test_relied_slots_fire_headless(self):
        fired = set()

        class Probe:
            pass

        for slot in RELIED_SLOTS:
            setattr(Probe, slot, lambda self, *args, _slot=slot: fired.add(_slot))
        probe = Probe()
        App.addDocumentObserver(probe)
        try:
            doc = App.newDocument("SlotProbe")
            doc.UndoMode = 1
            doc.openTransaction("add")
            doc.addObject("Part::Box", "Box")
            doc.commitTransaction()
            doc.undo()
            doc.redo()
            doc.getObject("Box").Length = 5
            doc.removeObject("Box")
            App.closeDocument(doc.Name)
        finally:
            App.removeDocumentObserver(probe)
        self.assertEqual(fired, set(RELIED_SLOTS))


class ContextTest(DocTestCase):
    def inspect(self):
        return self.call("document.inspect", {})

    def test_revision_increases_on_agent_and_user_changes(self):
        r0 = self.inspect()["revision"]
        self.assertIsInstance(r0, int)
        result = self.call("partdesign.body", {})
        self.assertGreater(result["revision"], r0)
        self.assertEqual(self.inspect()["revision"], result["revision"], "reading does not change the revision")

        self.doc.getObject(result["name"]).Label = "Renamed"
        self.assertGreater(self.inspect()["revision"], result["revision"])

    def test_one_user_change_bumps_the_revision_once(self):
        # Every test builds a registry; the observer is still installed only once.
        self.doc.addObject("App::FeaturePython", "Note")
        revision = self.inspect()["revision"]
        self.doc.getObject("Note").Label = "Renamed"
        self.assertEqual(self.inspect()["revision"], revision + 1)

    def test_user_edits_appear_once_then_clear(self):
        _, sketch, pad = self.make_plate()
        self.assertEqual(self.inspect()["user_changes_since_last_call"], [])

        self.doc.addObject("Part::Box", "UserBox")
        self.assertEqual(
            self.inspect()["user_changes_since_last_call"],
            [{"name": "UserBox", "label": "UserBox", "change": "created", "properties": []}],
        )
        self.assertEqual(self.inspect()["user_changes_since_last_call"], [])

        self.doc.getObject(pad).Length = 10
        self.doc.getObject(pad).Label = "UserPad"
        self.doc.removeObject("UserBox")
        result = self.call("object.set", {"object": sketch, "property": "Label", "value": "Profile"})
        changes = {c["name"]: c for c in result["user_changes_since_last_call"]}
        self.assertEqual(sorted(changes), sorted(["UserBox", pad]))
        self.assertEqual(changes[pad]["label"], "UserPad")
        self.assertEqual(changes[pad]["change"], "changed")
        self.assertIn("Length", changes[pad]["properties"])
        self.assertIn("Label", changes[pad]["properties"])
        self.assertEqual(changes["UserBox"], {"name": "UserBox", "label": "UserBox", "change": "deleted", "properties": []})

        self.assertEqual(self.call("object.set", {"object": pad, "property": "Length", "value": 8})["user_changes_since_last_call"], [])

    def test_registry_edits_never_appear_as_user_changes(self):
        _, sketch, pad = self.make_plate()
        results = [
            self.call("object.set", {"object": pad, "property": "Length", "value": 12}),
            self.call("partdesign.pocket", {"sketch": sketch, "length": 1, "reversed": True}),
            self.call("document.undo", {}),
            self.call("batch", {"steps": [{"command": "partdesign.body", "params": {}}]}),
            self.call("object.delete", {"object": "Body001"}),
        ]
        self.call_error("partdesign.pad", {"sketch": "NoSuchSketch", "length": 1})
        self.call_error("batch", {"steps": [{"command": "partdesign.body", "params": {}}, {"command": "object.delete", "params": {"object": "Nope"}}]})
        results.append(self.inspect())
        revisions = []
        for result in results:
            self.assertEqual(result["user_changes_since_last_call"], [], result)
            revisions.append(result["revision"])
        self.assertEqual(revisions[:5], sorted(set(revisions[:5])), "every mutating call bumps the revision")

    def test_user_undo_and_redo_bump_the_revision(self):
        body = self.call("partdesign.body", {})["name"]
        revision = self.inspect()["revision"]
        self.doc.undo()
        info = self.inspect()
        self.assertGreater(info["revision"], revision)
        self.assertIn({"name": body, "label": body, "change": "deleted", "properties": []}, info["user_changes_since_last_call"])

        self.doc.redo()
        redone = self.inspect()
        self.assertGreater(redone["revision"], info["revision"])
        self.assertIn({"name": body, "label": body, "change": "created", "properties": []}, redone["user_changes_since_last_call"])

    def test_changes_are_kept_per_document(self):
        other = App.newDocument("OtherDoc")
        try:
            other.addObject("Part::Box", "ElsewhereBox")
            mine = self.call("document.inspect", {"document": self.doc_name})
            self.assertEqual(mine["user_changes_since_last_call"], [])
            names = [c["name"] for c in self.call("document.inspect", {"document": other.Name})["user_changes_since_last_call"]]
            self.assertEqual(names, ["ElsewhereBox"])
        finally:
            App.closeDocument(other.Name)
