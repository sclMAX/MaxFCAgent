# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 10 (odd/tasks/wave10-fem.md): solver objects, Elmer equations, the solver programs and the solver input (T4,
S2, S6).

The four solvers are CalculiX (the new solver, not the legacy ccxtools one, L2), Elmer, Z88 and Mystran, made with
``ObjectsFem``. Their settings are the solver's or equation's own properties, checked by property type: FreeCAD
clamps an integer constraint silently and takes any value of a free float, so a value that does not read back as
given is refused.

``prepare`` writes a solver's input into a new directory under the system temp dir (``fem_common.working_dir``),
never where the FEM preferences say and never beside the document, and returns what a run needs (T5 reuses it):
the solver's own tools object (``CalculiXTools``, ``ElmerTools``, ``Z88Tools``; None for Mystran, which has none),
the directory, the input file, the command lines to run in order in that directory, and the environment to add.
Nothing here starts a QProcess: Elmer's ``ElmerTools.prepare`` and Z88's ``compute`` wait on one with
``waitForFinished(-1)``, so Elmer's mesh conversion (ElmerGrid) and Z88's test pass are the run's first commands.
After the commands exit with 0, ``tools.update_properties()`` loads the results, on the main thread (L2)."""

import collections
import importlib.metadata
import os
import re
import shutil
# Audited: only asks a solver program its version, with an argument list and no shell (added nosec B404)
import subprocess  # nosec B404
import tempfile

import FreeCAD as App

from .. import executor, fmt, refs
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError, closest
from . import fem_common as fc
from .partdesign import _with_example
from .units import quantity as read_quantity

invalid = fc.invalid
SOLVER = "Fem::FemSolverObjectPython"
# kind: (ObjectsFem maker, FEM type)
_SOLVERS = {"calculix": ("makeSolverCalculiX", "Fem::SolverCalculiX"),
            "elmer": ("makeSolverElmer", "Fem::SolverElmer"), "z88": ("makeSolverZ88", "Fem::SolverZ88"),
            "mystran": ("makeSolverMystran", "Fem::SolverMystran")}  # fmt: skip
_KINDS = {fem_type: kind for kind, (_, fem_type) in _SOLVERS.items()}
# The programs each solver's run needs, in the order they run; Mystran's writer needs pyNastran to write at all.
_PROGRAMS = {"calculix": ("ccx",), "elmer": ("ElmerGrid", "ElmerSolver"), "z88": ("z88r",),
             "mystran": ("mystran", "pyNastran")}  # fmt: skip
_EQUATIONS = {"deformation": "Deformation", "elasticity": "Elasticity", "electric_force": "Electricforce",
              "electrostatic": "Electrostatic", "flow": "Flow", "flux": "Flux", "heat": "Heat",
              "magnetodynamic": "Magnetodynamic", "magnetodynamic_2d": "Magnetodynamic2D",
              "static_current": "StaticCurrent"}  # fmt: skip
_NOT_SETTINGS = ("", "Base", "Worker")  # property groups that are not settings (Label, References, the run's own)
_VERSION_TIMEOUT = 10  # seconds for "<program> -v"
# program: (version flag, pattern of the version in its output); the others have no version option.
_VERSIONS = {"ccx": ("-v", r"Version\s+(\S+)"), "ElmerSolver": ("-v", r"Version:\s*(.*\S)")}

Prepared = collections.namedtuple("Prepared", "kind tools working_dir input_file commands env")
# The working directories this FreeCAD process made (real paths): the only ones fem_run ever removes. Another
# session, with the same saved document open, may run a solver in one it made (L14 R1-002).
_MADE = set()


# --- settings ------------------------------------------------------------------------------------------------------


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _value(obj, prop, value, where):
    """``value`` checked against the type of ``obj.prop``, in the form FreeCAD takes."""
    kind = obj.getTypeIdOfProperty(prop)
    current = getattr(obj, prop)
    if kind == "App::PropertyEnumeration":
        options = obj.getEnumerationsOfProperty(prop)
        if value not in options:
            raise invalid(where, "must be one of %s, got %r" % (", ".join(options), value))
    elif kind == "App::PropertyBool":
        if not isinstance(value, bool):
            raise invalid(where, "must be true or false, got %r" % (value,))
    elif kind in ("App::PropertyInteger", "App::PropertyIntegerConstraint"):
        if not _number(value) or value != int(value):
            raise invalid(where, "must be an integer, got %r" % (value,))
        value = int(value)
    elif kind in ("App::PropertyFloat", "App::PropertyFloatConstraint"):
        if not _number(value):
            raise invalid(where, "must be a number, got %r" % (value,))
    elif kind == "App::PropertyString":
        if not isinstance(value, str):
            raise invalid(where, "must be text, got %r" % (value,))
    elif kind in ("App::PropertyIntegerList", "App::PropertyFloatList"):
        whole = kind == "App::PropertyIntegerList"
        if not isinstance(value, list) or not all(_number(v) and (not whole or v == int(v)) for v in value):
            raise invalid(where, "must be a list of %s, got %r" % ("integers" if whole else "numbers", value))
        value = [int(v) if whole else v for v in value]
    elif isinstance(current, App.Units.Quantity):
        unit = str(current.Unit).split("[", 1)[-1].rstrip("]") or "ratio"
        try:
            quantity = read_quantity(value) if isinstance(value, str) else None
        except ValueError:
            quantity = None
        if quantity is None or quantity.Unit != current.Unit:
            raise invalid(where, "give a quantity of %s with its unit, e.g. \"%s\", got %r"
                          % (unit, App.Units.Quantity(1, current.Unit).UserString, value))  # fmt: skip
        value = quantity
    else:
        raise invalid(where, "is a %s property; settings take choices, numbers, text, lists and quantities" % kind)
    return value


def _reported(value):
    if isinstance(value, App.Units.Quantity):
        return value.UserString
    if isinstance(value, float):
        return fmt.num(value)
    return list(value) if isinstance(value, (list, tuple)) else value


def _set(obj, settings, path):
    """Set ``settings`` ({property: value}) on ``obj``; {property: value read back}. A value FreeCAD changes is
    refused."""
    names = sorted(p for p in obj.PropertiesList if obj.getGroupOfProperty(p) not in _NOT_SETTINGS and p != "Proxy")
    found = {}
    for prop, value in settings.items():
        where = "%s.%s" % (path, prop)
        if prop not in names:
            near = closest(prop, names)
            raise ToolError(INVALID_PARAMS, "%s: %r is not a setting of %s; closest: %s; the settings are %s"
                            % (where, prop, fc.fem_type(obj), ", ".join(near) or "none", ", ".join(names)),
                            {"path": where, "closest": near, "options": names})  # fmt: skip
        given = _value(obj, prop, value, where)
        setattr(obj, prop, given)
        got = getattr(obj, prop)
        if (list(got) if isinstance(got, (list, tuple)) else got) != given:
            raise invalid(where, "is out of range: FreeCAD made %r of %r" % (_reported(got), value))
        found[prop] = _reported(got)
    return found


# --- fem.solver ----------------------------------------------------------------------------------------------------


def _solver(doc, params):
    import ObjectsFem

    kind = params["kind"]
    settings = params.get("settings", {})
    if "AnalysisType" in settings:
        raise invalid("params.settings.AnalysisType", "give it as analysis_type")
    maker, _ = _SOLVERS[kind]
    obj = getattr(ObjectsFem, maker)(doc, maker[len("make"):])
    if "analysis_type" in params:
        if "AnalysisType" not in obj.PropertiesList:
            raise invalid("params.analysis_type", "the %s solver has no analysis type: its equations (fem.equation) "
                          "and settings.SimulationType set what it solves" % kind)  # fmt: skip
        obj.AnalysisType = _value(obj, "AnalysisType", params["analysis_type"], "params.analysis_type")
    found = _set(obj, settings, "params.settings")
    analysis_type = getattr(obj, "AnalysisType", None)
    return obj, lambda obj: {"kind": kind, "analysis_type": analysis_type, "settings": found}


# --- fem.equation --------------------------------------------------------------------------------------------------


def find_solver(doc, ref, path="params.solver", kinds=tuple(_SOLVERS)):
    """The FEM solver named or labelled ``ref`` (one of ``kinds``), or the document's only one."""
    if ref is not None:
        obj = refs.find_object(doc, ref, path, SOLVER, "FEM solver")
        kind = _KINDS.get(fc.fem_type(obj))
        if kind not in kinds:
            raise invalid(path, "%r is a %s; give a %s solver%s" % (obj.Name, fc.fem_type(obj), " or ".join(kinds),
                          " (the legacy ccxtools solver is not supported: use fem.solver kind calculix)"
                          if fc.fem_type(obj) == "Fem::SolverCcxTools" else ""))  # fmt: skip
        return obj
    found = [o for o in doc.Objects if o.isDerivedFrom(SOLVER) and _KINDS.get(fc.fem_type(o)) in kinds]
    if len(found) == 1:
        return found[0]
    what = " or ".join(kinds)
    if not found:
        raise invalid(path, "the document has no %s solver; create one with fem.solver" % what)
    names = [o.Name for o in found]
    raise ToolError(INVALID_PARAMS, "%s: the document has %d %s solvers (%s); name one" % (path, len(found), what,
                    ", ".join(names)), {"path": path, "options": names})  # fmt: skip


def equation(params):
    import ObjectsFem

    doc = refs.find_document(params.get("document"))
    solver = find_solver(doc, params.get("solver"), kinds=("elmer",))
    kind = params["kind"]
    obj = getattr(ObjectsFem, "makeEquation" + _EQUATIONS[kind])(doc, solver)
    if "name" in params:
        obj.Label = params["name"]
    found = _set(obj, params.get("settings", {}), "params.settings")
    doc.recompute()
    return dict(fc.report(obj), kind=kind, solver=solver.Name, settings=found)


# --- fem.solvers ---------------------------------------------------------------------------------------------------


def _version(name, path):
    if name == "pyNastran":
        try:
            return importlib.metadata.version("pyNastran")
        except importlib.metadata.PackageNotFoundError:
            return None
    if name not in _VERSIONS:
        return None
    flag, pattern = _VERSIONS[name]
    try:  # in a new empty directory, removed afterwards: whatever the program writes never lands in FreeCAD's cwd
        with tempfile.TemporaryDirectory(prefix="maxfcagent-version-") as folder:
            # Audited: path is what fem_common.find_binary found, flag is a constant of _VERSIONS, no shell
            # (added nosec B603)
            done = subprocess.run([path, flag], cwd=folder, capture_output=True, text=True,  # nosec B603
                                  errors="replace", timeout=_VERSION_TIMEOUT, stdin=subprocess.DEVNULL)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(pattern, done.stdout + done.stderr, re.M)
    return match.group(1) if match else None


def solvers(params):
    found = {}
    for kind, programs in _PROGRAMS.items():
        found[kind] = {}
        for name in programs:
            path = fc.find_binary(name)
            entry = {"found": path is not None, "path": path, "version": _version(name, path) if path else None}
            if path is None:
                entry["install"] = fc.BINARIES[name][2]
            found[kind][name] = entry
    return found


# --- fem.write_input -----------------------------------------------------------------------------------------------


def _preference_int(group, key, default):
    """The FEM preference ``group``/``key`` read without creating a group (ParamGet creates a missing one, L2)."""
    node = App.ParamGet("User parameter:BaseApp")
    for name in ("Preferences", "Mod", "Fem", group):
        if not node.HasGroup(name):
            return default
        node = node.GetGroup(name)
    return node.GetInt(key, default)


def _checked(tool, solver, programs):
    """(kind, analysis, mesh, program paths), or the refusal; before anything changes."""
    from femtools import membertools

    kind = _KINDS.get(fc.fem_type(solver))
    analysis = fc.analysis_of(solver)
    if analysis is None:
        raise invalid("params.solver", "%r is in no FEM analysis; add it with fem.analysis" % solver.Name)
    needed = _PROGRAMS[kind] if programs else ("pyNastran",) if kind == "mystran" else ()
    paths = {name: fc.require_binary(tool, name) for name in sorted(needed, key=_PROGRAMS[kind].index)}
    try:
        mesh = membertools.get_mesh_to_solve(analysis)
    except App.Base.FreeCADError as exc:
        raise invalid("params.solver", "%s; add one meshed FEM mesh to %r" % (exc, analysis.Name)) from None
    if not mesh.FemMesh.NodeCount:
        raise invalid("params.solver", "the mesh %r has no elements; mesh it first" % mesh.Name)
    if kind == "calculix":
        from femtools.checksanalysis import check_member_for_solver_calculix

        message = check_member_for_solver_calculix(analysis, solver, mesh, membertools.AnalysisMember(analysis))
        if message:
            raise invalid("params.solver", "the analysis %r is not ready for CalculiX: %s"
                          % (analysis.Name, message.strip().replace("\n", " ")))  # fmt: skip
    if kind == "elmer" and not solver.Group:
        raise invalid("params.solver", "the Elmer solver %r has no equation; add one with fem.equation" % solver.Name)
    return kind, analysis, mesh, paths


def _write(kind, solver, analysis, mesh, work):
    """Write the input; (tools, input file)."""
    if kind == "calculix":
        from femsolver.calculix.calculixtools import CalculiXTools

        tools = CalculiXTools(solver)
        tools.prepare()
        return tools, tools.model_file
    if kind == "z88":
        from femsolver.z88.z88tools import Z88Tools

        tools = Z88Tools(solver)
        tools.prepare()
        return tools, os.path.join(work, "z88i1.txt")
    if kind == "elmer":  # ElmerTools.prepare without its ElmerGrid QProcess
        from femsolver.elmer import writer
        from femsolver.elmer.elmertools import ElmerTools

        tools = ElmerTools(solver)
        sif = writer.Writer(solver, work)
        sif.write_solver_input()
        tools.frames_info, tools.frames_values_file = sif.frames_info, sif.frames_values_file
        mesh.FemMesh.write(os.path.join(work, "mesh.unv"))
        tools.model_file = os.path.join(work, writer._SIF_NAME)
        tools._result_format = ".pvd" if solver.SimulationType == "Transient" else ".vtu"  # as compute sets it
        return tools, tools.model_file
    from femmesh import meshsetsgetter  # Mystran: femsolver.mystran.tasks.Prepare, without run.py
    from femsolver.mystran import writer
    from femtools import membertools

    sets = meshsetsgetter.MeshSetsGetter(analysis, solver, mesh, membertools.AnalysisMember(analysis))
    sets.get_mesh_sets()
    path = writer.FemInputWriterMystran(analysis, solver, mesh, sets.member, work).write_solver_input()
    if not path:
        raise ToolError(EXECUTION_ERROR, "the Mystran input writer wrote nothing")
    return None, path


def _commands(kind, solver, work, input_file, paths):
    program = {name: paths.get(name) or fc.find_binary(name) or name for name in _PROGRAMS[kind]}
    if kind == "calculix":
        deck = os.path.splitext(os.path.basename(input_file))[0]
        env = {"OMP_NUM_THREADS": str(_preference_int("Ccx", "AnalysisNumCPUs", os.cpu_count() or 1)),
               "PASTIX_MIXED_PRECISION": "1" if solver.PastixMixedPrecision else "0"}  # fmt: skip
        return [[program["ccx"], "-i", deck]], env
    if kind == "elmer":
        grid = [program["ElmerGrid"], "8", "2", os.path.join(work, "mesh.unv"), "-out", work]
        threads = _preference_int("Elmer", "ThreadsPerTask", 1)
        return [grid, [program["ElmerSolver"]]], {"OMP_NUM_THREADS": str(threads)}
    if kind == "z88":  # the test pass first, then the computation, as Z88Tools.compute runs them
        test = [program["z88r"], "-t", "-" + solver.SolverType]
        compute = [program["z88r"], "-c", "-" + solver.SolverType]
        return ([test] if solver.AnalysisType == "test" else [test, compute]), {}
    return [[program["mystran"], os.path.basename(input_file)]], {}


def prepare(tool, solver, programs=False):
    """Write ``solver``'s input into a new directory under the system temp dir and set its WorkingDirectory there;
    the ``Prepared`` run (see the module doc). Refused before any change when the model is incomplete, Mystran has no
    pyNastran or, with ``programs``, a program of the run is missing (the S2 error). Call inside a transaction."""
    kind, analysis, mesh, paths = _checked(tool, solver, programs)
    work = fc.working_dir(kind)
    _MADE.add(work)
    try:
        solver.WorkingDirectory = work  # before the tools object, which otherwise makes one where preferences say
        tools, input_file = _write(kind, solver, analysis, mesh, work)
        commands, env = _commands(kind, solver, work, input_file, paths)
    except BaseException as exc:
        shutil.rmtree(work, ignore_errors=True)
        if isinstance(exc, ToolError) or not isinstance(exc, Exception):
            raise
        raise ToolError(EXECUTION_ERROR, "%s: writing the %s input failed: %s: %s"
                        % (tool, kind, type(exc).__name__, exc)) from exc  # fmt: skip
    return Prepared(kind, tools, work, input_file, commands, env)


def write_input(params):
    """Its own transaction (not registry-mutating): the new directory is removed if it aborts, and the solver's
    previous one (with its finished runs, fem_run.release) only after it commits."""
    from . import fem_run  # the run registry; fem_run imports this module

    fem_run._no_open_transaction("fem.write_input", "a rollback cannot take back the files it writes and removes")
    doc = refs.find_document(params.get("document"))
    solver = find_solver(doc, params.get("solver"))
    previous, written = solver.WorkingDirectory, []

    def body(tx):
        prepared = prepare("fem.write_input", solver)
        written.append(prepared.working_dir)
        return {"solver": solver.Name, "kind": prepared.kind, "analysis": fc.analysis_of(solver).Name,
                "working_dir": prepared.working_dir, "input_file": prepared.input_file,
                "files": sorted(os.listdir(prepared.working_dir)), "commands": prepared.commands}  # fmt: skip

    try:
        result = executor.run_transaction(doc, "fem.write_input", body)
    except BaseException:
        for folder in written:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    fem_run.release(solver, previous)
    return result


# --- registration --------------------------------------------------------------------------------------------------

_SETTINGS = {"type": "object", "description": "The object's own properties (FreeCAD names): a choice, true/false, a "
             "number, text, a list of numbers or a quantity with its unit (\"500 Hz\"). A value FreeCAD would "
             "change is refused."}  # fmt: skip
_SOLVER_PARAM = {"type": "string", "description": "Name or label of the FEM solver; default: the document's only one."}

_TOOLS = (
    ("fem.solver", fc.run("fem.solver", _solver), True,
     ("FEM solver in the analysis: CalculiX (analysis_type static, frequency, thermomech, check, buckling, "
      "electromagnetic), Elmer (add equations with fem.equation; settings.SimulationType Steady State, Transient or "
      "Scanning), Z88 (static or test) or Mystran (static), with its settings, e.g. CalculiX EigenmodesCount, "
      "GeometricalNonlinearity, MatrixSolverType, TimePeriod; Z88 SolverType. Change one later with object.set.",
      {"kind": "calculix", "analysis_type": "frequency", "settings": {"EigenmodesCount": 5}}),
     fc.schema(["kind"], {"name": fc.NAME_PARAM, "analysis": fc.ANALYSIS_PARAM,
                          "kind": {"enum": list(_SOLVERS), "description": "The solver."},
                          "analysis_type": {"type": "string", "description": "The solver's AnalysisType (not Elmer); "
                                            "default static."},
                          "settings": _SETTINGS})),  # fmt: skip
    ("fem.equation", equation, True,
     ("Elmer equation on an Elmer solver (FEM_Equation*): elasticity, deformation, heat, flow, flux, electrostatic, "
      "electric_force, magnetodynamic, magnetodynamic_2d or static_current, with its settings, e.g. LinearSolverType, "
      "EigenAnalysis, Convection.", {"kind": "elasticity", "settings": {"LinearSolverType": "Direct"}}),
     fc.schema(["kind"], {"name": fc.NAME_PARAM, "kind": {"enum": list(_EQUATIONS), "description": "The equation."},
                          "solver": dict(_SOLVER_PARAM, description="Name or label of the Elmer solver; default: the "
                                         "document's only one."),
                          "settings": _SETTINGS})),  # fmt: skip
    ("fem.solvers", solvers, False,
     ("The programs each FEM solver needs (ccx; ElmerGrid and ElmerSolver; z88r; mystran and pyNastran), looked up "
      "in the FEM preferences, FreeCAD's bin and PATH: found or not, path, version (when the program reports one) "
      "and, if missing, what to install. Writes nothing.", {}),
     {"type": "object", "additionalProperties": False, "properties": {}}),
    ("fem.write_input", write_input, False,  # its own transaction (write_input's doc)
     ("Write a FEM solver's input without running it, into a new directory under the system temp dir (never the "
      "preference's folder or beside the document), and set the solver's WorkingDirectory there. The solver's "
      "previous working directory, when this FreeCAD session made it, is removed with its finished runs "
      "(fem.solve), unless a run still uses it. Returns the files and the commands a run would execute there. "
      "Mystran needs the pyNastran module. Not inside a batch.", {"solver": "SolverCalculiX"}),
     fc.schema([], {"solver": _SOLVER_PARAM})),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
