# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* data (wave 9 T6, S10, S11): Arch materials and multimaterials, IFC type, properties and classification,
check, schedule and report into a Spreadsheet, query; refusals with the document unchanged, undo."""

import json

import FreeCAD as App
from freecad.maxfcagent import schema

from _support import DocTestCase

TOOLS = ("bim.material", "bim.multi_material", "bim.ifc_type", "bim.ifc_properties", "bim.classification",
         "bim.check", "bim.schedule", "bim.report", "bim.query")  # fmt: skip
STEEL = "92589471-a6cb-4bbc-b748-d425a17dea7d"  # CalculiX-Steel, 7900 kg/m^3


class DataTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.wall = self.make_wall(4000, 200)  # 2.4 m³
        self.wall2 = self.make_wall(2000, 100, y=2000)  # 0.6 m³

    def make_wall(self, length, width, y=0):
        line = self.draft_line(App.Vector(0, y, 0), App.Vector(length, y, 0))
        return self.call("bim.wall", {"base": line, "width": width, "height": 3000})["name"]

    def draft_line(self, start, end):
        import Draft

        line = Draft.make_line(start, end)  # in the active document
        self.doc.recompute()
        return line.Name

    def changed(self, tool, params):
        """Call a mutating tool; check one undo restores the document, then redo."""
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

    def obj(self, name):
        return self.doc.getObject(name)


class MaterialTest(DataTestCase):
    def test_material_created_in_the_container_and_assigned(self):
        result = self.changed("bim.material", {"name": "Concrete", "color": [0.5, 0.5, 0.5], "density": 2400,
                                               "description": "C25/30", "objects": [self.wall]})  # fmt: skip
        mat = self.obj(result["name"])
        self.assertEqual((mat.Label, mat.Description, mat.Color[:3]), ("Concrete", "C25/30", (0.5, 0.5, 0.5)))
        self.assertEqual(result["density"], 2400)
        self.assertIn(mat, self.obj("MaterialContainer").Group)
        self.assertEqual(self.obj(self.wall).Material, mat)
        self.assertEqual(result["assigned"], [self.wall])
        self.doc.undo()
        self.assertIsNone(self.obj(self.wall).Material)

    def test_material_from_a_card_and_an_existing_one_assigned(self):
        result = self.call("bim.material", {"card": {"uuid": STEEL}})
        self.assertEqual((result["label"], result["density"]), ("CalculiX-Steel", 7900))
        assigned = self.changed("bim.material", {"material": result["name"], "objects": [self.wall2]})
        self.assertEqual((assigned["name"], assigned["assigned"]), (result["name"], [self.wall2]))
        self.assertEqual(self.obj(self.wall2).Material.Name, result["name"])

    def test_multi_material_layers_set_the_wall_width(self):
        brick = self.call("bim.material", {"name": "Brick"})["name"]
        plaster = self.call("bim.material", {"name": "Plaster"})["name"]
        result = self.changed("bim.multi_material", {"name": "Exterior wall", "objects": [self.wall], "layers": [
            {"material": plaster, "thickness": 20}, {"name": "Core", "material": brick, "thickness": 250},
            {"material": plaster, "thickness": 30}]})  # fmt: skip
        self.assertEqual(result["thickness"], 300)
        self.assertEqual([layer["name"] for layer in result["layers"]], ["Plaster", "Core", "Plaster"])
        wall = self.obj(self.wall)
        self.assertEqual((wall.Material.Name, wall.Width.Value, len(wall.Shape.Solids)), (result["name"], 300, 3))
        self.assertAlmostEqual(wall.Shape.Volume, 4000 * 300 * 3000, delta=1)
        self.assertEqual(result["assigned"], [{"name": self.wall, "width": 300, "solids": 3}])


class IfcDataTest(DataTestCase):
    def test_ifc_type_and_predefined_type_and_brep_flag(self):
        result = self.changed("bim.ifc_type", {"object": self.wall, "ifc_type": "Wall", "predefined_type":
                                               "PARTITIONING", "force_brep": True})  # fmt: skip
        wall = self.obj(self.wall)
        self.assertEqual((wall.IfcType, wall.PredefinedType, wall.IfcData["FlagForceBrep"]),
                         ("Wall", "PARTITIONING", "True"))  # fmt: skip
        self.assertIn("SHEAR", result["predefined_types"])
        column = self.call("bim.ifc_type", {"object": self.wall, "ifc_type": "Column"})
        self.assertEqual((self.obj(self.wall).IfcType, column["predefined_type"]), ("Column", "COLUMN"))
        self.assertIn("PILASTER", column["predefined_types"])
        # 26.3 undo restores the IfcType but resets the attribute properties the change rebuilt (PredefinedType is
        # back to its first value), and a redo drops them: Arch's own IfcType edits do the same
        self.doc.undo()
        self.assertEqual(self.obj(self.wall).IfcType, "Wall")

    def test_ifc_properties_set_read_and_removed(self):
        self.changed("bim.ifc_properties", {"object": self.wall, "set": [
            {"name": "IsExternal", "pset": "Pset_WallCommon", "type": "IfcBoolean", "value": True},
            {"name": "FireRating", "pset": "Pset_WallCommon", "type": "IfcLabel", "value": "EI60"}],
            "quantities": {"Length": True, "Height": True}})  # fmt: skip
        wall = self.obj(self.wall)
        self.assertEqual(wall.IfcProperties["IsExternal;;Pset_WallCommon"], "IfcBoolean;;True")
        self.assertEqual(wall.IfcData["ExportHeight"], "True")
        before = self.snapshot()
        read = self.call("bim.ifc_properties", {"object": self.wall})
        self.assertEqual(self.snapshot(), before)  # reading changes nothing
        self.assertEqual(read["properties"], [
            {"name": "FireRating", "pset": "Pset_WallCommon", "type": "IfcLabel", "value": "EI60"},
            {"name": "IsExternal", "pset": "Pset_WallCommon", "type": "IfcBoolean", "value": "True"}])
        self.assertEqual(read["quantities"]["Length"], True)
        self.assertEqual(read["quantities"]["Width"], False)
        removed = self.changed("bim.ifc_properties", {"object": self.wall, "remove": [{"name": "FireRating",
                                                      "pset": "Pset_WallCommon"}]})  # fmt: skip
        self.assertEqual([p["name"] for p in removed["properties"]], ["IsExternal"])

    def test_classification_stored_as_arch_standard_code(self):
        mat = self.call("bim.material", {"name": "Concrete"})["name"]
        result = self.changed("bim.classification", {"objects": [self.wall, mat], "system": "Uniformat",
                                                     "code": "B2010 Exterior Walls"})  # fmt: skip
        self.assertEqual(self.obj(self.wall).StandardCode, "Uniformat B2010 Exterior Walls")
        self.assertEqual(self.obj(mat).StandardCode, "Uniformat B2010 Exterior Walls")
        self.assertEqual(result["objects"], [{"name": self.wall, "standard_code": "Uniformat B2010 Exterior Walls"},
                                             {"name": mat, "standard_code": "Uniformat B2010 Exterior Walls"}])


class CheckTest(DataTestCase):
    def test_check_reports_an_open_shape_and_a_clean_model(self):
        face = self.doc.addObject("Part::Feature", "Sheet")
        import Part

        face.Shape = Part.makePlane(1000, 1000)
        self.doc.recompute()
        before = self.snapshot()
        result = self.call("bim.check", {"checks": ["arch"]})
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result["problems"], [{"check": "arch", "object": "Sheet", "message": "is not closed"}])
        self.assertIn("tiny_lines", result["not_run"])
        clean = self.call("bim.check", {"objects": [self.wall, self.wall2], "checks": ["arch"]})
        self.assertEqual((clean["problems"], clean["passed"]), ([], ["arch"]))

    def test_preflight_checks_on_hierarchy_materials_and_codes(self):
        result = self.call("bim.check", {"objects": [self.wall]})
        found = {(p["check"], p["object"]) for p in result["problems"]}
        self.assertEqual(found, {("hierarchy", None), ("storeys", self.wall), ("materials", self.wall),
                                 ("standards", self.wall)})  # fmt: skip
        setup = self.call("bim.project_setup", {"levels": 1, "level_height": 3000})
        self.call("bim.add", {"objects": [self.wall], "host": setup["levels"][0]["name"]})
        mat = self.call("bim.material", {"name": "Concrete", "objects": [self.wall]})["name"]
        self.call("bim.classification", {"objects": [self.wall, mat], "system": "Uniformat", "code": "B2010"})
        clean = self.call("bim.check", {"objects": [self.wall]})
        self.assertEqual(clean["problems"], [])
        self.assertEqual(clean["passed"], ["arch", "hierarchy", "sites", "buildings", "storeys", "undefined",
                                           "materials", "standards"])  # fmt: skip


class ScheduleTest(DataTestCase):
    def test_schedule_counts_and_sums_into_its_spreadsheet(self):
        result = self.changed("bim.schedule", {"name": "Walls schedule", "rows": [
            {"operation": "Walls", "value": "count", "filter": "IfcType:Wall"},
            {"operation": "Wall volume", "value": "Shape.Volume", "unit": "m^3", "filter": "IfcType:Wall"},
            {"operation": "First wall", "value": "Shape.Volume", "unit": "m^3", "objects": [self.wall]}]})
        sheet = self.obj(result["sheet"])
        self.assertEqual(sheet.TypeId, "Spreadsheet::Sheet")
        self.assertEqual(result["rows"], [{"operation": "Walls", "value": 2, "unit": None},
                                          {"operation": "Wall volume", "value": 3.0, "unit": "m^3"},
                                          {"operation": "First wall", "value": 2.4, "unit": "m^3"}])
        got = self.call("spreadsheet.get", {"sheet": result["sheet"], "cells": ["B2"]})  # wave 2 takes over
        self.assertEqual(got["cells"][0]["value"], 2)

    def test_report_writes_sql_rows_to_its_spreadsheet(self):
        result = self.changed("bim.report", {"name": "Wall widths", "statements": [
            {"query": "SELECT Label, Width FROM document WHERE IfcType = 'Wall'"}]})
        self.assertEqual(self.obj(result["sheet"]).TypeId, "Spreadsheet::Sheet")
        self.assertEqual(result["rows"], [["Label", "Width (mm)"], [self.wall, 200], [self.wall2, 100]])

    def test_query_filters_read_only(self):
        self.call("bim.ifc_type", {"object": self.wall2, "ifc_type": "Column"})
        before = self.snapshot()
        walls = self.call("bim.query", {"ifc_type": "Wall"})
        self.assertEqual([o["name"] for o in walls["objects"]], [self.wall])
        by_type = self.call("bim.query", {"bim_type": "Wall", "property": {"name": "Width", "value": "100 mm"}})
        self.assertEqual([o["name"] for o in by_type["objects"]], [self.wall2])
        self.assertEqual(self.call("bim.query", {"property": {"name": "Width", "value": "1 kg + 1 mm"}})["count"], 0)
        sql = self.call("bim.query", {"sql": "SELECT Label, IfcType FROM document WHERE IfcType = 'Column'"})
        self.assertEqual((sql["headers"], sql["rows"]), (["Label", "IfcType"], [[self.wall2, "Column"]]))
        self.assertEqual(self.snapshot(), before)


class RefusalTest(DataTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        mat = self.call("bim.material", {"name": "Concrete"})["name"]
        for tool, params, code, path in (
            ("bim.material", {"name": "X", "color": [2, 0, 0]}, "invalid_params", "params.color"),
            ("bim.material", {"name": "X", "objects": [box.Name]}, "invalid_params", "params.objects[0]"),
            ("bim.material", {"material": mat, "name": "Y", "objects": [self.wall]}, "invalid_params",
             "params.material"),
            ("bim.material", {"material": self.wall, "objects": [self.wall2]}, "invalid_params", "params.material"),
            ("bim.material", {"material": mat}, "invalid_params", "params.objects"),
            ("bim.multi_material", {"layers": []}, "invalid_params", "params.layers"),
            ("bim.multi_material", {"layers": [{"material": mat, "thickness": -5}]}, "invalid_params",
             "params.layers[0].thickness"),
            ("bim.multi_material", {"layers": [{"material": mat, "thickness": 0}]}, "invalid_params",
             "params.layers"),
            ("bim.ifc_type", {"object": self.wall, "ifc_type": "Wal"}, "invalid_params", "params.ifc_type"),
            ("bim.ifc_type", {"object": self.wall, "predefined_type": "PILASTER"}, "invalid_params",
             "params.predefined_type"),
            ("bim.ifc_type", {"object": box.Name, "ifc_type": "Wall"}, "invalid_params", "params.object"),
            ("bim.ifc_type", {"object": self.wall}, "invalid_params", "params.ifc_type"),
            ("bim.ifc_properties", {"object": self.wall, "set": [{"name": "N", "pset": "P", "type": "IfcInteger",
                                                                  "value": "x"}]}, "invalid_params",
             "params.set[0].value"),
            ("bim.ifc_properties", {"object": self.wall, "remove": [{"name": "N", "pset": "P"}]}, "invalid_params",
             "params.remove[0]"),
            ("bim.ifc_properties", {"object": self.wall, "quantities": {"Weight": True}}, "invalid_params",
             "params.quantities.Weight"),
            ("bim.classification", {"objects": [self.wall], "system": "Uni format", "code": "B"}, "invalid_params",
             "params.system"),
            ("bim.classification", {"objects": [box.Name], "system": "Uniformat", "code": "B"}, "invalid_params",
             "params.objects[0]"),
            ("bim.check", {"checks": ["psets"]}, "invalid_params", "params.checks[0]"),
            ("bim.schedule", {"rows": []}, "invalid_params", "params.rows"),
            ("bim.schedule", {"rows": [{"operation": "W", "value": "count", "filter": "IfcType"}]},
             "invalid_params", "params.rows[0].filter"),
            ("bim.schedule", {"rows": [{"operation": "W", "value": "Shape.Volume", "unit": "parsecs^3"}]},
             "invalid_params", "params.rows[0].unit"),
            ("bim.schedule", {"rows": [{"operation": "Weight", "value": "Mass", "unit": "kg + 1 mm"}]},
             "invalid_params", "params.rows[0].unit"),
            ("bim.report", {"statements": [{"query": "SELEC Label"}]}, "invalid_params",
             "params.statements[0].query"),
            ("bim.query", {"sql": "SELEC Label"}, "invalid_params", "params.sql"),
            ("bim.query", {}, "invalid_params", "params.sql"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
