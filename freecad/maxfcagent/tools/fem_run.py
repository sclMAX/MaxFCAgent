# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 10 (odd/tasks/wave10-fem.md): asynchronous solver runs (T5, S2, S7).

``fem.solve`` writes the solver's input (``fem_solver.prepare``, which refuses a missing program with the S2 error
before anything changes), starts the first command with ``subprocess.Popen`` and returns a run id at once. No
thread and no QProcess: ``freecadcmd`` has no Qt event loop (L2). The run lives in a module registry; every
fem.solve, fem.status and fem.cancel call advances every run: it polls the process, starts the next command once
the previous one exited with 0, and finds the runs whose document, analysis or solver is gone. Such a run is
"orphaned": its process is killed and its results are never loaded, not even into a new document of the same
name. ``fem.status`` loads a finished run's results the first time it sees it, in one transaction on the calling
thread, with the solver's own tools; never again after that. Commands that exit with 0 but leave no result (Elmer's
loader ignores a missing or unreadable result file) are a failed load, the document unchanged.

Each command's output goes to ``solver.log`` in the run's working directory (no pipe that could fill and block the
solver); fem.status returns a bounded tail. Each command starts in its own process group, so fem.cancel and an
orphaned run kill the solver with any child it started, and then reap it. A command that exits has its group killed
before it is reaped (its zombie still holds the group id), so a background child it left dies with it. When FreeCAD
exits normally (Python's atexit), every running solver is killed and reaped too; ``headless_serve.py``, which ends
with ``os._exit``, calls ``_kill_all`` itself; a process killed outright skips it, and its solvers keep running.

A finished run keeps its working directory (input, results, log) until a new ``fem.solve`` or ``fem.write_input``
of its solver replaces it (``release``): then the run is forgotten and its directory removed. A run whose document,
analysis or solver is gone drops its references at once; the next fem.status reports it one last time, then it is
forgotten and its directory removed; nobody asking, any fem.* run call forgets it ``_DETACHED_GRACE`` seconds after.
When a load puts the solver's WorkingDirectory back to the run's, the directory it replaces (a fem.write_input made
during the run) is removed. Only directories this process made (``fem_solver._MADE``) that no active run uses are
removed: another session may run a solver in one it made for the same saved document."""

import atexit
import importlib
import importlib.util
import os
import shutil
import signal
# Audited: only runs the solver commands of fem_solver.prepare, argument lists without a shell (added nosec B404)
import subprocess  # nosec B404
import time
import uuid

import FreeCAD as App

from .. import executor, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import fem_common as fc
from . import fem_solver
from .partdesign import _with_example

RUNNING, DONE, FAILED, CANCELLED, ORPHANED = "running", "done", "failed", "cancelled", "orphaned"
_FINISHED = "finished"  # every command exited with 0, the results are not loaded yet (fem.status loads them)
LOG = "solver.log"
_TAIL_LINES = 20
_TAIL_BYTES = 4096
_MYSTRAN_READER = "hfcMystranNeuIn"  # femsolver/mystran/tasks.py loads Mystran's results with it
_DETACHED_GRACE = 300  # seconds a run whose objects are gone stays reportable when nobody asks fem.status for it
_RUNS = {}  # run id: _Run


class _Run:
    def __init__(self, doc, solver, analysis, prepared):
        self.id = uuid.uuid4().hex
        self.doc, self.doc_name = doc, doc.Name
        self.solver, self.solver_name = solver, solver.Name
        self.analysis, self.analysis_name = analysis, analysis.Name
        self.prepared = prepared
        self.log = os.path.join(prepared.working_dir, LOG)
        self.step = 0  # index of the current (or last) command
        self.process = None
        self.state = RUNNING
        self.exit_code = None
        self.message = None
        self.results = []
        self.detached_at = None  # time.monotonic() when its document, analysis or solver was found gone

    def start(self):
        """Start the current command, its output appended to the log."""
        command = self.prepared.commands[self.step]
        with open(self.log, "ab") as log:
            log.write(("$ %s\n" % subprocess.list2cmdline(command)).encode())
            log.flush()
            # Audited: fem_solver.prepare requires each program found and builds the arguments itself, no shell
            # (added nosec B603)
            self.process = subprocess.Popen(command, cwd=self.prepared.working_dir,  # nosec B603
                                            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                            start_new_session=True,
                                            env=dict(os.environ, **self.prepared.env))  # fmt: skip

    def kill(self):
        """Kill the running command and every process of its group, then reap it (no zombie). A command already
        reaped had its group killed then (``poll``)."""
        if self.process is None or self.process.returncode is not None:
            return
        _kill_group(self.process)  # not reaped yet, so its pid (and group id) is still ours
        self.process.wait()

    def poll(self):
        """The current command's exit code, or None while it runs. An exited command is not reaped before its process
        group is killed: its zombie still holds the group id, so a background child it left is killed, and nothing
        else."""
        process = self.process
        if process.returncode is not None or not hasattr(os, "waitid"):
            return process.poll()
        try:
            if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
                return None
        except ChildProcessError:  # reaped elsewhere: Popen.wait reports it
            return process.wait()
        _kill_group(process)
        return process.wait()

    def gone(self):
        """Why the run's document, analysis or solver is no longer the one it started with, or None."""
        if App.listDocuments().get(self.doc_name) is not self.doc:
            return "the document %r was closed" % self.doc_name
        if self.doc.getObject(self.solver_name) is not self.solver:
            return "the solver %r was deleted" % self.solver_name
        if self.doc.getObject(self.analysis_name) is not self.analysis:
            return "the analysis %r was deleted" % self.analysis_name
        if fc.analysis_of(self.solver) is not self.analysis:
            return "the solver %r is no longer in the analysis %r" % (self.solver_name, self.analysis_name)
        return None

    def advance(self):
        """Poll: start the next command after a 0 exit, stop at a failure, orphan a run whose objects are gone (and
        drop the references of any run whose objects are gone)."""
        if self.solver is None:  # detached: its objects are gone
            return
        reason = self.gone()
        if reason is not None:
            if self.state in (RUNNING, _FINISHED):
                self.kill()
                self.state, self.message = ORPHANED, "%s; the run was stopped and its results are not loaded" % reason
            self.doc = self.solver = self.analysis = None
            self.detached_at = time.monotonic()
            return
        if self.state not in (RUNNING, _FINISHED):
            return
        while self.state == RUNNING:
            code = self.poll()
            if code is None:
                return
            self.exit_code = code
            if code != 0:
                self.state = FAILED
                self.message = "%s exited with code %d" % (os.path.basename(self.prepared.commands[self.step][0]),
                                                           code)  # fmt: skip
            elif self.step + 1 == len(self.prepared.commands):
                self.state = _FINISHED
            else:
                self.step += 1
                self.exit_code = None
                try:
                    self.start()
                except OSError as exc:
                    self.state, self.message = FAILED, "could not start %s: %s" % (
                        self.prepared.commands[self.step][0], exc)

    def tail(self):
        try:
            with open(self.log, "rb") as log:
                log.seek(max(0, os.path.getsize(self.log) - _TAIL_BYTES))
                text = log.read().decode("utf-8", "replace")
        except OSError:
            return ""
        return "\n".join(text.splitlines()[-_TAIL_LINES:])

    def report(self):
        state = RUNNING if self.state == _FINISHED else self.state
        result = {"run": self.id, "state": state, "document": self.doc_name, "solver": self.solver_name,
                  "kind": self.prepared.kind, "working_dir": self.prepared.working_dir, "log": self.log,
                  "step": self.step + 1, "steps": len(self.prepared.commands), "exit_code": self.exit_code,
                  "log_tail": self.tail(), "results": self.results}  # fmt: skip
        if self.message:
            result["message"] = self.message
        return result


def _kill_group(process):
    try:
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass


def _advance_all():
    """Advance every run; forget a run whose objects are gone once its grace is over."""
    for run in list(_RUNS.values()):
        run.advance()
        if run.detached_at is not None and time.monotonic() - run.detached_at >= _DETACHED_GRACE:
            _forget(run)


def _active_dirs():
    return {os.path.realpath(run.prepared.working_dir) for run in _RUNS.values() if run.state in (RUNNING, _FINISHED)}


def _remove(folder):
    """Remove ``folder`` if this process made it (``fem_solver._MADE``) and no active run uses it."""
    real = os.path.realpath(folder) if folder else ""
    if real in fem_solver._MADE and real not in _active_dirs():
        shutil.rmtree(real, ignore_errors=True)
        fem_solver._MADE.discard(real)


def _forget(run):
    _RUNS.pop(run.id, None)
    _remove(run.prepared.working_dir)


def release(solver, previous):
    """A new input of ``solver`` replaced its working directory ``previous``: forget the solver's finished runs and
    remove their directories and ``previous``, each only if it is ours and no active run uses it."""
    folders = {previous}
    for run in [r for r in _RUNS.values() if r.solver is solver and r.state not in (RUNNING, _FINISHED)]:
        folders.add(run.prepared.working_dir)
        del _RUNS[run.id]
    for folder in folders - {solver.WorkingDirectory}:
        _remove(folder)


@atexit.register
def _kill_all():
    """At FreeCAD's exit, kill and reap every running solver."""
    for run in _RUNS.values():
        if run.state == RUNNING:
            run.kill()
            run.state, run.message = CANCELLED, "FreeCAD exited"


def _no_open_transaction(tool, reason="a started solver cannot be rolled back"):
    """A started solver cannot be rolled back, and loading results is its own undo step: refuse inside a batch."""
    if App.getActiveTransaction() is not None:
        raise ToolError(INVALID_PARAMS, "%s cannot run inside a batch or another open transaction: %s; call it on "
                        "its own" % (tool, reason), {"path": "params"})  # fmt: skip


def _find_run(params):
    run = _RUNS.get(params["run"])
    if run is None:
        raise ToolError(BAD_REFERENCE, "params.run: no FEM run %r in this FreeCAD session; fem.solve returns the id. "
                        "A finished run is forgotten when a new fem.solve or fem.write_input of its solver replaces "
                        "it, and a run whose document or solver is gone after fem.status reported it, or %d s after "
                        "it was found gone" % (params["run"], _DETACHED_GRACE), {"path": "params.run"})  # fmt: skip
    return run


# --- fem.solve -----------------------------------------------------------------------------------------------------


def _check_mystran(tool):
    """Mystran's programs (the S2 error), then FEM's Mystran result reader, which FreeCAD does not ship."""
    for name in fem_solver._PROGRAMS["mystran"]:
        fc.require_binary(tool, name)
    if importlib.util.find_spec(_MYSTRAN_READER) is None:
        raise ToolError(EXECUTION_ERROR, "%s needs Mystran's result reader, the %s Python module, which FEM imports "
                        "to load Mystran's results and FreeCAD does not ship. Install it in FreeCAD's Python; "
                        "nothing was changed" % (tool, _MYSTRAN_READER),
                        {"binary": _MYSTRAN_READER, "install": "the %s Python module" % _MYSTRAN_READER})  # fmt: skip


def solve(params):
    _no_open_transaction("fem.solve")
    _advance_all()
    doc = refs.find_document(params.get("document"))
    solver = fem_solver.find_solver(doc, params.get("solver"))
    active = next((r for r in _RUNS.values() if r.solver is solver and r.state in (RUNNING, _FINISHED)), None)
    if active is not None:
        what = "is still running" if active.state == RUNNING else "finished; read it with fem.status"
        raise ToolError(INVALID_PARAMS, "params.solver: the run %s of %r %s. Cancel it with fem.cancel or wait for it "
                        "(fem.status)" % (active.id, solver.Name, what),
                        {"path": "params.solver", "run": active.id})  # fmt: skip
    if fc.fem_type(solver) == "Fem::SolverMystran":
        _check_mystran("fem.solve")
    previous, started = solver.WorkingDirectory, []

    def body(tx):
        prepared = fem_solver.prepare("fem.solve", solver, programs=True)
        run = _Run(doc, solver, fc.analysis_of(solver), prepared)
        started.append(run)
        try:
            run.start()
        except OSError as exc:
            raise ToolError(EXECUTION_ERROR, "fem.solve could not start %s: %s; nothing was changed"
                            % (prepared.commands[0][0], exc)) from exc  # fmt: skip
        return {}

    try:
        result = executor.run_transaction(doc, "fem.solve", body)
    except BaseException:
        for run in started:
            run.kill()
            shutil.rmtree(run.prepared.working_dir, ignore_errors=True)
        raise
    run = started[0]
    _RUNS[run.id] = run
    release(solver, previous)
    report = run.report()
    del report["log_tail"], report["results"], report["exit_code"]
    return dict(result, **dict(report, analysis=run.analysis_name, commands=run.prepared.commands))


# --- fem.status ----------------------------------------------------------------------------------------------------


def _load_elmer(run):
    """``ElmerTools.update_properties``. Its ``_load_vtk_results`` sets a new pipeline's view defaults without
    checking GuiUp (L8), after the results are read: headless a pipeline made by this load has no ViewObject, so
    only that fails. Any other AttributeError (a reused pipeline is never given view defaults) is a failed load.
    It ignores a missing or unreadable result file, so no result file, or a pipeline with no points, is a failed
    load too (a reused pipeline would keep the previous run's data). Reading data into a pipeline touches it, so a
    reused pipeline that was up to date before and is not touched after was not read into: a failed load (L17)."""
    from femsolver.elmer import writer

    tools = run.prepared.tools
    folder = os.path.join(run.prepared.working_dir, writer.RESULT_DIRECTORY)
    found = os.listdir(folder) if os.path.isdir(folder) else []
    if not any(name.endswith(tools._result_format) for name in found):
        raise ToolError(EXECUTION_ERROR, "ElmerSolver exited with 0 but left no result: no %s file in %s"
                        % (tools._result_format, folder))  # fmt: skip
    before = {o.Name for o in tools.obj.Results}
    reused = [r for r in tools.obj.Results if r.isDerivedFrom("Fem::FemPostPipeline")][-1:]
    reused = [r for r in reused if "Touched" not in r.State]  # an up-to-date pipeline FEM may load into
    try:
        tools._load_vtk_results()
    except AttributeError:
        made = [r for r in tools.obj.Results if r.Name not in before and r.isDerivedFrom("Fem::FemPostPipeline")]
        if App.GuiUp or len(made) != 1 or made[0].ViewObject is not None:
            raise
    pipelines = [r for r in tools.obj.Results if r.isDerivedFrom("Fem::FemPostPipeline")]
    if reused and pipelines[-1:] == reused and "Touched" not in reused[0].State:
        raise ToolError(EXECUTION_ERROR, "ElmerSolver exited with 0, but FreeCAD's loader did not read its result "
                        "into %s, which still holds the previous run's data" % reused[0].Name)  # fmt: skip
    if not pipelines or not pipelines[-1].Data.GetNumberOfPoints():  # FEM loads into the last one
        raise ToolError(EXECUTION_ERROR, "ElmerSolver exited with 0 but left no result: the result in %s has no "
                        "points" % folder)  # fmt: skip
    tools._load_dat_results()


def _load_mystran(run):
    """femsolver/mystran/tasks.py ``Results.load_results``, without its purge and recompute."""
    neu = os.path.splitext(run.prepared.input_file)[0] + ".NEU"
    if not os.path.isfile(neu):
        raise ToolError(EXECUTION_ERROR, "Mystran wrote no results (%s)" % neu)
    importlib.import_module(_MYSTRAN_READER).import_neu(neu)
    displacement = run.doc.getObject("Displacement0")
    if displacement is not None:
        run.analysis.addObject(displacement)


def _load(run):
    """Load a finished run's results with the solver's own tools; (result names, verification)."""
    solver, tools, replaced = run.solver, run.prepared.tools, []

    def body(tx):
        if solver.WorkingDirectory != run.prepared.working_dir:  # e.g. fem.solve was undone, or fem.write_input ran
            replaced.append(solver.WorkingDirectory)
            solver.WorkingDirectory = run.prepared.working_dir
        if run.prepared.kind == "elmer":
            _load_elmer(run)
        elif run.prepared.kind == "mystran":
            _load_mystran(run)
        else:
            tools.update_properties()
        return {}

    names = {o.Name for o in run.doc.Objects}
    result = executor.run_transaction(run.doc, "fem.status", body)
    for folder in replaced:  # nothing refers to it any more
        _remove(folder)
    found = [o.Name for o in solver.Results] or sorted({o.Name for o in run.doc.Objects} - names)
    return found, result["verification"]


def status(params):
    _no_open_transaction("fem.status")
    run = _find_run(params)
    _advance_all()
    verification = None
    if run.state == _FINISHED:
        try:
            run.results, verification = _load(run)
            run.state = DONE
        except Exception as exc:
            run.state = FAILED
            run.message = "the solver finished, but loading its results failed: %s" % (
                exc.message if isinstance(exc, ToolError) else "%s: %s" % (type(exc).__name__, exc))
    result = run.report()
    if verification is not None:
        result["verification"] = verification
    if run.solver is None:  # its objects are gone: this was its last report
        _forget(run)
    return result


# --- fem.cancel ----------------------------------------------------------------------------------------------------


def cancel(params):
    run = _find_run(params)
    _advance_all()
    if run.state != RUNNING:
        state = "finished" if run.state == _FINISHED else run.state
        raise ToolError(INVALID_PARAMS, "params.run: the run %s is %s%s; only a running run can be cancelled"
                        % (run.id, state, " (fem.status loads its results)" if run.state == _FINISHED else ""),
                        {"path": "params.run", "state": state})  # fmt: skip
    run.kill()
    run.exit_code = run.process.returncode
    run.state, run.message = CANCELLED, "cancelled by fem.cancel"
    return run.report()


# --- registration --------------------------------------------------------------------------------------------------

_RUN_PARAM = {"type": "string", "description": "The run id that fem.solve returned."}
_RUN_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["run"], "properties": {"run": _RUN_PARAM}}

_TOOLS = (
    ("fem.solve", solve,
     ("Run a FEM solver asynchronously: writes its input into a new directory under the system temp dir, starts the "
      "solver program(s) and returns a run id at once. Follow it with fem.status (which loads the results, once, "
      "when the run is done) and stop it with fem.cancel. One run per solver at a time; a new run removes the "
      "solver's previous working directory and forgets its finished runs. A missing program "
      "(CalculiX ccx; ElmerGrid and ElmerSolver; z88r; mystran with pyNastran) fails before anything changes. Not "
      "inside a batch.", {"solver": "SolverCalculiX"}),
     fc.schema([], {"solver": fem_solver._SOLVER_PARAM})),
    ("fem.status", status,
     ("State of a FEM run: running, done, failed (with the exit code), cancelled or orphaned (its document, "
      "analysis or solver was closed or deleted: stopped, never loaded); the command step, the log file and the "
      "last lines of the solver's output. The first call that sees the run done loads its results into the "
      "solver's Results, as one undo step.", {"run": "0f6c..."}),
     _RUN_SCHEMA),
    ("fem.cancel", cancel,
     ("Stop a running FEM run: kills the solver (and the processes it started). The document is unchanged. A run "
      "that is no longer running cannot be cancelled.", {"run": "0f6c..."}),
     _RUN_SCHEMA),
)  # fmt: skip


def register(registry):
    # Not registry-mutating: fem.solve and fem.status open their own transaction, so that a started solver is never
    # left behind by a rolled-back call, and fem.status changes the document only when it loads results.
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func)
