# SPDX-License-Identifier: LGPL-3.0-only
"""fem.solver, fem.equation, fem.solvers and fem.write_input (wave 10 T4, S2, S6): solver objects with their
settings, Elmer equations, the solver programs found, and each solver's input written into its own directory under
the system temp dir, without running it. A missing program is the S2 error with the document unchanged; a present
one is run (L4: tests never skip)."""

# Audited: runs the solver commands the tool prepared, no shell; "/tmp" is a setting the tool refuses, nothing is
# written there (added nosec B108 B404 B603)
import glob
import os
import re
import shutil
import subprocess  # nosec B404
import tempfile

import FreeCAD as App

from freecad.maxfcagent import executor
from freecad.maxfcagent.tools import fem_common as fc
from freecad.maxfcagent.tools import fem_solver

from test_fem_analysis import STEEL, FemTestCase

ROOT = "User parameter:BaseApp"
EQUATIONS = {"deformation": "Deformation", "elasticity": "Elasticity", "electric_force": "Electricforce",
             "electrostatic": "Electrostatic", "flow": "Flow", "flux": "Flux", "heat": "Heat",
             "magnetodynamic": "Magnetodynamic", "magnetodynamic_2d": "Magnetodynamic2D",
             "static_current": "StaticCurrent"}  # fmt: skip
RUN_TIMEOUT = 300  # seconds for a solver run on the 100x10x10 test beam


def tree(group, path=ROOT):
    """Every parameter group under ``group`` with its entries, to prove a call wrote no preference."""
    found = {path: sorted(map(repr, group.GetContents() or []))}
    for name in group.GetGroups():
        found.update(tree(group.GetGroup(name), path + "/" + name))
    return found


def solver_dirs(kind):
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "maxfcagent-fem-%s-*" % kind)))


class SolverTestCase(FemTestCase):
    def state(self):
        """FemTestCase's state plus every solver's settings and working directory."""
        found, undo = super().state()
        for obj in self.doc.Objects:
            if obj.isDerivedFrom("Fem::FemSolverObjectPython"):
                found.append([obj.Name] + [repr(getattr(obj, p)) for p in sorted(obj.PropertiesList)
                                           if p not in ("Proxy", "Tool")])  # fmt: skip
        return found, undo

    def refused_without_files(self, tool, params, code, path, kind):
        before = solver_dirs(kind)
        err = self.refused(tool, params, code, path)
        self.assertEqual(solver_dirs(kind), before, "a refused call leaves no working directory")
        return err

    def model(self):
        """A meshed 100x10x10 steel beam, fixed at one end with a force at the other, in an analysis."""
        import ObjectsFem

        from femmesh.gmshtools import GmshTools

        box = self.box()
        self.analysis_name = self.analysis()
        analysis = self.doc.getObject(self.analysis_name)
        self.call("fem.material", {"kind": "solid", "uuid": STEEL})
        fixed = ObjectsFem.makeConstraintFixed(self.doc, "Fixed")
        fixed.References = [(box, "Face1")]
        force = ObjectsFem.makeConstraintForce(self.doc, "Force")
        force.References = [(box, "Face2")]
        force.Force = 1000
        mesh = ObjectsFem.makeMeshGmsh(self.doc, "Mesh")
        mesh.Shape = box
        mesh.CharacteristicLengthMax = 10
        for obj in (fixed, force, mesh):
            analysis.addObject(obj)
        self.doc.recompute()
        mesh.WorkingDirectory = tempfile.mkdtemp(prefix="maxfcagent-test-gmsh-")
        self.addCleanup(shutil.rmtree, mesh.WorkingDirectory, True)
        self.assertIsNone(GmshTools(mesh).create_mesh())
        self.assertGreater(mesh.FemMesh.VolumeCount, 0)
        return analysis

    def written(self, result):
        self.addCleanup(shutil.rmtree, result["working_dir"], True)
        return result


class SolverTest(SolverTestCase):
    def test_each_solver_with_its_analysis_type(self):
        name = self.analysis()
        for kind, analysis_type, fem_type in (("calculix", "frequency", "Fem::SolverCalculiX"),
                                              ("z88", "test", "Fem::SolverZ88"),
                                              ("mystran", "static", "Fem::SolverMystran")):  # fmt: skip
            with self.subTest(kind=kind):
                result = self.create("fem.solver", {"kind": kind, "analysis_type": analysis_type})
                obj = self.obj(result)
                self.assertEqual((result["kind"], result["fem_type"], result["analysis"], result["analysis_type"]),
                                 (kind, fem_type, name, analysis_type))  # fmt: skip
                self.assertEqual(obj.AnalysisType, analysis_type)
                self.assertIn(obj, self.doc.getObject(name).Group)
        result = self.create("fem.solver", {"kind": "elmer", "name": "Thermal", "settings": {
            "SimulationType": "Transient", "TimestepIntervals": [10], "TimestepSizes": [0.5]}})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["fem_type"], result["label"], result["analysis_type"]), ("Fem::SolverElmer",
                                                                                          "Thermal", None))
        self.assertEqual((obj.SimulationType, list(obj.TimestepIntervals), list(obj.TimestepSizes)),
                         ("Transient", [10], [0.5]))  # fmt: skip
        self.assertEqual(result["settings"], {"SimulationType": "Transient", "TimestepIntervals": [10],
                                              "TimestepSizes": [0.5]})  # fmt: skip

    def test_settings_of_each_property_type(self):
        self.analysis()
        result = self.create("fem.solver", {"kind": "calculix", "analysis_type": "buckling", "settings": {
            "BucklingFactors": 3, "GeometricalNonlinearity": True, "BucklingAccuracy": 0.02,
            "MatrixSolverType": "spooles", "EigenmodeHighLimit": "500 Hz", "TimePeriod": "2 s",
            "IterationsControlParameterIter": "4,8,9,16,10,4,,5,,"}})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((obj.AnalysisType, obj.BucklingFactors, obj.GeometricalNonlinearity, obj.BucklingAccuracy,
                          obj.MatrixSolverType), ("buckling", 3, True, 0.02, "spooles"))  # fmt: skip
        self.assertEqual((obj.EigenmodeHighLimit.getValueAs("Hz"), obj.TimePeriod.getValueAs("s")), (500, 2))
        settings = result["settings"]
        self.assertEqual(App.Units.Quantity(settings["EigenmodeHighLimit"]).getValueAs("Hz"), 500)
        self.assertEqual((settings["BucklingFactors"], settings["MatrixSolverType"]), (3, "spooles"))
        z88 = self.obj(self.create("fem.solver", {"kind": "z88", "settings": {"SolverType": "sorcg",
                                                                              "ResidualLimit": 1e-6}}))
        self.assertEqual((z88.SolverType, z88.ResidualLimit), ("sorcg", 1e-6))

    def test_refusals_leave_the_document_unchanged(self):
        self.refused("fem.solver", {"kind": "calculix"}, "invalid_params", "params.analysis")
        self.analysis()
        for params, path in (
            ({"kind": "ccxtools"}, "params.kind"),
            ({"kind": "calculix", "analysis_type": "modal"}, "params.analysis_type"),
            ({"kind": "elmer", "analysis_type": "static"}, "params.analysis_type"),
            ({"kind": "calculix", "settings": {"Eigenmodes": 3}}, "params.settings.Eigenmodes"),
            ({"kind": "calculix", "settings": {"WorkingDirectory": "/tmp"}},  # nosec B108
             "params.settings.WorkingDirectory"),
            ({"kind": "calculix", "settings": {"Label": "x"}}, "params.settings.Label"),
            ({"kind": "calculix", "settings": {"AnalysisType": "static"}}, "params.settings.AnalysisType"),
            ({"kind": "calculix", "settings": {"MatrixSolverType": "mumps"}}, "params.settings.MatrixSolverType"),
            ({"kind": "calculix", "settings": {"GeometricalNonlinearity": 1}},
             "params.settings.GeometricalNonlinearity"),
            ({"kind": "calculix", "settings": {"EigenmodesCount": 2.5}}, "params.settings.EigenmodesCount"),
            ({"kind": "calculix", "settings": {"EigenmodesCount": 1000}}, "params.settings.EigenmodesCount"),
            ({"kind": "calculix", "settings": {"EigenmodeHighLimit": 500}}, "params.settings.EigenmodeHighLimit"),
            ({"kind": "calculix", "settings": {"EigenmodeHighLimit": "2 s"}}, "params.settings.EigenmodeHighLimit"),
            ({"kind": "calculix", "settings": {"EigenmodeHighLimit": "2 Hz 1 kg"}},
             "params.settings.EigenmodeHighLimit"),
            ({"kind": "calculix", "settings": {"IterationsControlParameterIter": 4}},
             "params.settings.IterationsControlParameterIter"),
            ({"kind": "elmer", "settings": {"TimestepSizes": ["a"]}}, "params.settings.TimestepSizes"),
            ({"kind": "elmer", "settings": {"TimestepIntervals": [0.5]}}, "params.settings.TimestepIntervals"),
            ({"kind": "z88", "settings": {"ResidualLimit": "x"}}, "params.settings.ResidualLimit"),
            ({"kind": "z88", "analysis": "Nope"}, "params.analysis"),
        ):  # fmt: skip
            with self.subTest(params=params):
                code = "bad_reference" if params.get("analysis") == "Nope" else "invalid_params"
                self.refused("fem.solver", params, code, path)


class EquationTest(SolverTestCase):
    def setUp(self):
        super().setUp()
        self.analysis()

    def test_each_equation_on_the_elmer_solver(self):
        solver = self.call("fem.solver", {"kind": "elmer"})["name"]
        for kind, fem_name in EQUATIONS.items():
            with self.subTest(kind=kind):
                result = self.create("fem.equation", {"kind": kind})
                obj = self.obj(result)
                self.assertEqual((result["kind"], result["fem_type"], result["solver"]),
                                 (kind, "Fem::EquationElmer" + fem_name, solver))  # fmt: skip
                self.assertIn(obj, self.doc.getObject(solver).Group)
        self.assertEqual(len(self.doc.getObject(solver).Group), len(EQUATIONS))

    def test_equation_settings_on_a_named_solver(self):
        self.call("fem.solver", {"kind": "elmer"})
        solver = self.call("fem.solver", {"kind": "elmer", "name": "Modal"})["name"]
        result = self.create("fem.equation", {"kind": "elasticity", "solver": "Modal", "name": "Modes", "settings": {
            "EigenAnalysis": True, "EigenSystemValues": 3, "LinearSolverType": "Direct"}})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((obj.Label, obj.EigenAnalysis, obj.EigenSystemValues, obj.LinearSolverType),
                         ("Modes", True, 3, "Direct"))  # fmt: skip
        self.assertEqual((result["solver"], result["settings"]), (solver, {
            "EigenAnalysis": True, "EigenSystemValues": 3, "LinearSolverType": "Direct"}))  # fmt: skip
        current = self.obj(self.create("fem.equation", {"kind": "static_current", "solver": solver, "settings": {
            "Current": "2 A"}}))  # fmt: skip
        self.assertEqual(current.Current.getValueAs("A"), 2)

    def test_refusals_leave_the_document_unchanged(self):
        self.refused("fem.equation", {"kind": "heat"}, "invalid_params", "params.solver")
        calculix = self.call("fem.solver", {"kind": "calculix"})["name"]
        self.refused("fem.equation", {"kind": "heat"}, "invalid_params", "params.solver")
        self.refused("fem.equation", {"kind": "heat", "solver": calculix}, "invalid_params", "params.solver")
        self.call("fem.solver", {"kind": "elmer"})
        for params, code, path in (
            ({"kind": "heats"}, "invalid_params", "params.kind"),
            ({"kind": "heat", "solver": "Nope"}, "bad_reference", "params.solver"),
            ({"kind": "heat", "settings": {"Bubble": True}}, "invalid_params", "params.settings.Bubble"),
            ({"kind": "heat", "settings": {"Bubbles": "yes"}}, "invalid_params", "params.settings.Bubbles"),
            ({"kind": "heat", "settings": {"References": []}}, "invalid_params", "params.settings.References"),
            ({"kind": "static_current", "settings": {"Current": "2 V"}}, "invalid_params",
             "params.settings.Current"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.equation", params, code, path)
        self.call("fem.solver", {"kind": "elmer"})
        err = self.refused("fem.equation", {"kind": "heat"}, "invalid_params", "params.solver")
        self.assertIn("SolverElmer001", err.message)


class SolversTest(SolverTestCase):
    def test_each_program_found_or_not_with_path_and_version(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-fem-")
        self.addCleanup(shutil.rmtree, folder, True)
        elmer = os.path.join(folder, "ElmerSolver")
        with open(elmer, "w", encoding="utf-8") as script:
            script.write("#!/bin/sh\necho 'ELMER SOLVER (v 9.0) STARTED'\necho 'Version: 9.0 (Rev: abc123)'\n")
        os.chmod(elmer, 0o700)
        path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = folder  # only this test's programs are on PATH
        before = tree(App.ParamGet(ROOT))
        result = self.call("fem.solvers", {})
        self.assertEqual(tree(App.ParamGet(ROOT)), before)
        self.assertEqual(sorted(result), ["calculix", "elmer", "mystran", "z88"])
        self.assertEqual({k: sorted(v) for k, v in result.items()}, {
            "calculix": ["ccx"], "elmer": ["ElmerGrid", "ElmerSolver"], "z88": ["z88r"],
            "mystran": ["mystran", "pyNastran"]})  # fmt: skip
        ccx = result["calculix"]["ccx"]
        self.assertEqual((ccx["found"], ccx["path"]), (True, fc.find_binary("ccx")))  # the bundle ships it (L2)
        self.assertRegex(ccx["version"], r"^\d+\.\d+")
        self.assertEqual(result["elmer"]["ElmerSolver"], {"found": True, "path": os.path.realpath(elmer),
                                                          "version": "9.0 (Rev: abc123)"})  # fmt: skip
        z88 = result["z88"]["z88r"]
        self.assertEqual((z88["found"], z88["path"], z88["version"]), (False, None, None))
        self.assertIn("Z88", z88["install"])
        nastran = result["mystran"]["pyNastran"]
        self.assertEqual((nastran["found"], nastran["path"]), (fc.find_binary("pyNastran") is not None,
                                                               fc.find_binary("pyNastran")))

    def test_versions_run_in_a_fresh_empty_directory(self):
        """R1-002: "<program> -v" runs in a new empty temp directory, removed afterwards, never FreeCAD's cwd."""
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-fem-")
        self.addCleanup(shutil.rmtree, folder, True)
        elmer = os.path.join(folder, "ElmerSolver")
        with open(elmer, "w", encoding="utf-8") as script:  # reports its directory and its entry count as version
            script.write('#!/bin/sh\necho "Version: $(pwd -P) $(ls -A | wc -l)"\ntouch stray\n')
        os.chmod(elmer, 0o700)
        path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = folder + os.pathsep + path  # the fake first; the shell's ls, wc and touch after it
        cwd = os.getcwd()
        self.addCleanup(lambda: os.path.exists(os.path.join(cwd, "stray")) and os.remove(os.path.join(cwd, "stray")))
        where, count = self.call("fem.solvers", {})["elmer"]["ElmerSolver"]["version"].rsplit(" ", 1)
        self.assertEqual((os.path.dirname(where), count), (os.path.realpath(tempfile.gettempdir()), "0"))
        self.assertNotEqual(where, os.path.realpath(cwd))
        self.assertFalse(os.path.exists(where), "the version directory is removed")
        self.assertFalse(os.path.exists(os.path.join(cwd, "stray")), "nothing is written in FreeCAD's cwd")


class WriteInputTest(SolverTestCase):
    def setUp(self):
        super().setUp()
        self.model()

    def solver(self, kind, **params):
        return self.call("fem.solver", dict(params, kind=kind))["name"]

    def test_calculix_input_in_its_own_temp_dir(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-doc-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.doc.saveAs(os.path.join(folder, "Beam.FCStd"))
        beside = sorted(os.listdir(folder))
        name = self.solver("calculix")
        before = tree(App.ParamGet(ROOT))
        result = self.written(self.create("fem.write_input", {}))
        work = result["working_dir"]
        self.assertEqual(os.path.dirname(work), os.path.realpath(tempfile.gettempdir()))
        self.assertTrue(os.path.basename(work).startswith("maxfcagent-fem-calculix-"), work)
        self.assertEqual((result["solver"], result["kind"], result["analysis"]), (name, "calculix",
                                                                                  self.analysis_name))
        self.assertEqual((result["files"], result["input_file"]), (["Mesh.inp"], os.path.join(work, "Mesh.inp")))
        self.assertEqual(sorted(os.listdir(work)), ["Mesh.inp"])
        self.assertEqual(result["commands"], [[fc.find_binary("ccx") or "ccx", "-i", "Mesh"]])
        self.assertEqual(self.doc.getObject(name).WorkingDirectory, work)
        self.assertEqual(tree(App.ParamGet(ROOT)), before, "no preference is written")
        self.assertEqual(sorted(os.listdir(folder)), beside, "nothing is written next to the document")
        self.doc.undo()
        self.assertEqual(self.doc.getObject(name).WorkingDirectory, "")
        with open(result["input_file"], encoding="utf-8") as deck:
            self.assertIn("*STEP", deck.read())

    def test_the_prepared_run_of_calculix(self):
        """T5's entry point: the input, the solver's tools, the commands. ccx ships with FreeCAD (L2), so it runs;
        without it, the S2 error and an unchanged document."""
        solver = self.doc.getObject(self.solver("calculix"))
        if fc.find_binary("ccx") is None:
            before = self.state()
            with self.assertRaises(fem_solver.ToolError) as caught:
                fem_solver.prepare("fem.solve", solver, programs=True)
            self.assertEqual((caught.exception.details["binary"], self.state()), ("ccx", before))
            return
        prepared = fem_solver.prepare("fem.solve", solver, programs=True)
        self.addCleanup(shutil.rmtree, prepared.working_dir, True)
        self.assertEqual((prepared.kind, solver.WorkingDirectory), ("calculix", prepared.working_dir))
        self.assertEqual(set(prepared.env), {"OMP_NUM_THREADS", "PASTIX_MIXED_PRECISION"})
        for command in prepared.commands:
            done = subprocess.run(command, cwd=prepared.working_dir, env=dict(os.environ, **prepared.env),  # nosec B603
                                  capture_output=True, timeout=RUN_TIMEOUT)  # fmt: skip
            self.assertEqual(done.returncode, 0, done.stdout[-2000:])
        prepared.tools.update_properties()  # FreeCAD's own result loading (L2)
        self.assertEqual([o.TypeId for o in solver.Results], ["Fem::FemPostPipeline", "App::TextDocument"])

    def test_elmer_input_without_running_elmergrid(self):
        name = self.solver("elmer")
        self.call("fem.equation", {"kind": "elasticity"})
        result = self.written(self.create("fem.write_input", {"solver": name}))
        work = result["working_dir"]
        self.assertTrue(os.path.basename(work).startswith("maxfcagent-fem-elmer-"), work)
        self.assertEqual(result["files"], ["ELMERSOLVER_STARTINFO", "case.sif", "mesh.unv"])
        self.assertEqual(result["input_file"], os.path.join(work, "case.sif"))
        grid, solver = (fc.find_binary(n) or n for n in ("ElmerGrid", "ElmerSolver"))
        self.assertEqual(result["commands"], [[grid, "8", "2", os.path.join(work, "mesh.unv"), "-out", work],
                                              [solver]])  # fmt: skip
        self.run_or_refuse(name, "elmer", ("ElmerGrid", "ElmerSolver"))

    def test_z88_input(self):
        name = self.solver("z88", settings={"SolverType": "sorcg"})
        result = self.written(self.create("fem.write_input", {"solver": name}))
        self.assertTrue(os.path.basename(result["working_dir"]).startswith("maxfcagent-fem-z88-"))
        self.assertIn("z88i1.txt", result["files"])
        self.assertEqual(result["input_file"], os.path.join(result["working_dir"], "z88i1.txt"))
        z88 = fc.find_binary("z88r") or "z88r"
        self.assertEqual(result["commands"], [[z88, "-t", "-sorcg"], [z88, "-c", "-sorcg"]])
        self.run_or_refuse(name, "z88", ("z88r",))

    def test_z88_test_analysis_runs_only_the_test_pass(self):
        """R3-006: analysis_type test runs z88r's test pass alone."""
        name = self.solver("z88", analysis_type="test", settings={"SolverType": "sorcg"})
        result = self.written(self.call("fem.write_input", {"solver": name}))
        self.assertEqual(result["commands"], [[fc.find_binary("z88r") or "z88r", "-t", "-sorcg"]])

    def test_elmer_mesh_carries_the_groups_its_sif_targets(self):
        """R3-005: mesh.unv is what FEM's own ElmerTools.prepare exports (its writer part, without ElmerGrid), and it
        has a group for every body and boundary case.sif names."""
        from femsolver.elmer import writer

        name = self.solver("elmer")
        self.call("fem.equation", {"kind": "elasticity"})
        result = self.written(self.call("fem.write_input", {"solver": name}))
        own = tempfile.mkdtemp(prefix="maxfcagent-test-elmer-")
        self.addCleanup(shutil.rmtree, own, True)
        fem = writer.Writer(self.doc.getObject(name), own)  # ElmerTools.prepare up to its ElmerGrid QProcess
        fem.write_solver_input()
        fem.getMesh().FemMesh.write(os.path.join(own, "mesh.unv"))
        with open(os.path.join(result["working_dir"], "mesh.unv"), "rb") as ours, open(
                os.path.join(own, "mesh.unv"), "rb") as theirs:  # fmt: skip
            unv = ours.read()
            self.assertEqual(unv, theirs.read())
        with open(result["input_file"], encoding="utf-8") as sif:
            sections = sif.read().split("\nEnd")
        targets = {re.search(r'\bName = [^"\n]*"([^"]+)"', s).group(1) for s in sections
                   if re.match(r"\s*(Body|Boundary Condition) \d+", s)}  # fmt: skip
        self.assertTrue({"Solid1", "Face1", "Face2"} <= targets, targets)  # the body, the fixed and force faces
        lines = {line.strip() for line in unv.decode("ascii", "replace").splitlines()}
        self.assertEqual(targets - lines, set(), "every body and boundary of case.sif is a group of mesh.unv")

    def test_a_new_input_removes_the_previous_working_directory(self):
        """R4-002: a solver's previous working directory is removed when a new one replaces it, only if it is ours.
        L14 R1-002: ours means made by this FreeCAD process; one with our name and place that another session made
        (the same saved document open there, its run may still use it) is kept."""
        name = self.solver("calculix")
        solver = self.doc.getObject(name)
        first = self.written(self.call("fem.write_input", {"solver": name}))["working_dir"]
        second = self.written(self.call("fem.write_input", {"solver": name}))["working_dir"]
        self.assertFalse(os.path.exists(first), "the replaced working directory is removed")
        self.assertEqual((os.path.isdir(second), solver.WorkingDirectory), (True, second))
        keep = tempfile.mkdtemp(prefix="maxfcagent-test-keep-")  # not ours: a directory the user chose
        self.addCleanup(shutil.rmtree, keep, True)
        solver.WorkingDirectory = keep
        self.written(self.call("fem.write_input", {"solver": name}))
        self.assertTrue(os.path.isdir(keep), "a directory that is not ours is kept")
        other = tempfile.mkdtemp(prefix="maxfcagent-fem-calculix-")  # as another session's fem_common.working_dir
        self.addCleanup(shutil.rmtree, other, True)
        solver.WorkingDirectory = other
        self.written(self.call("fem.write_input", {"solver": name}))
        self.assertTrue(os.path.isdir(other), "a directory another session made is kept")

    def test_an_aborted_write_removes_its_new_directory(self):
        """R4-002: when the call's transaction aborts after the input was written, the new directory is removed and
        the previous one kept; inside a batch, whose rollback cannot take files back, it is refused."""
        name = self.solver("calculix")
        previous = self.written(self.call("fem.write_input", {"solver": name}))["working_dir"]
        before, dirs = self.state(), solver_dirs("calculix")
        recompute = executor.Transaction.recompute

        def failing(tx):
            raise RuntimeError("simulated recompute failure")

        executor.Transaction.recompute = failing
        try:
            err = self.call_error("fem.write_input", {"solver": name})
        finally:
            executor.Transaction.recompute = recompute
        self.assertIn("simulated recompute failure", err.message)
        self.assertEqual((self.state(), solver_dirs("calculix")), (before, dirs))
        self.assertTrue(os.path.isdir(previous))
        err = self.call_error("batch", {"steps": [{"command": "fem.write_input", "params": {"solver": name}}]})
        self.assertEqual(err.code, "invalid_params", err.message)
        self.assertIn("transaction", err.message)
        self.assertEqual((self.state(), solver_dirs("calculix")), (before, dirs))

    def test_mystran_needs_pynastran(self):
        name = self.solver("mystran")
        if fc.find_binary("pyNastran") is None:
            err = self.refused_without_files("fem.write_input", {"solver": name}, "execution_error", None, "mystran")
            self.assertEqual(err.details["binary"], "pyNastran")
            self.assertIn("pyNastran", err.message)
            return
        result = self.written(self.create("fem.write_input", {"solver": name}))
        self.assertTrue(result["input_file"].endswith(".bdf"), result)
        self.run_or_refuse(name, "mystran", ("mystran",))

    def run_or_refuse(self, name, kind, programs):
        """L4: run the prepared commands when every program is present; else the S2 error, nothing changed."""
        solver = self.doc.getObject(name)
        missing = [p for p in programs if fc.find_binary(p) is None]
        if missing:
            before, dirs = self.state(), solver_dirs(kind)
            with self.assertRaises(fem_solver.ToolError) as caught:
                fem_solver.prepare("fem.solve", solver, programs=True)
            self.assertEqual(caught.exception.details["binary"], missing[0])
            self.assertEqual((self.state(), solver_dirs(kind)), (before, dirs))
            return
        prepared = fem_solver.prepare("fem.solve", solver, programs=True)
        self.addCleanup(shutil.rmtree, prepared.working_dir, True)
        for command in prepared.commands:
            done = subprocess.run(command, cwd=prepared.working_dir, env=dict(os.environ, **prepared.env),  # nosec B603
                                  capture_output=True, timeout=RUN_TIMEOUT)  # fmt: skip
            self.assertEqual(done.returncode, 0, done.stdout[-2000:])

    def test_refusals_leave_the_document_and_temp_dir_unchanged(self):
        import ObjectsFem

        analysis = self.doc.getObject(self.analysis_name)
        self.refused_without_files("fem.write_input", {}, "invalid_params", "params.solver", "calculix")
        calculix = self.solver("calculix")
        elmer = self.solver("elmer")
        self.refused_without_files("fem.write_input", {}, "invalid_params", "params.solver", "calculix")
        self.refused_without_files("fem.write_input", {"solver": elmer}, "invalid_params", "params.solver", "elmer")
        self.refused_without_files("fem.write_input", {"solver": "Nope"}, "bad_reference", "params.solver",
                                   "calculix")  # fmt: skip
        self.refused_without_files("fem.write_input", {"solver": "Box"}, "bad_reference", "params.solver",
                                   "calculix")  # fmt: skip
        loose = ObjectsFem.makeSolverCalculiX(self.doc, "Loose")
        self.refused_without_files("fem.write_input", {"solver": loose.Name}, "invalid_params", "params.solver",
                                   "calculix")  # fmt: skip
        legacy = ObjectsFem.makeSolverCalculiXCcxTools(self.doc, "Legacy")
        analysis.addObject(legacy)
        self.refused_without_files("fem.write_input", {"solver": legacy.Name}, "invalid_params", "params.solver",
                                   "calculix")  # fmt: skip
        material = next(o for o in analysis.Group if o.isDerivedFrom("App::MaterialObjectPython"))
        analysis.removeObject(material)
        err = self.refused_without_files("fem.write_input", {"solver": calculix}, "invalid_params", "params.solver",
                                         "calculix")  # fmt: skip
        self.assertIn("No material", err.message)
        analysis.addObject(material)
        mesh = self.doc.getObject("Mesh")
        analysis.removeObject(mesh)
        err = self.refused_without_files("fem.write_input", {"solver": calculix}, "invalid_params", "params.solver",
                                         "calculix")  # fmt: skip
        self.assertIn("mesh", err.message)
        empty = ObjectsFem.makeMeshGmsh(self.doc, "Empty")
        analysis.addObject(empty)
        err = self.refused_without_files("fem.write_input", {"solver": calculix}, "invalid_params",
                                         "params.solver", "calculix")  # fmt: skip
        self.assertIn("Empty", err.message)


class SolverExamplesTest(SolverTestCase):
    def test_examples_match_their_schemas(self):
        import json

        from freecad.maxfcagent import schema

        for tool in ("fem.solver", "fem.equation", "fem.solvers", "fem.write_input"):
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
