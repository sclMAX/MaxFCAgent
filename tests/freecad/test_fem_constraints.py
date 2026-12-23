# SPDX-License-Identifier: LGPL-3.0-only
"""fem.mechanical_constraint, fem.thermal_constraint, fem.flow_constraint and fem.electromagnetic_constraint (wave 10
T2, S4): every constraint type on references with its parameters, refusals leave the document unchanged, one undo
step per call. No constraint needs an external program, so nothing here depends on one (L4)."""

import json
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools import fem_constraints

from test_fem_analysis import FemTestCase

TOOLS = ("fem.mechanical_constraint", "fem.thermal_constraint", "fem.flow_constraint",
         "fem.electromagnetic_constraint")  # fmt: skip
MECH, THERMAL, FLOW, EM = TOOLS


def q(value, unit):
    """A FreeCAD quantity in ``unit``, as a float."""
    return float(value.getValueAs(unit))


class ConstraintTestCase(FemTestCase):
    def setUp(self):
        super().setUp()
        self.box()  # 100 x 10 x 10: Face1 is x = 0, Edge1 runs along z at the origin
        cyl = self.doc.addObject("Part::Cylinder", "Cyl")  # Face1 cylindrical, Face2 and Face3 planar
        cyl.Radius, cyl.Height = 10, 50
        self.doc.recompute()
        self.analysis_name = self.analysis()

    def made(self, tool, params, fem_type):
        """Create a constraint; check its type, analysis and undo step; return (FreeCAD object, result)."""
        result = self.create(tool, params)
        obj = self.obj(result)
        self.assertEqual((result["fem_type"], result["analysis"], result["constraint_type"]),
                         (fem_type, self.analysis_name, params["type"]))  # fmt: skip
        self.assertIn(obj, self.doc.getObject(self.analysis_name).Group)
        return obj, result


class MechanicalTest(ConstraintTestCase):
    def test_fixed_on_faces_and_a_whole_object(self):
        obj, result = self.made(MECH, {"type": "fixed", "name": "Clamp", "references": [
            {"object": "Box", "sub": "Face1"}]}, "Fem::ConstraintFixed")  # fmt: skip
        self.assertEqual((obj.Label, obj.References), ("Clamp", [(self.doc.Box, ("Face1",))]))
        self.assertEqual(result["references"], [{"object": "Box", "subs": ["Face1"]}])
        every = self.obj(self.call(MECH, {"type": "fixed", "references": ["Box"]}))
        self.assertEqual(len(every.References[0][1]), 6)  # a name takes every face

    def test_force_with_a_direction_edge(self):
        obj, result = self.made(MECH, {"type": "force", "references": [{"object": "Box", "sub": "Face2"}],
                                       "values": {"Force": "1000 N", "Direction": {"object": "Box", "sub": "Edge1"},
                                                  "Reversed": True}}, "Fem::ConstraintForce")  # fmt: skip
        self.assertEqual(q(obj.Force, "N"), 1000)
        self.assertEqual((obj.Direction, obj.Reversed), ((self.doc.Box, ["Edge1"]), True))
        self.assertEqual(result["values"]["Direction"], {"object": "Box", "subs": ["Edge1"]})
        self.assertEqual(result["values"]["Force"], "1000 N")

    def test_pressure_and_amplitude_switch(self):
        obj, result = self.made(MECH, {"type": "pressure", "references": [{"object": "Box", "sub": "Face6"}],
                                       "values": {"Pressure": "2 MPa", "AmplitudeValues": [[0, 0], [1, 0.5]]}},
                                "Fem::ConstraintPressure")  # fmt: skip
        self.assertEqual(q(obj.Pressure, "MPa"), 2)
        self.assertEqual((list(obj.AmplitudeValues), obj.EnableAmplitude), (["0, 0", "1, 0.5"], True))
        self.assertEqual(result["values"]["EnableAmplitude"], True)

    def test_rows_are_stored_at_full_precision(self):
        rows = [[0.1234567, 0.98765432], [0.1234568, 1]]  # distinct times that %g would make equal
        obj, result = self.made(MECH, {"type": "force", "references": [{"object": "Box", "sub": "Face2"}],
                                       "values": {"AmplitudeValues": rows}}, "Fem::ConstraintForce")  # fmt: skip
        self.assertEqual(list(obj.AmplitudeValues), ["0.1234567, 0.98765432", "0.1234568, 1"])
        self.assertEqual(result["values"]["AmplitudeValues"], rows)
        contact, _ = self.made(MECH, {"type": "contact", "references": [{"object": "Box", "sub": "Face2"}],
                                      "master": {"object": "Cyl", "sub": "Face2"},
                                      "values": {"ThermalContactConductance": [[1.23456789, 2e-7, 300.000001]]}},
                               "Fem::ConstraintContact")  # fmt: skip
        self.assertEqual(list(contact.ThermalContactConductance), ["1.23456789, 2e-07, 300.000001"])

    def test_displacement_values_unlock_their_axis(self):
        obj, result = self.made(MECH, {"type": "displacement", "references": [{"object": "Box", "sub": "Face1"}],
                                       "values": {"xDisplacement": "0.5 mm", "zRotation": "2 deg",
                                                  "yDisplacementFormula": "0.1*tx"}},
                                "Fem::ConstraintDisplacement")  # fmt: skip
        self.assertEqual((q(obj.xDisplacement, "mm"), obj.xFree), (0.5, False))
        self.assertEqual((q(obj.zRotation, "deg"), obj.rotzFree), (2, False))
        self.assertEqual((obj.yDisplacementFormula, obj.hasYFormula, obj.yFree), ("0.1*tx", True, False))
        self.assertEqual((obj.zFree, obj.rotxFree), (True, True))  # untouched axes stay free
        self.assertEqual(result["values"]["xFree"], False)

    def test_contact_and_tie_take_slave_references_and_a_master(self):
        obj, _ = self.made(MECH, {"type": "contact", "references": [{"object": "Box", "sub": "Face2"}],
                                  "master": {"object": "Cyl", "sub": "Face2"},
                                  "values": {"SurfaceBehavior": "Hard", "FrictionCoefficient": 0.3,
                                             "StickSlope": "1 GPa/m"}}, "Fem::ConstraintContact")  # fmt: skip
        self.assertEqual(obj.References, [(self.doc.Box, ("Face2",)), (self.doc.Cyl, ("Face2",))])
        self.assertEqual((obj.SurfaceBehavior, obj.FrictionCoefficient, obj.Friction), ("Hard", 0.3, True))
        self.assertEqual(q(obj.StickSlope, "GPa/m"), 1)
        tie, result = self.made(MECH, {"type": "tie", "references": [{"object": "Box", "sub": "Face1"},
                                                                     {"object": "Cyl", "sub": "Face3"}],
                                       "master": {"object": "Box", "sub": "Face3"},
                                       "values": {"Tolerance": "0.5 mm"}}, "Fem::ConstraintTie")  # fmt: skip
        # FEM reads the last element as the master, so it stays last although Box comes first
        self.assertEqual(tie.References, [(self.doc.Box, ("Face1",)), (self.doc.Cyl, ("Face3",)),
                                          (self.doc.Box, ("Face3",))])  # fmt: skip
        self.assertEqual(q(tie.Tolerance, "mm"), 0.5)
        self.assertEqual(result["master"], {"object": "Box", "subs": ["Face3"]})

    def test_a_master_on_the_slaves_object_stays_last(self):
        def flat(obj):  # FEM reads References element by element (meshtools.pair_obj_reference), the last as master
            return [(o.Name, sub) for o, subs in obj.References for sub in subs]

        for kind in ("contact", "tie"):
            with self.subTest(kind=kind):
                obj = self.obj(self.create(MECH, {"type": kind, "references": [{"object": "Box", "sub": "Face3"},
                                                                               {"object": "Box", "sub": "Face1"}],
                                                  "master": {"object": "Box", "sub": "Face2"}}))  # fmt: skip
                self.assertEqual(flat(obj), [("Box", "Face3"), ("Box", "Face1"), ("Box", "Face2")])
        # contact: master and slave may be the same face (self contact, FEM's meshsetsgetter); it stays last
        obj = self.obj(self.create(MECH, {"type": "contact", "references": ["Box"],
                                          "master": {"object": "Box", "sub": "Face3"}}))  # fmt: skip
        self.assertEqual(flat(obj)[-1], ("Box", "Face3"))
        self.assertEqual(len(flat(obj)), 7)

    def test_spring_bearing_gear_pulley(self):
        spring, _ = self.made(MECH, {"type": "spring", "references": [{"object": "Box", "sub": "Face2"}],
                                     "values": {"NormalStiffness": "100 N/mm", "ElmerStiffness": "Normal Stiffness"}},
                              "Fem::ConstraintSpring")  # fmt: skip
        self.assertEqual((q(spring.NormalStiffness, "N/mm"), spring.ElmerStiffness), (100, "Normal Stiffness"))
        bearing, _ = self.made(MECH, {"type": "bearing", "references": [{"object": "Cyl", "sub": "Face1"}],
                                      "values": {"AxialFree": True}}, "Fem::ConstraintBearing")  # fmt: skip
        self.assertEqual((bearing.AxialFree, bearing.Radius), (True, 10))  # FreeCAD computes the radius
        gear, _ = self.made(MECH, {"type": "gear", "references": [{"object": "Cyl", "sub": "Face1"}],
                                   "values": {"Diameter": 80, "Force": 500, "ForceAngle": 20}},
                            "Fem::ConstraintGear")  # fmt: skip
        self.assertEqual((gear.Diameter, gear.Force, gear.ForceAngle), (80, 500, 20))
        pulley, _ = self.made(MECH, {"type": "pulley", "references": [{"object": "Cyl", "sub": "Face1"}],
                                     "values": {"Diameter": 200, "OtherDiameter": 50, "CenterDistance": 300,
                                                "IsDriven": True}}, "Fem::ConstraintPulley")  # fmt: skip
        self.assertEqual((pulley.Diameter, pulley.OtherDiameter, pulley.IsDriven), (200, 50, True))

    def test_plane_rotation_transform_rigid_body(self):
        plane, _ = self.made(MECH, {"type": "plane_rotation", "references": [{"object": "Box", "sub": "Face1"}]},
                             "Fem::ConstraintPlaneRotation")  # fmt: skip
        self.assertEqual(plane.References, [(self.doc.Box, ("Face1",))])
        transform, _ = self.made(MECH, {"type": "transform", "references": [{"object": "Cyl", "sub": "Face1"}],
                                        "values": {"TransformType": "Cylindrical"}},
                                 "Fem::ConstraintTransform")  # fmt: skip
        self.assertEqual(transform.TransformType, "Cylindrical")
        rigid, _ = self.made(MECH, {"type": "rigid_body", "references": [{"object": "Box", "sub": "Face2"}],
                                    "values": {"ReferenceNode": [100, 5, 5], "ForceX": "10 N", "MomentZ": "2 N*m",
                                               "Rotation": {"axis": [0, 0, 1], "angle": 30}}},
                             "Fem::ConstraintRigidBody")  # fmt: skip
        self.assertEqual((q(rigid.ForceX, "N"), rigid.TranslationalModeX), (10, "Load"))
        self.assertEqual((q(rigid.MomentZ, "N*m"), rigid.RotationalModeZ), (2, "Load"))
        self.assertEqual(rigid.ReferenceNode, App.Vector(100, 5, 5))
        self.assertAlmostEqual(rigid.Rotation.Angle, 0.5235987755982988)

    def test_self_weight_centrifugal_section_print(self):
        weight, result = self.made(MECH, {"type": "self_weight", "values": {"GravityDirection": [0, -1, 0]}},
                                   "Fem::ConstraintSelfWeight")  # fmt: skip
        self.assertEqual((weight.GravityDirection, result["references"]), (App.Vector(0, -1, 0), []))
        centrif, _ = self.made(MECH, {"type": "centrifugal", "values": {"RotationFrequency": "50 Hz", "RotationAxis":
                                      {"object": "Box", "sub": "Edge1"}}}, "Fem::ConstraintCentrif")  # fmt: skip
        self.assertEqual((q(centrif.RotationFrequency, "Hz"), centrif.RotationAxis),
                         (50, [(self.doc.Box, ("Edge1",))]))  # fmt: skip
        self.assertEqual(centrif.References, [])  # none: the whole model
        section, _ = self.made(MECH, {"type": "section_print", "references": [{"object": "Box", "sub": "Face3"}],
                                      "values": {"Variable": "Heat Flux"}}, "Fem::ConstraintSectionPrint")  # fmt: skip
        self.assertEqual(section.Variable, "Heat Flux")

    def test_refusals_leave_the_document_unchanged(self):
        face = [{"object": "Box", "sub": "Face1"}]
        for params, code, path in (
            ({"type": "fixed"}, "invalid_params", "params.references"),
            ({"type": "fixed", "references": []}, "invalid_params", "params.references"),
            ({"type": "fixed", "references": [{"object": "Box", "sub": "Solid1"}]}, "bad_reference",
             "params.references[0].sub"),
            ({"type": "pressure", "references": [{"object": "Box", "sub": "Edge1"}]}, "bad_reference",
             "params.references[0].sub"),
            ({"type": "fixed", "references": face, "analysis": "Nope"}, "bad_reference", "params.analysis"),
            ({"type": "fixed", "references": face, "master": face[0]}, "invalid_params", "params.master"),
            ({"type": "fixed", "references": face, "values": {"Force": "1 N"}}, "invalid_params",
             "params.values.Force"),
            ({"type": "self_weight", "references": face}, "invalid_params", "params.references"),
            ({"type": "contact", "references": face}, "invalid_params", "params.master"),
            ({"type": "contact", "references": face, "master": "Box"}, "invalid_params", "params.master"),
            ({"type": "force", "references": face, "values": {"Forse": "1 N"}}, "invalid_params",
             "params.values.Forse"),
            ({"type": "force", "references": face, "values": {"Force": 10}}, "invalid_params", "params.values.Force"),
            ({"type": "force", "references": face, "values": {"Force": "10 mm"}}, "invalid_params",
             "params.values.Force"),
            ({"type": "force", "references": face, "values": {"Force": "1 N + 1 mm"}}, "invalid_params",
             "params.values.Force"),
            ({"type": "force", "references": face, "values": {"Force": "ten"}}, "invalid_params",
             "params.values.Force"),
            ({"type": "force", "references": face, "values": {"DirectionVector": [1, 0, 0]}}, "invalid_params",
             "params.values.DirectionVector"),
            ({"type": "force", "references": face, "values": {"Direction": "Box"}}, "invalid_params",
             "params.values.Direction"),
            ({"type": "force", "references": face, "values": {"Reversed": 1}}, "invalid_params",
             "params.values.Reversed"),
            ({"type": "displacement", "references": face, "values": {"xDisplacement": "1 mm", "xFree": True}},
             "invalid_params", "params.values.xDisplacement"),
            ({"type": "pressure", "references": face, "values": {"AmplitudeValues": [[0, 0, 1]]}}, "invalid_params",
             "params.values.AmplitudeValues"),
            ({"type": "contact", "references": face, "master": {"object": "Box", "sub": "Face2"},
              "values": {"SurfaceBehavior": "Soft"}}, "invalid_params", "params.values.SurfaceBehavior"),
            ({"type": "bearing", "references": face}, "invalid_params", "params.references"),
            ({"type": "bearing", "references": ["Cyl"]}, "invalid_params", "params.references"),
            ({"type": "bearing", "references": [{"object": "Cyl", "sub": "Face1"}], "values": {"Radius": 3}},
             "invalid_params", "params.values.Radius"),
            ({"type": "plane_rotation", "references": [{"object": "Cyl", "sub": "Face1"}]}, "invalid_params",
             "params.references"),
            ({"type": "transform", "references": face, "values": {"TransformType": "Cylindrical"}},
             "invalid_params", "params.references"),
            ({"type": "rigid_body", "references": face, "values": {"ReferenceNode": [1, 2]}}, "invalid_params",
             "params.values.ReferenceNode"),
            ({"type": "rigid_body", "references": face, "values": {"Rotation": {"axis": [0, 0, 1]}}},
             "invalid_params", "params.values.Rotation"),
            ({"type": "centrifugal", "values": {"RotationFrequency": "5 Hz"}}, "invalid_params",
             "params.values.RotationAxis"),
            ({"type": "tie", "references": face, "master": {"object": "Box", "sub": "Face2"},
              "values": {"Sectors": 1.5}}, "invalid_params", "params.values.Sectors"),
            ({"type": "tie", "references": face, "master": face[0]}, "invalid_params", "params.master"),
            ({"type": "tie", "references": ["Box"], "master": {"object": "Box", "sub": "Face2"}}, "invalid_params",
             "params.master"),
            ({"type": "displacement", "references": face, "values": {"xDisplacement": "1 mm",
                                                                     "xDisplacementFormula": "0.1*tx"}},
             "invalid_params", "params.values.xDisplacementFormula"),
            ({"type": "displacement", "references": face, "values": {"zDisplacementFormula": "0.1*tx",
                                                                     "zDisplacement": "1 mm"}},
             "invalid_params", "params.values.zDisplacement"),
            ({"type": "displacement", "references": face, "values": {"yDisplacement": "1 mm", "hasYFormula": True}},
             "invalid_params", "params.values.yDisplacement"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused(MECH, params, code, path)


class ThermalTest(ConstraintTestCase):
    def test_temperature_and_concentrated_flux(self):
        obj, _ = self.made(THERMAL, {"type": "temperature", "references": [{"object": "Box", "sub": "Vertex1"}],
                                     "values": {"Temperature": "350 K"}}, "Fem::ConstraintTemperature")  # fmt: skip
        self.assertEqual((q(obj.Temperature, "K"), obj.ConstraintType), (350, "Temperature"))
        flux = self.obj(self.call(THERMAL, {"type": "temperature", "references": ["Box"],
                                            "values": {"ConcentratedHeatFlux": "5 W"}}))  # fmt: skip
        self.assertEqual((q(flux.ConcentratedHeatFlux, "W"), flux.ConstraintType), (5, "Flux"))

    def test_heat_flux_modes(self):
        obj, _ = self.made(THERMAL, {"type": "heat_flux", "references": [{"object": "Box", "sub": "Face2"}],
                                     "values": {"FilmCoef": "10 W/m^2/K", "AmbientTemp": "293 K"}},
                           "Fem::ConstraintHeatflux")  # fmt: skip
        self.assertEqual((q(obj.FilmCoef, "W/m^2/K"), q(obj.AmbientTemp, "K"), obj.ConstraintType),
                         (10, 293, "Convection"))  # fmt: skip
        flux = self.obj(self.call(THERMAL, {"type": "heat_flux", "references": [{"object": "Box", "sub": "Face2"}],
                                            "values": {"DistributedHeatFlux": "200 W/m^2"}}))  # fmt: skip
        self.assertEqual(flux.ConstraintType, "Flux")

    def test_initial_temperature_and_body_heat_source(self):
        obj, result = self.made(THERMAL, {"type": "initial_temperature", "values": {"InitialTemperature": "290 K",
                                          "FinalTemperature": "310 K"}}, "Fem::ConstraintInitialTemperature")
        self.assertEqual((q(obj.InitialTemperature, "K"), q(obj.FinalTemperature, "K")), (290, 310))
        self.assertEqual((obj.EnableFinalTemperature, result["references"]), (True, []))
        heat, _ = self.made(THERMAL, {"type": "body_heat_source", "references": ["Box"],
                                      "values": {"TotalPower": "20 W"}}, "Fem::ConstraintBodyHeatSource")
        self.assertEqual((q(heat.TotalPower, "W"), heat.Mode), (20, "Total Power"))
        self.assertEqual(heat.References, [(self.doc.Box, ("Solid1",))])  # a name takes every solid

    def test_refusals_leave_the_document_unchanged(self):
        face = [{"object": "Box", "sub": "Face2"}]
        for params, code, path in (
            ({"type": "temperature"}, "invalid_params", "params.references"),
            ({"type": "temperature", "references": face, "values": {"Temperature": "1 W"}}, "invalid_params",
             "params.values.Temperature"),
            ({"type": "temperature", "references": face, "values": {"Temperature": "350 K",
                                                                    "ConstraintType": "Flux"}},
             "invalid_params", "params.values.Temperature"),
            ({"type": "heat_flux", "references": face, "values": {"ConstraintType": "Radiant"}}, "invalid_params",
             "params.values.ConstraintType"),
            ({"type": "initial_temperature", "references": face}, "invalid_params", "params.references"),
            ({"type": "body_heat_source", "references": [{"object": "Box", "sub": "Edge1"}]}, "bad_reference",
             "params.references[0].sub"),
            ({"type": "body_heat_source", "values": {"Mode": 1}}, "invalid_params", "params.values.Mode"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused(THERMAL, params, code, path)


class FlowTest(ConstraintTestCase):
    def test_flow_velocity_and_initial_flow_velocity(self):
        obj, _ = self.made(FLOW, {"type": "flow_velocity", "references": [{"object": "Box", "sub": "Face1"}],
                                  "values": {"VelocityX": "1 m/s", "VelocityZFormula": "Variable Coordinate 2; "
                                             "Real MATC \"tx*0.1\"", "NormalToBoundary": False}},
                           "Fem::ConstraintFlowVelocity")  # fmt: skip
        self.assertEqual((q(obj.VelocityX, "m/s"), obj.VelocityXUnspecified), (1, False))
        self.assertEqual((obj.VelocityZHasFormula, obj.VelocityZUnspecified), (True, False))
        self.assertEqual(obj.VelocityYUnspecified, True)
        initial, _ = self.made(FLOW, {"type": "initial_flow_velocity", "values": {"VelocityY": "0.2 m/s"}},
                               "Fem::ConstraintInitialFlowVelocity")  # fmt: skip
        self.assertEqual((q(initial.VelocityY, "m/s"), initial.VelocityYUnspecified, initial.References),
                         (0.2, False, []))  # fmt: skip

    def test_initial_pressure_and_fluid_boundary(self):
        obj, _ = self.made(FLOW, {"type": "initial_pressure", "references": ["Box"], "values": {"Pressure": "1 bar"}},
                           "Fem::ConstraintInitialPressure")  # fmt: skip
        self.assertEqual(q(obj.Pressure, "kPa"), 100)
        boundary, _ = self.made(FLOW, {"type": "fluid_boundary", "references": [{"object": "Box", "sub": "Face1"}],
                                       "values": {"BoundaryType": "outlet", "BoundaryValue": 2.5,
                                                  "ThermalBoundaryType": "fixedValue", "TemperatureValue": 300}},
                                "Fem::ConstraintFluidBoundary")  # fmt: skip
        self.assertEqual((boundary.BoundaryType, boundary.BoundaryValue), ("outlet", 2.5))
        self.assertEqual((boundary.ThermalBoundaryType, boundary.TemperatureValue), ("fixedValue", 300))

    def test_refusals_leave_the_document_unchanged(self):
        face = [{"object": "Box", "sub": "Face1"}]
        for params, code, path in (
            ({"type": "flow_velocity"}, "invalid_params", "params.references"),
            ({"type": "flow_velocity", "references": face, "values": {"VelocityX": "1 m/s",
                                                                       "VelocityXUnspecified": True}},
             "invalid_params", "params.values.VelocityX"),
            ({"type": "flow_velocity", "references": face, "values": {"VelocityX": "1 m/s",
                                                                      "VelocityXFormula": "Real 1"}},
             "invalid_params", "params.values.VelocityXFormula"),
            ({"type": "initial_flow_velocity", "values": {"VelocityZFormula": "Real 1", "VelocityZ": "1 m/s"}},
             "invalid_params", "params.values.VelocityZ"),
            ({"type": "initial_pressure", "values": {"Pressure": "1 m"}}, "invalid_params",
             "params.values.Pressure"),
            ({"type": "fluid_boundary", "references": face, "values": {"BoundaryValue": "2"}}, "invalid_params",
             "params.values.BoundaryValue"),
            ({"type": "fluid_boundary", "references": [{"object": "Box", "sub": "Edge1"}]}, "bad_reference",
             "params.references[0].sub"),
            ({"type": "fluid_boundary", "references": face, "values": {"DirectionVector": [0, 1, 0]}},
             "invalid_params", "params.values.DirectionVector"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused(FLOW, params, code, path)


class ElectromagneticTest(ConstraintTestCase):
    def test_current_density_custom_and_normal(self):
        obj, _ = self.made(EM, {"type": "current_density", "references": ["Box"],
                                "values": {"CurrentDensity_re_3": "1e6 A/m^2"}},
                           "Fem::ConstraintCurrentDensity")  # fmt: skip
        self.assertEqual((q(obj.CurrentDensity_re_3, "A/m^2"), obj.EnableCurrentDensity_3, obj.Mode),
                         (1e6, True, "Custom"))  # fmt: skip
        self.assertEqual(obj.EnableCurrentDensity_1, False)
        normal = self.obj(self.call(EM, {"type": "current_density", "references": [{"object": "Box",
                                         "sub": "Face1"}], "values": {"NormalCurrentDensity_re": "5 A/m^2"}}))
        self.assertEqual(normal.Mode, "Normal")

    def test_electric_charge_density_and_magnetization(self):
        obj, _ = self.made(EM, {"type": "electric_charge_density", "references": [{"object": "Box", "sub": "Face1"}],
                                "values": {"InterfaceChargeDensity": "1e-6 C/m^2"}},
                           "Fem::ConstraintElectricChargeDensity")  # fmt: skip
        self.assertEqual((q(obj.InterfaceChargeDensity, "C/m^2"), obj.Mode), (1e-6, "Interface"))
        magnet, _ = self.made(EM, {"type": "magnetization", "references": ["Box"],
                                   "values": {"Magnetization_re_1": "1000 A/m"}},
                              "Fem::ConstraintMagnetization")  # fmt: skip
        self.assertEqual((q(magnet.Magnetization_re_1, "A/m"), magnet.EnableMagnetization_1), (1000, True))

    def test_electromagnetic_potential_and_flux(self):
        obj, _ = self.made(EM, {"type": "electromagnetic", "references": [{"object": "Box", "sub": "Face1"}],
                                "values": {"Potential": "12 V", "CapacitanceBody": 1}},
                           "Fem::ConstraintElectromagnetic")  # fmt: skip
        self.assertEqual((q(obj.Potential, "V"), obj.PotentialEnabled), (12, True))
        self.assertEqual((obj.CapacitanceBody, obj.CapacitanceBodyEnabled), (1, True))
        flux = self.obj(self.call(EM, {"type": "electromagnetic", "references": [{"object": "Box", "sub": "Face2"}],
                                       "values": {"ElectricFluxDensity": "1e-3 C/m^2"}}))  # fmt: skip
        self.assertEqual(flux.BoundaryCondition, "Neumann")

    def test_refusals_leave_the_document_unchanged(self):
        face = [{"object": "Box", "sub": "Face1"}]
        for params, code, path in (
            ({"type": "electromagnetic"}, "invalid_params", "params.references"),
            ({"type": "electromagnetic", "references": face, "values": {"Potential": "1 A"}}, "invalid_params",
             "params.values.Potential"),
            ({"type": "electromagnetic", "references": face, "values": {"CapacitanceBody": True}},
             "invalid_params", "params.values.CapacitanceBody"),
            ({"type": "electric_charge_density", "references": face, "values": {"Concentrated": True}},
             "invalid_params", "params.values.Concentrated"),
            ({"type": "current_density", "references": face, "values": {"CurrentDensity_re_1": "1 A/m^2",
                                                                        "Mode": "Normal"}},
             "invalid_params", "params.values.CurrentDensity_re_1"),
            ({"type": "magnetization", "references": [{"object": "Box", "sub": "Edge1"}]}, "bad_reference",
             "params.references[0].sub"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused(EM, params, code, path)


def _mappings():
    """(type, property, value, {switch: value it sets}) for every value that turns a switch or mode on (D3)."""
    found = [(kind, "AmplitudeValues", [[0, 0], [1, 1]], {"EnableAmplitude": True})
             for kind in ("force", "pressure", "displacement", "temperature", "heat_flux", "initial_temperature",
                          "body_heat_source", "rigid_body")]  # fmt: skip
    for a in "xyz":
        A = a.upper()
        found += [("displacement", a + "Displacement", "1 mm", {a + "Free": False, "has%sFormula" % A: False}),
                  ("displacement", a + "DisplacementFormula", "0.1*tx", {a + "Free": False, "has%sFormula" % A: True}),
                  ("displacement", a + "Rotation", "1 deg", {"rot%sFree" % a: False}),
                  ("rigid_body", "Force" + A, "1 N", {"TranslationalMode" + A: "Load"}),
                  ("rigid_body", "Moment" + A, "1 N*m", {"RotationalMode" + A: "Load"})]  # fmt: skip
        for kind in ("flow_velocity", "initial_flow_velocity"):
            v = "Velocity" + A
            found += [(kind, v, "1 m/s", {v + "Unspecified": False, v + "HasFormula": False}),
                      (kind, v + "Formula", "Real 1", {v + "Unspecified": False, v + "HasFormula": True})]
    for i in "123":
        for part in ("re", "im"):
            found += [("current_density", "CurrentDensity_%s_%s" % (part, i), "1 A/m^2",
                       {"EnableCurrentDensity_" + i: True, "Mode": "Custom"}),
                      ("magnetization", "Magnetization_%s_%s" % (part, i), "1 A/m", {"EnableMagnetization_" + i: True}),
                      ("electromagnetic", "AV_%s_%s" % (part, i), "1 Wb/m", {"EnableAV_" + i: True}),
                      ("electromagnetic", "Magnetic_%s_%s" % (part, i), "1 T", {"EnableMagnetic_" + i: True})]
    for part in ("re", "im"):
        found += [("current_density", "NormalCurrentDensity_" + part, "1 A/m^2", {"Mode": "Normal"}),
                  ("electromagnetic", "AV_" + part, "1 V", {"EnableAV": True})]
    placement = {"position": [0, 0, 0], "axis": [0, 0, 1], "angle": 0}
    return found + [
        ("electromagnetic", "Potential", "1 V", {"PotentialEnabled": True, "BoundaryCondition": "Dirichlet"}),
        ("electromagnetic", "CapacitanceBody", 2, {"CapacitanceBodyEnabled": True}),
        ("electromagnetic", "ElectricFluxDensity", "1 C/m^2", {"BoundaryCondition": "Neumann"}),
        ("electric_charge_density", "InterfaceChargeDensity", "1 C/m^2", {"Mode": "Interface"}),
        ("electric_charge_density", "SourceChargeDensity", "1 C/m^3", {"Mode": "Source"}),
        ("body_heat_source", "DissipationRate", "1 W/kg", {"Mode": "Dissipation Rate"}),
        ("body_heat_source", "TotalPower", "1 W", {"Mode": "Total Power"}),
        ("temperature", "Temperature", "300 K", {"ConstraintType": "Temperature"}),
        ("temperature", "ConcentratedHeatFlux", "1 W", {"ConstraintType": "Flux"}),
        ("heat_flux", "DistributedHeatFlux", "1 W/m^2", {"ConstraintType": "Flux"}),
        ("heat_flux", "FilmCoef", "1 W/m^2/K", {"ConstraintType": "Convection"}),
        ("heat_flux", "Emissivity", 0.5, {"ConstraintType": "Radiation"}),
        ("initial_temperature", "FinalTemperature", "310 K", {"EnableFinalTemperature": True}),
        ("contact", "FrictionCoefficient", 0.3, {"Friction": True}),
        ("contact", "StickSlope", "1 GPa/m", {"Friction": True}),
        ("contact", "ThermalContactConductance", [[1, 2]], {"EnableThermalContact": True}),
        ("tie", "Sectors", 4, {"CyclicSymmetry": True}),
        ("tie", "ConnectedSectors", 2, {"CyclicSymmetry": True}),
        ("tie", "SymmetryAxis", placement, {"CyclicSymmetry": True}),
    ]  # fmt: skip


class SwitchTest(ConstraintTestCase):
    FAMILY = {kind: tool for tool in TOOLS for kind, spec in fem_constraints.TYPES.items()
              if tool == "fem.%s_constraint" % spec[0]}  # fmt: skip

    def params(self, kind, values):
        params = {"type": kind, "values": values}
        if kind != "initial_temperature":
            params["references"] = [{"object": "Box", "sub": "Face1"}]
        if kind in ("contact", "tie"):
            params["master"] = {"object": "Box", "sub": "Face2"}
        return params

    def test_every_value_turns_its_switch_on(self):
        for kind, prop, value, switches in _mappings():
            with self.subTest(kind=kind, prop=prop):
                result = self.call(self.FAMILY[kind], self.params(kind, {prop: value}))
                obj = self.obj(result)
                self.assertEqual({s: getattr(obj, s) for s in switches}, switches)
                self.assertEqual(result["values"], dict(switches, **{prop: value}))
                stored = getattr(obj, prop)
                if isinstance(value, str) and isinstance(stored, App.Units.Quantity):
                    self.assertEqual(stored, App.Units.Quantity(value))
                elif not isinstance(value, (list, dict)):
                    self.assertEqual(stored, value)

    def test_a_misnamed_switch_is_an_execution_error_that_changes_nothing(self):
        bad = {"Temperature": (("NoSuchSwitch", True),)}
        with mock.patch.dict(fem_constraints._IMPLIES["temperature"], bad):
            before = self.state()
            err = self.call_error(THERMAL, self.params("temperature", {"Temperature": "300 K"}))
        self.assertEqual((err.code, self.state()), ("execution_error", before), err.message)
        self.assertIn("NoSuchSwitch", err.message)


class ConstraintExamplesTest(FemTestCase):
    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])

    def test_no_analysis_is_refused(self):
        self.box()
        self.refused(MECH, {"type": "fixed", "references": ["Box"]}, "invalid_params", "params.analysis")
