# SPDX-License-Identifier: LGPL-3.0-only
"""cam.profile, cam.pocket, cam.pocket_shape, cam.mill_face, cam.mill_facing, cam.adaptive, cam.slot and
cam.helix (wave 4, T4). The model: 50x50x10 block, top face at z 10, a pocket floor at z 6, a 10 mm hole."""

from unittest import mock

from freecad.maxfcagent.tools import cam_ops_2d

from _cam_support import CamTestCase


def cut_levels(op):
    """Z of every feed move that sets Z, rounded to the micron."""
    return sorted({round(c.Parameters["Z"], 3) for c in op.Path.Commands if c.Name in ("G1", "G2", "G3")
                   and "Z" in c.Parameters})  # fmt: skip


class Ops2dTest(CamTestCase):
    def setUp(self):
        super().setUp()
        self.top, self.floor = self.face((0, 0, 1), 10), self.face((0, 0, 1), 6)

    def checked(self, tool, params, op_type):
        result = self.call(tool, params)
        op = self.doc.getObject(result["name"])
        self.assertIn(op, self.job.Operations.Group)
        self.assertEqual((result["type"], result["job"], result["verification"]["recompute"]), (op_type, self.job.Name, "ok"))
        self.assertEqual(result["tool_controller"], self.job.Tools.Group[0].Name)
        self.assertEqual(result["path"]["commands"], len(op.Path.Commands))
        self.assertGreater(result["path"]["moves"], 1)
        return result, op

    def test_profile_without_base_follows_the_model_outline_at_the_given_depths(self):
        result, op = self.checked("cam.profile", {"label": "Outline", "final_depth": 2, "step_down": 3,
                                                  "direction": "CCW", "coolant_mode": "Flood"}, "Profile")  # fmt: skip
        self.assertEqual((op.Label, result["label"], result["base"]), ("Outline", "Outline", []))
        self.assertEqual((op.FinalDepth.Value, op.StepDown.Value, op.Direction, op.CoolantMode), (2, 3, "CCW", "Flood"))
        self.assertEqual((result["final_depth"], result["step_down"], result["start_depth"]), (2, 3, 11))
        self.assertEqual(result["settings"], {"direction": "CCW", "coolant_mode": "Flood"})
        self.assertEqual(cut_levels(op), [2, 5, 8])

    def test_profile_inside_a_face_of_the_original_with_rough_and_finishing_passes(self):
        params = {"base": [{"object": "Part", "sub": self.floor}], "side": "Inside", "num_passes": 2, "stepover": 1,
                  "finishing_passes": 1, "finishing_offset": 0.2, "offset_extra": 0.5}  # fmt: skip
        result, op = self.checked("cam.profile", params, "Profile")
        clone = self.job.Model.Group[0]
        self.assertEqual(op.Base, [(clone, (self.floor,))])
        self.assertEqual(result["base"], [{"object": "Part", "sub": self.floor}])
        self.assertEqual((op.Side, op.NumPasses, op.Stepover.Value, op.FinishingPasses), ("Inside", 2, 1, 1))
        self.assertEqual(result["final_depth"], 6)

    def test_settings_26_3_would_ignore_are_errors(self):
        floor = [{"object": "Part", "sub": self.floor}]
        for tool, params, path, words in (
            ("cam.profile", {"stepover": 1}, "params.stepover", ["num_passes"]),
            ("cam.profile", {"side": "Inside"}, "params.side", ["base"]),
            ("cam.profile", {"finishing_offset": 0.2}, "params.finishing_offset", ["finishing_passes"]),
            ("cam.pocket", {"base": floor, "clearing_pattern": "Offset", "angle": 30}, "params.angle",
             ["clearing_pattern"]),
            ("cam.pocket", {"base": floor, "start_at": "Edge"}, "params.start_at", ["Offset"]),
            # Audited: "pass_extension" is a CAM setting, not a password (added nosec B105)
            ("cam.mill_facing", {"clearing_pattern": "Spiral Circular", "pass_extension": 2},  # nosec B105
             "params.pass_extension", ["Spiral"]),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.assertUnchanged(tool, params, "invalid_params", path, words)

    def test_pocket_3d_and_pocket_shape_clear_the_pocket_floor(self):
        floor = [{"object": "Part", "sub": self.floor}]
        result, op = self.checked("cam.pocket", {"base": floor, "step_down": 2, "clearing_pattern": "Offset",
                                                 "step_over": 40, "cut_mode": "Conventional"}, "Pocket")  # fmt: skip
        self.assertEqual((op.ClearingPattern, op.StepOver, op.CutMode), ("Offset", 40, "Conventional"))
        self.assertEqual((result["final_depth"], cut_levels(op)[0]), (6, 6))
        result, op = self.checked("cam.pocket_shape", {"base": floor, "clearing_pattern": "ZigZag", "angle": 90,
                                                       "finishing_passes": 1}, "PocketShape")  # fmt: skip
        self.assertEqual((op.ClearingPattern, op.Angle, op.FinishingPasses), ("ZigZag", 90, 1))
        clone, model = self.job.Model.Group[0], self.shape(self.model)
        loop = ["Edge%d" % i for i, e in enumerate(model.Edges, 1)
                if any(e.isSame(f) for f in model.getElement(self.floor).Edges)]  # fmt: skip
        result, op = self.checked("cam.pocket_shape", {"base": [{"object": "Part", "sub": e} for e in loop]},
                                  "PocketShape")  # fmt: skip
        self.assertEqual((op.Base, result["final_depth"]), ([(clone, tuple(loop))], 6))

    def test_mill_face_and_mill_facing(self):
        result, op = self.checked("cam.mill_face", {"base": [{"object": "Part", "sub": self.top}],
                                                    "boundary_shape": "Stock", "step_over": 30}, "MillFace")  # fmt: skip
        self.assertEqual((op.BoundaryShape, op.StepOver, result["final_depth"]), ("Stock", 30, 10))
        result, op = self.checked("cam.mill_facing", {"clearing_pattern": "Bidirectional", "step_over": 30,
                                                      "axial_stock_to_leave": 0.5}, "MillFacing")  # fmt: skip
        self.assertEqual((op.ClearingPattern, op.AxialStockToLeave.Value, result["base"]), ("Bidirectional", 0.5, []))
        self.assertEqual(cut_levels(op)[0], 10.5)
        self.assertUnchanged("cam.mill_facing", {"base": [{"object": "Part", "sub": self.top}]}, "invalid_params",
                             "params.base")  # fmt: skip

    def test_adaptive_clears_the_pocket_floor(self):
        result, op = self.checked("cam.adaptive", {"base": [{"object": "Part", "sub": self.floor}], "step_over": 30,
                                                   "stock_to_leave": 0.2, "operation_type": "Clearing"}, "Adaptive")  # fmt: skip
        self.assertEqual((op.StepOverPercent, op.StockToLeave.Value, op.OperationType), (30, 0.2, "Clearing"))
        self.assertEqual(result["settings"]["step_over"], 30)
        self.assertEqual(cut_levels(op)[0], 6)

    def test_slot_inside_the_pocket_and_a_slot_that_collides_with_the_model_is_refused(self):
        floor = [{"object": "Part", "sub": self.floor}]
        result, op = self.checked("cam.slot", {"base": floor, "extend_start": -2.6, "extend_end": -2.6}, "Slot")
        self.assertEqual((op.ExtendPathStart.Value, op.ExtendPathEnd.Value, result["final_depth"]), (-2.6, -2.6, 6))
        self.assertUnchanged("cam.slot", {"base": floor}, "execution_error", None, ["collides", "extend_start"])

    def test_helix_mills_the_hole_and_needs_a_round_hole(self):
        params = {"base": [{"object": "Part", "sub": self.hole_wall()}], "cut_mode": "Climb", "step_over": 30,
                  "max_pitch": 2}  # fmt: skip
        result, op = self.checked("cam.helix", params, "Helix")
        self.assertEqual((op.CutMode, op.StepOver, op.HelixMaxPitch.Value), ("Climb", 30, 2))
        self.assertEqual((result["final_depth"], cut_levels(op)[0]), (0, 0))
        self.assertNotIn("step_down", result)
        self.assertUnchanged("cam.helix", {"base": [{"object": "Part", "sub": self.floor}]}, "invalid_params",
                             "params.base[0].sub", ["cylindrical", "circular"])  # fmt: skip

    def test_a_value_26_3_overwrites_on_recompute_is_an_error(self):
        # Without clearing its expression, 26.3 silently puts FinalDepth back to OpFinalDepth (probed).
        with mock.patch.object(cam_ops_2d, "_set", lambda op, prop, value: setattr(op, prop, value)):
            self.assertUnchanged("cam.profile", {"final_depth": 2}, "execution_error", "params.final_depth",
                                 ["did not keep", "-1"])  # fmt: skip

    def test_bad_calls_name_the_field_and_change_nothing(self):
        floor = [{"object": "Part", "sub": self.floor}]
        for tool, params, code, path, words in (
            ("cam.pocket", {}, "invalid_params", "params.base", []),
            ("cam.pocket", {"base": []}, "invalid_params", "params.base", ["face"]),
            ("cam.pocket", {"base": [{"object": "Part", "sub": "Vertex1"}]}, "bad_reference", "params.base[0].sub", []),
            ("cam.pocket", {"base": [{"object": "Nope", "sub": "Face1"}]}, "bad_reference", "params.base[0].object", []),
            ("cam.profile", {"start_depth": 4, "final_depth": 5}, "invalid_params", "params.final_depth",
             ["start_depth"]),
            ("cam.profile", {"step_down": 0}, "invalid_params", "params.step_down", ["> 0"]),
            ("cam.helix", {"base": floor, "step_down": 1}, "invalid_params", "params.step_down", []),
            ("cam.helix", {"base": [{"object": "Part", "sub": self.hole_wall()}], "max_pitch": 0}, "invalid_params",
             "params.max_pitch", ["> 0"]),
            ("cam.profile", {"tool_controller": "TC9"}, "bad_reference", "params.tool_controller", []),
            ("cam.pocket", {"base": floor, "step_over": 0}, "invalid_params", "params.step_over", []),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.assertUnchanged(tool, params, code, path, words)

    def test_catalog_search_finds_each_operation(self):
        for tool, query in (("cam.profile", "cam profile contour"), ("cam.pocket", "cam pocket 3d"),
                            ("cam.pocket_shape", "cam pocket shape"), ("cam.mill_face", "cam mill face"),
                            ("cam.mill_facing", "cam mill facing stock"), ("cam.adaptive", "cam adaptive clearing"),
                            ("cam.slot", "cam slot"), ("cam.helix", "cam helix hole")):  # fmt: skip
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                self.assertIn("Example:", found["doc"])
