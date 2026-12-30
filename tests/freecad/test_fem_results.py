# SPDX-License-Identifier: LGPL-3.0-only
"""fem.results, fem.result_values, fem.result_filter, fem.results_purge and fem.result_export (wave 10 T6, S8).

The results come from real CalculiX runs (the bundled ccx, L2) through fem.solve and fem.status, on the 100x10x10
steel beam of test_fem_solver: fixed at x = 0 (Face1), pulled along +x with 1000 N at x = 100 (Face2). So the stress
is F/A = 10 MPa and the end moves FL/EA = 1000 * 100 / (210000 * 100) = 0.00476 mm (CalculiX's units: mm, N, MPa).
The thermal case holds Face1 at 300 K and Face2 at 400 K: the temperature is linear along x."""

import csv
import math
import os
import shutil
import tempfile
import time
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent.tools import fem_results

from test_fem_solver import RUN_TIMEOUT, SolverTestCase

STRESS = 10.0  # MPa: 1000 N on 10 x 10 mm
STRETCH = 1000 * 100 / (210000 * 100)  # mm at x = 100
FILTER_KINDS = ("clip_region", "clip_scalar", "cut", "warp", "contours", "glyph", "data_along_line", "data_at_point",
                "calculator")  # fmt: skip


class ResultsTestCase(SolverTestCase):
    def solved(self, analysis_type="static", thermal=False, settings=None):
        """The result pipeline of a CalculiX run of the beam (fem.solve, fem.status)."""
        import ObjectsFem

        analysis = self.model()
        self.doc.getObject("Force").Force = "1000 N"
        if thermal:
            box = self.doc.getObject("Box")
            start = ObjectsFem.makeConstraintInitialTemperature(self.doc, "Start")
            start.InitialTemperature = "300 K"
            analysis.addObject(start)
            for name, face, kelvin in (("Cold", "Face1", "300 K"), ("Hot", "Face2", "400 K")):
                temperature = ObjectsFem.makeConstraintTemperature(self.doc, name)
                temperature.References = [(box, face)]
                temperature.Temperature = kelvin
                analysis.addObject(temperature)
        self.doc.recompute()
        params = {"kind": "calculix", "analysis_type": analysis_type}
        if settings:
            params["settings"] = settings
        self.solver_name = self.call("fem.solver", params)["name"]
        run = self.call("fem.solve", {"solver": self.solver_name})
        self.addCleanup(shutil.rmtree, run["working_dir"], True)
        deadline = time.monotonic() + RUN_TIMEOUT
        while True:
            status = self.call("fem.status", {"run": run["run"]})
            if status["state"] != "running":
                break
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        self.assertEqual(status["state"], "done", status)
        return status["results"][0]

    def read(self, tool, params):
        """A read tool: the document is unchanged and no undo step is made."""
        before = self.state()
        result = self.call(tool, params)
        self.assertEqual(self.state(), before, "%s changes nothing" % tool)
        return result

    def field(self, result, name, frame=0):
        return result["frames"][frame]["fields"][name]


class ReadTest(ResultsTestCase):
    def test_maxima_and_minima_of_each_field(self):
        pipeline = self.solved()
        result = self.read("fem.results", {})
        self.assertEqual((result["result"], result["type"]), (pipeline, "Fem::FemPostPipeline"))
        self.assertEqual((result["frame_type"], result["frame_unit"]), ("TimeStep", "s"))
        (frame,) = result["frames"]
        self.assertEqual(frame["index"], 1)
        self.assertGreater(frame["points"], 0)
        fields = frame["fields"]
        for name in ("Displacement", "Stress", "Strain", "von Mises Stress", "Major Principal Stress",
                     "Intermediate Principal Stress", "Minor Principal Stress", "Tresca Stress"):  # fmt: skip
            self.assertIn(name, fields)
        self.assertNotIn("Temperature", fields, "a static run has no temperature")
        displacement = fields["Displacement"]
        self.assertEqual(displacement["components"], 3)
        self.assertAlmostEqual(displacement["max"], STRETCH, delta=0.03 * STRETCH)
        self.assertAlmostEqual(displacement["max_at"][0], 100, places=6, msg="the loaded end moves most")
        self.assertEqual(displacement["min"], 0.0)
        self.assertAlmostEqual(displacement["min_at"][0], 0, places=6, msg="the fixed face does not move")
        x_min, x_max = displacement["x"]
        self.assertAlmostEqual(x_max, STRETCH, delta=0.03 * STRETCH)
        self.assertEqual(x_min, 0.0)
        mises = fields["von Mises Stress"]
        self.assertEqual(mises["components"], 1)
        self.assertTrue(0.6 * STRESS < mises["min"] < STRESS < mises["max"] < 1.1 * STRESS, mises)
        self.assertAlmostEqual(fields["Major Principal Stress"]["max"], STRESS, delta=0.1 * STRESS)
        stress = fields["Stress"]
        self.assertEqual(sorted(stress), ["components", "xx", "xy", "xz", "yy", "yz", "zz"])
        self.assertEqual(stress["components"], 6)
        self.assertAlmostEqual(stress["xx"][1], STRESS, delta=0.2 * STRESS)
        only = self.read("fem.results", {"result": pipeline, "fields": ["von Mises Stress"]})
        self.assertEqual(list(only["frames"][0]["fields"]), ["von Mises Stress"])
        self.assertEqual(only["frames"][0]["fields"]["von Mises Stress"], mises)

    def test_values_at_a_point_and_along_a_line(self):
        self.solved()
        end = self.read("fem.result_values", {"point": [100, 5, 5]})
        self.assertTrue(end["inside"])
        self.assertEqual(end["point"], [100, 5, 5])
        self.assertAlmostEqual(end["values"]["Displacement"][0], STRETCH, delta=0.03 * STRETCH)
        self.assertEqual(len(end["values"]["Stress"]), 6)
        middle = self.read("fem.result_values", {"point": [50, 5, 5], "fields": ["von Mises Stress"]})
        self.assertEqual(list(middle["values"]), ["von Mises Stress"])
        self.assertAlmostEqual(middle["values"]["von Mises Stress"], STRESS, delta=0.03 * STRESS)
        fixed = self.read("fem.result_values", {"point": [0, 5, 5]})
        self.assertEqual(fixed["values"]["Displacement"], [0.0, 0.0, 0.0])
        outside = self.read("fem.result_values", {"point": [500, 5, 5]})
        self.assertEqual((outside["inside"], outside["values"]), (False, None))
        line = self.read("fem.result_values", {"line": {"start": [0, 5, 5], "end": [100, 5, 5], "samples": 5},
                                               "fields": ["Displacement"]})  # fmt: skip
        samples = line["samples"]
        self.assertEqual([s["distance"] for s in samples], [0, 25, 50, 75, 100])
        self.assertEqual([s["point"] for s in samples], [[x, 5, 5] for x in (0, 25, 50, 75, 100)])
        for i, sample in enumerate(samples):
            self.assertTrue(sample["inside"])
            self.assertAlmostEqual(sample["values"]["Displacement"][0], STRETCH * i / 4, delta=0.03 * STRETCH)
        beyond = self.read("fem.result_values", {"line": {"start": [50, 5, 5], "end": [150, 5, 5], "samples": 3}})
        self.assertEqual([s["inside"] for s in beyond["samples"]], [True, True, False])
        self.assertIsNone(beyond["samples"][2]["values"])

    def test_temperature_of_a_thermomechanical_run(self):
        pipeline = self.solved("thermomech", thermal=True)
        temperature = self.field(self.read("fem.results", {"fields": ["Temperature", "Displacement"]}),
                                 "Temperature")  # fmt: skip
        self.assertAlmostEqual(temperature["min"], 300, places=3)
        self.assertAlmostEqual(temperature["max"], 400, places=3)
        self.assertAlmostEqual(temperature["min_at"][0], 0, places=6)
        self.assertAlmostEqual(temperature["max_at"][0], 100, places=6)
        line = self.read("fem.result_values", {"result": pipeline, "fields": ["Temperature"],
                                               "line": {"start": [0, 5, 5], "end": [100, 5, 5], "samples": 5}})
        for sample, kelvin in zip(line["samples"], (300, 325, 350, 375, 400)):
            self.assertAlmostEqual(sample["values"]["Temperature"], kelvin, delta=0.5)

    def test_each_frame_of_a_frequency_run(self):
        pipeline = self.solved("frequency", settings={"EigenmodesCount": 3})
        result = self.read("fem.results", {"fields": ["Displacement"]})
        frames = result["frames"]
        self.assertEqual([f["index"] for f in frames], [1, 2, 3])
        values = [f["value"] for f in frames]
        self.assertTrue(all(v > 0 for v in values) and values == sorted(values), values)
        for frame in frames:
            self.assertGreater(frame["fields"]["Displacement"]["max"], 0)
            self.assertEqual(frame["fields"]["Displacement"]["min"], 0.0, "the fixed face")
        second = self.read("fem.results", {"frame": 2, "fields": ["Displacement"]})
        self.assertEqual(second["frames"], [frames[1]])
        at = self.read("fem.result_values", {"result": pipeline, "frame": 3, "point": [100, 5, 5]})
        self.assertEqual((at["frame"], at["frame_value"]), (3, values[2]))
        self.assertGreater(math.dist(at["values"]["Displacement"], [0, 0, 0]), 0)
        warp = self.call("fem.result_filter", {"kind": "warp", "settings": {"Vector": "Displacement",
                                                                     "Factor": 0.0}})["name"]  # unmoved
        (current,) = self.read("fem.results", {"result": warp, "fields": ["Displacement"]})["frames"]
        self.assertEqual((current["index"], current["value"]), (1, values[0]), "a filter holds the current frame")
        self.assertEqual(current["fields"], frames[0]["fields"])
        self.refused("fem.results", {"result": warp, "frame": 2}, "invalid_params", "params.frame")

    def test_read_refusals(self):
        self.refused("fem.results", {}, "invalid_params", "params.result")
        pipeline = self.solved()
        for tool, params, code, path in (
            ("fem.results", {"result": "Box"}, "bad_reference", "params.result"),
            ("fem.results", {"result": "Nope"}, "bad_reference", "params.result"),
            ("fem.results", {"frame": 2}, "invalid_params", "params.frame"),
            ("fem.results", {"frame": 0}, "invalid_params", "params.frame"),
            ("fem.results", {"fields": ["Temperature"]}, "invalid_params", "params.fields[0]"),
            ("fem.result_values", {}, "invalid_params", "params"),
            ("fem.result_values", {"point": [0, 0, 0], "line": {"start": [0, 0, 0], "end": [1, 0, 0]}},
             "invalid_params", "params"),
            ("fem.result_values", {"point": [0, 0]}, "invalid_params", "params.point"),
            ("fem.result_values", {"line": {"start": [0, 0, 0], "end": [0, 0, 0]}}, "invalid_params",
             "params.line.end"),
            ("fem.result_values", {"line": {"start": [0, 0, 0], "end": [1, 0, 0], "samples": 1}}, "invalid_params",
             "params.line.samples"),
            ("fem.result_values", {"line": {"start": [0, 0, 0], "end": [1, 0, 0], "samples": 100001}},
             "invalid_params", "params.line.samples"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, code, path)
        second = self.doc.addObject("Fem::FemPostPipeline", "Other")
        self.doc.recompute()
        err = self.refused("fem.results", {}, "invalid_params", "params.result")
        self.assertEqual(err.details["options"], [pipeline, second.Name])
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-export-")
        self.addCleanup(shutil.rmtree, folder, True)
        for tool, params in (("fem.result_values", {"point": [0, 0, 0]}),
                             ("fem.result_export", {"path": os.path.join(folder, "empty.csv")})):  # fmt: skip
            with self.subTest(tool=tool):
                err = self.refused(tool, dict(params, result=second.Name), "invalid_params", "params.result")
                self.assertIn("no data", err.message)
        self.assertEqual(os.listdir(folder), [])


class FilterTest(ResultsTestCase):
    def filtered(self, params):
        """fem.result_filter, one undo step; its result."""
        result = self.create("fem.result_filter", params)
        self.assertEqual(result["kind"], params["kind"])
        return result

    def test_each_filter_kind(self):
        pipeline = self.solved("thermomech", thermal=True)
        self.doc.getObject(pipeline).Mode = "Parallel"  # each filter reads the pipeline itself
        self.doc.recompute()
        plane = {"type": "plane", "settings": {"PlaneOrigin": [50, 0, 0], "PlaneNormal": [1, 0, 0]}}

        clip = self.filtered({"kind": "clip_region", "function": plane, "settings": {"CutCells": True}})
        self.assertEqual((clip["type"], clip["pipeline"], clip["input"]), ("Fem::FemPostClipFilter", pipeline,
                                                                           pipeline))  # fmt: skip
        self.assertEqual(clip["function"]["type"], "Fem::FemPostPlaneFunction")
        self.assertEqual(clip["function"]["settings"]["PlaneNormal"], [1, 0, 0])
        self.assertEqual(clip["settings"]["CutCells"], True)
        temperature = self.field(self.read("fem.results", {"result": clip["name"]}), "Temperature")
        self.assertAlmostEqual(temperature["min"], 350, delta=0.5, msg="only x >= 50 is kept")
        self.assertAlmostEqual(temperature["max"], 400, places=3)

        scalar = self.filtered({"kind": "clip_scalar", "settings": {"Scalars": "Temperature", "Value": 375.0}})
        temperature = self.field(self.read("fem.results", {"result": scalar["name"]}), "Temperature")
        self.assertGreaterEqual(temperature["min"], 375 - 1e-6)

        cut = self.filtered({"kind": "cut", "function": dict(plane, type="plane")})
        self.assertEqual(cut["type"], "Fem::FemPostCutFilter")
        temperature = self.field(self.read("fem.results", {"result": cut["name"]}), "Temperature")
        self.assertAlmostEqual(temperature["min"], 350, delta=0.5)
        self.assertAlmostEqual(temperature["max"], 350, delta=0.5, msg="the cut is the plane x = 50")

        warp = self.filtered({"kind": "warp", "settings": {"Vector": "Displacement", "Factor": 0.0}})
        self.assertEqual(warp["settings"], {"Vector": "Displacement", "Factor": 0.0})
        self.assertEqual(warp["points"], self.read("fem.results", {})["frames"][0]["points"])

        contours = self.filtered({"kind": "contours", "settings": {"Field": "Temperature", "NumberOfContours": 3}})
        temperature = self.field(self.read("fem.results", {"result": contours["name"]}), "Temperature")
        self.assertGreater(contours["points"], 0)
        self.assertTrue(300 - 1e-6 <= temperature["min"] < temperature["max"] <= 400 + 1e-6, temperature)

        glyph = self.filtered({"kind": "glyph", "settings": {"OrientationData": "Displacement", "Glyph": "Cone"}})
        self.assertEqual((glyph["type"], glyph["settings"]["Glyph"]), ("Fem::PostFilterPython", "Cone"))
        self.assertGreater(glyph["points"], 0)

        line = self.filtered({"kind": "data_along_line", "settings": {"Point1": [0, 5, 5], "Point2": [100, 5, 5],
                                                                      "Resolution": 4}})  # fmt: skip
        self.assertEqual([s["distance"] for s in line["samples"]], [0, 25, 50, 75, 100])
        for sample, kelvin in zip(line["samples"], (300, 325, 350, 375, 400)):
            self.assertAlmostEqual(sample["values"]["Temperature"], kelvin, delta=0.5)

        point = self.filtered({"kind": "data_at_point", "settings": {"Center": [100, 5, 5]}})
        self.assertTrue(point["inside"])
        self.assertAlmostEqual(point["values"]["Temperature"], 400, places=3)

        calculator = self.filtered({"kind": "calculator", "settings": {"Function": "Temperature - 273.15",
                                                                       "FieldName": "Celsius"}})  # fmt: skip
        celsius = self.field(self.read("fem.results", {"result": calculator["name"]}), "Celsius")
        self.assertAlmostEqual(celsius["min"], 26.85, places=3)
        self.assertAlmostEqual(celsius["max"], 126.85, places=3)

        group = self.doc.getObject(pipeline).Group
        self.assertEqual(sorted(o.TypeId for o in group if o.TypeId.endswith("FunctionProvider")),
                         ["Fem::FemPostFunctionProvider"], "the functions share one provider")  # fmt: skip

    def test_a_serial_pipeline_chains_its_filters(self):
        pipeline = self.solved("thermomech", thermal=True)
        self.assertEqual(self.doc.getObject(pipeline).Mode, "Serial")
        first = self.filtered({"kind": "clip_scalar", "name": "Hot half", "settings": {"Scalars": "Temperature",
                                                                                      "Value": 350.0}})
        self.assertEqual((first["label"], first["input"]), ("Hot half", pipeline))
        second = self.filtered({"kind": "data_at_point", "settings": {"Center": [10, 5, 5]}})
        self.assertEqual(second["input"], first["name"])
        self.assertFalse(second["inside"], "x = 10 was clipped away by the first filter")

    def test_filter_refusals_leave_the_document_unchanged(self):
        pipeline = self.solved()
        plane = {"type": "plane", "settings": {"PlaneOrigin": [50, 0, 0], "PlaneNormal": [1, 0, 0]}}
        for params, code, path in (
            ({"kind": "warp", "pipeline": "Box"}, "bad_reference", "params.pipeline"),
            ({"kind": "clip_region"}, "invalid_params", "params.function"),
            ({"kind": "cut"}, "invalid_params", "params.function"),
            ({"kind": "warp", "function": plane}, "invalid_params", "params.function"),
            ({"kind": "warp", "settings": {"Nope": 1}}, "invalid_params", "params.settings.Nope"),
            ({"kind": "warp", "settings": {"Vector": "Temperature"}}, "invalid_params", "params.settings.Vector"),
            ({"kind": "warp", "settings": {"Factor": "big"}}, "invalid_params", "params.settings.Factor"),
            ({"kind": "warp", "settings": {"Frame": 1.0}}, "invalid_params", "params.settings.Frame"),
            ({"kind": "clip_region", "function": plane, "settings": {"Function": "Box"}}, "invalid_params",
             "params.settings.Function"),
            ({"kind": "clip_region", "function": {"type": "plane", "settings": {"PlaneNormal": [1, 0]}}},
             "invalid_params", "params.function.settings.PlaneNormal"),
            ({"kind": "clip_region", "function": {"type": "sphere", "settings": {"SphereRadius": 5}}},
             "invalid_params", "params.function.settings.SphereRadius"),
            ({"kind": "clip_scalar", "settings": {"Scalars": "von Mises Stress", "Value": 1e9}}, "invalid_params",
             "params.settings.Value"),
            ({"kind": "data_along_line", "settings": {"Resolution": 1.5}}, "invalid_params",
             "params.settings.Resolution"),
            ({"kind": "calculator", "settings": {"Function": "Temperature * 2", "FieldName": "Double"}},
             "execution_error", "params.settings.Function"),
            ({"kind": "calculator", "settings": {"Function": "mag(Displacement) +"}}, "execution_error",
             "params.settings.Function"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.result_filter", params, code, path)
        self.assertEqual(self.doc.getObject(pipeline).Group, [])


class FakePostView:
    """What 26.3's view of a post object does (seen in its GUI): an outline offers no field, a new field brings its own
    components, and a value that is not offered raises ValueError. The 3D view has one legend: the last view changed
    writes its range there (``legend``)."""

    legend = None

    COMPONENTS = {"Displacement": ["Magnitude", "X", "Y", "Z"], "von Mises Stress": ["Not a vector"]}

    def __init__(self, mode="Outline"):
        self.values = {"DisplayMode": mode, "Field": "None", "Component": "Not a vector"}

    def getEnumerationsOfProperty(self, name):
        if name == "Field":
            return ["None"] + (list(self.COMPONENTS) if self.values["DisplayMode"] != "Outline" else [])
        return self.COMPONENTS.get(self.values["Field"], ["Not a vector"])

    def __getattr__(self, name):
        return self.values[name]

    def __setattr__(self, name, value):
        if name == "values":
            return super().__setattr__(name, value)
        if name != "DisplayMode" and value not in self.getEnumerationsOfProperty(name):
            raise ValueError(value)
        self.values[name] = value
        FakePostView.legend = self
        if name == "Field":
            self.values["Component"] = self.getEnumerationsOfProperty("Component")[0]
        elif name == "DisplayMode" and value == "Outline":
            self.values.update(Field="None", Component="Not a vector")


class ShowTest(ResultsTestCase):
    def views(self, **modes):
        views = {name: FakePostView(mode) for name, mode in modes.items()}
        for patch in (mock.patch.object(App, "GuiUp", 1),
                      mock.patch.object(fem_results, "_view_object", lambda obj: views[obj.Name])):
            patch.start()
            self.addCleanup(patch.stop)
        return views

    def test_shows_a_field_and_hides_the_model_and_mesh_that_cover_it(self):
        pipeline = self.solved()
        self.doc.addObject("Part::Box", "Other")
        view = self.views(**{pipeline: "Surface with Edges"})[pipeline]
        self.doc.getObject(pipeline).Visibility = False
        result = self.create("fem.show_result", {"field": "von Mises Stress"})
        self.assertEqual({k: result[k] for k in ("result", "field", "component", "display_mode")}, {
            "result": pipeline, "field": "von Mises Stress", "component": None, "display_mode": "Surface with Edges"})
        self.assertEqual((view.Field, sorted(result["hidden"])), ("von Mises Stress", ["Box", "Mesh"]))
        self.assertEqual([self.doc.getObject(n).Visibility for n in (pipeline, "Box", "Mesh", "Other")],
                         [True, False, False, True])
        again = self.call("fem.show_result", {"field": "Displacement", "component": "Z"})
        self.assertEqual((view.Field, view.Component, again["component"], again["hidden"]),
                         ("Displacement", "Z", "Z", []))
        self.assertEqual(self.call("fem.show_result", {"field": "Displacement"})["component"], "Magnitude")

    def test_a_filter_is_shown_with_its_pipeline_as_an_outline(self):
        pipeline = self.solved()
        warp = self.call("fem.result_filter", {"kind": "warp"})["name"]
        views = self.views(**{pipeline: "Surface", warp: "Outline"})
        result = self.call("fem.show_result", {"result": warp, "field": "Displacement"})
        self.assertEqual((result["result"], result["display_mode"], result["outlined"]), (warp, "Surface", [pipeline]))
        self.assertEqual((views[warp].Field, views[pipeline].DisplayMode), ("Displacement", "Outline"))
        self.assertTrue(self.doc.getObject(pipeline).Visibility, "hiding it would hide its filters")
        self.assertIs(FakePostView.legend, views[warp], "the legend is that of the filter shown")

    def test_refusals_change_nothing(self):
        pipeline = self.solved()
        before = self.state()
        error = self.call_error("fem.show_result", {"field": "Displacement"})
        self.assertEqual(error.code, "gui_required")
        self.views(**{pipeline: "Surface"})
        for params, path, options in (
            ({"field": "von Mises"}, "params.field", "von Mises Stress"),
            ({"field": "Displacement", "component": "XX"}, "params.component", "Magnitude, X, Y, Z"),
            ({"field": "von Mises Stress", "component": "X"}, "params.component", "no components"),
        ):  # fmt: skip
            with self.subTest(params=params):
                error = self.call_error("fem.show_result", params)
                self.assertEqual((error.code, error.details["path"]), ("invalid_params", path))
                self.assertIn(options, error.message)
        self.assertEqual(self.state(), before)


class PurgeAndExportTest(ResultsTestCase):
    def test_purge_removes_results_and_post_objects_in_one_undo_step(self):
        pipeline = self.solved()
        solver = self.doc.getObject(self.solver_name)
        output = [o.Name for o in solver.Results if o.TypeId == "App::TextDocument"]
        self.call("fem.result_filter", {"kind": "clip_region", "function": {"type": "sphere", "settings": {
            "SphereCenter": [100, 5, 5], "SphereRadius": "20 mm"}}})  # fmt: skip
        post = sorted(o.Name for o in self.doc.Objects if o.isDerivedFrom("Fem::FemPostObject")
                      or o.isDerivedFrom("Fem::FemPostFunction") or o.isDerivedFrom("Fem::FemPostFunctionProvider"))
        before = self.snapshot()
        result = self.create("fem.results_purge", {})
        self.assertEqual(result["analysis"], self.analysis_name)
        self.assertEqual(result["removed"], sorted(post + output))
        self.assertIn(pipeline, result["removed"])
        self.doc.recompute()
        names = {o.Name for o in self.doc.Objects}
        self.assertFalse(names & set(result["removed"]), "every result and post object is gone")
        self.assertEqual(solver.Results, [])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before[0])
        self.assertGreater(self.doc.getObject(pipeline).Data.GetNumberOfPoints(), 0, "undo brings the data back")
        self.doc.redo()
        self.assertEqual(self.call("fem.results_purge", {})["removed"], [], "nothing left to purge")

    def export(self, params):
        before = self.state()
        result = self.call("fem.result_export", params)
        self.assertEqual(self.state(), before, "an export changes nothing in the document")
        return result

    def test_export_csv_and_vtk_through_the_safe_write_rules(self):
        from vtkmodules.vtkIOLegacy import vtkDataSetReader

        pipeline = self.solved()
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-export-")
        self.addCleanup(shutil.rmtree, folder, True)
        summary = self.read("fem.results", {})["frames"][0]

        path = os.path.join(folder, "beam.csv")
        result = self.export({"path": path, "fields": ["Displacement", "von Mises Stress"]})
        self.assertEqual((result["path"], result["format"], result["points"], result["result"]),
                         (path, "csv", summary["points"], pipeline))  # fmt: skip
        self.assertEqual(result["bytes"], os.path.getsize(path))
        with open(path, newline="", encoding="utf-8") as table:
            rows = list(csv.reader(table))
        self.assertEqual(rows[0], ["point", "x", "y", "z", "Displacement_x", "Displacement_y", "Displacement_z",
                                   "von Mises Stress"])  # fmt: skip
        self.assertEqual(len(rows) - 1, summary["points"])
        self.assertAlmostEqual(max(float(r[4]) for r in rows[1:]), summary["fields"]["Displacement"]["x"][1])
        self.assertAlmostEqual(max(float(r[7]) for r in rows[1:]), summary["fields"]["von Mises Stress"]["max"])

        vtk = os.path.join(folder, "beam.vtk")
        result = self.export({"path": vtk})
        self.assertEqual((result["format"], result["points"]), ("vtk", summary["points"]))
        reader = vtkDataSetReader()
        reader.SetFileName(vtk)
        reader.Update()
        data = reader.GetOutput()
        self.assertEqual(data.GetNumberOfPoints(), summary["points"])
        self.assertAlmostEqual(data.GetPointData().GetArray("von Mises Stress").GetRange()[1],
                               summary["fields"]["von Mises Stress"]["max"], places=5)  # fmt: skip

        with open(path, encoding="utf-8") as kept:
            content = kept.read()
        for params, path_field in (
            ({"path": "beam.csv"}, "params.path"),
            ({"path": os.path.join(folder, "beam.txt")}, "params.path"),
            ({"path": path}, "params.path"),
            ({"path": os.path.join(folder, "missing", "beam.csv")}, "params.path"),
            ({"path": os.path.join(folder, "x.csv"), "fields": ["Temperature"]}, "params.fields[0]"),
            ({"path": os.path.join(folder, "x.csv"), "frame": 2}, "params.frame"),
            ({"path": os.path.join(folder, "x.vtk"), "fields": ["Displacement"]}, "params.fields"),
        ):  # fmt: skip
            with self.subTest(params=params):
                before = sorted(os.listdir(folder))
                self.refused("fem.result_export", params, "invalid_params", path_field)
                self.assertEqual(sorted(os.listdir(folder)), before, "nothing is written")
        with open(path, encoding="utf-8") as kept:
            self.assertEqual(kept.read(), content, "an existing file is kept without overwrite")
        again = self.export({"path": path, "overwrite": True, "fields": ["von Mises Stress"]})
        with open(path, newline="", encoding="utf-8") as table:
            self.assertEqual(next(csv.reader(table)), ["point", "x", "y", "z", "von Mises Stress"])
        self.assertEqual(again["bytes"], os.path.getsize(path))

    def test_export_of_a_filter(self):
        self.solved()
        clip = self.call("fem.result_filter", {"kind": "clip_region", "function": {"type": "box", "settings": {
            "BoxCenter": [100, 5, 5], "BoxLength": "40 mm", "BoxWidth": "40 mm", "BoxHeight": "40 mm"}},
            "settings": {"InsideOut": True}})  # fmt: skip
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-export-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "end.csv")
        result = self.export({"path": path, "result": clip["name"], "fields": ["Displacement"]})
        self.assertEqual(result["points"], clip["points"])
        with open(path, newline="", encoding="utf-8") as table:
            rows = list(csv.reader(table))[1:]
        self.assertEqual(len(rows), clip["points"])
        self.assertTrue(all(float(r[1]) >= 80 - 1e-6 for r in rows), "only the clipped end")
