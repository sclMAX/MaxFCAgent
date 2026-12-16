# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.dimension: 3D edges and vertices mapped to the view's 2D geometry, through the public registry API."""

from _support import DocTestCase, rectangle_sketch


class HolePlateCase(DocTestCase):
    """A 100x60x8 plate with a through hole of diameter 8 at (20, 20), drawn from the front at scale 2 and the top."""

    def setUp(self):
        super().setUp()
        self.body = self.make_plate()[0]
        sketch = self.call(
            "sketch.create",
            {
                "body": self.body, "plane": "XY", "offset": 8,
                "geometry": [{"type": "circle", "center": [20, 20], "radius": 4}],
                "constraints": [{"type": "lock", "geo1": 0, "pos1": "center"}, {"type": "diameter", "geo1": 0, "value": 8}],
            },
        )["name"]
        self.call("partdesign.pocket", {"sketch": sketch, "through_all": True})
        self.page = self.call("techdraw.page", {})["name"]
        self.front = self.call("techdraw.view", {"page": self.page, "objects": [self.body], "scale": 2})["name"]
        self.top = self.call("techdraw.view", {"page": self.page, "objects": [self.body], "direction": "top"})["name"]
        self.edges = self.call("shape.topology", {"object": self.body})["edges"]

    def edge(self, start, end):
        for edge in self.edges:
            if sorted([edge["start"], edge["end"]]) == sorted([start, end]):
                return {"object": self.body, "sub": edge["name"]}
        self.fail("no edge from %s to %s" % (start, end))

    def hole_edge(self, z):
        for edge in self.edges:
            if edge["curve"] == "Circle" and edge["center"][2] == z:
                return {"object": self.body, "sub": edge["name"]}
        self.fail("no hole edge at z %s" % z)

    def dimension(self, view, kind, refs):
        result = self.call("techdraw.dimension", {"view": view, "type": kind, "refs": refs})
        dim = self.doc.getObject(result["name"])
        self.assertIn(dim, self.doc.getObject(self.page).Views)
        self.assertEqual(result["verification"]["invalid_objects"], [])
        return result, dim


class TechDrawDimensionTest(HolePlateCase):
    """3D edges are mapped to the view's edges."""

    def test_distance_x_of_a_3d_edge_in_a_scaled_view(self):
        result, dim = self.dimension(self.front, "distance_x", [self.edge([0, 0, 0], [100, 0, 0])])
        self.assertEqual(result["value"], 100)  # true size, not the drawn 200
        self.assertEqual(dim.Type, "DistanceX")
        self.assertEqual(dim.References2D[0][0].Name, self.front)
        self.assertEqual(result["view_refs"], [dim.References2D[0][1][0]])

    def test_distance_y_of_a_vertical_edge(self):
        result, _ = self.dimension(self.front, "distance_y", [self.edge([0, 0, 0], [0, 0, 8])])
        self.assertEqual(result["value"], 8)

    def test_a_zero_distance_is_refused(self):
        before = self.snapshot()
        err = self.call_error(
            "techdraw.dimension", {"view": self.front, "type": "distance_x", "refs": [self.edge([0, 0, 0], [0, 0, 8])]}
        )
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.type"))
        self.assertIn("distance_y", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_diameter_and_radius_of_the_hole(self):
        diameter, dim = self.dimension(self.top, "diameter", [self.hole_edge(8)])
        self.assertEqual((diameter["value"], dim.Type), (8, "Diameter"))
        radius, _ = self.dimension(self.top, "radius", [self.hole_edge(8)])
        self.assertEqual(radius["value"], 4)

    def test_angle_between_two_edges(self):
        result, dim = self.dimension(
            self.top, "angle", [self.edge([0, 0, 8], [100, 0, 8]), self.edge([0, 0, 8], [0, 60, 8])]
        )
        self.assertEqual((result["value"], dim.Type), (90, "Angle"))

    def test_distance_between_two_vertices(self):
        corner = self.edge([0, 0, 8], [100, 0, 8])
        result, _ = self.dimension(
            self.top, "distance_x", [dict(corner, sub=self._vertex([0, 0, 8])), dict(corner, sub=self._vertex([100, 60, 8]))]
        )
        self.assertEqual(result["value"], 100)

    def _vertex(self, point):
        for index, vertex in enumerate(self.shape(self.body).Vertexes):
            if [round(c, 6) for c in vertex.Point] == point:
                return "Vertex%d" % (index + 1)
        self.fail("no vertex at %s" % point)

    def test_a_circle_with_another_ref_measures_from_its_centre(self):
        left = self.edge([0, 0, 8], [0, 60, 8])
        result, _ = self.dimension(self.top, "distance_x", [left, self.hole_edge(8)])
        self.assertEqual(result["value"], 20)  # hole position: left side to the hole centre
        result, _ = self.dimension(self.top, "distance_y", [self.edge([0, 0, 8], [100, 0, 8]), self.hole_edge(8)])
        self.assertEqual(result["value"], 20)

    def test_dimension_on_a_projection_group_view(self):
        group = self.call("techdraw.projection_group", {"page": self.page, "objects": [self.body]})
        top = [v["name"] for v in group["views"] if v["projection"] == "Top"][0]
        result, _ = self.dimension(top, "distance_y", [self.edge([0, 0, 8], [0, 60, 8])])
        self.assertEqual(result["value"], 60)

    def test_an_edge_seen_end_on_names_the_visible_edges(self):
        before = self.snapshot()
        vertical = self.edge([0, 0, 0], [0, 0, 8])
        err = self.call_error("techdraw.dimension", {"view": self.top, "type": "distance", "refs": [vertical]})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.refs[0]"))
        self.assertIn(self.top, err.message)
        self.assertNotIn(vertical["sub"], err.details["options"])
        self.assertIn(self.edge([0, 0, 8], [100, 0, 8])["sub"], err.details["options"])
        self.assertIn(self.hole_edge(8)["sub"], err.details["options"])
        self.assertEqual(self.snapshot(), before)

    def test_radius_needs_one_circular_edge(self):
        err = self.call_error(
            "techdraw.dimension", {"view": self.top, "type": "radius", "refs": [self.edge([0, 0, 8], [100, 0, 8])]}
        )
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.refs[0]"))
        err = self.call_error("techdraw.dimension", {"view": self.top, "type": "radius", "refs": []})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.refs"))

    def test_view_must_be_a_part_view(self):
        err = self.call_error("techdraw.dimension", {"view": self.page, "type": "distance", "refs": [self.hole_edge(8)]})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.view"))
        self.assertIn(self.front, err.details["options"])

    def test_text_goes_outside_the_drawing(self):
        # Front view at scale 2: the plate spans x -50..50 and y -4..4 around the view centre (unscaled); the text
        # sits 8 mm on the page beyond it, in page mm from the view centre.
        bottom, _ = self.dimension(self.front, "distance_x", [self.edge([0, 0, 0], [100, 0, 0])])
        self.assertEqual((bottom["x"], bottom["y"]), (0, -16))
        left, _ = self.dimension(self.front, "distance_y", [self.edge([0, 0, 0], [0, 0, 8])])
        self.assertEqual((left["x"], left["y"]), (-108, 0))
        scale = self.doc.getObject(self.top).getScale()
        hole, dim = self.dimension(self.top, "diameter", [self.hole_edge(8)])
        reach = (4 + 8 / scale) * 0.5 ** 0.5  # the hole centre is at (-30, -10) from the top view's centre
        self.assertAlmostEqual(dim.X.Value, (-30 + reach) * scale, places=6)
        self.assertAlmostEqual(dim.Y.Value, (-10 + reach) * scale, places=6)

    def test_x_and_y_place_the_text(self):
        result = self.call(
            "techdraw.dimension",
            {"view": self.front, "type": "distance_x", "refs": [self.edge([0, 0, 0], [100, 0, 0])], "x": 12, "y": -30},
        )
        dim = self.doc.getObject(result["name"])
        self.assertEqual((dim.X.Value, dim.Y.Value, result["x"], result["y"]), (12, -30, 12, -30))

    def test_projection_drains_hlr_before_and_after_the_recompute(self):
        # DrawViewPart::execute skips a recompute while an earlier GUI hidden-line result is pending, so the
        # mapper delivers that one first, recomputes, then waits for the new one (the GUI-only wait is a spy here).
        from freecad.maxfcagent.tools import techdraw

        calls = []
        view = self.doc.getObject(self.front)

        class Spy:
            def recompute(self):
                calls.append("recompute")
                return view.recompute()

            def __getattr__(self, name):
                return getattr(view, name)

        original = techdraw._wait_for_hlr
        techdraw._wait_for_hlr = lambda deadline: calls.append("wait")
        try:
            techdraw._Projection(Spy())
        finally:
            techdraw._wait_for_hlr = original
        self.assertEqual(calls, ["wait", "recompute", "wait"])

    def test_one_coordinate_keeps_the_computed_other(self):
        only_x = self.call(
            "techdraw.dimension",
            {"view": self.front, "type": "distance_x", "refs": [self.edge([0, 0, 0], [100, 0, 0])], "x": 12},
        )
        self.assertEqual((only_x["x"], only_x["y"]), (12, -16))
        only_y = self.call(
            "techdraw.dimension",
            {"view": self.front, "type": "distance_y", "refs": [self.edge([0, 0, 0], [0, 0, 8])], "y": 5},
        )
        self.assertEqual((only_y["x"], only_y["y"]), (-108, 5))

    def test_text_placement_branches(self):
        # Front view at scale 2 (plate x -50..50, y -4..4 unscaled): text 8 mm on the page beyond the drawing.
        top, _ = self.dimension(self.front, "distance_x", [self.edge([0, 0, 8], [100, 0, 8])])
        self.assertEqual((top["x"], top["y"]), (0, 16))
        right, _ = self.dimension(self.front, "distance_y", [self.edge([100, 0, 0], [100, 0, 8])])
        self.assertEqual((right["x"], right["y"]), (108, 0))
        aligned, _ = self.dimension(self.front, "distance", [self.edge([0, 0, 0], [100, 0, 0])])
        self.assertEqual((aligned["x"], aligned["y"]), (0, -16))  # away from the drawing centre: down
        # Two edges meeting at a corner span the whole top view, so their centre is the drawing's: straight up.
        angle, _ = self.dimension(
            self.top, "angle", [self.edge([0, 0, 8], [100, 0, 8]), self.edge([0, 0, 8], [0, 60, 8])]
        )
        self.assertEqual((angle["x"], angle["y"]), (0, 8))


class CurvedEdgeTest(HolePlateCase):
    """Edges that project as neither lines nor face-on circles: the plate's hole seen at an angle (an ellipse in the
    view) and a B-spline edge."""

    def setUp(self):
        super().setUp()
        import FreeCAD as App
        import Part

        self.tilted = self.call(
            "techdraw.view", {"page": self.page, "objects": [self.body], "direction": [0, -1, 1]}
        )["name"]
        # A prism under a B-spline from (40, 0) to (0, 10), 5 high, and a 5 mm cube at x 60 in one Part feature.
        points = [App.Vector(40, 0, 0), App.Vector(30, 12, 0), App.Vector(15, 18, 0), App.Vector(0, 10, 0)]
        spline = Part.BSplineCurve()
        spline.interpolate(points)
        outline = Part.Wire([
            spline.toShape(),
            Part.LineSegment(points[-1], App.Vector(0, 0, 0)).toShape(),
            Part.LineSegment(App.Vector(0, 0, 0), points[0]).toShape(),
        ])
        prism = Part.Face(outline).extrude(App.Vector(0, 0, 5))
        part = self.doc.addObject("Part::Feature", "Curved")
        part.Shape = Part.Compound([prism, Part.makeBox(5, 5, 5, App.Vector(60, 0, 0))])
        self.doc.recompute()
        self.part = part.Name
        self.part_top = self.call(
            "techdraw.view", {"page": self.page, "objects": [self.part], "direction": "top"}
        )["name"]

    def part_edge(self, match):
        for index, edge in enumerate(self.shape(self.part).Edges):
            if match(edge):
                return {"object": self.part, "sub": "Edge%d" % (index + 1)}
        self.fail("no such edge on %s" % self.part)

    def spline_edge(self):
        return self.part_edge(lambda e: e.Curve.TypeId == "Part::GeomBSplineCurve" and e.Vertexes[0].Point.z == 5)

    def test_a_circle_seen_at_an_angle_measures_to_its_nearest_point(self):
        # Seen from [0, -1, 1] the hole is an ellipse; X stays true size: plate side to the hole's edge, 20 - 4.
        left = self.edge([0, 0, 8], [0, 60, 8])
        result, dim = self.dimension(self.tilted, "distance_x", [left, self.hole_edge(8)])
        self.assertEqual(result["value"], 16)
        self.assertTrue(result["view_refs"][1].startswith("Edge"))
        balloon = self.call("techdraw.balloon", {"view": self.tilted, "anchor": self.hole_edge(8)})
        self.assertEqual(balloon["verification"]["invalid_objects"], [])

    def test_a_bspline_edge_measures_to_its_nearest_point(self):
        cube_side = self.part_edge(
            lambda e: e.Curve.TypeId == "Part::GeomLine" and sorted(v.Point.y for v in e.Vertexes) == [0, 5]
            and all(v.Point.x == 60 and v.Point.z == 5 for v in e.Vertexes)
        )
        result, _ = self.dimension(self.part_top, "distance_x", [self.spline_edge(), cube_side])
        self.assertEqual(result["value"], 20)  # the spline's end at x 40 to the cube at x 60

    def test_what_techdraw_cannot_measure_on_a_curve_is_refused(self):
        before = self.snapshot()
        err = self.call_error("techdraw.dimension", {"view": self.tilted, "type": "diameter", "refs": [self.hole_edge(8)]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.refs[0]"))
        self.assertIn("ellipse", err.message)
        self.assertIn("face-on", err.message)
        err = self.call_error("techdraw.dimension", {"view": self.part_top, "type": "distance", "refs": [self.spline_edge()]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.refs[0]"))
        self.assertIn("pair it with another ref", err.message)
        bottom = self.part_edge(lambda e: e.Curve.TypeId == "Part::GeomBSplineCurve" and e.Vertexes[0].Point.z == 0)
        err = self.call_error(
            "techdraw.dimension", {"view": self.part_top, "type": "distance_x", "refs": [self.spline_edge(), bottom]}
        )
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.refs[1]"))
        self.assertEqual(self.snapshot(), before)

    def test_not_visible_options_include_visible_curves(self):
        hidden = self.edge([0, 60, 0], [100, 60, 0])  # the bottom back edge, behind the plate from [0, -1, 1]
        err = self.call_error("techdraw.dimension", {"view": self.tilted, "type": "distance", "refs": [hidden]})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.refs[0]"))
        self.assertIn(self.hole_edge(8)["sub"], err.details["options"])
        self.assertNotIn(hidden["sub"], err.details["options"])


class MeshedSourceTest(DocTestCase):
    """An 80x50x10 plate at x 40..120 with a 2 mm fillet on one vertical edge only, its shape tessellated as the GUI
    does to display it. TechDraw centres a view on the exact bounding box of the source in the view's axes
    (makeGeometryForShape copies the shape without its mesh), while getGeometricCenter measures the meshed source,
    whose box differs where the fillet is curved: every view that sees the fillet's arc was shifted."""

    def setUp(self):
        super().setUp()
        self.body = self.call("partdesign.body", {})["name"]
        params = {"body": self.body, "plane": "XY"}
        params.update(rectangle_sketch(80, 50, corner=(40, 0)))
        self.call("partdesign.pad", {"sketch": self.call("sketch.create", params)["name"], "length": 10})
        corner = self.edge_between([120, 50, 0], [120, 50, 10])
        self.call("partdesign.fillet", {"object": self.doc.getObject(self.body).Tip.Name, "edges": [corner], "radius": 2})
        page = self.call("techdraw.page", {})["name"]
        group = self.call("techdraw.projection_group", {"page": page, "objects": [self.body],
                                                        "projections": ["Front", "Top", "Left"]})
        self.views = {v["projection"]: v["name"] for v in group["views"]}
        self.views["iso"] = self.call("techdraw.view", {"page": page, "objects": [self.body], "direction": [1, -1, 1]})["name"]
        self.doc.recompute()
        self.shape(self.body).tessellate(1.0)  # the GUI's display mesh, kept on the shape TechDraw reads

    def edge_between(self, start, end):
        for edge in self.call("shape.topology", {"object": self.body})["edges"]:
            if sorted([edge["start"], edge["end"]]) == sorted([start, end]):
                return edge["name"]
        self.fail("no edge from %s to %s" % (start, end))

    def measure(self, view, kind, *subs):
        refs = [{"object": self.body, "sub": sub} for sub in subs]
        return self.call("techdraw.dimension", {"view": self.views[view], "type": kind, "refs": refs})["value"]

    def test_views_of_a_meshed_asymmetric_part_map_its_edges(self):
        long_edge = self.edge_between([40, 0, 10], [120, 0, 10])
        self.assertEqual(self.measure("Front", "distance_x", long_edge), 80)
        self.assertEqual(self.measure("Top", "distance_x", long_edge), 80)
        self.assertEqual(self.measure("Left", "distance_x", self.edge_between([40, 0, 10], [40, 50, 10])), 50)
        self.assertAlmostEqual(self.measure("iso", "distance", long_edge), 80 * (2 / 3) ** 0.5, places=4)
        ends = self.shape(self.body).getElement(long_edge).Vertexes
        vertices = ["Vertex%d" % (i + 1) for i, v in enumerate(self.shape(self.body).Vertexes)
                    if any(v.Point.isEqual(end.Point, 1e-9) for end in ends)]
        self.assertEqual(self.measure("Top", "distance_x", *vertices), 80)


class EmptyViewTest(HolePlateCase):
    """The error when nothing of the referenced object maps: the view draws nothing, or draws only other objects."""

    def test_a_view_with_no_drawn_geometry_says_so(self):
        empty = self.doc.addObject("TechDraw::DrawViewPart", "Empty")  # a part view with nothing to draw
        self.doc.getObject(self.page).addView(empty)
        self.doc.recompute()
        before = self.snapshot()
        err = self.call_error("techdraw.dimension", {"view": empty.Name, "type": "distance_x",
                                                     "refs": [self.edge([0, 0, 0], [100, 0, 0])]})
        self.assertEqual((err.code, err.details["path"]), ("execution_error", "params.view"))
        self.assertIn("view %s has no drawn geometry yet (0 edges)" % empty.Name, err.message)
        self.assertIn("recompute", err.message)
        self.assertNotIn("visible edges", err.message)
        self.assertEqual(self.snapshot(), before)

    def test_a_view_of_other_objects_counts_its_edges(self):
        import Part

        box = self.doc.addObject("Part::Feature", "Box")
        box.Shape = Part.makeBox(5, 5, 5)
        self.doc.recompute()
        other = box.Name
        view = self.call("techdraw.view", {"page": self.page, "objects": [other], "direction": "top"})["name"]
        before = self.snapshot()
        err = self.call_error("techdraw.dimension", {"view": view, "type": "distance_x",
                                                     "refs": [self.edge([0, 0, 8], [100, 0, 8])]})
        self.assertEqual((err.code, err.details["path"], err.details["options"]), ("bad_reference", "params.refs[0]", []))
        self.assertIn("visible edges of %s: none (view %s draws 4 edges, none of them %s's)" % (self.body, view, self.body),
                      err.message)
        self.assertEqual(self.snapshot(), before)


class HlrWaitTest(DocTestCase):
    """The GUI-only wait for TechDraw's hidden-line threads, with FreeCAD.GuiUp and PySide's QtCore faked."""

    def setUp(self):
        super().setUp()
        import sys
        import types

        import FreeCAD as App

        self.body = self.make_plate()[0]
        self.page = self.call("techdraw.page", {})["name"]
        self.view = self.call("techdraw.view", {"page": self.page, "objects": [self.body]})["name"]
        self.edge = [e["name"] for e in self.call("shape.topology", {"object": self.body})["edges"]
                     if sorted([e["start"], e["end"]]) == [[0, 0, 0], [100, 0, 0]]][0]
        self.waits, self.delivered, self.done = [], [], [True, True]
        import time

        def wait_for_done(ms):  # each wait takes 0.2 s, so a shared budget shrinks between the two waits
            self.waits.append(ms)
            time.sleep(0.2)
            return self.done[len(self.waits) - 1]

        pool = types.SimpleNamespace(waitForDone=wait_for_done)
        qt_core = types.SimpleNamespace(
            QThreadPool=types.SimpleNamespace(globalInstance=lambda: pool),
            QCoreApplication=types.SimpleNamespace(sendPostedEvents=lambda receiver, kind: self.delivered.append(kind)),
            QEvent=types.SimpleNamespace(Type=types.SimpleNamespace(FutureCallOut="FutureCallOut")),
        )
        fake = types.ModuleType("PySide")
        fake.QtCore = qt_core
        saved_module, saved_gui = sys.modules.get("PySide"), App.GuiUp
        sys.modules["PySide"] = fake
        App.GuiUp = 1

        def restore():
            App.GuiUp = saved_gui
            if saved_module is None:
                sys.modules.pop("PySide", None)
            else:
                sys.modules["PySide"] = saved_module

        self.restore_gui = restore

    def tearDown(self):
        self.restore_gui()  # the real GUI state and PySide before DocTestCase closes the document
        super().tearDown()

    def dimension(self):
        return {"view": self.view, "type": "distance_x", "refs": [{"object": self.body, "sub": self.edge}]}

    def test_waits_then_delivers_only_future_call_outs(self):
        self.assertEqual(self.call("techdraw.dimension", self.dimension())["value"], 100)
        self.assertEqual(self.delivered, ["FutureCallOut", "FutureCallOut"])  # before and after the recompute
        self.assertEqual(len(self.waits), 2)
        self.assertLessEqual(self.waits[0], 60000)
        self.assertLessEqual(self.waits[1], self.waits[0] - 150)  # one 60 s budget for the whole call

    def test_timeout_is_an_execution_error_and_changes_nothing(self):
        self.done = [False, False]
        before = self.snapshot()
        err = self.call_error("techdraw.dimension", self.dimension())
        self.assertEqual(err.code, "execution_error")
        self.assertIn("background work", err.message)
        self.assertEqual(self.delivered, [])
        self.assertEqual(self.snapshot(), before)

    def test_timeout_after_the_recompute_changes_nothing(self):
        self.done = [True, False]  # the first wait succeeds, the view recomputes, the second wait times out
        before = self.snapshot()
        err = self.call_error("techdraw.dimension", self.dimension())
        self.assertEqual(err.code, "execution_error")
        self.assertEqual(len(self.waits), 2)
        self.assertEqual(self.snapshot(), before)

    def test_a_spent_budget_never_waits_forever(self):
        import time

        from freecad.maxfcagent.tools import techdraw

        techdraw._wait_for_hlr(time.monotonic() - 5)
        self.assertEqual(self.waits, [0])  # 0 returns at once; a negative value would make Qt wait forever


class GivenPositionTest(DocTestCase):
    def test_x_and_y_skip_the_default_position(self):
        from freecad.maxfcagent.tools import techdraw

        body = self.make_plate()[0]
        page = self.call("techdraw.page", {})["name"]
        view = self.call("techdraw.view", {"page": page, "objects": [body]})["name"]
        edge = [e["name"] for e in self.call("shape.topology", {"object": body})["edges"]
                if sorted([e["start"], e["end"]]) == [[0, 0, 0], [100, 0, 0]]][0]
        original = techdraw._text_position

        def unused(*args):
            raise AssertionError("the default position is computed although x and y are given")

        techdraw._text_position = unused
        try:
            result = self.call("techdraw.dimension", {"view": view, "type": "distance_x",
                                                      "refs": [{"object": body, "sub": edge}], "x": 3, "y": 4})
        finally:
            techdraw._text_position = original
        self.assertEqual((result["x"], result["y"]), (3, 4))
