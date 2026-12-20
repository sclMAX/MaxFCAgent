# SPDX-License-Identifier: LGPL-3.0-only
"""The folders MaxFCAgent's tools may read and write (S3, S3a, odd/tasks/security-hardening.md).

Every tool that opens a file at a path the agent gives checks it with ``check`` first. Allowed are only:

1. the folder of the active FreeCAD document, once it is saved (``App.ActiveDocument.FileName``);
2. the chat session folder, set by the chat with ``set_session_folder``;
3. the folders listed in MaxFCAgent's preferences (Edit > Preferences > MaxFCAgent): the string ``AllowedFolders``
   in ``User parameter:BaseApp/Preferences/Mod/MaxFCAgent``, absolute folders separated by ``os.pathsep``
   (":" on Linux and macOS, ";" on Windows), so a folder whose path holds that character cannot be listed.

A folder that does not exist is skipped. Paths are compared after ``os.path.realpath``, so neither ".." nor a
symbolic link leads out of an allowed folder. Only the reading of FreeCAD's document and preferences needs
FreeCAD; it is imported when they are read.
"""

import os

from .errors import INVALID_PARAMS, ToolError

PREFERENCES = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
ALLOWED_FOLDERS = "AllowedFolders"
HINT = "Save the document in the project folder, or add the folder in Edit > Preferences > MaxFCAgent."

_session = {"folder": None}


def set_session_folder(path):
    """The chat session's folder, or None when there is none."""
    _session["folder"] = path or None


def parse_folders(text):
    """The folders of the ``AllowedFolders`` preference text, stripped, without empty entries or repeats."""
    folders = []
    for entry in text.split(os.pathsep):
        entry = entry.strip()
        if entry and entry not in folders:
            folders.append(entry)
    return folders


def serialize_folders(folders):
    """The ``AllowedFolders`` preference text of ``folders`` (``parse_folders`` reads it back)."""
    return os.pathsep.join(folders)


def preference_folders():
    """The folders listed in MaxFCAgent's preferences, as written there."""
    import FreeCAD as App

    return parse_folders(App.ParamGet(PREFERENCES).GetString(ALLOWED_FOLDERS, ""))


def set_preference_folders(folders):
    import FreeCAD as App

    App.ParamGet(PREFERENCES).SetString(ALLOWED_FOLDERS, serialize_folders(folders))


def _document_folder():
    import FreeCAD as App

    doc = App.ActiveDocument
    return os.path.dirname(doc.FileName) if doc is not None and doc.FileName else None


def _real_folders(candidates):
    folders = []
    for folder in candidates:
        if folder and os.path.isabs(folder) and os.path.isdir(folder):
            real = os.path.realpath(folder)
            if real not in folders:
                folders.append(real)
    return folders


def allowed_folders():
    """The real paths of the allowed folders that exist: the active document's, the session's, the preferences'."""
    return _real_folders([_document_folder(), _session["folder"]] + preference_folders())


def _inside(real, folder):
    try:
        return os.path.commonpath([folder, real]) == folder
    except ValueError:  # Windows: paths on different drives
        return False


def check(path, *, write, field="params.path", also=()):
    """``path`` when the agent may read it (``write`` false) or write it (``write`` true): an absolute path (no
    "~") whose real path is inside an allowed folder. For a write the real path is the real path of its folder plus
    its name, so a file that does not exist yet can be checked. ``also`` adds folders for this one call (FreeCAD's
    own read-only resources a tool offers, such as its bundled fonts). Raises ``invalid_params`` otherwise."""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ToolError(INVALID_PARAMS, "%s: give an absolute file path, got %r" % (field, path), {"path": field})
    if "\x00" in path:
        raise ToolError(INVALID_PARAMS, "%s: %r has a NUL character" % (field, path), {"path": field})
    if write:
        real = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))
    else:
        real = os.path.realpath(path)
    folders = allowed_folders()
    if any(_inside(real, folder) for folder in folders + _real_folders(also)):
        return path
    raise ToolError(INVALID_PARAMS, "%s: %s is outside the folders MaxFCAgent may use: %s. %s"
                    % (field, path, ", ".join(folders) or "none", HINT), {"path": field, "allowed": folders})  # fmt: skip
