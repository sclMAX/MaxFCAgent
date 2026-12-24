# SPDX-License-Identifier: LGPL-3.0-only
"""The safe-write rules every file export shares (S5, odd/tasks/wave5-measure-material-io.md): ``check_target``
checks the path before any work, ``write_atomic`` writes the file in full and only then puts it in place.

``check_target`` is the one check of every file a tool writes at a path the agent gives (S3,
odd/tasks/security-hardening.md), and it only lets a file be written inside the folders path_policy allows.

``open_folder`` is the one way a file is put in place (S7a, odd/tasks/security-followups.md): it opens the target's
folder from its allowed folder one component at a time without following a symbolic link (``O_NOFOLLOW``), and the
file is created and placed relative to that open folder. A subfolder swapped for a symbolic link after the check
then makes the write fail instead of leading it outside. The folder opened is checked again for a read-only mark (S6,
odd/tasks/agent-config.md), so one swapped for a link into a marked folder gets no file. ``write_atomic`` lets the
exporter write into a private temporary folder and copies the result into the open folder, so FreeCAD's own (C++)
exporters never write at a path below the allowed folder either. ``cam_post`` places its several files in one go
through ``open_folder``.
document.save still lets FreeCAD write the .FCStd file at its path (see docs/security.md "Known limits").
"""

import contextlib
import errno
import os
import secrets
import shutil
import stat
import tempfile

from .. import path_policy
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError

# ``os.link`` errors that mean the file system has no hard links, so ``Folder.place_new`` falls back to a placeholder.
_NO_HARD_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}
# Opening relative to a folder (POSIX): where the platform has no ``dir_fd`` (Windows), files are placed by path.
_AT = {os.open, os.stat, os.unlink, os.link} <= os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") \
    and hasattr(os, "O_DIRECTORY")  # fmt: skip
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def check_target(path, extensions, overwrite, field="params.path"):
    """The lower-case extension of ``path`` once it may be written: an absolute path ending in one of
    ``extensions`` (lower case, with the dot), inside a folder path_policy allows, not a symbolic link (dangling or
    not: it would write elsewhere), in an existing directory, and either free or, with ``overwrite``, a regular file.
    The allowed folders are checked before the file system is looked at, so an outside path tells nothing about it."""
    if not os.path.isabs(path):
        raise _invalid(field, "give an absolute file path, got %r" % path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in extensions:
        raise _invalid(field, "the file must end in %s, got %r" % (", ".join(extensions), path))
    path_policy.check(path, write=True, field=field)
    if os.path.islink(path):
        raise _invalid(field, "%r is a symbolic link; give the path of a regular file" % path)
    if not os.path.isdir(os.path.dirname(path)):
        raise _invalid(field, "the directory %r does not exist" % os.path.dirname(path))
    if os.path.lexists(path):
        if not os.path.isfile(path):
            raise _invalid(field, "%r exists and is not a regular file" % path)
        if not overwrite:
            raise _invalid(field, "%r already exists; pass overwrite true to replace it" % path)
    return ext


def _reason(exc, temp, path):
    """What went wrong, naming the user's ``path`` and never the temp file."""
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    return str(exc).replace(temp, path)


class Folder:
    """A folder opened by ``open_folder``: ``fd`` (None where files are placed by path) and its ``path``. Names are
    file names in it."""

    def __init__(self, fd, path):
        self.fd, self.path = fd, path

    def _name(self, name):
        return name if self.fd is not None else os.path.join(self.path, name)

    def _at(self, **names):
        return {key: self.fd for key in names} if self.fd is not None else {}

    def create(self, name, mode):
        """A new file ``name`` opened for writing (``O_EXCL``, never through a link); the umask applies to ``mode``."""
        return os.open(self._name(name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, mode, **self._at(dir_fd=1))

    def temp(self, target, suffix=None):
        """``(fd, name)`` of a new hidden file beside ``target``'s name (same extension unless ``suffix``)."""
        name = ".%s.%s%s" % (target, secrets.token_hex(8), os.path.splitext(target)[1] if suffix is None else suffix)
        return self.create(name, 0o666), name

    def open(self, name, flags):
        """An existing file ``name`` opened with ``flags``, never through a link."""
        return os.open(self._name(name), flags | _NOFOLLOW, **self._at(dir_fd=1))

    def lstat(self, name):
        if self.fd is None:
            return os.lstat(self._name(name))
        return os.stat(name, dir_fd=self.fd, follow_symlinks=False)

    def exists(self, name):
        try:
            self.lstat(name)
            return True
        except FileNotFoundError:
            return False

    def remove(self, name):
        os.remove(self._name(name), **self._at(dir_fd=1))

    def replace(self, source, name, source_folder=None):
        """``os.replace`` of ``source`` (in ``source_folder``, default this folder) to ``name``."""
        origin = source_folder or self
        at = {"src_dir_fd": origin.fd, "dst_dir_fd": self.fd} if self.fd is not None else {}
        os.replace(origin._name(source), self._name(name), **at)

    def link(self, source, name):
        if self.fd is None:
            os.link(self._name(source), self._name(name))
        else:
            os.link(source, name, src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)

    def place_new(self, temp, name):
        """Put ``temp`` at ``name`` without ever replacing a file (``FileExistsError`` if one is there): a hard
        link, or on a file system without them a placeholder made with ``O_EXCL`` that ``replace`` then fills. The
        placeholder is removed again if that fails. ``temp`` stays; the caller removes it."""
        try:
            self.link(temp, name)
            return
        except OSError as exc:
            if exc.errno not in _NO_HARD_LINKS:
                raise
        handle = self.create(name, 0o600)
        try:
            placeholder = os.fstat(handle)
        finally:
            os.close(handle)
        try:
            self.replace(temp, name)
        except BaseException:
            try:
                current = self.lstat(name)
                if (current.st_dev, current.st_ino) == (placeholder.st_dev, placeholder.st_ino):
                    self.remove(name)
            except OSError:
                pass
            raise


def _root(real):
    """The deepest writable folder holding ``real``, or None."""
    inside = [folder for folder in path_policy.writable_folders() if path_policy._inside(real, folder)]
    return max(inside, key=len) if inside else None


def _staging_failed(tool, path, exc, source=None):
    """A failure while staging in the system's temporary folder, naming that folder so the user knows which file
    system to free (S3, odd/tasks/followups-3.md), and ``path``, never the staged ``source``."""
    reason = _reason(exc, source, path) if source else exc.strerror or exc
    return ToolError(EXECUTION_ERROR, "%s: writing %r failed: %s (while staging it in the temporary folder %s); no "
                     "file was written" % (tool, path, reason, tempfile.gettempdir()))  # fmt: skip


def _cannot_open(tool, folder, exc):
    return ToolError(EXECUTION_ERROR, "%s: cannot open the folder %s: %s; no file was written"
                     % (tool, folder, exc.strerror or exc))  # fmt: skip


@contextlib.contextmanager
def open_folder(path, tool, root=None):
    """The ``Folder`` of ``path``'s directory, opened from ``root`` (default: the writable folder that holds it) one
    component at a time with ``O_NOFOLLOW``, so a component that is (or became) a symbolic link is refused. A
    directory outside every writable folder is refused as ``path_policy.check`` refuses it, and so is one that turns
    out to be marked read-only once open, whatever the ``root``. Without a ``root`` the path is the agent's, and
    the folder it leads to now has to be one the user allowed: a link put in since the check may lead to another."""
    directory = os.path.dirname(path)
    real, asks = os.path.realpath(directory), root is None

    def approve():
        if asks:
            path_policy.approve(path, lambda: (os.path.join(real, os.path.basename(path)), real), True, "params.path")

    if not _AT:
        mark = path_policy.read_only_mark(real)
        if mark:
            raise path_policy.read_only_error(path, mark)
        approve()
        yield Folder(None, directory)
        return
    if root is None:
        root = _root(real)
        if root is None:
            path_policy.check(path, write=True)  # raises its error naming the allowed folders
    if root is None or not path_policy._inside(real, root):
        raise ToolError(EXECUTION_ERROR, "%s: %s now leads out of %s, through a symbolic link put in after the path "
                        "was checked; no file was written" % (tool, directory, root or "the allowed folders"))  # fmt: skip
    approve()
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise _cannot_open(tool, root, exc) from None
    try:
        current = root
        for part in [p for p in os.path.relpath(real, root).split(os.sep) if p not in ("", ".")]:
            current = os.path.join(current, part)
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as exc:
                if exc.errno not in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT):
                    raise _cannot_open(tool, current, exc) from None
                raise ToolError(EXECUTION_ERROR, "%s: %s is a symbolic link or no longer a folder (it changed after "
                                "the path was checked); files are written only through real folders inside %s; no "
                                "file was written" % (tool, current, root)) from None  # fmt: skip
            os.close(fd)
            fd = child
        try:
            mark = path_policy.read_only_mark_open(fd)
        except OSError as exc:
            raise _cannot_open(tool, directory, exc) from None
        if mark:
            raise path_policy.read_only_error(path, mark)
        yield Folder(fd, directory)
    finally:
        os.close(fd)


def write_atomic(path, write, overwrite, tool, allow_empty=False, root=None):
    """The size in bytes of ``path`` after ``write(temp)`` filled a new file of the same name (exporters pick the
    format by the extension) in a private temporary folder, copied into a hidden file in ``path``'s folder opened by
    ``open_folder`` (``root`` as there) and then put in place: with ``overwrite`` by ``os.replace``, else by
    ``Folder.place_new``, which never replaces a file. Check ``path`` with ``check_target`` first. A new file gets
    the mode the umask allows (0o666 less the umask), a replaced file keeps its mode. On any failure, including a
    write of no data (unless ``allow_empty``), the temp files are removed and ``path`` is left as it was; errors
    name ``path``, not a temp file, and a failure while staging names the system's temporary folder."""
    name = os.path.basename(path)
    with open_folder(path, tool, root) as folder:
        try:
            handle, temp = folder.temp(name)
        except OSError as exc:
            raise ToolError(EXECUTION_ERROR, "%s: cannot write in the directory of %r: %s; no file was written"
                            % (tool, path, exc.strerror or exc)) from None  # fmt: skip
        try:
            try:
                mode = stat.S_IMODE(os.fstat(handle).st_mode)
                try:
                    private = tempfile.mkdtemp(prefix="maxfcagent-write-")
                except OSError as exc:
                    raise _staging_failed(tool, path, exc) from exc
                try:
                    source = os.path.join(private, name)
                    try:
                        os.close(os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
                    except OSError as exc:
                        raise _staging_failed(tool, path, exc) from exc
                    try:
                        write(source)
                    except ToolError:
                        raise
                    except Exception as exc:
                        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
                            raise _staging_failed(tool, path, exc, source) from exc  # a full /tmp, say
                        raise ToolError(EXECUTION_ERROR, "%s: writing %r failed: %s; no file was written"
                                        % (tool, path, _reason(exc, source, path))) from exc  # fmt: skip
                    size = os.path.getsize(source) if os.path.isfile(source) else 0
                    if not size and not allow_empty:
                        raise ToolError(EXECUTION_ERROR, "%s: the exporter wrote no data; no file was written to %r"
                                        % (tool, path))  # fmt: skip
                    try:
                        data = open(source, "rb")
                    except OSError as exc:
                        raise _staging_failed(tool, path, exc) from exc
                    with data, os.fdopen(os.dup(handle), "wb") as out:
                        shutil.copyfileobj(data, out)
                finally:
                    shutil.rmtree(private, True)
                if overwrite:
                    try:
                        replaced = folder.lstat(name)
                        if stat.S_ISREG(replaced.st_mode):
                            mode = stat.S_IMODE(replaced.st_mode)
                    except FileNotFoundError:
                        pass
                if hasattr(os, "fchmod"):
                    os.fchmod(handle, mode)  # also when the exporter made the file anew
                else:
                    os.chmod(os.path.join(folder.path, temp), mode)
                os.fsync(handle)
            except OSError as exc:  # a full disk or an I/O error while copying, setting the mode or syncing
                raise ToolError(EXECUTION_ERROR, "%s: writing %r failed: %s; no file was written"
                                % (tool, path, _reason(exc, temp, path))) from exc  # fmt: skip
            os.close(handle)  # before placing it: Windows cannot rename a file that is still open
            handle = None
            try:
                if overwrite:
                    folder.replace(temp, name)
                else:
                    folder.place_new(temp, name)
            except FileExistsError:
                raise ToolError(EXECUTION_ERROR, "%s: %r already exists (created during the export) and was left as "
                                "it was; pass overwrite true to replace it" % (tool, path)) from None  # fmt: skip
            except OSError as exc:
                raise ToolError(EXECUTION_ERROR, "%s: putting %r in place failed: %s; no file was written"
                                % (tool, path, _reason(exc, temp, path))) from exc  # fmt: skip
        finally:
            if handle is not None:
                os.close(handle)
            if folder.exists(temp):
                folder.remove(temp)
    return size
