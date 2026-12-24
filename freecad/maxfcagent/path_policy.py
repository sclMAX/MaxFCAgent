# SPDX-License-Identifier: LGPL-3.0-only
"""The folders MaxFCAgent's tools may read and write (S3, S3a, odd/tasks/security-hardening.md).

Every tool that opens a file at a path the agent gives checks it with ``check`` first. Allowed are only:

1. the folder of the active FreeCAD document, once it is saved (``App.ActiveDocument.FileName``);
2. the chat session folder, set by the chat with ``set_session_folder``;
3. the folders listed in MaxFCAgent's preferences (Edit > Preferences > MaxFCAgent): the string ``AllowedFolders``
   in ``User parameter:BaseApp/Preferences/Mod/MaxFCAgent``, absolute folders separated by ``os.pathsep``
   (":" on Linux and macOS, ";" on Windows), so a folder whose path holds that character cannot be listed;
4. the folders the user gives to the current chat session (S5, odd/tasks/agent-config.md), added only by the chat's
   button through ``grant_session_folder``: kept in memory, never saved, and gone when the session's folder is set
   again or cleared.

Inside them, and only with the FreeCAD window, the user is asked before a tool uses a folder (S6,
odd/tasks/release-0.1.md; the dialog is in ``approval``): ``approve`` keeps the answers in memory, one for the running
registry call or one for the chat. Without the window the agent's own program is what asks.

The string ``ReadOnlyFolders`` of the same group, in the same format, marks folders read-only (S6,
odd/tasks/agent-config.md): the tools read there but do not write. For a write, the deepest folder of the two lists
that holds the path decides, and read-only wins a tie; the document's folder, the session's and the ones given to
it never lift a mark.

A folder that does not exist is skipped, its mark too. Paths are compared after ``os.path.realpath``, so neither
".." nor a symbolic link leads out of an allowed folder; marks are compared by the folders' identity on disk, so
another spelling of a marked folder (a file system that ignores case) does not lift its mark. Only the reading of
FreeCAD's document and preferences needs FreeCAD; it is imported when they are read.
"""

import os
import stat

from . import approval, context
from .errors import INVALID_PARAMS, ToolError
from .i18n import translate

PREFERENCES = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
ALLOWED_FOLDERS = "AllowedFolders"
READ_ONLY_FOLDERS = "ReadOnlyFolders"
HINT = ("Save the document in the project folder, add the folder in Edit > Preferences > MaxFCAgent or, for one chat "
        "only, with the chat's \"Add folder…\" button.")

# grants: the real paths of the folders the user gave to this session; approvals: (real folder, whether to write) of
# those the user allowed when a tool asked, a new list each time they end
_session = {"folder": None, "grants": (), "approvals": []}


def set_session_folder(path):
    """The chat session's folder, or None when there is none. The folders given to the session before, and those the
    user allowed when asked, end here."""
    _session.update(folder=path or None, grants=())
    end_approvals()


def end_approvals():
    """Forget the folders the user allowed for the chat. A dialog that is open closes, and allows nothing."""
    _session["approvals"] = []
    approval.close()


def session_grants():
    """The folders given to this session that are still what the user gave: one that is missing, or whose path now
    goes through a symbolic link, is left out."""
    return [folder for folder in _session["grants"] if os.path.isdir(folder) and os.path.realpath(folder) == folder]


def grant_session_folder(folder):
    """Let the tools read and write in ``folder`` until the session ends. Only a click of the user may lead here: no
    tool calls it. Returns ``(its real path, None)``, or ``(None, why it was not given)``, a text for the user."""
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        return None, translate("MaxFCAgent", "%s was not given to this chat: it is not the absolute path of an "
                                             "existing folder.") % folder
    real = os.path.realpath(folder)
    try:
        real.encode("utf-8")
    except UnicodeEncodeError:  # no message to the agent could name it
        return None, translate("MaxFCAgent", "%s was not given to this chat: the name of the folder it leads to is not "
                                             "valid UTF-8 text.") % folder
    mark = read_only_mark(real)
    if mark:
        return None, translate("MaxFCAgent", "%s was not given to this chat: it is in the folder %s, which is marked "
                                             "read-only. To change it: Edit > Preferences > MaxFCAgent, or the "
                                             "Folders tab of the chat's settings.") % (real, mark)
    # not the active document's folder: that access goes when another document becomes active
    lasting = _real_folders([_session["folder"], *session_grants(), *preference_folders()])
    if any(_inside(real, writable) and read_only_mark(writable) is None for writable in lasting):
        return None, translate("MaxFCAgent", "%s was not given to this chat: MaxFCAgent's tools may already write "
                                             "there.") % real
    _session["grants"] += (real,)
    return real, None


def revoke_session_folder(folder):
    """Take back a folder of ``session_grants``."""
    _session["grants"] = tuple(granted for granted in _session["grants"] if granted != folder)


def parse_folders(text):
    """The folders of a folder list preference's text, stripped, without empty entries or repeats."""
    folders = []
    for entry in text.split(os.pathsep):
        entry = entry.strip()
        if entry and entry not in folders:
            folders.append(entry)
    return folders


def serialize_folders(folders):
    """The preference text of ``folders`` (``parse_folders`` reads it back)."""
    return os.pathsep.join(folders)


def read_only_folders():
    """The folders MaxFCAgent's preferences mark read-only, as written there."""
    import FreeCAD as App

    return parse_folders(App.ParamGet(PREFERENCES).GetString(READ_ONLY_FOLDERS, ""))


def _without(folders, marked):
    """``folders`` less those that are, by their real path, one of ``marked``."""
    real = {os.path.realpath(folder) for folder in marked}
    return [folder for folder in folders if os.path.realpath(folder) not in real]


def preference_folders():
    """The folders MaxFCAgent's preferences let the tools write, as written there; one that is also marked read-only
    (the preferences edited by hand) is left out."""
    import FreeCAD as App

    folders = parse_folders(App.ParamGet(PREFERENCES).GetString(ALLOWED_FOLDERS, ""))
    return _without(folders, read_only_folders())


def real_folder(folder):
    """The name to list ``folder`` by: its real path, so replacing a symbolic link does not move it; as given when it is not absolute or ``parse_folders`` would not read its real path back."""
    real = os.path.realpath(folder)
    return real if os.path.isabs(folder) and parse_folders(real) == [real] else folder


def set_preference_folders(folders, read_only=()):
    """Save both lists whole: the ``folders`` the tools may write and the ``read_only`` ones, these by their real
    paths. The writable ones are saved as listed: resolving a link here, which the agent may have made meanwhile, would
    list its target as a folder the user chose, and that could lift a mark. A folder in both is saved as read-only
    only. The marks go first, so no moment between the two writes lifts a new one."""
    import FreeCAD as App

    group = App.ParamGet(PREFERENCES)
    group.SetString(READ_ONLY_FOLDERS, serialize_folders(dict.fromkeys(map(real_folder, read_only))))
    group.SetString(ALLOWED_FOLDERS, serialize_folders(_without(folders, read_only)))


def remove_preference_folder(folder):
    """Take ``folder``, as listed, off the preferences. Without its mark an allowed folder above it decides."""
    set_preference_folders([item for item in preference_folders() if item != folder],
                           [item for item in read_only_folders() if item != folder])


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
    """The real paths of the allowed folders that exist: the active document's, the session's, those given to it, the
    preferences'. All but the last may be marked read-only: ``writable_folders`` leaves those out."""
    return _real_folders([_document_folder(), _session["folder"], *session_grants(), *preference_folders()])


def writable_folders():
    """The ``allowed_folders`` no read-only mark covers. A marked folder may still be inside one of them: whether a
    path may be written is for ``check``."""
    return [folder for folder in allowed_folders() if read_only_mark(folder) is None]


def _deciding_mark(ancestors, allowed, read_only):
    """The folder of ``read_only`` that decides for the folder chain ``ancestors`` (their ``os.stat`` results, the
    deepest first), or None when one of ``allowed`` decides or none is in the chain. Read-only wins a tie. One of
    ``allowed`` reached through a symbolic link never decides: the link could have been made to lift the mark."""
    listed = []
    for folders, marked in ((read_only, True), (allowed, False)):
        for folder in folders:
            if not marked and os.path.realpath(folder) != os.path.normpath(folder):
                continue
            look = os.stat if marked else os.lstat  # an allowed one swapped for a link meanwhile is still a link
            try:
                status = look(folder if marked else os.path.normpath(folder)) if os.path.isabs(folder) else None
            except (OSError, ValueError):  # missing, or a NUL character
                continue
            if status is not None and stat.S_ISDIR(status.st_mode):
                listed.append((status, folder if marked else None))
    for current in ancestors:
        for status, mark in listed:
            if os.path.samestat(current, status):
                return mark
    return None


def _ancestors(real):
    """The ``os.lstat`` results of ``real`` and the folders above it that exist."""
    while True:
        try:
            yield os.lstat(real)
        except (OSError, ValueError):
            pass
        parent = os.path.dirname(real)
        if parent == real:
            return
        real = parent


def _open_ancestors(fd):
    """The ``os.stat`` results of the open folder ``fd`` and the folders above it."""
    path, last = ".", None
    while True:
        current = os.stat(path, dir_fd=fd)
        if last is not None and os.path.samestat(current, last):
            return
        yield current
        path, last = os.path.join(path, ".."), current


def deciding_mark(real, allowed, read_only):
    """The folder of ``read_only`` that makes the real path ``real`` read-only given the two lists, or None."""
    return _deciding_mark(_ancestors(real), allowed, read_only)


def read_only_mark(real):
    """The folder marked read-only in the preferences that forbids writing at the real path ``real``, or None."""
    return deciding_mark(real, preference_folders(), read_only_folders())


def write_mark(path):
    """The folder marked read-only that forbids writing at the absolute ``path``, or None: the mark on its place (the
    real path of its folder plus its name) or, when it is a link, on the file it leads to."""
    place = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))
    return read_only_mark(place) or read_only_mark(os.path.realpath(path))


def read_only_mark_open(fd):
    """``read_only_mark`` of the open folder ``fd``, whatever its path leads to by now (POSIX: needs ``dir_fd``)."""
    return _deciding_mark(_open_ancestors(fd), preference_folders(), read_only_folders())


def read_only_error(path, mark, field="params.path"):
    """The refusal of a write at ``path`` by the mark on the folder ``mark``."""
    return ToolError(INVALID_PARAMS, "%s: %s cannot be written: it is in the folder %s, which is marked read-only. To "
                     "change it: Edit > Preferences > MaxFCAgent, or the Folders tab of the chat's settings."
                     % (field, path, mark), {"path": field, "read_only": mark})  # fmt: skip


def _inside(real, folder):
    try:
        return os.path.commonpath([folder, real]) == folder
    except ValueError:  # Windows: paths on different drives
        return False


def check_folders(path, *, write, field="params.path", also=()):
    """The real path of ``path`` when the folder rules let the agent read it (``write`` false) or write it (``write``
    true): an absolute path (no "~") whose real path is inside an allowed folder or, to read it, a read-only one. A
    write a read-only mark forbids (module docstring) is refused naming the marked folder, also when ``path`` is a link
    to a file there. For a write the real path is the real path of its folder plus its name, so a file that does not
    exist yet can be checked. ``also`` adds folders for this one call (FreeCAD's own read-only resources a tool offers,
    such as its bundled fonts). Raises ``invalid_params`` otherwise. It does not ask the user: ``check`` does."""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ToolError(INVALID_PARAMS, "%s: give an absolute file path, got %r" % (field, path), {"path": field})
    if "\x00" in path:
        raise ToolError(INVALID_PARAMS, "%s: %r has a NUL character" % (field, path), {"path": field})
    if write:
        real = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))
        mark = write_mark(path)
        if mark:
            raise read_only_error(path, mark, field)
        folders = writable_folders()
    else:
        real = os.path.realpath(path)
        folders = _real_folders(allowed_folders() + read_only_folders())
    if any(_inside(real, folder) for folder in folders + _real_folders(also)):
        return real
    shown = ["%s (read-only)" % folder if not write and read_only_mark(folder) else folder for folder in folders]
    raise ToolError(INVALID_PARAMS, "%s: %s is outside the folders MaxFCAgent may use: %s. %s"
                    % (field, path, ", ".join(shown) or "none", HINT), {"path": field, "allowed": folders})  # fmt: skip


def check(path, *, write, field="params.path", also=()):
    """``path`` once ``check_folders`` and, with the FreeCAD window, the user let the agent use it. A file in one of
    ``also`` is not asked for."""
    def place():
        real = check_folders(path, write=write, field=field, also=also)
        return real, os.path.dirname(real) if write or not os.path.isdir(real) else real

    if any(_inside(place()[0], folder) for folder in _real_folders(also)):
        return path
    approve(path, place, write, field)
    return path


def check_later_write(path, *, field):
    """Check ``path``, a file or folder FreeCAD may write by itself later: one the tools may read, with no read-only
    mark, and that the user lets them write."""
    def place():
        real = check_folders(path, write=False, field=field)
        mark = write_mark(path)
        if mark:
            raise read_only_error(path, mark, field)
        return real, real if os.path.isdir(real) else os.path.dirname(real)

    approve(path, place, True, field)


def _approved(folder, write, once):
    """Whether the user already let the tools read or write in the real path ``folder``: a folder given to the chat or
    allowed for it, with those inside, or this one in ``once``, the running call's. Writing includes reading."""
    return any(_inside(folder, given) for given in session_grants()) or any(
        _inside(folder, allowed) and (writes or not write) for allowed, writes in _session["approvals"]) or any(
        folder == allowed and (writes or not write) for allowed, writes in once)


def approve(path, place, write, field):
    """Ask the user to let the tools use ``path``, unless there is no window or it is already approved; raises when they
    do not, when nobody answers in time and when the question is not completed (it fails, or its chat, its client or
    the active document is gone). ``place()`` applies the folder rules and gives the real path and folder to use: it
    runs again after the answer, which is only for what the dialog showed."""
    import FreeCAD as App

    real, folder = place()
    call = context.current_call()
    if not getattr(App, "GuiUp", False) or _approved(folder, write, call["approvals"]):
        return
    chat = _session["approvals"]
    active = App.ActiveDocument.Name if App.ActiveDocument else None
    detail = ""
    try:
        answer = approval.ask(real, folder, write, call["started"])
    except Exception as exc:  # noqa: BLE001 - whatever failed, the user did not say yes
        answer, detail = approval.ENDED, " (%s: %s)" % (type(exc).__name__, exc)
    if _session["approvals"] is not chat or not _activate(active):
        answer = approval.ENDED
    if answer is None:
        raise ToolError(INVALID_PARAMS, "%s: the user did not allow MaxFCAgent's tools to %s %s. Do not try again: ask "
                        "the user." % (field, "write" if write else "read", path), {"path": field})  # fmt: skip
    if answer not in (approval.ONCE, approval.CHAT) or place() != (real, folder):
        problem = ("nobody answered in FreeCAD in time" if answer == approval.LATE else
                   "the question in FreeCAD could not be completed")
        App.Console.PrintWarning("MaxFCAgent: %s %s was not allowed: %s%s\n"
                                 % ("writing" if write else "reading", approval.visible(real), problem, detail))
        raise ToolError(INVALID_PARAMS, "%s: %s was not allowed: %s. Ask the user before you try again."
                        % (field, path, problem), {"path": field})  # fmt: skip
    (call["approvals"] if answer == approval.ONCE else chat).append((folder, write))


def _activate(name):
    """Make the document ``name`` (None: none) the active one again, for a tool that works on the active document after
    a question during which another became active. False when that cannot be done."""
    import FreeCAD as App

    if (App.ActiveDocument.Name if App.ActiveDocument else None) == name:
        return True
    if name not in App.listDocuments():
        return False
    App.setActiveDocument(name)
    return True
