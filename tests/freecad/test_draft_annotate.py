# SPDX-License-Identifier: LGPL-3.0-only
"""draft.* annotations (wave 7 T2, S3, S8): text, label, dimensions, flip, ShapeString, fonts, hatch, facebinder."""

import json
import os
import tempfile

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("draft.text", "draft.label", "draft.linear_dimension", "draft.radial_dimension",
         "draft.angular_dimension", "draft.flip_dimension", "draft.shape_string", "draft.fonts", "draft.hatch",
         "draft.facebinder")  # fmt: skip


class DraftAnnotateTestCase(DocTestCase):
    def create(self, tool, params):
        """Call a create tool; check its report and that one undo removes the object."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        obj = self.doc.getObject(result["name"])
        self.assertEqual((result["label"], result["type"]), (obj.Label, obj.TypeId))
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result, self.doc.getObject(result["name"])

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found, self.snapshot()), (code, path, before), err.message)

    def box(self):
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube; Face6 is the top, z = 10
        self.doc.recompute()

    def font(self):
        return next(f["path"] for f in self.call("draft.fonts")["fonts"] if f["name"] == "DejaVuSans.ttf")


class TextTest(DraftAnnotateTestCase):
    def test_text_lines_at_a_position_in_the_plane(self):
        params = {"text": ["Hello", "World"], "position": [1, 2, 0], "placement": {"position": [0, 0, 5]}}
        result, obj = self.create("draft.text", params)
        self.assertEqual((result["draft_type"], result["text"], obj.Text), ("Text", ["Hello", "World"],
                                                                            ["Hello", "World"]))  # fmt: skip
        self.assertEqual(result["placement"]["position"], [1, 2, 5])

    def test_label_of_an_edge_shows_its_length(self):
        self.box()
        result, obj = self.create("draft.label", {"position": [30, 30, 0], "target": {"object": "Box",
                                                  "sub": "Edge1"}, "label_type": "Length"})  # fmt: skip
        self.assertEqual((result["draft_type"], result["target"]), ("Label", {"object": "Box", "sub": ["Edge1"]}))
        self.assertIn("10", result["text"][0])
        self.assertEqual(obj.LabelType, "Length")
        self.assertVectorAlmostEqual(obj.TargetPoint, (0, 0, 5))  # the edge's centre
        _, custom = self.create("draft.label", {"position": [5, 5, 0], "text": ["Note"], "target_point": [1, 1, 0]})
        self.assertEqual((custom.Text, custom.LabelType), (["Note"], "Custom"))


class DimensionTest(DraftAnnotateTestCase):
    def test_linear_dimension_between_two_points(self):
        result, obj = self.create("draft.linear_dimension", {"start": [0, 0, 0], "end": [30, 40, 0],
                                                             "dim_line": [0, 10, 0]})  # fmt: skip
        self.assertEqual((result["draft_type"], result["distance"]), ("LinearDimension", 50))
        self.assertEqual((result["start"], result["end"]), ([0, 0, 0], [30, 40, 0]))
        self.assertVectorAlmostEqual(obj.Dimline, (0, 10, 0))

    def test_linear_dimension_of_an_object_edge_follows_it(self):
        wire = self.call("draft.wire", {"points": [[0, 0, 0], [7, 0, 0], [7, 3, 0]]})["name"]
        result, obj = self.create("draft.linear_dimension", {"edge": {"object": wire, "sub": "Edge2"}})
        self.assertEqual(result["distance"], 3)
        self.assertEqual(obj.LinkedGeometry[0][1], ("Vertex2", "Vertex3"))

    def test_radial_dimension_radius_and_diameter(self):
        circle = self.call("draft.circle", {"radius": 5, "center": [2, 0, 0]})["name"]
        edge = {"object": circle, "sub": "Edge1"}
        result, obj = self.create("draft.radial_dimension", {"edge": edge})
        self.assertEqual((result["distance"], obj.Diameter), (5, False))
        result, obj = self.create("draft.radial_dimension", {"edge": edge, "mode": "diameter"})
        self.assertEqual((result["distance"], obj.Diameter), (10, True))

    def test_angular_dimension_reports_its_angle(self):
        result, obj = self.create("draft.angular_dimension", {"center": [1, 0, 0], "start_angle": 330,
                                                              "end_angle": 30, "radius": 10})  # fmt: skip
        self.assertEqual((result["draft_type"], result["angle"]), ("AngularDimension", 60))
        self.assertAlmostEqual((obj.Dimline - obj.Center).Length, 10)
        self.assertVectorAlmostEqual(obj.Center, (1, 0, 0))

    def test_dimension_in_a_placement_takes_its_normal(self):
        placement = {"position": [0, 0, 5], "axis": [1, 0, 0], "angle": 90}
        result, obj = self.create("draft.linear_dimension", {"start": [0, 0, 0], "end": [10, 0, 0],
                                                             "placement": placement})  # fmt: skip
        self.assertEqual(result["start"], [0, 0, 5])
        self.assertVectorAlmostEqual(obj.Normal, (0, -1, 0))

    def test_flip_dimension_reverses_the_normal_and_undo_restores_it(self):
        dim = self.call("draft.linear_dimension", {"start": [0, 0, 0], "end": [10, 0, 0]})["name"]
        result = self.call("draft.flip_dimension", {"dimension": dim})
        self.assertEqual((result["name"], result["normal"]), (dim, [0, 0, -1]))
        self.doc.undo()
        self.assertVectorAlmostEqual(self.doc.getObject(dim).Normal, (0, 0, 1))


class ShapeTest(DraftAnnotateTestCase):
    def test_fonts_list_the_bundled_fonts(self):
        result = self.call("draft.fonts")
        names = [f["name"] for f in result["fonts"]]
        self.assertIn("DejaVuSans.ttf", names)
        self.assertTrue(all(os.path.isfile(f["path"]) for f in result["fonts"]))

    def test_shape_string_is_a_valid_shape(self):
        result, obj = self.create("draft.shape_string", {"string": "Hi", "font": self.font(), "size": 10,
                                                         "position": [5, 0, 0]})  # fmt: skip
        self.assertEqual((result["draft_type"], result["shape"]["valid"]), ("ShapeString", True))
        self.assertGreater(len(obj.Shape.Faces), 0)
        self.assertGreaterEqual(obj.Shape.BoundBox.XMin, 5)

    def test_hatch_with_the_bundled_pattern_file(self):
        self.box()
        result, obj = self.create("draft.hatch", {"objects": [{"object": "Box", "sub": "Face6"}],
                                                  "pattern": "Diagonal4", "scale": 2})  # fmt: skip
        self.assertEqual((result["draft_type"], result["shape"]["valid"]), ("Hatch", True))
        self.assertTrue(obj.File.endswith("FCPAT.pat"))
        self.assertGreater(len(obj.Shape.Edges), 0)
        self.assertAlmostEqual(obj.Shape.BoundBox.ZMin, 10)

    def test_facebinder_of_faces(self):
        self.box()
        result, obj = self.create("draft.facebinder", {"objects": [{"object": "Box", "sub": "Face1"},
                                                                   {"object": "Box", "sub": "Face6"}]})  # fmt: skip
        self.assertEqual((result["draft_type"], len(obj.Shape.Faces)), ("Facebinder", 2))
        self.assertAlmostEqual(obj.Shape.Area, 200)


class RefusalTest(DraftAnnotateTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        self.box()
        line = self.call("draft.line", {"start": [0, 0, 0], "end": [10, 0, 0]})["name"]
        directory = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, directory)
        font = self.font()
        for tool, params, path in (
            ("draft.text", {"text": []}, "params.text"),
            ("draft.text", {"text": ["a"], "height": 0}, "params.height"),
            ("draft.label", {"position": [0, 0, 0], "label_type": "Length"}, "params.target"),
            ("draft.linear_dimension", {"start": [0, 0, 0]}, "params.end"),
            ("draft.linear_dimension", {"start": [0, 0, 0], "end": [0, 0, 0]}, "params.end"),
            ("draft.linear_dimension", {"start": [0, 0, 0], "end": [1, 0, 0], "edge": {"object": line,
             "sub": "Edge1"}}, "params.edge"),
            ("draft.radial_dimension", {"edge": {"object": line, "sub": "Edge1"}}, "params.edge.sub"),
            ("draft.angular_dimension", {"start_angle": 10, "end_angle": 10, "radius": 5}, "params.end_angle"),
            ("draft.angular_dimension", {"start_angle": 0, "end_angle": 10, "radius": 0}, "params.radius"),
            ("draft.flip_dimension", {"dimension": line}, "params.dimension"),
            ("draft.shape_string", {"string": "", "font": font}, "params.string"),
            ("draft.shape_string", {"string": "a", "font": "fonts/DejaVuSans.ttf"}, "params.font"),
            ("draft.shape_string", {"string": "a", "font": os.path.join(directory, "none.ttf")}, "params.font"),
            ("draft.shape_string", {"string": "a", "font": font[:-4] + ".txt"}, "params.font"),
            ("draft.shape_string", {"string": "a", "font": font, "size": 0}, "params.size"),
            ("draft.hatch", {"objects": ["Box"], "pattern": "NoSuchPattern"}, "params.pattern"),
            ("draft.hatch", {"objects": ["Box"], "pattern": "Diamond", "file": os.path.join(directory, "x.pat")},
             "params.file"),
            ("draft.hatch", {"objects": ["Box"], "pattern": "Diamond", "scale": 0}, "params.scale"),
            ("draft.facebinder", {"objects": []}, "params.objects"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, "invalid_params", path)
        self.refused("draft.facebinder", {"objects": [{"object": "Box", "sub": "Edge1"}]}, "bad_reference",
                     "params.objects[0].sub")  # fmt: skip
        self.refused("draft.label", {"position": [0, 0, 0], "target": {"object": "Box", "sub": "Face9"}},
                     "bad_reference", "params.target.sub")  # fmt: skip

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
