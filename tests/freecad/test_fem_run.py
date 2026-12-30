# SPDX-License-Identifier: LGPL-3.0-only
"""fem.solve, fem.status and fem.cancel (wave 10 T5, S2, S7): asynchronous solver runs with subprocess.Popen.

CalculiX ships with FreeCAD (L2), so its success and failure runs are real. A run that must still be running when
the test acts (cancel, a second solve, an orphaned run) uses a fake ElmerSolver script put first on PATH, where
fem_common looks for it after the FEM preferences and FreeCAD's bin (neither has Elmer: the test asserts the fake
is the one found). No code seam: ccx takes 0.1 s on the test beam, too short to act on reliably. The real Elmer,
Z88 and Mystran are missing here, so their test asserts the S2 error, an unchanged document and no process (L4)."""

# Audited: runs this Python on a script the test writes in its own temporary folder, no shell (added nosec B404 B603)
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent.registry import ToolError

from freecad.maxfcagent.tools import fem_common as fc
from freecad.maxfcagent.tools import fem_run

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
# Writes its pid, waits for a "go" file in its directory, then writes an Elmer result (a run held mid-way).
GATED = 'echo $$ > pid\necho solving\nwhile [ ! -f go ]; do sleep 0.02; done\nmkdir -p Result\n' \
        "cat > Result/case_t0001.vtu <<'EOF'\n%sEOF\n" % VTU


def children():
    """The pids of this process's child processes (Linux /proc), zombies included."""
    found = set()
    for task in os.listdir("/proc/self/task"):
        try:
            with open("/proc/self/task/%s/children" % task, encoding="ascii") as listing:
                found.update(map(int, listing.read().split()))
        except FileNotFoundError:  # the thread exited after the listing (L15 F3)
            continue
    return found


def alive(pid):
    """True while ``pid`` exists and has not exited: neither a zombie (Z) nor, as it is reaped, dead (X)."""
    try:
        with open("/proc/%d/stat" % pid, encoding="ascii", errors="replace") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (FileNotFoundError, ProcessLookupError):  # gone between open and read (CI, L18)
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
        """Cleanup: cancel the run if it still runs, so no process outlives the test. A forgotten run is gone."""
        if run not in fem_run._RUNS:
            return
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

    def fake_elmer(self, solver, grid="echo ElmerGrid \"$@\"\n", shebang=True):
        """ElmerGrid and ElmerSolver scripts first on PATH (without a shebang: they cannot start); an Elmer solver
        with an equation. Its name."""
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-elmer-")
        self.addCleanup(shutil.rmtree, folder, True)
        for name, body in (("ElmerGrid", grid), ("ElmerSolver", solver)):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as script:
                script.write(("#!/bin/sh\n" if shebang else "") + body)
            os.chmod(os.path.join(folder, name), 0o700)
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
        self.assertIn("Job finished", status["log_tail"], "the report that says orphaned still has the log")
        self.assertEqual((other.Objects, other.UndoCount), ([], 0))
        # R4-001: once reported, an orphaned run is forgotten and its directory removed.
        self.assertFalse(os.path.exists(result["working_dir"]))
        err = self.call_error("fem.status", {"run": result["run"]})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("forgotten", err.message)

    def test_cancel_of_a_finished_unread_run_names_its_state(self):
        """R3-001: every command exited 0, the results are not loaded yet: cancel is refused, details.state says
        finished, and the next fem.status loads the results."""
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        procs = children()
        result = self.solve({"solver": name})
        (ccx,) = children() - procs
        deadline = time.monotonic() + RUN_TIMEOUT
        # Exited, and left for fem.cancel to collect. Its /proc state is not enough: Z can be only its first thread.
        while os.waitid(os.P_PID, ccx, os.WEXITED | os.WNOWAIT | os.WNOHANG) is None:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        before = self.state()
        err = self.call_error("fem.cancel", {"run": result["run"]})
        self.assertEqual((err.code, err.details.get("state")), ("invalid_params", "finished"), err.message)
        self.assertIn("finished", err.message)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.call("fem.status", {"run": result["run"]})["state"], "done")

    def test_undo_of_solve_still_loads_from_the_runs_directory(self):
        """R3-004 (D10): fem.solve undone puts WorkingDirectory back; loading sets the run's directory again. L15 N2:
        a directory fem.write_input made after the undo is removed when the load replaces it."""
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        solver = self.doc.getObject(name)
        result = self.solve({"solver": name})
        self.doc.undo()
        self.assertEqual(solver.WorkingDirectory, "")
        written = self.call("fem.write_input", {"solver": name})["working_dir"]
        status = self.wait(result["run"])
        self.assertEqual(status["state"], "done", status)
        self.assertEqual(solver.WorkingDirectory, result["working_dir"])
        self.assertFalse(os.path.exists(written), "the load left fem.write_input's directory unreferenced")
        self.assertEqual([o.TypeId for o in solver.Results], ["Fem::FemPostPipeline", "App::TextDocument"])
        self.assertGreater(solver.Results[0].Data.GetNumberOfPoints(), 0)

    def test_a_new_run_forgets_the_previous_one_and_removes_its_directory(self):
        """R4-001: a finished run keeps its directory (log) until a new run or input of its solver replaces it."""
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        first = self.solve({"solver": name})
        self.assertEqual(self.wait(first["run"])["state"], "done")
        self.assertTrue(os.path.isdir(first["working_dir"]), "a done run keeps its log")
        self.assertIn("Job finished", self.call("fem.status", {"run": first["run"]})["log_tail"])
        second = self.solve({"solver": name})
        self.assertFalse(os.path.exists(first["working_dir"]))
        err = self.call_error("fem.status", {"run": first["run"]})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("forgotten", err.message)
        self.assertNotIn(first["run"], fem_run._RUNS)
        self.assertEqual(self.wait(second["run"])["state"], "done")
        written = self.call("fem.write_input", {"solver": name})
        self.addCleanup(shutil.rmtree, written["working_dir"], True)
        self.assertFalse(os.path.exists(second["working_dir"]), "fem.write_input replaces it too")
        self.assertNotIn(second["run"], fem_run._RUNS)


    def test_cancel_racing_the_end_of_a_run_leaves_no_process(self):
        """L15: fem.cancel right after fem.solve races ccx's own end (0.1 s): cancelled or finished, no process of
        ours is left, not even a zombie."""
        name = self.call("fem.solver", {"kind": "calculix"})["name"]
        procs = children()
        result = self.solve({"solver": name})
        try:
            state = self.reg.call("fem.cancel", {"run": result["run"]})["state"]
        except ToolError as err:
            state = (err.details or {}).get("state")
        self.assertIn(state, ("cancelled", "finished"))
        self.assertEqual(children() - procs, set())

    def test_two_solvers_of_one_document_run_concurrently(self):
        """L15: two solvers of one analysis run at the same time, each in its directory with its own results."""
        names = [self.call("fem.solver", {"kind": "calculix"})["name"] for _ in range(2)]
        runs = [self.solve({"solver": n}) for n in names]
        self.assertNotEqual(runs[0]["working_dir"], runs[1]["working_dir"])
        found = []
        for name, run in zip(names, runs):
            status = self.wait(run["run"])
            self.assertEqual(status["state"], "done", status)
            solver = self.doc.getObject(name)
            self.assertEqual(solver.WorkingDirectory, run["working_dir"])
            self.assertGreater(solver.Results[0].Data.GetNumberOfPoints(), 0)
            found.append(solver.Results[0].Name)
        self.assertNotEqual(found[0], found[1], "each solver has its own result pipeline")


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

    def test_new_input_during_a_run_is_removed_when_the_run_loads(self):
        """R4-002 with T5: fem.write_input while the solver's run goes (running, or finished and unread) does not
        remove that run's directory. L14 R3-003 / R4-002 (L15 N2): the load puts WorkingDirectory back to the run's
        (D10) and removes the directory fem.write_input made."""
        name = self.fake_elmer(GATED)
        solver = self.doc.getObject(name)
        for when in ("running", "finished"):
            with self.subTest(when=when):
                result = self.solve({"solver": name})
                work = result["working_dir"]
                pid = os.path.join(work, "pid")
                deadline = time.monotonic() + RUN_TIMEOUT
                while not (os.path.exists(pid) and open(pid, encoding="ascii").read().endswith("\n")):
                    self.assertLess(time.monotonic(), deadline, "the fake solver never started")
                    self.assertEqual(self.call("fem.status", {"run": result["run"]})["state"], "running")
                    time.sleep(0.02)
                if when == "finished":
                    open(os.path.join(work, "go"), "w").close()
                    with open(pid, encoding="ascii") as found:
                        shell = int(found.read())
                    while alive(shell):
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.02)
                    err = self.call_error("fem.cancel", {"run": result["run"]})
                    self.assertEqual(err.details.get("state"), "finished", err.message)
                written = self.call("fem.write_input", {"solver": name})["working_dir"]
                self.assertTrue(os.path.isdir(work), "the run's directory is kept")
                self.assertEqual(solver.WorkingDirectory, written)
                open(os.path.join(work, "go"), "w").close()
                status = self.wait(result["run"])
                self.assertEqual(status["state"], "done", status)
                self.assertEqual(solver.WorkingDirectory, work)
                self.assertFalse(os.path.exists(written), "the load left fem.write_input's directory unreferenced")

    def test_a_symlinked_temp_dir_keeps_a_running_runs_directory(self):
        """L14 R3-001 / R4-001: with the system temp dir reached through a symlink (TMPDIR, macOS /var), fem.write_input
        during a run still keeps the running solver's directory."""
        real = tempfile.mkdtemp(prefix="maxfcagent-test-realtmp-")
        self.addCleanup(shutil.rmtree, real, True)
        link = real + "-link"
        os.symlink(real, link)
        self.addCleanup(os.unlink, link)
        self.addCleanup(setattr, tempfile, "tempdir", tempfile.tempdir)
        tempfile.tempdir = link
        self.assertEqual(tempfile.gettempdir(), link)
        name = self.fake_elmer(SLOW)
        result = self.solve({"solver": name})
        self.assertEqual(os.path.dirname(result["working_dir"]), real)
        shell, sleep = self.pids(result)
        self.call("fem.write_input", {"solver": name})
        self.assertTrue(os.path.isdir(result["working_dir"]), "the running solver's directory was removed")
        status = self.call("fem.status", {"run": result["run"]})
        self.assertEqual(status["state"], "running")
        self.assertIn("solving", status["log_tail"])
        self.call("fem.cancel", {"run": result["run"]})
        self.assertGone(shell, sleep)

    def test_a_child_left_by_a_finished_command_is_killed(self):
        """L15 F2: a command that exits leaving a background child: the child dies with its command's process group,
        when the run is done and when it is cancelled at a later command."""
        grid = 'sleep 300 &\necho $! > grid.child\n'
        body = ("sleep 300 &\necho $! > solver.child\nmkdir -p Result\ncat > Result/case_t0001.vtu <<'EOF'\n%sEOF\n"
                % VTU)  # fmt: skip
        name = self.fake_elmer(body, grid=grid)
        result = self.solve({"solver": name})
        self.assertEqual(self.wait(result["run"])["state"], "done")
        name = self.fake_elmer(SLOW, grid=grid)
        cancelled = self.solve({"solver": name})
        self.pids(cancelled)
        self.call("fem.cancel", {"run": cancelled["run"]})
        for work, child in ((result["working_dir"], "grid.child"), (result["working_dir"], "solver.child"),
                            (cancelled["working_dir"], "grid.child")):  # fmt: skip
            with self.subTest(child=child, work=work):
                with open(os.path.join(work, child), encoding="ascii") as found:
                    pid = int(found.read())
                self.addCleanup(lambda pid=pid: alive(pid) and os.kill(pid, 9))  # a test that fails leaves no process
                deadline = time.monotonic() + GONE_TIMEOUT
                while alive(pid) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(alive(pid), "a child its command left outlived the run")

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
        done = subprocess.run([sys.executable, script], capture_output=True, timeout=RUN_TIMEOUT,  # nosec B603
                              cwd=folder)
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

    def test_a_second_elmer_run_reuses_its_pipeline_and_a_failed_load_fails(self):
        """R3-002: the second run loads into the pipeline the first one made (FreeCAD reuses it, no view defaults);
        an AttributeError from FEM's loader then is a failed load, never the old pipeline reported as results."""
        from femsolver.elmer.elmertools import ElmerTools

        body = "mkdir -p Result\ncat > Result/case_t0001.vtu <<'EOF'\n%sEOF\n" % VTU
        name = self.fake_elmer(body)
        solver = self.doc.getObject(name)
        first = self.wait(self.solve({"solver": name})["run"])
        self.assertEqual(first["state"], "done", first)
        pipeline = solver.Results[0]
        second = self.wait(self.solve({"solver": name})["run"])
        self.assertEqual((second["state"], second["results"][0]), ("done", pipeline.Name), second)
        self.assertEqual((solver.Results[0], pipeline.Data.GetNumberOfPoints()), (pipeline, 4))
        load = ElmerTools._load_vtk_results

        def broken(tools):
            raise AttributeError("simulated loader failure before reading")

        ElmerTools._load_vtk_results = broken
        self.addCleanup(setattr, ElmerTools, "_load_vtk_results", load)
        third = self.wait(self.solve({"solver": name})["run"])
        self.assertEqual(third["state"], "failed", third)
        self.assertIn("simulated loader failure", third["message"])

    def test_a_reused_pipeline_the_loader_did_not_read_into_fails(self):
        """L17 R3-001: FEM's Elmer loader swallows every exception of _collect_multiframe; one raised before reading
        leaves the reused pipeline with the previous run's data. That load is failed, never reported done, and the
        previous data stay as they were."""
        from femsolver.elmer.elmertools import ElmerTools

        name = self.fake_elmer("mkdir -p Result\ncat > Result/case_t0001.vtu <<'EOF'\n%sEOF\n" % VTU)
        solver = self.doc.getObject(name)
        first = self.wait(self.solve({"solver": name})["run"])
        self.assertEqual(first["state"], "done", first)
        pipeline = solver.Results[0]
        collect = ElmerTools._collect_multiframe

        def broken(tools, target):
            raise RuntimeError("simulated loader failure before reading")

        ElmerTools._collect_multiframe = broken
        self.addCleanup(setattr, ElmerTools, "_collect_multiframe", collect)
        result = self.solve({"solver": name})
        before = self.state()
        second = self.wait(result["run"])
        self.assertEqual((second["state"], second["exit_code"]), ("failed", 0), second)
        self.assertIn("did not read", second["message"])
        self.assertEqual(self.state(), before, "a failed load changes nothing")
        self.assertEqual((solver.Results[0], pipeline.Data.GetNumberOfPoints()), (pipeline, 4))

    def test_an_elmer_run_without_results_fails(self):
        """L15 F1: commands that exit 0 but leave no result (no file, or one with no points) are a failed load, the
        document unchanged, as CalculiX's; a reused pipeline is never reported with the previous run's data."""
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-mode-")
        self.addCleanup(shutil.rmtree, folder, True)
        mode = os.path.join(folder, "mode")
        body = ('case "$(cat %s)" in\nnone) echo ok ;;\n'
                "corrupt) mkdir -p Result; echo garbage > Result/case_t0001.vtu ;;\n"
                "*) mkdir -p Result\ncat > Result/case_t0001.vtu <<'EOF'\n%sEOF\n;;\nesac\n" % (mode, VTU))  # fmt: skip
        name = self.fake_elmer(body)
        solver = self.doc.getObject(name)
        for what, pipeline in (("none", None), ("good", None), ("none", 4), ("corrupt", 4)):
            with self.subTest(what=what, pipeline=pipeline):
                with open(mode, "w", encoding="ascii") as out:
                    out.write(what)
                result = self.solve({"solver": name})
                before = self.state()
                status = self.wait(result["run"])
                if what == "good":
                    self.assertEqual(status["state"], "done", status)
                    self.assertEqual(solver.Results[0].Data.GetNumberOfPoints(), 4)
                    continue
                self.assertEqual((status["state"], status["exit_code"]), ("failed", 0), status)
                self.assertIn("no result", status["message"])
                self.assertEqual(self.state(), before, "a failed load changes nothing")
                if pipeline is None:
                    self.assertEqual(solver.Results, [])
                else:
                    self.assertEqual(solver.Results[0].Data.GetNumberOfPoints(), pipeline)

    def test_a_first_command_that_cannot_start_changes_nothing(self):
        """L15: ElmerGrid and ElmerSolver without a shebang cannot be executed: fem.solve fails (could not start),
        nothing changes, no run, directory or process is left."""
        name = self.fake_elmer("echo ok\n", grid="echo ok\n", shebang=False)
        before, dirs, procs, runs = self.state(), solver_dirs("elmer"), children(), set(fem_run._RUNS)
        err = self.call_error("fem.solve", {"solver": name})
        self.assertEqual(err.code, "execution_error", err.message)
        self.assertIn("could not start", err.message)
        self.assertEqual((self.state(), solver_dirs("elmer"), children(), set(fem_run._RUNS)),
                         (before, dirs, procs, runs))  # fmt: skip

    def test_a_detached_run_nobody_queries_is_forgotten_after_a_grace(self):
        """L14 R3-002 / R4-003 (L15 N1): a run whose solver is gone is reported by fem.status until a grace ends;
        after it, any fem.* run call forgets it and removes its directory, even if nobody asked for it."""
        name = self.fake_elmer(SLOW)
        result = self.solve({"solver": name})
        shell, sleep = self.pids(result)
        other = self.call("fem.solver", {"kind": "calculix"})["name"]
        self.call("object.delete", {"object": name})
        with mock.patch.object(fem_run, "_DETACHED_GRACE", 0):
            self.wait(self.solve({"solver": other})["run"])
        self.assertGone(shell, sleep)
        self.assertNotIn(result["run"], fem_run._RUNS)
        self.assertFalse(os.path.exists(result["working_dir"]))
        err = self.call_error("fem.status", {"run": result["run"]})
        self.assertEqual(err.code, "bad_reference")
        self.assertIn("forgotten", err.message)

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


    def test_a_solver_removed_from_its_analysis_orphans_its_run(self):
        """R3-003 (D4): the solver leaves its analysis (fem.analysis remove) while the run goes: killed, never
        loaded."""
        name = self.fake_elmer(SLOW)
        result = self.solve({"solver": name})
        shell, sleep = self.pids(result)
        self.call("fem.analysis", {"analysis": self.analysis_name, "remove": [name]})
        before = self.state()
        status = self.call("fem.status", {"run": result["run"]})
        self.assertEqual(status["state"], "orphaned")
        self.assertIn("no longer in the analysis", status["message"])
        self.assertGone(shell, sleep)
        self.assertEqual((self.state(), self.doc.getObject(name).Results), (before, []), "nothing is loaded")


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
