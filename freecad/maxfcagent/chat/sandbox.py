# SPDX-License-Identifier: LGPL-3.0-only
"""The agent process's sandbox (S1, S1a, odd/tasks/security-hardening.md): bubblewrap on Linux, without Qt.

``prepare`` decides how the chat starts the agent: inside ``bwrap`` (Linux, the ``AgentSandbox`` preference on, the
default), refused when bwrap is missing, or as it is (the preference off, or not Linux). Inside the sandbox the agent
sees the whole file system read-only and writes only to the session's folder, the folders listed in MaxFCAgent's
preferences, its own state paths (their settings, hooks and plugins read-only again) and a private /tmp. The user's
credentials (SSH, GnuPG, cloud, GitHub, npm and PyPI logins, keyrings, browser profiles, the X cookie) are hidden, and
so is ``$XDG_RUNTIME_DIR`` (session D-Bus, keyring and display sockets) except the bridge's folder, which the
MaxFCAgent MCP server reads, and so are the system daemons' sockets (system D-Bus, libvirt, podman, containerd,
docker, LXD, Incus). The network is shared: the agent needs its API and the bridge on 127.0.0.1.
The sandbox refuses a project folder that is the home folder or above it, which would make the whole home writable.
"""

import os
import shutil
import stat
import subprocess
import sys

from ..i18n import translate
from .providers import PREF_GROUP, ChatError

PREF_SANDBOX = "AgentSandbox"
PREFLIGHT_TIMEOUT = 10  # seconds for the one bwrap run that checks it can make a user namespace here
# The bwrap paths whose preflight passed in this process (S5a, odd/tasks/security-followups.md): not run again on the
# GUI thread for each chat. A failure is not kept, so the next chat checks again. Tests patch it with a fresh set.
_PREFLIGHT_PASSED = set()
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
# The paths inside the state folders, relative to the home folder, that hold what runs or is read later outside the
# sandbox (settings, hooks, plugins, instructions): bound read-only over the writable state folder when they exist
# (S1a, odd/tasks/security-followups.md). Logins and sessions stay writable. A missing one is not created, so the
# agent could still create it.
_GEMINI_SETTINGS = (".gemini/settings.json", ".gemini/settings.json.bak", ".gemini/config", ".gemini/extensions",
                    ".gemini/commands", ".gemini/GEMINI.md", ".gemini/antigravity-cli")
STATE_READONLY_PATHS = {
    "claude": (".claude/settings.json", ".claude/settings.local.json", ".claude/hooks", ".claude/plugins",
               ".claude/agents", ".claude/commands", ".claude/skills", ".claude/output-styles", ".claude/CLAUDE.md"),
    "codex": (".codex/config.toml", ".codex/hooks.json", ".codex/plugins", ".codex/packages", ".codex/rules",
              ".codex/AGENTS.md"),
    "gemini": _GEMINI_SETTINGS,
    "antigravity": _GEMINI_SETTINGS,
}
ALL_STATE_READONLY_PATHS = tuple(dict.fromkeys(rel for rels in STATE_READONLY_PATHS.values() for rel in rels))
# Hidden from the agent: emptied (folders) or blanked (files) when they exist with that kind. Browser and mail
# profiles (cookies, saved passwords), Flatpak's included, are folders; ~/.Xauthority is the X display cookie.
HIDDEN_DIRS = (".ssh", ".gnupg", ".aws", ".config/gcloud", ".azure", ".config/gh", ".kube", ".docker",
               ".local/share/keyrings", ".password-store", ".mozilla", ".thunderbird", ".config/google-chrome",
               ".config/chromium", ".config/BraveSoftware", ".var/app/org.mozilla.firefox",
               ".var/app/org.mozilla.Thunderbird", ".var/app/com.google.Chrome", ".var/app/org.chromium.Chromium",
               ".var/app/com.brave.Browser")
HIDDEN_FILES = (".netrc", ".git-credentials", ".npmrc", ".pypirc", ".Xauthority")
# The system daemons' sockets (the system D-Bus, libvirt, podman, containerd, docker, LXD, Incus), which a user in
# their groups can drive: their folders emptied and the socket files blanked, when they exist. Not
# /run/systemd/resolve, where /etc/resolv.conf points (DNS), nor $XDG_RUNTIME_DIR, handled on its own.
SYSTEM_SOCKET_DIRS = ("/run/dbus", "/run/libvirt", "/run/podman", "/run/containerd", "/var/run/docker",
                      "/var/lib/lxd", "/var/snap/lxd/common/lxd", "/var/lib/incus", "/run/lxd", "/run/incus")
SYSTEM_SOCKET_FILES = ("/run/docker.sock", "/var/run/docker.sock", "/var/lib/lxd/unix.socket",
                       "/var/snap/lxd/common/lxd/unix.socket", "/var/lib/incus/unix.socket", "/run/lxd/unix.socket",
                       "/run/incus/unix.socket")


def enabled():
    """The ``AgentSandbox`` preference: run the agent in the sandbox (default True)."""
    import FreeCAD as App

    return App.ParamGet(PREF_GROUP).GetBool(PREF_SANDBOX, True)


def set_enabled(value):
    import FreeCAD as App

    App.ParamGet(PREF_GROUP).SetBool(PREF_SANDBOX, bool(value))


def sandbox_argv(argv, *, cwd, writable=(), readonly=(), hidden_dirs=(), hidden_files=(), runtime_dir=None,
                 bridge_dir=None, bwrap="bwrap"):
    """``argv`` run by ``bwrap`` in ``cwd``. Later mounts cover earlier ones: the root read-only, a fresh /dev, /proc
    and /tmp, ``runtime_dir`` emptied, ``bridge_dir`` read-only, then ``cwd`` and ``writable`` writable, ``readonly``
    read-only again over them, and last the ``hidden_dirs`` emptied and ``hidden_files`` blanked, so nothing writable
    uncovers them."""
    args = [bwrap, *NAMESPACE_FLAGS, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    if runtime_dir:
        args += ["--tmpfs", runtime_dir]
    if bridge_dir:
        args += ["--ro-bind", bridge_dir, bridge_dir]
    for path in dict.fromkeys([cwd, *writable]):
        args += ["--bind", path, path]
    for path in readonly:
        args += ["--ro-bind", path, path]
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


def _is_socket(path):
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def _inside(path, folder):
    """Real path ``path`` is ``folder`` or under it."""
    return os.path.commonpath([path, folder]) == folder


def _preflight(bwrap, run):
    """Raise ChatError when ``bwrap`` cannot make a user namespace here (an AppArmor or sysctl restriction): the
    agent would exit at once with only bwrap's error. A pass is remembered for ``bwrap`` in this process."""
    if bwrap in _PREFLIGHT_PASSED:
        return
    try:
        result = run([bwrap, "--ro-bind", "/", "/", "--unshare-user", "--", "true"], capture_output=True, text=True,
                     timeout=PREFLIGHT_TIMEOUT)
    except subprocess.TimeoutExpired:
        detail = translate("MaxFCAgent", "timed out after %d seconds") % PREFLIGHT_TIMEOUT
    except OSError as exc:
        detail = str(exc)
    else:
        if result.returncode == 0:
            _PREFLIGHT_PASSED.add(bwrap)
            return
        lines = (result.stderr or "").strip().splitlines()
        detail = lines[0] if lines else translate("MaxFCAgent", "exit code %d") % result.returncode
    raise ChatError(translate("MaxFCAgent", "Cannot start the agent in its sandbox: bwrap cannot create a sandbox on "
                                            "this system (%s). Turn the sandbox off in Edit > Preferences > "
                                            "MaxFCAgent.") % detail)


def prepare(argv, cwd, bridge_file, provider_id, *, enabled, allowed=(), platform=None, which=None, environ=None,
            run=None):
    """How the chat starts the agent ``argv`` of ``provider_id`` in ``cwd``: ``(argv, line)``, the argv to run and
    the info line the chat shows (None for none). Raises ChatError when the sandbox is on and ``cwd`` is the home
    folder or above it, bwrap is missing, or bwrap cannot make its sandbox here (one quick ``run`` of it). ``cwd`` is
    bound and entered by its real path: bwrap cannot mount on a symbolic link. ``allowed`` are the preference
    folders; those that exist, other than the home folder or above it, are writable too. ``platform``, ``which``,
    ``environ`` and ``run`` default to ``sys.platform``, ``shutil.which``, ``os.environ`` and ``subprocess.run``."""
    platform = sys.platform if platform is None else platform
    which = shutil.which if which is None else which
    environ = os.environ if environ is None else environ
    run = subprocess.run if run is None else run
    if not platform.startswith("linux"):
        return list(argv), None
    if not enabled:
        return list(argv), translate(
            "MaxFCAgent", "The agent runs without a sandbox: it can write wherever your user can. The sandbox is "
                          "turned off in Edit > Preferences > MaxFCAgent.")
    home = environ.get("HOME") or os.path.expanduser("~")
    real_home, cwd = os.path.realpath(home), os.path.realpath(cwd)
    if _inside(real_home, cwd):
        raise ChatError(translate("MaxFCAgent", "Cannot start the agent in its sandbox: its project folder is your "
                                                "home folder (or contains it), so the sandbox would let the agent "
                                                "write anywhere in it. Save the document in a project folder, or "
                                                "turn the sandbox off in Edit > Preferences > MaxFCAgent."))
    bwrap = which("bwrap")
    if bwrap is None:
        raise ChatError(translate("MaxFCAgent", "Cannot start the agent in its sandbox: bwrap was not found. Install "
                                                "bubblewrap, or turn the sandbox off in Edit > Preferences > "
                                                "MaxFCAgent."))
    _preflight(bwrap, run)
    folders = [folder for folder in _existing(allowed, os.path.isdir)
               if folder != cwd and not _inside(real_home, folder)]
    for rel in STATE_PATHS.get(provider_id, ()):  # the home is read-only inside: a first run could not make them
        try:
            os.makedirs(os.path.join(home, rel), mode=0o700, exist_ok=True)
        except OSError:  # then it is not bound, as before
            pass
    state = _existing([os.path.join(home, rel) for rel in STATE_PATHS.get(provider_id, ALL_STATE_PATHS)],
                      os.path.exists)
    settings = _existing([os.path.join(home, rel)
                          for rel in STATE_READONLY_PATHS.get(provider_id, ALL_STATE_READONLY_PATHS)], os.path.exists)
    runtime = _existing([environ.get("XDG_RUNTIME_DIR")], os.path.isdir)
    bridge = _existing([os.path.dirname(bridge_file)], os.path.isdir)
    full = sandbox_argv(
        argv, cwd=cwd, writable=folders + state, readonly=settings, bwrap=bwrap,
        hidden_dirs=_existing([os.path.join(home, rel) for rel in HIDDEN_DIRS] + list(SYSTEM_SOCKET_DIRS),
                              os.path.isdir),
        hidden_files=_existing([os.path.join(home, rel) for rel in HIDDEN_FILES] + [environ.get("XAUTHORITY")],
                               os.path.isfile)
        + _existing(SYSTEM_SOCKET_FILES, _is_socket),
        runtime_dir=runtime[0] if runtime else None, bridge_dir=bridge[0] if bridge else None)
    return full, translate("MaxFCAgent", "The agent runs in a sandbox (bwrap): it can write only in %s, in its own "
                                         "settings folders and in a private /tmp.") % ", ".join([cwd, *folders])


def for_chat(argv, cwd, bridge_file, provider_id):
    """``prepare`` with MaxFCAgent's preferences: ``AgentSandbox`` and the allowed folders."""
    from .. import path_policy

    return prepare(argv, cwd, bridge_file, provider_id, enabled=enabled(), allowed=path_policy.preference_folders())
