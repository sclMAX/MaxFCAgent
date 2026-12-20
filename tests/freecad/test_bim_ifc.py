# SPDX-License-Identifier: LGPL-3.0-only
"""bim.* IFC import/export and section views (wave 9 T7, S12, S13): an IFC round trip, the importer's settings shim,
the safe-write refusals, section plane, SVG, TechDraw and drawing views, undo."""

import json
import os
import tempfile

import FreeCAD as App

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools import bim_ifc
from freecad.maxfcagent.tools.bim_common import bim_type as bc_type

from test_bim_spatial import BimTestCase

TOOLS = ("bim.ifc_export", "bim.ifc_import", "bim.section_plane", "bim.section_svg", "bim.techdraw_view",
         "bim.drawing_view")  # fmt: skip


def settings_state():
    """The shim's targets: the ifcopenshell settings class and the two importer helpers it wraps."""
    import ifcopenshell.geom
    from importers import importIFCHelper

    return dict(vars(ifcopenshell.geom.settings), annotations=importIFCHelper.buildRelProductsAnnotations,
                colors=importIFCHelper.buildRelProductColors)  # fmt: skip


class IfcTestCase(BimTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def path(self, name, content=None):
        path = os.path.join(self.dir, name)
        if content is not None:
            with open(path, "w") as handle:
                handle.write(content)
        return path

    def files(self):
        found = {}
        for name in sorted(os.listdir(self.dir)):
            path = os.path.join(self.dir, name)
            found[name] = os.readlink(path) if os.path.islink(path) else open(path).read()
        return found

    def model(self):
        """Site, building and level with a wall holding a window, a slab and a column, through the bim.* tools."""
        site = self.call("bim.site", {})["name"]
        building = self.call("bim.building", {"parent": site})["name"]
        level = self.call("bim.level", {"height": 3000, "parent": building})["name"]
        wall = self.call("bim.wall", {"length": 4000, "width": 200, "height": 3000, "level": level})["name"]
        self.call("bim.window", {"preset": "Open 1-pane", "width": 1000, "height": 1200, "hosts": [wall],
                                 "placement": {"position": [-500, 0, 900]}, "level": level})  # fmt: skip
        rect = self.call("draft.rectangle", {"corner": [-2000, 200, 0], "length": 4000, "height": 3000})["name"]
        self.call("bim.slab", {"base": rect, "thickness": 200, "level": level})
        self.call("bim.column", {"length": 300, "width": 300, "height": 3000, "level": level,
                                 "placement": {"position": [1500, 2000, 0]}})  # fmt: skip
        return site, wall


class IfcTest(IfcTestCase):
    def test_round_trip_keeps_types_and_the_wall_openings(self):
        site, wall = self.model()
        volume = self.doc.getObject(wall).Shape.Volume
        self.assertAlmostEqual(volume, 4000 * 200 * 3000 - 1000 * 1200 * 200, delta=1)
        path, before = self.path("model.ifc"), self.snapshot()
        result = self.call("bim.ifc_export", {"path": path})
        self.assertEqual(self.snapshot(), before)  # exporting does not change the document
        self.assertEqual((result["path"], result["bytes"], result["schema"]), (path, os.path.getsize(path), "IFC4"))
        for kind in ("IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcWall", "IfcWindow", "IfcSlab", "IfcColumn"):
            self.assertEqual(result["entities"].get(kind), 1, (kind, result["entities"]))
        self.assertEqual(self.files(), {"model.ifc": open(path).read()})  # no temp file left
        other = App.getDocument(self.call("document.create", {"name": "Imported"})["document"])
        self.addCleanup(App.closeDocument, other.Name)
        state, undo = settings_state(), other.UndoCount
        imported = self.call("bim.ifc_import", {"path": path, "document": other.Name})
        self.assertEqual(settings_state(), state)  # the shim is gone again
        self.assertEqual(imported["verification"]["recompute"], "ok", imported["verification"])
        objects = imported["objects"]
        for kind in ("Project", "Site", "Building", "Building Storey", "Wall", "Window", "Slab", "Column"):
            self.assertIn(kind, objects, objects)
        self.assertEqual((len(objects["Building Storey"]), len(objects["Wall"])), (1, 1))
        self.assertEqual(imported["count"], sum(len(names) for names in objects.values()))
        self.assertAlmostEqual(other.getObject(objects["Wall"][0]).Shape.Volume, volume, delta=1e3)
        self.assertEqual(other.UndoCount, undo + 1)
        other.undo()  # one transaction
        self.assertEqual(other.Objects, [])

    def test_round_trip_of_a_model_with_an_axis_grid(self):
        setup = self.call("bim.project_setup", {"levels": 1, "level_height": 3000, "axes": {
            "count_x": 3, "spacing_x": 4000, "count_y": 2, "spacing_y": 4000}})  # fmt: skip
        self.call("bim.wall", {"length": 4000, "width": 200, "height": 3000, "level": setup["levels"][0]["name"]})
        path = self.path("grid.ifc")
        self.assertEqual(self.call("bim.ifc_export", {"path": path})["entities"].get("IfcGrid"), 1)
        other = App.getDocument(self.call("document.create", {"name": "Imported"})["document"])
        self.addCleanup(App.closeDocument, other.Name)
        state = settings_state()
        imported = self.call("bim.ifc_import", {"path": path, "document": other.Name})
        self.assertEqual(settings_state(), state)
        self.assertIn("Wall", imported["objects"], imported["objects"])
        axes = [o for o in other.Objects if bc_type(o) in ("Axis", "AxisSystem", "Grid")]
        self.assertTrue(axes, imported["objects"])

    def test_export_of_chosen_objects_in_ifc2x3(self):
        wall = self.wall().Name
        self.box()
        result = self.call("bim.ifc_export", {"path": self.path("wall.ifc"), "objects": [wall], "schema": "IFC2X3"})
        self.assertEqual((result["schema"], result["objects"], result["entities"].get("IfcWall")), ("IFC2X3", [wall], 1))
        self.assertIn("FILE_SCHEMA(('IFC2X3'))", open(result["path"]).read())

    def test_export_refusals_leave_the_files_unchanged_and_overwrite_replaces(self):
        self.wall()
        old = self.path("old.ifc", "old")
        os.symlink(old, self.path("link.ifc"))
        before = self.files()
        for params, code, path in (
            ({"path": "model.ifc"}, "invalid_params", "params.path"),
            ({"path": self.path("model.step")}, "invalid_params", "params.path"),
            ({"path": self.path("missing/model.ifc")}, "invalid_params", "params.path"),
            ({"path": old}, "invalid_params", "params.path"),
            ({"path": self.path("link.ifc"), "overwrite": True}, "invalid_params", "params.path"),
            ({"path": self.path("new.ifc"), "objects": []}, "invalid_params", "params.objects"),
            ({"path": self.path("new.ifc"), "objects": ["Nope"]}, "bad_reference", "params.objects[0]"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("bim.ifc_export", params, code, path)
                self.assertEqual(self.files(), before)
        self.call("bim.ifc_export", {"path": old, "overwrite": True})
        self.assertTrue(open(old).read().startswith("ISO-10303-21;"))
        self.assertEqual(sorted(self.files()), ["link.ifc", "old.ifc"])

    def test_import_refusals_and_a_failing_import_restore_the_settings(self):
        state = settings_state()
        for params, code, path in (
            ({"path": self.path("missing.ifc")}, "invalid_params", "params.path"),
            ({"path": self.path("model.step", "ISO-10303-21;")}, "invalid_params", "params.path"),
            ({"path": "model.ifc"}, "invalid_params", "params.path"),
            ({"path": self.path("broken.ifc", "not an IFC file")}, "execution_error", None),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("bim.ifc_import", params, code, path)
                self.assertEqual(settings_state(), state)

    def test_transparency_percentage_survives_the_importers_alpha_formula(self):
        # importIFC sets ViewObject.Transparency = 1.0 - colour[3], but colour[3] is already the IFC percentage
        value = 1.0 - bim_ifc._Transparency(25)
        self.assertEqual((value, type(value)), (25, int))
        self.assertEqual((bim_ifc._Transparency(25), repr(bim_ifc._Transparency(25))), (25, "25"))


class SectionTest(IfcTestCase):
    def section(self):
        wall = self.wall().Name  # 4000 x 200 x 3000, centred on the origin in x and y
        result = self.create("bim.section_plane", {"objects": [wall], "placement": {"position": [0, 0, 1500]}})
        obj = self.obj(result)
        self.assertEqual((result["bim_type"], [o.Name for o in obj.Objects]), ("SectionPlane", [wall]))
        self.assertAlmostEqual(obj.Placement.Base.z, 1500)
        return result["name"]

    def test_section_svg_file_has_the_cut_paths(self):
        section = self.section()
        path = self.path("plan.svg")
        result = self.call("bim.section_svg", {"section": section, "path": path})
        text = open(path).read()
        self.assertEqual((result["path"], result["bytes"]), (path, os.path.getsize(path)))
        self.assertTrue(text.startswith("<?xml") and "<svg" in text and text.count("<path") >= 4, text)
        self.assertEqual(result["paths"], text.count("<path"))
        self.refused("bim.section_svg", {"section": section, "path": path}, "invalid_params", "params.path")
        self.call("bim.section_svg", {"section": section, "path": path, "overwrite": True})

    def test_techdraw_arch_view_on_a_page(self):
        section = self.section()
        page = self.call("techdraw.page", {})["name"]
        result = self.create("bim.techdraw_view", {"page": page, "section": section, "scale": 0.02, "x": 100})
        view = self.obj(result)
        self.assertEqual((view.TypeId, view.Source.Name, result["page"], result["x"]),
                         ("TechDraw::DrawViewArch", section, page, 100))  # fmt: skip
        self.assertIn(view, self.doc.getObject(page).Views)
        self.assertIn("<path", view.Symbol)

    def test_drawing_view_has_viewed_and_cut_lines(self):
        section = self.section()
        result = self.create("bim.drawing_view", {"section": section})
        self.assertEqual(self.obj(result).TypeId, "App::GeometryPython")
        views = {view["label"]: self.obj(view) for view in result["views"]}
        self.assertEqual(sorted(views), ["Cut lines", "Viewed lines"])
        cut = views["Cut lines"]
        self.assertEqual((cut.ProjectionMode, cut.Base.Name, cut.Shape.isValid()), ("Cutfaces", section, True))
        self.assertAlmostEqual(cut.Shape.Area, 4000 * 200, delta=1)
        self.assertAlmostEqual(cut.Shape.BoundBox.ZLength, 0)
        self.assertEqual(self.obj(result).Group, [views["Viewed lines"], cut])

    def test_refusals_leave_the_document_unchanged(self):
        section = self.section()
        self.box()
        page = self.call("techdraw.page", {})["name"]
        for tool, params, code, path in (
            ("bim.section_plane", {"objects": []}, "invalid_params", "params.objects"),
            ("bim.section_plane", {"objects": ["Nope"]}, "bad_reference", "params.objects[0]"),
            ("bim.section_svg", {"section": "Box", "path": self.path("a.svg")}, "invalid_params", "params.section"),
            ("bim.section_svg", {"section": section, "path": "a.svg"}, "invalid_params", "params.path"),
            ("bim.section_svg", {"section": section, "path": self.path("a.png")}, "invalid_params", "params.path"),
            ("bim.techdraw_view", {"page": page, "section": "Box"}, "invalid_params", "params.section"),
            ("bim.techdraw_view", {"page": "Box", "section": section}, "bad_reference", "params.page"),
            ("bim.drawing_view", {"section": "Box"}, "invalid_params", "params.section"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)
        before = self.snapshot()
        err = self.call_error("bim.section_svg", {"section": section, "path": self.path("a.svg"), "render": "Solid"})
        self.assertEqual((err.code, self.snapshot()), ("gui_required", before), err.message)
        self.assertEqual(os.listdir(self.dir), [])

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
