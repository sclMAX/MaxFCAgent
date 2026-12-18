# SPDX-License-Identifier: LGPL-3.0-only
"""Shared CAM helpers for the cam.* tools (wave 4, odd/tasks/wave4-cam.md T2).

Profile safety (S4, T2): nothing here creates or writes a file in the user's FreeCAD profile.
- ``Path.Tool.camassets.cam_assets.setup()`` is never called. In 26.3 it copies the bundled library
  (``Default.fctl``) into ``<CamAssets>/Tools/Library`` and the 15 bundled ``.fctb`` bits into
  ``<CamAssets>/Tools/Bit`` when those are empty, rewrites bits that lack a shape type, and creates
  ``<CamAssets>/Tools/Shape``; ``<CamAssets>`` is ``<UserAppData>/CamAssets`` unless a preference moves it.
  Headless 26.3 loads every bundled bit, library and shape without it (the asset manager falls back to the
  bundled store), so bits are read from the bundled ``Mod/CAM/Tools/Bit`` directory only.
- The first import of ``Path.Tool`` calls ``Preferences.getDefaultAssetPath``, which creates
  ``<UserAppData>/CamAssets``; ``cam_module`` runs CAM imports with that ``mkdir`` left out.
- ``MachineFactory.get_config_directory`` (it creates ``<CamAssets>/Machines``) is never reached: no tool
  sets a Job ``Machine``, and job templates that name one are refused.
"""

import contextlib
import importlib
import pathlib
import re
import sys

import FreeCAD as App

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError, closest

JOB_PARAM = {"type": "string", "description": "Job name or label; may be left out when the document has one Job."}
TOOL_CONTROLLER_PARAM = {"type": "string", "description": "Tool controller name or label; may be left out when "
                         "the Job has one."}  # fmt: skip

_RAPID = ("G0", "G00")
_AXES = ("X", "Y", "Z", "A", "B", "C")


def invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _asset_path_without_mkdir():
    return pathlib.Path(App.getUserAppDataDir()) / "CamAssets"


def cam_module(name):
    """Import a CAM module (``Path.Main.Job``, ``Path.Op.Profile``...) without the profile side effect of
    the first ``Path.Tool`` import (see the module doc)."""
    if name in sys.modules:
        return sys.modules[name]
    import Path.Preferences as prefs

    original = prefs.getDefaultAssetPath
    prefs.getDefaultAssetPath = _asset_path_without_mkdir
    try:
        return importlib.import_module(name)
    finally:
        prefs.getDefaultAssetPath = original


@contextlib.contextmanager
def active(doc):
    """CAM creators add objects to ``App.ActiveDocument``: make ``doc`` active, then restore the previous one."""
    previous = App.ActiveDocument
    if previous is None or previous.Name != doc.Name:
        App.setActiveDocument(doc.Name)
    try:
        yield
    finally:
        if previous is not None and previous.Name != doc.Name and previous.Name in App.listDocuments():
            App.setActiveDocument(previous.Name)


@contextlib.contextmanager
def _no_user_input():
    """With the CAM GUI loaded, a new op takes the tool controller selected in the tree (and deselects it) or
    opens a chooser dialog when the Job has several; the tools pick it themselves."""
    utils = cam_module("PathScripts.PathUtils")
    saved, utils.UserInput = utils.UserInput, None
    try:
        yield
    finally:
        utils.UserInput = saved


def jobs(doc):
    job_class = cam_module("Path.Main.Job").ObjectJob
    return [o for o in doc.Objects if isinstance(getattr(o, "Proxy", None), job_class)]


def _pick(candidates, ref, path, what, extra=""):
    """The candidate named or labelled ``ref``; else a bad_reference listing them."""
    for obj in candidates:
        if obj.Name == ref:
            return obj
    for obj in candidates:
        if obj.Label == ref:
            return obj
    names = [o.Name for o in candidates]
    labels = {o.Label: o.Name for o in candidates}
    near = []
    for match in closest(ref, names + list(labels)):
        if labels.get(match, match) not in near:
            near.append(labels.get(match, match))
    message = "%s %r not found%s" % (what, ref, extra)
    if near:
        message += "; closest: %s" % ", ".join(near)
    message += "; options: %s" % (", ".join(names) or "none")
    return ToolError(BAD_REFERENCE, message, {"path": path, "closest": near, "options": names})


def find_job(doc, ref=None, path="params.job"):
    """The Job named or labelled ``ref``; without ``ref``, the document's only Job."""
    found = jobs(doc)
    if ref is not None:
        job = _pick(found, ref, path, "CAM Job", " in document %r" % doc.Name)
        if isinstance(job, ToolError):
            raise job
        return job
    if len(found) == 1:
        return found[0]
    if not found:
        raise ToolError(BAD_REFERENCE, "%s: document %r has no CAM Job; call cam.job_create first" % (path, doc.Name),
                        {"path": path, "options": []})  # fmt: skip
    names = [o.Name for o in found]
    raise ToolError(BAD_REFERENCE, "%s: document %r has %d CAM Jobs; name one of: %s" % (path, doc.Name, len(found),
                    ", ".join(names)), {"path": path, "options": names})  # fmt: skip


def original(job, clone):
    """The user's object a Model clone was made from."""
    return job.Proxy.baseObject(job, clone)


def model_clone(job, ref, path):
    """The Job's Model clone of the object named or labelled ``ref`` (the original or the clone itself)."""
    for clone in job.Model.Group:
        base = original(job, clone)
        if ref in (clone.Name, clone.Label, base.Name, base.Label):
            return clone
    bases = [original(job, c).Name for c in job.Model.Group]
    raise ToolError(BAD_REFERENCE, "%s: %r is not a model of Job %s; its models: %s (cam.job_create adds models)"
                    % (path, ref, job.Name, ", ".join(bases)), {"path": path, "options": bases})  # fmt: skip


def clone_element(job, ref, path, kinds=("Face", "Edge", "Vertex")):
    """``(clone, sub)`` for ``{object, sub}`` given against the original model: operations must use the Job's
    clone, whose elements are numbered as the original's."""
    clone = model_clone(job, ref["object"], path + ".object")
    return clone, refs.subelement(clone, ref["sub"], path + ".sub", kinds)


def tool_controller(job, ref, path):
    """The Job's tool controller named or labelled ``ref``; without ``ref``, its only one."""
    controllers = list(job.Tools.Group)
    if ref is not None:
        found = _pick(controllers, ref, path, "tool controller", " in Job %s" % job.Name)
        if isinstance(found, ToolError):
            raise found
        return found
    if len(controllers) == 1:
        return controllers[0]
    names = [c.Name for c in controllers]
    raise ToolError(BAD_REFERENCE, "%s: Job %s has %d tool controllers; name one of: %s" % (path, job.Name,
                    len(controllers), ", ".join(names) or "none (cam.tool_controller adds one)"),
                    {"path": path, "options": names})  # fmt: skip


def operation(job, ref, path):
    """The Job's top-level operation named or labelled ``ref``."""
    found = _pick(list(job.Operations.Group), ref, path, "operation", " in Job %s" % job.Name)
    if isinstance(found, ToolError):
        raise found
    return found


def bundled_assets_dir():
    """``Mod/CAM/Tools`` of the FreeCAD install (``Bit``, ``Library``, ``Shape``), read-only."""
    return cam_module("Path.Preferences").getBuiltinAssetPath()


def bundled_bits():
    """``{name: path}`` of the bundled ``.fctb`` tool bits, by file name without the extension."""
    return {p.stem: str(p) for p in sorted((bundled_assets_dir() / "Bit").glob("*.fctb"))}


def load_bundled_bit(name, path):
    """A ``ToolBit`` (not yet in a document) from the bundled bit ``name`` (``5mm_Endmill`` or
    ``5mm_Endmill.fctb``)."""
    bits = bundled_bits()
    stem = name[:-5] if name.lower().endswith(".fctb") else name
    if stem not in bits:
        near = closest(stem, list(bits))
        raise ToolError(BAD_REFERENCE, "%s: no bundled tool bit %r%s; options: %s" % (path, name, "; closest: %s"
                        % ", ".join(near) if near else "", ", ".join(bits)), {"path": path, "options": list(bits)})  # fmt: skip
    try:
        return cam_module("Path.Tool.toolbit").ToolBit.from_file(bits[stem])
    except Exception as exc:  # a broken install; the message says which file
        raise ToolError(EXECUTION_ERROR, "%s: the bundled bit %s does not load: %s" % (path, bits[stem], exc)) from exc


def path_info(obj):
    """``{commands, moves}`` of a path object; moves are commands that move an axis other than rapids (feeds,
    arcs, drilling cycles, probing)."""
    commands = obj.Path.Commands
    moves = 0
    for command in commands:
        if command.Name.startswith("(") or command.Name in _RAPID:
            continue
        if any(axis in command.Parameters for axis in _AXES):
            moves += 1
    return {"commands": len(commands), "moves": moves}


def check_path(obj, tool, hint, cutting=True):
    """Recompute ``obj``'s document; an op in error, or with ``cutting`` one without a single move (26.3 leaves a
    2-command path, a comment and a rapid, when an op lacks its base or the right bit), raises so the call
    rolls back. ``hint`` says how to fix the call."""
    obj.Document.recompute()
    if "Invalid" in obj.State or "Error" in obj.State:
        raise ToolError(EXECUTION_ERROR, "%s: %s failed: %s. %s" % (tool, obj.Name, obj.getStatusString(), hint),
                        {"state": list(obj.State)})  # fmt: skip
    info = path_info(obj)
    if cutting and not info["moves"]:
        shown = "; ".join(c.toGCode() for c in obj.Path.Commands[:4]) or "empty"
        raise ToolError(EXECUTION_ERROR, "%s: %s made no cutting moves (%d commands: %s). %s"
                        % (tool, obj.Name, info["commands"], shown, hint), {"path_info": info})  # fmt: skip
    return info


def create_operation(job, op_type, tool, hint, label=None, controller=None, configure=None, cutting=True,
                     controller_path="params.tool_controller"):  # fmt: skip
    """A ``Path.Op.<op_type>`` operation added to ``job``: labelled, given the tool controller ``controller``
    (default: the Job's only one), set up by ``configure(op)``, then checked by ``check_path``."""
    module = cam_module("Path.Op." + op_type)
    with active(job.Document), _no_user_input():
        op = module.Create(op_type, parentJob=job)
    if label:
        op.Label = label
    if hasattr(op, "ToolController"):
        op.ToolController = tool_controller(job, controller, controller_path)
    if configure is not None:
        configure(op)
    check_path(op, tool, hint, cutting)
    return op


_FIXTURE = re.compile(r"^(G5[4-9]|G59\.[1-9]|G54\.1 P[1-9][0-9]*)$")


def check_fixture(value, path):
    if not _FIXTURE.match(value):
        raise invalid(path, "must be a work coordinate system G54..G59, G59.1..G59.9 or G54.1 P<n>, got %r" % value)
    return value
