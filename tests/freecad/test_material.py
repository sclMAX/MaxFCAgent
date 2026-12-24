# SPDX-License-Identifier: LGPL-3.0-only
"""material.libraries, material.list, material.get, material.assign, material.object and material.appearance
(wave 5, T2: S3, S8 appearance), material.create and material.edit (T3: S4).

The shipped System cards are only read. material.create and material.edit write cards only into a temporary
directory that UserLibraryTestCase makes the User library for the test (S4: never the user's real profile)."""

import hashlib
import json
import math
import os
import shutil
import tempfile
from unittest import mock

import FreeCAD as App
import Materials

from freecad.maxfcagent import approval, path_policy, schema
from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, GUI_REQUIRED, INVALID_PARAMS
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


RESOURCES = "User parameter:BaseApp/Preferences/Mod/Material/Resources"


def user_library_directory():
    return dict((lib[0], lib[1]) for lib in Materials.MaterialManager().MaterialLibraries).get("User")


def checksum(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def tree(root):
    """Every file and directory under root, relative to it."""
    found = []
    for folder, dirs, files in os.walk(root):
        found += [os.path.relpath(os.path.join(folder, name), root) for name in dirs + files]
    return sorted(found)


def manager_with(**methods):
    """A MaterialManager class whose instances replace the given methods (MaterialManager itself is immutable)."""
    real = Materials.MaterialManager

    class Manager:
        def __init__(self):
            self._real = real()

        def __getattr__(self, name):
            return methods[name] if name in methods else getattr(self._real, name)

    return Manager


def broken(message):
    def fail(*args):
        raise OSError(message)

    return fail


class UserLibraryTestCase(MaterialTestCase):
    """The User library is a fresh temporary directory for each test, never the real profile's Material folder.

    26.3 reads the libraries from the Material Resources preferences on every refresh: with
    UseMaterialsFromConfigDir off and a module library named User (Resources/Modules/User, ModuleDir), the
    library called User is the temporary directory. The preferences are restored after the test."""

    def setUp(self):
        super().setUp()
        self.real_user = os.path.realpath(os.path.join(App.getUserAppDataDir(), "Material"))
        resources = App.ParamGet(RESOURCES)
        modules = App.ParamGet(RESOURCES + "/Modules")
        if "User" in modules.GetGroups():
            self.fail("a material module library named User already exists in the preferences; not touching it")
        had = ("Boolean", "UseMaterialsFromConfigDir") in [entry[:2] for entry in resources.GetContents()]
        original = resources.GetBool("UseMaterialsFromConfigDir", True)
        self.user_dir = tempfile.mkdtemp(prefix="maxfcagent-user-materials-")
        self.addCleanup(shutil.rmtree, self.user_dir, True)

        def restore():
            modules.RemGroup("User")
            if had:
                resources.SetBool("UseMaterialsFromConfigDir", original)
            else:
                resources.RemBool("UseMaterialsFromConfigDir")
            Materials.MaterialManager().refresh()

        self.addCleanup(restore)
        resources.SetBool("UseMaterialsFromConfigDir", False)
        user = App.ParamGet(RESOURCES + "/Modules/User")
        user.SetString("ModuleDir", self.user_dir)
        user.SetBool("ModuleReadOnly", False)
        Materials.MaterialManager().refresh()
        directory = os.path.realpath(user_library_directory() or "")
        # The guard: no test may write a card while the User library is the real profile's.
        if directory == self.real_user or directory != os.path.realpath(self.user_dir):
            raise RuntimeError("User material library is %r, not the test directory %r: refusing to write cards"
                               % (directory, self.user_dir))  # fmt: skip
        self.system_dir = dict((lib[0], lib[1]) for lib in Materials.MaterialManager().MaterialLibraries)["System"]

    def create(self, path, **params):
        return self.call("material.create", dict(params, path=path))

    def card_file(self, path):
        return os.path.join(self.user_dir, path)

    def user_cards(self):
        """(uuid, path) of every card material.list gives for the User library."""
        cards = self.call("material.list", {"library": "User", "limit": 200})["cards"]
        return sorted((c["uuid"], c["path"]) for c in cards)

    def assertNoPhantom(self, before):
        """material.list for User shows the same cards as before, none of them at a hidden temporary path."""
        after = self.user_cards()
        self.assertEqual(after, before)
        self.assertFalse([p for _u, p in after if ".maxfcagent-" in p], after)

    def density_of(self, obj):
        return self.call("material.object", {"object": obj})["material"]["density"]["value"]


class AskTest(UserLibraryTestCase):
    """S6 (odd/tasks/release-0.1.md): with the window, the user is asked before a card is written."""

    def setUp(self):
        super().setUp()
        self.addCleanup(path_policy.end_approvals)
        self.uuid = self.create("Card.FCMat", models=["Density"], physical={"Density": 3})["uuid"]
        self.ask = mock.Mock()
        for patcher in (mock.patch.object(App, "GuiUp", 1), mock.patch.object(approval, "ask", self.ask)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def writes(self):
        """(tool, params, the card's path) of a new card in a new folder, one replaced, and one edited by its UUID and by its path."""
        density = {"physical": {"Density": 4}}
        return (("material.create", dict(density, path="Dir/New.FCMat", models=["Density"]), "Dir/New.FCMat"),
                ("material.create", dict(density, path="Card.FCMat", models=["Density"], overwrite=True), "Card.FCMat"),
                ("material.edit", dict(density, uuid=self.uuid), "Card.FCMat"),
                ("material.edit", dict(density, library="User", path="Card.FCMat"), "Card.FCMat"))

    def asked(self):
        found = [call.args[:3] for call in self.ask.call_args_list]
        self.ask.reset_mock()
        return found

    def question(self, path):
        real = os.path.join(os.path.realpath(self.user_dir), path)
        return [(real, os.path.dirname(real), True)]

    def test_a_refusal_writes_nothing(self):
        self.ask.return_value = None
        with open(self.card_file("Card.FCMat"), "rb") as handle:
            before = handle.read()
        for tool, params, path in self.writes():
            with self.subTest(tool=tool, path=path):
                cards, changed = self.user_cards(), os.stat(self.user_dir).st_mtime_ns
                error = self.call_error(tool, params)
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("the user did not allow", error.message)
                self.assertEqual(self.asked(), self.question(path))
                self.assertEqual((tree(self.user_dir), os.stat(self.user_dir).st_mtime_ns), (["Card.FCMat"], changed),
                                 "not even a temporary file")
                self.assertNoPhantom(cards)
        with open(self.card_file("Card.FCMat"), "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_allowed_it_is_asked_once_and_written(self):
        self.ask.return_value = approval.ONCE
        for tool, params, path in self.writes():
            with self.subTest(tool=tool, path=path):
                result = self.call(tool, params)
                self.assertEqual((result["path"], result["density"]["value"]), (path, 4.0))
                self.assertEqual(self.asked(), self.question(path))
        self.assertEqual(tree(self.user_dir), ["Card.FCMat", "Dir", "Dir/New.FCMat"])


class CreateTest(UserLibraryTestCase):
    def test_the_user_library_is_the_test_directory(self):
        libraries = {lib["name"]: lib for lib in self.call("material.libraries", {})["libraries"]}
        self.assertEqual(os.path.realpath(libraries["User"]["directory"]), os.path.realpath(self.user_dir))
        self.assertNotEqual(os.path.realpath(libraries["User"]["directory"]), self.real_user)

    def test_create_from_scratch_with_models_and_values(self):
        result = self.create("Mine/Resin.FCMat", models=["Density", "Basic Rendering"],
                             physical={"Density": "1.234 g/cm^3"},
                             appearance={"DiffuseColor": [1, 0, 0], "Transparency": 0.25},
                             description="Casting resin")  # fmt: skip
        self.assertEqual((result["name"], result["library"], result["path"]), ("Resin", "User", "Mine/Resin.FCMat"))
        self.assertEqual(result["density"], {"value": 1234.0, "unit": "kg/m^3"})
        self.assertEqual(result["description"], "Casting resin")
        self.assertEqual(result["appearance"]["DiffuseColor"], {"type": "Color", "value": [1.0, 0.0, 0.0, 1.0]})
        self.assertEqual(result["appearance"]["Transparency"], {"type": "Float", "value": 0.25})
        self.assertEqual(result["models"], {"physical": ["Density"], "appearance": ["Basic Rendering"]})
        self.assertEqual(os.path.realpath(result["file"]), os.path.realpath(self.card_file("Mine/Resin.FCMat")))
        self.assertEqual(tree(self.user_dir), ["Mine", "Mine/Resin.FCMat"])
        self.assertNotEqual(result["uuid"], DEFAULT)
        read = self.call("material.get", {"library": "User", "path": "Mine/Resin.FCMat"})
        self.assertEqual(read, dict((k, v) for k, v in result.items() if k != "file"))
        self.assertEqual(self.call("material.get", {"uuid": result["uuid"]})["path"], "Mine/Resin.FCMat")
        listed = self.call("material.list", {"library": "User", "name": "Resin"})["cards"]
        self.assertEqual([c["uuid"] for c in listed], [result["uuid"]])

    def test_a_number_is_in_the_model_unit(self):
        result = self.create("Plain.FCMat", models=["Density"], physical={"Density": 950})
        self.assertEqual(result["density"], {"value": 950.0, "unit": "kg/m^3"})
        self.assertEqual(result["path"], "Plain.FCMat")

    def test_create_as_a_copy_of_a_system_card(self):
        system_file = os.path.join(self.system_dir, STEEL_PATH)
        before = checksum(system_file)
        steel = self.call("material.get", {"uuid": STEEL})
        result = self.create("Metal/MySteel.FCMat", base=STEEL, physical={"Density": "7850 kg/m^3"})
        self.assertNotEqual(result["uuid"], STEEL)
        self.assertEqual((result["name"], result["library"], result["path"]),
                         ("MySteel", "User", "Metal/MySteel.FCMat"))  # fmt: skip
        self.assertEqual(result["density"], {"value": 7850.0, "unit": "kg/m^3"})
        self.assertEqual(result["physical"]["YoungsModulus"], steel["physical"]["YoungsModulus"])
        self.assertEqual(set(result["physical"]), set(steel["physical"]))
        self.assertEqual(result["appearance"], steel["appearance"])
        self.assertEqual(result["description"], steel["description"])
        self.assertEqual(checksum(system_file), before)
        self.assertEqual(self.call("material.get", {"uuid": STEEL}), steel)
        self.assertEqual(tree(self.user_dir), ["Metal", "Metal/MySteel.FCMat"])

    def test_overwrite_is_refused_without_overwrite_and_replaces_with_it(self):
        first = self.create("Mine.FCMat", models=["Density"], physical={"Density": 100})
        before = checksum(self.card_file("Mine.FCMat"))
        error = self.call_error("material.create", {"path": "Mine.FCMat", "models": ["Density"],
                                                    "physical": {"Density": 200}})  # fmt: skip
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(error.details["path"], "params.path")
        self.assertIn("overwrite", error.message)
        self.assertEqual(checksum(self.card_file("Mine.FCMat")), before)
        self.assertEqual(self.call("material.get", {"uuid": first["uuid"]})["density"]["value"], 100.0)
        second = self.create("Mine.FCMat", models=["Density"], physical={"Density": 200}, overwrite=True)
        self.assertEqual(second["density"]["value"], 200.0)
        self.assertEqual(second["uuid"], first["uuid"])  # the replaced card's UUID: shapes using it get the new card
        self.assertEqual(self.call("material.get", {"library": "User", "path": "Mine.FCMat"})["uuid"], second["uuid"])
        listed = self.call("material.list", {"library": "User", "name": "Mine"})["cards"]
        self.assertEqual([c["uuid"] for c in listed], [second["uuid"]])
        self.assertEqual(tree(self.user_dir), ["Mine.FCMat"])

    def test_path_escapes_are_refused_and_nothing_is_written(self):
        outside = tempfile.mkdtemp(prefix="maxfcagent-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        os.symlink(outside, os.path.join(self.user_dir, "link"))
        target = os.path.join(outside, "target.FCMat")
        with open(target, "w") as handle:
            handle.write("not a card")
        os.symlink(target, os.path.join(self.user_dir, "linked.FCMat"))
        beside = os.path.join(os.path.dirname(self.user_dir), "escape.FCMat")
        beside_before = checksum(beside) if os.path.exists(beside) else None
        # Audited: a path the tool must refuse, nothing is written there (added nosec B108)
        for path in ("../escape.FCMat", "a/../../escape.FCMat", "/tmp/escape.FCMat", "Mine.txt", "Mine",  # nosec B108
                     ".hidden/Mine.FCMat", "a//Mine.FCMat", "a\\Mine.FCMat", ".FCMat", "link/Mine.FCMat",
                     "linked.FCMat"):  # fmt: skip
            with self.subTest(path=path):
                error = self.call_error("material.create", {"path": path, "models": ["Density"],
                                                            "physical": {"Density": 1}, "overwrite": True})  # fmt: skip
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertEqual(error.details["path"], "params.path")
        self.assertEqual(tree(self.user_dir), ["link", "linked.FCMat"])
        self.assertEqual(tree(outside), ["target.FCMat"])
        with open(target) as handle:
            self.assertEqual(handle.read(), "not a card")
        self.assertEqual(checksum(beside) if os.path.exists(beside) else None, beside_before)

    def test_bad_values_are_refused_naming_the_property(self):
        cases = (
            ({"models": ["Density"], "physical": {"Density": "12 mm"}}, "params.physical.Density", "kg/m^3"),
            ({"models": ["Density"], "physical": {"Density": "heavy"}}, "params.physical.Density", "quantity"),
            ({"models": ["Density"], "physical": {"Density": "1 kg + 1 mm"}}, "params.physical.Density", "quantity"),
            ({"models": ["Density"], "physical": {"Density": "7"}}, "params.physical.Density", "kg/m^3"),
            ({"models": ["Isotropic Linear Elastic"], "physical": {"PoissonRatio": "x"}},
             "params.physical.PoissonRatio", "number"),
            ({"models": ["Basic Rendering"], "appearance": {"DiffuseColor": [2, 0, 0]}},
             "params.appearance.DiffuseColor", "0 to 1"),
            ({"models": ["Basic Rendering"], "appearance": {"DiffuseColor": [1, 0]}},
             "params.appearance.DiffuseColor", "[r, g, b]"),
            ({"models": ["Density"], "physical": {"YoungsModulus": "210 GPa"}},
             "params.physical.YoungsModulus", "Isotropic Linear Elastic"),
            ({"models": ["Density"], "appearance": {"Density": 1}}, "params.appearance.Density", "physical"),
            ({"models": ["Density"], "physical": {"Densty": 1}}, "params.physical.Densty", "Density"),
        )  # fmt: skip
        for params, path, hint in cases:
            with self.subTest(params=params):
                error = self.call_error("material.create", dict(params, path="Bad.FCMat"))
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertEqual(error.details["path"], path)
                self.assertIn(path.rsplit(".", 1)[1], error.message)
                self.assertIn(hint, error.message)
        error = self.call_error("material.create", {"path": "Bad.FCMat", "models": ["Density"],
                                                    "physical": {"Density": True}})  # fmt: skip
        self.assertEqual(error.code, INVALID_PARAMS)  # refused by the schema: a boolean is no value type
        self.assertIn("Density", error.message)
        error = self.call_error("material.create", {"path": "Bad.FCMat", "models": ["Densty"]})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertEqual(error.details["path"], "params.models[0]")
        self.assertIn("Density", error.details["closest"])
        error = self.call_error("material.create", {"path": "Bad.FCMat", "base": STEEL[:-1] + "0"})
        self.assertEqual((error.code, error.details["path"]), (BAD_REFERENCE, "params.base"))
        self.assertEqual(tree(self.user_dir), [])

    def test_a_failed_write_leaves_no_file(self):
        with mock.patch("os.replace", side_effect=OSError("No space left on device")):
            error = self.call_error("material.create", {"path": "Deep/Er/Fails.FCMat", "models": ["Density"],
                                                        "physical": {"Density": 5}})  # fmt: skip
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertIn("No space left on device", error.message)
        self.assertEqual(tree(self.user_dir), [])
        self.assertEqual(self.call_error("material.get", {"library": "User", "path": "Deep/Er/Fails.FCMat"}).code,
                         BAD_REFERENCE)  # fmt: skip

    def test_a_failed_overwrite_keeps_the_old_card(self):
        first = self.create("Keep.FCMat", models=["Density"], physical={"Density": 100})
        before = checksum(self.card_file("Keep.FCMat"))
        with mock.patch("os.replace", side_effect=OSError("No space left on device")):
            error = self.call_error("material.create", {"path": "Keep.FCMat", "models": ["Density"],
                                                        "physical": {"Density": 5}, "overwrite": True})  # fmt: skip
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertEqual(checksum(self.card_file("Keep.FCMat")), before)
        self.assertEqual(tree(self.user_dir), ["Keep.FCMat"])
        read = self.call("material.get", {"library": "User", "path": "Keep.FCMat"})
        self.assertEqual((read["uuid"], read["density"]["value"]), (first["uuid"], 100.0))

    def test_overwrite_with_base_keeps_the_uuid_and_copies_the_base(self):
        system_file = os.path.join(self.system_dir, STEEL_PATH)
        before = checksum(system_file)
        steel = self.call("material.get", {"uuid": STEEL})
        first = self.create("Metal/Mine.FCMat", models=["Density"], physical={"Density": 100})
        self.box()
        self.call("material.assign", {"objects": ["Box"], "uuid": first["uuid"]})
        second = self.create("Metal/Mine.FCMat", base=STEEL, physical={"Density": 7850}, overwrite=True)
        self.assertEqual(second["uuid"], first["uuid"])
        self.assertEqual((second["name"], second["path"]), ("Mine", "Metal/Mine.FCMat"))
        self.assertEqual(second["density"]["value"], 7850.0)
        self.assertEqual(second["physical"]["YoungsModulus"], steel["physical"]["YoungsModulus"])
        with open(self.card_file("Metal/Mine.FCMat"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(STEEL, text)
        self.assertEqual(text.count(first["uuid"]), 1)
        self.assertEqual(checksum(system_file), before)
        self.assertEqual(self.call("material.get", {"uuid": STEEL}), steel)
        mine = [(u, p) for u, p in self.user_cards() if p == "Metal/Mine.FCMat"]
        self.assertEqual(mine, [(first["uuid"], "Metal/Mine.FCMat")])
        self.assertEqual(tree(self.user_dir), ["Metal", "Metal/Mine.FCMat"])
        self.call("material.assign", {"objects": ["Box"], "uuid": first["uuid"]})
        self.assertEqual(self.density_of("Box"), 7850.0)

    def test_failed_writes_leave_no_phantom_card(self):
        kept = self.create("Keep.FCMat", models=["Density"], physical={"Density": 100})
        os.makedirs(self.card_file("Folder.FCMat"))
        before, files = self.user_cards(), tree(self.user_dir)
        user_dir = self.user_dir

        def partial_save(library, card, path, overwrite, keep):
            os.makedirs(os.path.dirname(os.path.join(user_dir, path)), exist_ok=True)
            with open(os.path.join(user_dir, path), "w") as handle:
                handle.write('---\nGeneral:\n  UUID: "')
            raise OSError("disk full while saving")

        partial = mock.patch.object(material_tool.Materials, "MaterialManager", manager_with(save=partial_save))
        no_replace = mock.patch("os.replace", side_effect=OSError("No space left on device"))
        new = {"models": ["Density"], "physical": {"Density": 5}}
        for patch, tool, params in (
            (no_replace, "material.create", dict(new, path="Deep/New.FCMat")),
            (no_replace, "material.create", dict(new, path="Keep.FCMat", overwrite=True)),
            (no_replace, "material.edit", {"uuid": kept["uuid"], "physical": {"Density": 5}}),
            (partial, "material.create", dict(new, path="Deep/New.FCMat")),
            (partial, "material.edit", {"uuid": kept["uuid"], "physical": {"Density": 5}}),
        ):
            with self.subTest(tool=tool, params=params, patch=patch):
                with patch:
                    error = self.call_error(tool, params)
                self.assertEqual(error.code, EXECUTION_ERROR)
                self.assertIn("nothing was written", error.message)
                self.assertNoPhantom(before)
                self.assertEqual(tree(self.user_dir), files)
                self.assertEqual(self.call("material.get", {"uuid": kept["uuid"]})["density"]["value"], 100.0)

    def test_a_failed_refresh_or_temp_cleanup_after_the_move_is_not_an_error(self):
        for name, patch in (
            ("Refresh.FCMat", mock.patch.object(material_tool.Materials, "MaterialManager",
                                                manager_with(refresh=broken("refresh failed")))),
            ("Rmdir.FCMat", mock.patch("os.rmdir", side_effect=OSError("Device or resource busy"))),
        ):  # fmt: skip
            with self.subTest(path=name):
                with patch:
                    result = self.create(name, models=["Density"], physical={"Density": 321})
                self.assertEqual((result["path"], result["library"]), (name, "User"))
                self.assertEqual(result["density"]["value"], 321.0)
                Materials.MaterialManager().refresh()
                read = self.call("material.get", {"library": "User", "path": name})
                self.assertEqual((read["uuid"], read["density"]["value"]), (result["uuid"], 321.0))
        self.assertNoPhantom(self.user_cards())
        self.assertEqual([c for c in tree(self.user_dir) if not c.startswith(".maxfcagent-")],
                         ["Refresh.FCMat", "Rmdir.FCMat"])  # fmt: skip
        with mock.patch.object(material_tool.Materials, "MaterialManager",
                               manager_with(refresh=broken("refresh failed"))):  # fmt: skip
            result = self.call("material.edit", {"uuid": read["uuid"], "physical": {"Density": 654}})
        self.assertEqual((result["path"], result["density"]["value"]), ("Rmdir.FCMat", 654.0))

    def test_a_failed_cleanup_keeps_the_write_error(self):
        with mock.patch("os.replace", side_effect=OSError("No space left on device")), \
                mock.patch("os.remove", side_effect=OSError("Permission denied")), \
                mock.patch("os.rmdir", side_effect=OSError("Permission denied")):  # fmt: skip
            error = self.call_error("material.create", {"path": "Deep/Fails.FCMat", "models": ["Density"]})
        self.assertEqual((error.code, error.details["path"]), (EXECUTION_ERROR, "params.path"))
        self.assertIn("writing the card Deep/Fails.FCMat failed", error.message)
        self.assertIn("No space left on device", error.message)

    def test_a_stale_temp_folder_of_a_killed_run_is_not_a_card(self):
        card = self.create("Real.FCMat", models=["Density"], physical={"Density": 10})
        stale = self.card_file(".maxfcagent-0123456789abcdef0123456789abcdef")
        os.makedirs(stale)
        with open(self.card_file("Real.FCMat"), encoding="utf-8") as handle:
            text = handle.read().replace(card["uuid"], "11111111-2222-3333-4444-555555555555")
        with open(os.path.join(stale, "Real.FCMat"), "w", encoding="utf-8") as handle:
            handle.write(text)
        Materials.MaterialManager().refresh()
        before = self.user_cards()
        self.create("Next.FCMat", models=["Density"], physical={"Density": 1})
        after = self.user_cards()
        self.assertEqual(len(after), len(before) + 1)
        self.assertFalse([p for _u, p in after if ".maxfcagent-" in p], after)
        self.assertNotIn("11111111-2222-3333-4444-555555555555", [u for u, _p in after])

    def test_non_finite_numbers_and_a_non_positive_density_are_refused(self):
        cases = (
            ({"models": ["Density"], "physical": {"Density": math.nan}}, "params.physical.Density", "finite"),
            ({"models": ["Density"], "physical": {"Density": math.inf}}, "params.physical.Density", "finite"),
            ({"models": ["Density"], "physical": {"Density": "1e400 kg/m^3"}}, "params.physical.Density", "finite"),
            ({"models": ["Density"], "physical": {"Density": 0}}, "params.physical.Density", "greater than 0"),
            ({"models": ["Density"], "physical": {"Density": "-1 g/cm^3"}}, "params.physical.Density",
             "greater than 0"),
            ({"models": ["Isotropic Linear Elastic"], "physical": {"PoissonRatio": math.nan}},
             "params.physical.PoissonRatio", "finite"),
            ({"models": ["Basic Rendering"], "appearance": {"Shininess": -math.inf}}, "params.appearance.Shininess",
             "finite"),
            ({"models": ["Basic Rendering"], "appearance": {"DiffuseColor": [math.nan, 0, 0]}},
             "params.appearance.DiffuseColor", "0 to 1"),
        )  # fmt: skip
        for params, path, hint in cases:
            with self.subTest(params=params):
                error = self.call_error("material.create", dict(params, path="Bad.FCMat"))
                self.assertEqual((error.code, error.details["path"]), (INVALID_PARAMS, path))
                self.assertIn(path.rsplit(".", 1)[1], error.message)
                self.assertIn(hint, error.message)
        self.assertEqual(tree(self.user_dir), [])
        # Other properties keep any finite value: a negative expansion coefficient is real (Invar, some ceramics).
        result = self.create("Odd.FCMat", models=["Thermal"], physical={"ThermalExpansionCoefficient": -1e-6})
        self.assertLess(result["physical"]["ThermalExpansionCoefficient"]["value"], 0)

    def test_a_comma_decimal_quantity_is_read(self):
        result = self.create("Comma.FCMat", models=["Density"], physical={"Density": "7,85 g/cm^3"})
        self.assertEqual(result["density"], {"value": 7850.0, "unit": "kg/m^3"})

    def test_more_bad_paths_are_refused_on_params_path(self):
        outside = tempfile.mkdtemp(prefix="maxfcagent-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        self.create("File.FCMat", models=["Density"], physical={"Density": 1})
        os.makedirs(self.card_file("real"))
        os.symlink(outside, self.card_file("real/link"))
        os.symlink(os.path.join(outside, "missing"), self.card_file("dangling"))
        os.symlink(os.path.join(outside, "missing.FCMat"), self.card_file("dangling.FCMat"))
        os.makedirs(self.card_file("Folder.FCMat"))
        files = tree(self.user_dir)
        for path, hint in (("real/link/Mine.FCMat", "symbolic link"), ("real/link/deeper/Mine.FCMat", "symbolic link"),
                           ("dangling/Mine.FCMat", "symbolic link"), ("dangling.FCMat", "symbolic link"),
                           ("File.FCMat/Mine.FCMat", "not a folder"), ("Folder.FCMat", "folder"),
                           ("a\x00b.FCMat", "NUL")):  # fmt: skip
            with self.subTest(path=path):
                error = self.call_error("material.create", {"path": path, "models": ["Density"], "overwrite": True})
                self.assertEqual((error.code, error.details["path"]), (INVALID_PARAMS, "params.path"))
                self.assertIn(hint, error.message)
        self.assertEqual(tree(self.user_dir), files)
        self.assertEqual(tree(outside), [])

    def test_a_created_card_is_assigned_and_its_density_gives_the_mass(self):
        card = self.create("Light.FCMat", models=["Density"], physical={"Density": 2000})
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube: 1000 mm^3
        self.doc.recompute()
        result = self.call("material.assign", {"objects": ["Box"], "uuid": card["uuid"]})
        self.assertEqual(result["material"]["library"], "User")
        mass = self.call("measure.mass", {"objects": ["Box"]})
        self.assertAlmostEqual(mass["mass"], 2.0)  # 1000 mm^3 at 2000 kg/m^3, in g
        self.assertEqual(mass["objects"][0]["material"], "Light")
        self.assertEqual(mass["objects"][0]["density"], 2000)


class EditTest(UserLibraryTestCase):
    def test_edit_values_and_description_keeps_the_uuid(self):
        steel = self.call("material.get", {"uuid": STEEL})
        card = self.create("Metal/MySteel.FCMat", base=STEEL)
        result = self.call("material.edit", {"uuid": card["uuid"], "physical": {"Density": "7.7 g/cm^3"},
                                             "appearance": {"DiffuseColor": [0.5, 0.5, 0.5, 1]},
                                             "description": "Edited steel"})  # fmt: skip
        self.assertEqual((result["uuid"], result["path"], result["library"]), (card["uuid"], card["path"], "User"))
        self.assertEqual(result["density"], {"value": 7700.0, "unit": "kg/m^3"})
        self.assertEqual(result["description"], "Edited steel")
        self.assertEqual(result["appearance"]["DiffuseColor"]["value"], [0.5, 0.5, 0.5, 1.0])
        # No other value changes: in particular, no empty property is written as 0.
        for name, value in steel["physical"].items():
            if name != "Density":
                self.assertEqual(result["physical"][name], value, name)
        self.assertEqual(set(result["physical"]), set(steel["physical"]))
        self.assertEqual(self.call("material.get", {"library": "User", "path": card["path"]}),
                         dict((k, v) for k, v in result.items() if k != "file"))  # fmt: skip
        self.assertEqual(tree(self.user_dir), ["Metal", "Metal/MySteel.FCMat"])

    def test_edit_by_path_adds_a_model(self):
        card = self.create("Plain.FCMat", models=["Density"], physical={"Density": 1000})
        result = self.call("material.edit", {"library": "User", "path": "Plain", "models": ["Basic Rendering"],
                                             "appearance": {"Shininess": 0.5}})  # fmt: skip
        self.assertEqual(result["uuid"], card["uuid"])
        self.assertEqual(result["appearance"]["Shininess"], {"type": "Float", "value": 0.5})
        self.assertEqual(result["density"]["value"], 1000.0)

    def test_a_system_card_is_never_modified(self):
        system_file = os.path.join(self.system_dir, STEEL_PATH)
        before = checksum(system_file)
        steel = self.call("material.get", {"uuid": STEEL})
        for params in ({"uuid": STEEL}, {"library": "System", "path": STEEL_PATH}):
            with self.subTest(params=params):
                error = self.call_error("material.edit", dict(params, physical={"Density": 1}))
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("System", error.message)
                self.assertIn("material.create", error.message)
                self.assertIn("base", error.message)
        self.assertEqual(checksum(system_file), before)
        self.assertEqual(self.call("material.get", {"uuid": STEEL}), steel)
        self.assertEqual(tree(self.user_dir), [])

    def test_bad_values_or_no_change_leave_the_card(self):
        card = self.create("Plain.FCMat", models=["Density"], physical={"Density": 1000})
        before = checksum(self.card_file("Plain.FCMat"))
        error = self.call_error("material.edit", {"uuid": card["uuid"], "physical": {"Density": "3 mm"}})
        self.assertEqual((error.code, error.details["path"]), (INVALID_PARAMS, "params.physical.Density"))
        error = self.call_error("material.edit", {"uuid": card["uuid"]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(checksum(self.card_file("Plain.FCMat")), before)
        self.assertEqual(self.call("material.get", {"uuid": card["uuid"]})["density"]["value"], 1000.0)

    def test_shapes_keep_the_old_values_until_reassigned_or_reopened(self):
        card = self.create("Live.FCMat", models=["Density"], physical={"Density": 100})
        self.box()
        self.call("material.assign", {"objects": ["Box"], "uuid": card["uuid"]})
        self.create("Live.FCMat", models=["Density"], physical={"Density": 200}, overwrite=True)
        self.assertEqual(self.density_of("Box"), 100.0)  # the open document keeps the values it loaded
        self.call("material.edit", {"uuid": card["uuid"], "physical": {"Density": 300}})
        self.assertEqual(self.density_of("Box"), 100.0)
        self.call("material.assign", {"objects": ["Box"], "uuid": card["uuid"]})
        self.assertEqual(self.density_of("Box"), 300.0)
        self.call("material.edit", {"uuid": card["uuid"], "physical": {"Density": 400}})
        folder = tempfile.mkdtemp(prefix="maxfcagent-doc-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.doc.saveAs(os.path.join(folder, "Live.FCStd"))
        App.closeDocument(self.doc_name)
        self.doc = App.openDocument(os.path.join(folder, "Live.FCStd"))
        self.doc_name = self.doc.Name
        self.assertEqual(self.density_of("Box"), 400.0)  # reopened: the card's current values

    def test_a_card_under_a_linked_folder_is_refused_naming_the_card(self):
        card = self.create("Dir/Linked.FCMat", models=["Density"], physical={"Density": 3})
        outside = tempfile.mkdtemp(prefix="maxfcagent-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        shutil.move(self.card_file("Dir"), os.path.join(outside, "Dir"))
        os.symlink(os.path.join(outside, "Dir"), self.card_file("Dir"))
        before = checksum(os.path.join(outside, "Dir", "Linked.FCMat"))
        error = self.call_error("material.edit", {"uuid": card["uuid"], "physical": {"Density": 4}})
        self.assertEqual((error.code, error.details["path"]), (INVALID_PARAMS, "params.uuid"))
        self.assertIn(card["uuid"], error.message)
        self.assertIn("Dir/Linked.FCMat", error.message)
        self.assertIn("symbolic link", error.message)
        self.assertEqual(checksum(os.path.join(outside, "Dir", "Linked.FCMat")), before)
        self.assertEqual(tree(outside), ["Dir", "Dir/Linked.FCMat"])

    def test_a_failed_edit_keeps_the_old_card(self):
        card = self.create("Plain.FCMat", models=["Density"], physical={"Density": 1000})
        before = checksum(self.card_file("Plain.FCMat"))
        with mock.patch("os.replace", side_effect=OSError("Read-only file system")):
            error = self.call_error("material.edit", {"uuid": card["uuid"], "physical": {"Density": 5}})
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertEqual(checksum(self.card_file("Plain.FCMat")), before)
        self.assertEqual(tree(self.user_dir), ["Plain.FCMat"])
        self.assertEqual(self.call("material.get", {"uuid": card["uuid"]})["density"]["value"], 1000.0)


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("material.create", "material create card user library"),
            ("material.edit", "material edit card values"),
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
