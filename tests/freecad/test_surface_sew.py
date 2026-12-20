# SPDX-License-Identifier: LGPL-3.0-only
"""surface.sew (wave 8 T3, S6): box faces and a filling dome sewn into closed shells that part.make_solid closes,
an open set with its free edges, the tolerance and options, refusals with the document unchanged, undo."""

import json

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from _support import DocTestCase

SIDES = [{"object": "Box", "sub": "Face%d" % i} for i in range(1, 6)]  # every face of the 10 mm box but the top


class SewTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()

    def sew(self, params):
        """Call surface.sew; check its report against the shape and that one undo removes the feature."""
        before = self.snapshot()[0]
        result = self.call("surface.sew", params)
        obj = self.doc.getObject(result["name"])
        self.assertEqual((result["type"], result["shape"]["valid"]), ("Surface::Sewing", True))
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        free = [obj.Shape.getElement(name) for name in result["free_edges"]]
        self.assertTrue(all(len(obj.Shape.ancestorsOfType(e, Part.Face)) == 1 for e in free))
        self.assertEqual(result["closed"], result["shells"] == 1 and not free)
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result, self.doc.getObject(result["name"])

    def solid(self, name):
        made = self.call("part.make_solid", {"object": name})
        shape = self.doc.getObject(made["name"]).Shape
        self.assertTrue(shape.isValid())
        return shape.Volume

    def refused(self, params, code, path):
        before = self.snapshot()
        err = self.call_error("surface.sew", params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found, self.snapshot()), (code, path, before), err.message)
        return err

    def test_the_box_faces_sew_into_a_closed_shell_that_make_solid_closes(self):
        result, obj = self.sew({"shapes": ["Box"]})
        self.assertEqual((result["shape"]["type"], result["shape"]["faces"], result["shells"], result["closed"],
                          result["free_edges"]), ("Shell", 6, 1, True, []))  # fmt: skip
        self.assertEqual([sub for _, subs in obj.ShapeList for sub in subs], ["Face%d" % i for i in range(1, 7)])
        self.assertAlmostEqual(self.solid(result["name"]), 1000, places=3)

    def test_a_filling_dome_and_the_box_sides_close_into_a_freeform_solid(self):
        point = self.doc.addObject("Part::Vertex", "Pt")
        point.X, point.Y, point.Z = 5, 5, 14
        self.doc.recompute()
        top = [{"object": "Box", "sub": "Edge%d" % i} for i in (2, 6, 10, 12)]
        dome = self.call("surface.filling", {"boundary": top, "points": ["Pt"]})["name"]
        result, _ = self.sew({"shapes": SIDES + [dome]})
        self.assertEqual((result["shape"]["faces"], result["closed"]), (6, True))
        self.assertGreater(self.solid(result["name"]), 1100)

    def test_an_open_set_reports_its_free_edges(self):
        result, _ = self.sew({"shapes": SIDES})
        self.assertEqual((result["shape"]["type"], result["shells"], result["closed"], len(result["free_edges"])),
                         ("Shell", 1, False, 4))  # fmt: skip
        self.assertEqual(self.call_error("part.make_solid", {"object": result["name"]}).code, "execution_error")

    def test_the_tolerance_closes_a_gap_and_the_options_are_set(self):
        lid = self.doc.addObject("Part::Feature", "Lid")
        face = self.doc.getObject("Box").Shape.Faces[5].copy()
        face.translate(App.Vector(0, 0, 0.05))
        lid.Shape = face
        self.doc.recompute()
        gap, _ = self.sew({"shapes": SIDES + ["Lid"]})
        self.assertEqual((gap["closed"], len(gap["free_edges"])), (False, 8))
        options = {"tolerance": 0.1, "degenerate_shape": False, "cut_free_edges": False, "nonmanifold": True}
        result, obj = self.sew(dict(options, shapes=SIDES + ["Lid"]))
        self.assertEqual((obj.Tolerance, obj.DegenerateShape, obj.CutFreeEdges, obj.Nonmanifold), (0.1, False, False, True))
        self.assertEqual((result["closed"], result["shape"]["faces"]), (True, 6))
        self.assertGreater(self.solid(result["name"]), 1000)

    def test_bad_params_are_refused_with_the_document_unchanged(self):
        line = self.doc.addObject("Part::Line", "Line")
        self.doc.recompute()
        for params, code, path in (
            ({"shapes": []}, "invalid_params", "params.shapes"),
            ({"shapes": [SIDES[0]]}, "invalid_params", "params.shapes"),
            ({"shapes": ["Box"], "tolerance": 0}, "invalid_params", "params.tolerance"),
            ({"shapes": ["Box"], "tolerance": -1}, "invalid_params", "params.tolerance"),
            ({"shapes": [{"object": "Box", "sub": "Edge1"}, "Box"]}, "bad_reference", "params.shapes[0].sub"),
            ({"shapes": ["Box", line.Name]}, "invalid_params", "params.shapes[1]"),
            ({"shapes": ["Box", "Nope"]}, "bad_reference", "params.shapes[1]"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused(params, code, path)
        before = self.snapshot()
        self.assertEqual(self.call_error("surface.sew", {"shapes": ["Box"], "sewing_option": False}).code,
                         "invalid_params")  # always fails in 26.3 ("Resulting shape is null"), so not offered
        self.assertEqual(self.snapshot(), before)

    def test_example_matches_its_schema(self):
        found = next(t for t in self.reg.find("surface.sew", 30) if t["id"] == "surface.sew")
        self.assertIn("part.make_solid", found["doc"])
        example = json.loads(found["doc"].split("Example: ", 1)[1])
        self.assertEqual(schema.validate(found["input"], example), [])
