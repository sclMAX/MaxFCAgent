# SPDX-License-Identifier: LGPL-3.0-only
"""The limits on what one call may ask FreeCAD to make (T9, odd/tasks/agent-config.md).

A schema ``maximum`` is checked without running the tool. A product or ratio is checked with its limit patched to a
small number, so that a missing check fails here and does not freeze the run; ``test_the_real_limits_*`` use the real
ones."""

import contextlib
import math
import os
import tempfile
from unittest import mock

import FreeCAD as App
import MeshPart
import Part

from freecad.maxfcagent.registry import ToolError
from freecad.maxfcagent.tools import limits

from _cam_support import CamTestCase
from _support import DocTestCase

HUGE = 10**400  # no float holds it

# (tool, the call at the limit, the parameter, the limit): one more is refused.
MAXIMUMS = (
    ("partdesign.linear_pattern", {"features": ["P"], "direction": "X", "occurrences": 2000}, "occurrences", 2000),
    ("partdesign.linear_pattern", {"features": ["P"], "direction": "X", "occurrences": 2, "occurrences2": 2000},
     "occurrences2", 2000),
    ("partdesign.polar_pattern", {"features": ["P"], "axis": "Z", "occurrences": 2000}, "occurrences", 2000),
    ("partdesign.scaled", {"features": ["P"], "factor": 2, "occurrences": 2000}, "occurrences", 2000),
    ("partdesign.path_pattern", {"features": ["P"], "path": "S", "count": 2000}, "count", 2000),
    ("partdesign.circular_pattern", {"features": ["P"], "axis": "Z", "number_circles": 2000, "radial_distance": 1,
                                     "tangential_distance": 1}, "number_circles", 2000),
    ("partdesign.gear", {"teeth": 500, "module": 1, "height": 5}, "teeth", 500),
    ("partdesign.sprocket", {"teeth": 500, "chain": "ANSI 40"}, "teeth", 500),
    ("partdesign.primitive", {"shape": "prism", "polygon": 3000}, "polygon", 3000),
    ("part.primitive", {"shape": "prism", "polygon": 3000}, "polygon", 3000),
    ("part.primitive", {"shape": "spiral", "rotations": 160}, "rotations", 160),
    ("part.link_array", {"source": "B", "kind": "linear", "count": 5000}, "count", 5000),
    ("part.link_array", {"source": "B", "kind": "linear", "count2": 5000}, "count2", 5000),
    ("part.link_array", {"source": "B", "kind": "circular", "rings": 5000}, "rings", 5000),
    ("draft.ortho_array", {"object": "B", "number_x": 5000}, "number_x", 5000),
    ("draft.ortho_array", {"object": "B", "number_z": 5000}, "number_z", 5000),
    ("draft.polar_array", {"object": "B", "number": 5000}, "number", 5000),
    ("draft.path_array", {"object": "B", "path": "W", "count": 5000}, "count", 5000),
    ("draft.twisted_path_array", {"object": "B", "path": "W", "count": 5000}, "count", 5000),
    ("draft.edit_array", {"array": "A", "count": 5000}, "count", 5000),
    ("draft.edit_array", {"array": "A", "number": 5000}, "number", 5000),
    ("draft.polygon", {"sides": 3000, "radius": 5}, "sides", 3000),
    ("mesh.primitive", {"shape": "sphere", "radius": 5, "sampling": 500}, "sampling", 500),
    ("mesh.from_shape", {"object": "B", "segments_per_edge": 100}, "segments_per_edge", 100),
    ("mesh.from_shape", {"object": "B", "segments_per_radius": 100}, "segments_per_radius", 100),
    ("surface.filling", {"boundary": ["B"], "points_on_curve": 400}, "points_on_curve", 400),
    ("surface.extend", {"face": "B", "samples_u": 1000}, "samples_u", 1000),
    ("surface.extend", {"face": "B", "samples_v": 1000}, "samples_v", 1000),
    ("bim.axis", {"count": 1000, "spacing": 1}, "count", 1000),
    ("bim.project_setup", {"levels": 1000}, "levels", 1000),
    ("bim.project_setup", {"axes": {"count_x": 1000}}, "axes.count_x", 1000),
    ("bim.stairs", {"width": 1, "height": 1, "steps": 1000}, "steps", 1000),
    ("bim.truss", {"base": "L", "rod_sections": 1000}, "rod_sections", 1000),
    ("bim.precast", {"type": "Slab", "length": 1, "width": 1, "height": 1, "hole_number": 200}, "hole_number", 200),
    ("bim.precast", {"type": "Pillar", "length": 1, "width": 1, "height": 1, "groove_number": 100}, "groove_number", 100),
    ("bim.precast", {"type": "Stairs", "length": 1, "width": 1, "height": 1, "riser_number": 1000}, "riser_number", 1000),
    ("bim.rebar", {"host": "C", "diameter": 8, "amount": 3000}, "amount", 3000),
)  # fmt: skip


class LimitCases:
    """``bounded``: the call asks for ``count`` with ``limit`` patched just below it, then at it."""

    def refused(self, path, tool, params):
        before = self.snapshot()
        error = self.call_error(tool, params)
        self.assertEqual((error.code, error.details["path"]), ("invalid_params", path), error.message)
        self.assertIn("more than the limit of %d " % error.details["limit"], error.message)
        self.assertEqual(self.snapshot(), before, "nothing changed")
        return error

    def bounded(self, name, count, path, tool, params):
        with self.subTest(tool, limit=name):
            with mock.patch.object(limits, name, count - 1):
                self.refused(path, tool, params)
            with mock.patch.object(limits, name, count):
                return self.call(tool, params)


class SchemaLimitsTest(DocTestCase):
    def test_one_more_than_the_maximum_is_refused(self):
        for tool, params, field, limit in MAXIMUMS:
            with self.subTest(tool, field=field):
                self.reg.resolve(tool, params)
                for value in (limit + 1, HUGE):
                    params_over = dict(params)
                    if "." in field:
                        outer, inner = field.split(".")
                        params_over[outer] = {inner: value}
                    else:
                        params_over[field] = value
                    with self.assertRaises(ToolError) as caught:
                        self.reg.resolve(tool, params_over)
                    self.assertEqual(caught.exception.code, "invalid_params")
                    self.assertEqual(caught.exception.details["errors"], [
                        {"path": "params." + field, "message": "params.%s: must be <= %s, got %s" % (field, limit, value)}])

    def test_sketch_polygon_and_multi_transform(self):
        polygon = {"type": "regular_polygon", "center": [0, 0], "radius": 5}
        self.reg.resolve("sketch.create", {"geometry": [dict(polygon, sides=500)]})
        step = {"type": "polar", "axis": "Z"}
        self.reg.resolve("partdesign.multi_transform", {"features": ["P"], "transformations": [dict(step, occurrences=2000)]})
        for tool, params in (("sketch.create", {"geometry": [dict(polygon, sides=501)]}),
                             ("partdesign.multi_transform", {"features": ["P"], "transformations": [
                                 dict(step, occurrences=2001)]})):  # fmt: skip
            with self.subTest(tool), self.assertRaises(ToolError) as caught:
                self.reg.resolve(tool, params)
            self.assertIn("must be <= ", caught.exception.message)


class ProductLimitsTest(LimitCases, DocTestCase):
    def box(self, size=10):
        return self.call("part.primitive", {"shape": "box", "length": size, "width": size, "height": size})["name"]

    def pocket(self, at=(10, 10)):
        body, sketch, pad = self.make_plate()
        hole = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": [
            {"type": "circle", "center": list(at), "radius": 1}]})["name"]  # fmt: skip
        return body, self.call("partdesign.pocket", {"sketch": hole, "through_all": True, "reversed": True})["name"]

    def test_partdesign_patterns_count_every_copy_of_every_feature(self):
        body, pocket = self.pocket()
        grid = {"features": [pocket], "direction": "X", "occurrences": 3, "spacing": 5, "direction2": "Y",
                "occurrences2": 2, "spacing2": 5}  # fmt: skip
        self.bounded("FEATURE_COPIES", 6, "params.occurrences", "partdesign.linear_pattern", grid)
        _, other = self.pocket()
        path = self.call("sketch.create", {"body": self.doc.getObject(other).getParentGeoFeatureGroup().Name,
                                           "plane": "XY", "geometry": [
            {"type": "line", "start": [10, 10], "end": [30, 10]}]})["name"]  # fmt: skip
        self.bounded("FEATURE_COPIES", 4, "params.spacing", "partdesign.path_pattern", {
            "features": [other], "path": path, "spacing_mode": "spacing", "spacing": 5})  # fmt: skip

    def test_other_partdesign_patterns(self):
        for path, tool, count, extra in (
            ("params.occurrences", "partdesign.polar_pattern", 3, {"axis": "Z", "occurrences": 3, "angle": 30}),
            ("params.transformations", "partdesign.multi_transform", 12, {"transformations": [
                {"type": "linear", "direction": "X", "occurrences": 3, "spacing": 3},
                {"type": "linear", "direction": "Y", "occurrences": 2, "spacing": 3, "direction2": "X", "occurrences2": 2,
                 "spacing2": 12}]}),
        ):  # fmt: skip
            _, pocket = self.pocket()
            self.bounded("FEATURE_COPIES", count, path, tool, dict(extra, features=[pocket]))
        _, pocket = self.pocket((50, 30))
        rings = {"features": [pocket], "axis": "Z", "number_circles": 2, "radial_distance": 5, "tangential_distance": 5}
        with mock.patch.object(limits, "FEATURE_COPIES", 19):  # 1 + 6 + 12
            self.refused("params.number_circles", "partdesign.circular_pattern", rings)
        with mock.patch.object(limits, "FEATURE_COPIES", 20):
            self.call("partdesign.circular_pattern", rings)
        body, pocket = self.pocket()
        points = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": [
            {"type": "point", "at": [x, 10]} for x in (10, 20, 30)]})["name"]  # fmt: skip
        self.bounded("FEATURE_COPIES", 3, "params.sketch", "partdesign.point_pattern",
                     {"features": [pocket], "sketch": points})  # fmt: skip

    def test_helix_turns_in_each_mode(self):
        for path, sizes in (("params.pitch", {"pitch": 2, "height": 6}),
                            ("params.turns", {"mode": "pitch-turns", "pitch": 2, "turns": 3})):  # fmt: skip
            body = self.call("partdesign.body", {})["name"]
            sketch = self.call("sketch.create", {"body": body, "plane": "XZ", "geometry": [
                {"type": "circle", "center": [10, 0], "radius": 0.5}]})["name"]  # fmt: skip
            self.bounded("TURNS", 3, path, "partdesign.helix", dict(sizes, sketch=sketch, axis="V_Axis"))

    def test_modelled_threads_count_all_the_holes(self):
        body, _, _ = self.make_plate()
        holes = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": [
            {"type": "circle", "center": [x, 30], "radius": 1} for x in (30, 60)]})["name"]  # fmt: skip
        thread = {"sketch": holes, "thread_type": "iso_metric", "thread_size": "M6x1.0", "threaded": True,
                  "model_thread": True, "reversed": True}  # fmt: skip
        with mock.patch.object(limits, "THREAD_TURNS", 7):
            self.refused("params.model_thread", "partdesign.hole", dict(thread, depth=4))
            self.refused("params.model_thread", "partdesign.hole", dict(thread, depth_type="through_all"))
            self.call("partdesign.hole", dict(thread, depth=4, model_thread=False))

    def test_internal_gear(self):
        self.call("partdesign.body", {})
        self.bounded("RING_TEETH", 20, "params.teeth", "partdesign.gear", {
            "teeth": 20, "module": 1, "height": 5, "internal": True, "rim_diameter": 30})  # fmt: skip

    def test_draft_arrays_and_their_edit(self):
        box = self.box()
        grid = self.bounded("COPIES", 6, "params.number_x", "draft.ortho_array",
                            {"object": box, "number_x": 3, "number_y": 2, "interval_x": [20, 0, 0]})  # fmt: skip
        rings = {"object": box, "radial_distance": 30, "tangential_distance": 20, "number": 3}
        with mock.patch.object(limits, "COPIES", 29):  # 1 + pi x 30 x 2 x 3 / 20 = 29.3
            self.refused("params.number", "draft.circular_array", rings)
        with mock.patch.object(limits, "COPIES", 30):
            circle = self.call("draft.circular_array", rings)
            self.refused("params.number", "draft.edit_array", {"array": circle["name"], "tangential_distance": 10})
        self.bounded("COPIES", 8, "params.number_x", "draft.edit_array", {"array": grid["name"], "number_x": 4})

    def test_link_arrays(self):
        box = self.box()
        self.bounded("COPIES", 6, "params.count", "part.link_array", {
            "source": box, "kind": "linear", "count": 3, "spacing": 20, "count2": 2, "spacing2": 20})  # fmt: skip
        with mock.patch.object(limits, "COPIES", 18):  # 1 + pi x 20 x 2 x 3 / 20 = 19.8
            self.refused("params.rings", "part.link_array", {
                "source": box, "kind": "circular", "rings": 2, "radial_distance": 20, "tangential_distance": 20})  # fmt: skip

    def test_hatch_lines(self):
        face = self.call("draft.rectangle", {"length": 30, "height": 40})["name"]
        self.bounded("HATCH_LINES", 25, "params.scale", "draft.hatch",
                     {"objects": [face], "pattern": "Diagonal4", "scale": 2})  # fmt: skip

    def test_mesh_settings_and_smoothing(self):
        box = self.box()
        ball = self.call("part.primitive", {"shape": "sphere", "radius": 10})["name"]
        fine = {"object": ball, "linear_deflection": 0.01}
        with mock.patch.object(limits, "CURVED_FACETS", 9000):  # it makes 10,148
            self.refused("params.linear_deflection", "mesh.from_shape", fine)
            self.refused("params.linear_deflection", "mesh.from_shape",
                         dict(fine, linear_deflection=0.01 / 23, relative=True))  # fmt: skip
            folder = tempfile.mkdtemp()
            path = os.path.join(folder, "ball.stl")
            self.refused("params.linear_deflection", "model.export",
                         {"objects": [ball], "path": path, "linear_deflection": 0.01})  # fmt: skip
            self.assertEqual(os.listdir(folder), [])
            self.call("mesh.from_shape", dict(fine, linear_deflection=0.02))
            for flat in (box, self.call("part.primitive", {"shape": "cylinder", "radius": 5, "height": 5})["name"]):
                self.call("mesh.from_shape", {"object": flat, "linear_deflection": 0.0001})
            other = self.call("part.primitive", {"shape": "sphere", "radius": 10})["name"]
            both = {"objects": [ball, other], "path": path, "linear_deflection": 0.02}
            self.assertIn("fewer objects", self.refused("params.linear_deflection", "model.export", both).message)
            self.assertEqual(os.listdir(folder), [])
            self.call("model.export", dict(both, objects=[ball]))
        error = self.call_error("mesh.from_shape", {"object": ball, "angular_deflection": 0.99})
        self.assertEqual((error.code, error.details["path"]), ("invalid_params", "params.angular_deflection"))
        self.assertIn("1 degree or more", error.message)
        self.call("mesh.from_shape", {"object": box, "angular_deflection": 1})
        self.bounded("MEFISTO_CELLS", 24, "params.max_length", "mesh.from_shape",
                     {"object": box, "method": "mefisto", "max_length": 5})  # fmt: skip
        tube = self.bounded("FACETS", 200, "params.edge_length", "mesh.primitive", {
            "shape": "cylinder", "radius": 5, "length": 100, "sampling": 10, "edge_length": 10})  # fmt: skip
        with mock.patch.object(limits, "FACETS", 200):  # FreeCAD's 50 points and 1 mm
            self.refused("params.edge_length", "mesh.primitive", {"shape": "cylinder", "radius": 5, "length": 10})
        facets = tube["mesh"]["facets"]
        self.bounded("SMOOTHING", 3 * facets, "params.iterations", "mesh.smooth", {"mesh": tube["name"], "iterations": 3})

    def wavy(self, count, height):
        """A part of ``count`` B-spline faces of 100 x 100 mm, as a STEP file brings them: ``height`` mm of waves."""
        points = [[App.Vector(12.5 * i, 12.5 * j, height * math.sin(3 * i / 8) * math.cos(3 * j / 8))
                   for j in range(9)] for i in range(9)]  # fmt: skip
        surface = Part.BSplineSurface()
        surface.interpolate(points)
        feature = self.doc.addObject("Part::Feature", "Wavy")
        feature.Shape = Part.Compound([surface.toShape().translated(App.Vector(0, 0, 50 * i)) for i in range(count)])
        self.doc.recompute()
        return feature.Name

    def test_nearly_flat_freeform_faces_are_meshed_and_curved_ones_refused(self):
        flat, curved = self.wavy(40, 0.05), self.wavy(40, 15)
        bow = Part.BSplineCurve()
        bow.interpolate([App.Vector(0, 0, 0), App.Vector(30, 2, 0), App.Vector(60, 0, 0)])
        extruded = self.doc.addObject("Part::Feature", "Extruded")
        extruded.Shape = Part.Compound([bow.toShape().extrude(App.Vector(0, 0, 50 + i)) for i in range(40)])
        fine = {"linear_deflection": 0.005}
        for name in (flat, extruded.Name):
            with self.subTest(name):
                self.assertLess(self.call("mesh.from_shape", dict(fine, object=name))["mesh"]["facets"], 150000)
                path = os.path.join(tempfile.mkdtemp(), "part.stl")
                self.call("model.export", dict(fine, objects=[name], path=path))
        self.refused("params.linear_deflection", "mesh.from_shape", dict(fine, object=curved))
        for shape in (Part.makeSphere(10), Part.makeTorus(20, 5), self.shape(self.wavy(1, 15)), extruded.Shape.Faces[0]):
            for deflection in (0.01, 0.002):
                facets = MeshPart.meshFromShape(Shape=shape.copy(), LinearDeflection=deflection,
                                                AngularDeflection=0.5).CountFacets  # fmt: skip
                with self.subTest(type(shape.Faces[0].Surface).__name__, deflection=deflection, facets=facets):
                    guess = limits.curved_facets(shape, deflection)
                    self.assertTrue(facets / 2 < guess < 2 * facets, guess)

    def test_relative_deflection_is_that_of_each_face(self):
        """Small balls far apart: their deflection is a part of their own size, not of the whole object's."""
        balls = self.doc.addObject("Part::Feature", "Balls")
        balls.Shape = Part.Compound([Part.makeSphere(1, App.Vector(50 * i, 0, 0)) for i in range(20)])
        with mock.patch.object(limits, "CURVED_FACETS", 40000):  # it makes 51,200
            self.refused("params.linear_deflection", "mesh.from_shape",
                         {"object": balls.Name, "linear_deflection": 0.002, "relative": True})  # fmt: skip

    def test_a_link_array_by_spacing_and_a_helix_wire(self):
        box = self.box()
        line = self.call("draft.wire", {"points": [[0, 0, 0], [100, 0, 0]]})["name"]
        path = {"source": box, "kind": "path", "path": line, "spacing": 20}
        self.assertEqual(self.bounded("COPIES", 6, "params.spacing", "part.link_array", path)["copies"], 6)
        with mock.patch.object(limits, "COPIES", 4):
            self.call("part.link_array", dict(path, start_offset=20, end_offset=20))
            self.call("part.link_array", dict(path, count=4))
        self.bounded("WIRE_TURNS", 3, "params.pitch", "part.primitive",
                     {"shape": "helix", "pitch": 2, "height": 6, "radius": 5})  # fmt: skip

    def test_an_inch_size_is_no_pitch(self):
        """8 mm of a 1 inch thread (8 per inch) are under 3 turns, not 8."""
        body, _, _ = self.make_plate()
        hole = self.call("sketch.create", {"body": body, "plane": "XY", "geometry": [
            {"type": "circle", "center": [50, 30], "radius": 1}]})["name"]  # fmt: skip
        thread = {"sketch": hole, "thread_type": "unc", "thread_size": "1", "threaded": True, "model_thread": True,
                  "reversed": True, "depth": 8}  # fmt: skip
        with mock.patch.object(limits, "THREAD_TURNS", 2):
            self.refused("params.model_thread", "partdesign.hole", thread)
        with mock.patch.object(limits, "THREAD_TURNS", 3):
            self.call("partdesign.hole", thread)

    def test_a_netgen_mesh_without_its_shape(self):
        mesh = self.call("fem.mesh_netgen", {"shape": self.box(), "fineness": "VeryCoarse"})["name"]
        self.doc.getObject(mesh).Shape = None
        for tool, params in (("fem.mesh_netgen", {"mesh": mesh}), ("fem.mesh_netgen", {"mesh": mesh, "max_size": 3})):
            before = self.snapshot()
            error = self.call_error(tool, params)
            self.assertEqual((error.code, error.details["path"]), ("invalid_params", "params.mesh"), error.message)
            self.assertIn("make a new mesh with shape", error.message)
            self.assertEqual(self.snapshot(), before)

    def test_a_huge_size_is_no_error(self):
        box = self.box()
        self.call("fem.mesh_netgen", {"shape": box, "max_size": 1e150, "fineness": "VeryCoarse"})
        self.assertEqual(limits.cells(1000, 1e300, 3), 0)
        self.assertEqual(limits.cells(1000, 5, 3), 8)
        self.assertEqual(limits.ring_copies(2, 5, 0), math.inf)

    def test_netgen_meshes(self):
        box = self.box()
        self.bounded("NETGEN_CELLS", 24, "params.max_length", "mesh.from_shape",
                     {"object": box, "method": "netgen", "max_length": 5})  # fmt: skip
        self.bounded("FEM_CELLS", 8, "params.max_size", "fem.mesh_netgen", {"shape": box, "max_size": 5})
        shell = self.call("part.primitive", {"shape": "plane", "length": 10, "width": 10})["name"]
        self.bounded("FEM_CELLS", 4, "params.max_size", "fem.mesh_netgen", {"shape": shell, "max_size": 5})

    def test_bim_grids_panels_and_bars(self):
        self.bounded("GRID_CELLS", 6, "params.rows", "bim.grid", {"rows": 3, "columns": 2, "width": 100, "height": 100})
        line = self.call("draft.line", {"start": [0, 0, 0], "end": [5000, 0, 0]})["name"]
        self.bounded("PANELS", 6, "params.vertical_sections", "bim.curtain_wall",
                     {"base": line, "height": 3000, "vertical_sections": 3, "horizontal_sections": 2})  # fmt: skip
        column = self.call("bim.column", {"length": 300, "width": 300, "height": 3000})["name"]
        x = self.call("bim.axis", {"count": 3, "spacing": 1000, "length": 4000})["name"]
        y = self.call("bim.axis", {"count": 2, "spacing": 1000, "length": 4000,
                                   "placement": {"position": [3000, 500, 0], "angle": 90}})["name"]  # fmt: skip
        self.bounded("AXIS_POINTS", 6, "params.axes", "bim.axis_system", {"axes": [x, y]})
        self.bounded("COPIES", 6, "params.axes", "bim.structural_system", {"structure": column, "axes": [x, y]})
        face = self.find_face(column, (0, -1, 0))
        with mock.patch.object(limits, "REBARS", 5):
            bars = {"host": column, "face": face, "points": [[-100, -150, 100], [100, -150, 100]], "diameter": 8,
                    "offset": 30}  # fmt: skip
            self.refused("params.spacing", "bim.rebar", dict(bars, spacing=10))
            self.assertLessEqual(self.call("bim.rebar", dict(bars, spacing=100))["bars"], 5)

    def test_simulation_frames(self):
        assembly = self.call("assembly.create", {})["name"]
        times = {"assembly": assembly, "start": 0, "end": 1, "step": 0.0625}
        with mock.patch.object(limits, "FRAMES", 15):
            self.refused("params.step", "assembly.simulation_create", times)
        with mock.patch.object(limits, "FRAMES", 16):
            self.assertEqual(self.call_error("assembly.simulation_create", times).code, "gui_required")

    def test_the_real_limits_refuse_at_once(self):
        """Counts that would run for hours, and sizes no float division survives."""
        box, ball = self.box(), self.call("part.primitive", {"shape": "sphere", "radius": 10})["name"]
        body, pocket = self.pocket()
        for path, tool, params in (
            ("params.number_x", "draft.ortho_array", {"object": box, "number_x": 5000, "number_y": 5000, "number_z": 5000}),
            ("params.count", "part.link_array", {"source": box, "kind": "linear", "count": 5000, "spacing": 1,
                                                 "count2": 5000, "spacing2": 1}),
            ("params.number_circles", "partdesign.circular_pattern", {
                "features": [pocket], "axis": "Z", "number_circles": 2000, "radial_distance": 1e300,
                "tangential_distance": 1e-300}),
            ("params.linear_deflection", "mesh.from_shape", {"object": ball, "linear_deflection": 5e-324}),
            ("params.max_length", "mesh.from_shape", {"object": box, "method": "mefisto", "max_length": 1e-200}),
            ("params.max_size", "fem.mesh_netgen", {"shape": box, "max_size": 1e-200}),
            ("params.edge_length", "mesh.primitive", {"shape": "cone", "radius1": 1, "radius2": 2, "length": 1e300,
                                                      "edge_length": 1e-300}),
        ):  # fmt: skip
            with self.subTest(tool):
                self.refused(path, tool, params)
        error = self.refused("params.number_x", "draft.ortho_array", {"object": box, "number_x": 101, "number_y": 50})
        self.assertEqual(error.message, "params.number_x: asks for about 5050 copies, more than the limit of 5000 that "
                         "keeps FreeCAD from freezing; give fewer copies, or make another array")  # fmt: skip


class WithinTest(DocTestCase):
    def test_only_a_count_up_to_the_limit_passes(self):
        for count in (0, 5, 5.0):
            limits.within("params.x", count, 5, "things", "give fewer")
        for count in (5.01, math.inf, math.nan, HUGE):
            with self.subTest(count), self.assertRaises(ToolError) as caught:
                limits.within("params.x", count, 5, "things", "give fewer")
            self.assertTrue(caught.exception.message.endswith("; give fewer"))

    def test_flat_faces_cylinders_and_cones_are_cheap(self):
        self.assertEqual(limits.curved_facets(Part.Compound([Part.makeBox(1, 1, 1), Part.makeCone(1, 2, 3)]), 1e-9), 0)
        self.assertAlmostEqual(limits.curved_facets(Part.makeSphere(10), 0.01), 10053, delta=1)


class CamLimitsTest(LimitCases, CamTestCase):
    def face_at(self, z):
        return {"object": self.model, "sub": self.face((0, 0, 1), z)}

    def add_tc(self, bit, **extra):
        toolbit = self.call("cam.toolbit", {"bit": bit})["name"]
        return self.call("cam.tool_controller", dict(extra, toolbit=toolbit, tool_number=9, horiz_feed=600,
                                                     vert_feed=200))["name"]  # fmt: skip

    @contextlib.contextmanager
    def at(self, name, limit):
        with mock.patch.object(limits, name, limit):
            yield

    def test_depth_steps_times_side_passes(self):
        profile = {"start_depth": 10, "final_depth": 0, "step_down": 2.5, "num_passes": 2, "stepover": 1,
                   "finishing_passes": 1}  # fmt: skip
        self.bounded("CAM_PASSES", 12, "params.step_down", "cam.profile", profile)
        with self.at("CAM_PASSES", 10):  # the stock is 12 mm high, 1 more than the model above and below
            error = self.refused("params.step_down", "cam.profile", {"step_down": 1})
            self.assertIn("or give final_depth", error.message)
            self.assertNotIn("final_depth", self.refused("params.step_down", "cam.profile",
                                                         {"step_down": 0.5, "final_depth": 0}).message)  # fmt: skip
            self.refused("params.finishing_passes", "cam.profile", {"finishing_passes": 10, "finishing_offset": 0.1})
            self.call("cam.profile", {"start_depth": 10, "final_depth": 0, "step_down": 1})

    def test_depths_left_out_are_those_of_the_base(self):
        """From the stock top, 11, to the pocket floor, 6, and to the top face, 10: not the 12 mm of the stock."""
        self.bounded("CAM_PASSES", 5, "params.step_down", "cam.pocket_shape", {"base": [self.face_at(6)], "step_down": 1})
        self.bounded("CAM_PASSES", 4, "params.step_down", "cam.mill_face", {"base": [self.face_at(10)], "step_down": 0.25})
        self.job.SetupSheet.StartDepthExpression = "OpStartDepth + 2 mm"
        self.bounded("CAM_PASSES", 7, "params.step_down", "cam.pocket_shape", {"base": [self.face_at(6)], "step_down": 1})

    def test_helix_and_thread_turns_of_every_hole(self):
        wall = {"object": self.model, "sub": self.hole_wall()}
        self.bounded("CAM_TURNS", 10, "params.max_pitch", "cam.helix",
                     {"base": [wall], "start_depth": 10, "final_depth": 0, "max_pitch": 1})  # fmt: skip
        cutter = self.add_tc("5mm-thread-cutter", spindle_speed=5000)
        self.bounded("CAM_TURNS", 20, "params.pitch", "cam.thread_milling", {
            "holes": [wall], "tool_controller": cutter, "major_diameter": 12, "minor_diameter": 10.2, "pitch": 1,
            "passes": 2})  # fmt: skip

    def test_samples_of_3d_operations(self):
        with self.at("WATERLINE_SAMPLES", 50):  # the stock is 52 mm long
            self.refused("params.sample_interval", "cam.waterline", {"sample_interval": 1})
            self.refused("params.sample_interval", "cam.planar_surface", {"strategy": "Waterline", "sample_interval": 1})
            self.call("cam.waterline", {"sample_interval": 2})
        with self.at("SURFACE_POINTS", 540):  # 52 samples in each of 52 / 5 lines
            self.refused("params.sample_interval", "cam.surface", {"sample_interval": 1})
            self.refused("params.sample_interval", "cam.surface", {"sample_interval": 2, "step_over": 50})
            self.call("cam.surface", {"sample_interval": 2})

    def test_probe_points_and_copies(self):
        probe = self.add_tc("probe")
        self.bounded("GRID_CELLS", 6, "params.point_count_x", "cam.probe",
                     {"tool_controller": probe, "point_count_x": 3, "point_count_y": 2})  # fmt: skip
        first = self.job.Tools.Group[0].Name
        profile = self.call("cam.profile", {"tool_controller": first})["name"]
        array = {"operations": [profile], "offset": [60, 60, 0]}
        self.bounded("COPIES", 3, "params.copies", "cam.op_array", dict(array, copies=3))
        self.bounded("COPIES", 6, "params.copies_x", "cam.op_array", dict(array, type="Linear2D", copies_x=2, copies_y=1))
        for path, extra, count in (("params.copies", {"copies": 3}, 3),
                                   ("params.copies_x", {"type": "Linear2D", "copies_x": 2, "copies_y": 1}, 6)):
            base = self.call("cam.profile", {"tool_controller": first})["name"]
            self.bounded("DRESSUP_COPIES", count, path, "cam.dressup_array", dict(extra, base=base, offset=[60, 60, 0]))

    def test_pieces_of_a_dressed_path(self):
        base = self.call("cam.profile", {"start_depth": 10, "final_depth": 0, "step_down": 10})["name"]
        with self.at("PATH_PIECES", 100):
            self.refused("params.step_over", "cam.dressup_plunge_milling", {"base": base, "step_over": 0.5})
            self.call("cam.dressup_plunge_milling", {"base": base, "step_over": 10})

    def test_the_real_limits_refuse_at_once(self):
        for path, tool, params in (
            ("params.step_down", "cam.profile", {"step_down": 5e-324}),
            ("params.num_passes", "cam.profile", {"num_passes": 2001, "stepover": 0.1}),
            ("params.sample_interval", "cam.surface", {"sample_interval": 1e-300}),
            ("params.sample_interval", "cam.waterline", {"sample_interval": 0.02}),
            ("params.max_pitch", "cam.helix", {"base": [{"object": self.model, "sub": self.hole_wall()}],
                                               "max_pitch": 0.0001}),
        ):  # fmt: skip
            with self.subTest(tool):
                self.refused(path, tool, params)
