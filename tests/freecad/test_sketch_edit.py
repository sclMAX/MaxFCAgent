# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 1 T9: sketch.edit changes an existing sketch in one transaction."""

import json
import math

from _support import DocTestCase, rectangle_sketch

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import INVALID_PARAMS

# rectangle_sketch(20, 10): constraints 0-7 are the rectangle's own, 8-9 the lock, 10 the width, 11 the height.
WIDTH, HEIGHT = 10, 11
HOLE = {"type": "circle", "center": [10, 5], "radius": 2}


class SketchEditTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]

    def plate(self, extra=(), extra_constraints=()):
        """A 20x10 rectangle sketch (plus ``extra`` geometry) padded 5 mm; returns (sketch, pad)."""
        params = {"body": self.body, "plane": "XY"}
        params.update(rectangle_sketch(20, 10))
        params["geometry"] += list(extra)
        params["constraints"] += list(extra_constraints)
        sketch = self.call("sketch.create", params)["name"]
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 5})["name"]
        return sketch, pad

    def edit(self, sketch, *operations):
        return self.call("sketch.edit", {"sketch": sketch, "operations": list(operations)})

    def volume(self, name):
        shape = self.shape(name)
        self.assertTrue(shape.isValid())
        return shape.Volume

    def state(self, sketch):
        obj = self.doc.getObject(sketch)
        constraints = [(c.Type, c.First, c.Second, c.Value, c.Name, c.Driving) for c in obj.Constraints]
        geometry = [(type(g).__name__, obj.getConstruction(i)) for i, g in enumerate(obj.Geometry)]
        return self.snapshot(), geometry, constraints

    def test_set_value_changes_the_width_and_the_pad_follows(self):
        sketch, pad = self.plate()
        result = self.edit(sketch, {"op": "set_value", "constraint": WIDTH, "value": 30})
        self.assertEqual(result["name"], sketch)
        self.assertEqual(result["operations"], [{"op": "set_value", "constraint": WIDTH, "value": 30}])
        self.assertEqual(result["solver"]["dof"], 0)
        self.assertAlmostEqual(self.volume(pad), 30 * 10 * 5, places=6)

    def test_add_circle_and_diameter_to_an_existing_sketch(self):
        sketch, pad = self.plate()
        result = self.edit(
            sketch,
            {"op": "add_geometry", "geometry": [HOLE]},
            {
                "op": "add_constraints",
                "constraints": [{"type": "diameter", "geo1": 4, "value": 4}, {"type": "lock", "geo1": 4, "pos1": "center"}],
            },
        )
        self.assertEqual(
            result["operations"],
            [
                {"op": "add_geometry", "geometry": [4], "geometry_map": ["geometry[0]"], "constraints": []},
                {
                    "op": "add_constraints",
                    "constraints": [12, 13, 14],
                    "constraint_map": ["constraints[0]", "constraints[1]", "constraints[1]"],
                },
            ],
        )
        self.assertEqual((result["geometry_count"], result["constraint_count"]), (5, 15))
        self.assertEqual(result["solver"]["dof"], 0)
        self.assertAlmostEqual(self.volume(pad), (200 - math.pi * 4) * 5, places=6)

    def test_added_shape_keeps_its_helper_constraints_on_the_new_indexes(self):
        sketch, _ = self.plate()
        result = self.edit(sketch, {"op": "add_geometry", "geometry": [{"type": "rectangle", "corner": [5, 2], "width": 4, "height": 3}]})
        self.assertEqual(result["operations"][0]["geometry"], [4, 5, 6, 7])
        self.assertEqual(result["operations"][0]["constraints"], list(range(12, 20)))
        helpers = self.doc.getObject(sketch).Constraints[12:]
        self.assertEqual({c.First for c in helpers}, {4, 5, 6, 7})
        self.assertEqual(result["solver"]["dof"], 4)

    def test_delete_geometry_renumbers_and_reports_removed_constraints(self):
        circle_first = {"body": self.body, "plane": "XY"}
        plate = rectangle_sketch(20, 10)
        circle_first["geometry"] = [HOLE] + plate["geometry"]
        circle_first["constraints"] = [
            {"type": "diameter", "geo1": 0, "value": 4},
            {"type": "lock", "geo1": 0, "pos1": "center"},
            {"type": "lock", "geo1": 1, "pos1": "start"},
            {"type": "distance", "geo1": 1, "value": 20},
            {"type": "distance", "geo1": 2, "value": 10},
        ]
        sketch = self.call("sketch.create", circle_first)["name"]
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 5})["name"]
        result = self.edit(sketch, {"op": "delete_geometry", "geometry": [0]})
        self.assertEqual(result["operations"], [{"op": "delete_geometry", "removed_constraints": [8, 9, 10]}])
        self.assertEqual((result["geometry_count"], result["constraint_count"]), (4, 12))
        obj = self.doc.getObject(sketch)
        self.assertEqual({c.First for c in obj.Constraints}, {0, 1, 2, 3})
        self.assertEqual(result["solver"]["dof"], 0)
        self.assertAlmostEqual(self.volume(pad), 200 * 5, places=6)

    def test_delete_constraints_frees_the_dof(self):
        sketch, _ = self.plate()
        result = self.edit(sketch, {"op": "delete_constraints", "constraints": [HEIGHT, WIDTH]})
        self.assertEqual(result["constraint_count"], 10)
        self.assertEqual(result["solver"]["dof"], 2)

    def test_angle_between_two_lines_and_against_horizontal(self):
        lines = {
            "body": self.body,
            "plane": "XY",
            "geometry": [{"type": "line", "start": [0, 0], "end": [10, 3]}, {"type": "line", "start": [0, 0], "end": [2, 10]}],
            "constraints": [{"type": "coincident", "geo1": 0, "pos1": "start", "geo2": 1, "pos2": "start"}],
        }
        sketch = self.call("sketch.create", lines)["name"]
        result = self.edit(
            sketch,
            {
                "op": "add_constraints",
                "constraints": [{"type": "angle", "geo1": 0, "value": 20}, {"type": "angle", "geo1": 0, "geo2": 1, "value": 60}],
            },
        )
        self.assertEqual(result["solver"]["conflicting"], [])
        first, second = self.doc.getObject(sketch).Geometry
        a = first.EndPoint - first.StartPoint
        b = second.EndPoint - second.StartPoint
        self.assertAlmostEqual(math.degrees(math.atan2(a.y, a.x)), 20, places=6)
        self.assertAlmostEqual(math.degrees(a.getAngle(b)), 60, places=6)
        self.assertAlmostEqual(math.degrees(self.doc.getObject(sketch).Constraints[2].Value), 60, places=6)

    def test_snell_refracts_the_ray_at_the_boundary(self):
        rays = {
            "body": self.body,
            "plane": "XY",
            "geometry": [
                {"type": "line", "start": [0, 10], "end": [5, 0]},
                {"type": "line", "start": [5, 0], "end": [8, -10]},
                {"type": "line", "start": [-5, 0], "end": [15, 0]},
            ],
        }
        sketch = self.call("sketch.create", rays)["name"]
        result = self.edit(
            sketch,
            {
                "op": "add_constraints",
                "constraints": [{"type": "snell", "geo1": 0, "pos1": "end", "geo2": 1, "pos2": "start", "geo3": 2, "value": 1.5}],
            },
        )
        self.assertEqual(result["operations"][0]["constraints"], [0, 1, 2])
        obj = self.doc.getObject(sketch)
        self.assertEqual([c.Type for c in obj.Constraints], ["Coincident", "PointOnObject", "SnellsLaw"])
        incoming, outgoing, boundary = obj.Geometry
        self.assertLess((incoming.EndPoint - outgoing.StartPoint).Length, 1e-6)
        self.assertAlmostEqual(incoming.EndPoint.y, 0, places=6)
        sin_in = abs((incoming.EndPoint - incoming.StartPoint).normalize().x)
        sin_out = abs((outgoing.EndPoint - outgoing.StartPoint).normalize().x)
        self.assertAlmostEqual(sin_in / sin_out, 1.5, places=6)

    def test_construction_toggle_takes_the_hole_out_of_the_profile(self):
        sketch, pad = self.plate([HOLE])
        self.assertAlmostEqual(self.volume(pad), (200 - math.pi * 4) * 5, places=6)
        self.edit(sketch, {"op": "set_construction", "geometry": [4], "construction": True})
        self.assertTrue(self.doc.getObject(sketch).getConstruction(4))
        self.assertAlmostEqual(self.volume(pad), 200 * 5, places=6)

    def test_driving_to_reference_keeps_the_value_and_frees_a_dof(self):
        sketch, _ = self.plate()
        result = self.edit(sketch, {"op": "set_driving", "constraint": WIDTH, "driving": False})
        constraint = self.doc.getObject(sketch).Constraints[WIDTH]
        self.assertFalse(constraint.Driving)
        self.assertAlmostEqual(constraint.Value, 20, places=6)
        self.assertEqual(result["solver"]["dof"], 1)
        error = self.call_error(
            "sketch.edit", {"sketch": sketch, "operations": [{"op": "set_value", "constraint": WIDTH, "value": 30}]}
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertTrue(error.message.startswith("params.operations[0].constraint: constraint 10 is a reference"), error.message)

    def test_rename_then_set_value_by_name(self):
        sketch, pad = self.plate()
        result = self.edit(
            sketch,
            {"op": "rename_constraint", "constraint": WIDTH, "name": "width"},
            {"op": "set_value", "constraint": "width", "value": 25},
        )
        self.assertEqual(result["operations"][1], {"op": "set_value", "constraint": WIDTH, "value": 25})
        self.assertEqual(self.doc.getObject(sketch).Constraints[WIDTH].Name, "width")
        self.assertAlmostEqual(self.volume(pad), 25 * 10 * 5, places=6)
        error = self.call_error(
            "sketch.edit", {"sketch": sketch, "operations": [{"op": "rename_constraint", "constraint": HEIGHT, "name": "width"}]}
        )
        self.assertEqual(error.message, "params.operations[0].name: constraint 10 is already named 'width'")

    def test_reattach_to_xz_moves_the_pad(self):
        sketch, pad = self.plate()
        box = self.shape(pad).BoundBox
        self.assertAlmostEqual(box.ZMax, 5, places=6)
        result = self.edit(sketch, {"op": "reattach", "plane": "XZ"})
        self.assertEqual(result["operations"][0]["op"], "reattach")
        self.assertEqual(result["operations"][0]["axes"]["normal"], [0, -1, 0])
        box = self.shape(pad).BoundBox
        self.assertVectorAlmostEqual([box.YMin, box.YMax, box.ZMin, box.ZMax], [-5, 0, 0, 10])
        self.assertAlmostEqual(self.volume(pad), 200 * 5, places=6)

    def test_reattach_to_a_face_of_its_own_pad_is_refused(self):
        sketch, pad = self.plate()
        before = self.state(sketch)
        face = self.find_face(pad, [0, 0, 1])
        error = self.call_error(
            "sketch.edit", {"sketch": sketch, "operations": [{"op": "reattach", "face": {"object": pad, "sub": face}}]}
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertTrue(error.message.startswith("params.operations[0].face.object: %s depends on %s" % (pad, sketch)), error.message)
        self.assertEqual(self.state(sketch), before)

    def test_conflicting_constraint_rolls_back_and_names_the_constraints(self):
        sketch, pad = self.plate()
        before = self.state(sketch)
        error = self.call_error(
            "sketch.edit",
            {
                "sketch": sketch,
                "operations": [
                    {"op": "set_value", "constraint": HEIGHT, "value": 12},
                    {"op": "add_constraints", "constraints": [{"type": "distance", "geo1": 0, "value": 25}]},
                ],
            },
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(
            error.details["conflicting"],
            [{"index": 10, "source": "sketch constraint 10"}, {"index": 12, "source": "params.operations[1].constraints[0]"}],
        )
        self.assertIn("conflicting constraints 10 (sketch constraint 10), 12 (params.operations[1].constraints[0])", error.message)
        self.assertEqual(self.state(sketch), before)
        self.assertAlmostEqual(self.volume(pad), 200 * 5, places=6)

    def test_bad_operation_or_field_is_invalid_params_at_its_path_and_rolls_back(self):
        sketch, _ = self.plate()
        before = self.state(sketch)
        good = {"op": "set_value", "constraint": WIDTH, "value": 30}
        cases = [
            ({"op": "move_geometry"}, "params.operations[1].op"),
            ({"op": "set_value", "constraint": WIDTH, "value": 3, "driving": True}, "params.operations[1].driving: is not used by set_value"),
            ({"op": "set_value", "constraint": WIDTH}, "params.operations[1].value: is required"),
            ({"op": "add_geometry", "geometry": [{"type": "line", "start": [0, 0]}]}, "params.operations[1].geometry[0].end: is required"),
            ({"op": "add_geometry", "geometry": [3]}, "params.operations[1].geometry[0]: expected object"),
            ({"op": "delete_geometry", "geometry": [7]}, "params.operations[1].geometry[0]: geometry index 7 out of range (0..3)"),
            (
                {"op": "add_constraints", "constraints": [{"type": "radius", "geo1": 9, "value": 1}]},
                "params.operations[1].constraints[0].geo1: geometry index 9 out of range",
            ),
            (
                {"op": "add_constraints", "constraints": [{"type": "angle", "geo1": 9, "value": 1}]},
                "params.operations[1].constraints[0].geo1: geometry index 9 out of range",
            ),
            ({"op": "set_value", "constraint": "nope", "value": 3}, "params.operations[1].constraint: no constraint named 'nope'"),
            ({"op": "set_value", "constraint": 0, "value": 3}, "params.operations[1].constraint: constraint 0 is Coincident"),
            ({"op": "set_value", "constraint": WIDTH, "value": -3}, "params.operations[1].value: must be > 0"),
            ({"op": "reattach"}, "params.operations[1]: give exactly one of plane or face"),
        ]
        for op, prefix in cases:
            with self.subTest(op=op):
                error = self.call_error("sketch.edit", {"sketch": sketch, "operations": [good, op]})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertTrue(error.message.startswith(prefix), error.message)
                self.assertEqual(self.state(sketch), before)

    def test_found_with_doc_schema_and_example(self):
        found = self.reg.find("sketch edit constraints", 1)[0]
        self.assertEqual(found["id"], "sketch.edit")
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
