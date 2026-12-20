# SPDX-License-Identifier: LGPL-3.0-only
"""CAM workbench tools: cam.post_list, cam.post and cam.export_template (T8). Wave 4, odd/tasks/wave4-cam.md.

Safety (S4): G-code only ever goes to files. A post-processor is loaded from the bundled ``Mod/CAM/Path/Post/
scripts`` directory by its file path, never through ``Path.Preferences.searchPathsPost`` (the user Macro
directory comes first there) or ``sys.path``, and any post lookup 26.3 makes while the post is built and exports
is limited to that directory (``cam_common.bundled_posts_only``). Only reviewed posts run; the Job's own ``PostProcessorArgs`` are
replaced by allow-listed arguments for the call; ``remote_post`` is a no-op on every post instance; ``Machine``
is never set; ``export2`` is never called. Each post runs with its working directory in a fresh temp dir: a post
that writes a file of its own there, or ends with ``SystemExit``, fails the call and nothing is written.

Post guard (odd/tasks/small-followups-2.md S3), while the post is loaded and while it exports, in the calling
thread (``_PostGuard``):
- Files: a ``sys.addaudithook`` hook (added once per process, also across a reload or re-import: ``_install_hook``;
  the running guard is kept on ``sys``, shared by every loaded copy of the module; idle outside a guard) blocks,
  by raising ``PermissionError``, every ``open`` for writing and the Python 3.13 events in ``_BLOCKED_EVENTS``
  (remove, rename, mkdir, links, chmod..., sqlite3 and ctypes, and starting a process or a thread, which the
  hook would not see). It also records them, so a post that catches the error is still refused. No bundled
  post does any of this meanwhile (every allowed post is tested), so none is allowed;
  ``sys.dont_write_bytecode`` keeps Python's own ``.pyc`` cache from writing, and the cyclic garbage collector
  is off, so no finalizer of an earlier object (a ``TemporaryDirectory`` cleanup) runs and is blamed on the post.
- Document: a document observer records every object added, removed or changed, dynamic property added or
  removed, extension added, property editor mode or status change, document property change, save and transaction
  event, in any open document. The call's transaction is aborted, which undoes only the object and dynamic
  property changes made in the Job's document while it is open; whatever else was recorded (a commit, undo,
  redo or abort, a save, another document, a document property, an editor mode or status, an extension) is
  named in the error as not undone. A rolled-back object can stay Touched: the document needs a recompute
  before the next post (cam.post cannot recompute it: the abort comes after it returns).
Either kind of violation is refused with ``execution_error`` naming it, before whatever error ends the call after
the guard was entered (an argument the post does not take, a failed load, ``SystemExit``). Limits: this guards
against a bundled post that misbehaves, it is not a sandbox. A write made in C++ (``saveAs``, ``exportStep``,
``importDXF``...) is not audited, so it cannot be blocked: a save is named, and the working-directory check above
sees relative files only. ``os.mkfifo``, ``os.mknod`` and ``_posixsubprocess.fork_exec`` raise no audit event.
Code running in FreeCAD's process can switch the guard off (``sys._maxfcagent_cam_post_audit``,
``App.removeDocumentObserver``), run a cyclic collection itself (``gc.collect``) or call a C function it already
holds.

Arguments: each setting once; a repeated flag or both sides of a pair (``--metric``/``--inches``,
``--X``/``--no-X``) is refused, since 26.3 silently keeps the later one. Only Up-to-date operations are
posted: a Touched, Invalid or Error one is refused (recompute or fix it first).

Output files: no output name may be a symbolic link (even a dangling one), and new files are created
exclusively (``O_EXCL``) unless ``overwrite``, never following a link (``O_NOFOLLOW``), in the output folder opened
from its allowed folder without following a link (``safe_write.open_folder``). With the Job's
``SplitOutput`` only ``<stem>-<n>-<section><ext>`` names are written and must be free, not ``path`` itself;
an existing ``<stem>-<n>-*<ext>`` file that this run would not write (left by an earlier run with more
sections) is refused, with or without ``overwrite``, so the set on disk is exactly this run's; MaxFCAgent never
deletes it. Every file is written in full and synced to a hidden temp file beside it before any target is
touched, so a failed write (a full disk) leaves every target as it was, never a truncated program.
"""

import gc
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import types

import FreeCAD as App

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, ToolError, closest
from . import cam_common as cam
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .safe_write import check_target, open_folder

# 26.3, L2 and the T8 probe (a Profile op of the test block): why each bundled post is refused.
_REFUSED = {
    "smoothie": "uploads G-code over the network (remote_post to --ip-addr, TCP port 115)",
    "dxf": "ignores the output name and writes its own file '-' into the working directory",
    "fablin_legacy": "opens a dialog (getMainWindow) and writes its own file",
    "opensbp_legacy": "opens a dialog (getMainWindow) and writes its own file; use opensbp",
    "rml_legacy": "fails in 26.3 (could not convert string to float) and writes its own file",
    "heidenhain_legacy": "fails in 26.3 (Path.Op.ProfileEdges is missing); use heidenhain",
    "snapmaker_legacy": "ends FreeCAD with SystemExit(2) without --machine and may open a dialog",
    "nccad_legacy": "writes no G-code headless (1 character) and opens its own file",
}
# Posts that ran to G-code with no file, socket, process or dialog of their own (test_cam_post proves it).
_REVIEWED = frozenset((
    "KineticNCBeamicon2_legacy", "centroid", "centroid_legacy", "dynapath", "dynapath_4060_legacy", "dynapath_legacy",
    "estlcam", "estlcam_legacy", "fangling_legacy", "fanuc", "fanuc_legacy", "generic", "generic_multi_axis_industrial",
    "generic_sheet_cutting", "grbl", "grbl_legacy", "haas", "heidenhain", "jtech_legacy", "linuxcnc", "linuxcnc_legacy",
    "mach3_mach4", "mach3_mach4_legacy", "marlin", "marlin_legacy", "masso_g3", "opensbp", "philips_legacy",
    "rrf_legacy", "svg", "test", "uccnc_legacy", "wedm_legacy",
))  # fmt: skip
_FLAGS = ("--metric", "--inches", "--comments", "--no-comments", "--header", "--no-header", "--line-numbers",
          "--no-line-numbers", "--modal", "--no-modal", "--axis-modal", "--no-axis-modal", "--tlo", "--no-tlo",
          "--translate_drill", "--no-translate_drill", "--split-arcs", "--no-split-arcs", "--tool_change",
          "--no-tool_change", "--precision")  # fmt: skip
_NETWORK = ("--ip-addr", "--host", "--port")
_NO_EDITOR = "--no-show-editor"
_GCODE_EXT = ("nc", "ngc", "gcode", "tap", "cnc", "txt")
_EXTENSIONS = {"svg": ("svg",), "opensbp": ("sbp",) + _GCODE_EXT}
_NOT_POSTED = ("Touched", "Invalid", "Error")


_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
# Python 3.13 audit events (FreeCAD 26.3) that change the file system, or start a process or a thread.
_BLOCKED_EVENTS = frozenset((
    "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod",
    "os.chown", "os.chflags", "os.utime", "os.setxattr", "os.removexattr", "shutil.copyfile", "shutil.copytree",
    "shutil.move", "shutil.rmtree", "shutil.make_archive", "shutil.unpack_archive", "os.system", "os.exec",
    "os.spawn", "os.posix_spawn", "os.fork", "os.forkpty", "subprocess.Popen", "pty.spawn",
    "_thread.start_new_thread", "_thread.start_joinable_thread", "sqlite3.connect", "ctypes.dlopen", "ctypes.dlsym",
    "ctypes.dlsym/handle", "ctypes.call_function",
))  # fmt: skip
# On sys, shared by every loaded copy of this module: the one hook added calls ``audit``, the loaded module's
# _audit, and every copy reads and sets ``guard``, the _PostGuard of the post running now, if any.
_HOOK = "_maxfcagent_cam_post_audit"


def _audit(event, args):
    guard = getattr(sys, _HOOK).guard
    if guard is None or guard.thread != threading.get_ident():
        return
    if event == "open":
        path, mode, flags = args
        if isinstance(path, int) or (mode is not None and not set(mode) & set("wax+")):
            return
        if mode is None and not flags & _WRITE_FLAGS:
            return
        what = "open %r for writing" % (os.fsdecode(path) if isinstance(path, (str, bytes)) else path,)
    elif event in _BLOCKED_EVENTS:
        what = "%s %s" % (event, ", ".join(repr(a) for a in args if a is not None and a != -1)[:200])
    else:
        return
    guard.blocked.append(what)
    raise PermissionError("MaxFCAgent cam.post: a post-processor may not %s" % what)


def _install_hook():
    """The shared holder: the audit hook is added once per process (a hook cannot be removed); a reloaded or
    re-imported module only points it at its own ``_audit``, and the guard slot stays shared."""
    holder = getattr(sys, _HOOK, None)
    if holder is None:
        holder = types.SimpleNamespace(audit=_audit, guard=None)
        setattr(sys, _HOOK, holder)
        sys.addaudithook(lambda event, args: holder.audit(event, args))
    holder.audit = _audit
    return holder


def _listed(items, limit=6):
    items = list(dict.fromkeys(items))
    return ", ".join(items[:limit]) + (", ..." if len(items) > limit else "")


class _PostGuard:
    """``with guard:`` around loading and running a post on ``doc`` (see the module doc); it may be entered
    again. ``blocked`` lists the file operations refused, ``changes`` the document changes seen and ``kept``
    those of them the call's abort does not undo."""

    def __init__(self, doc):
        self.doc, self.thread, self.blocked, self.changes, self.kept = doc.Name, None, [], [], []

    def _change(self, obj, what):
        """An object change: the abort undoes it in the Job's document only."""
        if obj.Document.Name == self.doc:
            self.changes.append(what)
        else:
            self._event(what)

    def _event(self, what):
        self.changes.append(what)
        self.kept.append(what)

    def __enter__(self):
        self.holder = _install_hook()
        self.bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        self.collecting = gc.isenabled()
        gc.disable()  # no cyclic collection meanwhile: a finalizer it runs would be blamed on the post
        App.addDocumentObserver(self)
        self.thread, self.holder.guard = threading.get_ident(), self
        return self

    def __exit__(self, *exc):
        self.holder.guard = None
        App.removeDocumentObserver(self)
        if self.collecting:
            gc.enable()
        sys.dont_write_bytecode = self.bytecode
        return False

    # The 26.3 observer slots (their names and arguments probed); the abort undoes the first five only.
    def slotCreatedObject(self, obj):
        self._change(obj, "added %s" % obj.FullName)

    def slotDeletedObject(self, obj):
        self._change(obj, "removed %s" % obj.FullName)

    def slotChangedObject(self, obj, prop):
        self._change(obj, "%s.%s" % (obj.FullName, prop))

    def slotAppendDynamicProperty(self, obj, prop):
        self._change(obj, "added property %s.%s" % (obj.FullName, prop))

    def slotRemoveDynamicProperty(self, obj, prop):
        self._change(obj, "removed property %s.%s" % (obj.FullName, prop))

    def slotChangePropertyEditor(self, obj, prop):
        self._event("%s.%s editor mode or status" % (obj.FullName, prop))

    def slotAddedDynamicExtension(self, obj, extension):
        self._event("added extension %s to %s" % (extension, obj.FullName))

    def slotChangedDocument(self, doc, prop):
        self._event("document %s.%s" % (doc.Name, prop))

    def slotStartSaveDocument(self, doc, path):
        self._event("saved %s to %r" % (doc.Name, path))

    def slotCreatedDocument(self, doc):
        self._event("new document %s" % doc.Name)

    def slotDeletedDocument(self, doc):
        self._event("closed document %s" % doc.Name)

    def slotCommitTransaction(self, doc):
        self._event("committed a transaction in %s" % doc.Name)

    def slotAbortTransaction(self, doc):
        self._event("aborted a transaction in %s" % doc.Name)

    def slotUndoDocument(self, doc):
        self._event("undo in %s" % doc.Name)

    def slotRedoDocument(self, doc):
        self._event("redo in %s" % doc.Name)

    def check(self, name):
        """Raise the violation, if any: the blocked file operations (they may be why the post failed), then the
        document changes, saying whether the call's abort undoes them all."""
        if not (self.blocked or self.changes):
            return
        said = []
        if self.blocked:
            said.append("tried to %s; a post may only return G-code, so this was blocked" % "; ".join(self.blocked[:3]))
        if self.changes:
            said.append("changed the document (%s); a post may not" % _listed(self.changes))
        message = "cam.post: %s %s" % (name, "; it also ".join(said))
        if not self.changes:
            message += " and nothing was written"
        elif self.kept:  # events and other documents first, the document properties a save also changes last
            kept = sorted(dict.fromkeys(self.kept), key=lambda what: what.startswith("document "))
            message += (", and nothing was written, but the call's rollback cannot undo %s: the document may keep "
                        "these changes, so check it, use undo where needed and recompute it before posting again"
                        % _listed(kept))  # fmt: skip
        else:
            message += (", so the call is rolled back and nothing was written; recompute the document before "
                        "posting again")  # fmt: skip
        raise ToolError(EXECUTION_ERROR, message)


def _scripts_dir():
    return cam.post_scripts_dir()


def _setting(flag):
    """The setting a flag sets: ``--no-X`` and ``--X`` share one, as do ``--metric`` and ``--inches``."""
    return "units" if flag in ("--metric", "--inches") else flag.replace("--no-", "--", 1)


def _bundled():
    return sorted(f[: -len("_post.py")] for f in os.listdir(_scripts_dir()) if f.endswith("_post.py"))


def _status(name):
    if name in _REFUSED:
        return "refused", _REFUSED[name]
    if name not in _REVIEWED:
        return "refused", "not reviewed for MaxFCAgent (it may write files, open dialogs or reach a network)"
    return "allowed", None


def post_list(params):
    posts = []
    for name in _bundled():
        status, reason = _status(name)
        posts.append(dict({"name": name, "status": status, "extensions": list(_EXTENSIONS.get(name, _GCODE_EXT))},
                          **({"reason": reason} if reason else {})))  # fmt: skip
    return {"posts": posts, "allowed_args": list(_FLAGS), "directory": _scripts_dir()}


def _post_name(name):
    bundled = _bundled()
    if name not in bundled:
        raise ToolError(BAD_REFERENCE, "params.post: no bundled post-processor %r%s; cam.post_list lists them"
                        % (name, "; closest: %s" % ", ".join(closest(name, bundled)) if closest(name, bundled) else ""),
                        {"path": "params.post", "options": bundled})  # fmt: skip
    status, reason = _status(name)
    if status != "allowed":
        raise invalid("params.post", "%s is refused: it %s; pick an allowed post from cam.post_list" % (name, reason))
    return name


def _check_args(args):
    """Each setting once, as ``--flag`` or ``--precision=N``; network options are never passed."""
    seen = {}
    for index, arg in enumerate(args):
        path, flag = "params.args[%d]" % index, arg.split("=", 1)[0]
        if flag.lower() in _NETWORK:
            raise invalid(path, "%r would send G-code over the network; cam.post only writes files" % arg)
        if flag not in _FLAGS or ("=" in arg) != (flag == "--precision"):
            raise invalid(path, "%r is not allowed; allowed: %s (--precision=N)" % (arg, ", ".join(_FLAGS)))
        if flag == "--precision" and not re.fullmatch(r"[0-8]", arg.split("=", 1)[1]):
            raise invalid(path, "--precision takes a digit from 0 to 8, got %r" % arg)
        setting = _setting(flag)
        if setting in seen:
            raise invalid(path, "%r repeats or contradicts %r (params.args[%d]); give each setting once"
                          % (arg, args[seen[setting]], seen[setting]))  # fmt: skip
        seen[setting] = index
    return list(args)


def _load(job, name):
    """The post-processor object of the bundled ``<name>_post.py`` (the factory's rule: class ``Name.title()``,
    else a legacy script in ``WrapperPost``), with ``remote_post`` disabled."""
    processor = cam.cam_module("Path.Post.Processor")
    path = os.path.join(_scripts_dir(), name + "_post.py")
    spec = importlib.util.spec_from_file_location(name + "_post", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cls = getattr(module, name.title(), None)
    post = cls(job) if cls is not None else processor.WrapperPost(job, path, name + "_post")
    post.remote_post = lambda sections: None
    known = str(getattr(module, "TOOLTIP_ARGS", "") if cls is None else post.tooltipArgs)
    return post, {f for f in _FLAGS + (_NO_EDITOR,) if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(f), known)}


def _check_target(path, ext, overwrite):
    """safe_write's rules for an output file (allowed folder, never a symbolic link, dangling or not)."""
    check_target(path, ("." + ext.lower(),), overwrite)


def _outputs(path, sections, split, overwrite):
    """``[(file, section, text)]``: ``path``, or with the Job's ``SplitOutput`` ``<stem>-<n>-<section><ext>``
    per section (even for one), with no stale ``<stem>-<n>-*<ext>`` file of an earlier run beside them."""
    stem, ext = os.path.splitext(path)
    if not split:
        if len(sections) != 1:
            raise ToolError(EXECUTION_ERROR, "cam.post: the post returned %d sections without SplitOutput; nothing "
                            "was written" % len(sections))  # fmt: skip
        targets = [path]
    else:
        targets = ["%s-%d-%s%s" % (stem, i, re.sub(r"[^\w.-]+", "_", str(s))[:40], ext) for i, (s, _) in enumerate(sections, 1)]
        split = re.compile(re.escape(os.path.basename(stem)) + r"-\d+-.*" + re.escape(ext) + "$")
        names = {os.path.basename(t) for t in targets}
        stale = sorted(n for n in os.listdir(os.path.dirname(path)) if split.match(n) and n not in names)
        if stale:
            raise invalid("params.path", "%s from an earlier run would mix with this run's %d files; move or delete "
                          "them, or pick another path" % (", ".join(stale), len(targets)))  # fmt: skip
    for target in targets:
        _check_target(target, ext[1:].lower(), overwrite)
    return [(t, str(s), g) for t, (s, g) in zip(targets, sections)]


def _write_temp(folder, target, text):
    """The name of a new hidden file beside ``target`` in ``folder`` (safe_write.open_folder) holding all of
    ``text``, synced to disk (``O_EXCL``, no link)."""
    fd, temp = folder.temp(os.path.basename(target), ".part")
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
            size = os.fstat(handle.fileno()).st_size
        expected = len(text.encode("utf-8"))
        if size != expected:
            raise OSError("%r has %d bytes, expected %d" % (temp, size, expected))
    except BaseException:
        folder.remove(temp)
        raise
    return temp


def _write_all(outputs, overwrite):
    """``[{path, section, bytes}]`` of the written outputs, all in one folder opened by safe_write.open_folder (no
    symbolic link below the allowed folder). Every output is first written in full to a temp file beside it; only
    then are they put in place, a new name with ``os.link`` (it never replaces a file), with ``overwrite`` with
    ``os.replace``. A failure leaves every target as it was and no temp file behind; only a failure while putting
    them in place can have replaced some, and the error names them."""
    temps, placed, target = [], [], outputs[0][0]
    with open_folder(target, "cam.post") as folder:
        try:
            for target, _, text in outputs:
                temps.append(_write_temp(folder, target, text))
            for (target, _, _), temp in zip(outputs, temps):
                name = os.path.basename(target)
                if overwrite:
                    folder.replace(temp, name)
                else:
                    folder.link(temp, name)
                    folder.remove(temp)
                placed.append(target)
        except OSError as exc:
            for temp in temps:
                if folder.exists(temp):
                    folder.remove(temp)
            if not overwrite:
                for path in placed:
                    folder.remove(os.path.basename(path))
            if overwrite and placed:
                rest = [t for t, _, _ in outputs if t not in placed]
                result = "already replaced: %s; left as they were: %s" % (", ".join(placed), ", ".join(rest))
            else:
                result = "no output file was written"
            raise ToolError(EXECUTION_ERROR, "cam.post: writing %s failed: %s; %s" % (target, exc, result)) from exc
    return [{"path": t, "section": s, "bytes": len(g.encode("utf-8"))} for t, s, g in outputs]


def post(params):
    doc = refs.find_document(params.get("document"))
    name, path = _post_name(params["post"]), params["path"]
    args = _check_args(params.get("args", []))
    exts = _EXTENSIONS.get(name, _GCODE_EXT)
    ext = os.path.splitext(path)[1][1:].lower()
    if ext not in exts:
        raise invalid("params.path", "%s output needs one of .%s, got %r" % (name, ", .".join(exts), path))
    _check_target(path, ext, True)  # its rules; whether the names this run writes are free is checked by _outputs
    job = cam.find_job(doc, params.get("job"))
    if getattr(job, "Machine", ""):
        raise invalid("params.job", "%s has Machine %r; machine configurations are not supported (clear Machine)"
                      % (job.Name, job.Machine))  # fmt: skip
    if job.PostProcessorPropertyOverrides not in ("", "{}"):
        raise invalid("params.job", "%s has PostProcessorPropertyOverrides %s; they are not supported: set them to {}"
                      % (job.Name, job.PostProcessorPropertyOverrides))  # fmt: skip
    active = [op for op in job.Operations.Group if getattr(op, "Active", True)]
    for op in active:
        state = [s for s in op.State if s in _NOT_POSTED]
        if state:
            raise invalid("params.job", "operation %s is %s (%s); recompute the document, or fix the operation, "
                          "before posting" % (op.Name, ", ".join(state), op.getStatusString()))  # fmt: skip
    ops = [op for op in active if cam.path_info(op)["moves"]]
    if not ops:
        raise invalid("params.job", "%s has no active operation with cutting moves; add one (cam.* ops)" % job.Name)
    saved, cwd, objects = job.PostProcessorArgs, os.getcwd(), {o.Name for o in doc.Objects}
    scratch, guard = tempfile.mkdtemp(prefix="maxfcagent-post-"), _PostGuard(doc)
    try:
        os.chdir(scratch)
        with cam.bundled_posts_only():  # whatever 26.3 looks up while the post is built and runs stays bundled
            with guard:  # the post's module code runs here
                post_obj, known = _load(job, name)
            unknown = [a for a in args if a.split("=", 1)[0] not in known]
            if unknown:
                raise invalid("params.args[%d]" % args.index(unknown[0]), "%s does not take %s; it takes: %s" % (name,
                              unknown[0], ", ".join(f for f in _FLAGS if f in known) or "no arguments"))  # fmt: skip
            used = ([_NO_EDITOR] if _NO_EDITOR in known else []) + args
            job.PostProcessorArgs = " ".join(used)
            with guard:
                sections = post_obj.export()
        stray = sorted(os.listdir(scratch))
        added = sorted({o.Name for o in doc.Objects} - objects)
    except SystemExit as exc:
        guard.check(name)
        raise ToolError(EXECUTION_ERROR, "cam.post: %s ended with SystemExit(%s); nothing was written" % (name, exc.code)) from None
    except ToolError:  # an argument the post does not take, or a failed load: what the post did comes first
        guard.check(name)
        raise
    except Exception as exc:
        guard.check(name)
        raise ToolError(EXECUTION_ERROR, "cam.post: %s failed: %s: %s; nothing was written" % (name,
                        type(exc).__name__, exc)) from exc  # fmt: skip
    finally:
        os.chdir(cwd)
        shutil.rmtree(scratch, True)
        job.PostProcessorArgs = saved
    guard.check(name)
    if stray:
        raise ToolError(EXECUTION_ERROR, "cam.post: %s wrote its own file %s besides the output; nothing was written"
                        % (name, ", ".join(repr(s) for s in stray)))  # fmt: skip
    if added:
        raise ToolError(EXECUTION_ERROR, "cam.post: %s added objects to the document (%s); nothing was written"
                        % (name, ", ".join(added)))  # fmt: skip
    if not sections or any(not isinstance(g, str) or not g.strip() for _, g in sections):
        raise ToolError(EXECUTION_ERROR, "cam.post: %s returned no G-code for %s; nothing was written" % (name, job.Name))
    overwrite = params.get("overwrite", False)
    files = _write_all(_outputs(path, sections, job.SplitOutput, overwrite), overwrite)
    return {"job": job.Name, "post": name, "args": " ".join(used), "operations": [op.Name for op in ops], "files": files}


def export_template(params):
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    path = params["path"]
    _check_target(path, "json", params.get("overwrite", False))
    if getattr(job, "Machine", ""):
        raise invalid("params.job", "%s has Machine %r; templates with a Machine are not supported" % (job.Name, job.Machine))
    attrs = job.Proxy.templateAttrs(job)  # CAM_ExportTemplate without its dialog (JobCmd.py:149)
    sections = []
    if params.get("tool_controllers", True):
        attrs["ToolController"] = [tc.Proxy.templateAttrs(tc) for tc in job.Tools.Group]
        sections.append("ToolController")
    if params.get("stock", True) and job.Stock is not None:
        attrs["Stock"] = cam.cam_module("Path.Main.Stock").TemplateAttributes(job.Stock)
        sections.append("Stock")
    if params.get("setup_sheet", True):
        sheet = job.Proxy.setupSheet.templateAttributes(True, True, True)
        if sheet:
            attrs["SetupSheet"] = sheet
            sections.append("SetupSheet")
    text = json.dumps(job.Proxy.setupSheet.encodeTemplateAttributes(attrs), sort_keys=True, indent=2)
    _write_all([(path, "template", text)], params.get("overwrite", False))
    return {"job": job.Name, "path": path, "bytes": os.path.getsize(path), "sections": sections}


def _schema(required, properties):
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM, "job": cam.JOB_PARAM}, **properties)}  # fmt: skip


_PATH = {"type": "string"}
_OVERWRITE = {"type": "boolean", "description": "Replace existing files; default false."}
_TOOLS = (
    ("cam.post_list", post_list, (
        "List the CAM post processors bundled with FreeCAD: status allowed or refused with the reason (network "
        "upload, a dialog, files of their own), the output extensions of each, and the allowed args.",
        {},
    ), {"type": "object", "additionalProperties": False, "properties": {}}),
    ("cam.post", post, (
        "Post-process a CAM Job to G-code files with a bundled post processor (cam.post_list). Only writes files, "
        "never sends to a machine; check the program in the simulator first. One file at path, or with the Job's "
        "SplitOutput one per section named <stem>-<n>-<section><ext>. args are allow-listed flags; the Job's own "
        "post processor args are not used. A post that writes, deletes or renames a file, starts a process or "
        "thread, or changes or saves the document is blocked or refused (execution_error); nothing is written, "
        "and the error says which document changes the rollback cannot undo.",
        {"job": "Job", "post": "linuxcnc", "path": "/home/me/part.ngc", "args": ["--no-comments", "--precision=3"]},
    ), _schema(["post", "path"], {
        "post": {"type": "string", "description": "Bundled post processor name, e.g. grbl, linuxcnc, fanuc."},
        "path": dict(_PATH, description="Absolute output file; .nc .ngc .gcode .tap .cnc or .txt (.svg for svg, "
                     ".sbp too for opensbp); its directory must exist."),
        "args": {"type": "array", "items": {"type": "string"}, "description": "Flags the post takes, from: %s; "
                 "--precision=N (0-8)." % ", ".join(_FLAGS[:-1])},
        "overwrite": _OVERWRITE,
    })),
    ("cam.export_template", export_template, (
        "Save a CAM Job as a job template JSON file (CAM_ExportTemplate) that cam.job_create template reads: "
        "post processor settings plus, by default, tool controllers, stock and SetupSheet.",
        {"job": "Job", "path": "/home/me/job_mill.json", "stock": False},
    ), _schema(["path"], {
        "path": dict(_PATH, description="Absolute .json file; its directory must exist."),
        "tool_controllers": {"type": "boolean", "description": "Include the tool controllers; default true."},
        "stock": {"type": "boolean", "description": "Include the stock; default true."},
        "setup_sheet": {"type": "boolean", "description": "Include the SetupSheet defaults; default true."},
        "overwrite": _OVERWRITE,
    })),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        # cam.post is one transaction: whatever a post does to the document is rolled back on error.
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=tool_id == "cam.post")
