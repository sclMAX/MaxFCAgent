# SPDX-License-Identifier: LGPL-3.0-only
"""fem.analysis, fem.material, fem.vacuum_permittivity and fem.element_geometry (wave 10 T1, S3): each tool,
refusals leave the document unchanged, one undo step per call."""

import json

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("fem.analysis", "fem.material", "fem.vacuum_permittivity", "fem.element_geometry")
STEEL = "92589471-a6cb-4bbc-b748-d425a17dea7d"  # CalculiX-Steel
STEEL_PATH = "Standard/Metal/Steel/CalculiX-Steel.FCMat"
CONCRETE_PATH = "Standard/Aggregate/Concrete-Generic.FCMat"
REBAR_PATH = "Standard/Aggregate/Reinforcement-FIB-B500.FCMat"
WATER_PATH = "Fluid/Water.FCMat"


class FemTestCase(DocTestCase):
    def create(self, tool, params):
        """Call a mutating tool; check its report and that one undo restores the document."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result

    def state(self):
        """Every object with its analysis members, references and material map: what a refusal must not change."""
        found = []
        for obj in sorted(self.doc.Objects, key=lambda o: o.Name):
            entry = [obj.Name, obj.Label]
            for prop in ("Group", "References", "Material", "Nonlinear", "Reinforcement"):
                if prop in obj.PropertiesList:
                    value = getattr(obj, prop)
                    entry.append(repr(sorted(value.items()) if isinstance(value, dict) else value))
            found.append(entry)
        return found, self.doc.UndoCount

    def refused(self, tool, params, code, path):
        before = self.state()
        err = self.call_error(tool, params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found, self.state()), (code, path, before), err.message)
        return err

    def obj(self, result):
        return self.doc.getObject(result["name"])

    def box(self, name="Box"):
        box = self.doc.addObject("Part::Box", name)
        box.Length, box.Width, box.Height = 100, 10, 10
        self.doc.recompute()
        return box

    def analysis(self):
        return self.call("fem.analysis", {})["name"]


class AnalysisTest(FemTestCase):
    def test_create_an_analysis_with_members(self):
        self.box()
        result = self.create("fem.analysis", {"name": "Static", "add": ["Box"]})
        obj = self.obj(result)
        self.assertEqual((result["label"], result["type"], obj.TypeId), ("Static", "Fem::FemAnalysis",
                                                                          "Fem::FemAnalysis"))  # fmt: skip
        self.assertEqual(result["members"], ["Box"])
        self.assertEqual([o.Name for o in obj.Group], ["Box"])

    def test_add_and_remove_members_of_an_existing_analysis(self):
        self.box()
        self.box("Other")
        name = self.analysis()
        result = self.create("fem.analysis", {"analysis": name, "add": ["Box", "Other"]})
        self.assertEqual(result["members"], ["Box", "Other"])
        result = self.create("fem.analysis", {"analysis": name, "remove": ["Box"]})
        self.assertEqual((result["name"], result["members"]), (name, ["Other"]))
        self.assertEqual([o.Name for o in self.doc.getObject(name).Group], ["Other"])

    def test_refusals_leave_the_document_unchanged(self):
        self.box()
        group = self.doc.addObject("App::DocumentObjectGroup", "Folder")
        group.addObject(self.box("Grouped"))
        first = self.analysis()
        second = self.call("fem.analysis", {"add": ["Box"]})["name"]
        for params, code, path in (
            ({"analysis": first}, "invalid_params", "params.add"),
            ({"analysis": first, "name": "Renamed", "add": ["Box"]}, "invalid_params", "params.name"),
            ({"analysis": "Nope", "add": ["Box"]}, "bad_reference", "params.analysis"),
            ({"analysis": "Box", "add": ["Box"]}, "bad_reference", "params.analysis"),
            ({"analysis": second, "add": ["Box"]}, "invalid_params", "params.add[0]"),
            ({"analysis": first, "add": ["Box"]}, "invalid_params", "params.add[0]"),
            ({"analysis": first, "add": ["Grouped"]}, "invalid_params", "params.add[0]"),
            ({"analysis": first, "add": [first]}, "invalid_params", "params.add[0]"),
            ({"analysis": first, "remove": ["Box"]}, "invalid_params", "params.remove[0]"),
            ({"analysis": first, "add": ["Nope"]}, "bad_reference", "params.add[0]"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.analysis", params, code, path)


class MaterialTest(FemTestCase):
    def test_solid_from_a_card_on_the_whole_model(self):
        name = self.analysis()
        result = self.create("fem.material", {"kind": "solid", "library": "System", "path": STEEL_PATH})
        obj = self.obj(result)
        self.assertEqual((obj.Category, obj.UUID, obj.MaterialName, obj.References), ("Solid", STEEL,
                                                                                     "CalculiX-Steel", []))
        self.assertEqual(App.Units.Quantity(obj.Material["YoungsModulus"]).getValueAs("MPa"), 210000)
        self.assertEqual((result["analysis"], result["fem_type"], result["references"]), (name,
                                                                                         "Fem::MaterialCommon", []))
        self.assertEqual(result["material"]["values"]["PoissonRatio"], "0.3")
        self.assertIn(obj, self.doc.getObject(name).Group)

    def test_solid_from_values_on_references(self):
        self.box()
        self.analysis()
        result = self.create("fem.material", {"kind": "solid", "name": "My steel", "references": [
            {"object": "Box", "sub": "Solid1"}], "values": {"YoungsModulus": "200 GPa", "PoissonRatio": 0.29,
            "Density": "7850 kg/m^3"}})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual(obj.References, [(self.doc.Box, ("Solid1",))])
        self.assertEqual(result["references"], [{"object": "Box", "subs": ["Solid1"]}])
        self.assertEqual((obj.Label, obj.MaterialName, obj.UUID), ("My steel", "My steel", ""))
        self.assertEqual(App.Units.Quantity(obj.Material["YoungsModulus"]).getValueAs("MPa"), 200000)
        self.assertEqual(float(obj.Material["PoissonRatio"]), 0.29)

    def test_values_override_the_card_and_a_name_reference_takes_every_solid(self):
        self.box()
        self.analysis()
        result = self.call("fem.material", {"kind": "solid", "uuid": STEEL, "references": ["Box"],
                                            "values": {"YoungsModulus": "190 GPa"}})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual(App.Units.Quantity(obj.Material["YoungsModulus"]).getValueAs("MPa"), 190000)
        self.assertEqual((obj.Material["PoissonRatio"], obj.UUID), ("0.3", ""))  # no longer the card itself
        self.assertEqual(obj.References, [(self.doc.Box, ("Solid1",))])

    def test_fluid_from_a_card(self):
        self.analysis()
        result = self.create("fem.material", {"kind": "fluid", "library": "System", "path": WATER_PATH})
        obj = self.obj(result)
        self.assertEqual((obj.Category, result["category"], obj.MaterialName), ("Fluid", "Fluid", "Water"))
        self.assertIn("KinematicViscosity", obj.Material)

    def test_reinforced_matrix_and_reinforcement(self):
        self.analysis()
        result = self.create("fem.material", {"kind": "reinforced", "library": "System", "path": CONCRETE_PATH,
                                              "reinforcement": {"library": "System", "path": REBAR_PATH}})
        obj = self.obj(result)
        self.assertEqual((result["fem_type"], obj.Category), ("Fem::MaterialReinforced", "Solid"))
        self.assertEqual(obj.MaterialName, "Concrete-Generic")
        self.assertEqual(obj.Reinforcement["Name"], "Reinforcement-FIB-B500")
        self.assertTrue(obj.ReinforcementUUID)
        self.assertEqual(result["reinforcement"]["name"], "Reinforcement-FIB-B500")
        values = self.call("fem.material", {"kind": "reinforced", "values": {"YoungsModulus": "30 GPa"},
                                            "reinforcement": {"values": {"YoungsModulus": "200 GPa"}}})
        self.assertEqual(self.obj(values).Reinforcement["YoungsModulus"], "200 GPa")

    def test_mechanical_nonlinear_on_a_solid_material(self):
        analysis = self.analysis()
        base = self.call("fem.material", {"kind": "solid", "uuid": STEEL})["name"]
        result = self.create("fem.material", {"kind": "nonlinear", "base": base, "model": "kinematic hardening",
                                              "yield_points": [[240, 0], [270, 0.025]]})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual(self.doc.getObject(base).Nonlinear, obj)
        self.assertEqual(list(obj.YieldPoints), ["240, 0", "270, 0.025"])
        self.assertEqual(obj.MaterialModelNonlinearity, "kinematic hardening")
        self.assertEqual((result["base"], result["fem_type"]), (base, "Fem::MaterialMechanicalNonlinear"))
        self.assertNotIn(obj, self.doc.getObject(analysis).Group)  # FEM reads it through the base's Nonlinear
        default = self.call("fem.material", {"kind": "nonlinear", "base": self.call(
            "fem.material", {"kind": "solid", "uuid": STEEL})["name"], "yield_points": [[240, 0]]})  # fmt: skip
        self.assertEqual(self.obj(default).MaterialModelNonlinearity, "isotropic hardening")

    def test_yield_points_are_stored_with_full_precision(self):
        self.analysis()
        base = self.call("fem.material", {"kind": "solid", "uuid": STEEL})["name"]
        result = self.call("fem.material", {"kind": "nonlinear", "base": base, "yield_points": [
            [240.1234567, 0.1234567], [241, 0.12345678]]})  # fmt: skip
        stored = ["240.1234567, 0.1234567", "241, 0.12345678"]  # '%g' made both strains 0.123457
        self.assertEqual((list(self.obj(result).YieldPoints), result["yield_points"]), (stored, stored))

    def test_an_integer_property_takes_a_whole_number(self):
        self.analysis()
        result = self.call("fem.material", {"kind": "solid", "values": {"OgdenExponent": 3}})
        self.assertEqual(self.obj(result).Material["OgdenExponent"], "3")
        result = self.call("fem.material", {"kind": "solid", "values": {"OgdenExponent": 4.0}})
        self.assertEqual(self.obj(result).Material["OgdenExponent"], "4")

    def test_the_analysis_is_named_when_there_are_several(self):
        self.analysis()
        second = self.analysis()
        result = self.call("fem.material", {"kind": "solid", "uuid": STEEL, "analysis": second})
        self.assertEqual(result["analysis"], second)
        self.assertEqual(self.doc.getObject(second).Group, [self.obj(result)])

    def test_no_analysis_is_refused(self):
        self.refused("fem.material", {"kind": "solid", "uuid": STEEL}, "invalid_params", "params.analysis")

    def test_refusals_leave_the_document_unchanged(self):
        self.box()
        sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        self.analysis()
        base = self.call("fem.material", {"kind": "solid", "uuid": STEEL})["name"]
        fluid = self.call("fem.material", {"kind": "fluid", "library": "System", "path": WATER_PATH})["name"]
        with_nonlinear = self.call("fem.material", {"kind": "solid", "uuid": STEEL})["name"]
        self.call("fem.material", {"kind": "nonlinear", "base": with_nonlinear, "yield_points": [[240, 0]]})
        for params, code, path in (
            ({"kind": "solid"}, "invalid_params", "params.uuid"),
            ({"kind": "solid", "uuid": "nope"}, "bad_reference", "params.uuid"),
            ({"kind": "solid", "values": {}}, "invalid_params", "params.values"),
            ({"kind": "solid", "values": {"YoungModulus": "1 GPa"}}, "invalid_params", "params.values.YoungModulus"),
            ({"kind": "solid", "values": {"YoungsModulus": "abc"}}, "invalid_params", "params.values.YoungsModulus"),
            ({"kind": "solid", "values": {"YoungsModulus": "7 kg"}}, "invalid_params", "params.values.YoungsModulus"),
            ({"kind": "solid", "values": {"YoungsModulus": "1 GPa + 1 kg"}}, "invalid_params",
             "params.values.YoungsModulus"),
            ({"kind": "solid", "values": {"YoungsModulus": 210}}, "invalid_params", "params.values.YoungsModulus"),
            ({"kind": "solid", "values": {"PoissonRatio": "x"}}, "invalid_params", "params.values.PoissonRatio"),
            ({"kind": "solid", "values": {"OgdenExponent": 2.5}}, "invalid_params",
             "params.values.OgdenExponent"),  # an Integer property
            ({"kind": "solid", "values": {"DiffuseColor": "(1, 0, 0)"}}, "invalid_params",
             "params.values.DiffuseColor"),
            ({"kind": "solid", "uuid": STEEL, "analysis": "Nope"}, "bad_reference", "params.analysis"),
            ({"kind": "solid", "uuid": STEEL, "references": [{"object": "Box", "sub": "Solid2"}]}, "bad_reference",
             "params.references[0].sub"),
            ({"kind": "solid", "uuid": STEEL, "references": [{"object": "Box", "sub": "Solid1"},
                                                             {"object": "Box", "sub": "Face1"}]},
             "invalid_params", "params.references[1].sub"),
            ({"kind": "solid", "uuid": STEEL, "references": ["Sketch"]}, "bad_reference", "params.references[0]"),
            ({"kind": "solid", "uuid": STEEL, "base": base}, "invalid_params", "params.base"),
            ({"kind": "reinforced", "uuid": STEEL}, "invalid_params", "params.reinforcement"),
            ({"kind": "reinforced", "uuid": STEEL, "reinforcement": {"uuid": "nope"}}, "bad_reference",
             "params.reinforcement.uuid"),
            ({"kind": "solid", "uuid": STEEL, "reinforcement": {"uuid": STEEL}}, "invalid_params",
             "params.reinforcement"),
            ({"kind": "nonlinear", "yield_points": [[240, 0]]}, "invalid_params", "params.base"),
            ({"kind": "nonlinear", "base": "Box", "yield_points": [[240, 0]]}, "invalid_params", "params.base"),
            ({"kind": "nonlinear", "base": fluid, "yield_points": [[240, 0]]}, "invalid_params", "params.base"),
            ({"kind": "nonlinear", "base": with_nonlinear, "yield_points": [[240, 0]]}, "invalid_params",
             "params.base"),
            ({"kind": "nonlinear", "base": base}, "invalid_params", "params.yield_points"),
            ({"kind": "nonlinear", "base": base, "yield_points": []}, "invalid_params", "params.yield_points"),
            ({"kind": "nonlinear", "base": base, "yield_points": [[240]]}, "invalid_params",
             "params.yield_points[0]"),
            ({"kind": "nonlinear", "base": base, "yield_points": [[0, 0]]}, "invalid_params",
             "params.yield_points[0]"),
            ({"kind": "nonlinear", "base": base, "yield_points": [[240, 0.1], [260, 0.05]]}, "invalid_params",
             "params.yield_points[1]"),
            ({"kind": "nonlinear", "base": base, "yield_points": [[240, 0]], "uuid": STEEL}, "invalid_params",
             "params.uuid"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.material", params, code, path)

    def test_two_analyses_need_a_name(self):
        self.analysis()
        self.analysis()
        err = self.refused("fem.material", {"kind": "solid", "uuid": STEEL}, "invalid_params", "params.analysis")
        self.assertIn("Analysis001", err.message)


class VacuumPermittivityTest(FemTestCase):
    def test_default_and_explicit_value(self):
        name = self.analysis()
        result = self.create("fem.vacuum_permittivity", {})
        obj = self.obj(result)
        self.assertAlmostEqual(obj.VacuumPermittivity.getValueAs("F/m") * 1e12, 8.85419, places=4)
        self.assertAlmostEqual(result["value"] * 1e12, 8.85419, places=4)
        self.assertEqual((result["fem_type"], result["analysis"]), ("Fem::ConstantVacuumPermittivity", name))
        result = self.create("fem.vacuum_permittivity", {"value": 8.9e-12})
        self.assertAlmostEqual(self.obj(result).VacuumPermittivity.getValueAs("F/m") * 1e12, 8.9, places=6)

    def test_refusals_leave_the_document_unchanged(self):
        self.refused("fem.vacuum_permittivity", {}, "invalid_params", "params.analysis")
        self.analysis()
        self.refused("fem.vacuum_permittivity", {"value": 0}, "invalid_params", "params.value")


class ElementGeometryTest(FemTestCase):
    def setUp(self):
        super().setUp()
        self.box()
        self.name = self.analysis()

    def test_beam_sections(self):
        result = self.create("fem.element_geometry", {"kind": "beam", "section": "rectangle", "width": 10,
                                                      "height": 20, "references": ["Box"]})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((obj.SectionType, obj.RectWidth.Value, obj.RectHeight.Value), ("Rectangular", 10, 20))
        self.assertEqual(len(obj.References[0][1]), 12)  # a name takes every edge
        self.assertEqual((result["fem_type"], result["analysis"]), ("Fem::ElementGeometry1D", self.name))
        self.assertIn(obj, self.doc.getObject(self.name).Group)
        circle = self.obj(self.create("fem.element_geometry", {"kind": "beam", "section": "circle", "diameter": 8}))
        self.assertEqual((circle.SectionType, circle.CircDiameter.Value, circle.References), ("Circular", 8, []))
        pipe = self.obj(self.create("fem.element_geometry", {"kind": "beam", "section": "pipe", "diameter": 30,
                                                             "thickness": 3, "references": [
                                                                 {"object": "Box", "sub": "Edge1"}]}))  # fmt: skip
        self.assertEqual((pipe.SectionType, pipe.PipeDiameter.Value, pipe.PipeThickness.Value), ("Pipe", 30, 3))
        self.assertEqual(pipe.References, [(self.doc.Box, ("Edge1",))])

    def test_beam_rotation(self):
        result = self.create("fem.element_geometry", {"kind": "rotation", "angle": 45, "references": [
            {"object": "Box", "sub": "Edge2"}]})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["fem_type"], obj.Rotation.getValueAs("deg")), ("Fem::ElementRotation1D", 45))

    def test_shell_thickness(self):
        result = self.create("fem.element_geometry", {"kind": "shell", "thickness": 2.5, "references": [
            {"object": "Box", "sub": "Face1"}, {"object": "Box", "sub": "Face2"}]})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["fem_type"], obj.Thickness.Value), ("Fem::ElementGeometry2D", 2.5))
        self.assertEqual(obj.References, [(self.doc.Box, ("Face1", "Face2"))])
        every_face = self.obj(self.call("fem.element_geometry", {"kind": "shell", "thickness": 1,
                                                                  "references": ["Box"]}))  # fmt: skip
        self.assertEqual(len(every_face.References[0][1]), 6)

    def test_fluid_section(self):
        result = self.create("fem.element_geometry", {"kind": "fluid", "liquid_type": "PIPE MANNING", "settings": {
            "ManningArea": 50, "ManningRadius": 2, "ManningCoefficient": 0.002}})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["fem_type"], obj.SectionType, obj.LiquidSectionType), ("Fem::ElementFluid1D",
                                                                                         "Liquid", "PIPE MANNING"))
        self.assertEqual((obj.ManningArea.Value, obj.ManningRadius.Value, obj.ManningCoefficient), (50, 2, 0.002))
        pump = self.obj(self.call("fem.element_geometry", {"kind": "fluid", "liquid_type": "LIQUID PUMP",
                                                           "settings": {"PumpFlowRate": [0, 1e-4],
                                                                        "PumpHeadLoss": [30, 20]}}))  # fmt: skip
        self.assertEqual(list(pump.PumpHeadLoss), [30, 20])
        inlet = self.obj(self.call("fem.element_geometry", {"kind": "fluid"}))
        self.assertEqual(inlet.LiquidSectionType, "PIPE INLET")

    def test_each_liquid_type_takes_its_own_settings(self):
        for liquid, setting, value in (
            ("PIPE MANNING", "ManningCoefficient", 0.01), ("PIPE ENLARGEMENT", "EnlargeArea1", 10),
            ("PIPE CONTRACTION", "ContractArea2", 10), ("PIPE INLET", "InletPressure", 2.5),
            ("PIPE OUTLET", "OutletPressure", 1.5), ("PIPE ENTRANCE", "EntranceArea", 10),
            ("PIPE DIAPHRAGM", "DiaphragmArea", 10), ("PIPE BEND", "BendAngle", 45),
            ("PIPE GATE VALVE", "GateValveClosingCoeff", 0.5), ("LIQUID PUMP", "PumpHeadLoss", [3, 2]),
            ("PIPE WHITE-COLEBROOK", "ColebrookeFormFactor", 1.5),
        ):  # fmt: skip
            with self.subTest(liquid=liquid):
                result = self.call("fem.element_geometry", {"kind": "fluid", "liquid_type": liquid,
                                                            "settings": {setting: value}})  # fmt: skip
                stored = getattr(self.obj(result), setting)
                stored = list(stored) if isinstance(value, list) else getattr(stored, "Value", stored)
                self.assertEqual((stored, result["settings"][setting]), (value, value))

    def test_refusals_leave_the_document_unchanged(self):
        for params, code, path in (
            ({"kind": "beam"}, "invalid_params", "params.section"),
            ({"kind": "beam", "section": "rectangle", "width": 10}, "invalid_params", "params.height"),
            ({"kind": "beam", "section": "rectangle", "width": 0, "height": 5}, "invalid_params", "params.width"),
            ({"kind": "beam", "section": "circle"}, "invalid_params", "params.diameter"),
            ({"kind": "beam", "section": "pipe", "diameter": 10, "thickness": 5}, "invalid_params",
             "params.thickness"),
            ({"kind": "beam", "section": "circle", "diameter": 5, "width": 3}, "invalid_params", "params.width"),
            ({"kind": "beam", "section": "circle", "diameter": 5, "references": [{"object": "Box", "sub": "Face1"}]},
             "bad_reference", "params.references[0].sub"),
            ({"kind": "rotation"}, "invalid_params", "params.angle"),
            ({"kind": "shell"}, "invalid_params", "params.thickness"),
            ({"kind": "shell", "thickness": 0}, "invalid_params", "params.thickness"),
            ({"kind": "shell", "thickness": 1, "angle": 3}, "invalid_params", "params.angle"),
            ({"kind": "fluid", "settings": {"ManningArea": 5}}, "invalid_params", "params.settings.ManningArea"),
            ({"kind": "fluid", "liquid_type": "PIPE MANNING", "settings": {"ManningArae": 5}}, "invalid_params",
             "params.settings.ManningArae"),
            ({"kind": "fluid", "liquid_type": "PIPE MANNING", "settings": {"ManningArea": -5}}, "invalid_params",
             "params.settings.ManningArea"),
            ({"kind": "fluid", "liquid_type": "PIPE INLET", "settings": {"InletPressureActive": 1}},
             "invalid_params", "params.settings.InletPressureActive"),
            ({"kind": "fluid", "liquid_type": "LIQUID PUMP", "settings": {"PumpFlowRate": ["a"]}}, "invalid_params",
             "params.settings.PumpFlowRate"),
            ({"kind": "fluid", "liquid_type": "PIPE BEND", "settings": {"BendAngle": "x"}}, "invalid_params",
             "params.settings.BendAngle"),
            ({"kind": "beam", "section": "circle", "diameter": 5, "analysis": "Nope"}, "bad_reference",
             "params.analysis"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.element_geometry", params, code, path)


class ExamplesTest(FemTestCase):
    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
