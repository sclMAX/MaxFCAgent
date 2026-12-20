# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* structure (wave 9 T3, S6, S7): column, beam, slab, structure, profile, precast, structural system and
rebar; refusals with the document unchanged, undo."""

import json

import FreeCAD as App
from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("bim.column", "bim.beam", "bim.slab", "bim.structure", "bim.profile", "bim.precast",
         "bim.structural_system", "bim.rebar")  # fmt: skip
HEA200 = 5105  # mm², the HEA200 section of the bundled profiles.csv


class StructureTestCase(DocTestCase):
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

    def box(self, size=1000):
        box = self.doc.addObject("Part::Box", "Box")
        box.Length = box.Width = box.Height = size
        self.doc.recompute()
        return box.Name


class ElementTest(StructureTestCase):
    def test_column_by_size_at_its_placement(self):
        result = self.create("bim.column", {"length": 300, "width": 400, "height": 3000,
                                            "placement": {"position": [1000, 2000, 0]}})  # fmt: skip
        self.assertEqual((result["bim_type"], result["ifc_type"]), ("Structure", "Column"))
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 3.6e8, delta=1)
        self.assertEqual(self.bbox(result), [850, 1800, 0, 1150, 2200, 3000])

    def test_column_from_a_profile(self):
        result = self.create("bim.column", {"profile": "HEA200", "height": 3000})
        obj = self.obj(result)
        self.assertEqual((result["ifc_type"], obj.Profile, obj.Base.Label), ("Column", "HEA200", "HEA200_"))
        self.assertAlmostEqual(obj.Shape.Volume, HEA200 * 3000, delta=1)

    def test_beam_between_two_points_runs_along_them(self):
        result = self.create("bim.beam", {"start": [0, 0, 3000], "end": [5000, 0, 3000], "width": 200,
                                          "height": 400})  # fmt: skip
        self.assertEqual(result["ifc_type"], "Beam")
        self.assertEqual(self.bbox(result), [0, -100, 2800, 5000, 100, 3200])
        start, end = App.Vector(1000, 1000, 0), App.Vector(1000, 4000, 4000)
        slanted = self.obj(self.create("bim.beam", {"start": list(start), "end": list(end), "width": 200,
                                                    "height": 400}))  # fmt: skip
        self.assertAlmostEqual(slanted.Shape.Volume, 200 * 400 * 5000, delta=1)
        self.assertVectorAlmostEqual(slanted.Shape.CenterOfMass, (start + end) * 0.5, places=3)
        axis = slanted.Placement.Rotation.multVec(App.Vector(1, 0, 0))
        self.assertAlmostEqual(axis.getAngle(end - start), 0, places=6)

    def test_beam_from_a_profile(self):
        result = self.create("bim.beam", {"start": [0, 0, 3000], "end": [0, 5000, 3000], "profile": "HEA200"})
        obj = self.obj(result)
        self.assertEqual((result["ifc_type"], obj.Profile), ("Beam", "HEA200"))
        self.assertAlmostEqual(obj.Shape.Volume, HEA200 * 5000, delta=1)
        self.assertVectorAlmostEqual(obj.Shape.CenterOfMass, (0, 2500, 3000), places=3)

    def test_slab_from_a_rectangle_and_from_a_face(self):
        rect = self.draft("make_rectangle", 4000, 3000)
        result = self.create("bim.slab", {"base": rect, "thickness": 200})
        self.assertEqual((result["ifc_type"], result["base"]), ("Slab", rect))
        self.assertEqual(self.bbox(result), [0, 0, -200, 4000, 3000, 0])  # down from the profile, as BIM_Slab
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 2.4e9, delta=1)
        box = self.box()
        on_face = self.create("bim.slab", {"base": {"object": box, "sub": "Face6"}, "thickness": 150})
        self.assertEqual(self.bbox(on_face), [0, 0, 850, 1000, 1000, 1000])

    def test_structure_from_a_closed_profile_and_a_height(self):
        wire = self.draft("make_rectangle", 1000, 500)
        result = self.create("bim.structure", {"base": wire, "height": 2500})
        self.assertEqual(self.bbox(result), [0, 0, 0, 1000, 500, 2500])
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 1.25e9, delta=1)

    def test_structure_from_a_profile_along_a_path(self):
        line = self.draft("make_line", App.Vector(0, 0, 0), App.Vector(3000, 0, 0))
        result = self.create("bim.structure", {"profile": "HEA200", "path": line})
        self.assertAlmostEqual(self.obj(result).Shape.Volume, HEA200 * 3000, delta=1)
        self.assertEqual(self.bbox(result)[0::3], [0, 3000])

    def test_profile_presets_listed_and_created(self):
        before = self.snapshot()
        listed = self.call("bim.profile", {})
        self.assertIn("HEA", listed["categories"])
        hea = self.call("bim.profile", {"category": "HEA"})["presets"]
        self.assertIn({"name": "HEA200", "category": "HEA", "class": "H", "dimensions": [200, 190, 6.5, 10]}, hea)
        self.assertEqual(self.snapshot(), before)  # listing changes nothing
        result = self.create("bim.profile", {"preset": "HEA200", "placement": {"position": [0, 0, 500]}})
        self.assertEqual((result["bim_type"], result["label"]), ("Profile", "HEA200_"))
        self.assertAlmostEqual(self.obj(result).Shape.Area, HEA200, delta=1e-6)
        self.assertEqual(self.obj(result).Placement.Base.z, 500)

    def test_precast_elements(self):
        for params, ifc_type in (({"type": "Beam", "length": 4000, "width": 300, "height": 500}, "Beam"),
                                 ({"type": "Pillar", "length": 400, "width": 400, "height": 3000}, "Column"),
                                 ({"type": "Slab", "slab_type": "Hat", "length": 4000, "width": 1200, "height": 300},
                                  "Slab"),
                                 ({"type": "Stairs", "length": 3000, "width": 1200, "height": 200, "riser_number": 10,
                                   "riser": 170, "tread": 250}, "Stair")):  # fmt: skip
            with self.subTest(type=params["type"]):
                result = self.create("bim.precast", params)
                self.assertEqual((result["bim_type"], result["ifc_type"]), ("Precast", ifc_type))
        beam = self.obj(self.call("bim.precast", {"type": "Beam", "length": 4000, "width": 300, "height": 500}))
        self.assertAlmostEqual(beam.Shape.Volume, 6e8, delta=1)

    def test_structural_system_repeats_a_structure_on_crossing_axes(self):
        column = self.call("bim.column", {"length": 300, "width": 300, "height": 3000})["name"]
        x = self.call("bim.axis", {"count": 3, "spacing": 4000, "length": 7000})["name"]
        y = self.call("bim.axis", {"count": 2, "spacing": 5000, "length": 10000,
                                   "placement": {"position": [9000, 0, 0], "angle": 90}})["name"]  # fmt: skip
        result = self.create("bim.structural_system", {"structure": column, "axes": [x, y]})
        shape = self.obj(result).Shape
        self.assertEqual((result["bim_type"], len(shape.Solids)), ("StructuralSystem", 6))
        self.assertAlmostEqual(shape.Volume, 6 * 2.7e8, delta=1)


class RebarTest(StructureTestCase):
    def setUp(self):
        super().setUp()
        self.host = self.call("bim.column", {"length": 400, "width": 400, "height": 3000})["name"]

    def test_rebar_from_points_on_a_face_of_the_host(self):
        result = self.create("bim.rebar", {"host": self.host, "face": "Face6", "points": [[-150, -150, 3000],
                             [150, -150, 3000]], "diameter": 12, "amount": 5, "offset": 50})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["bars"], result["spacing"], result["host"]), (5, 725, self.host))
        self.assertEqual(len(obj.Shape.Solids), 5)
        self.assertEqual(obj.Base.AttachmentSupport[0][0].Name, self.host)
        self.assertEqual(self.bbox(result), [-150, -156, 44, 150, -144, 2956])

    def test_rebar_from_a_wire_by_spacing(self):
        wire = self.draft("make_wire", [App.Vector(-150, 150, 3000), App.Vector(150, 150, 3000)])
        result = self.create("bim.rebar", {"host": self.host, "path": wire, "diameter": 16, "spacing": 1000,
                                           "offset": 40})  # fmt: skip
        self.assertEqual((result["bars"], result["spacing"]), (3, 1460))  # (3000 - 2 * 40) / 2 <= 1000 apart
        self.assertEqual(len(self.obj(result).Shape.Solids), 3)


class RefusalTest(StructureTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        line = self.draft("make_line", App.Vector(0, 0, 0), App.Vector(3000, 0, 0))
        closed = self.draft("make_wire", [App.Vector(0, 0, 0), App.Vector(100, 0, 0), App.Vector(0, 100, 0)],
                            closed=True)  # fmt: skip
        box = self.box()
        column = self.call("bim.column", {"length": 400, "width": 400, "height": 3000})["name"]
        axis = self.call("bim.axis", {"count": 2, "spacing": 1000})["name"]
        on_top = [[-100, 0, 3000], [100, 0, 3000]]
        for tool, params, code, path in (
            ("bim.column", {"length": 0, "width": 300, "height": 3000}, "invalid_params", "params.length"),
            ("bim.column", {"width": 300, "height": 3000}, "invalid_params", "params.length"),
            ("bim.column", {"profile": "HEA200", "length": 300, "height": 3000}, "invalid_params", "params.profile"),
            ("bim.column", {"profile": "NOPE1", "height": 3000}, "invalid_params", "params.profile"),
            ("bim.beam", {"start": [0, 0, 0], "end": [0, 0, 0], "width": 200, "height": 400}, "invalid_params",
             "params.end"),
            ("bim.beam", {"start": [0, 0, 0], "end": [0, 0, 3000], "width": 200, "height": 400}, "invalid_params",
             "params.end"),
            ("bim.beam", {"start": [0, 0, 0], "end": [1000, 0, 0], "width": 0, "height": 400}, "invalid_params",
             "params.width"),
            ("bim.slab", {"base": line, "thickness": 200}, "invalid_params", "params.base"),
            ("bim.slab", {"base": box, "thickness": 200}, "invalid_params", "params.base"),
            ("bim.slab", {"base": {"object": box, "sub": "Edge1"}, "thickness": 200}, "bad_reference",
             "params.base.sub"),
            ("bim.slab", {"base": closed, "thickness": 0}, "invalid_params", "params.thickness"),
            ("bim.structure", {"base": line, "height": 3000}, "invalid_params", "params.base"),
            ("bim.structure", {"height": 3000}, "invalid_params", "params.base"),
            ("bim.structure", {"profile": "HEA200", "path": line, "height": 100}, "invalid_params", "params.height"),
            ("bim.structure", {"base": closed, "profile": "HEA200", "height": 100}, "invalid_params",
             "params.profile"),
            ("bim.profile", {"preset": "NOPE1"}, "invalid_params", "params.preset"),
            ("bim.profile", {"category": "NOPE"}, "invalid_params", "params.category"),
            ("bim.precast", {"type": "Beam", "length": 0, "width": 300, "height": 500}, "invalid_params",
             "params.length"),
            ("bim.precast", {"type": "Beam", "length": 1000, "width": 300, "height": 500, "chamfer": -1},
             "invalid_params", "params.chamfer"),
            ("bim.structural_system", {"structure": box, "axes": [axis]}, "invalid_params", "params.structure"),
            ("bim.structural_system", {"structure": column, "axes": [box]}, "invalid_params", "params.axes[0]"),
            ("bim.rebar", {"host": box, "face": "Face6", "points": on_top, "diameter": 12, "amount": 2},
             "invalid_params", "params.host"),
            ("bim.rebar", {"host": column, "path": closed, "diameter": 12, "amount": 2}, "invalid_params",
             "params.path"),
            ("bim.rebar", {"host": column, "face": "Face6", "points": on_top, "diameter": 0, "amount": 2},
             "invalid_params", "params.diameter"),
            ("bim.rebar", {"host": column, "face": "Face6", "points": on_top, "diameter": 12}, "invalid_params",
             "params.amount"),
            ("bim.rebar", {"host": column, "face": "Face6", "points": on_top, "diameter": 12, "amount": 2,
                           "spacing": 100}, "invalid_params", "params.spacing"),
            ("bim.rebar", {"host": column, "face": "Face6", "points": [[0, 0, 0], [100, 0, 0]], "diameter": 12,
                           "amount": 2}, "invalid_params", "params.points[0]"),
            ("bim.rebar", {"host": column, "face": "Face6", "diameter": 12, "amount": 2}, "invalid_params",
             "params.points"),
            ("bim.rebar", {"host": column, "diameter": 12, "amount": 2}, "invalid_params", "params.path"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
