# SPDX-License-Identifier: LGPL-3.0-only
"""Install the chat's agents from the official ACP registry (S5, S6). Qt-free, standard library only.

The panel offers a short list (``CURATED``): Claude, Codex, Gemini and Antigravity. For each, ``plan`` reads the
registry entry for this platform: a ``binary`` with a sha256 is preferred, else ``npx`` (which needs Node.js; it is
explained, never installed). ``probe`` adds the download size and the package's minimum Node.js version.

``install`` runs only when the user clicks Install. A binary is downloaded over HTTPS into a staging folder inside
the install root with a size cap, its sha256 is checked before anything is unpacked, and the archive is unpacked
refusing absolute paths, ``..``, links leaving the folder and device files. The folder then moves in one rename to
``<root>/agents/<id>/<version>/`` with a manifest (``MANIFEST``). An npx agent gets only the manifest, which pins
the package version; npx downloads it on first start. Nothing downloaded is ever run here. A failed or cancelled
install leaves nothing behind. ``installed`` reads the manifests back; ``remove_older`` and ``uninstall`` remove
what was installed here, and nothing else.
"""

import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import stat
# Audited: only runs ``node --version``, as an argument list and without a shell (added nosec B404)
import subprocess  # nosec B404
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REGISTRY_URL = "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json"
NPM_REGISTRY_URL = "https://registry.npmjs.org"
CURATED = (
    {"id": "claude-acp", "provider": "claude", "name": "Claude"},
    {"id": "codex-acp", "provider": "codex", "name": "Codex"},
    {"id": "gemini", "provider": "gemini", "name": "Gemini"},
    {"id": "antigravity-acp", "provider": "antigravity", "name": "Antigravity"},
)
MANIFEST = "maxfcagent-install.json"
TIMEOUT = 30  # seconds per network operation
REGISTRY_MAX = 4 * 1024 * 1024
DOWNLOAD_MAX = 1024 * 1024 * 1024
# A whole download may take DOWNLOAD_MIN_SECONDS plus one second per DOWNLOAD_MIN_RATE bytes (of the announced size,
# or of what arrived when larger or unannounced): 117 MB gets about an hour. A slower download is stopped.
DOWNLOAD_MIN_SECONDS = 600
DOWNLOAD_MIN_RATE = 32 * 1024
EXTRACT_MAX = 3 * 1024 * 1024 * 1024
LINK_MAX = 4 * 1024  # a zip symlink's target, stored as the entry's data
# A .partial-* staging folder is a crash's leftover, removed by the next install, only when neither it nor its direct
# entries changed for this long; a younger one may belong to another FreeCAD's install still running.
STALE_PARTIAL_SECONDS = 24 * 3600
CHUNK = 64 * 1024
USER_AGENT = "MaxFCAgent"

_ARCHIVES = ((".tar.gz", "tar.gz"), (".tgz", "tar.gz"), (".tar.bz2", "tar.bz2"), (".tbz2", "tar.bz2"),
             (".zip", "zip"))
_INSTALLERS = (".dmg", ".pkg", ".deb", ".rpm", ".msi", ".appimage")
# Used with fullmatch, so a trailing newline never passes. An npx package pins a concrete semver, never a dist-tag.
_SAFE_NAME = re.compile(r"[0-9A-Za-z][0-9A-Za-z._+-]{0,63}")
_SHA256 = re.compile(r"[0-9A-Fa-f]{64}")
_NPM_PACKAGE = re.compile(r"(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*@"
                          r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?")
_NODE_MIN = re.compile(r"^\s*>=\s*v?(\d+(?:\.\d+){0,2})\s*$")


class AgentError(Exception):
    """An agent cannot be planned, installed or uninstalled; the message says why."""


class InstallCancelled(AgentError):
    """The user cancelled the install."""


def curated(provider_id):
    """The curated entry whose provider id is ``provider_id``, or None."""
    return next((entry for entry in CURATED if entry["provider"] == provider_id), None)


def _by_id(agent_id):
    entry = next((entry for entry in CURATED if entry["id"] == agent_id), None)
    if entry is None:
        raise KeyError(agent_id)
    return entry


# Platform


def _is_musl():
    if platform.libc_ver()[0] == "glibc":
        return False
    return any(name.startswith("ld-musl-") for folder in ("/lib", "/usr/lib") if os.path.isdir(folder)
               for name in os.listdir(folder))


def platform_key(system=None, machine=None, musl=None):
    """The registry's binary target for this machine (``linux-x86_64``, ``darwin-aarch64``, ``windows-x86_64``,
    ``linux-x86_64-musl``...), or None when the registry has no such target."""
    system = sys.platform if system is None else system
    machine = (platform.machine() if machine is None else machine).lower()
    if system.startswith("linux"):
        os_name = "linux"
    else:
        os_name = {"darwin": "darwin", "win32": "windows"}.get(system)
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}.get(machine)
    if os_name is None or arch is None:
        return None
    key = "%s-%s" % (os_name, arch)
    if os_name == "linux" and (_is_musl() if musl is None else musl):
        key += "-musl"
    return key


# Network: HTTPS only


def _check_url(url, allow_loopback_http):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return
    if allow_loopback_http and parts.scheme == "http" and parts.hostname == "127.0.0.1":
        return
    raise AgentError("Refusing %s: only https:// URLs are allowed." % url)


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_loopback_http):
        super().__init__()
        self._allow = allow_loopback_http

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self._allow)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url, allow_loopback_http, timeout, method="GET"):
    """A response for ``url``; every URL, also each redirect, must be https (or loopback http in tests)."""
    _check_url(url, allow_loopback_http)
    opener = urllib.request.build_opener(_CheckedRedirects(allow_loopback_http))
    request = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
    try:
        return opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        exc.close()  # an error response is also an open file
        raise


def _read_capped(url, allow_loopback_http, timeout, max_bytes):
    with _open(url, allow_loopback_http, timeout) as response:
        data = response.read(max_bytes + 1)
    return data if len(data) <= max_bytes else None


def fetch_registry(url=REGISTRY_URL, allow_loopback_http=False, timeout=TIMEOUT, max_bytes=REGISTRY_MAX):
    """The ACP registry as a dict. ``allow_loopback_http`` lets tests use http://127.0.0.1."""
    try:
        data = _read_capped(url, allow_loopback_http, timeout, max_bytes)
    except AgentError:
        raise
    except (OSError, urllib.error.URLError, ValueError, http.client.HTTPException) as exc:
        raise AgentError("Cannot read the ACP registry %s: %s" % (url, exc)) from None
    if data is None:
        raise AgentError("The ACP registry is larger than %d bytes; refusing it." % max_bytes)
    try:
        registry = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise AgentError("The ACP registry is not valid JSON: %s" % exc) from None
    if not isinstance(registry, dict) or not isinstance(registry.get("agents"), list):
        raise AgentError("The ACP registry is not valid: it has no agent list.")
    return registry


# Plans


def node_version(node):
    """``node --version`` (the user's own Node.js), or None if it does not answer."""
    try:
        # Audited: node is the path shutil.which found, the other argument is fixed, no shell (added nosec B603)
        done = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10,  # nosec B603
                              check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and re.match(r"^v\d+", out) else None


def _version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", text.split("-")[0])[:3])


def is_newer(version, than):
    """``version`` is higher than ``than``, by their first three numbers: a pre-release equals its release."""
    return _version_tuple(version) > _version_tuple(than)


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _relative_parts(path):
    """``path``'s parts when it is relative and stays inside its folder, else None. Refused on every platform: ``..``,
    any ``:`` (a Windows drive or stream, also in a later part: ``ntpath.join("C:\\t", "x", "D:e")`` is ``D:e``) and a
    part ending in a dot or a space, which Windows drops (``".. "`` is ``..``)."""
    path = path.replace("\\", "/")
    if not path or path.startswith("/"):
        return None
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if not parts or any(":" in p or p.endswith((".", " ")) for p in parts):
        return None
    return parts


def _archive_type(url):
    path = urllib.parse.urlsplit(url).path.lower()
    for suffix, kind in _ARCHIVES:
        if path.endswith(suffix):
            return kind
    if path.endswith(_INSTALLERS):
        return None
    return "raw"


def plan(registry, agent_id, key, which=shutil.which, node_version=node_version):
    """What installing curated agent ``agent_id`` on platform ``key`` means, from ``registry``. No network.

    Always {"id", "provider", "name", "title", "version", "kind", "ready", "problem"}; ``kind`` "binary" adds
    {"url", "sha256", "size", "archive", "cmd", "args", "platform"}, "npx" adds {"package", "args", "npx", "node",
    "node_min", "size"}; None means it cannot be installed here and ``problem`` says why. KeyError if not curated."""
    entry = _by_id(agent_id)
    base = {"id": agent_id, "provider": entry["provider"], "name": entry["name"], "title": entry["name"],
            "version": None, "kind": None, "ready": False, "problem": None}
    agent = next((a for a in registry.get("agents", ()) if isinstance(a, dict) and a.get("id") == agent_id), None)
    if agent is None:
        return dict(base, problem="The ACP registry does not list %s." % entry["name"])

    def invalid(detail):
        return dict(base, problem="The ACP registry entry for %s is not valid: %s." % (entry["name"], detail))

    version = agent.get("version")
    if not isinstance(version, str) or not _SAFE_NAME.fullmatch(version) or ".." in version:
        return invalid("version %r" % (version,))
    base.update(version=version, title=agent.get("name") if isinstance(agent.get("name"), str) else entry["name"])
    distribution = agent.get("distribution") if isinstance(agent.get("distribution"), dict) else {}
    binaries = distribution.get("binary") if isinstance(distribution.get("binary"), dict) else {}
    target = binaries.get(key) if key else None
    if key is None:
        problem = "The ACP registry has no %s build for this platform." % entry["name"]
    else:
        problem = "The ACP registry has no %s build for %s." % (entry["name"], key)
    if isinstance(target, dict):
        url, sha256, cmd = target.get("archive"), target.get("sha256"), target.get("cmd")
        args = target.get("args", [])
        if sha256 is None:
            problem = ("The ACP registry gives no sha256 for the %s build for %s, so it cannot be verified."
                       % (entry["name"], key))
        elif not isinstance(url, str) or not url.lower().startswith("https://"):
            return invalid("archive %r" % (url,))
        elif not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
            return invalid("sha256 %r" % (sha256,))
        elif not isinstance(cmd, str) or _relative_parts(cmd) is None:
            return invalid("cmd %r" % (cmd,))
        elif not _strings(args):
            return invalid("args %r" % (args,))
        elif _archive_type(url) is None:
            problem = "The %s build for %s is an installer, which MaxFCAgent cannot unpack." % (entry["name"], key)
        else:
            return dict(base, kind="binary", ready=True, url=url, sha256=sha256.lower(), size=None,
                        archive=_archive_type(url), cmd=cmd, args=list(args), platform=key)
    npx = distribution.get("npx")
    if isinstance(npx, dict):
        package, args = npx.get("package"), npx.get("args", [])
        if not isinstance(package, str) or not _NPM_PACKAGE.fullmatch(package):
            return invalid("npx package %r" % (package,))
        if not _strings(args):
            return invalid("npx args %r" % (args,))
        npx_path, node = which("npx"), which("node")
        version_text = node_version(node) if npx_path and node else None
        result = dict(base, kind="npx", package=package, args=list(args), npx=npx_path, node=version_text,
                      node_min=None, size=None)
        return _npx_ready(result)
    return dict(base, problem=problem)


def _npx_ready(result):
    if not result["npx"] or not result["node"]:
        return dict(result, ready=False, problem="Node.js is not installed: npx and node must be on PATH.")
    minimum = result["node_min"]
    if minimum and _version_tuple(result["node"]) < _version_tuple(minimum):
        return dict(result, ready=False, problem="Node.js %s is too old: %s needs Node.js %s or newer."
                    % (result["node"], result["name"], minimum))
    return dict(result, ready=True, problem=None)


def probe(plan, allow_loopback_http=False, npm_url=NPM_REGISTRY_URL, timeout=TIMEOUT):
    """``plan`` with what the network adds: a binary's download size (a HEAD request, None if it fails) or an npx
    package's minimum Node.js version (npm's ``engines.node`` when it is ``>=N``) and its own unpacked size (npm's
    ``dist.unpackedSize``, without its dependencies). Downloads nothing."""
    plan = dict(plan)
    try:
        if plan["kind"] == "binary":
            with _open(plan["url"], allow_loopback_http, timeout, method="HEAD") as response:
                length = response.headers.get("Content-Length")
            plan["size"] = int(length) if length and length.isdigit() else None
        elif plan["kind"] == "npx":
            name, _, version = plan["package"].rpartition("@")
            data = _read_capped("%s/%s/%s" % (npm_url, name, version), allow_loopback_http, timeout, REGISTRY_MAX)
            meta = json.loads(data.decode("utf-8")) if data else {}
            dist = meta.get("dist") if isinstance(meta.get("dist"), dict) else {}
            size = dist.get("unpackedSize")
            plan["size"] = size if type(size) is int and size >= 0 else None
            engines = meta.get("engines")
            wanted = engines.get("node") if isinstance(engines, dict) else None
            match = _NODE_MIN.match(wanted) if isinstance(wanted, str) else None
            plan = _npx_ready(dict(plan, node_min=match.group(1) if match else None))
    except (AgentError, OSError, urllib.error.URLError, ValueError, AttributeError, http.client.HTTPException):
        pass
    return plan


# Install


def install_dir(root, plan):
    """Where ``plan`` installs: ``<root>/agents/<id>/<version>``."""
    return os.path.join(root, "agents", plan["id"], plan["version"])


def install(plan, root, progress=None, cancelled=None, allow_loopback_http=False, max_bytes=DOWNLOAD_MAX,
            timeout=TIMEOUT):
    """Install ``plan`` under ``root`` and return its manifest (with "dir"). An installed version is reused.
    ``progress(done, total)`` follows the download (total None when unknown); ``cancelled()`` is checked after each
    piece received and between archive entries. Raises AgentError (InstallCancelled when cancelled); then nothing is
    left. Staging folders left by an earlier crash (unchanged for STALE_PARTIAL_SECONDS) are removed first; a
    version folder without a valid manifest (a damaged install) is replaced, a valid one is never touched."""
    if not plan.get("ready"):
        raise AgentError(plan.get("problem") or "%s cannot be installed here." % plan["name"])
    cancelled = cancelled or (lambda: False)
    agents_dir = os.path.join(root, "agents")
    _remove_leftovers(agents_dir, time.time() - STALE_PARTIAL_SECONDS)
    final = install_dir(root, plan)
    existing = _read_manifest(final, plan["id"], plan["version"])
    if existing is not None:
        return existing
    if plan["kind"] == "binary":
        cmd_parts = _relative_parts(plan["cmd"]) if isinstance(plan.get("cmd"), str) else None
        if cmd_parts is None:
            raise AgentError("The %s plan's cmd %r is not valid; nothing was installed."
                             % (plan["name"], plan.get("cmd")))
        _check_url(plan["url"], allow_loopback_http)
    try:
        os.makedirs(agents_dir, exist_ok=True)
        staging = tempfile.mkdtemp(prefix=".partial-", dir=agents_dir)
    except OSError as exc:
        raise AgentError("Cannot create %s: %s; nothing was installed." % (agents_dir, exc)) from None
    try:
        tree = os.path.join(staging, "tree")
        os.mkdir(tree)
        if plan["kind"] == "binary":
            manifest = {"id": plan["id"], "version": plan["version"], "kind": "binary",
                        "sha256": plan["sha256"].lower(),
                        "url": plan["url"], "cmd": "/".join(cmd_parts), "args": plan["args"]}
            download = os.path.join(staging, "download")
            digest = _download(plan, download, progress, cancelled, allow_loopback_http, max_bytes, timeout)
            if digest != plan["sha256"].lower():
                raise AgentError("The %s download does not match its sha256 (expected %s, got %s); nothing was "
                                 "installed." % (plan["name"], plan["sha256"].lower(), digest))
            _extract(plan, download, tree, cancelled)
            _make_executable(plan, tree, manifest["cmd"])
        else:
            manifest = {"id": plan["id"], "version": plan["version"], "kind": "npx", "package": plan["package"],
                        "args": plan["args"]}
        with open(os.path.join(tree, MANIFEST), "x", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        parent = os.path.dirname(final)
        os.makedirs(parent, exist_ok=True)
        if os.path.lexists(final) and _read_manifest(final, plan["id"], plan["version"]) is None:
            os.rename(final, os.path.join(staging, "damaged"))  # removed with the staging folder below
        if cancelled():
            _remove_empty(parent)
            raise InstallCancelled("Install cancelled; nothing was installed.")
        try:
            os.rename(tree, final)
        except OSError:
            existing = _read_manifest(final, plan["id"], plan["version"])
            if existing is not None:  # another install of this version finished first
                return existing
            _remove_empty(parent)
            raise
    except OSError as exc:
        raise AgentError("Cannot install %s into %s: %s; nothing was installed." % (plan["name"], final, exc)) \
            from None
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return dict(manifest, dir=final)


def _remove_leftovers(agents_dir, before):
    """Remove the ``.partial-*`` staging folders in ``agents_dir`` whose newest change, of the folder or of a direct
    entry, is before ``before`` (a crash's). The entries count because streaming into the download file does not
    change the folder's own mtime."""
    try:
        names = os.listdir(agents_dir)
    except OSError:
        return
    for name in names:
        path = os.path.join(agents_dir, name)
        try:
            info = os.lstat(path)
            if not (name.startswith(".partial-") and stat.S_ISDIR(info.st_mode)):
                continue
            newest = max([info.st_mtime] + [os.lstat(os.path.join(path, entry)).st_mtime
                                             for entry in os.listdir(path)])
        except OSError:
            continue  # changing under us: in use
        if newest < before:
            shutil.rmtree(path, ignore_errors=True)


def _remove_empty(folder):
    try:
        os.rmdir(folder)
    except OSError:
        pass


def _download(plan, path, progress, cancelled, allow_loopback_http, max_bytes, timeout):
    """Stream ``plan["url"]`` to ``path``; the hex sha256 of what arrived."""
    too_big = "The %s download is larger than %d bytes; nothing was installed." % (plan["name"], max_bytes)
    digest, done, started = hashlib.sha256(), 0, time.monotonic()
    try:
        with _open(plan["url"], allow_loopback_http, timeout) as response, open(path, "xb") as out:
            length = response.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else None
            if total is not None and total > max_bytes:
                raise AgentError(too_big)
            while True:
                if cancelled():
                    raise InstallCancelled("Install cancelled; nothing was installed.")
                chunk = response.read1(CHUNK)  # returns what has arrived, so cancel is seen on a slow link
                if not chunk:
                    if total is not None and done < total:
                        raise AgentError("The %s download was incomplete (%d of %d bytes); nothing was installed. "
                                         "Try again." % (plan["name"], done, total))
                    break
                done += len(chunk)
                if done > max_bytes:
                    raise AgentError(too_big)
                allowed = DOWNLOAD_MIN_SECONDS + max(total or 0, done) // DOWNLOAD_MIN_RATE
                if time.monotonic() - started > allowed:
                    raise AgentError("The %s download is too slow: it did not finish in %d seconds; nothing was "
                                     "installed." % (plan["name"], allowed))
                digest.update(chunk)
                out.write(chunk)
                if progress is not None:
                    progress(done, total)
    except AgentError:
        raise
    except (OSError, urllib.error.URLError, ValueError) as exc:
        raise AgentError("Cannot download %s: %s; nothing was installed." % (plan["url"], exc)) from None
    return digest.hexdigest()


def _refuse(plan, name, why):
    return AgentError("Refusing the %s archive entry %r: %s; nothing was installed." % (plan["name"], name, why))


class _Unpacker:
    """Writes archive entries under ``tree``. Links are made last, after every file and folder, so no write goes
    through one; then every link must resolve inside ``tree``."""

    def __init__(self, plan, tree, cancelled):
        self.plan, self.tree, self.cancelled = plan, tree, cancelled
        self.real_tree = os.path.realpath(tree)
        self.written, self.links, self.seen = 0, [], set()

    def target(self, name):
        parts = _relative_parts(name)
        if parts is None:
            if all(part in ("", ".") for part in name.replace("\\", "/").split("/")) and not name.startswith("/"):
                return None  # the archive's own root folder ("./")
            raise _refuse(self.plan, name, "it leaves the install directory")
        key = "/".join(parts)
        return key, os.path.join(self.tree, *parts)

    def check(self):
        if self.cancelled():
            raise InstallCancelled("Install cancelled; nothing was installed.")

    def folder(self, name):
        found = self.target(name)
        if found:
            if not self.inside(found[1]):
                raise _refuse(self.plan, name, "it leaves the install directory")
            os.makedirs(found[1], exist_ok=True)

    def file(self, name, source, executable):
        found = self.target(name)
        if found is None:
            raise _refuse(self.plan, name, "it leaves the install directory")
        key, path = found
        if key in self.seen:
            raise _refuse(self.plan, name, "it appears twice")
        self.seen.add(key)
        if not self.inside(path):  # its final path, checked before anything is created
            raise _refuse(self.plan, name, "it leaves the install directory")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "xb") as out:
            while True:
                self.check()
                chunk = source.read(CHUNK)
                if not chunk:
                    break
                self.count(len(chunk))
                out.write(chunk)
        os.chmod(path, 0o755 if executable else 0o644)

    def count(self, size):
        self.written += size
        if self.written > EXTRACT_MAX:
            raise AgentError("The %s archive unpacks to more than %d bytes; nothing was installed."
                             % (self.plan["name"], EXTRACT_MAX))

    def link(self, name, target, hard=False):
        found = self.target(name)
        if found is None:
            raise _refuse(self.plan, name, "it leaves the install directory")
        if found[0] in self.seen:
            raise _refuse(self.plan, name, "it appears twice")
        self.seen.add(found[0])
        self.links.append((name, found[1], target, hard))

    def inside(self, path):
        real = os.path.realpath(path)
        return real == self.real_tree or real.startswith(self.real_tree + os.sep)

    def finish(self):
        """Make the links. Hard links first, as copies of files already unpacked, while no symlink exists yet, so no
        copy is written through one; then symlinks, each only when it resolves inside, and after each one every
        symlink made so far is checked again: a later symlink can turn an earlier one into an escape."""
        for name, path, target, hard in self.links:
            if not hard:
                continue
            self.check()
            parts = _relative_parts(target)
            source = os.path.join(self.tree, *parts) if parts else None
            if source is None or not self.inside(source):
                raise _refuse(self.plan, name, "it links outside the install directory")
            if not os.path.isfile(source) or os.path.islink(source):
                raise _refuse(self.plan, name, "it links to a file the archive does not have")
            if os.path.lexists(path):
                raise _refuse(self.plan, name, "it clashes with another entry")
            if not self.inside(path):
                raise _refuse(self.plan, name, "it leaves the install directory")
            self.count(os.path.getsize(source))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(source, path)
            os.chmod(path, stat.S_IMODE(os.stat(source).st_mode))
        made = []
        for name, path, target, hard in self.links:
            if hard:
                continue
            self.check()
            if os.path.isabs(target) or target.startswith("\\") or re.match(r"^[A-Za-z]:", target) \
                    or not self.inside(os.path.join(os.path.dirname(path), target)):
                raise _refuse(self.plan, name, "it links outside the install directory")
            if os.path.lexists(path):
                raise _refuse(self.plan, name, "it clashes with another entry")
            if not self.inside(os.path.dirname(path)):
                raise _refuse(self.plan, name, "it links outside the install directory")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.symlink(target, path)
            made.append((name, path))
            for made_name, made_path in made:
                if not self.inside(made_path):
                    raise _refuse(self.plan, made_name, "it links outside the install directory")


def _extract(plan, download, tree, cancelled):
    unpacker = _Unpacker(plan, tree, cancelled)
    kind = plan["archive"]
    try:
        if kind == "raw":
            with open(download, "rb") as source:
                unpacker.file(plan["cmd"], source, True)
        elif kind == "zip":
            with zipfile.ZipFile(download) as archive:
                for info in archive.infolist():
                    unpacker.check()
                    mode = info.external_attr >> 16
                    if info.is_dir():
                        unpacker.folder(info.filename)
                    elif stat.S_ISLNK(mode):
                        with archive.open(info) as source:
                            target = source.read(LINK_MAX + 1)
                        if len(target) > LINK_MAX:
                            raise _refuse(plan, info.filename, "its link target is longer than %d bytes" % LINK_MAX)
                        unpacker.link(info.filename, target.decode("utf-8"))
                    elif stat.S_IFMT(mode) in (0, stat.S_IFREG):
                        with archive.open(info) as source:
                            unpacker.file(info.filename, source, bool(mode & 0o111))
                    else:
                        raise _refuse(plan, info.filename, "it is a device or special file")
        else:
            with tarfile.open(download, "r:gz" if kind == "tar.gz" else "r:bz2") as archive:
                for member in archive:
                    unpacker.check()
                    if member.isdir():
                        unpacker.folder(member.name)
                    elif member.isreg():
                        unpacker.file(member.name, archive.extractfile(member), bool(member.mode & 0o111))
                    elif member.issym():
                        unpacker.link(member.name, member.linkname)
                    elif member.islnk():
                        unpacker.link(member.name, member.linkname, hard=True)
                    else:
                        raise _refuse(plan, member.name, "it is a device or special file")
        unpacker.finish()
    except AgentError:
        raise
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError, UnicodeDecodeError) as exc:
        raise AgentError("Cannot unpack the %s archive: %s; nothing was installed." % (plan["name"], exc)) from None


def _make_executable(plan, tree, cmd):
    path = os.path.join(tree, *cmd.split("/"))
    real_tree = os.path.realpath(tree)
    real = os.path.realpath(path)
    if not real.startswith(real_tree + os.sep) or not os.path.isfile(real):
        raise AgentError("The %s archive has no file %s; nothing was installed." % (plan["name"], plan["cmd"]))
    mode = os.stat(real).st_mode
    os.chmod(real, stat.S_IMODE(mode) | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# Discovery


def _read_manifest(folder, agent_id, version):
    """The valid manifest in ``folder`` (with "dir"), or None."""
    try:
        with open(os.path.join(folder, MANIFEST), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or manifest.get("id") != agent_id or manifest.get("version") != version \
            or not _strings(manifest.get("args")):
        return None
    if manifest.get("kind") == "binary":
        parts = _relative_parts(manifest.get("cmd") or "") if isinstance(manifest.get("cmd"), str) else None
        if parts is None:
            return None
        cmd = os.path.join(folder, *parts)
        real_folder = os.path.realpath(folder)
        if not os.path.realpath(cmd).startswith(real_folder + os.sep) or not os.path.isfile(cmd) \
                or not os.access(cmd, os.X_OK):
            return None
    elif manifest.get("kind") == "npx":
        if not isinstance(manifest.get("package"), str) or not _NPM_PACKAGE.fullmatch(manifest["package"]):
            return None
    else:
        return None
    return dict(manifest, dir=folder)


def installed(root):
    """{agent id: manifest with "dir"} for the curated agents installed under ``root``; the highest version of
    each. Folders without a valid manifest (a staging folder, a damaged install) are ignored."""
    found = {}
    for entry in CURATED:
        folder = os.path.join(root, "agents", entry["id"])
        try:
            versions = os.listdir(folder)
        except OSError:
            continue
        for version in sorted((v for v in versions if _SAFE_NAME.fullmatch(v)), key=_version_tuple, reverse=True):
            manifest = _read_manifest(os.path.join(folder, version), entry["id"], version)
            if manifest is not None:
                found[entry["id"]] = manifest
                break
    return found


# Removal


def _discard(folder, agents_dir):
    """Remove ``folder``: moved in one rename into a new ``.partial-*`` folder of ``agents_dir``, so it is gone at once
    and ``_remove_leftovers`` sweeps what a crash leaves, then deleted. OSError when it cannot be moved (it is then
    untouched) or deleted whole."""
    staging = tempfile.mkdtemp(prefix=".partial-", dir=agents_dir)
    try:
        os.rename(folder, os.path.join(staging, "removed"))
    except OSError:
        _remove_empty(staging)
        raise
    shutil.rmtree(staging)


def uninstall(root, agent_id):
    """Remove every version of curated agent ``agent_id`` installed under ``root``; none is no error. Raises AgentError
    when it is not curated, when its folder or the agents folder is a symbolic link (nothing is deleted through one),
    or when it cannot be removed."""
    if agent_id not in [entry["id"] for entry in CURATED]:
        raise AgentError("MaxFCAgent does not install %r; nothing was removed." % (agent_id,))
    agents_dir = os.path.join(root, "agents")
    folder = os.path.join(agents_dir, agent_id)
    for path in (agents_dir, folder):
        if os.path.islink(path):
            raise AgentError("Refusing to remove %s: %s is a symbolic link; nothing was removed." % (folder, path))
    if not os.path.lexists(folder):
        return
    try:
        _discard(folder, agents_dir)
    except OSError as exc:
        if os.path.lexists(folder):
            raise AgentError("Cannot remove %s: %s; nothing was removed." % (folder, exc)) from None
        raise AgentError("%s was removed, but some of its files could not be deleted: %s" % (folder, exc)) from None


def remove_older(root, agent_id, version):
    """After an update to ``version``: remove the older versions of ``agent_id`` installed under ``root``. Links and
    folders without a valid manifest stay, and so does a version that cannot be removed."""
    agents_dir = os.path.join(root, "agents")
    folder = os.path.join(agents_dir, agent_id)
    if os.path.islink(agents_dir) or os.path.islink(folder):
        return
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        path = os.path.join(folder, name)
        if is_newer(version, name) and not os.path.islink(path) and _read_manifest(path, agent_id, name) is not None:
            try:
                _discard(path, agents_dir)
            except OSError:
                pass  # in use, for example: the higher version is the one used


def launch_argv(manifest, which=shutil.which):
    """The installed agent's argv: the absolute cmd and its args, or npx with the pinned package (None without
    npx on PATH)."""
    if manifest["kind"] == "binary":
        return [os.path.join(manifest["dir"], *manifest["cmd"].split("/")), *manifest["args"]]
    npx = which("npx")
    if npx is None:
        return None
    return [os.path.abspath(npx), "-y", manifest["package"], *manifest["args"]]
