# SPDX-License-Identifier: LGPL-3.0-only
"""fem.solve, fem.status and fem.cancel (wave 10 T5, S2, S7): asynchronous solver runs with subprocess.Popen.

CalculiX ships with FreeCAD (L2), so its success and failure runs are real. A run that must still be running when
the test acts (cancel, a second solve, an orphaned run) uses a fake ElmerSolver script put first on PATH, where
fem_common looks for it after the FEM preferences and FreeCAD's bin (neither has Elmer: the test asserts the fake
is the one found). No code seam: ccx takes 0.1 s on the test beam, too short to act on reliably. The real Elmer,
Z88 and Mystran are missing here, so their test asserts the S2 error, an unchanged document and no process (L4)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import FreeCAD as App

from freecad.maxfcagent.tools import fem_common as fc

from test_fem_solver import RUN_TIMEOUT, SolverTestCase, solver_dirs

GONE_TIMEOUT = 10  # seconds for a killed grandchild to be reaped by init
SLOW = 'echo solving\nsleep 60 &\necho "$$ $!" > pids\nwait\n'  # the shell and its sleep child: their pids
VTU = """<?xml version="1.0"?>
<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian"><UnstructuredGrid>
<Piece NumberOfPoints="4" NumberOfCells="1">
<Points><DataArray type="Float64" NumberOfComponents="3" format="ascii">0 0 0 1 0 0 0 1 0 0 0 1</DataArray></Points>
<Cells><DataArray type="Int32" Name="connectivity" format="ascii">0 1 2 3</DataArray>
<DataArray type="Int32" Name="offsets" format="ascii">4</DataArray>
<DataArray type="UInt8" Name="types" format="ascii">10</DataArray></Cells>
<PointData><DataArray type="Float64" Name="displacement" NumberOfComponents="3" format="ascii">
0 0 0 0 0 0 0 0 0 0 0 0.5</DataArray></PointData>
</Piece></UnstructuredGrid></VTKFile>
"""


def children():
    """The pids of this process's child processes (Linux /proc), zombies included."""
    found = set()
    for task in os.listdir("/proc/self/task"):
        with open("/proc/self/task/%s/children" % task, encoding="ascii") as listing:
            found.update(map(int, listing.read().split()))
    return found


def alive(pid):
    """True while ``pid`` exists and is not a zombie."""
    try:
        with open("/proc/%d/stat" % pid, encoding="ascii", errors="replace") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


class RunTestCase(SolverTestCase):
    def setUp(self):
        super().setUp()
        self.model()

    def solve(self, params):
        result = self.call("fem.solve", params)
        self.addCleanup(shutil.rmtree, result["working_dir"], True)
        self.addCleanup(self.stop, result["run"])
        return result

    def stop(self, run):
        """Cleanup: cancel the run if it still runs, so no process outlives the test."""
        if self.call("fem.status", {"run": run})["state"] == "running":
            self.call("fem.cancel", {"run": run})

    def wait(self, run):
        """fem.status until the run is no longer running."""
        deadline = time.monotonic() + RUN_TIMEOUT
        while True:
            status = self.call("fem.status", {"run": run})
            if status["state"] != "running" or time.monotonic() > deadline:
                return status
            time.sleep(0.05)

    def pids(self, result):
        """The fake solver's (shell, sleep child) pids, once it wrote them. fem.status starts each next command."""
        path = os.path.join(result["working_dir"], "pids")
        deadline = time.monotonic() + RUN_TIMEOUT
        while not (os.path.exists(path) and open(path, encoding="ascii").read().endswith("\n")):
            self.assertLess(time.monotonic(), deadline, "the fake solver never started")
            self.call("fem.status", {"run": result["run"]})
            time.sleep(0.02)
        with open(path, encoding="ascii") as found:
            return tuple(map(int, found.read().split()))

    def assertGone(self, shell, sleep):
        """The solver was killed and reaped (no zombie of ours), and so was the child it started."""
        self.assertNotIn(shell, children())
        self.assertFalse(os.path.exists("/proc/%d" % shell), "the solver process was not reaped")
        deadline = time.monotonic() + GONE_TIMEOUT
        while alive(sleep) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(sleep), "the solver's own child process outlived the run")

    def fake_elmer(self, solver, grid="echo ElmerGrid \"$@\"\n"):
        """ElmerGrid and ElmerSolver scripts first on PATH; an Elmer solver with an equation. Its name."""
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-elmer-")
        self.addCleanup(shutil.rmtree, folder, True)
        for name, body in (("ElmerGrid", grid), ("ElmerSolver", solver)):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as script:
                script.write("#!/bin/sh\n" + body)
            os.chmod(os.path.join(folder, name), 0o755)
        path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = folder + os.pathsep + path
        for name in ("ElmerGrid", "ElmerSolver"):
            self.assertEqual(fc.find_binary(name), os.path.realpath(os.path.join(folder, name)))
        name = self.call("fem.solver", {"kind": "elmer"})["name"]
        self.call("fem.equation", {"kind": "elasticity", "solver": name})
        return name


class CalculiXRunTest(RunTestCase):
    def test_a_run_loads_its_results_once_in_one_undo_step(self):
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        solver = self.doc.getObject(name)
        undo = self.doc.UndoCount
        result = self.solve({"solver": name})
        self.assertEqual((result["state"], result["solver"], result["kind"], result["document"]),
                         ("running", name, "calculix", self.doc_name))  # fmt: skip
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.UndoCount, undo + 1, "fem.solve is one undo step")
        work = result["working_dir"]
        self.assertTrue(os.path.basename(work).startswith("maxfcagent-fem-calculix-"), work)
        self.assertEqual((solver.WorkingDirectory, result["log"]), (work, os.path.join(work, "solver.log")))
        self.assertEqual(result["commands"], [[fc.find_binary("ccx"), "-i", "Mesh"]])
        self.assertEqual(solver.Results, [], "nothing is loaded before fem.status sees the run finish")
        err = self.call_error("fem.solve", {"solver": name})  # running or finished, not yet read
        self.assertEqual((err.code, err.details.get("run")), ("invalid_params", result["run"]))
        status = self.wait(result["run"])
        self.assertEqual((status["state"], status["exit_code"], status["run"]), ("done", 0, result["run"]))
        self.assertIn("Job finished", status["log_tail"])
        self.assertEqual(status["verification"]["recompute"], "ok")
        results = [o.Name for o in solver.Results]
        self.assertEqual([self.doc.getObject(n).TypeId for n in results], ["Fem::FemPostPipeline",
                                                                           "App::TextDocument"])  # fmt: skip
        self.assertEqual(status["results"], results)
        self.assertGreater(solver.Results[0].Data.GetNumberOfPoints(), 0)
        self.assertEqual(self.doc.UndoCount, undo + 2, "loading the results is one undo step")
        before = self.snapshot()
        again = self.call("fem.status", {"run": result["run"]})
        self.assertEqual((again["state"], again["results"], self.snapshot()), ("done", results, before),
                         "the results are loaded once")  # fmt: skip
        self.assertNotIn("verification", again)
        err = self.call_error("fem.cancel", {"run": result["run"]})
        self.assertEqual((err.code, err.details.get("path"), self.snapshot()), ("invalid_params", "params.run",
                                                                                before))  # fmt: skip
        self.assertIn("done", err.message)
        self.doc.undo()
        self.assertEqual(solver.Results, [])
        self.assertEqual(self.doc.UndoCount, undo + 1)

    def test_a_failed_run_reports_its_exit_code_and_log_tail(self):
        # The bundled ccx is built without PARDISO: it stops with "*ERROR ... not linked" and exit code 201 (probe).
        name = self.call("fem.solver", {"kind": "calculix", "settings": {"MatrixSolverType": "pardiso"}})["name"]
        result = self.solve({"solver": name})
        before = self.state()
        status = self.wait(result["run"])
        self.assertEqual((status["state"], status["exit_code"], status["step"], status["steps"]),
                         ("failed", 201, 1, 1))  # fmt: skip
        self.assertIn("PARDISO library is not linked", status["log_tail"])
        self.assertIn("201", status["message"])
        self.assertEqual((self.doc.getObject(name).Results, self.state()), ([], before), "nothing is loaded")
        self.assertEqual(self.call("fem.status", {"run": result["run"]})["state"], "failed")

    def test_unknown_run_and_calls_inside_a_batch_are_refused(self):
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        for tool in ("fem.status", "fem.cancel"):
            with self.subTest(tool=tool):
                err = self.call_error(tool, {"run": "nope"})
                self.assertEqual((err.code, err.details.get("path")), ("bad_reference", "params.run"))
        before, dirs, procs = self.state(), solver_dirs("calculix"), children()
        err = self.call_error("batch", {"steps": [{"command": "fem.solve", "params": {"solver": name}}]})
        self.assertEqual(err.code, "invalid_params", err.message)
        self.assertIn("transaction", err.message)
        self.assertEqual((self.state(), solver_dirs("calculix"), children()), (before, dirs, procs))
        run = self.solve({"solver": name})["run"]
        self.wait(run)
        err = self.call_error("batch", {"steps": [{"command": "fem.status", "params": {"run": run}}]})
        self.assertIn("transaction", err.message)

    def test_a_closed_document_is_never_loaded_into_another(self):
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        result = self.solve({"solver": name})
        log = result["log"]
        deadline = time.monotonic() + RUN_TIMEOUT
        while not (os.path.exists(log) and "Job finished" in open(log, encoding="utf-8", errors="replace").read()):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        App.closeDocument(self.doc_name)
        other = App.newDocument(self.doc_name)  # same name, another document
        self.assertEqual(other.Name, self.doc_name)
        status = self.call("fem.status", {"run": result["run"]})
        self.assertEqual(status["state"], "orphaned")
        self.assertIn("closed", status["message"])
        self.assertEqual((other.Objects, other.UndoCount), ([], 0))


class CancelTest(RunTestCase):
    def test_cancel_kills_the_solver_and_its_children(self):
        name = self.fake_elmer(SLOW)
        started = time.monotonic()
        result = self.solve({"solver": name})
        self.assertLess(time.monotonic() - started, 30, "fem.solve returns at once")
        run, work = result["run"], result["working_dir"]
        shell, sleep = self.pids(result)
        self.assertIn(shell, children())
        status = self.call("fem.status", {"run": run})
        self.assertEqual((status["state"], status["exit_code"], status["step"], status["steps"]),
                         ("running", None, 2, 2))  # fmt: skip
        self.assertIn("solving", status["log_tail"])
        before, dirs = self.state(), solver_dirs("elmer")
        err = self.call_error("fem.solve", {"solver": name})
        self.assertEqual((err.code, err.details.get("path"), err.details.get("run")), ("invalid_params",
                                                                                       "params.solver", run))
        self.assertEqual((self.state(), solver_dirs("elmer")), (before, dirs), "one run per solver")
        cancelled = self.call("fem.cancel", {"run": run})
        self.assertEqual((cancelled["state"], cancelled["run"]), ("cancelled", run))
        self.assertGone(shell, sleep)
        self.assertEqual(self.state(), before, "cancelling changes nothing in the document")
        self.assertEqual(self.doc.getObject(name).Results, [])
        self.assertEqual(self.call("fem.status", {"run": run})["state"], "cancelled")
        err = self.call_error("fem.cancel", {"run": run})
        self.assertEqual((err.code, err.details.get("path")), ("invalid_params", "params.run"))
        self.assertIn("cancelled", err.message)
        again = self.solve({"solver": name})  # a cancelled run no longer blocks the solver
        self.assertEqual(self.call("fem.cancel", {"run": again["run"]})["state"], "cancelled")

    def test_running_solvers_are_killed_when_freecad_exits(self):
        name = self.fake_elmer(SLOW)
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-exit-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.doc.saveAs(os.path.join(folder, "Beam.FCStd"))
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repository
        script = os.path.join(folder, "solve.py")
        with open(script, "w", encoding="utf-8") as out:
            # Solve, wait until the fake solver runs, then leave FreeCAD normally with the run still going.
            out.write("import os, sys, time\nsys.path.insert(0, %r)\nimport freecad\nfreecad.__path__.insert(0, %r)\n"
                      "import FreeCAD\nfrom freecad.maxfcagent.tools import build_registry\n"
                      "FreeCAD.openDocument(%r)\nreg = build_registry()\n"
                      "result = reg.call('fem.solve', {'solver': %r})\n"
                      "open(%r, 'w').write(result['working_dir'])\n"
                      "while not os.path.exists(os.path.join(result['working_dir'], 'pids')):\n"
                      "    reg.call('fem.status', {'run': result['run']})\n    time.sleep(0.02)\n"
                      "time.sleep(0.2)\n"
                      % (root, os.path.join(root, "freecad"), os.path.join(folder, "Beam.FCStd"), name,
                         os.path.join(folder, "work")))  # fmt: skip
        done = subprocess.run([sys.executable, script], capture_output=True, timeout=RUN_TIMEOUT, cwd=folder)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        self.assertTrue(os.path.exists(os.path.join(folder, "work")), done.stdout[-2000:] + done.stderr[-2000:])
        with open(os.path.join(folder, "work"), encoding="utf-8") as found:
            work = found.read()
        self.addCleanup(shutil.rmtree, work, True)
        with open(os.path.join(work, "pids"), encoding="ascii") as found:
            shell, sleep = map(int, found.read().split())
        deadline = time.monotonic() + GONE_TIMEOUT
        while alive(shell) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(shell), "the solver outlived FreeCAD")
        self.assertGone(shell, sleep)


class ElmerRunTest(RunTestCase):
    def test_commands_run_in_order_and_elmer_results_load_headless(self):
        lines = "".join("echo line %d\n" % i for i in range(500))
        body = ("test -f grid.done || exit 7\n%smkdir -p Result\ncat > Result/case_t0001.vtu <<'EOF'\n%sEOF\n"
                "echo the end\n" % (lines, VTU))  # fmt: skip
        name = self.fake_elmer(body, grid="touch grid.done\n")
        result = self.solve({"solver": name})
        self.assertEqual(len(result["commands"]), 2)
        status = self.wait(result["run"])
        self.assertEqual((status["state"], status["exit_code"], status["step"]), ("done", 0, 2), status)
        tail = status["log_tail"].splitlines()
        self.assertEqual(tail[-1], "the end")
        self.assertLessEqual(len(tail), 20, "the tail is bounded")
        with open(result["log"], encoding="utf-8") as log:
            self.assertIn("line 0\n", log.read(), "the whole output is in the log file")
        solver = self.doc.getObject(name)
        self.assertEqual([o.TypeId for o in solver.Results], ["Fem::FemPostPipeline", "App::TextDocument"])
        self.assertEqual(solver.Results[0].Data.GetNumberOfPoints(), 4)

    def test_a_failing_command_stops_the_chain(self):
        name = self.fake_elmer("touch solver.ran\n", grid="echo cannot read the mesh\nexit 3\n")
        result = self.solve({"solver": name})
        status = self.wait(result["run"])
        self.assertEqual((status["state"], status["exit_code"], status["step"]), ("failed", 3, 1))
        self.assertIn("cannot read the mesh", status["log_tail"])
        self.assertFalse(os.path.exists(os.path.join(result["working_dir"], "solver.ran")))
        self.assertEqual(self.doc.getObject(name).Results, [])

    def test_a_deleted_solver_or_analysis_orphans_its_run(self):
        name = self.fake_elmer(SLOW)
        for remove in ("solver", "analysis"):
            with self.subTest(remove=remove):
                solver = self.doc.getObject(name)
                if solver is None:  # the first subtest deleted it: a new one in the same analysis
                    name = self.call("fem.solver", {"kind": "elmer"})["name"]
                    self.call("fem.equation", {"kind": "elasticity", "solver": name})
                result = self.solve({"solver": name})
                shell, sleep = self.pids(result)
                self.doc.removeObject(name if remove == "solver" else self.analysis_name)
                before = self.state()
                status = self.call("fem.status", {"run": result["run"]})
                self.assertEqual(status["state"], "orphaned")
                self.assertIn(remove, status["message"])
                self.assertGone(shell, sleep)
                self.assertEqual(self.state(), before, "an orphaned run loads nothing")


class MissingProgramTest(RunTestCase):
    def test_elmer_z88_and_mystran_need_their_programs(self):
        """L4: the S2 error with nothing changed when a program is missing; a real run when all are present."""
        names = {kind: self.call("fem.solver", {"kind": kind})["name"] for kind in ("elmer", "z88", "mystran")}
        self.call("fem.equation", {"kind": "elasticity", "solver": names["elmer"]})
        programs = {"elmer": ("ElmerGrid", "ElmerSolver"), "z88": ("z88r",), "mystran": ("mystran", "pyNastran")}
        for kind, name in names.items():
            with self.subTest(kind=kind):
                missing = [p for p in programs[kind] if fc.find_binary(p) is None]
                if not missing:
                    status = self.wait(self.solve({"solver": name})["run"])
                    self.assertEqual(status["state"], "done", status)
                    continue
                before, dirs, procs = self.state(), solver_dirs(kind), children()
                err = self.call_error("fem.solve", {"solver": name})
                self.assertEqual((err.code, err.details.get("binary")), ("execution_error", missing[0]))
                self.assertIn("nothing was changed", err.message)
                self.assertEqual((self.state(), solver_dirs(kind), children()), (before, dirs, procs))


class RunExamplesTest(SolverTestCase):
    def test_examples_match_their_schemas(self):
        from freecad.maxfcagent import schema

        for tool in ("fem.solve", "fem.status", "fem.cancel"):
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
