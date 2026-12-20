# SPDX-License-Identifier: LGPL-3.0-only
"""The agent process's sandbox (S1, S1a, odd/tasks/security-hardening.md): bubblewrap on Linux, without Qt.

``prepare`` decides how the chat starts the agent: inside ``bwrap`` (Linux, the ``AgentSandbox`` preference on, the
default), refused when bwrap is missing, or as it is (the preference off, or not Linux). Inside the sandbox the agent
sees the whole file system read-only and writes only to the session's folder, the folders listed in MaxFCAgent's
preferences, its own state paths and a private /tmp. The user's credential folders (SSH, GnuPG, cloud and GitHub
logins, keyrings) are hidden, and so is ``$XDG_RUNTIME_DIR`` (session D-Bus, keyring and display sockets) except the
bridge's folder, which the MaxFCAgent MCP server reads. The network is shared: the agent needs its API and the
bridge on 127.0.0.1.
"""

import os
import shutil
import sys

from ..i18n import translate
from .providers import PREF_GROUP, ChatError

PREF_SANDBOX = "AgentSandbox"
NAMESPACE_FLAGS = ("--die-with-parent", "--new-session", "--unshare-user", "--unshare-pid", "--unshare-ipc",
                   "--unshare-uts")
# The paths, relative to the home folder, each agent writes its own state to (sessions, logins, caches). npm's cache
# is for the agents npx runs. Not ~/.claude.json: Claude writes it through a temporary file next to it, in the
# read-only home, so a bind of the file alone never receives a write; it stays readable, and its updates (counters,
# per-project state) are dropped while the sandbox is on.
STATE_PATHS = {
    "claude": (".claude", ".cache/claude", ".cache/claude-cli-nodejs", ".local/share/claude", ".npm"),
    "codex": (".codex", ".npm"),
    "gemini": (".gemini", ".npm"),
    "antigravity": (".gemini", ".cache/antigravity", ".npm"),
}
ALL_STATE_PATHS = tuple(dict.fromkeys(rel for rels in STATE_PATHS.values() for rel in rels))
# Hidden from the agent: emptied (folders) or blanked (files) when they exist.
HIDDEN_DIRS = (".ssh", ".gnupg", ".aws", ".config/gcloud", ".azure", ".config/gh", ".kube", ".docker",
               ".local/share/keyrings", ".password-store")
HIDDEN_FILES = (".netrc", ".git-credentials")


def enabled():
    """The ``AgentSandbox`` preference: run the agent in the sandbox (default True)."""
    import FreeCAD as App

    return App.ParamGet(PREF_GROUP).GetBool(PREF_SANDBOX, True)


def set_enabled(value):
    import FreeCAD as App

    App.ParamGet(PREF_GROUP).SetBool(PREF_SANDBOX, bool(value))


def sandbox_argv(argv, *, cwd, writable=(), hidden_dirs=(), hidden_files=(), runtime_dir=None, bridge_dir=None,
                 bwrap="bwrap"):
    """``argv`` run by ``bwrap`` in ``cwd``. Later mounts cover earlier ones: the root read-only, a fresh /dev, /proc
    and /tmp, ``runtime_dir`` emptied, ``bridge_dir`` read-only, then ``cwd`` and ``writable`` writable, and last the
    ``hidden_dirs`` emptied and ``hidden_files`` blanked, so nothing writable uncovers them."""
    args = [bwrap, *NAMESPACE_FLAGS, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    if runtime_dir:
        args += ["--tmpfs", runtime_dir]
    if bridge_dir:
        args += ["--ro-bind", bridge_dir, bridge_dir]
    for path in dict.fromkeys([cwd, *writable]):
        args += ["--bind", path, path]
    for path in hidden_dirs:
        args += ["--tmpfs", path]
    for path in hidden_files:
        args += ["--ro-bind", "/dev/null", path]
    return args + ["--chdir", cwd, "--", *argv]


def _existing(paths, exists):
    """The real paths of absolute ``paths`` that pass ``exists``, without repeats."""
    found = []
    for path in paths:
        if path and os.path.isabs(path) and exists(path):
            real = os.path.realpath(path)
            if real not in found:
                found.append(real)
    return found


def prepare(argv, cwd, bridge_file, provider_id, *, enabled, allowed=(), platform=None, which=None, environ=None):
    """How the chat starts the agent ``argv`` of ``provider_id`` in ``cwd``: ``(argv, line)``, the argv to run and
    the info line the chat shows (None for none). Raises ChatError when the sandbox is on and bwrap is missing.
    ``allowed`` are the preference folders; those that exist are writable too. ``platform``, ``which`` and
    ``environ`` default to ``sys.platform``, ``shutil.which`` and ``os.environ``."""
    platform = sys.platform if platform is None else platform
    which = shutil.which if which is None else which
    environ = os.environ if environ is None else environ
    if not platform.startswith("linux"):
        return list(argv), None
    if not enabled:
        return list(argv), translate(
            "MaxFCAgent", "The agent runs without a sandbox: it can write wherever your user can. The sandbox is "
                          "turned off in Edit > Preferences > MaxFCAgent.")
    bwrap = which("bwrap")
    if bwrap is None:
        raise ChatError(translate("MaxFCAgent", "Cannot start the agent in its sandbox: bwrap was not found. Install "
                                                "bubblewrap, or turn the sandbox off in Edit > Preferences > "
                                                "MaxFCAgent."))
    home = environ.get("HOME") or os.path.expanduser("~")
    folders = [folder for folder in _existing(allowed, os.path.isdir) if folder != os.path.realpath(cwd)]
    for rel in STATE_PATHS.get(provider_id, ()):  # the home is read-only inside: a first run could not make them
        try:
            os.makedirs(os.path.join(home, rel), mode=0o700, exist_ok=True)
        except OSError:  # then it is not bound, as before
            pass
    state = _existing([os.path.join(home, rel) for rel in STATE_PATHS.get(provider_id, ALL_STATE_PATHS)],
                      os.path.exists)
    runtime = _existing([environ.get("XDG_RUNTIME_DIR")], os.path.isdir)
    bridge = _existing([os.path.dirname(bridge_file)], os.path.isdir)
    full = sandbox_argv(
        argv, cwd=cwd, writable=folders + state, bwrap=bwrap,
        hidden_dirs=_existing([os.path.join(home, rel) for rel in HIDDEN_DIRS], os.path.isdir),
        hidden_files=_existing([os.path.join(home, rel) for rel in HIDDEN_FILES], os.path.isfile),
        runtime_dir=runtime[0] if runtime else None, bridge_dir=bridge[0] if bridge else None)
    return full, translate("MaxFCAgent", "The agent runs in a sandbox (bwrap): it can write only in %s, in its own "
                                         "settings folders and in a private /tmp.") % ", ".join([cwd, *folders])


def for_chat(argv, cwd, bridge_file, provider_id):
    """``prepare`` with MaxFCAgent's preferences: ``AgentSandbox`` and the allowed folders."""
    from .. import path_policy

    return prepare(argv, cwd, bridge_file, provider_id, enabled=enabled(), allowed=path_policy.preference_folders())
