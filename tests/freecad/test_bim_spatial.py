# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* spatial structure, components, axes and grid (wave 9 T1, S2, S3): each tool, refusals, undo."""

import json

from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("bim.project", "bim.site", "bim.building", "bim.level", "bim.building_part", "bim.project_setup",
         "bim.add", "bim.remove", "bim.axis", "bim.axis_system", "bim.grid")  # fmt: skip


class BimTestCase(DocTestCase):
    def create(self, tool, params):
        """Call a mutating tool; check its report and that one undo restores the document."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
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

    def box(self, name="Box", size=1000, position=(0, 0, 0)):
        box = self.doc.addObject("Part::Box", name)
        box.Length = box.Width = box.Height = size
        box.Placement.Base = type(box.Placement.Base)(*position)
        self.doc.recompute()
        return box

    def wall(self):
        import Arch

        wall = Arch.makeWall(None, length=4000, width=200, height=3000)  # in the active document
        self.doc.recompute()
        self.assertAlmostEqual(wall.Shape.BoundBox.YLength, 200)
        return wall


class SpatialTest(BimTestCase):
    def test_project_site_building_and_level_with_their_ifc_types(self):
        project = self.create("bim.project", {"name": "Tower"})
        self.assertEqual((project["label"], project["ifc_type"], project["bim_type"]), ("Tower", "Project", "Project"))
        site = self.create("bim.site", {"parent": "Tower"})
        self.assertEqual((site["ifc_type"], site["shape"]["null"]), ("Site", True))  # no terrain: empty, not failed
        building = self.create("bim.building", {"name": "B1", "parent": site["name"]})
        self.assertEqual(building["ifc_type"], "Building")
        level = self.create("bim.level", {"name": "L1", "elevation": 3000, "height": 2800, "parent": "B1"})
        obj = self.obj(level)
        self.assertEqual((level["ifc_type"], obj.Height.Value, obj.Placement.Base.z), ("Building Storey", 2800, 3000))
        self.assertEqual(level["placement"]["position"], [0, 0, 3000])
        self.assertEqual([o.Name for o in self.obj(project).Group], [site["name"]])
        self.assertEqual([o.Name for o in self.obj(site).Group], [building["name"]])
        self.assertEqual([o.Name for o in self.obj(building).Group], [level["name"]])

    def test_building_part_with_any_ifc_type_and_placement(self):
        result = self.create("bim.building_part", {"ifc_type": "Element Assembly",
                                                   "placement": {"position": [1, 2, 3]}})  # fmt: skip
        self.assertEqual((result["ifc_type"], result["bim_type"]), ("Element Assembly", "BuildingPart"))
        self.assertVectorAlmostEqual(self.obj(result).Placement.Base, (1, 2, 3))
        self.assertEqual(self.create("bim.building_part", {})["ifc_type"], "Building Element Part")

    def test_parenting_keeps_global_coordinates(self):
        level = self.call("bim.level", {"elevation": 3000})["name"]
        box = self.box()
        self.create("bim.add", {"objects": ["Box"], "host": level})
        self.assertEqual(box.Placement.Base.z, 0)  # N5: no shift by the level's elevation
        self.assertIn(box, self.doc.getObject(level).Group)

    def test_project_setup_builds_the_hierarchy(self):
        result = self.create("bim.project_setup", {"project": "P", "site": "S", "building": "B", "levels": 3,
                                                   "level_height": 3000, "axes": {"count_x": 4, "spacing_x": 5000,
                                                   "count_y": 3, "spacing_y": 4000}})  # fmt: skip
        project, site, building = (self.obj(result[k]) for k in ("project", "site", "building"))
        self.assertEqual((project.Label, site.Label, building.Label), ("P", "S", "B"))
        self.assertEqual(project.Group, [site])
        self.assertEqual(site.Group, [building])
        levels = [self.obj(level) for level in result["levels"]]
        self.assertEqual([lv.IfcType for lv in levels], ["Building Storey"] * 3)
        self.assertEqual([lv.Placement.Base.z for lv in levels], [0, 3000, 6000])
        self.assertEqual([lv.Height.Value for lv in levels], [3000] * 3)
        system = self.obj(result["axes"])
        self.assertEqual(result["axes"]["bim_type"], "AxisSystem")
        self.assertEqual(building.Group, levels + [system])
        self.assertEqual(len(system.Proxy.getPoints(system)), 12)
        plain = self.call("bim.project_setup", {"levels": 1, "level_height": 2500})
        self.assertNotIn("axes", plain)
        self.assertEqual(self.obj(plain["project"]).Label, "Project")


class ComponentTest(BimTestCase):
    def test_add_and_remove_change_the_components(self):
        wall = self.wall()
        volume, box = wall.Shape.Volume, wall.Shape.BoundBox
        self.box("Add", 1000, (box.XMin, box.YMax, 0))  # touches the wall's +y face
        result = self.create("bim.add", {"objects": ["Add"], "host": wall.Name})
        self.assertEqual(result["components"]["additions"], ["Add"])
        self.assertAlmostEqual(wall.Shape.Volume, volume + 1e9, delta=1)
        result = self.create("bim.remove", {"objects": ["Add"], "host": wall.Name})
        self.assertEqual(result["components"]["additions"], [])
        self.assertAlmostEqual(wall.Shape.Volume, volume, delta=1)

    def test_remove_as_subtraction_cuts_the_volume(self):
        wall = self.wall()
        volume, box = wall.Shape.Volume, wall.Shape.BoundBox
        self.box("Cut", 1000, (box.XMin, box.YMin - 400, 0))  # cuts 1000 x 200 x 1000 out of the wall
        result = self.create("bim.remove", {"objects": ["Cut"], "host": wall.Name, "subtract": True})
        self.assertEqual(result["components"]["subtractions"], ["Cut"])
        self.assertAlmostEqual(wall.Shape.Volume, volume - 2e8, delta=1)

    def test_remove_takes_an_object_out_of_a_level(self):
        level = self.call("bim.level", {})["name"]
        self.box()
        self.call("bim.add", {"objects": ["Box"], "host": level})
        result = self.create("bim.remove", {"objects": ["Box"], "host": level})
        self.assertEqual((result["components"]["group"], self.doc.getObject(level).Group), ([], []))


class AxisTest(BimTestCase):
    def test_axis_and_axis_system(self):
        first = self.create("bim.axis", {"count": 4, "spacing": 3000, "length": 9000})
        axis = self.obj(first)
        self.assertEqual((first["bim_type"], list(axis.Distances), axis.Length.Value), ("Axis", [0, 3000, 3000, 3000],
                                                                                       9000))  # fmt: skip
        self.assertEqual(len(axis.Shape.Edges), 4)
        self.assertAlmostEqual(axis.Shape.Edges[3].Vertexes[0].Point.x, 9000)
        second = self.create("bim.axis", {"count": 2, "spacing": 2000, "length": 11000,
                                          "placement": {"position": [10000, 1000, 0], "angle": 90}})  # fmt: skip
        self.assertVectorAlmostEqual(self.obj(second).Shape.Edges[1].Vertexes[0].Point, (10000, 3000, 0))
        system = self.create("bim.axis_system", {"axes": [first["name"], second["name"]]})
        obj = self.obj(system)
        self.assertEqual((system["bim_type"], system["points"], obj.Axes), ("AxisSystem", 8, [axis, self.obj(second)]))

    def test_grid_of_rows_and_columns(self):
        result = self.create("bim.grid", {"rows": 2, "columns": 3, "width": 3000, "height": 2000})
        shape = self.obj(result).Shape
        self.assertEqual((result["bim_type"], len(shape.Faces), result["shape"]["valid"]), ("Grid", 6, True))
        self.assertAlmostEqual(shape.Area, 6e6)


class RefusalTest(BimTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        wall = self.wall().Name
        self.box()
        level = self.call("bim.level", {})["name"]
        for tool, params, code, path in (
            ("bim.level", {"height": -1}, "invalid_params", "params.height"),
            ("bim.level", {"parent": "Box"}, "invalid_params", "params.parent"),
            ("bim.site", {"parent": "Nope"}, "bad_reference", "params.parent"),
            ("bim.building_part", {"ifc_type": "Spaceship"}, "invalid_params", "params.ifc_type"),
            ("bim.project_setup", {"levels": 2}, "invalid_params", "params.level_height"),
            ("bim.project_setup", {"levels": 2, "level_height": 0}, "invalid_params", "params.level_height"),
            ("bim.project_setup", {"axes": {"count_x": 2}}, "invalid_params", "params.axes.spacing_x"),
            ("bim.add", {"objects": [], "host": level}, "invalid_params", "params.objects"),
            ("bim.add", {"objects": ["Box"], "host": "Box"}, "invalid_params", "params.host"),
            ("bim.add", {"objects": [level], "host": level}, "invalid_params", "params.objects[0]"),
            ("bim.remove", {"objects": ["Box"], "host": wall}, "invalid_params", "params.objects[0]"),
            ("bim.remove", {"objects": ["Box"], "host": level, "subtract": True}, "invalid_params", "params.host"),
            ("bim.axis", {"count": 0, "spacing": 1000}, "invalid_params", "params.count"),
            ("bim.axis", {"count": 2, "spacing": 0}, "invalid_params", "params.spacing"),
            ("bim.axis_system", {"axes": ["Box"]}, "invalid_params", "params.axes[0]"),
            ("bim.grid", {"rows": 2, "columns": 2, "width": 0, "height": 100}, "invalid_params", "params.width"),
            ("bim.grid", {"rows": 0, "columns": 2, "width": 100, "height": 100}, "invalid_params", "params.rows"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
