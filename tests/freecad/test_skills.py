# SPDX-License-Identifier: LGPL-3.0-only
"""S11 core skills: skill_reference lists and returns them, and every worked example runs.

Each fenced ```json block of a core skill is a ``batch`` call; it runs in a fresh document and must give a valid,
fully constrained model. This keeps the skills from going stale.
"""

import glob
import json
import os
import re
import shutil
import time
import unittest

import FreeCAD as App

import freecad.maxfcagent
from freecad.maxfcagent import skill_index
from freecad.maxfcagent.registry import ToolError
from freecad.maxfcagent.tools import build_registry, cam_common

from _cam_support import CamTestCase

SKILLS_DIR = os.path.join(os.path.dirname(freecad.maxfcagent.__file__), "skills")
JSON_BLOCK = re.compile(r"^```json\n(.*?)^```", re.S | re.M)


def examples(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(block) for block in JSON_BLOCK.findall(handle.read())]


class SkillReferenceTest(unittest.TestCase):
    def setUp(self):
        self.reg = build_registry()

    def test_lists_core_skills_with_their_frontmatter_descriptions(self):
        skills = {s["name"]: s for s in self.reg.call("skill_reference", {})["skills"]}
        for name in ("partdesign", "sketcher", "techdraw", "spreadsheet", "varset", "part", "cam"):
            with open(os.path.join(SKILLS_DIR, name + ".md"), encoding="utf-8") as handle:
                description = skill_index.frontmatter(handle.read())["description"]
            self.assertEqual(skills[name], {"name": name, "source": "core", "summary": description})
            self.assertTrue(description.startswith("Trigger: "), description)

    def test_the_index_names_skills_and_the_registry_description_does_not(self):
        doc = {c["id"]: c for c in self.reg.find("skill_reference")}["skill_reference"]["doc"]
        self.assertIn("Read the matching skill from the index before working", doc)
        for name in ("partdesign", "techdraw", "sketcher", "spreadsheet", "varset", "part", "cam"):
            self.assertNotIn(name, doc)

    def test_returns_the_markdown(self):
        with open(os.path.join(SKILLS_DIR, "partdesign.md"), encoding="utf-8") as handle:
            expected = handle.read()
        got = self.reg.call("skill_reference", {"name": "partdesign"})
        self.assertEqual(got, {"name": "partdesign", "source": "core", "markdown": expected})

    def test_unknown_skill_names_the_closest(self):
        with self.assertRaises(ToolError) as cm:
            self.reg.call("skill_reference", {"name": "partdesing"})
        self.assertEqual(cm.exception.code, "bad_reference")
        self.assertIn("partdesign", cm.exception.details["closest"])
        self.assertIn("partdesign", cm.exception.details["options"])


class SkillExamplesTest(unittest.TestCase):
    def test_core_skills_exist_with_worked_examples(self):
        paths = glob.glob(os.path.join(SKILLS_DIR, "*.md"))
        self.assertIn(os.path.join(SKILLS_DIR, "partdesign.md"), paths)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "partdesign.md"))), 2)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "sketcher.md"))), 2)
        self.assertIn(os.path.join(SKILLS_DIR, "techdraw.md"), paths)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "techdraw.md"))), 1)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "spreadsheet.md"))), 1)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "varset.md"))), 1)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "part.md"))), 2)
        self.assertGreaterEqual(len(examples(os.path.join(SKILLS_DIR, "cam.md"))), 2)

    def test_the_part_skill_names_every_part_tool(self):
        description = skill_index.frontmatter(skill_index.read(os.path.join(SKILLS_DIR, "part.md")))["description"]
        tools = [tool for tool in build_registry().ids() if tool.startswith("part.")]
        self.assertGreaterEqual(len(tools), 30)
        for tool in tools:
            self.assertIn(tool, description)

    def test_the_cam_skill_names_every_cam_tool(self):
        description = skill_index.frontmatter(skill_index.read(os.path.join(SKILLS_DIR, "cam.md")))["description"]
        tools = [tool for tool in build_registry().ids() if tool.startswith("cam.")]
        self.assertGreaterEqual(len(tools), 50)
        for tool in tools:
            self.assertIn(tool, description)

    def test_every_example_runs_and_gives_a_valid_model(self):
        reg = build_registry()
        for path in sorted(glob.glob(os.path.join(SKILLS_DIR, "*.md"))):
            if os.path.basename(path) == "cam.md":
                continue  # CamSkillExamplesTest runs them with the CAM directories in a temp dir
            for index, call in enumerate(examples(path)):
                with self.subTest(skill=os.path.basename(path), example=index):
                    self.assertEqual(call["command"], "batch")
                    doc_name = reg.call("document.create", {"name": "SkillExample"})["document"]
                    try:
                        result = reg.call(call["command"], call["params"])
                        json.dumps(result)
                        verification = result["verification"]
                        self.assertEqual(verification["recompute"], "ok", verification)
                        if os.path.basename(path) == "part.md":
                            # Part examples build at the document root, without sketches or bodies.
                            shown = [o.Shape for o in App.getDocument(doc_name).Objects
                                     if o.Visibility and hasattr(o, "Shape") and not o.Shape.isNull()]
                            self.assertTrue(shown)
                            for shape in shown:
                                self.assertTrue(shape.isValid())
                            continue
                        self.assertTrue(verification["sketches"])
                        for sketch in verification["sketches"]:
                            self.assertEqual(sketch["dof"], 0, sketch)
                            self.assertEqual(sketch["conflicting"] + sketch["redundant"] + sketch["malformed"], [], sketch)
                        bodies = [o for o in App.getDocument(doc_name).Objects if o.TypeId == "PartDesign::Body"]
                        self.assertTrue(bodies)
                        for body in bodies:
                            self.assertTrue(body.Shape.isValid())
                            self.assertEqual(len(body.Shape.Solids), 1)
                    finally:
                        App.closeDocument(doc_name)


class FemSkillExampleTest(unittest.TestCase):
    """The fem.md worked example continued past its batch, as the skill tells: fem.solve, fem.status until the run is
    done, then fem.results. The bundled ccx runs it (wave 10 L2); the numbers are the ones the skill states."""

    def test_the_cantilever_runs_and_reads_back_its_displacement_and_von_mises_stress(self):
        reg = build_registry()
        (call,) = examples(os.path.join(SKILLS_DIR, "fem.md"))
        doc_name = reg.call("document.create", {"name": "SkillExample"})["document"]
        try:
            self.assertEqual(reg.call(call["command"], call["params"])["verification"]["recompute"], "ok")
            self.assertTrue(reg.call("fem.solvers", {})["calculix"]["ccx"]["found"])
            status = reg.call("fem.solve", {})
            self.addCleanup(shutil.rmtree, status["working_dir"], True)
            deadline = time.monotonic() + 120
            while status["state"] == "running":
                self.assertLess(time.monotonic(), deadline, "the CalculiX run did not finish")
                time.sleep(0.05)
                status = reg.call("fem.status", {"run": status["run"]})
            self.assertEqual(status["state"], "done", status)
            fields = reg.call("fem.results", {"fields": ["Displacement", "von Mises Stress"]})["frames"][0]["fields"]
            self.assertAlmostEqual(fields["Displacement"]["max"], 0.95, delta=0.02)
            self.assertAlmostEqual(fields["Displacement"]["z"][0], -0.95, delta=0.02)
            self.assertAlmostEqual(fields["Displacement"]["max_at"][0], 200, places=6)
            self.assertAlmostEqual(fields["von Mises Stress"]["max"], 149, delta=15)
        finally:
            App.closeDocument(doc_name)


class CamSkillExamplesTest(CamTestCase):
    """The cam.md examples, with every CAM asset and machine directory in a temp dir (CamTestCase's class
    fixture): each leaves no Invalid object, and every operation with a tool controller has cutting moves."""

    def setUp(self):
        self.reg = build_registry()

    def tearDown(self):
        pass

    def test_every_cam_example_runs_and_gives_cutting_operations(self):
        for index, call in enumerate(examples(os.path.join(SKILLS_DIR, "cam.md"))):
            with self.subTest(example=index):
                self.assertEqual(call["command"], "batch")
                doc_name = self.reg.call("document.create", {"name": "SkillExample"})["document"]
                try:
                    result = self.reg.call(call["command"], call["params"])
                    json.dumps(result)
                    verification = result["verification"]
                    self.assertEqual((verification["recompute"], verification["invalid_objects"]), ("ok", []))
                    doc = App.getDocument(doc_name)
                    self.assertEqual([o.Name for o in doc.Objects if "Invalid" in o.State or "Error" in o.State], [])
                    jobs = cam_common.jobs(doc)
                    self.assertTrue(jobs)
                    for job in jobs:
                        ops = [op for op in job.Operations.Group if getattr(op, "ToolController", None) is not None]
                        self.assertTrue(ops)
                        for op in ops:
                            self.assertGreater(cam_common.path_info(op)["moves"], 0, op.Name)
                finally:
                    App.closeDocument(doc_name)
