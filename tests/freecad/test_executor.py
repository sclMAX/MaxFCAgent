# SPDX-License-Identifier: LGPL-3.0-only
"""S7 executor rules: one transaction per mutating call, recompute, verification."""

from _support import PLATE_VOLUME, DocTestCase


class TransactionTest(DocTestCase):
    def test_mutating_call_is_one_undo_step(self):
        body = self.call("partdesign.body", {})["name"]
        sketch = self.call(
            "sketch.create",
            {"body": body, "plane": "XY", "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 10, "height": 5}]},
        )["name"]
        before = self.doc.UndoCount
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 2})["name"]
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertAlmostEqual(self.shape(pad).Volume, 100, places=6)

        result = self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(pad))
        self.assertEqual(self.doc.UndoCount, before)
        self.assertIn("verification", result)
        self.assertIsNotNone(self.doc.getObject(sketch))

    def test_exception_aborts_the_transaction(self):
        def boom(params):
            self.doc.addObject("App::FeaturePython", "Leftover")
            raise RuntimeError("boom")

        self.reg.register(
            "demo.boom",
            "Add an object, then fail.",
            {"type": "object", "properties": {"document": {"type": "string"}}},
            boom,
            mutating=True,
        )
        before = self.snapshot()
        err = self.call_error("demo.boom", {})
        self.assertEqual(err.code, "execution_error")
        self.assertIn("boom", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_document_without_undo_gets_one_step_and_rollback(self):
        # A document not made by document.create (e.g. opened by the user) may have undo off.
        # FreeCAD 26.3 ignores UndoMode = 0 (it reads back 1), so on 26.3 this pins the contract
        # rather than reproducing a document without undo.
        self.doc.UndoMode = 0
        before = self.doc.UndoCount
        body = self.call("partdesign.body", {})["name"]
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(body))

        def boom(params):
            self.doc.addObject("App::FeaturePython", "Leftover")
            raise RuntimeError("boom")

        self.reg.register("demo.boom", "Add an object, then fail.", {"type": "object"}, boom, mutating=True)
        self.doc.UndoMode = 0
        before = self.snapshot()
        err = self.call_error("demo.boom", {})
        self.assertEqual(err.code, "execution_error")
        self.assertEqual(self.snapshot(), before)

    def test_schema_rejection_leaves_document_unchanged(self):
        _, sketch, _ = self.make_plate()
        before = self.snapshot()
        err = self.call_error("partdesign.pad", {"sketch": sketch, "length": "ten"})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.length", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_tool_level_validation_leaves_document_unchanged(self):
        body = self.call("partdesign.body", {})["name"]
        before = self.snapshot()
        err = self.call_error("sketch.create", {"body": body, "plane": "XY", "geometry": [{"type": "circle", "center": [0, 0]}]})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("params.geometry[0].radius", err.message)
        self.assertEqual(self.snapshot(), before)


class VerificationTest(DocTestCase):
    def test_reports_dof_of_under_constrained_sketch(self):
        body = self.call("partdesign.body", {})["name"]
        result = self.call(
            "sketch.create",
            {"body": body, "plane": "XY", "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 10, "height": 5}]},
        )
        ver = result["verification"]
        self.assertEqual(ver["recompute"], "ok")
        self.assertEqual(ver["invalid_objects"], [])
        self.assertEqual(len(ver["sketches"]), 1)
        info = ver["sketches"][0]
        self.assertEqual(info["name"], result["name"])
        self.assertEqual(info["dof"], 4)
        for key in ("conflicting", "redundant", "partially_redundant", "malformed"):
            self.assertEqual(info[key], [])

    def test_fully_constrained_sketch_has_zero_dof(self):
        _, sketch, _ = self.make_plate()
        info = self.call("document.inspect", {})
        sketches = [n for n in _walk(info["objects"]) if n["name"] == sketch]
        self.assertEqual(sketches[0]["sketch"]["dof"], 0)

    def test_reports_redundant_constraints_zero_based(self):
        body = self.call("partdesign.body", {})["name"]
        result = self.call(
            "sketch.create",
            {
                "body": body,
                "plane": "XY",
                "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 10, "height": 5}],
                "constraints": [{"type": "horizontal", "geo1": 0}],
            },
        )
        ver = result["verification"]
        # The rectangle helper adds 8 constraints, so the duplicate is index 8.
        self.assertEqual(result["constraint_map"][8], "constraints[0]")
        self.assertEqual(ver["sketches"][0]["redundant"], [8])
        self.assertEqual(ver["recompute"], "failed")
        invalid = {o["name"]: o for o in ver["invalid_objects"]}
        self.assertIn(result["name"], invalid)

    def test_reports_conflicting_constraints(self):
        body = self.call("partdesign.body", {})["name"]
        result = self.call(
            "sketch.create",
            {
                "body": body,
                "plane": "XY",
                "geometry": [{"type": "line", "start": [0, 0], "end": [10, 0]}],
                "constraints": [
                    {"type": "distance", "geo1": 0, "value": 10},
                    {"type": "distance", "geo1": 0, "value": 12},
                ],
            },
        )
        self.assertEqual(sorted(result["verification"]["sketches"][0]["conflicting"]), [0, 1])

    def test_reports_invalid_feature(self):
        _, _, pad = self.make_plate()
        result = self.call("object.set", {"object": pad, "property": "Length", "value": 0})
        ver = result["verification"]
        self.assertEqual(ver["recompute"], "failed")
        invalid = {o["name"]: o for o in ver["invalid_objects"]}
        self.assertIn(pad, invalid)
        self.assertIn("Invalid", invalid[pad]["state"])

        self.call("document.undo", {})
        self.assertAlmostEqual(self.shape(pad).Volume, PLATE_VOLUME, places=3)


def _walk(nodes):
    for node in nodes:
        yield node
        yield from _walk(node.get("children", []))
