# SPDX-License-Identifier: LGPL-3.0-only
"""assembly.exploded_view_* / simulation_* (wave 6 T4, S7, S8): GUI-only. Headless every call is refused with the
GUI-required error and the document stays unchanged; parameter errors are reported first. The GUI behaviour is
checked by the wave's GUI macro."""

import json

import UtilsAssembly

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import GUI_REQUIRED

from test_assembly import AssemblyTestCase

TOOLS = ("assembly.exploded_view_create", "assembly.exploded_view_step", "assembly.simulation_create",
         "assembly.simulation_motion", "assembly.simulation_generate", "assembly.simulation_frame")  # fmt: skip


class MotionTestCase(AssemblyTestCase):
    def setUp(self):
        super().setUp()
        self.first, self.second = self.link("Box"), self.link("Box2")
        self.call("assembly.ground", {"assembly": self.asm, "component": self.first})
        self.revolute = self.joint("Revolute")
        asm = self.doc.getObject(self.asm)
        # Stand-ins for a view and a simulation, which only the GUI classes can build: the tools find them by name
        # in the assembly's groups.
        UtilsAssembly.getViewGroup(asm).newObject("App::FeaturePython", "Exploded_View")
        UtilsAssembly.getSimulationGroup(asm).newObject("App::FeaturePython", "Simulation")
        self.doc.recompute()

    def joint(self, kind):
        return self.call("assembly.create_joint", {"assembly": self.asm, "type": kind, "reference1": {
            "component": self.first, "element": "Face2"}, "reference2": {"component": self.second,
            "element": "Face1"}})["name"]  # fmt: skip

    def valid(self):
        """Valid params for every tool."""
        return {
            "assembly.exploded_view_create": {"assembly": self.asm, "label": "Explode"},
            "assembly.exploded_view_step": {"assembly": self.asm, "view": "Exploded_View", "components": [self.second],
                                            "translation": [0, 0, 20]},
            "assembly.simulation_create": {"assembly": self.asm, "start": 0, "end": 2, "step": 0.05, "fps": 24},
            "assembly.simulation_motion": {"assembly": self.asm, "simulation": "Simulation", "joint": self.revolute,
                                           "formula": "2*time"},
            "assembly.simulation_generate": {"assembly": self.asm, "simulation": "Simulation"},
            "assembly.simulation_frame": {"assembly": self.asm, "simulation": "Simulation", "frame": 10},
        }  # fmt: skip


class HeadlessTest(MotionTestCase):
    def test_every_tool_is_refused_without_the_gui_and_nothing_changes(self):
        for tool, params in self.valid().items():
            with self.subTest(tool=tool):
                before = self.snapshot()
                err = self.call_error(tool, params)
                self.assertEqual(err.code, GUI_REQUIRED)
                self.assertIn("%s needs the FreeCAD GUI" % tool, err.message)
                self.assertIn("nothing was changed", err.message)
                self.assertEqual(self.snapshot(), before)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 20) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])


class ParamsTest(MotionTestCase):
    """Parameter errors are reported before the GUI check, so they are the same headless."""

    def step(self, **params):
        return dict({"assembly": self.asm, "view": "Exploded_View", "components": [self.second]}, **params)

    def test_exploded_view_step_params(self):
        for params, code, path, text in (
            (self.step(translation=[0, 0, 5], distance=3), "invalid_params", "params.distance", "Radial"),
            (self.step(), "invalid_params", "params.translation", "translation or a rotation"),
            (self.step(rotation={"axis": [0, 0, 0], "angle": 90}), "invalid_params", "params.rotation.axis", "0, 0"),
            (self.step(type="Radial"), "invalid_params", "params.distance", "Radial step needs a distance"),
            (self.step(type="Radial", distance=0), "invalid_params", "params.distance", "greater than 0"),
            (self.step(type="Radial", distance=5, translation=[1, 0, 0]), "invalid_params", "params.translation",
             "Normal"),
            (self.step(translation=[1, 0, 0], components=["Nope"]), "bad_reference", "params.components[0]", "Nope"),
            (self.step(translation=[1, 0, 0], components=[self.second, self.second]), "invalid_params",
             "params.components", "none twice"),
            (self.step(translation=[1, 0, 0], components=[]), "invalid_params", "params.components", "one or more"),
            (self.step(translation=[1, 0, 0], view="Nope"), "bad_reference", "params.view", "Exploded_View"),
        ):  # fmt: skip
            with self.subTest(path=path, text=text):
                err = self.refused("assembly.exploded_view_step", params, code, path)
                self.assertIn(text, err.message)

    def test_simulation_create_times(self):
        for extra, path in (({"start": 1, "end": 1}, "params.end"), ({"step": 0}, "params.step"),
                            ({"step": 5}, "params.step"), ({"tolerance": 0}, "params.tolerance")):  # fmt: skip
            with self.subTest(path=path, extra=extra):
                self.refused("assembly.simulation_create", dict({"assembly": self.asm}, **extra), "invalid_params",
                             path)  # fmt: skip

    def test_simulation_motion_joint_and_type(self):
        fixed = self.joint("Fixed")
        motion = {"assembly": self.asm, "simulation": "Simulation", "formula": "time"}
        err = self.refused("assembly.simulation_motion", dict(motion, joint=fixed), "invalid_params", "params.joint")
        self.assertIn("Revolute (Angular), Slider (Linear), Cylindrical (Angular, Linear)", err.message)
        err = self.refused("assembly.simulation_motion", dict(motion, joint=self.revolute, type="Linear"),
                           "invalid_params", "params.type")  # fmt: skip
        self.assertIn("a Revolute joint takes: Angular", err.message)
        self.refused("assembly.simulation_motion", dict(motion, joint=self.revolute, formula=" "), "invalid_params",
                     "params.formula")  # fmt: skip
        self.refused("assembly.simulation_motion", dict(motion, joint="Nope"), "bad_reference", "params.joint")
        self.refused("assembly.simulation_motion", dict(motion, joint=self.revolute, simulation="Nope"),
                     "bad_reference", "params.simulation")  # fmt: skip
        for tool, extra in (("assembly.simulation_generate", {}), ("assembly.simulation_frame", {"frame": 0})):
            self.refused(tool, dict({"assembly": self.asm, "simulation": "Nope"}, **extra), "bad_reference",
                         "params.simulation")  # fmt: skip
