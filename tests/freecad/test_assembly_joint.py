# SPDX-License-Identifier: LGPL-3.0-only
"""assembly.create_joint / edit_joint / delete_joint (wave 6 T2, S3, S4): every 26.3 joint type, its applicable
properties, edit, delete and references into nested components."""

import json

import JointObject

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools.assembly import SOLVE_CODES

from test_assembly import AssemblyTestCase


class JointTestCase(AssemblyTestCase):
    def setUp(self):
        super().setUp()
        self.first, self.second = self.link("Box"), self.link("Box2")
        self.call("assembly.ground", {"assembly": self.asm, "component": self.first})

    def joint(self, kind, **props):
        """Params of a ``kind`` joint from Box's +X face (x=10) to Box2's -X face (x=50)."""
        return dict({"assembly": self.asm, "type": kind, "reference1": {"component": self.first, "element": "Face2"},
                     "reference2": {"component": self.second, "element": "Face1"}}, **props)  # fmt: skip

    def placement(self, name):
        return self.doc.getObject(name).Placement


class CreateTest(JointTestCase):
    def test_every_joint_type_is_created_with_its_references_and_a_solve_report(self):
        self.assertEqual(len(JointObject.JointTypes), 13)
        for kind in JointObject.JointTypes:
            with self.subTest(type=kind):
                result = self.mutate("assembly.create_joint", self.joint(kind))
                joint = self.doc.getObject(result["name"])
                self.assertEqual((joint.JointType, result["type"]), (kind, kind))
                self.assertIn(joint, self.doc.getObject(self.asm).Group[0].Group)
                refs = sorted([(joint.Reference1[0].Name, joint.Reference1[1]), (joint.Reference2[0].Name,
                              joint.Reference2[1])])  # fmt: skip
                self.assertEqual(refs, [(self.first, ["Face2", "Face2"]), (self.second, ["Face1", "Face1"])])
                self.assertEqual(result["references"], [[r[0].Name, r[1]] for r in (joint.Reference1,
                                 joint.Reference2)])  # fmt: skip
                self.assertIn(result["solve"]["code"], SOLVE_CODES)
                self.assertEqual(result["solve"]["meaning"], SOLVE_CODES[result["solve"]["code"]])
                self.doc.undo()  # one joint at a time between the two boxes

    def test_distance_moves_the_part(self):
        result = self.mutate("assembly.create_joint", self.joint("Distance", distance=5))
        self.assertEqual(result["solve"], {"code": 0, "meaning": "solved"})
        self.assertAlmostEqual(self.placement(self.second).Base.x, 15, places=6)

    def test_angle_turns_the_part(self):
        self.mutate("assembly.create_joint", self.joint("Angle", angle=30))
        self.assertAlmostEqual(self.placement(self.second).Rotation.getYawPitchRoll()[0], 30, places=6)

    def test_fixed_offset_shifts_the_part_along_the_joint_axis(self):
        self.mutate("assembly.create_joint", self.joint("Fixed", offset=5))
        self.assertAlmostEqual(self.placement(self.second).Base.x, 5, places=6)

    def test_slider_limits_and_rotation(self):
        name = self.mutate("assembly.create_joint", self.joint("Slider", length_min=-2, length_max=8,
                                                               rotation=90))["name"]  # fmt: skip
        joint = self.doc.getObject(name)
        self.assertEqual((joint.EnableLengthMin, joint.EnableLengthMax), (True, True))
        self.assertEqual((joint.LengthMin.Value, joint.LengthMax.Value), (-2, 8))
        self.assertAlmostEqual(joint.Offset2.Rotation.getYawPitchRoll()[0], 90, places=6)

    def test_gears_radii_and_revolute_angle_limits(self):
        gears = self.doc.getObject(self.call("assembly.create_joint", self.joint("Gears", distance=10,
                                                                                 distance2=20))["name"])  # fmt: skip
        self.assertEqual((gears.Distance.Value, gears.Distance2.Value), (10, 20))
        self.doc.undo()
        revolute = self.doc.getObject(self.call("assembly.create_joint", self.joint("Revolute", angle_min=-45,
                                                                                    angle_max=45))["name"])  # fmt: skip
        self.assertEqual((revolute.EnableAngleMin, revolute.AngleMin.Value, revolute.AngleMax.Value), (True, -45, 45))

    def test_reverse_flips_the_moving_part(self):
        self.mutate("assembly.create_joint", self.joint("Slider", reverse=True))
        self.assertAlmostEqual(abs(self.placement(self.second).Rotation.getYawPitchRoll()[0]), 180, places=6)

    def test_a_property_that_does_not_apply_is_refused_naming_the_ones_that_do(self):
        err = self.refused("assembly.create_joint", self.joint("Distance", angle=30), "invalid_params", "params.angle")
        self.assertIn("Distance joint accepts: distance, reverse", err.message)
        err = self.refused("assembly.create_joint", self.joint("Ball", distance=1), "invalid_params", "params.distance")
        self.assertIn("Ball joint accepts: none", err.message)

    def test_bad_references_are_refused(self):
        for ref, path in (({"component": "Nope", "element": "Face1"}, "params.reference2.component"),
                          ({"component": self.second, "element": "Face99"}, "params.reference2.element"),
                          ({"component": self.second, "element": "Face1", "vertex": "Edge1"},
                           "params.reference2.vertex")):  # fmt: skip
            with self.subTest(path=path):
                self.refused("assembly.create_joint", self.joint("Fixed", reference2=ref), "bad_reference", path)

    def test_a_body_inside_an_app_part(self):
        made = self.call("assembly.new_part", {"assembly": self.asm, "name": "Bracket"})
        body = self.doc.getObject(made["body"])
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = next(o for o in body.Group if o.TypeId == "Sketcher::SketchObject")
        pad.Length = 5
        self.doc.recompute()
        ref = {"component": "%s.%s" % (made["name"], body.Name), "element": "Face1", "vertex": "Vertex1"}
        result = self.mutate("assembly.create_joint", self.joint("Fixed", reference2=ref))
        self.assertIn([made["name"], ["Body.Face1", "Body.Vertex1"]], result["references"])
        self.assertEqual(result["solve"]["code"], 0)


class EditDeleteTest(JointTestCase):
    def make(self, kind, **props):
        return self.call("assembly.create_joint", self.joint(kind, **props))["name"]

    def test_edit_changes_a_property_and_undo_restores_it(self):
        name = self.make("Distance", distance=5)
        result = self.call("assembly.edit_joint", {"assembly": self.asm, "joint": name, "distance": 20})
        self.assertEqual((result["name"], result["solve"]["code"]), (name, 0))
        self.assertAlmostEqual(self.placement(self.second).Base.x, 30, places=6)
        self.doc.undo()
        self.assertEqual(self.doc.getObject(name).Distance.Value, 5)
        self.assertAlmostEqual(self.placement(self.second).Base.x, 15, places=6)

    def test_edit_changes_the_references(self):
        name = self.make("Fixed")
        ref = {"component": self.second, "element": "Face2"}
        result = self.call("assembly.edit_joint", {"assembly": self.asm, "joint": name, "reference2": ref})
        self.assertIn([self.second, ["Face2", "Face2"]], result["references"])
        self.assertIn(result["solve"]["code"], SOLVE_CODES)

    def test_edit_refuses_a_property_of_another_type_and_unknown_joints(self):
        name = self.make("Revolute")
        err = self.refused("assembly.edit_joint", {"assembly": self.asm, "joint": name, "distance": 3},
                           "invalid_params", "params.distance")  # fmt: skip
        self.assertIn("Revolute joint accepts: offset, angle_min, angle_max, reverse", err.message)
        self.refused("assembly.edit_joint", {"assembly": self.asm, "joint": "Nope", "angle_min": 1}, "bad_reference",
                     "params.joint")  # fmt: skip

    def test_delete_removes_the_joint_and_undo_restores_it(self):
        name = self.make("Distance", distance=5)
        result = self.call("assembly.delete_joint", {"assembly": self.asm, "joint": name})
        self.assertEqual(result["removed"], name)
        self.assertIsNone(self.doc.getObject(name))
        self.assertIn(result["solve"]["code"], SOLVE_CODES)
        self.doc.undo()
        self.assertEqual(self.doc.getObject(name).JointType, "Distance")

    def test_grounded_and_rigid_group_joints_are_refused(self):
        grounded = self.call("assembly.list", {"assembly": self.asm})["joints"][0]["name"]
        rigid = self.call("assembly.rigid_group", {"assembly": self.asm, "components": [self.first,
                          self.second]})["name"]  # fmt: skip
        for joint, tool, extra in ((grounded, "assembly.edit_joint", {"reverse": True}),
                                   (grounded, "assembly.delete_joint", {}),
                                   (rigid, "assembly.edit_joint", {"reverse": True})):  # fmt: skip
                with self.subTest(joint=joint, tool=tool):
                    err = self.refused(tool, dict({"assembly": self.asm, "joint": joint}, **extra), "invalid_params",
                                       "params.joint")  # fmt: skip
                    self.assertIn("assembly.", err.message)

    def test_delete_joint_dissolves_a_rigid_group(self):
        rigid = self.call("assembly.rigid_group", {"assembly": self.asm, "components": [self.first,
                          self.second]})["name"]  # fmt: skip
        result = self.mutate("assembly.delete_joint", {"assembly": self.asm, "joint": rigid})
        self.assertEqual(result["removed"], rigid)
        self.assertIsNone(self.doc.getObject(rigid))
        self.doc.undo()
        self.assertIsNotNone(self.doc.getObject(rigid))

    def test_examples_match_their_schemas(self):
        for tool in ("assembly.create_joint", "assembly.edit_joint", "assembly.delete_joint"):
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 20) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
