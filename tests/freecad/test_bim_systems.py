# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* systems (wave 9 T5, S9): pipe, pipe connector, panel, panel cut, panel sheet, nesting, frame, truss and
fence; refusals with the document unchanged, undo."""

import json
import math

import FreeCAD as App
from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("bim.pipe", "bim.pipe_connector", "bim.panel", "bim.panel_cut", "bim.panel_sheet", "bim.nest", "bim.frame",
         "bim.truss", "bim.fence")  # fmt: skip
HEA100 = 2000  # mm², the HEA100 section of the bundled profiles.csv


class SystemsTestCase(DocTestCase):
    def create(self, tool, params):
        """Call a mutating tool; check its report and that one undo restores the document."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.assertTrue(result["shape"]["valid"], result)
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found, self.snapshot()), (code, path, before), err.message)

    def obj(self, result):
        return self.doc.getObject(result["name"])

    def bbox(self, result):
        box = self.obj(result).Shape.BoundBox
        return [round(v, 3) for v in (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)]

    def draft(self, make, *args, **kwargs):
        import Draft

        obj = getattr(Draft, make)(*args, **kwargs)  # in the active document
        self.doc.recompute()
        return obj.Name

    def line(self, a, b):
        return self.draft("make_line", App.Vector(*a), App.Vector(*b))

    def box(self, length, width, height):
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = length, width, height
        self.doc.recompute()
        return box.Name

    def cut(self, length, width):
        panel = self.call("bim.panel", {"base": self.draft("make_rectangle", length, width), "thickness": 20})
        return self.call("bim.panel_cut", {"panel": panel["name"]})["name"]


class PipeTest(SystemsTestCase):
    def test_pipe_along_a_line(self):
        result = self.create("bim.pipe", {"base": self.line((0, 0, 0), (2000, 0, 0)), "diameter": 100})
        self.assertEqual((result["bim_type"], result["ifc_type"], result["length"]), ("Pipe", "Pipe Segment", 2000))
        self.assertAlmostEqual(self.obj(result).Shape.Volume, math.pi * 50**2 * 2000, delta=1)
        self.assertEqual(self.bbox(result), [0, -50, -50, 2000, 50, 50])

    def test_pipe_by_length_with_a_wall_thickness(self):
        result = self.create("bim.pipe", {"length": 1500, "diameter": 200, "wall_thickness": 10,
                                          "placement": {"position": [1000, 0, 0]}})  # fmt: skip
        self.assertEqual(result["length"], 1500)
        self.assertAlmostEqual(self.obj(result).Shape.Volume, math.pi * (100**2 - 90**2) * 1500, delta=1)
        self.assertEqual(self.bbox(result), [900, -100, 0, 1100, 100, 1500])  # up z from its placement

    def test_pipe_from_a_closed_profile(self):
        profile = self.draft("make_rectangle", 100, 50)
        result = self.create("bim.pipe", {"length": 1000, "profile": profile})
        self.assertEqual(self.obj(result).Profile.Name, profile)
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 100 * 50 * 1000, delta=1)

    def test_corner_connector_joins_two_pipes(self):
        a = self.call("bim.pipe", {"base": self.line((0, 0, 0), (2000, 0, 0)), "diameter": 100})["name"]
        b = self.call("bim.pipe", {"base": self.line((2000, 0, 0), (2000, 1500, 0)), "diameter": 100})["name"]
        result = self.create("bim.pipe_connector", {"pipes": [a, b]})
        self.assertEqual((result["ifc_type"], result["connector_type"], result["radius"]), ("Pipe Fitting", "Corner",
                                                                                            100))  # fmt: skip
        self.assertAlmostEqual(self.doc.getObject(a).Shape.BoundBox.XMax, 1900, places=6)  # each pipe shortened by the radius
        self.assertAlmostEqual(self.doc.getObject(b).Shape.BoundBox.YMin, 100, places=6)
        box = self.obj(result).Shape.BoundBox
        self.assertEqual((round(box.XMin), round(box.YMax)), (1900, 100))  # it fills the gap

    def test_tee_connector_joins_three_pipes(self):
        pipes = [self.call("bim.pipe", {"base": self.line(a, b), "diameter": 80})["name"]
                 for a, b in (((0, 0, 0), (1000, 0, 0)), ((1000, 0, 0), (2000, 0, 0)), ((1000, 0, 0), (1000, 800, 0)))]
        result = self.create("bim.pipe_connector", {"pipes": pipes, "radius": 60})
        self.assertEqual((result["connector_type"], result["radius"]), ("Tee", 60))
        self.assertAlmostEqual(self.doc.getObject(pipes[2]).Shape.BoundBox.YMin, 60, places=6)


class PanelTest(SystemsTestCase):
    def test_panel_by_size_and_from_a_closed_profile(self):
        result = self.create("bim.panel", {"length": 1000, "width": 500, "thickness": 20,
                                           "placement": {"position": [0, 0, 100]}})  # fmt: skip
        self.assertEqual((result["bim_type"], result["ifc_type"]), ("Panel", "Plate"))
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 1e7, delta=1)
        self.assertEqual(self.bbox(result), [-500, -250, 100, 500, 250, 120])
        on_profile = self.create("bim.panel", {"base": self.draft("make_rectangle", 1200, 800), "thickness": 30})
        self.assertAlmostEqual(self.obj(on_profile).Shape.Volume, 2.88e7, delta=1)
        self.assertEqual(self.bbox(on_profile), [0, 0, 0, 1200, 800, 30])

    def test_panel_cut_is_its_flat_outline(self):
        panel = self.call("bim.panel", {"base": self.draft("make_rectangle", 1200, 800), "thickness": 30})
        result = self.create("bim.panel_cut", {"panel": panel["name"]})
        shape = self.obj(result).Shape
        self.assertEqual((result["bim_type"], len(shape.Faces), shape.Volume), ("PanelCut", 1, 0))
        self.assertAlmostEqual(shape.Area, 960000, delta=1e-6)
        self.assertEqual(self.bbox(result), [-600, -400, 0, 600, 400, 0])  # centred on the origin, as Arch makes it
        outline = self.obj(self.create("bim.panel_cut", {"panel": panel["name"], "make_face": False})).Shape
        self.assertEqual((len(outline.Faces), len(outline.Wires)), (0, 1))

    def test_panel_sheet_holds_its_cuts(self):
        cuts = [self.cut(1200, 800), self.cut(600, 400)]
        result = self.create("bim.panel_sheet", {"cuts": cuts, "width": 2000, "height": 1500})
        sheet = self.obj(result)
        self.assertEqual(([o.Name for o in sheet.Group], result["fill_ratio"]), (cuts, 40))
        self.assertEqual(len(sheet.Shape.Faces), 1)  # filled, so bim.nest takes it as a container
        self.assertEqual(self.bbox(result), [-1000, -750, 0, 1000, 750, 0])

    def test_nest_places_the_cuts_inside_the_sheet(self):
        cuts = [self.cut(1200, 800), self.cut(600, 400), self.cut(900, 300)]
        sheet = self.call("bim.panel_sheet", {"cuts": cuts, "width": 2000, "height": 1500})["name"]
        before = [self.doc.getObject(c).Placement for c in cuts]
        result = self.call("bim.nest", {"container": sheet, "objects": cuts})
        self.assertEqual((result["sheets"], sorted(result["placed"])), (1, sorted(cuts)))
        faces = [self.doc.getObject(c).Shape.Faces[0] for c in cuts]
        border = self.doc.getObject(sheet).Shape.Faces[0]
        for face in faces:
            self.assertAlmostEqual(face.common(border).Area, face.Area, delta=1e-6)
        for i, face in enumerate(faces):
            for other in faces[i + 1:]:
                self.assertAlmostEqual(face.common(other).Area, 0, delta=1e-6)
        self.doc.undo()
        self.assertEqual([self.doc.getObject(c).Placement for c in cuts], before)


class FrameTest(SystemsTestCase):
    def test_frame_sweeps_a_profile_along_each_edge(self):
        wire = self.draft("make_wire", [App.Vector(0, 0, 0), App.Vector(3000, 0, 0), App.Vector(3000, 2000, 0)])
        result = self.create("bim.frame", {"base": wire, "profile": "HEA100"})
        frame = self.obj(result)
        self.assertEqual((result["bim_type"], len(frame.Shape.Solids)), ("Frame", 2))
        self.assertAlmostEqual(frame.Shape.Volume, HEA100 * 5000, delta=1)
        self.assertEqual(self.bbox(result), [0, -50, -48, 3050, 2000, 48])
        profile = self.draft("make_rectangle", 50, 50)
        on_object = self.create("bim.frame", {"base": wire, "profile": profile})
        self.assertEqual(self.obj(on_object).Profile.Name, profile)
        self.assertAlmostEqual(self.obj(on_object).Shape.Volume, 2500 * 5000, delta=1)

    def test_truss_on_a_line(self):
        result = self.create("bim.truss", {"base": self.line((0, 0, 0), (5000, 0, 0)), "height_start": 500,
                                           "height_end": 1000, "strut_width": 60, "strut_height": 80,
                                           "rod_size": 20, "rod_sections": 4})  # fmt: skip
        truss = self.obj(result)
        self.assertEqual((result["bim_type"], truss.HeightEnd.Value, truss.RodSections), ("Truss", 1000, 4))
        self.assertEqual(self.bbox(result)[2::3], [0, 1000])
        self.assertGreater(len(truss.Shape.Solids), 2)

    def test_fence_of_sections_and_posts_along_a_path(self):
        section, post = self.box(1000, 20, 800), self.box(100, 100, 1000)
        result = self.create("bim.fence", {"section": section, "post": post,
                                           "path": self.line((0, 0, 0), (3300, 0, 0))})  # fmt: skip
        self.assertEqual((result["bim_type"], result["sections"], result["posts"]), ("Fence", 3, 4))
        self.assertEqual(len(self.obj(result).Shape.Solids), 7)
        self.assertEqual(self.bbox(result), [0, -50, 0, 3400, 50, 1000])


class RefusalTest(SystemsTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        line = self.line((0, 0, 0), (1000, 0, 0))
        apart = self.line((0, 5000, 0), (1000, 5000, 0))
        rect = self.draft("make_rectangle", 1000, 500)
        wire = self.draft("make_wire", [App.Vector(0, 0, 0), App.Vector(1000, 0, 0), App.Vector(2000, 500, 0)])
        box = self.box(100, 100, 100)
        pipe = self.call("bim.pipe", {"base": line, "diameter": 50})["name"]
        other = self.call("bim.pipe", {"base": apart, "diameter": 50})["name"]
        sized = self.call("bim.panel", {"length": 600, "width": 400, "thickness": 20})["name"]
        uncut = self.call("bim.panel_cut", {"panel": sized})["name"]  # by size: an outline without a face
        cut = self.cut(1200, 800)
        small = self.call("bim.panel_sheet", {"cuts": [], "width": 500, "height": 500})["name"]
        for tool, params, code, path in (
            ("bim.pipe", {"diameter": 50}, "invalid_params", "params.base"),
            ("bim.pipe", {"base": line, "length": 100, "diameter": 50}, "invalid_params", "params.base"),
            ("bim.pipe", {"base": rect, "diameter": 50}, "invalid_params", "params.base"),
            ("bim.pipe", {"length": 100}, "invalid_params", "params.diameter"),
            ("bim.pipe", {"length": 100, "diameter": 0}, "invalid_params", "params.diameter"),
            ("bim.pipe", {"length": 100, "diameter": 50, "wall_thickness": 25}, "invalid_params",
             "params.wall_thickness"),
            ("bim.pipe", {"length": 100, "profile": line}, "invalid_params", "params.profile"),
            ("bim.pipe", {"base": line, "diameter": 50, "placement": {"position": [0, 0, 1]}}, "invalid_params",
             "params.placement"),
            ("bim.pipe_connector", {"pipes": [pipe]}, "invalid_params", "params.pipes"),
            ("bim.pipe_connector", {"pipes": [pipe, box]}, "invalid_params", "params.pipes[1]"),
            ("bim.pipe_connector", {"pipes": [pipe, other]}, "execution_error", None),
            ("bim.panel", {"length": 600, "thickness": 20}, "invalid_params", "params.width"),
            ("bim.panel", {"base": rect, "length": 600, "width": 400, "thickness": 20}, "invalid_params",
             "params.base"),
            ("bim.panel", {"base": line, "thickness": 20}, "invalid_params", "params.base"),
            ("bim.panel", {"base": rect, "thickness": 0}, "invalid_params", "params.thickness"),
            ("bim.panel_cut", {"panel": box}, "invalid_params", "params.panel"),
            ("bim.panel_sheet", {"cuts": [box], "width": 1000, "height": 1000}, "invalid_params", "params.cuts[0]"),
            ("bim.panel_sheet", {"cuts": [], "width": 0, "height": 1000}, "invalid_params", "params.width"),
            ("bim.nest", {"container": line, "objects": [cut]}, "invalid_params", "params.container"),
            ("bim.nest", {"container": small, "objects": [uncut]}, "invalid_params", "params.objects[0]"),
            ("bim.nest", {"container": small, "objects": []}, "invalid_params", "params.objects"),
            ("bim.nest", {"container": small, "objects": [cut]}, "execution_error", None),
            ("bim.frame", {"base": box, "profile": "HEA100"}, "invalid_params", "params.base"),
            ("bim.frame", {"base": wire, "profile": "NOPE1"}, "bad_reference", "params.profile"),
            ("bim.frame", {"base": wire, "profile": line}, "invalid_params", "params.profile"),
            ("bim.truss", {"base": wire}, "invalid_params", "params.base"),
            ("bim.truss", {"base": line, "height_start": 0}, "invalid_params", "params.height_start"),
            ("bim.truss", {"base": line, "rod_sections": 0}, "invalid_params", "params.rod_sections"),
            ("bim.fence", {"section": rect, "post": box, "path": line}, "invalid_params", "params.section"),
            ("bim.fence", {"section": box, "post": box, "path": box}, "invalid_params", "params.path"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
