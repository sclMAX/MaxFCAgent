# SPDX-License-Identifier: LGPL-3.0-only
"""Shared helpers of the fem.* tools (wave 10 T1, odd/tasks/wave10-fem.md): references, the analysis, the external
programs (S2) and the solvers' working directory.

A reference is an object name or label (every element of the first asked kind its shape has) or {object, sub};
FEM reads one kind of element per object (``femutils.get_refshape_type``), so a mix is refused. A new object goes
into the analysis named in ``analysis``, or the document's only one.

Programs are looked up in the FEM preferences, read only from groups that already exist (``ParamGet`` creates a
missing group, L2), then in the FreeCAD bundle's ``bin`` and on ``PATH``. Netgen is a Python module run by a Python
interpreter (FEM's ``NetgenPythonPath``), probed from an empty directory, its hit kept per interpreter file and a
timeout for a few minutes; Mystran's writer imports ``pyNastran`` into FreeCAD's own Python. A
missing one is an execution error naming what to install, raised before any change. Nothing here imports
``femmesh.netgentools``: it opens its preference group when imported."""

import importlib.util
import os
import re
import shutil
# Audited: only runs a Python interpreter with a fixed argument list and no shell (added nosec B404)
import subprocess  # nosec B404
import tempfile
import time

import FreeCAD as App

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import draft_common as dc
from .document import DOCUMENT_PARAM

invalid, positive, shaped = dc.invalid, dc.positive, dc.shaped
ANALYSIS = "Fem::FemAnalysis"
_LISTS = {"Solid": "Solids", "Face": "Faces", "Edge": "Edges", "Vertex": "Vertexes"}
_SOLID = re.compile(r"^Solid([1-9][0-9]*)$")
_PROBE_TIMEOUT = 10  # seconds for a Python interpreter to try "import netgen"
_PROBE_RETRY = 300  # seconds before an interpreter whose probe timed out is probed again
# (real path, mtime) of a Python interpreter: True (imports netgen) or the time.monotonic() its probe timed out. A
# miss is not kept, so a later install is seen; a hit is, and a timeout for _PROBE_RETRY, so a lookup does not
# block the calling (GUI) thread on every call, and a slow cold start or a later install is seen after a while.
_NETGEN_PROBES = {}

# name: (FEM preference group, key, what to install). The keys are femsolver/settings.py's and gmshtools.py's.
BINARIES = {
    "ccx": ("Ccx", "ccxBinaryPath", "CalculiX (the ccx program, e.g. the calculix-ccx package)"),
    "gmsh": ("Gmsh", "gmshBinaryPath", "Gmsh (the gmsh program)"),
    "ElmerSolver": ("Elmer", "elmerBinaryPath", "Elmer FEM (the ElmerSolver program, elmerfem package)"),
    "ElmerGrid": ("Elmer", "gridBinaryPath", "Elmer FEM (the ElmerGrid program, elmerfem package)"),
    "z88r": ("Z88", "z88BinaryPath", "Z88 (the z88r program)"),
    "mystran": ("Mystran", "mystranBinaryPath", "MYSTRAN (the mystran program)"),
    "netgen": ("Netgen", "NetgenPythonPath", "Netgen's Python module (netgen, e.g. pip install netgen-mesher) for "
               "FreeCAD's bundled python or the Python set in the FEM preference NetgenPythonPath"),
    "pyNastran": (None, None, "the pyNastran Python module in FreeCAD's own Python (pip install pyNastran)"),
}  # fmt: skip
_WHERE = "the FEM preferences (BaseApp/Preferences/Mod/Fem/%s %s), FreeCAD's bin folder or PATH"


def schema(required, properties):
    """Input schema of a fem.* tool: ``properties`` plus ``document``."""
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


ANALYSIS_PARAM = {"type": "string", "description": "Name or label of the FEM analysis to add it to; default: the "
                  "document's only analysis."}  # fmt: skip
NAME_PARAM = {"type": "string", "description": "Label of the new object; default: FreeCAD's."}


def ref_schema(kinds, description):
    """Schema of a list of references to ``kinds`` elements."""
    return {"type": "array", "items": {"type": ["string", "object"], "additionalProperties": False,
            "required": ["object", "sub"], "properties": dc.SUB_REF["properties"]},
            "description": "%s Each a name or label (every %s of its shape) or {object, sub: %s1}; one kind of "
                           "element per object." % (description, " or ".join(k.lower() for k in kinds),
                                                    kinds[0])}  # fmt: skip


# --- references ----------------------------------------------------------------------------------------------------


def _element(obj, sub, path, kinds):
    """``sub`` checked to be one of ``kinds`` of ``obj``'s shape (refs.subelement, plus solids)."""
    match = _SOLID.match(sub)
    others = tuple(k for k in kinds if k != "Solid")
    if match is None and others:
        return refs.subelement(obj, sub, path, others)
    if match is not None and "Solid" in kinds and int(match.group(1)) <= len(obj.Shape.Solids):
        return sub
    valid = ["%s1..%s%d" % (k, k, len(getattr(obj.Shape, _LISTS[k]))) for k in kinds]
    raise ToolError(BAD_REFERENCE, "%s: %r is not a valid element of %s; valid: %s" % (path, sub, obj.Name,
                    ", ".join(valid)), {"path": path, "valid": valid})  # fmt: skip


def references(doc, items, path, kinds):
    """The ``References`` value (App::PropertyLinkSubListGlobal) of ``items``: ``[(object, (sub, ...)), ...]`` in
    order, one entry per object. A name or label gives every element of the first of ``kinds`` its shape has."""
    found = {}
    for i, ref in enumerate(items):
        where = "%s[%d]" % (path, i)
        if isinstance(ref, str):
            obj = shaped(doc, ref, where)
            kind = next((k for k in kinds if getattr(obj.Shape, _LISTS[k])), None)
            if kind is None:
                raise invalid(where, "%r has no %s" % (obj.Name, " or ".join(k.lower() for k in kinds)))
            subs = ["%s%d" % (kind, n + 1) for n in range(len(getattr(obj.Shape, _LISTS[kind])))]
        else:
            obj = shaped(doc, ref["object"], where + ".object")
            subs = [_element(obj, ref["sub"], where + ".sub", kinds)]
        entry = found.setdefault(obj.Name, (obj, []))[1]
        for sub in subs:
            if entry and re.sub(r"\d+$", "", sub) != re.sub(r"\d+$", "", entry[0]):
                raise invalid(where + ("" if isinstance(ref, str) else ".sub"), "%s of %s mixes element kinds with "
                              "%s: FEM reads one kind per object" % (sub, obj.Name, entry[0]))  # fmt: skip
            if sub not in entry:
                entry.append(sub)
    return [(obj, tuple(subs)) for obj, subs in found.values()]


def report_references(value):
    return [{"object": obj.Name, "subs": list(subs)} for obj, subs in value]


# --- the analysis --------------------------------------------------------------------------------------------------


def find_analysis(doc, ref=None, path="params.analysis"):
    """The analysis named or labelled ``ref``, or the document's only one."""
    if ref is not None:
        return refs.find_object(doc, ref, path, ANALYSIS, "FEM analysis")
    found = [o for o in doc.Objects if o.isDerivedFrom(ANALYSIS)]
    if len(found) == 1:
        return found[0]
    if not found:
        raise invalid(path, "the document has no FEM analysis; create one with fem.analysis")
    names = [o.Name for o in found]
    raise ToolError(INVALID_PARAMS, "%s: the document has %d FEM analyses (%s); name one" % (path, len(found),
                    ", ".join(names)), {"path": path, "options": names})  # fmt: skip


def analysis_of(obj):
    """The analysis ``obj`` is a member of, or None."""
    return next((o for o in obj.InList if o.isDerivedFrom(ANALYSIS) and obj in o.Group), None)


def add_to_analysis(analysis, obj):
    analysis.addObject(obj)
    if obj not in analysis.Group:
        raise ToolError(EXECUTION_ERROR, "the FEM analysis %r did not take %r" % (analysis.Name, obj.Name))


def fem_type(obj):
    """FEM's own type of ``obj`` (its proxy's Type, e.g. Fem::MaterialCommon) or its TypeId."""
    from femtools import femutils

    return femutils.type_of_obj(obj)


def report(obj):
    """Name, types and analysis of a FEM object; its references if it has some. Call after a recompute."""
    result = {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, "fem_type": fem_type(obj)}
    analysis = analysis_of(obj)
    result["analysis"] = analysis.Name if analysis is not None else None
    if "References" in obj.PropertiesList:
        result["references"] = report_references(obj.References)
    return result


def run(tool, make):
    """The tool function: ``make(doc, analysis, params)`` makes the object, which goes into the analysis (found
    before anything changes), and is reported by ``report`` with ``make``'s extra fields."""

    def call(params):
        doc = refs.find_document(params.get("document"))
        analysis = find_analysis(doc, params.get("analysis"))
        obj, extra = make(doc, params)
        if "name" in params:
            obj.Label = params["name"]
        add_to_analysis(analysis, obj)
        doc.recompute()
        if "Invalid" in obj.State or "Error" in obj.State:
            raise ToolError(EXECUTION_ERROR, "%s: %s has an error: %s" % (tool, obj.Name, obj.getStatusString()))
        # Audited: ``extra`` is what ``make`` returned, not Django's QuerySet.extra; no SQL here (added nosec B610)
        return dict(report(obj), **extra(obj))  # nosec B610

    return call


# --- external programs (S2) ----------------------------------------------------------------------------------------


def _preference(group, key):
    """The FEM preference ``group``/``key``, or "" when it or one of its groups is not set; creates no group."""
    node = App.ParamGet("User parameter:BaseApp")
    for name in ("Preferences", "Mod", "Fem", group):
        if not node.HasGroup(name):
            return ""
        node = node.GetGroup(name)
    return node.GetString(key)


def _program(candidate):
    """The real path of an executable ``candidate`` (a path, or a name on PATH), or None."""
    if not candidate:
        return None
    path = candidate if os.path.dirname(candidate) else shutil.which(candidate)
    if path and os.path.isfile(path) and os.access(path, os.X_OK):
        return os.path.realpath(path)
    return None


def _imports_netgen(python):
    """True, False or "timeout": whether ``python`` imports netgen. Run as FEM runs Netgen (netgentools.py: ``-E``,
    the inherited environment), from a new empty directory, since ``-c`` puts the working directory first on
    sys.path and a netgen planted there would run."""
    try:
        key = (python, os.stat(python).st_mtime_ns)
    except OSError:
        return False
    cached = _NETGEN_PROBES.get(key)
    if cached is True:
        return True
    if cached is not None and time.monotonic() - cached < _PROBE_RETRY:
        return "timeout"
    try:  # an unusable temp dir is a miss, like an interpreter that cannot start
        with tempfile.TemporaryDirectory(prefix="maxfcagent-netgen-probe-") as empty:
            # Audited: an existing executable from the user's preferences, FreeCAD's bin or PATH, fixed arguments, no
            # shell (added nosec B603)
            found = subprocess.run([python, "-E", "-c", "import netgen"], cwd=empty,  # nosec B603
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=_PROBE_TIMEOUT).returncode == 0  # fmt: skip
    except subprocess.TimeoutExpired:
        _NETGEN_PROBES[key] = time.monotonic()
        return "timeout"
    except OSError:
        return False
    if found:
        _NETGEN_PROBES[key] = True
    return found


def _netgen():
    """(the first Python interpreter that imports netgen or None, the interpreters whose probe timed out)."""
    group, key, _ = BINARIES["netgen"]
    bundled = os.path.join(App.getHomePath(), "bin", "python")
    candidates = (_preference(group, key), bundled, shutil.which("python3"))
    timed_out = []
    for python in filter(None, map(_program, candidates)):
        found = _imports_netgen(python)
        if found is True:
            return python, timed_out
        if found == "timeout" and python not in timed_out:
            timed_out.append(python)
    return None, timed_out


def find_binary(name):
    """The real path of program ``name`` (a key of BINARIES), or None: the FEM preference, then FreeCAD's bin, then
    PATH. For netgen, the first of those Python interpreters that imports netgen; for pyNastran, the module's file
    in FreeCAD's Python. Writes no preference."""
    group, key, _ = BINARIES[name]
    if name == "pyNastran":
        spec = importlib.util.find_spec("pyNastran")
        return os.path.realpath(spec.origin) if spec is not None and spec.origin else None
    if name == "netgen":
        return _netgen()[0]
    candidates = (_preference(group, key), os.path.join(App.getHomePath(), "bin", name), shutil.which(name))
    return next((p for p in map(_program, candidates) if p), None)


def require_binary(tool, name):
    """``find_binary(name)``, or the S2 error naming what to install (raise it before any change)."""
    found, timed_out = _netgen() if name == "netgen" else (find_binary(name), [])
    if found is not None:
        return found
    group, key, install = BINARIES[name]
    where = "FreeCAD's Python" if group is None else _WHERE % (group, key)
    details = {"binary": name, "install": install}
    slow = ""
    if timed_out:
        details["timed_out"] = timed_out
        slow = (" (%s timed out after %g s trying to import netgen; not tried again for %g s or until it changes)"
                % (", ".join(timed_out), _PROBE_TIMEOUT, _PROBE_RETRY))  # fmt: skip
    raise ToolError(EXECUTION_ERROR, "%s needs %s, which was not found in %s%s. Install it; nothing was changed"
                    % (tool, install, where, slow), details)  # fmt: skip


def working_dir(solver):
    """A new empty directory for ``solver``'s files under the system temp dir: never the FEM preference's place,
    never beside the document (L2). The caller owns it."""
    return os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-fem-%s-" % solver))
