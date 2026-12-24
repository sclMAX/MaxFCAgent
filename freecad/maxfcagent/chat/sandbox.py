# SPDX-License-Identifier: LGPL-3.0-only
"""The agent process's sandbox (S1, S1a, odd/tasks/security-hardening.md): bubblewrap on Linux, without Qt.

``prepare`` decides how the chat starts the agent: inside ``bwrap`` (Linux, the ``AgentSandbox`` preference on, the
default), refused when bwrap is missing, or as it is (the preference off, or not Linux). Inside the sandbox the agent
sees the whole file system read-only and writes only to the session's folder, the folders listed in MaxFCAgent's
preferences except those marked read-only (S6, odd/tasks/agent-config.md), its own state paths (their settings,
hooks and plugins read-only again) and a private /tmp. The user's credentials (SSH, GnuPG, cloud, GitHub, npm and
PyPI logins, keyrings, browser profiles, the X cookie) are hidden, and so is ``$XDG_RUNTIME_DIR``
(session D-Bus, keyring and display sockets) except the bridge's folder, which the
MaxFCAgent MCP server reads, and so are the system daemons' sockets (system D-Bus, libvirt, podman, containerd,
docker, LXD, Incus). The network is shared: the agent needs its API and the bridge on 127.0.0.1.
The sandbox refuses a project folder that is the home folder or above it, which would make the whole home writable.
Antigravity reads its sign-in from the keyring over the session D-Bus: for it alone an ``xdg-dbus-proxy`` that lets
through only ``org.freedesktop.secrets`` runs outside the sandbox, its socket bound at ``$XDG_RUNTIME_DIR/bus`` inside
(S2, odd/tasks/antigravity-keyring.md).
"""

import os
import shutil
import socket
import stat
# Audited: only runs bwrap and xdg-dbus-proxy, found on PATH, with argument lists and no shell (added nosec B404)
import subprocess  # nosec B404
import sys
import tempfile
import time
import urllib.parse

from .. import path_policy
from ..i18n import translate
from . import web_switch
from .providers import PREF_GROUP, ChatError

PREF_SANDBOX = "AgentSandbox"
PREFLIGHT_TIMEOUT = 10  # seconds for the one bwrap run that checks it can make a user namespace here
# The bwrap paths whose preflight passed in this process (S5a, odd/tasks/security-followups.md): not run again on the
# GUI thread for each chat. A failure is not kept, so the next chat checks again. Tests patch it with a fresh set.
_PREFLIGHT_PASSED = set()
PROXY_TIMEOUT = 5  # seconds xdg-dbus-proxy has to say it is ready
PROXY_STOP_TIMEOUT = 2  # seconds it has to exit once its --fd closes, before it is killed
# Seconds an empty leftover proxy folder must be old before it is removed: a younger one may be another FreeCAD's
# folder in the instant before its proxy binds its socket (S4, odd/tasks/followups-3.md).
LEFTOVER_AGE = 30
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
# agent could still create it. In ~/.gemini/antigravity-cli only Antigravity's config: the rest is its working state
# (brain/, conversations, databases, logs; S3, odd/tasks/antigravity-keyring.md).
_GEMINI_SETTINGS = (".gemini/settings.json", ".gemini/settings.json.bak", ".gemini/config", ".gemini/extensions",
                    ".gemini/commands", ".gemini/GEMINI.md", ".gemini/antigravity-cli/settings.json",
                    ".gemini/antigravity-cli/mcp_config.json", ".gemini/antigravity-cli/plugins",
                    ".gemini/antigravity-cli/skills", ".gemini/antigravity-cli/mcp", ".gemini/antigravity-cli/bin",
                    ".gemini/antigravity-cli/builtin")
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


def _parent_first(paths):
    """``paths`` in their order, except that a folder comes before those inside it: a later bind covers it."""
    ordered = []
    for path in paths:
        first = next((i for i, other in enumerate(ordered) if _inside(other, path)), len(ordered))
        ordered.insert(first, path)
    return ordered


def _folder_binds(writable, marked):
    """``{folder: bwrap option}``: the ``writable`` folders and the ``marked`` ones, read-only also when in both."""
    return {**dict.fromkeys(writable, "--bind"), **dict.fromkeys(marked, "--ro-bind")}


def _bound_writable(path, binds):
    """The innermost folder of ``binds`` that holds ``path`` is a writable one."""
    holders = [folder for folder in binds if _inside(path, folder)]
    return bool(holders) and binds[max(holders, key=len)] == "--bind"


def _pins(binds):
    """The folders above those of ``binds`` that the agent could rename (F1, odd/tasks/agent-config.md), when a folder
    is marked: above a marked one, that would leave its mark on an empty path; above a writable one, a link to a folder
    below the mark could take its place and lift it. Bound on themselves, writable as they are, they are mount points
    and cannot be renamed."""
    pins = {}
    for path in binds if "--ro-bind" in binds.values() else ():
        folder = os.path.dirname(path)
        while folder != os.path.dirname(folder):
            if folder not in binds and _bound_writable(folder, binds):
                pins[folder] = "--bind"
            folder = os.path.dirname(folder)
    return pins


def sandbox_argv(argv, *, cwd, writable=(), marked=(), readonly=(), hidden_dirs=(), hidden_files=(), runtime_dir=None,
                 bridge_dir=None, bus_socket=None, bwrap="bwrap"):
    """``argv`` run by ``bwrap`` in ``cwd``. Later mounts cover earlier ones: the root read-only, a fresh /dev, /proc
    and /tmp, ``runtime_dir`` emptied, ``bridge_dir`` read-only, ``bus_socket`` (with a ``runtime_dir``) at
    ``runtime_dir/bus``, then ``cwd`` and ``writable`` writable and the ``marked`` folders read-only (also when they
    are ``cwd`` or in ``writable``), each folder after the ones it is in, with the ones between them pinned (``_pins``),
    ``readonly`` read-only again, and last the ``hidden_dirs`` emptied and ``hidden_files`` blanked, so nothing
    writable uncovers them. A socket bound read-only still connects. A ``marked`` folder that holds /tmp or
    ``runtime_dir`` is not bound, unless it is inside a writable one: it would uncover the real one, and the root is
    read-only already."""
    # Audited: not a shared temporary file: this /tmp is the empty private one bwrap mounts in the sandbox
    # (added nosec B108)
    args = [bwrap, *NAMESPACE_FLAGS, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp"]  # nosec B108
    if runtime_dir:
        args += ["--tmpfs", runtime_dir]
    if bridge_dir:
        args += ["--ro-bind", bridge_dir, bridge_dir]
    if runtime_dir and bus_socket:
        args += ["--ro-bind", bus_socket, os.path.join(runtime_dir, "bus")]
    binds = _folder_binds([cwd, *writable], marked)
    binds.update(_pins(binds))
    # Audited: a mount point of the sandbox to compare with, no file is made there (added nosec B108)
    covered = [path for path in ("/dev", "/proc", "/tmp", runtime_dir) if path]  # nosec B108
    for path in _parent_first(binds):
        if binds[path] == "--ro-bind" and any(_inside(mount, path) for mount in covered) and not any(
                option == "--bind" and _inside(path, folder) for folder, option in binds.items()):
            continue
        args += [binds[path], path, path]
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


class _KeyringProxy:
    """A running xdg-dbus-proxy: calling it ends the proxy (its --fd closes) and removes its private folder. Calling
    it again does nothing."""

    def __init__(self, process, sync, folder):
        self._process, self._sync, self._folder = process, sync, folder

    def __call__(self):
        sync, self._sync = self._sync, None
        if sync is None:
            return
        sync.close()  # the proxy stops when its --fd closes
        try:
            self._process.wait(timeout=PROXY_STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        shutil.rmtree(self._folder, ignore_errors=True)


def _unix_path(address):
    """The socket path of a single ``unix:`` D-Bus address with a ``path=``, else None (abstract, other transports,
    a list of addresses)."""
    transport, _, params = address.partition(":")
    if transport != "unix" or ";" in params:
        return None
    for param in params.split(","):
        key, _, value = param.partition("=")
        if key == "path":
            return urllib.parse.unquote(value)
    return None


def _bus_address(environ, runtime_dir):
    """The session bus address: ``DBUS_SESSION_BUS_ADDRESS`` unless its ``unix:path`` is no socket (left from an
    ended session), else ``runtime_dir/bus`` when it is a socket."""
    address = environ.get("DBUS_SESSION_BUS_ADDRESS")
    if address:
        path = _unix_path(address)
        if path is None or _is_socket(path):
            return address
    bus = os.path.join(runtime_dir, "bus")
    return "unix:path=" + bus if _is_socket(bus) else None


def _remove_leftover_folders(runtime_dir):
    """Remove the empty ``maxfcagent-dbus-*`` folders older than ``LEFTOVER_AGE`` in ``runtime_dir``, left when
    FreeCAD ended without the stop (a crash). A running proxy's folder holds its socket, so it stays."""
    try:
        names = os.listdir(runtime_dir)
    except OSError:
        return
    oldest = time.time() - LEFTOVER_AGE
    for name in names:
        if name.startswith("maxfcagent-dbus-"):
            path = os.path.join(runtime_dir, name)
            try:
                if os.lstat(path).st_mtime < oldest:
                    os.rmdir(path)
            except OSError:  # not empty, or not a folder
                pass


def _start_keyring_proxy(proxy, address, runtime_dir, popen):
    """Start ``proxy`` (xdg-dbus-proxy) on ``address``, letting through only ``org.freedesktop.secrets``, with its
    socket in a new private folder in ``runtime_dir``; wait until it is ready. Returns ``(socket path, stop)``. The
    proxy holds one end of a socketpair as its --fd, writes a byte on it when ready and exits when the other end,
    kept here, closes (also when FreeCAD exits). Raises ChatError when it does not start, leaving no socket, process
    or folder behind."""
    _remove_leftover_folders(runtime_dir)
    folder = tempfile.mkdtemp(prefix="maxfcagent-dbus-", dir=runtime_dir)  # mode 0700
    path = os.path.join(folder, "bus")
    sync = process = None
    try:
        sync, theirs = socket.socketpair()
        try:
            process = popen([proxy, "--fd=%d" % theirs.fileno(), address, path, "--filter",
                             "--talk=org.freedesktop.secrets"], pass_fds=(theirs.fileno(),), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL)
        finally:
            theirs.close()
        sync.settimeout(PROXY_TIMEOUT)
        try:
            ready = sync.recv(1)
        except socket.timeout:
            detail = translate("MaxFCAgent", "timed out after %d seconds") % PROXY_TIMEOUT
        else:
            if ready:
                return path, _KeyringProxy(process, sync, folder)
            try:
                code = process.wait(timeout=PROXY_STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                code = process.wait()
            detail = translate("MaxFCAgent", "exit code %d") % code
    except Exception as exc:  # noqa: BLE001 - whatever stopped it, nothing it started is left behind
        detail = str(exc)
    if sync is not None:
        sync.close()
    if process is not None and process.poll() is None:
        process.kill()
        process.wait()
    shutil.rmtree(folder, ignore_errors=True)
    raise ChatError(translate("MaxFCAgent", "Cannot start the agent in its sandbox: xdg-dbus-proxy, which gives "
                                            "Antigravity its keyring, did not start (%s). Turn the sandbox off in "
                                            "Edit > Preferences > MaxFCAgent.") % detail)


def exists(platform=None):
    """Whether this system has a sandbox for the agent: only Linux."""
    return (sys.platform if platform is None else platform).startswith("linux")


def prepare(argv, cwd, bridge_file, provider_id, *, enabled, allowed=(), read_only=(), platform=None, which=None,
            environ=None, run=None, popen=None):
    """How the chat starts the agent ``argv`` of ``provider_id`` in ``cwd``: ``(argv, line, stop)``, the argv to run,
    the info line the chat shows (None for none) and a callable that ends what was started for this agent (the
    keyring proxy), or None. Raises ChatError when the sandbox is on and ``cwd`` is the home folder or above it,
    bwrap is missing, bwrap cannot make its sandbox here (one quick ``run`` of it), or Antigravity's keyring proxy does
    not start. ``cwd`` is bound and entered by its real path: bwrap cannot mount on a symbolic link. ``allowed`` are
    the preference folders; those that exist, other than the home folder or above it, are writable too. ``read_only``
    are the folders marked read-only: none is writable, nor is ``cwd`` or an allowed folder when one of them decides
    for it (``path_policy.deciding_mark``); the agent's own state folders stay writable inside one. ``platform``,
    ``which``, ``environ``, ``run`` and ``popen`` default to ``sys.platform``, ``shutil.which``, ``os.environ``,
    ``subprocess.run`` and ``subprocess.Popen``."""
    platform = sys.platform if platform is None else platform
    which = shutil.which if which is None else which
    environ = os.environ if environ is None else environ
    run = subprocess.run if run is None else run
    popen = subprocess.Popen if popen is None else popen
    if not exists(platform):
        return list(argv), translate("MaxFCAgent", "The agent runs without a sandbox: there is none on this system. It "
                                                   "can write wherever your user can."), None
    if not enabled:
        return list(argv), translate(
            "MaxFCAgent", "The agent runs without a sandbox: it can write wherever your user can. The sandbox is "
                          "turned off in Edit > Preferences > MaxFCAgent."), None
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
    marked = _existing(read_only, os.path.isdir)
    writable = [folder for folder in [cwd, *_existing(allowed, os.path.isdir)]
                if (folder == cwd or not _inside(real_home, folder))
                and path_policy.deciding_mark(folder, allowed, read_only) is None]
    writable = list(dict.fromkeys(writable))
    if cwd not in writable:
        marked.append(cwd)
    for rel in STATE_PATHS.get(provider_id, ()):  # the home is read-only inside: a first run could not make them
        try:
            os.makedirs(os.path.join(home, rel), mode=0o700, exist_ok=True)
        except OSError:  # then it is not bound, as before
            pass
    state = _existing([os.path.join(home, rel) for rel in STATE_PATHS.get(provider_id, ALL_STATE_PATHS)],
                      os.path.exists)
    settings = _existing([os.path.join(home, rel)
                          for rel in STATE_READONLY_PATHS.get(provider_id, ALL_STATE_READONLY_PATHS)], os.path.exists)
    if web_switch.GEMINI_POLICY in argv:  # not found, Gemini would say nothing and keep its web: also from /tmp
        settings.append(web_switch.GEMINI_POLICY)
    runtime = _existing([environ.get("XDG_RUNTIME_DIR")], os.path.isdir)
    bridge = _existing([os.path.dirname(bridge_file)], os.path.isdir)
    if writable:
        line = translate("MaxFCAgent", "The agent runs in a sandbox (bwrap): it can write only in %s, in its own "
                                       "settings folders and in a private /tmp.") % ", ".join(writable)
    else:  # the session's folder is marked read-only
        line = translate("MaxFCAgent", "The agent runs in a sandbox (bwrap): it can write only in its own settings "
                                       "folders and in a private /tmp.")
    binds = _folder_binds(writable + state, marked)
    unbound = [path for path in read_only if os.path.isabs(path) and not os.path.isdir(path)
               and _bound_writable(os.path.realpath(path), binds)]
    if unbound:
        line += " " + translate("MaxFCAgent", "These read-only folders were not found or cannot be examined, so the "
                                              "agent may write there until the next New chat: %s.") % ", ".join(unbound)
    bus_socket = stop = None
    if provider_id == "antigravity":  # it reads its sign-in from the keyring (org.freedesktop.secrets)
        address = _bus_address(environ, runtime[0]) if runtime else None
        proxy = which("xdg-dbus-proxy")
        if address is None:
            note = translate("MaxFCAgent", "Antigravity cannot reach your keyring in the sandbox (no session D-Bus was "
                                           "found), so it may not sign in. Turn the sandbox off in Edit > Preferences "
                                           "> MaxFCAgent if it does not.")
        elif proxy is None:
            note = translate("MaxFCAgent", "Antigravity cannot reach your keyring in the sandbox (xdg-dbus-proxy was "
                                           "not found), so it may not sign in. Install xdg-dbus-proxy, or turn the "
                                           "sandbox off in Edit > Preferences > MaxFCAgent.")
        else:  # last: nothing after it raises, so a started proxy always reaches the caller
            bus_socket, stop = _start_keyring_proxy(proxy, address, runtime[0], popen)
            note = translate("MaxFCAgent", "Its keyring is reachable through a filtered D-Bus proxy "
                                           "(org.freedesktop.secrets only).")
        line += " " + note
    full = sandbox_argv(
        argv, cwd=cwd, writable=writable + state, marked=marked, readonly=settings, bwrap=bwrap,
        hidden_dirs=_existing([os.path.join(home, rel) for rel in HIDDEN_DIRS] + list(SYSTEM_SOCKET_DIRS),
                              os.path.isdir),
        hidden_files=_existing([os.path.join(home, rel) for rel in HIDDEN_FILES] + [environ.get("XAUTHORITY")],
                               os.path.isfile)
        + _existing(SYSTEM_SOCKET_FILES, _is_socket),
        runtime_dir=runtime[0] if runtime else None, bridge_dir=bridge[0] if bridge else None, bus_socket=bus_socket)
    return full, line, stop


def for_chat(argv, cwd, bridge_file, provider_id):
    """``prepare`` with MaxFCAgent's preferences: ``AgentSandbox``, the allowed folders and the read-only ones."""
    return prepare(argv, cwd, bridge_file, provider_id, enabled=enabled(), allowed=path_policy.preference_folders(),
                   read_only=path_policy.read_only_folders())
