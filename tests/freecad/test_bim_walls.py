# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* walls, windows and doors (wave 9 T2, S4, S5): each tool, refusals, undo."""

import json

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from test_bim_spatial import BimTestCase

TOOLS = ("bim.wall", "bim.join_walls", "bim.curtain_wall", "bim.cut_plane", "bim.debase", "bim.window", "bim.door",
         "bim.window_presets")  # fmt: skip
V = App.Vector
UPRIGHT = App.Rotation(V(1, 0, 0), 90)  # a window sketch standing in the XZ plane


class WallsTestCase(BimTestCase):
    def line(self, *points):
        import Draft

        line = Draft.make_wire([V(*p) for p in points])  # in the active document
        self.doc.recompute()
        return line.Name

    def volume(self, name):
        self.doc.recompute()
        return self.doc.getObject(name).Shape.Volume

    def sketch(self, width, height, position):
        sketch = self.doc.addObject("Sketcher::SketchObject", "WindowSketch")
        corners = [V(0, 0, 0), V(width, 0, 0), V(width, height, 0), V(0, height, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        sketch.Placement = App.Placement(V(*position), UPRIGHT)
        self.doc.recompute()
        return sketch.Name


class WallTest(WallsTestCase):
    def test_wall_on_a_line(self):
        result = self.create("bim.wall", {"base": self.line((0, 0, 0), (4000, 0, 0)), "width": 200, "height": 3000})
        self.assertEqual((result["bim_type"], result["ifc_type"], result["shape"]["valid"]), ("Wall", "Wall", True))
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 2.4e9, delta=1)

    def test_wall_on_a_wire_follows_the_alignment(self):
        wire = self.line((0, 0, 0), (4000, 0, 0), (4000, 3000, 0))
        for align, volume in (("Center", 4.2e9), ("Left", 4.32e9), ("Right", 4.08e9)):
            with self.subTest(align=align):
                result = self.create("bim.wall", {"base": wire, "width": 200, "height": 3000, "align": align})
                self.assertAlmostEqual(self.obj(result).Shape.Volume, volume, delta=1)

    def test_wall_on_a_sketch(self):
        sketch = self.doc.addObject("Sketcher::SketchObject", "Trace")
        sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(3000, 0, 0)))
        self.doc.recompute()
        result = self.create("bim.wall", {"base": "Trace", "width": 300, "height": 2500})
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 3000 * 300 * 2500, delta=1)

    def test_wall_without_base_in_a_level_keeps_global_coordinates(self):
        level = self.call("bim.level", {"elevation": 3000})["name"]
        result = self.create("bim.wall", {"length": 4000, "width": 200, "height": 2800, "align": "Left",
                                          "offset": 100, "level": level, "placement": {"position": [2000, 0, 3000]}})
        box = self.obj(result).Shape.BoundBox
        self.assertVectorAlmostEqual((box.XMin, box.XMax, box.ZMin, box.ZMax), (0, 4000, 3000, 5800))
        self.assertAlmostEqual(box.YLength, 200)
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 4000 * 200 * 2800, delta=1)
        self.assertIn(self.obj(result), self.doc.getObject(level).Group)

    def test_join_walls_keeps_the_first_and_removes_the_others(self):
        first = self.call("bim.wall", {"base": self.line((0, 0, 0), (4000, 0, 0)), "width": 200, "height": 3000})
        second = self.call("bim.wall", {"base": self.line((4000, 0, 0), (4000, 3000, 0)), "width": 200,
                                        "height": 3000})  # fmt: skip
        result = self.create("bim.join_walls", {"walls": [first["name"], second["name"]]})
        self.assertEqual((result["name"], result["removed"]), (first["name"], [second["name"]]))
        self.assertIsNone(self.doc.getObject(second["name"]))
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 4.2e9, delta=1)

    def test_curtain_wall_on_a_line(self):
        result = self.create("bim.curtain_wall", {"base": self.line((0, 0, 0), (4000, 0, 0)), "height": 2500,
                                                  "vertical_sections": 2})  # fmt: skip
        shape = self.obj(result).Shape
        self.assertEqual((result["bim_type"], result["shape"]["valid"]), ("CurtainWall", True))
        self.assertAlmostEqual(shape.BoundBox.ZLength, 2500 + 50)  # 50 mm mullions centred on the top and bottom
        self.assertGreater(len(shape.Solids), 1)

    def test_cut_plane_removes_one_side_of_a_wall(self):
        cutter = self.doc.addObject("Part::Plane", "Cutter")
        cutter.Length = cutter.Width = 10
        cutter.Placement.Base = V(0, 0, 1000)  # normal +z
        for remove, volume in (("behind", 4000 * 200 * 2000), ("front", 4000 * 200 * 1000)):
            with self.subTest(remove=remove):
                wall = self.wall()
                result = self.create("bim.cut_plane", {"object": wall.Name, "plane": {"object": "Cutter",
                                                       "sub": "Face1"}, "remove": remove})  # fmt: skip
                self.assertAlmostEqual(wall.Shape.Volume, volume, delta=1)
                self.assertAlmostEqual(result["removed_volume"], 2.4e9 - volume, delta=1)
                self.assertEqual([o.Name for o in wall.Subtractions], [result["cut_volume"]])

    def test_debase_keeps_the_shape(self):
        wall = self.call("bim.wall", {"base": self.line((0, 8000, 0), (3000, 8000, 0)), "width": 200,
                                      "height": 3000})  # fmt: skip
        corners = lambda b: (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)  # noqa: E731
        box = corners(self.obj(wall).Shape.BoundBox)
        result = self.create("bim.debase", {"wall": wall["name"]})
        obj = self.obj(result)
        self.assertIsNone(obj.Base)
        self.assertAlmostEqual(obj.Shape.Volume, 1.8e9, delta=1)
        self.assertVectorAlmostEqual(corners(obj.Shape.BoundBox), box)


class WindowTest(WallsTestCase):
    def test_window_preset_in_a_wall_cuts_it(self):
        wall = self.wall().Name  # 4000 long, centred on the origin, 200 wide
        before = self.volume(wall)
        result = self.create("bim.window", {"preset": "Open 1-pane", "width": 1000, "height": 1200, "hosts": [wall],
                                            "placement": {"position": [-500, 0, 900]}})  # fmt: skip
        self.assertEqual((result["ifc_type"], result["shape"]["valid"]), ("Window", True))
        self.assertAlmostEqual(before - self.volume(wall), 1000 * 1200 * 200, delta=1)
        self.assertEqual(result["hosts"][0]["name"], wall)
        self.assertAlmostEqual(result["hosts"][0]["removed_volume"], 1000 * 1200 * 200, delta=1)
        self.assertEqual(self.obj(result).Hosts, [self.doc.getObject(wall)])

    def test_door_preset_with_the_dialog_sizes(self):
        wall = self.wall().Name
        before = self.volume(wall)
        result = self.create("bim.door", {"preset": "Simple door", "hosts": [wall], "name": "Entry",
                                          "placement": {"position": [500, 0, 0]}})  # fmt: skip
        self.assertEqual((result["ifc_type"], result["label"]), ("Door", "Entry"))
        self.assertAlmostEqual(before - self.volume(wall), 1000 * 2100 * 200, delta=1)  # 1000 x 2100 default

    def test_window_from_a_sketch_with_parts(self):
        wall = self.wall().Name
        before = self.volume(wall)
        sketch = self.sketch(800, 1000, (0, 0, 500))
        result = self.create("bim.window", {"base": sketch, "hosts": [wall], "parts": [
            {"name": "Frame", "type": "Frame", "wires": "Wire0", "thickness": 60}]})  # fmt: skip
        self.assertAlmostEqual(self.obj(result).Shape.Volume, 800 * 1000 * 60, delta=1)
        self.assertAlmostEqual(before - self.volume(wall), 800 * 1000 * 200, delta=1)
        door = self.create("bim.door", {"base": self.sketch(900, 2000, (-1500, 0, 0)), "hosts": [wall]})
        self.assertEqual(door["ifc_type"], "Door")

    def test_opening_only_cuts_its_host(self):
        wall = self.wall().Name
        before = self.volume(wall)
        result = self.create("bim.window", {"preset": "Opening only", "hosts": [wall],
                                            "placement": {"position": [0, 0, 1000]}})  # fmt: skip
        self.assertEqual((result["ifc_type"], result["shape"]["null"]), ("Opening Element", True))
        self.assertAlmostEqual(before - self.volume(wall), 1000 * 1000 * 200, delta=1)

    def test_presets_list_their_tool_and_parameters(self):
        result = self.call("bim.window_presets", {})
        presets = {p["name"]: p for p in result["presets"]}
        self.assertEqual(len(presets), 11)
        self.assertEqual((presets["Fixed"]["tool"], presets["Simple door"]["tool"]), ("bim.window", "bim.door"))
        self.assertEqual(presets["Opening only"]["ifc_type"], "Opening Element")
        sizes = result["parameters"]
        self.assertEqual((sizes["h1"]["default"], sizes["w1"]["default"], sizes["o2"]["default"]), (50, 100, 50))
        self.assertEqual((sizes["height"]["default"], sizes["height"]["door_default"]), (1000, 2100))


class RefusalTest(WallsTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        wall = self.wall().Name
        line = self.line((0, 5000, 0), (4000, 5000, 0))
        lined = self.call("bim.wall", {"base": line, "width": 200, "height": 3000})["name"]
        thick = self.call("bim.wall", {"base": self.line((0, 7000, 0), (4000, 7000, 0)), "width": 300,
                                       "height": 3000})["name"]  # fmt: skip
        self.box(position=(0, 20000, 0))
        cutter = self.doc.addObject("Part::Plane", "Cutter")
        cutter.Placement.Base = V(0, 0, 5000)  # above the wall
        self.doc.recompute()
        preset = {"preset": "Fixed", "hosts": [wall]}
        for tool, params, code, path in (
            ("bim.wall", {}, "invalid_params", "params.length"),
            ("bim.wall", {"length": 0}, "invalid_params", "params.length"),
            ("bim.wall", {"base": line, "length": 1000}, "invalid_params", "params.length"),
            ("bim.wall", {"base": line, "placement": {"position": [1, 0, 0]}}, "invalid_params", "params.placement"),
            ("bim.wall", {"length": 1000, "width": -1}, "invalid_params", "params.width"),
            ("bim.wall", {"base": "Nope"}, "bad_reference", "params.base"),
            ("bim.join_walls", {"walls": [lined]}, "invalid_params", "params.walls"),
            ("bim.join_walls", {"walls": [lined, wall]}, "invalid_params", "params.walls[1]"),
            ("bim.join_walls", {"walls": [lined, "Box"]}, "invalid_params", "params.walls[1]"),
            ("bim.join_walls", {"walls": [lined, thick]}, "invalid_params", "params.walls"),
            ("bim.curtain_wall", {"base": line, "vertical_sections": 0}, "invalid_params", "params.vertical_sections"),
            ("bim.cut_plane", {"object": "Box", "plane": {"object": "Cutter", "sub": "Face1"}}, "invalid_params",
             "params.object"),
            ("bim.cut_plane", {"object": wall, "plane": {"object": "Cutter", "sub": "Face1"}}, "invalid_params",
             "params.plane"),
            ("bim.cut_plane", {"object": wall, "plane": {"object": "Box", "sub": "Edge1"}}, "bad_reference",
             "params.plane.sub"),
            ("bim.debase", {"wall": wall}, "invalid_params", "params.wall"),
            ("bim.window", {"hosts": [wall]}, "invalid_params", "params.preset"),
            ("bim.window", {"base": "Cutter", "preset": "Fixed"}, "invalid_params", "params.base"),
            ("bim.window", dict(preset, width=0), "invalid_params", "params.width"),
            ("bim.window", dict(preset, h1=0), "invalid_params", "params.h1"),
            ("bim.window", dict(preset, w2=0), "invalid_params", "params.w2"),
            ("bim.window", {"base": line}, "invalid_params", "params.base"),
            ("bim.window", {"base": "Cutter", "width": 900}, "invalid_params", "params.width"),
            ("bim.window", {"preset": "Fixed", "hosts": ["Box"]}, "invalid_params", "params.hosts[0]"),
            ("bim.window", {"preset": "Fixed", "hosts": [wall], "placement": {"position": [9000, 0, 0]}},
             "invalid_params", "params.hosts[0]"),
            ("bim.window", {"preset": "Opening only"}, "invalid_params", "params.hosts"),
            ("bim.door", {"preset": "Fixed"}, "invalid_params", "params.preset"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
