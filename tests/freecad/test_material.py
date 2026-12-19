# SPDX-License-Identifier: LGPL-3.0-only
"""material.libraries, material.list, material.get, material.assign, material.object and material.appearance
(wave 5, T2: S3, S8 appearance). Read-only on the shipped System cards; nothing writes a card or a profile."""

import json
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import BAD_REFERENCE, GUI_REQUIRED, INVALID_PARAMS
from freecad.maxfcagent.tools import material as material_tool

from _support import DocTestCase

# Shipped System cards of 26.3.
STEEL = "92589471-a6cb-4bbc-b748-d425a17dea7d"  # CalculiX-Steel, inherits Appearance/Steel
STEEL_PATH = "Standard/Metal/Steel/CalculiX-Steel.FCMat"
APPEARANCE_STEEL = "4b849c55-6b3a-4f75-a055-40c0d0324596"
ALUMINIUM_PATH = "Standard/Metal/Aluminum/AlMg3F24.FCMat"
DEFAULT = "7f9fd73b-50c9-41d8-b7b2-575a030c1eeb"  # Standard/Default, every new shape's material
GOLD_PATH = "Appearance/Gold.FCMat"
AIR_PATH = "Fluid/Air.FCMat"  # physical only, no appearance


def card_of(obj):
    return obj.ShapeMaterial.UUID


class MaterialTestCase(DocTestCase):
    def box(self, name="Box"):
        box = self.doc.addObject("Part::Box", name)
        self.doc.recompute()
        return box


class LibrariesTest(MaterialTestCase):
    def test_lists_the_system_library_with_its_card_count(self):
        libraries = {lib["name"]: lib for lib in self.call("material.libraries", {})["libraries"]}
        system = libraries["System"]
        self.assertTrue(system["directory"].endswith("Mod/Material/Resources/Materials"), system)
        self.assertGreaterEqual(system["cards"], 200)


class ListTest(MaterialTestCase):
    def test_filter_by_library_and_path(self):
        result = self.call("material.list", {"library": "System", "path": "Standard/Metal/Steel", "limit": 200})
        self.assertGreater(result["total"], 10)
        self.assertEqual(result["count"], len(result["cards"]))
        for card in result["cards"]:
            self.assertEqual(card["library"], "System")
            self.assertTrue(card["path"].startswith("Standard/Metal/Steel/"), card)
        by_uuid = {c["uuid"]: c for c in result["cards"]}
        self.assertEqual(
            by_uuid[STEEL],
            {"uuid": STEEL, "name": "CalculiX-Steel", "library": "System", "path": STEEL_PATH,
             "density": {"value": 7900.0, "unit": "kg/m^3"}},
        )  # fmt: skip

    def test_search_by_name_is_case_insensitive(self):
        result = self.call("material.list", {"name": "calculix"})
        self.assertEqual([c["uuid"] for c in result["cards"]], [STEEL])

    def test_filter_by_model(self):
        result = self.call("material.list", {"model": "Density", "limit": 200})
        self.assertGreaterEqual(result["total"], 140)
        self.assertEqual(result["total"], result["count"])
        self.assertTrue(all(c["density"] is not None for c in result["cards"]))
        self.assertNotIn(AIR_PATH, [c["path"] for c in self.call("material.list", {"model": "Basic Rendering",
                                                                                     "limit": 200})["cards"]])

    def test_paginates(self):
        everything = self.call("material.list", {"limit": 200})
        first = self.call("material.list", {"limit": 5})
        second = self.call("material.list", {"limit": 5, "offset": 5})
        self.assertEqual(first["total"], everything["total"])
        self.assertGreaterEqual(everything["total"], 200)
        self.assertEqual((first["count"], first["offset"], first["next_offset"]), (5, 0, 5))
        self.assertEqual(first["cards"] + second["cards"], everything["cards"][:10])
        last = self.call("material.list", {"limit": 5, "offset": everything["total"] - 2})
        self.assertEqual((last["count"], last["next_offset"]), (2, None))

    def test_default_limit_keeps_the_result_small(self):
        result = self.call("material.list", {})
        self.assertEqual(result["count"], 50)
        self.assertEqual(result["next_offset"], 50)

    def test_unknown_model_names_the_closest(self):
        error = self.call_error("material.list", {"model": "Densty"})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertIn("Density", error.details["closest"])
        self.assertEqual(error.details["path"], "params.model")

    def test_unknown_library_names_the_closest(self):
        error = self.call_error("material.list", {"library": "Sytem"})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertIn("System", error.details["closest"])


class GetTest(MaterialTestCase):
    def test_reads_a_card_by_uuid_with_physical_and_appearance_values(self):
        card = self.call("material.get", {"uuid": STEEL})
        self.assertEqual((card["uuid"], card["name"], card["library"], card["path"]),
                         (STEEL, "CalculiX-Steel", "System", STEEL_PATH))  # fmt: skip
        self.assertEqual(card["parent"], APPEARANCE_STEEL)
        self.assertEqual(card["physical"]["Density"], {"type": "Quantity", "value": 7900.0, "unit": "kg/m^3"})
        self.assertEqual(card["physical"]["YoungsModulus"], {"type": "Quantity", "value": 210000000.0, "unit": "kPa"})
        self.assertEqual(card["physical"]["PoissonRatio"], {"type": "Float", "value": 0.3})
        self.assertEqual(card["appearance"]["SpecularColor"], {"type": "Color", "value": [0.98, 0.98, 0.98, 1.0]})
        self.assertEqual(card["appearance"]["Shininess"], {"type": "Float", "value": 0.06})
        self.assertIn("Density", card["models"]["physical"])
        self.assertIn("Basic Rendering", card["models"]["appearance"])
        self.assertEqual(card["density"], {"value": 7900.0, "unit": "kg/m^3"})

    def test_reads_a_card_by_library_and_path(self):
        by_uuid = self.call("material.get", {"uuid": STEEL})
        for path in (STEEL_PATH, "/" + STEEL_PATH, STEEL_PATH[: -len(".FCMat")]):
            with self.subTest(path=path):
                self.assertEqual(self.call("material.get", {"library": "System", "path": path}), by_uuid)

    def test_unknown_uuid_is_a_bad_reference_with_the_closest(self):
        error = self.call_error("material.get", {"uuid": STEEL[:-1] + "0"})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertEqual(error.details["path"], "params.uuid")
        self.assertIn(STEEL, error.details["closest"])
        self.assertIn("material.list", error.message)

    def test_unknown_path_is_a_bad_reference_with_the_closest(self):
        error = self.call_error("material.get", {"library": "System", "path": "Standard/Metal/Steel/CalculiX-Stel"})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertEqual(error.details["path"], "params.path")
        self.assertIn(STEEL_PATH, error.details["closest"])

    def test_card_needs_uuid_or_library_and_path(self):
        for params in ({}, {"uuid": STEEL, "library": "System", "path": STEEL_PATH}, {"path": STEEL_PATH}):
            with self.subTest(params=params):
                self.assertEqual(self.call_error("material.get", params).code, INVALID_PARAMS)


class AssignTest(MaterialTestCase):
    def test_assign_to_a_box_and_read_it_back(self):
        box = self.box()
        before = self.doc.UndoCount
        result = self.call("material.assign", {"objects": ["Box"], "uuid": STEEL})
        self.assertEqual(card_of(box), STEEL)
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertEqual(result["material"]["uuid"], STEEL)
        self.assertEqual(result["objects"], [{"name": "Box", "label": "Box", "material": result["material"]}])
        self.assertEqual(result["also_changed"], [])
        self.assertEqual(result["verification"]["recompute"], "ok")
        read = self.call("material.object", {"object": "Box"})
        self.assertEqual(read, {"name": "Box", "label": "Box", "material": {
            "uuid": STEEL, "name": "CalculiX-Steel", "library": "System", "path": STEEL_PATH,
            "density": {"value": 7900.0, "unit": "kg/m^3"}}})  # fmt: skip

    def test_a_new_shape_reads_the_default_card(self):
        self.box()
        self.assertEqual(self.call("material.object", {"object": "Box"})["material"]["uuid"], DEFAULT)

    def test_assign_by_path_to_several_objects(self):
        first, second = self.box("Box"), self.box("Box001")
        result = self.call("material.assign", {"objects": ["Box", "Box001"], "library": "System",
                                               "path": ALUMINIUM_PATH})  # fmt: skip
        self.assertEqual([o["name"] for o in result["objects"]], ["Box", "Box001"])
        self.assertEqual(card_of(first), card_of(second))
        self.assertEqual(first.ShapeMaterial.Name, "AlMg3F24")

    def test_a_body_shares_its_material_with_its_features(self):
        body, sketch, pad = self.make_plate()
        result = self.call("material.assign", {"objects": [body], "uuid": STEEL})
        self.assertEqual(sorted(result["also_changed"]), sorted([sketch, pad]))
        for name in (body, sketch, pad):
            self.assertEqual(card_of(self.doc.getObject(name)), STEEL)
        result = self.call("material.assign", {"objects": [pad], "library": "System", "path": ALUMINIUM_PATH})
        self.assertEqual(sorted(result["also_changed"]), sorted([body, sketch]))
        self.assertEqual(self.call("material.object", {"object": body})["material"]["name"], "AlMg3F24")

    def test_an_object_without_shape_material_is_refused_and_nothing_changes(self):
        box = self.box()
        self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.doc.recompute()
        before = self.snapshot()
        error = self.call_error("material.assign", {"objects": ["Box", "Group"], "uuid": STEEL})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(error.details["path"], "params.objects[1]")
        self.assertIn("ShapeMaterial", error.message)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(card_of(box), DEFAULT)
        self.assertEqual(self.call_error("material.object", {"object": "Group"}).code, INVALID_PARAMS)

    def test_unknown_card_or_object_changes_nothing(self):
        box = self.box()
        before = self.snapshot()
        error = self.call_error("material.assign", {"objects": ["Box"], "uuid": "not-a-uuid"})
        self.assertEqual(error.code, BAD_REFERENCE)
        error = self.call_error("material.assign", {"objects": ["Bx"], "uuid": STEEL})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertIn("Box", error.details["closest"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(card_of(box), DEFAULT)


class FakeViewObject:
    """Stands in for a Part view provider: the GUI is not up in the test FreeCAD."""

    def __init__(self):
        self.PropertiesList = ["ShapeAppearance", "Visibility"]
        self.ShapeAppearance = [App.Material()]


class AppearanceTest(MaterialTestCase):
    def test_headless_is_refused_with_a_clear_error_and_nothing_changes(self):
        box = self.box()
        before = self.snapshot()
        for params in ({"objects": ["Box"], "library": "System", "path": GOLD_PATH},
                       {"objects": ["Box"], "color": [1, 0, 0], "transparency": 50}):  # fmt: skip
            with self.subTest(params=params):
                error = self.call_error("material.appearance", params)
                self.assertEqual(error.code, GUI_REQUIRED)
                self.assertIn("needs the FreeCAD GUI", error.message)
                self.assertIn("nothing was changed", error.message)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(card_of(box), DEFAULT)

    def test_needs_a_card_a_color_or_a_transparency(self):
        self.box()
        error = self.call_error("material.appearance", {"objects": ["Box"]})
        self.assertEqual(error.code, INVALID_PARAMS)

    def test_a_card_without_appearance_is_refused(self):
        self.box()
        error = self.call_error("material.appearance", {"objects": ["Box"], "library": "System", "path": AIR_PATH})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("no appearance", error.message)

    def with_gui(self):
        views = {}

        def view_object(obj):
            return views.setdefault(obj.Name, FakeViewObject())

        stack = [mock.patch.object(App, "GuiUp", 1), mock.patch.object(material_tool, "_view_object", view_object)]
        for patch in stack:
            patch.start()
            self.addCleanup(patch.stop)
        return views

    def test_with_the_gui_a_card_sets_the_shape_appearance(self):
        self.box()
        views = self.with_gui()
        gold = self.call("material.get", {"library": "System", "path": GOLD_PATH})["appearance"]
        result = self.call("material.appearance", {"objects": ["Box"], "library": "System", "path": GOLD_PATH})
        [applied] = views["Box"].ShapeAppearance
        for prop in ("DiffuseColor", "AmbientColor", "SpecularColor", "EmissiveColor"):
            for got, wanted in zip(getattr(applied, prop), gold[prop]["value"]):
                self.assertAlmostEqual(got, wanted, places=3)
        self.assertAlmostEqual(applied.Shininess, gold["Shininess"]["value"], places=3)
        [entry] = result["objects"]
        self.assertEqual(entry["name"], "Box")
        self.assertAlmostEqual(entry["appearance"]["diffuse_color"][0], gold["DiffuseColor"]["value"][0], places=3)
        self.assertEqual(entry["appearance"]["transparency"], 0)

    def test_with_the_gui_color_and_transparency_override(self):
        self.box()
        views = self.with_gui()
        result = self.call("material.appearance", {"objects": ["Box"], "color": [1, 0, 0], "transparency": 50})
        [applied] = views["Box"].ShapeAppearance
        self.assertEqual(tuple(applied.DiffuseColor[:3]), (1.0, 0.0, 0.0))
        self.assertAlmostEqual(applied.Transparency, 0.5)
        self.assertEqual(result["objects"][0]["appearance"]["transparency"], 50)
        self.assertEqual(result["objects"][0]["appearance"]["diffuse_color"][:3], [1.0, 0.0, 0.0])


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("material.libraries", "material libraries"),
            ("material.list", "material list search cards"),
            ("material.get", "material get card properties"),
            ("material.assign", "material assign ShapeMaterial"),
            ("material.object", "read object material shapematerial"),
            ("material.appearance", "material appearance color transparency"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
