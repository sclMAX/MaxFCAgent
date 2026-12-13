# SPDX-License-Identifier: LGPL-3.0-only
"""S11 AGENT_API v1: adapter discovery, adapter tools through the executor, describe, adapter skills.

The fixture workbenches live in tests/freecad/fixtures/freecad/<wb>; each test puts that directory on
``freecad.__path__`` and takes it off again, so nothing is installed into FreeCAD.
"""

import os
import shutil
import sys
import tempfile

import FreeCAD as App
import freecad

from _support import DocTestCase, rectangle_sketch

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "freecad")
FIXTURE_PACKAGES = ("fakewb", "brokenimport", "noapi", "futureapi", "badschema", "badfn")
FAKE_TOOLS = ["fakewb.widget.explode", "fakewb.widget.info", "fakewb.widget.leak", "fakewb.widget.make"]


def _forget_fixture_modules():
    for name in list(sys.modules):
        if any(name == "freecad." + p or name.startswith("freecad.%s." % p) for p in FIXTURE_PACKAGES):
            del sys.modules[name]


class AdapterTestCase(DocTestCase):
    def setUp(self):
        _forget_fixture_modules()
        freecad.__path__.insert(0, FIXTURES)
        self.addCleanup(_forget_fixture_modules)
        self.addCleanup(freecad.__path__.remove, FIXTURES)
        super().setUp()

    def adapter_module(self):
        return sys.modules["freecad.fakewb.agent_tools"]


class DiscoveryTest(AdapterTestCase):
    def test_fake_workbench_is_loaded_with_prefixed_ids(self):
        listed = self.call("adapters.list", {})
        loaded = {a["name"]: a for a in listed["loaded"]}
        self.assertEqual(
            loaded["fakewb"],
            {"name": "fakewb", "module": "freecad.fakewb.agent_tools", "tools": FAKE_TOOLS, "describe": True, "skill": "fakewb"},
        )
        self.assertNotIn("maxfcagent", loaded)
        self.assertNotIn("maxfcagent", [s["name"] for s in listed["skipped"]])
        for tool_id in FAKE_TOOLS:
            self.assertIn(tool_id, self.reg.ids())

    def test_discovery_imports_only_agent_tools(self):
        imported = {name for name in sys.modules if name.startswith("freecad.fakewb")}
        self.assertEqual(imported, {"freecad.fakewb", "freecad.fakewb.agent_tools"})

    def test_broken_adapters_are_skipped_with_reasons_and_core_still_works(self):
        skipped = {s["name"]: s for s in self.call("adapters.list", {})["skipped"]}
        expected = {
            "brokenimport": ["ModuleNotFoundError", "freecad_no_such_module"],
            "noapi": ["AGENT_API is missing"],
            "futureapi": ["AGENT_API 2 is not supported", "supported: 1"],
            "badschema": ["TOOLS[0].input", "integr"],
            "badfn": ["TOOLS[0].fn", "missing"],
        }
        self.assertTrue(set(expected).issubset(skipped), skipped)
        for name, parts in expected.items():
            self.assertEqual(skipped[name]["module"], "freecad.%s.agent_tools" % name)
            for part in parts:
                self.assertIn(part, skipped[name]["reason"], name)
        for tool_id in self.reg.ids():
            self.assertFalse(tool_id.startswith(tuple(n + "." for n in expected)), tool_id)
        self.assertEqual(self.call("partdesign.body", {})["name"], "Body")
        self.assertEqual(self.call("document.inspect", {})["objects"][0]["name"], "Body")

    def test_invalid_entries_skip_the_whole_adapter(self):
        tool = 'dict(id="thing", doc="Make a thing.", input={"type": "object"}, fn="agent_tools:thing")'
        cases = {
            "unknownkey": ("[dict(%s, mutable=False)]" % tool, "", "TOOLS[0]: unknown keys ['mutable']"),
            "reserved": (
                '[dict(%s, input={"type": "object", "properties": {"doc": {"type": "string"}}})]' % tool,
                "",
                "TOOLS[0].input.properties.doc: the name is reserved",
            ),
            "badexample": ('[dict(%s, example={"n": 1}, input={"type": "object", "additionalProperties": False})]' % tool, "", "TOOLS[0].example"),
            "badmutating": ("[dict(%s, mutating=1)]" % tool, "", "TOOLS[0].mutating"),
            "twice": ("[%s, %s]" % (tool, tool), "", "TOOLS[1].id: 'thing' is used twice"),
            "baddescribe": ("[%s]" % tool, "describe = 3\n", "describe must be a function"),
            "noskill": ("[%s]" % tool, 'SKILL = "missing.md"\n', "SKILL: 'missing.md' is not a file"),
            "document": ('[dict(%s, id="create")]' % tool, "", "tool ids already registered: document.create"),
        }
        scratch = tempfile.mkdtemp(prefix="maxfcagent-adapters-")
        self.addCleanup(shutil.rmtree, scratch)
        for name, (tools, extra, _) in cases.items():
            os.mkdir(os.path.join(scratch, name))
            with open(os.path.join(scratch, name, "agent_tools.py"), "w", encoding="utf-8") as handle:
                handle.write("AGENT_API = 1\n%sTOOLS = %s\n\n\ndef thing():\n    return {}\n" % (extra, tools))
        freecad.__path__.append(scratch)
        self.addCleanup(freecad.__path__.remove, scratch)
        self.addCleanup(lambda: [sys.modules.pop("freecad." + n, None) for n in cases])
        self.addCleanup(lambda: [sys.modules.pop("freecad.%s.agent_tools" % n, None) for n in cases])

        from freecad.maxfcagent.tools import build_registry

        reg = build_registry()
        skipped = {s["name"]: s["reason"] for s in reg.call("adapters.list", {})["skipped"]}
        for name, (_, _, reason) in cases.items():
            self.assertIn(reason, skipped.get(name, "not skipped"), name)
            self.assertNotIn(name + ".thing", reg.ids())
        self.assertEqual(reg.call("partdesign.body", {})["name"], "Body")

    def test_find_ranks_adapter_tools(self):
        found = self.reg.find("widget size", 1)
        self.assertEqual(found[0]["id"], "fakewb.widget.make")
        self.assertIn('Example: {"size": 10}', found[0]["doc"])
        self.assertIn("document", found[0]["input"]["properties"])
        info = self.reg.find("read widget placement", 1)[0]
        self.assertEqual(info["id"], "fakewb.widget.info")
        self.assertNotIn("document", info["input"]["properties"], "widget_info takes no doc")


class AdapterToolTest(AdapterTestCase):
    def test_schema_is_validated_before_the_function_runs(self):
        before = self.snapshot()
        err = self.call_error("fakewb.widget.make", {"size": "big"})
        self.assertEqual(err.code, "invalid_params")
        self.assertEqual(err.details["errors"][0]["path"], "params.size")
        err = self.call_error("fakewb.widget.make", {"size": 10, "colour": "red"})
        self.assertEqual(err.code, "invalid_params")
        self.assertEqual(self.adapter_module().CALLS, [])
        self.assertEqual(self.snapshot(), before)

    def test_mutating_tool_is_one_undo_step_recomputed_and_verified(self):
        before = self.snapshot()
        result = self.call("fakewb.widget.make", {"size": 10})
        self.assertEqual(result["widget"], {"name": "Widget", "label": "Widget"})
        self.assertEqual(result["corner"], [10.0, 10.0, 10.0])
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(result["verification"]["invalid_objects"], [])
        self.assertIsInstance(result["revision"], int)
        self.assertEqual(result["user_changes_since_last_call"], [])
        self.assertNotIn("warnings", result)
        self.assertAlmostEqual(self.shape("Widget").Volume, 1000, places=6)  # the core recomputed
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        self.call("document.undo", {})
        self.assertEqual(self.snapshot(), before)

    def test_document_param_reaches_the_function_as_doc(self):
        other = self.call("document.create", {"name": "Other"})["document"]
        try:
            self.call("fakewb.widget.make", {"size": 10, "document": self.doc_name})
            self.assertIsNotNone(self.doc.getObject("Widget"))
            self.assertEqual(App.getDocument(other).Objects, [])
        finally:
            App.closeDocument(other)

    def test_warnings_are_returned(self):
        result = self.call("fakewb.widget.make", {"size": 150})
        self.assertEqual(result["warnings"], ["size 150 mm is larger than 100 mm"])

    def test_value_error_is_invalid_params_and_rolls_back(self):
        before = self.snapshot()
        err = self.call_error("fakewb.widget.make", {"size": 10, "near": "Nowhere"})
        self.assertEqual(err.code, "invalid_params")
        self.assertEqual(err.message, "fakewb.widget.make: near: no object 'Nowhere' in %s" % self.doc_name)
        self.assertEqual(self.adapter_module().CALLS, [10])
        self.assertEqual(self.snapshot(), before)

    def test_other_exception_is_execution_error_and_rolls_back(self):
        before = self.snapshot()
        err = self.call_error("fakewb.widget.explode", {})
        self.assertEqual(err.code, "execution_error")
        self.assertEqual(err.message, "fakewb.widget.explode failed: RuntimeError: boom")
        self.assertEqual(self.snapshot(), before)

    def test_non_json_result_is_execution_error_and_rolls_back(self):
        before = self.snapshot()
        err = self.call_error("fakewb.widget.leak", {})
        self.assertEqual(err.code, "execution_error")
        self.assertIn("result.shape", err.message)
        self.assertIn("not JSON", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_read_only_tool_converts_freecad_values(self):
        self.call("fakewb.widget.make", {"size": 10})
        undo = self.doc.UndoCount
        result = self.call("fakewb.widget.info", {"widget": "Widget"})
        self.assertEqual(
            result,
            {
                "result": [
                    {"name": "Widget", "label": "Widget"},
                    10.0,
                    {"position": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "angle": 0.0},
                ]
            },
        )
        self.assertEqual(self.doc.UndoCount, undo)

    def test_adapter_tool_in_a_batch_is_part_of_one_undo_step(self):
        before = self.snapshot()
        steps = [{"command": "partdesign.body", "params": {}}, {"command": "fakewb.widget.make", "params": {"size": 10}}]
        result = self.call("batch", {"steps": steps})
        self.assertEqual(result["steps"][1]["widget"]["name"], "Widget")
        self.assertEqual(self.doc.UndoCount, before[1] + 1)
        err = self.call_error("batch", {"steps": [{"command": "fakewb.widget.make", "params": {"size": 10, "near": "X"}}]})
        self.assertEqual(err.code, "invalid_params")
        self.assertIn("steps[0]", err.message)
        self.call("document.undo", {})
        self.assertEqual(self.snapshot(), before)


class DescribeTest(AdapterTestCase):
    def test_describe_dispatches_to_the_owning_adapter(self):
        self.call("fakewb.widget.make", {"size": 10})
        described = self.call("describe", {"object": "Widget", "sub": "Face1"})
        self.assertEqual(
            described,
            {
                "describer": "fakewb",
                "kind": "Widget",
                "size": 10.0,
                "sub": "Face1",
                "document": self.doc_name,
                "self": {"name": "Widget", "label": "Widget"},
            },
        )
        self.assertIsNone(self.call("describe", {"object": "Widget"})["sub"])

    def placed_plate(self):
        """The 100x60x8 plate's body inside an App::Part moved 100 mm along X; returns (body, pad)."""
        body, _, pad = self.make_plate()
        part = self.doc.addObject("App::Part", "Part")
        part.addObject(self.doc.getObject(body))
        part.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation())
        self.doc.recompute()
        return body, pad

    def test_generic_describe_of_an_object_in_global_coordinates(self):
        body, pad = self.placed_plate()
        described = self.call("describe", {"object": pad})
        self.assertEqual(described["describer"], "core")
        self.assertEqual((described["name"], described["label"], described["type"]), (pad, pad, "PartDesign::Pad"))
        self.assertTrue(described["valid"])
        self.assertEqual((described["body"], described["part"]), (body, "Part"))
        self.assertEqual(described["placement"]["position"], [100.0, 0.0, 0.0])
        self.assertEqual(described["bbox"], {"min": [100.0, 0.0, 0.0], "max": [200.0, 60.0, 8.0]})
        self.assertNotIn("element", described)
        self.assertIsNone(self.call("describe", {"object": body})["body"])

    def test_generic_describe_of_sub_elements(self):
        _, pad = self.placed_plate()
        top = self.find_face(pad, [0, 0, 1])
        face = self.call("describe", {"object": pad, "sub": top})["element"]
        self.assertEqual(face["name"], top)
        self.assertEqual(face["surface"], "Plane")
        self.assertEqual(face["normal"], [0.0, 0.0, 1.0])
        self.assertEqual(face["center"], [150.0, 30.0, 8.0])
        self.assertEqual(face["area"], 6000.0)

        local = self.call("shape.topology", {"object": pad})["edges"][0]
        edge = self.call("describe", {"object": pad, "sub": "Edge1"})["element"]
        self.assertEqual((edge["name"], edge["curve"], edge["length"]), ("Edge1", local["curve"], local["length"]))
        self.assertEqual(edge["start"], [local["start"][0] + 100] + local["start"][1:])
        self.assertEqual(edge["end"], [local["end"][0] + 100] + local["end"][1:])

        point = self.shape(pad).Vertexes[0].Point
        vertex = self.call("describe", {"object": pad, "sub": "Vertex1"})["element"]
        self.assertEqual(vertex, {"name": "Vertex1", "point": [point.x + 100, point.y, point.z]})

        err = self.call_error("describe", {"object": pad, "sub": "Face99"})
        self.assertEqual(err.code, "bad_reference")

    def test_generic_describe_of_a_circular_edge(self):
        body = self.call("partdesign.body", {})["name"]
        sketch = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": [{"type": "circle", "center": [0, 0], "radius": 5}]})
        pad = self.call("partdesign.pad", {"sketch": sketch["name"], "length": 4})["name"]
        circle = [e["name"] for e in self.call("shape.topology", {"object": pad})["edges"] if e["curve"] == "Circle"][0]
        edge = self.call("describe", {"object": pad, "sub": circle})["element"]
        self.assertEqual(edge["radius"], 5.0)

    def test_references_round_trip_into_core_tools(self):
        _, pad = self.placed_plate()
        described = self.call("describe", {"object": pad, "sub": self.find_face(pad, [0, 0, 1])})
        self.assertEqual(self.call("shape.topology", {"object": described["name"]})["object"], pad)
        edge = self.call("describe", {"object": described["name"], "sub": "Edge1"})["element"]["name"]
        fillet = self.call("partdesign.fillet", {"object": described["name"], "edges": [edge], "radius": 1})
        self.assertEqual(fillet["verification"]["recompute"], "ok")
        params = {"body": described["body"], "face": {"object": described["name"], "sub": described["element"]["name"]}}
        params.update(rectangle_sketch(10, 10, corner=(10, 10)))
        self.assertEqual(self.call("sketch.create", params)["verification"]["recompute"], "ok")
        self.assertEqual(self.call("object.set", {"object": described["part"], "property": "Label", "value": "Frame"})["value"], "Frame")


class AdapterSkillTest(AdapterTestCase):
    def test_adapter_skill_is_listed_and_returned(self):
        skills = {s["name"]: s for s in self.call("skill_reference", {})["skills"]}
        self.assertEqual(skills["fakewb"], {"name": "fakewb", "source": "fakewb", "summary": "Make and read widgets."})
        self.assertIn("partdesign", skills)
        got = self.call("skill_reference", {"name": "fakewb"})
        with open(os.path.join(FIXTURES, "fakewb", "skill.md"), encoding="utf-8") as handle:
            self.assertEqual(got, {"name": "fakewb", "source": "fakewb", "markdown": handle.read()})
