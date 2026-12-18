# SPDX-License-Identifier: LGPL-3.0-only
"""part.extrude, part.revolve, part.mirror and part.scale (wave 3, T4)."""

import json
import math

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase


class PartCreateTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.box = self.doc.addObject("Part::Box", "Box")  # 10 mm cube at the origin; part.primitive is T2
        self.doc.recompute()

    def sketch(self, corner=(0, 0), width=20, height=10, plane="XY", **extra):
        geometry = [{"type": "rectangle", "corner": list(corner), "width": width, "height": height}]
        params = dict({"standalone": True, "plane": plane, "geometry": geometry}, **extra)
        return self.call("sketch.create", params)["name"]

    def made(self, tool, params):
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        shape = self.shape(result["name"])
        self.assertTrue(shape.isValid())
        self.assertEqual(result["shape"]["volume"], round(shape.Volume, 6) if shape.Solids else 0)
        return result, shape

    def assertBox(self, shape, low, high):
        box = shape.BoundBox
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin], low)
        self.assertVectorAlmostEqual([box.XMax, box.YMax, box.ZMax], high)

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before))
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class ExtrudeTest(PartCreateTestCase):
    def test_sketch_along_its_normal_forward_back_symmetric_and_reversed(self):
        sketch = self.sketch()
        for extra, low, high in (
            ({}, [0, 0, 0], [20, 10, 5]),
            ({"length_back": 2}, [0, 0, -2], [20, 10, 5]),
            ({"symmetric": True}, [0, 0, -2.5], [20, 10, 2.5]),
            ({"reversed": True}, [0, 0, -5], [20, 10, 0]),
        ):
            with self.subTest(extra=extra):
                result, shape = self.made("part.extrude", dict({"source": sketch, "length": 5, "solid": True}, **extra))
                self.assertEqual((len(shape.Solids), result["shape"]["solids"]), (1, 1))
                self.assertAlmostEqual(shape.Volume, 200 * (high[2] - low[2]), places=6)
                self.assertBox(shape, low, high)
        self.assertFalse(self.doc.getObject(sketch).Visibility)

    def test_direction_vector_is_normalised_and_an_edge_gives_the_direction(self):
        sketch = self.sketch()
        _, shape = self.made("part.extrude", {"source": sketch, "length": 5, "direction": [0, 0, 7], "solid": True})
        self.assertBox(shape, [0, 0, 0], [20, 10, 5])
        params = {"source": sketch, "length": 4, "direction": {"object": "Box", "sub": "Edge1"}, "solid": True}
        self.assertBox(self.made("part.extrude", params)[1], [0, 0, 0], [20, 10, 4])

    def test_taper_shrinks_and_without_solid_it_is_a_shell(self):
        _, shape = self.made("part.extrude", {"source": self.sketch(), "length": 5, "taper": -10, "solid": True})
        self.assertLess(shape.Volume, 1000)
        result, shape = self.made("part.extrude", {"source": self.sketch(), "length": 5})
        self.assertEqual((len(shape.Solids), len(shape.Faces), result["shape"]["solids"]), (0, 4, 0))

    def test_a_face_of_a_solid_goes_through_a_binder_that_follows_it(self):
        result, shape = self.made("part.extrude", {"source": {"object": "Box", "sub": "Face6"}, "length": 3})
        self.assertBox(shape, [0, 0, 10], [10, 10, 13])
        self.assertEqual(self.doc.getObject(result["binder"]).TypeId, "PartDesign::SubShapeBinder")
        self.call("object.set", {"object": "Box", "property": "Height", "value": 20})
        self.assertBox(self.shape(result["name"]), [0, 0, 20], [10, 10, 23])

    def test_a_sketch_inside_a_moved_body_keeps_the_body_placement(self):
        body = self.call("partdesign.body", {})["name"]
        self.doc.getObject(body).Placement = App.Placement(App.Vector(0, 0, 50), App.Rotation())
        sketch = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": [{"type": "circle", "center": [0, 0], "radius": 4}]})["name"]
        result, shape = self.made("part.extrude", {"source": sketch, "length": 3})
        self.assertIn("binder", result)
        self.assertEqual((len(shape.Solids), len(shape.Faces)), (0, 1))  # the circle stays a wire: a tube face
        self.assertAlmostEqual(shape.BoundBox.ZMin, 50, places=6)

    def test_invalid_params_name_the_field(self):
        sketch = self.sketch()
        for params, path in (
            ({"length": 0}, "params.length"),
            ({"length": 5, "symmetric": True, "length_back": 1}, "params.length_back"),
            ({"length": 5, "direction": [0, 0, 0]}, "params.direction"),
            ({"length": 5, "direction": [0, 1]}, "params.direction"),
            ({"length": 5, "taper": 90}, "params.taper"),
        ):
            with self.subTest(path=path):
                self.assertUnchanged("part.extrude", dict({"source": sketch}, **params), "invalid_params", path)
        face = {"source": sketch, "length": 5, "direction": {"object": "Box", "sub": "Face1"}}
        self.assertUnchanged("part.extrude", face, "bad_reference", "params.direction.sub")
        self.assertUnchanged("part.extrude", {"source": "Nope", "length": 1}, "bad_reference", "params.source")

    def test_flat_results_and_impossible_shapes_are_execution_errors(self):
        sketch = self.sketch()
        for params, words in (
            ({"source": sketch, "direction": [1, 0, 0], "solid": True}, ("no volume",)),
            ({"source": "Box", "direction": [0, 0, 1]}, ("Solids are not Processed", "sketch, wire or face")),
            ({"source": sketch, "taper": -60, "length": 30, "solid": True}, ("taper",)),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("part.extrude", dict({"length": 5}, **params), "execution_error", words=words)


class RevolveTest(PartCreateTestCase):
    def test_full_partial_and_symmetric_turns_about_a_vector_axis(self):
        sketch = self.sketch(corner=(5, 0), width=10, height=10)
        full = 2 * math.pi * 10 * 100  # Pappus: centroid 10 mm from the Y axis, area 100
        for extra, volume in (({}, full), ({"angle": 90}, full / 4), ({"angle": -90}, full / 4), ({"angle": 90, "symmetric": True}, full / 4)):
            with self.subTest(extra=extra):
                params = dict({"source": sketch, "axis": [0, 1, 0], "solid": True}, **extra)
                _, shape = self.made("part.revolve", params)
                self.assertAlmostEqual(shape.Volume, volume, places=4)
        _, shape = self.made("part.revolve", {"source": sketch, "axis": [0, 1, 0], "center": [5, 0, 0], "solid": True})
        self.assertAlmostEqual(shape.Volume, 2 * math.pi * 5 * 100, places=4)

    def test_axis_as_an_edge(self):
        sketch = self.sketch(corner=(-15, 0), width=10, height=5, plane="XZ")
        _, shape = self.made("part.revolve", {"source": sketch, "axis": {"object": "Box", "sub": "Edge1"}, "solid": True})
        self.assertAlmostEqual(shape.Volume, 2 * math.pi * 10 * 50, places=4)

    def test_invalid_params_name_the_field(self):
        sketch = self.sketch(corner=(5, 0))
        for params, path in (
            ({"angle": 0}, "params.angle"),
            ({"angle": 400}, "params.angle"),
            ({"axis": [0, 0, 0]}, "params.axis"),
            ({"axis": {"object": "Box", "sub": "Edge1"}, "center": [1, 0, 0]}, "params.center"),
        ):
            with self.subTest(path=path):
                self.assertUnchanged("part.revolve", dict({"source": sketch, "axis": [0, 1, 0]}, **params), "invalid_params", path)

    def test_crossing_or_perpendicular_axis_is_an_execution_error(self):
        sketch = self.sketch(corner=(-5, 0))
        self.assertUnchanged("part.revolve", {"source": sketch, "axis": [0, 1, 0], "solid": True}, "execution_error", words=("one side",))
        self.assertUnchanged("part.revolve", {"source": self.sketch(corner=(5, 0)), "axis": [0, 0, 1], "solid": True}, "execution_error", words=("no volume",))


class MirrorTest(PartCreateTestCase):
    def test_origin_plane_point_normal_and_face(self):
        for params, low, high in (
            ({"plane": "YZ"}, [-10, 0, 0], [0, 10, 10]),
            ({"plane": "YZ", "point": [20, 0, 0]}, [30, 0, 0], [40, 10, 10]),
            ({"plane": [0, 0, 1]}, [0, 0, -10], [10, 10, 0]),
            ({"plane": {"object": "Box", "sub": "Face2"}}, [10, 0, 0], [20, 10, 10]),
        ):
            with self.subTest(params=params):
                result, shape = self.made("part.mirror", dict({"source": "Box"}, **params))
                self.assertAlmostEqual(shape.Volume, 1000, places=6)
                self.assertBox(shape, low, high)

    def test_errors(self):
        self.assertUnchanged("part.mirror", {"source": "Box", "plane": "XX"}, "invalid_params", "params.plane")
        self.assertUnchanged("part.mirror", {"source": "Box", "plane": [0, 0, 0]}, "invalid_params", "params.plane")
        face = {"source": "Box", "plane": {"object": "Box", "sub": "Face2"}, "point": [1, 0, 0]}
        self.assertUnchanged("part.mirror", face, "invalid_params", "params.point")
        self.doc.addObject("Part::Cylinder", "Cylinder")
        self.doc.recompute()
        curved = {"source": "Box", "plane": {"object": "Cylinder", "sub": "Face1"}}
        self.assertUnchanged("part.mirror", curved, "execution_error", words=("planar",))


class ScaleTest(PartCreateTestCase):
    def test_uniform_and_per_axis(self):
        _, shape = self.made("part.scale", {"source": "Box", "factor": 2})
        self.assertAlmostEqual(shape.Volume, 8000, places=6)
        _, shape = self.made("part.scale", {"source": {"object": "Box", "sub": "Face6"}, "factors": [1, 2, 3]})
        self.assertAlmostEqual(shape.Area, 200, places=6)
        self.assertBox(shape, [0, 0, 30], [10, 20, 30])

    def test_errors_name_the_field(self):
        for params, path in (
            ({"factor": 0}, "params.factor"),
            ({"factors": [1, -1, 1]}, "params.factors[1]"),
            ({"factor": 1}, "params.factor"),
            ({"factors": [1, 1, 1]}, "params.factors"),
            ({}, "params.factor"),
            ({"factor": 2, "factors": [1, 2, 3]}, "params.factors"),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("part.scale", dict({"source": "Box"}, **params), "invalid_params", path)


class VisibilityTest(PartCreateTestCase):
    """As the Part GUI commands: DlgExtrusion, DlgRevolution and DlgScale hide a whole-object source; Mirroring
    leaves it shown."""

    def test_extrude_revolve_and_scale_hide_the_source(self):
        for tool, params in (
            ("part.extrude", {"length": 5, "solid": True}),
            ("part.revolve", {"axis": [0, 1, 0], "center": [-1, 0, 0], "solid": True}),
            ("part.scale", {"factor": 2}),
        ):
            with self.subTest(tool=tool):
                sketch = self.sketch()
                self.call(tool, dict({"source": sketch}, **params))
                self.assertFalse(self.doc.getObject(sketch).Visibility)

    def test_mirror_leaves_the_source_shown(self):
        self.call("part.mirror", {"source": "Box", "plane": "YZ"})
        sketch = self.sketch()
        self.call("part.mirror", {"source": sketch, "plane": "XZ"})
        self.assertEqual((self.box.Visibility, self.doc.getObject(sketch).Visibility), (True, True))

    def test_a_failed_call_leaves_the_source_shown(self):
        sketch = self.sketch(corner=(-5, 0))
        self.assertUnchanged("part.revolve", {"source": sketch, "axis": [0, 1, 0], "solid": True}, "execution_error")
        self.assertTrue(self.doc.getObject(sketch).Visibility)


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("part.extrude", "part extrude extrusion taper"),
            ("part.revolve", "part revolve revolution axis"),
            ("part.mirror", "part mirror mirroring plane"),
            ("part.scale", "part scale factor"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
