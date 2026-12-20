# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* building elements (wave 9 T4, S8): roof, stairs, railing, covering, space, equipment, component and
reference, their refusals and undo."""

import json
import os
import shutil
import tempfile

import FreeCAD as App
from freecad.maxfcagent import schema

from test_bim_spatial import BimTestCase

TOOLS = ("bim.roof", "bim.stairs", "bim.railing", "bim.covering", "bim.space", "bim.space_boundaries",
         "bim.equipment", "bim.component", "bim.reference")  # fmt: skip


class BuildingTestCase(BimTestCase):
    def rectangle(self, length=6000, width=4000):
        import Draft

        rect = Draft.make_rectangle(length, width)
        self.doc.recompute()
        return rect.Name

    def line(self, start=(0, 5000, 0), end=(4000, 5000, 0)):
        import Draft

        line = Draft.make_line(App.Vector(*start), App.Vector(*end))
        self.doc.recompute()
        return line.Name

    def room(self):
        """Walls on a closed 4000 x 3000 wire, 200 thick inward, and a floor box under them; the faces facing in."""
        import Arch
        import Draft

        points = [App.Vector(*p) for p in ((0, 0, 0), (4000, 0, 0), (4000, 3000, 0), (0, 3000, 0))]
        wire = Draft.make_wire(points, closed=True, face=False)
        wall = Arch.makeWall(wire, width=200, height=3000, align="Right")
        floor = self.box("Floor", 1000, (0, 0, -200))
        floor.Length, floor.Width, floor.Height = 4000, 3000, 200
        self.doc.recompute()
        inner = ["Face%d" % (i + 1) for i, f in enumerate(wall.Shape.Faces) if abs(f.normalAt(0, 0).z) < 1e-6
                 and 0 < f.CenterOfMass.x < 4000 and 0 < f.CenterOfMass.y < 3000
                 and (App.Vector(2000, 1500, f.CenterOfMass.z) - f.CenterOfMass).dot(f.normalAt(0, 0)) > 0]
        self.assertEqual(len(inner), 4)
        return wall.Name, inner


class RoofStairsTest(BuildingTestCase):
    def test_roof_on_a_closed_wire_with_values_per_edge(self):
        rect = self.rectangle()
        result = self.create("bim.roof", {"base": rect, "angles": [30, 45], "runs": [2000], "thickness": [100],
                                          "overhang": [300]})  # fmt: skip
        roof = self.obj(result)
        self.assertEqual((result["bim_type"], result["ifc_type"], result["edges"]), ("Roof", "Roof", 4))
        self.assertEqual(list(roof.Angles), [30, 45, 30, 30])
        self.assertEqual((list(roof.Runs), list(roof.Thickness), list(roof.Overhang)), ([2000] * 4, [100] * 4,
                                                                                        [300] * 4))  # fmt: skip
        self.assertTrue(roof.Shape.Solids and roof.Shape.isValid())
        self.assertLess(roof.Shape.BoundBox.XMin, -299)  # the overhang runs past the wire

    def test_stairs_without_base_and_on_a_line(self):
        result = self.create("bim.stairs", {"length": 4000, "width": 1000, "height": 3000, "steps": 14,
                                            "placement": {"position": [1000, 0, 0]}})  # fmt: skip
        stairs = self.obj(result)
        self.assertEqual((result["bim_type"], stairs.NumberOfSteps), ("Stairs", 14))
        box = stairs.Shape.BoundBox
        self.assertAlmostEqual(box.ZMax, 3000 - 3000 / 14, delta=1)  # the last riser reaches the upper floor
        self.assertAlmostEqual(box.XLength, 4000, delta=1)
        self.assertAlmostEqual(box.XMin, 1000, delta=1)
        self.assertEqual(len(result["railings"]), 2)  # Arch adds a railing per side
        line = self.line()
        result = self.create("bim.stairs", {"base": line, "width": 1000, "height": 3000, "steps": 12})
        stairs = self.obj(result)
        self.assertEqual((stairs.Base.Name, stairs.NumberOfSteps), (line, 12))
        self.assertAlmostEqual(stairs.Shape.BoundBox.ZMax, 3000 - 3000 / 12, delta=1)
        box = stairs.Shape.BoundBox  # it runs along the line, from x 0 to 4000 at y 5000
        self.assertEqual([round(v) for v in (box.XMin, box.XMax, box.YMax)], [0, 4000, 5000])

    def test_railing_sets_its_height_and_adds_missing_railings(self):
        name = self.call("bim.stairs", {"length": 4000, "width": 1000, "height": 3000, "steps": 14})["name"]
        stairs = self.doc.getObject(name)
        result = self.create("bim.railing", {"stairs": name, "height": 1100, "offset": 100})
        self.assertEqual((stairs.RailingHeightLeft.Value, stairs.RailingOffsetRight.Value), (1100, 100))
        self.assertEqual(len(result["railings"]), 2)
        old = [stairs.RailingLeft.Name, stairs.RailingRight.Name]
        self.doc.openTransaction("Remove railings")  # a user step of its own, before the call
        stairs.RailingLeft = stairs.RailingRight = None
        for pipe in old:
            self.doc.removeObject(pipe)
        self.doc.commitTransaction()
        self.doc.recompute()
        result = self.create("bim.railing", {"stairs": name})
        self.assertEqual(len(result["railings"]), 2)
        self.assertTrue(stairs.RailingLeft and stairs.RailingRight)
        self.assertTrue(all(r["shape"]["valid"] for r in result["railings"]))


class CoveringSpaceTest(BuildingTestCase):
    def test_covering_on_a_face_and_on_a_closed_profile(self):
        self.box("Slab", 3000)
        result = self.create("bim.covering", {"base": {"object": "Slab", "sub": "Face6"}, "thickness": 20})
        cover = self.obj(result)
        self.assertEqual((result["ifc_type"], cover.PredefinedType), ("Covering", "FLOORING"))
        self.assertAlmostEqual(cover.Shape.Volume, 3000 * 3000 * 20, delta=1)
        self.assertAlmostEqual(cover.Shape.BoundBox.ZMin, 3000, delta=1e-6)
        result = self.create("bim.covering", {"base": self.rectangle(2000, 1000), "predefined_type": "CLADDING"})
        cover = self.obj(result)
        self.assertEqual(cover.PredefinedType, "CLADDING")
        self.assertAlmostEqual(cover.NetArea.Value, 2e6, delta=1)

    def test_space_from_a_solid_and_from_boundary_faces(self):
        self.box("Room", 3000)
        result = self.create("bim.space", {"base": "Room"})
        self.assertEqual((result["bim_type"], result["ifc_type"], result["area"]), ("Space", "Space", 9e6))
        wall, inner = self.room()
        result = self.create("bim.space", {"boundaries": [{"object": wall, "sub": s} for s in inner]})
        space = self.obj(result)
        self.assertAlmostEqual(space.Shape.Volume, 3600 * 2600 * 3000, delta=1)
        self.assertAlmostEqual(result["area"], 3600 * 2600, delta=1)

    def test_space_boundaries_add_and_remove(self):
        wall, inner = self.room()
        name = self.call("bim.space", {"boundaries": [{"object": wall, "sub": s} for s in inner]})["name"]
        space = self.doc.getObject(name)
        result = self.create("bim.space_boundaries", {"space": name, "add": [{"object": "Floor", "sub": "Face6"}]})
        self.assertEqual(result["boundaries"], {wall: inner, "Floor": ["Face6"]})
        result = self.create("bim.space_boundaries", {"space": name, "remove": [wall]})
        self.assertEqual((result["boundaries"], [b[0].Name for b in space.Boundaries]), ({"Floor": ["Face6"]},
                                                                                         ["Floor"]))  # fmt: skip


class EquipmentComponentTest(BuildingTestCase):
    def test_equipment_from_a_shape_and_from_a_mesh_with_properties(self):
        import Mesh

        self.box()
        result = self.create("bim.equipment", {"base": "Box", "ifc_type": "Electric Appliance", "model": "WM-7",
                                               "power": 2200, "standard_code": "OmniClass 23-21"})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["ifc_type"], obj.Model, obj.EquipmentPower, obj.StandardCode),
                         ("Electric Appliance", "WM-7", 2200, "OmniClass 23-21"))  # fmt: skip
        self.assertAlmostEqual(obj.Shape.Volume, 1e9, delta=1)
        mesh = self.doc.addObject("Mesh::Feature", "Mesh")
        mesh.Mesh = Mesh.Mesh(Mesh.createBox(100, 100, 100))
        self.doc.recompute()
        result = self.create("bim.equipment", {"mesh": "Mesh"})
        self.assertEqual((self.obj(result).HiRes, result["shape"]["null"]), (mesh, True))  # Arch shows the mesh

    def test_component_converts_an_object_or_clones_a_component(self):
        self.box()
        result = self.create("bim.component", {"base": "Box", "ifc_type": "Furniture"})
        obj = self.obj(result)
        self.assertEqual((result["bim_type"], result["ifc_type"], obj.Base.Name), ("Component", "Furniture", "Box"))
        self.assertAlmostEqual(obj.Shape.Volume, 1e9, delta=1)
        wall = self.wall()
        result = self.create("bim.component", {"clone_of": wall.Name})
        self.assertEqual(self.obj(result).CloneOf, wall)
        self.assertAlmostEqual(self.obj(result).Shape.Volume, wall.Shape.Volume, delta=1)

    def test_reference_loads_a_part_of_a_saved_file(self):
        path = self.saved_part()
        result = self.create("bim.reference", {"file": path, "part": "Brick", "placement": {"position": [0, 0, 500]}})
        obj = self.obj(result)
        self.assertEqual((result["bim_type"], obj.File, obj.Part), ("Reference", path, "Brick"))
        self.assertAlmostEqual(obj.Shape.Volume, 500 * 200 * 100, delta=1)
        self.assertAlmostEqual(obj.Shape.BoundBox.ZMin, 500, delta=1e-6)
        self.assertEqual(self.create("bim.reference", {"file": path})["shape"]["null"], False)  # every part

    def saved_part(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        source = App.newDocument("BimRefSource")
        box = source.addObject("Part::Box", "Brick")
        box.Length, box.Width, box.Height = 500, 200, 100
        source.recompute()
        path = os.path.join(folder, "parts.FCStd")
        source.saveAs(path)
        App.closeDocument(source.Name)
        App.setActiveDocument(self.doc.Name)
        return path


class RefusalTest(BuildingTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        rect, line = self.rectangle(), self.line()
        self.box()
        stairs = self.call("bim.stairs", {"length": 3000, "width": 900, "height": 2800, "steps": 14})["name"]
        space = self.call("bim.space", {"base": "Box"})["name"]
        path = self.saved_part_path()
        size = {"width": 900, "height": 2800}
        for tool, params, code, path_ in (
            ("bim.roof", {"base": line}, "invalid_params", "params.base"),
            ("bim.roof", {"base": rect, "angles": [30] * 5}, "invalid_params", "params.angles"),
            ("bim.roof", {"base": rect, "angles": [95]}, "invalid_params", "params.angles"),
            ("bim.roof", {"base": rect, "thickness": [0]}, "invalid_params", "params.thickness"),
            ("bim.stairs", {"base": line, "length": 3000, **size}, "invalid_params", "params.length"),
            ("bim.stairs", {"length": 3000, "steps": 1, **size}, "invalid_params", "params.steps"),
            ("bim.stairs", {"steps": 14, **size}, "invalid_params", "params.length"),
            ("bim.stairs", {"length": 3000, **size}, "invalid_params", "params.steps"),
            ("bim.stairs", {"base": line, "width": 0, "height": 2800}, "invalid_params", "params.width"),
            ("bim.stairs", {"base": line, "width": 900}, "invalid_params", "params.height"),
            ("bim.railing", {"stairs": "Box"}, "invalid_params", "params.stairs"),
            ("bim.railing", {"stairs": stairs}, "invalid_params", "params.stairs"),
            ("bim.covering", {"base": line}, "invalid_params", "params.base"),
            ("bim.covering", {"base": {"object": "Box", "sub": "Edge1"}}, "bad_reference", "params.base.sub"),
            ("bim.covering", {"base": rect, "predefined_type": "CARPET"}, "invalid_params", "params.predefined_type"),
            ("bim.space", {}, "invalid_params", "params.base"),
            ("bim.space", {"base": "Box", "boundaries": [{"object": "Box", "sub": "Face1"}]}, "invalid_params",
             "params.boundaries"),
            ("bim.space", {"base": rect}, "invalid_params", "params.base"),
            ("bim.space_boundaries", {"space": "Box", "remove": ["Box"]}, "invalid_params", "params.space"),
            ("bim.space_boundaries", {"space": space}, "invalid_params", "params.add"),
            ("bim.space_boundaries", {"space": space, "remove": ["Box"]}, "invalid_params", "params.remove[0]"),
            ("bim.equipment", {}, "invalid_params", "params.base"),
            ("bim.equipment", {"mesh": "Box"}, "invalid_params", "params.mesh"),
            ("bim.equipment", {"base": "Box", "ifc_type": "Spaceship"}, "invalid_params", "params.ifc_type"),
            ("bim.component", {}, "invalid_params", "params.base"),
            ("bim.component", {"base": "Box", "clone_of": "Box"}, "invalid_params", "params.clone_of"),
            ("bim.reference", {"file": "parts.FCStd"}, "invalid_params", "params.file"),
            ("bim.reference", {"file": path[:-6] + ".step"}, "invalid_params", "params.file"),
            ("bim.reference", {"file": path + ".missing.FCStd"}, "invalid_params", "params.file"),
            ("bim.reference", {"file": path, "part": "Nope"}, "invalid_params", "params.part"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path_)

    def saved_part_path(self):
        return EquipmentComponentTest.saved_part(self)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
