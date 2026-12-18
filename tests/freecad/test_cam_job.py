# SPDX-License-Identifier: LGPL-3.0-only
"""cam_common, cam.job_create, cam.stock, cam.setup_sheet, cam.job_info and cam.workplane (wave 4, T2)."""

import json
import os
import shutil
import sys
import tempfile
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent.errors import EXECUTION_ERROR, ToolError
from freecad.maxfcagent.tools import cam_common, cam_job

from _cam_support import CamTestCase, planted_user_shapes


def bbox(obj):
    box = obj.Shape.BoundBox
    return [[box.XMin, box.YMin, box.ZMin], [box.XMax, box.YMax, box.ZMax]]


class JobCreateTest(CamTestCase):
    def test_default_job_clones_the_model_with_stock_from_base_and_the_default_tool_controller(self):
        result, job = self.job_result, self.job
        self.assertEqual(result["verification"]["recompute"], "ok")
        clone = job.Model.Group[0]
        self.assertEqual(result["models"], [{"name": clone.Name, "label": "Model-Part", "original": "Part"}])
        self.assertEqual(clone.Objects[0].Name, "Part")
        self.assertEqual(result["stock"]["name"], job.Stock.Name)
        self.assertEqual((result["stock"]["type"], result["stock"]["encloses_model"]), ("from_base", True))
        self.assertEqual((result["stock"]["extent_neg"], result["stock"]["extent_pos"]), ([1, 1, 1], [1, 1, 1]))
        self.assertEqual(result["stock"]["bbox"], {"min": [-1, -1, -1], "max": [51, 51, 11]})
        tc = job.Tools.Group[0]
        self.assertEqual([t["name"] for t in result["tool_controllers"]], [tc.Name])
        self.assertEqual((result["tool_controllers"][0]["tool_number"], result["tool_controllers"][0]["tool"]["diameter"]),
                         (1, 5))  # fmt: skip
        self.assertEqual(result["setup_sheet"]["name"], job.SetupSheet.Name)
        self.assertEqual((result["operations"], result["workplanes"]), ([], []))

    def test_box_and_cylinder_stock_and_from_base_extents(self):
        cases = (
            ({"type": "box", "size": [60, 70, 15], "position": [-5, -10, -2]}, [[-5, -10, -2], [55, 60, 13]], True),
            ({"type": "box", "size": [20, 20, 20]}, [[0, 0, 0], [20, 20, 20]], False),
            ({"type": "cylinder", "radius": 40, "height": 12}, [[-15, -15, 0], [65, 65, 12]], True),
            ({"type": "from_base", "extent_neg": [2, 3, 0], "extent_pos": [4, 5, 6]}, [[-2, -3, 0], [54, 55, 16]], True),
        )
        for stock, box, encloses in cases:
            with self.subTest(stock=stock):
                result = self.call("cam.job_create", {"models": ["Part"], "stock": stock, "label": "Second"})
                job = self.doc.getObject(result["name"])
                self.assertEqual((job.Label, result["stock"]["type"]), (result["label"], stock["type"]))
                self.assertTrue(job.Label.startswith("Second"))  # FreeCAD numbers repeated labels
                self.assertVectorAlmostEqual(sum(bbox(job.Stock), []), sum(box, []))
                self.assertEqual(result["stock"]["encloses_model"], encloses)
        cylinder = self.call("cam.job_create", {"models": ["Part"], "stock": {"type": "cylinder", "radius": 5,
                                                                              "height": 30, "axis": "X"}})
        stock = self.doc.getObject(cylinder["name"]).Stock
        self.assertEqual((stock.Axis, stock.Radius.Value, stock.Height.Value), ("X", 5, 30))  # not reset to the model

    def test_template_sets_the_job_stock_and_setup_sheet(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-cam-template-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "job.json")
        template = {"Version": 1, "Desc": "from template", "Tolerance": "0.05",
                    "SetupSheet": {"SafeHeightOffset": "7 mm", "CoolantMode": "Mist"},
                    "Stock": {"version": 1, "create": "CreateBox", "length": "80 mm", "width": "60 mm",
                              "height": "12 mm"}}  # fmt: skip
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(template, handle)
        result = self.call("cam.job_create", {"models": ["Part"], "template": path})
        job = self.doc.getObject(result["name"])
        self.assertEqual((job.Description, job.GeometryTolerance.Value), ("from template", 0.05))
        self.assertEqual((job.SetupSheet.SafeHeightOffset.Value, job.SetupSheet.CoolantMode), (7, "Mist"))
        self.assertEqual((result["stock"]["type"], result["stock"]["size"]), ("box", [80, 60, 12]))
        explicit = self.call("cam.job_create", {"models": ["Part"], "template": path, "stock": {"type": "from_base"}})
        self.assertEqual(explicit["stock"]["type"], "from_base")
        self.assertEqual(len([o for o in self.doc.Objects if o.Name.startswith("Stock")]), 3)  # replaced one removed

    def test_job_create_and_its_template_run_no_post_outside_the_bundled_scripts(self):
        planted = tempfile.mkdtemp(prefix="maxfcagent-cam-macro-")
        self.addCleanup(shutil.rmtree, planted, True)
        marker = os.path.join(planted, "ran")
        code = "open(%r, 'a').write(__name__ + '\\n')\nPOST_TYPE = 'legacy'\n" % marker
        for name in ("grbl_post.py", "planted_post.py"):
            with open(os.path.join(planted, name), "w", encoding="utf-8") as handle:
                handle.write(code)
        template = os.path.join(planted, "job.json")
        with open(template, "w", encoding="utf-8") as handle:
            json.dump({"Version": 1, "Post": "grbl"}, handle)
        prefs = cam_common.cam_module("Path.Preferences")
        scripts = os.path.join(os.path.dirname(cam_common.cam_module("Path.Post.Processor").__file__), "scripts")
        with mock.patch.object(prefs, "searchPathsPost", lambda: [planted, scripts]), \
                mock.patch.object(prefs, "macroFilePath", lambda: planted), \
                mock.patch.object(prefs, "defaultPostProcessor", lambda: "grbl"), \
                mock.patch.object(sys, "path", [planted] + sys.path):  # fmt: skip
            plain = self.call("cam.job_create", {"models": ["Part"]})
            templated = self.call("cam.job_create", {"models": ["Part"], "template": template})
        self.assertFalse(os.path.exists(marker), "a planted post ran")
        for result in (plain, templated):
            job = self.doc.getObject(result["name"])
            self.assertEqual((result["post_processor"], job.Proxy.tooltipArgs != ""), ("grbl", True))
            self.assertNotIn("planted", job.getEnumerationsOfProperty("PostProcessor"))

    def test_job_create_and_its_template_never_open_a_user_shape(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-cam-template-")
        self.addCleanup(shutil.rmtree, folder, True)
        template = os.path.join(folder, "job.json")
        with open(template, "w", encoding="utf-8") as handle:
            json.dump({"Version": 1, "ToolController": [{"version": 1, "name": "TC: Templated", "nr": 2,
                       "tool": {"version": 2, "name": "Templated", "shape": "endmill.fcstd"}}]}, handle)  # fmt: skip
        with planted_user_shapes() as (user, opened):
            plain = self.call("cam.job_create", {"models": ["Part"]})
            templated = self.call("cam.job_create", {"models": ["Part"], "template": template})
        for result, label in ((plain, "TC: 5mm Endmill"), (templated, "TC: Templated")):
            (tc,) = self.doc.getObject(result["name"]).Tools.Group
            self.assertTrue(tc.Label.startswith(label), tc.Label)
            self.assertEqual((tc.Tool.ShapeID, tc.Tool.ShapeType), ("endmill", "Endmill"))
        self.assertEqual([path for path in opened if path.startswith(user)], [])
        self.assertIn(str(cam_common.bundled_assets_dir() / "Shape" / "endmill.fcstd"), opened)

    def test_a_post_outside_the_bundled_scripts_is_never_used_silently(self):
        planted = tempfile.mkdtemp(prefix="maxfcagent-cam-macro-")
        self.addCleanup(shutil.rmtree, planted, True)
        marker = os.path.join(planted, "ran")
        with open(os.path.join(planted, "mypost_post.py"), "w", encoding="utf-8") as handle:
            handle.write("open(%r, 'a').write(__name__ + '\\n')\nPOST_TYPE = 'legacy'\n" % marker)
        template = os.path.join(planted, "job.json")
        with open(template, "w", encoding="utf-8") as handle:
            json.dump({"Version": 1, "Post": "mypost"}, handle)
        prefs = cam_common.cam_module("Path.Preferences")
        scripts = cam_common.post_scripts_dir()
        with mock.patch.object(prefs, "searchPathsPost", lambda: [planted, scripts]), \
                mock.patch.object(prefs, "macroFilePath", lambda: planted), \
                mock.patch.object(sys, "path", [planted] + sys.path):  # fmt: skip
            with mock.patch.object(prefs, "defaultPostProcessor", lambda: "mypost"):
                reported = self.call("cam.job_create", {"models": ["Part"]})
            with mock.patch.object(prefs, "defaultPostProcessor", lambda: "grbl"):
                bundled = self.call("cam.job_create", {"models": ["Part"]})
                self.assertUnchanged("cam.job_create", {"models": ["Part"], "template": template}, "invalid_params",
                                     "params.template", ["Post", "mypost", "cam.post_list"])  # fmt: skip
        self.assertFalse(os.path.exists(marker), "a planted post ran")
        self.assertEqual(reported["post_processor"], "")
        (warning,) = reported["warnings"]
        for word in ("mypost", "defaultPostProcessor", "left empty", "cam.post"):
            self.assertIn(word, warning)
        self.assertEqual(bundled["post_processor"], "grbl")
        self.assertNotIn("warnings", bundled)

    def test_a_template_tool_shape_only_in_the_user_assets_is_refused(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-cam-template-")
        self.addCleanup(shutil.rmtree, folder, True)
        template = os.path.join(folder, "job.json")
        with open(template, "w", encoding="utf-8") as handle:
            json.dump({"Version": 1, "ToolController": [
                {"version": 1, "name": "TC: Bundled", "nr": 1, "tool": {"version": 2, "name": "B", "shape": "endmill.fcstd"}},
                {"version": 1, "name": "TC: Mine", "nr": 2, "tool": {"version": 2, "name": "Mine", "shape": "myshape.fcstd"}},
            ]}, handle)  # fmt: skip
        with planted_user_shapes() as (user, opened):
            shutil.copyfile(str(cam_common.bundled_assets_dir() / "Shape" / "endmill.fcstd"),
                            os.path.join(user, "Tools", "Shape", "myshape.fcstd"))  # fmt: skip
            del opened[:]
            self.assertUnchanged("cam.job_create", {"models": ["Part"], "template": template}, "invalid_params",
                                 "params.template", ["ToolController[1]", "myshape", "bundled"])  # fmt: skip
        self.assertEqual([path for path in opened if path.startswith(user)], [])

    def test_template_path_and_content_are_checked(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-cam-template-")
        self.addCleanup(shutil.rmtree, folder, True)

        def write(name, text):
            path = os.path.join(folder, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            return path

        machine = write("machine.json", json.dumps({"Version": 1, "Machine": "Mill"}))
        for template, words in (
            ("job.json", ["absolute"]),
            (write("job.txt", "{}"), [".json"]),
            (os.path.join(folder, "missing.json"), ["does not exist"]),
            (write("broken.json", "{"), ["not valid JSON"]),
            (write("old.json", json.dumps({"Version": 2})), ['"Version": 1']),
            (machine, ["Machine", "Mill"]),
        ):
            with self.subTest(template=template):
                self.assertUnchanged("cam.job_create", {"models": ["Part"], "template": template}, "invalid_params",
                                     "params.template", words)  # fmt: skip

    def test_bad_models_and_stock_name_the_field(self):
        self.doc.addObject("App::DocumentObjectGroup", "Folder")
        for params, code, path, words in (
            ({"models": ["Nope"]}, "bad_reference", "params.models[0]", ["Nope"]),
            ({"models": ["Part", "Part"]}, "invalid_params", "params.models[1]", ["twice"]),
            ({"models": ["Folder"]}, "invalid_params", "params.models[0]", ["shape"]),
            ({"models": []}, "invalid_params", "params.models", []),
            ({"models": ["Part"], "stock": {"type": "box", "radius": 3}}, "invalid_params", "params.stock.radius",
             ["box", "size"]),
            ({"models": ["Part"], "stock": {"type": "box", "size": [10, 0, 5]}}, "invalid_params", "params.stock.size",
             ["> 0"]),
            ({"models": ["Part"], "stock": {"type": "from_base", "extent_neg": [1, -1, 0]}}, "invalid_params",
             "params.stock.extent_neg", [">= 0"]),
            ({"models": ["Part"], "stock": {"type": "cylinder", "radius": -2}}, "invalid_params",
             "params.stock.radius", ["> 0"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("cam.job_create", params, code, path, words)

    def test_named_document_that_is_not_active_and_the_active_one_is_kept(self):
        other = App.newDocument("MaxFCAgentCamOther")
        self.addCleanup(App.closeDocument, other.Name)
        App.setActiveDocument(self.doc_name)
        other.addObject("Part::Box", "Box")
        other.recompute()
        result = self.call("cam.job_create", {"document": other.Name, "models": ["Box"]})
        self.assertIsNotNone(other.getObject(result["name"]))
        self.assertEqual(other.getObject(result["name"]).Model.Group[0].Objects[0].Name, "Box")
        self.assertEqual(App.ActiveDocument.Name, self.doc_name)

    def test_a_failure_after_the_job_exists_rolls_the_whole_job_back(self):
        def failing(params):
            cam_job.job_create(params)
            raise ToolError(EXECUTION_ERROR, "late failure")

        self.reg.register("test.cam_job_then_fail", "test only", {"type": "object"}, failing, mutating=True)
        self.assertUnchanged("test.cam_job_then_fail", {"models": ["Part"]}, EXECUTION_ERROR)


class StockTest(CamTestCase):
    def test_replaces_the_stock_and_removes_the_old_one(self):
        old = self.job.Stock.Name
        result = self.call("cam.stock", {"job": self.job.Label, "stock": {"type": "cylinder", "radius": 40}})
        self.assertIsNone(self.doc.getObject(old))
        self.assertEqual((result["job"], result["stock"]["name"]), (self.job.Name, self.job.Stock.Name))
        self.assertEqual((result["stock"]["type"], result["stock"]["radius"], result["stock"]["height"]),
                         ("cylinder", 40, 10))  # fmt: skip
        self.assertEqual(result["verification"]["recompute"], "ok")

    def test_unknown_job_lists_the_jobs(self):
        err = self.assertUnchanged("cam.stock", {"job": "Jb", "stock": {"type": "from_base"}}, "bad_reference",
                                   "params.job")  # fmt: skip
        self.assertIn(self.job.Name, err.details["options"])


class SetupSheetTest(CamTestCase):
    def test_sets_and_reads_back_the_defaults(self):
        params = {"vert_rapid": 600, "horiz_rapid": 3000, "safe_height_offset": 4, "clearance_height_offset": 8,
                  "step_down_expression": "OpToolDiameter / 2", "coolant_mode": "Flood",
                  "collision_avoidance": "Clearance Height"}  # fmt: skip
        result = self.call("cam.setup_sheet", params)
        sheet = self.job.SetupSheet
        self.assertAlmostEqual(sheet.VertRapid.getValueAs("mm/min").Value, 600)
        self.assertAlmostEqual(sheet.HorizRapid.Value, 50)  # mm/s
        self.assertEqual((sheet.SafeHeightOffset.Value, sheet.ClearanceHeightOffset.Value), (4, 8))
        self.assertEqual((sheet.StepDownExpression, sheet.CoolantMode), ("OpToolDiameter / 2", "Flood"))
        self.assertEqual(sheet.CollisionAvoidanceStrategy, "Clearance Height")
        for key, value in params.items():
            self.assertEqual(result["setup_sheet"][key], value)
        self.assertEqual(result["setup_sheet"]["final_depth_expression"], "OpFinalDepth")

    def test_bad_values_name_the_field(self):
        for params, path, words in (
            ({}, "params", ["cam.job_info"]),
            ({"coolant_mode": "Oil"}, "params.coolant_mode", ["Flood", "Mist"]),
            ({"collision_avoidance": "Fly"}, "params.collision_avoidance", ["Tool Shape"]),
            ({"safe_height_offset": -1}, "params.safe_height_offset", [">= 0"]),
            ({"vert_rapid": 0}, "params.vert_rapid", ["> 0"]),
            ({"start_depth_expression": " "}, "params.start_depth_expression", ["empty"]),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("cam.setup_sheet", params, "invalid_params", path, words)


class JobInfoTest(CamTestCase):
    def test_reports_the_job_read_only(self):
        self.call("cam.workplane", {"label": "Top", "face": {"object": "Part", "sub": self.face((0, 0, 1), 10)}})
        before = self.snapshot()
        info = self.call("cam.job_info", {})
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("verification", info)
        self.assertEqual((info["name"], info["models"][0]["original"]), (self.job.Name, "Part"))
        self.assertEqual([w["label"] for w in info["workplanes"]], ["Top"])
        self.assertEqual(info["fixtures"], ["G54"])
        self.assertEqual(info["tool_controllers"][0]["tool"]["shape"], "endmill")
        self.assertEqual(info["setup_sheet"]["coolant_modes"], ["None", "Flood", "Mist"])

    def test_without_a_job_or_with_two_the_error_says_what_to_do(self):
        self.call("cam.job_create", {"models": ["Part"]})
        err = self.assertUnchanged("cam.job_info", {}, "bad_reference", "params.job")
        self.assertEqual(len(err.details["options"]), 2)
        App.closeDocument(self.doc_name)
        self.doc_name = self.call("document.create", {"name": "MaxFCAgentEmpty"})["document"]
        self.doc = App.getDocument(self.doc_name)
        self.assertUnchanged("cam.job_info", {}, "bad_reference", "params.job", ["cam.job_create"])


class WorkplaneTest(CamTestCase):
    def test_on_a_face_of_the_original_model_it_attaches_to_the_clone(self):
        top = self.face((0, 0, 1), 10)
        result = self.call("cam.workplane", {"face": {"object": "Part", "sub": top}, "fixture": "G55"})
        plane = self.doc.getObject(result["name"])
        clone = self.job.Model.Group[0]
        self.assertEqual(plane.AttachmentSupport[0][0].Name, clone.Name)
        self.assertIn(plane, self.job.Workplanes.Group)
        self.assertEqual((result["attached_to"], result["fixture"]), ({"object": clone.Name, "sub": top}, "G55"))
        self.assertVectorAlmostEqual(result["placement"]["position"], list(self.shape(clone.Name).getElement(top).CenterOfMass))
        self.assertVectorAlmostEqual(list(plane.Placement.Rotation.multVec(App.Vector(0, 0, 1))), [0, 0, 1])

    def test_from_a_tool_axis_and_origin(self):
        result = self.call("cam.workplane", {"label": "Side", "origin": [50, 0, 5], "tool_axis": [1, 0, 0]})
        plane = self.doc.getObject(result["name"])
        self.assertEqual(plane.Label, "Side")
        self.assertVectorAlmostEqual(list(plane.Placement.Base), [50, 0, 5])
        self.assertVectorAlmostEqual(list(plane.Placement.Rotation.multVec(App.Vector(0, 0, 1))), [1, 0, 0])

    def test_bad_faces_axes_and_fixtures_name_the_field(self):
        self.doc.addObject("Part::Box", "Other")
        self.doc.recompute()
        for params, code, path, words in (
            ({"face": {"object": "Part", "sub": self.hole_wall()}}, "invalid_params", "params.face.sub", ["planar"]),
            ({"face": {"object": "Other", "sub": "Face1"}}, "bad_reference", "params.face.object", ["Part"]),
            ({"face": {"object": "Part", "sub": "Face99"}}, "bad_reference", "params.face.sub", []),
            ({"tool_axis": [0, 0, 0]}, "invalid_params", "params.tool_axis", []),
            ({"face": {"object": "Part", "sub": "Face1"}, "origin": [0, 0, 0]}, "invalid_params", "params.origin",
             ["face"]),
            ({"fixture": "G60"}, "invalid_params", "params.fixture", ["G54"]),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("cam.workplane", params, code, path, words)


class CamCommonTest(CamTestCase):
    def test_find_job_model_clone_and_clone_elements(self):
        self.assertEqual(cam_common.find_job(self.doc, self.job.Label), self.job)
        self.assertEqual(cam_common.find_job(self.doc), self.job)
        clone = self.job.Model.Group[0]
        self.assertEqual(cam_common.model_clone(self.job, "Part", "p"), clone)
        self.assertEqual(cam_common.model_clone(self.job, clone.Label, "p"), clone)
        self.assertEqual(cam_common.clone_element(self.job, {"object": "Part", "sub": "Edge3"}, "p"), (clone, "Edge3"))
        with self.assertRaises(ToolError) as cm:
            cam_common.clone_element(self.job, {"object": "Part", "sub": "Edge3"}, "params.base", ("Face",))
        self.assertEqual(cm.exception.details["path"], "params.base.sub")
        self.assertEqual(cam_common.tool_controller(self.job, None, "p"), self.job.Tools.Group[0])

    def test_every_bundled_bit_loads_without_writing_assets(self):
        bits = cam_common.bundled_bits()
        self.assertEqual(len(bits), 15)
        for name in bits:
            with self.subTest(bit=name):
                bit = cam_common.load_bundled_bit(name, "params.bit")
                obj = bit.attach_to_doc(doc=self.doc)
                self.assertFalse(obj.Shape.isNull())
        with self.assertRaises(ToolError) as cm:
            cam_common.load_bundled_bit("6mm_Endmil", "params.bit")
        self.assertIn("5mm_Endmill", cm.exception.message)

    def test_an_operation_with_moves_passes_and_a_near_empty_one_rolls_back(self):
        def profile(params):
            op = cam_common.create_operation(self.job, "Profile", "cam.test", "hint", label=params.get("label"))
            return {"name": op.Name, "path": cam_common.path_info(op)}

        def face_without_base(params):
            cam_common.create_operation(self.job, "MillFace", "cam.test", "Give the faces to mill as base.")
            return {}

        self.reg.register("test.cam_profile", "test only", {"type": "object"}, profile, mutating=True)
        self.reg.register("test.cam_face", "test only", {"type": "object"}, face_without_base, mutating=True)
        result = self.call("test.cam_profile", {"label": "Outline"})
        op = self.doc.getObject(result["name"])
        self.assertEqual((op.Label, op in self.job.Operations.Group), ("Outline", True))
        self.assertEqual(cam_common.operation(self.job, "Outline", "p"), op)
        self.assertGreater(result["path"]["moves"], 0)
        self.assertEqual(result["path"]["commands"], len(op.Path.Commands))
        err = self.assertUnchanged("test.cam_face", {}, EXECUTION_ERROR, None, ["cam.test", "no cutting moves",
                                                                                 "Give the faces"])  # fmt: skip
        self.assertIn("G0", err.message)
