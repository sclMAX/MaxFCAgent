# SPDX-License-Identifier: LGPL-3.0-only
"""part.loft, part.sweep, part.ruled_surface, part.make_face and part.project_on_surface (wave 3, T5)."""

import json
import math

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from _support import DocTestCase

V = App.Vector


class SurfaceTestCase(DocTestCase):
    def sketch(self, name, geometry, base=(0, 0, 0), rotation=App.Rotation()):
        sketch = self.doc.addObject("Sketcher::SketchObject", name)
        sketch.Placement = App.Placement(V(*base), rotation)
        for item in geometry:
            sketch.addGeometry(item)
        self.doc.recompute()
        return name

    def square(self, name, size=10, z=0):
        points = [V(0, 0, 0), V(size, 0, 0), V(size, size, 0), V(0, size, 0)]
        return self.sketch(name, [Part.LineSegment(points[i], points[(i + 1) % 4]) for i in range(4)], (0, 0, z))

    def circle(self, name, radius, z=0, center=(5, 5)):
        return self.sketch(name, [Part.Circle(V(center[0], center[1], 0), V(0, 0, 1), radius)], (0, 0, z))

    def made(self, tool, params):
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        shape = self.shape(result["name"])
        self.assertTrue(shape.isValid())
        self.assertEqual(result["shape"]["volume"], round(shape.Volume, 6) if shape.Solids else 0)
        return result, shape

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before))
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class LoftTest(SurfaceTestCase):
    def test_square_to_circle_solid_shell_ruled_and_point(self):
        profiles = [self.square("A"), self.circle("B", 4, z=10)]
        result, shape = self.made("part.loft", {"profiles": profiles, "solid": True})
        self.assertEqual((len(shape.Solids), result["shape"]["solids"]), (1, 1))
        self.assertAlmostEqual(shape.BoundBox.ZMax, 10, places=6)
        self.assertTrue(self.doc.getObject("A").Visibility)  # as TaskLoft leaves it
        _, shell = self.made("part.loft", {"profiles": profiles})
        self.assertEqual((shell.ShapeType, len(shell.Solids)), ("Shell", 0))
        _, ruled = self.made("part.loft", {"profiles": profiles, "ruled": True, "solid": True, "max_degree": 3})
        self.assertGreater(ruled.Volume, 0)
        tip = self.doc.addObject("Part::Vertex", "Tip")
        tip.X, tip.Y, tip.Z = 5, 5, 20
        _, cone = self.made("part.loft", {"profiles": profiles + ["Tip"], "solid": True})
        self.assertAlmostEqual(cone.BoundBox.ZMax, 20, places=6)

    def test_closed_loft_and_a_face_profile_through_a_binder(self):
        profiles = [self.square("A"), self.circle("B", 4, z=10), self.square("C", 6, z=20)]
        _, shape = self.made("part.loft", {"profiles": profiles, "closed": True, "solid": True})
        self.assertGreater(shape.Volume, 0)
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        result, shape = self.made("part.loft", {"profiles": [{"object": "Box", "sub": "Face6"}, self.circle("D", 1, z=30)]})
        self.assertAlmostEqual(shape.BoundBox.ZMin, 10, places=6)
        self.assertEqual(self.doc.getObject(result["binders"][0]).TypeId, "PartDesign::SubShapeBinder")
        self.assertTrue(box.Visibility)

    def test_invalid_params_name_the_field(self):
        profiles = [self.square("A"), self.circle("B", 4, z=10)]
        for params, path in (
            ({"profiles": profiles[:1]}, "params.profiles"),
            ({"profiles": profiles, "closed": True}, "params.closed"),
            ({"profiles": profiles, "max_degree": 1}, "params.max_degree"),
            ({"profiles": profiles, "max_degree": 26}, "params.max_degree"),
            ({"profiles": [profiles[0], "Nope"]}, "params.profiles[1]"),
            ({"profiles": [profiles[0], {"object": "A", "sub": "Edge9"}]}, "params.profiles[1].sub"),
        ):
            with self.subTest(path=path):
                code = "invalid_params" if path in ("params.profiles", "params.closed", "params.max_degree") else "bad_reference"
                self.assertUnchanged("part.loft", params, code, path)

    def test_coincident_or_open_solid_profiles_are_execution_errors(self):
        a = self.square("A")
        self.assertUnchanged("part.loft", {"profiles": [a, a]}, "execution_error", words=("separation",))
        lines = [self.sketch(n, [Part.LineSegment(V(0, 0, 0), V(10, 0, 0))], (0, 0, z)) for n, z in (("L1", 0), ("L2", 5))]
        self.assertUnchanged("part.loft", {"profiles": lines, "solid": True}, "execution_error", words=("no volume",))


class SweepTest(SurfaceTestCase):
    def spine(self, name, points):
        segments = [Part.LineSegment(V(*points[i]), V(*points[i + 1])) for i in range(len(points) - 1)]
        return self.sketch(name, segments, rotation=App.Rotation(V(1, 0, 0), 90))  # sketch y is global z

    def test_circle_along_a_straight_spine_whole_or_edge(self):
        profile, spine = self.circle("P", 1, center=(0, 0)), self.spine("S", [(0, 0, 0), (0, 20, 0)])
        for ref in (spine, {"object": spine, "sub": "Edge1"}):
            with self.subTest(spine=ref):
                result, shape = self.made("part.sweep", {"profiles": [profile], "spine": ref, "solid": True})
                self.assertAlmostEqual(shape.Volume, math.pi * 20, places=4)
        self.assertTrue(self.doc.getObject(spine).Visibility)

    def test_transitions_on_a_corner_and_frenet(self):
        profile, spine = self.circle("P", 1, center=(0, 0)), self.spine("S", [(0, 0, 0), (0, 20, 0), (20, 20, 0)])
        volumes = {}
        for transition in ("transformed", "right_corner", "round_corner"):
            params = {"profiles": [profile], "spine": spine, "solid": True, "transition": transition, "frenet": True}
            volumes[transition] = self.made("part.sweep", params)[1].Volume
        self.assertEqual(len({round(v, 3) for v in volumes.values()}), 3)

    def test_errors(self):
        profile, spine = self.circle("P", 1, center=(0, 0)), self.spine("S", [(0, 0, 0), (0, 20, 0)])
        self.assertUnchanged("part.sweep", {"profiles": [], "spine": spine}, "invalid_params", "params.profiles")
        self.assertUnchanged("part.sweep", {"profiles": [profile], "spine": {"object": spine, "sub": "Face1"}}, "bad_reference", "params.spine.sub")
        in_plane = self.sketch("IP", [Part.LineSegment(V(0, 0, 0), V(20, 0, 0))])
        self.assertUnchanged("part.sweep", {"profiles": [profile], "spine": in_plane, "solid": True}, "execution_error", words=("no volume", "cross"))
        line = self.sketch("L", [Part.LineSegment(V(0, 0, 0), V(5, 0, 0))])
        self.assertUnchanged("part.sweep", {"profiles": [line], "spine": spine, "solid": True}, "execution_error", words=("closed",))


class RuledSurfaceTest(SurfaceTestCase):
    def lines(self):
        first, second = self.doc.addObject("Part::Line", "Line1"), self.doc.addObject("Part::Line", "Line2")
        first.X2, first.Z2 = 10, 0  # Part::Line defaults to (0, 0, 0)-(0, 0, 1)
        second.X2 = 10
        second.Z1 = second.Z2 = 5
        self.doc.recompute()
        return "Line1", "Line2"

    def test_between_two_lines_and_reversed(self):
        first, second = self.lines()
        _, shape = self.made("part.ruled_surface", {"curve1": first, "curve2": {"object": second, "sub": "Edge1"}})
        self.assertAlmostEqual(shape.Area, 50, places=6)
        _, twisted = self.made("part.ruled_surface", {"curve1": first, "curve2": second, "orientation": "reversed"})
        self.assertNotAlmostEqual(twisted.Area, 50, places=3)

    def test_errors(self):
        first, _ = self.lines()
        self.assertUnchanged("part.ruled_surface", {"curve1": first, "curve2": first}, "execution_error", words=("no area",))
        self.assertUnchanged("part.ruled_surface", {"curve1": first, "curve2": "Nope"}, "bad_reference", "params.curve2")


class MakeFaceTest(SurfaceTestCase):
    def test_square_with_a_hole_and_makers(self):
        profiles = [self.square("A"), self.circle("H", 2)]
        result, shape = self.made("part.make_face", {"profiles": profiles})
        self.assertAlmostEqual(shape.Area, 100 - math.pi * 4, places=6)
        self.assertEqual(result["shape"]["faces"], 1)
        _, simple = self.made("part.make_face", {"profiles": profiles, "maker": "simple"})
        self.assertEqual(len(simple.Faces), 2)

    def test_errors(self):
        line = self.sketch("L", [Part.LineSegment(V(0, 0, 0), V(5, 0, 0))])
        self.assertUnchanged("part.make_face", {"profiles": [line]}, "execution_error", words=("closed",))
        self.assertUnchanged("part.make_face", {"profiles": []}, "invalid_params", "params.profiles")
        self.assertUnchanged("part.make_face", {"profiles": [line], "maker": "nope"}, "invalid_params", "params.maker")


class ProjectOnSurfaceTest(SurfaceTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")
        self.circle("P", 2, z=30)
        self.doc.recompute()
        self.top = {"object": "Box", "sub": "Face6"}

    def test_whole_sketch_edges_faces_solid_and_offset(self):
        result, shape = self.made("part.project_on_surface", {"support": self.top, "sources": ["P"], "mode": "edges"})
        self.assertAlmostEqual(shape.Length, 4 * math.pi, places=6)
        self.assertAlmostEqual(shape.BoundBox.ZMax, 10, places=6)
        face = self.call("part.make_face", {"profiles": ["P"]})["name"]
        _, shape = self.made("part.project_on_surface", {"support": self.top, "sources": [{"object": face, "sub": "Face1"}], "offset": 1})
        self.assertAlmostEqual(shape.Area, 4 * math.pi, places=6)
        self.assertAlmostEqual(shape.BoundBox.ZMin, 11, places=6)
        _, solid = self.made("part.project_on_surface", {"support": self.top, "sources": [face], "height": 3})
        self.assertAlmostEqual(solid.Volume, 12 * math.pi, places=4)

    def test_misses_and_bad_params(self):
        far = self.circle("F", 2, z=30, center=(100, 100))
        self.assertUnchanged("part.project_on_surface", {"support": self.top, "sources": [far]}, "execution_error", words=("empty",))
        self.assertUnchanged("part.project_on_surface", {"support": self.top, "sources": ["P"], "direction": [1, 0, 0]}, "execution_error", words=("direction",))
        self.assertUnchanged("part.project_on_surface", {"support": self.top, "sources": ["P"], "mode": "faces"}, "execution_error", words=("empty",))
        for params, path in (
            ({"height": 2, "mode": "edges"}, "params.height"),
            ({"height": -1}, "params.height"),
            ({"direction": [0, 0, 0]}, "params.direction"),
            ({"sources": []}, "params.sources"),
        ):
            with self.subTest(path=path):
                self.assertUnchanged("part.project_on_surface", dict({"support": self.top, "sources": ["P"]}, **params), "invalid_params", path)
        self.assertUnchanged("part.project_on_surface", {"support": {"object": "Box", "sub": "Edge1"}, "sources": ["P"]}, "bad_reference", "params.support.sub")


class VisibilityTest(SurfaceTestCase):
    """As the Part GUI commands: TaskLoft, TaskSweep, Part_MakeFace, Part_RuledSurface and
    DlgProjectionOnSurface leave their inputs shown."""

    def test_every_tool_leaves_its_inputs_shown(self):
        square, circle = self.square("A"), self.circle("B", 4, z=10)
        spine = self.sketch("S", [Part.LineSegment(V(0, 0, 0), V(0, 20, 0))], rotation=App.Rotation(V(1, 0, 0), 90))
        line1, line2 = self.doc.addObject("Part::Line", "Line1"), self.doc.addObject("Part::Line", "Line2")
        line1.X2, line1.Z2, line2.X2, line2.Z1, line2.Z2 = 10, 0, 10, 5, 5
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        self.call("part.loft", {"profiles": [square, circle], "solid": True})
        self.call("part.sweep", {"profiles": [self.circle("P", 1, center=(0, 0))], "spine": spine, "solid": True})
        self.call("part.make_face", {"profiles": [square]})
        self.call("part.ruled_surface", {"curve1": "Line1", "curve2": "Line2"})
        self.call("part.project_on_surface", {"support": {"object": "Box", "sub": "Face6"}, "sources": [circle]})
        names = ("A", "B", "S", "P", "Line1", "Line2", "Box")
        self.assertEqual({n: self.doc.getObject(n).Visibility for n in names}, dict.fromkeys(names, True))

    def test_a_failed_call_leaves_visibility_unchanged(self):
        square = self.square("A")
        self.doc.getObject(square).Visibility = False
        self.assertUnchanged("part.loft", {"profiles": [square, square]}, "execution_error")
        self.assertFalse(self.doc.getObject(square).Visibility)


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("part.loft", "part loft profiles ruled"),
            ("part.sweep", "part sweep spine frenet"),
            ("part.ruled_surface", "part ruled surface curves"),
            ("part.make_face", "part make face wires"),
            ("part.project_on_surface", "part project on surface"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])

    def test_partdesign_queries_still_rank_partdesign_first(self):
        for query, tool in (("loft sections", "partdesign.loft"), ("pipe sweep path", "partdesign.pipe"),
                            ("revolve sketch", "partdesign.revolution"), ("extrude sketch", "partdesign.pad")):
            with self.subTest(query=query):
                self.assertEqual(self.reg.find(query, 1)[0]["id"], tool)
