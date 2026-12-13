# SPDX-License-Identifier: LGPL-3.0-only
"""S9 batch rules: one transaction and one undo step, validation before anything runs, rollback."""

import FreeCAD as App

from _support import PLATE_VOLUME, DocTestCase, rectangle_sketch


def plate_steps(pad_params=None):
    """Body, fully constrained 100x60 sketch and 8 mm pad, by the names a fresh document gives them."""
    sketch = {"body": "Body", "plane": "XY"}
    sketch.update(rectangle_sketch(100, 60))
    pad = {"sketch": "Sketch", "length": 8}
    pad.update(pad_params or {})
    return [
        {"command": "partdesign.body", "params": {}},
        {"command": "sketch.create", "params": sketch},
        {"command": "partdesign.pad", "params": pad},
    ]


class BatchTest(DocTestCase):
    def test_batch_is_one_undo_step_and_undo_reverts_it_all(self):
        before = self.snapshot()
        steps = plate_steps() + [
            {"command": "partdesign.fillet", "params": {"object": "Pad", "edges": ["Edge1"], "radius": 1}},
        ]
        result = self.call("batch", {"steps": steps})

        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.assertEqual([s["name"] for s in result["steps"]], ["Body", "Sketch", "Pad", "Fillet"])
        for step in result["steps"]:
            self.assertNotIn("verification", step)
        ver = result["verification"]
        self.assertEqual(ver["recompute"], "ok")
        self.assertEqual([s["name"] for s in ver["sketches"]], ["Sketch"])
        self.assertEqual(ver["sketches"][0]["dof"], 0)
        self.assertIsInstance(result["revision"], int)
        self.assertEqual(result["user_changes_since_last_call"], [])
        volume = self.shape("Body").Volume
        self.assertLess(volume, PLATE_VOLUME)
        self.assertGreater(volume, PLATE_VOLUME - 100)

        self.call("document.undo", {})
        self.assertEqual(self.snapshot(), before)

    def test_read_only_tools_see_geometry_of_earlier_steps(self):
        result = self.call("batch", {"steps": plate_steps() + [{"command": "shape.topology", "params": {"object": "Pad"}}]})
        self.assertEqual(len(result["steps"][3]["faces"]), 6)
        self.assertEqual(result["steps"][3]["bbox"], {"min": [0.0, 0.0, 0.0], "max": [100.0, 60.0, 8.0]})

    def test_runtime_failure_rolls_back_the_whole_batch(self):
        before = self.snapshot()
        steps = plate_steps({"sketch": "NoSuchSketch"})
        err = self.call_error("batch", {"steps": steps})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("steps[2]", err.message)
        self.assertIn("NoSuchSketch", err.message)
        self.assertEqual(err.details["step"], 2)
        self.assertEqual(err.details["command"], "partdesign.pad")
        self.assertEqual(err.details["details"]["path"], "params.sketch")
        self.assertEqual(self.snapshot(), before)

    def test_unexpected_exception_rolls_back_and_names_the_step(self):
        def boom(params):
            raise RuntimeError("boom")

        self.reg.register("demo.boom", "Fail.", {"type": "object"}, boom, mutating=True)
        before = self.snapshot()
        err = self.call_error("batch", {"steps": plate_steps() + [{"command": "demo.boom", "params": {}}]})
        self.assertEqual(err.code, "execution_error")
        self.assertIn("steps[3]", err.message)
        self.assertIn("boom", err.message)
        self.assertEqual(err.details["step"], 3)
        self.assertEqual(self.snapshot(), before)

    def test_schema_error_in_a_late_step_runs_nothing(self):
        before = self.snapshot()
        err = self.call_error("batch", {"steps": plate_steps({"length": "ten"})})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("steps[2]", err.message)
        self.assertIn("params.length", err.message)
        self.assertEqual(err.details["step"], 2)
        self.assertEqual(err.details["details"]["errors"][0]["path"], "params.length")
        self.assertEqual(self.snapshot(), before)

    def test_unknown_command_in_a_late_step_runs_nothing(self):
        before = self.snapshot()
        steps = plate_steps() + [{"command": "partdesign.padd", "params": {}}]
        err = self.call_error("batch", {"steps": steps})
        self.assertEqual(err.code, "unknown_tool")
        self.assertIn("steps[3]", err.message)
        self.assertIn("partdesign.pad", err.details["details"]["closest"])
        self.assertEqual(self.snapshot(), before)

    def test_nested_batch_is_rejected_before_anything_runs(self):
        before = self.snapshot()
        steps = plate_steps() + [{"command": "batch", "params": {"steps": []}}]
        err = self.call_error("batch", {"steps": steps})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("steps[3]", err.message)
        self.assertIn("nested", err.message)
        self.assertEqual(err.details["step"], 3)
        self.assertEqual(self.snapshot(), before)

    def test_document_level_tools_are_rejected_inside_a_batch(self):
        # Undo, save and create cannot be rolled back with the batch's transaction.
        before = self.snapshot()
        documents = sorted(App.listDocuments())
        for command in ("document.undo", "document.save", "document.create"):
            err = self.call_error("batch", {"steps": plate_steps() + [{"command": command, "params": {}}]})
            self.assertEqual(err.code, "invalid_params", command)
            self.assertIn("steps[3]", err.message)
            self.assertIn(command, err.message)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sorted(App.listDocuments()), documents)

    def test_steps_run_on_the_batch_document(self):
        other = self.call("document.create", {"name": "Other"})["document"]
        try:
            self.assertEqual(App.ActiveDocument.Name, other)
            self.call("batch", {"document": self.doc_name, "steps": plate_steps()})
            self.assertIsNotNone(self.doc.getObject("Pad"))
            self.assertEqual(App.getDocument(other).Objects, [])

            before = self.snapshot()
            steps = [{"command": "partdesign.body", "params": {"document": other}}]
            err = self.call_error("batch", {"document": self.doc_name, "steps": steps})
            self.assertEqual(err.code, "invalid_params")
            self.assertIn("steps[0]", err.message)
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(App.getDocument(other).Objects, [])
        finally:
            App.closeDocument(other)
