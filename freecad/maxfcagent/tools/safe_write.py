# SPDX-License-Identifier: LGPL-3.0-only
"""The safe-write rules every file export shares (S5, odd/tasks/wave5-measure-material-io.md): ``check_target``
checks the path before any work, ``write_atomic`` writes the file in full beside it and only then puts it in place.

``check_target`` is the one check of every file a tool writes at a path the agent gives (S3,
odd/tasks/security-hardening.md), and it only lets a file be written inside the folders path_policy allows.
Some writers keep their own way of writing: ``cam_post`` (``_write_temp``, ``_write_all``, which also places several
files in one go), and techdraw.export, spreadsheet.export, cam.sanity and document.save, which write in place.
"""

import errno
import os
import secrets
import stat

from .. import path_policy
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError

# ``os.link`` errors that mean the file system has no hard links, so ``_place_new`` falls back to a placeholder.
_NO_HARD_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}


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


def _place_new(temp, path):
    """Put ``temp`` at ``path`` without ever replacing a file (``FileExistsError`` if one is there): a hard link, or
    on a file system without them a placeholder made with ``O_EXCL`` that ``os.replace`` then fills. The placeholder
    is removed again if that fails."""
    try:
        os.link(temp, path)
        return
    except OSError as exc:
        if exc.errno not in _NO_HARD_LINKS:
            raise
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        placeholder = os.fstat(handle)
    finally:
        os.close(handle)
    try:
        os.replace(temp, path)
    except BaseException:
        try:
            current = os.lstat(path)
            if (current.st_dev, current.st_ino) == (placeholder.st_dev, placeholder.st_ino):
                os.remove(path)
        except OSError:
            pass
        raise


def write_atomic(path, write, overwrite, tool):
    """The size in bytes of ``path`` after ``write(temp)`` filled a new hidden file beside it (same extension, as the
    exporters pick the format by it) that is then put in place: with ``overwrite`` by ``os.replace``, else by
    ``_place_new``, which never replaces a file. Check ``path`` with ``check_target`` first. A new file gets the
    mode the umask allows (0o666 less the umask), a replaced file keeps its mode. On any failure, including a write
    of no data, the temp file is removed and ``path`` is left as it was; errors name ``path``, not the temp file."""
    directory, name = os.path.split(path)
    temp = os.path.join(directory, ".%s.%s%s" % (name, secrets.token_hex(8), os.path.splitext(name)[1]))
    try:
        handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)  # the kernel applies the umask
    except OSError as exc:
        raise ToolError(EXECUTION_ERROR, "%s: cannot write in the directory of %r: %s; no file was written"
                        % (tool, path, _reason(exc, temp, path))) from None  # fmt: skip
    try:
        mode = stat.S_IMODE(os.fstat(handle).st_mode)
    finally:
        os.close(handle)
    try:
        try:
            write(temp)
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(EXECUTION_ERROR, "%s: writing %r failed: %s; no file was written"
                            % (tool, path, _reason(exc, temp, path))) from exc  # fmt: skip
        size = os.path.getsize(temp)
        if not size:
            raise ToolError(EXECUTION_ERROR, "%s: the exporter wrote no data; no file was written to %r" % (tool, path))
        if overwrite:
            try:
                replaced = os.lstat(path)
                if stat.S_ISREG(replaced.st_mode):
                    mode = stat.S_IMODE(replaced.st_mode)
            except FileNotFoundError:
                pass
        os.chmod(temp, mode)  # also when the exporter made the file anew
        handle = os.open(temp, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
        try:
            if overwrite:
                os.replace(temp, path)
            else:
                _place_new(temp, path)
        except FileExistsError:
            raise ToolError(EXECUTION_ERROR, "%s: %r already exists (created during the export) and was left as it "
                            "was; pass overwrite true to replace it" % (tool, path)) from None  # fmt: skip
        except OSError as exc:
            raise ToolError(EXECUTION_ERROR, "%s: putting %r in place failed: %s; no file was written"
                            % (tool, path, _reason(exc, temp, path))) from exc  # fmt: skip
    finally:
        if os.path.lexists(temp):
            os.remove(temp)
    return size
