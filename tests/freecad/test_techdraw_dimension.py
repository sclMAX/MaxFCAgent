# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.dimension: 3D edges and vertices mapped to the view's 2D geometry, through the public registry API."""

from _support import DocTestCase


class TechDrawDimensionTest(DocTestCase):
    """A 100x60x8 plate with a through hole of diameter 8 at (20, 20); 3D edges are mapped to the view's edges."""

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
        techdraw._wait_for_hlr = lambda: calls.append("wait")
        try:
            techdraw._Projection(Spy())
        finally:
            techdraw._wait_for_hlr = original
        self.assertEqual(calls, ["wait", "recompute", "wait"])
