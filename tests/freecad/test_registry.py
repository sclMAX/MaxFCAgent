# SPDX-License-Identifier: LGPL-3.0-only
"""S7 registry rules: schema validation before execution, find ranking, unknown tools."""

import unittest

from freecad.maxfcagent.registry import Registry, ToolError
from freecad.maxfcagent.tools import build_registry

DEMO_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name"],
    "properties": {
        "name": {"type": "string"},
        "count": {"type": "integer", "minimum": 1, "maximum": 5},
        "mode": {"type": "string", "enum": ["fast", "slow"]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "point": {
            "type": "object",
            "properties": {"x": {"type": "number"}},
            "required": ["x"],
        },
        "value": {"type": ["number", "boolean", "string"]},
    },
}

S7_TOOLS = {
    "document.create",
    "document.inspect",
    "document.save",
    "document.undo",
    "partdesign.body",
    "sketch.create",
    "partdesign.pad",
    "partdesign.pocket",
    "partdesign.fillet",
    "partdesign.chamfer",
    "shape.topology",
    "object.set",
    "object.delete",
    "selection.get",
    "view.screenshot",
}


class SchemaValidationTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.reg = Registry()
        self.reg.register("demo.echo", "Echo the params back.", DEMO_SCHEMA, self._echo)

    def _echo(self, params):
        self.calls.append(params)
        return {"echo": params}

    def assertRejected(self, params, path):
        with self.assertRaises(ToolError) as cm:
            self.reg.call("demo.echo", params)
        err = cm.exception
        self.assertEqual(err.code, "invalid_params")
        self.assertIn(path, err.message)
        self.assertEqual(err.details["errors"][0]["path"], path)
        self.assertEqual(self.calls, [], "the tool must not run on invalid params")

    def test_valid_params_run_the_tool_once(self):
        params = {"name": "a", "count": 2, "mode": "fast", "tags": ["x"], "point": {"x": 1.5}, "value": True}
        self.assertEqual(self.reg.call("demo.echo", params), {"echo": params})
        self.assertEqual(self.calls, [params])

    def test_wrong_type_names_the_field(self):
        self.assertRejected({"name": "a", "count": "two"}, "params.count")

    def test_boolean_is_not_an_integer(self):
        self.assertRejected({"name": "a", "count": True}, "params.count")

    def test_missing_required_field(self):
        self.assertRejected({}, "params.name")

    def test_additional_property_rejected(self):
        self.assertRejected({"name": "a", "bogus": 1}, "params.bogus")

    def test_enum(self):
        self.assertRejected({"name": "a", "mode": "medium"}, "params.mode")

    def test_minimum_and_maximum(self):
        self.assertRejected({"name": "a", "count": 0}, "params.count")
        self.assertRejected({"name": "a", "count": 6}, "params.count")

    def test_array_items(self):
        self.assertRejected({"name": "a", "tags": ["x", 3]}, "params.tags[1]")

    def test_nested_object(self):
        self.assertRejected({"name": "a", "point": {"x": "1"}}, "params.point.x")
        self.assertRejected({"name": "a", "point": {}}, "params.point.x")

    def test_type_list(self):
        self.assertRejected({"name": "a", "value": [1]}, "params.value")

    def test_params_must_be_an_object(self):
        self.assertRejected([], "params")


class UnknownToolTest(unittest.TestCase):
    def test_unknown_tool_lists_closest_and_all_tools(self):
        reg = build_registry()
        with self.assertRaises(ToolError) as cm:
            reg.call("partdesign.padd", {})
        err = cm.exception
        self.assertEqual(err.code, "unknown_tool")
        self.assertIn("partdesign.pad", err.message)
        self.assertIn("partdesign.pad", err.details["closest"])
        self.assertTrue(S7_TOOLS.issubset(err.details["tools"]))
        self.assertEqual(err.to_dict()["code"], "unknown_tool")


class FindTest(unittest.TestCase):
    def setUp(self):
        self.reg = build_registry()

    def test_all_s7_tools_registered(self):
        ids = {t["id"] for t in self.reg.find("", 1000)}
        self.assertTrue(S7_TOOLS.issubset(ids), S7_TOOLS - ids)

    def test_extrude_sketch_ranks_pad_first(self):
        tools = self.reg.find("extrude sketch", 5)
        self.assertEqual(tools[0]["id"], "partdesign.pad")
        self.assertEqual(set(tools[0]), {"id", "doc", "input"})
        self.assertEqual(tools[0]["input"]["type"], "object")

    def test_limit_and_ranking_by_parameter_names(self):
        tools = self.reg.find("partdesign fillet edges radius", 1)
        self.assertEqual([t["id"] for t in tools], ["partdesign.fillet"])

    def test_pattern_queries_rank_the_pattern_tools_first(self):
        # The Phase 0 P3 run searched for "polar pattern" and found nothing.
        self.assertEqual(self.reg.find("polar pattern", 1)[0]["id"], "partdesign.polar_pattern")
        self.assertEqual(self.reg.find("linear pattern spacing", 1)[0]["id"], "partdesign.linear_pattern")

    def test_no_match_returns_empty(self):
        self.assertEqual(self.reg.find("zzzqqq", 10), [])
