# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.section, techdraw.text and techdraw.balloon, through the public registry API."""

import math

from _support import DocTestCase


class _PlateDrawing(DocTestCase):
    """A 100x60x8 plate with a through hole of diameter 8 at (20, 20); a front view at scale 2 and a top view."""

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

    def vertex(self, point):
        for index, vertex in enumerate(self.shape(self.body).Vertexes):
            if [round(c, 6) for c in vertex.Point] == point:
                return {"object": self.body, "sub": "Vertex%d" % (index + 1)}
        self.fail("no vertex at %s" % point)

    def on_page(self, result):
        obj = self.doc.getObject(result["name"])
        self.assertIn(obj, self.doc.getObject(self.page).Views)
        self.assertEqual(result["verification"]["invalid_objects"], [])
        self.assertEqual(result["page"], self.page)
        return obj


def _vertical_xs(view):
    """x of the view's straight vertical visible edges."""
    xs = []
    for edge in view.getVisibleEdges():
        if edge.Curve.TypeId == "Part::GeomLine":
            a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
            if abs(a.x - b.x) < 1e-6 and abs(a.y - b.y) > 1e-6:
                xs.append(round(a.x, 4))
    return sorted(set(xs))


class TechDrawSectionTest(_PlateDrawing):
    def test_a_right_section_through_the_hole_shows_its_walls(self):
        result = self.call("techdraw.section", {"view": self.front, "direction": "right", "origin": [20, 20, 4]})
        section = self.on_page(result)
        self.assertEqual(section.TypeId, "TechDraw::DrawViewSection")
        self.assertEqual(section.BaseView.Name, self.front)
        self.assertEqual([o.Name for o in section.Source], [self.body])
        self.assertEqual(section.SectionDirection, "Right")
        self.assertEqual(section.SectionSymbol, "A")
        # looking to the right of the front view (+X): the view direction points back at the viewer
        self.assertVectorAlmostEqual(section.Direction, (-1, 0, 0))
        self.assertVectorAlmostEqual(section.SectionNormal, (-1, 0, 0))
        self.assertVectorAlmostEqual(section.XDirection, (0, -1, 0))
        self.assertEqual(
            (result["base"], result["symbol"], result["normal"], result["origin"], result["scale"]),
            (self.front, "A", [-1, 0, 0], [20, 20, 4], 2),  # the base view's scale
        )
        # cut at x=20: besides the plate's two ends, the hole's walls appear, 8 mm (x scale 2) apart
        xs = _vertical_xs(section)
        inner = [x for x in xs if min(xs) < x < max(xs)]
        self.assertTrue(any(abs(abs(a - b) - 16) < 1e-3 for a in inner for b in inner), xs)
        plain = self.doc.getObject(self.call("techdraw.view", {"page": self.page, "objects": [self.body], "direction": "left"})["name"])
        plain.recompute()
        self.assertEqual(len(_vertical_xs(plain)), 2)  # uncut, the hole is hidden

    def test_a_down_section_cuts_across_the_plate(self):
        result = self.call(
            "techdraw.section",
            {"view": self.front, "direction": "down", "origin": [20, 20, 4], "symbol": "B", "scale": 1, "x": 60, "y": 50},
        )
        section = self.on_page(result)
        self.assertEqual((section.SectionDirection, section.SectionSymbol), ("Down", "B"))
        self.assertVectorAlmostEqual(section.Direction, (0, 0, 1))
        self.assertVectorAlmostEqual(section.XDirection, (1, 0, 0))
        self.assertEqual((result["symbol"], result["normal"]), ("B", [0, 0, 1]))
        self.assertEqual((result["scale"], result["x"], result["y"]), (1, 60, 50))
        self.assertEqual((section.ScaleType, section.X.Value, section.Y.Value), ("Custom", 60, 50))
        radii = [round(e.Curve.Radius, 4) for e in section.getVisibleEdges() if e.Curve.TypeId == "Part::GeomCircle"]
        self.assertEqual(radii, [4])  # the hole, cut at mid-thickness

    def test_up_and_left_and_the_default_origin(self):
        up = self.call("techdraw.section", {"view": self.front, "direction": "up"})
        self.assertEqual(up["normal"], [0, 0, -1])
        self.assertEqual(up["origin"], [50, 30, 4])  # the centre of the plate
        self.assertVectorAlmostEqual(self.doc.getObject(up["name"]).SectionOrigin, (50, 30, 4))
        left = self.call("techdraw.section", {"view": self.front, "direction": "left", "origin": [20, 20, 4]})
        section = self.on_page(left)
        self.assertEqual(section.SectionDirection, "Left")
        self.assertVectorAlmostEqual(section.Direction, (1, 0, 0))
        self.assertVectorAlmostEqual(section.XDirection, (0, 1, 0))

    def test_a_section_can_be_cut_again(self):
        first = self.call("techdraw.section", {"view": self.front, "direction": "right", "origin": [20, 20, 4]})
        second = self.call("techdraw.section", {"view": first["name"], "direction": "right", "origin": [20, 20, 4], "symbol": "C"})
        self.assertEqual(self.on_page(second).BaseView.Name, first["name"])

    def test_bad_view_direction_and_origin(self):
        before = self.snapshot()
        err = self.call_error("techdraw.section", {"view": self.page, "direction": "right"})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.view"))
        self.assertIn(self.front, err.details["options"])
        err = self.call_error("techdraw.section", {"view": self.front, "direction": "aligned"})
        self.assertEqual((err.code, err.details["errors"][0]["path"]), ("invalid_params", "params.direction"))
        err = self.call_error("techdraw.section", {"view": self.front, "direction": "right", "origin": [1, 2]})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.origin"))
        self.assertEqual(self.snapshot(), before)


class TechDrawTextTest(_PlateDrawing):
    def test_lines_position_and_size(self):
        result = self.call("techdraw.text", {"page": self.page, "text": "Plate\nSteel S235", "x": 50, "y": 40, "size": 7})
        text = self.on_page(result)
        self.assertEqual(text.TypeId, "TechDraw::DrawViewAnnotation")
        self.assertEqual(list(text.Text), ["Plate", "Steel S235"])
        self.assertEqual((text.X.Value, text.Y.Value, text.TextSize.Value), (50, 40, 7))
        self.assertEqual((result["lines"], result["x"], result["y"]), (["Plate", "Steel S235"], 50, 40))

    def test_default_position_is_the_page_centre(self):
        result = self.call("techdraw.text", {"page": self.page, "text": "Note"})
        template = self.doc.getObject(self.page).Template
        self.assertEqual((result["x"], result["y"]), (template.Width.Value / 2, template.Height.Value / 2))
        self.assertEqual(list(self.on_page(result).Text), ["Note"])

    def test_bad_page(self):
        before = self.snapshot()
        err = self.call_error("techdraw.text", {"page": self.front, "text": "Note"})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.page"))
        self.assertEqual(self.snapshot(), before)


class TechDrawBalloonTest(_PlateDrawing):
    """Balloon OriginX/OriginY and X/Y are view coordinates: mm from the view centre, unscaled, +Y up."""

    def test_line_anchor_in_a_scaled_view_and_numbering(self):
        # front view, centre (50, 30, 4): 2D x = X - 50, y = Z - 4; the top front edge's midpoint (50, 0, 8) is (0, 4)
        result = self.call("techdraw.balloon", {"view": self.front, "anchor": self.edge([0, 0, 8], [100, 0, 8])})
        balloon = self.on_page(result)
        self.assertEqual(balloon.TypeId, "TechDraw::DrawViewBalloon")
        self.assertEqual(balloon.SourceView.Name, self.front)
        self.assertAlmostEqual(balloon.OriginX.Value, 0, places=6)
        self.assertAlmostEqual(balloon.OriginY.Value, 4, places=6)
        self.assertAlmostEqual(balloon.X.Value, 10, places=6)  # 20 mm on the page at scale 2, as the GUI does
        self.assertAlmostEqual(balloon.Y.Value, 14, places=6)
        self.assertEqual((result["text"], balloon.Text, result["origin"], result["x"], result["y"]), ("1", "1", [0, 4], 10, 14))
        second = self.call("techdraw.balloon", {"view": self.front, "anchor": self.edge([0, 0, 0], [0, 0, 8])})
        self.assertEqual(second["text"], "2")
        self.assertEqual(self.doc.getObject(self.page).NextBalloonIndex, 3)

    def test_circle_and_vertex_anchors_with_given_text_and_position(self):
        # top view, centre (50, 30, 4): 2D x = X - 50, y = Y - 30; the hole centre is (-30, -10)
        result = self.call("techdraw.balloon", {"view": self.top, "anchor": self.hole_edge(8), "text": "A1", "x": -40, "y": 5})
        balloon = self.on_page(result)
        self.assertAlmostEqual(math.hypot(balloon.OriginX.Value + 30, balloon.OriginY.Value + 10), 4, places=6)
        self.assertEqual((balloon.Text, balloon.X.Value, balloon.Y.Value), ("A1", -40, 5))
        self.assertEqual(self.doc.getObject(self.page).NextBalloonIndex, 1)  # a given text uses no number
        corner = self.call("techdraw.balloon", {"view": self.top, "anchor": self.vertex([100, 60, 8])})
        self.assertEqual((corner["origin"], corner["text"]), ([50, 30], "1"))

    def test_an_anchor_not_visible_names_the_visible_edges(self):
        before = self.snapshot()
        vertical = self.edge([0, 0, 0], [0, 0, 8])
        err = self.call_error("techdraw.balloon", {"view": self.top, "anchor": vertical})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.anchor"))
        self.assertIn(self.top, err.message)
        self.assertNotIn(vertical["sub"], err.details["options"])
        self.assertIn(self.edge([0, 0, 8], [100, 0, 8])["sub"], err.details["options"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.doc.getObject(self.page).NextBalloonIndex, 1)

    def test_bad_view(self):
        err = self.call_error("techdraw.balloon", {"view": self.page, "anchor": self.hole_edge(8)})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.view"))
        self.assertIn(self.top, err.details["options"])
