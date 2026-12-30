# SPDX-License-Identifier: LGPL-3.0-only
"""S5, S6 agent install (freecad/maxfcagent/chat/agents.py, the Qt-free parts of chat/install_dialog.py): platform
selection, install plans, HTTPS-only fetches, sha256-verified safe extraction, cancel and discovery. Downloads come
from a local HTTP server on 127.0.0.1; the registry is a real four-agent snapshot (fixtures/acp_registry)."""

import copy
import hashlib
import http.server
import importlib
import io
import json
import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import threading
import time
import types
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: host_os, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from host_os import WINDOWS, native  # noqa: E402
from freecad.maxfcagent.chat import agents  # noqa: E402
from freecad.maxfcagent.chat.agents import AgentError, InstallCancelled  # noqa: E402

with open(os.path.join(HERE, "fixtures", "acp_registry", "registry.json"), encoding="utf-8") as _f:
    REGISTRY = json.load(_f)

NODE = {"npx": "/usr/bin/npx", "node": "/usr/bin/node"}


def which(found):
    return lambda name: found.get(name)


class Server:
    """A local HTTP server: ``routes`` maps a path to bytes or to (status, headers, body); every request's
    (method, path) is recorded."""

    def __init__(self, test):
        self.routes, self.requests = {}, []
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _reply(self, body_too):
                server.requests.append((self.command, self.path))
                route = server.routes.get(self.path)
                if callable(route):
                    route(self)  # the route writes its own response
                    return
                if route is None:
                    route = (404, {}, b"")
                elif isinstance(route, bytes):
                    route = (200, {}, route)
                status, headers, body = route
                self.send_response(status)
                headers = dict(headers)
                headers.setdefault("Content-Length", str(len(body)))
                for key, value in headers.items():
                    if value is not None:
                        self.send_header(key, value)
                self.end_headers()
                if body_too:
                    try:
                        self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError):
                        pass

            def do_GET(self):
                self._reply(True)

            def do_HEAD(self):
                self._reply(False)

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        thread = threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        test.addCleanup(thread.join, 5)
        test.addCleanup(self.httpd.server_close)
        test.addCleanup(self.httpd.shutdown)

    def url(self, path):
        return "http://127.0.0.1:%d%s" % (self.httpd.server_address[1], path)


def tar_bytes(entries, mode="w:gz"):
    """A tar archive of ``entries``: (name, "file", data, perm) | (name, "dir") | (name, "symlink", target) |
    (name, "hardlink", target) | (name, "fifo")."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=mode) as tar:
        for entry in entries:
            name, kind = entry[0], entry[1]
            info = tarfile.TarInfo(name)
            if kind == "file":
                data = entry[2]
                info.size, info.mode = len(data), entry[3] if len(entry) > 3 else 0o644
                tar.addfile(info, io.BytesIO(data))
                continue
            info.type = {"dir": tarfile.DIRTYPE, "symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE,
                         "fifo": tarfile.FIFOTYPE, "chr": tarfile.CHRTYPE}[kind]
            info.mode = 0o755 if kind == "dir" else 0o644
            if kind in ("symlink", "hardlink"):
                info.linkname = entry[2]
            tar.addfile(info)
    return buf.getvalue()


def zip_bytes(entries):
    """A zip archive: (name, "file", data, perm) | (name, "symlink", target)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for entry in entries:
            info = zipfile.ZipInfo(entry[0])
            if entry[1] == "symlink":
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, entry[2])
            else:
                info.external_attr = (stat.S_IFREG | (entry[3] if len(entry) > 3 else 0o644)) << 16
                archive.writestr(info, entry[2])
    return buf.getvalue()


AGENT_BINARY = b"#!/bin/sh\necho agent\n"


def truncated_chunked(handler):
    """A chunked body cut off inside its first chunk: http.client raises IncompleteRead."""
    handler.send_response(200)
    handler.send_header("Transfer-Encoding", "chunked")
    handler.end_headers()
    handler.wfile.write(b"100\r\n{\"agents\"")
    handler.wfile.flush()
    handler.close_connection = True


def bad_status_line(handler):
    """A reply that is not HTTP: http.client raises BadStatusLine."""
    handler.wfile.write(b"garbage\r\n\r\n")
    handler.wfile.flush()
    handler.close_connection = True


def binary_plan(url, data, cmd="./claude-agent-acp", args=(), archive="tar.gz", agent_id="claude-acp",
                version="0.118.0"):
    entry = next(e for e in agents.CURATED if e["id"] == agent_id)
    return {"id": agent_id, "provider": entry["provider"], "name": entry["name"], "title": "Claude Agent",
            "version": version, "kind": "binary", "ready": True, "problem": None, "url": url,
            "sha256": hashlib.sha256(data).hexdigest(), "size": None, "archive": archive, "cmd": cmd,
            "args": list(args), "platform": "linux-x86_64"}


class PlatformKeyTests(unittest.TestCase):
    def test_platform_and_machine_map_to_the_registry_targets(self):
        cases = [("linux", "x86_64", False, "linux-x86_64"), ("linux", "AMD64", False, "linux-x86_64"),
                 ("linux", "aarch64", False, "linux-aarch64"), ("linux", "arm64", False, "linux-aarch64"),
                 ("linux", "x86_64", True, "linux-x86_64-musl"), ("linux", "aarch64", True, "linux-aarch64-musl"),
                 ("darwin", "arm64", False, "darwin-aarch64"), ("darwin", "x86_64", False, "darwin-x86_64"),
                 ("win32", "AMD64", False, "windows-x86_64"), ("win32", "ARM64", False, "windows-aarch64"),
                 ("darwin", "x86_64", True, "darwin-x86_64")]
        for system, machine, musl, key in cases:
            with self.subTest(system=system, machine=machine, musl=musl):
                self.assertEqual(agents.platform_key(system, machine, musl), key)

    def test_unknown_platforms_have_no_target(self):
        for system, machine in (("freebsd14", "x86_64"), ("linux", "riscv64"), ("linux", "i686")):
            with self.subTest(system=system, machine=machine):
                self.assertIsNone(agents.platform_key(system, machine, False))

    @unittest.skipUnless(sys.platform.startswith(("linux", "darwin", "win32"))
                         and platform.machine().lower() in ("x86_64", "amd64", "x64", "arm64", "aarch64"),
                         "the ACP registry has no target for this machine")
    def test_this_machine_has_a_key(self):
        self.assertTrue(agents.platform_key())


class PlanTests(unittest.TestCase):
    def plan(self, agent_id, key="linux-x86_64", found=None, node="v24.21.0", registry=REGISTRY):
        return agents.plan(registry, agent_id, key, which=which(NODE if found is None else found),
                           node_version=lambda path: node)

    def test_claude_on_linux_is_its_verified_binary(self):
        claude = REGISTRY["agents"][[a["id"] for a in REGISTRY["agents"]].index("claude-acp")]
        target = claude["distribution"]["binary"]["linux-x86_64"]
        self.assertEqual(self.plan("claude-acp"), {
            "id": "claude-acp", "provider": "claude", "name": "Claude", "title": "Claude Agent",
            "version": "0.118.0", "kind": "binary", "ready": True, "problem": None,
            "url": target["archive"], "sha256": target["sha256"], "size": None, "archive": "tar.gz",
            "cmd": "./claude-agent-acp", "args": [], "platform": "linux-x86_64"})

    def test_musl_hosts_take_the_musl_build(self):
        plan = self.plan("claude-acp", "linux-x86_64-musl")
        self.assertTrue(plan["url"].endswith("/claude-agent-acp-linux-x64-musl.tar.gz"), plan["url"])

    def test_antigravity_binary_with_its_args_and_the_windows_raw_executable(self):
        linux = self.plan("antigravity-acp")
        self.assertEqual((linux["kind"], linux["archive"], linux["cmd"], linux["args"], linux["version"]),
                         ("binary", "tar.gz", "./antigravity", ["acp", "--process-per-session"], "1.5.29"))
        windows = self.plan("antigravity-acp", "windows-x86_64")
        self.assertEqual((windows["archive"], windows["cmd"]), ("raw", "./cli_windows_x64.exe"))

    def test_mac_claude_is_a_zip(self):
        self.assertEqual(self.plan("claude-acp", "darwin-aarch64")["archive"], "zip")

    def test_npx_only_agents_run_with_npx_and_report_node(self):
        self.assertEqual(self.plan("gemini"), {
            "id": "gemini", "provider": "gemini", "name": "Gemini", "title": "Gemini CLI", "version": "0.73.0",
            "kind": "npx", "ready": True, "problem": None, "package": "@google/gemini-cli@0.73.0",
            "args": ["--acp"], "npx": "/usr/bin/npx", "node": "v24.21.0", "node_min": None, "size": None})
        codex = self.plan("codex-acp")
        self.assertEqual((codex["kind"], codex["package"], codex["args"], codex["ready"]),
                         ("npx", "@agentclientprotocol/codex-acp@2.16.0", [], True))

    def test_npx_without_node_is_not_ready_and_says_why(self):
        for label, found, node in (("nothing", {}, None), ("npx without node", {"npx": "/usr/bin/npx"}, None),
                                   ("node does not answer", NODE, None)):
            with self.subTest(label):
                plan = self.plan("gemini", found=found, node=node)
                self.assertEqual((plan["kind"], plan["ready"]), ("npx", False))
                self.assertEqual(plan["problem"], "Node.js is not installed: npx and node must be on PATH.")

    def test_a_platform_without_a_build_falls_back_to_npx_or_is_unavailable(self):
        claude = self.plan("claude-acp", "windows-x86_64")
        self.assertEqual((claude["kind"], claude["package"]), ("npx", "@agentclientprotocol/claude-agent-acp@0.118.0"))
        antigravity = self.plan("antigravity-acp", "linux-x86_64-musl")
        self.assertEqual((antigravity["kind"], antigravity["ready"], antigravity["problem"]),
                         (None, False, "The ACP registry has no Antigravity build for linux-x86_64-musl."))
        unknown = self.plan("antigravity-acp", None)
        self.assertEqual(unknown["problem"], "The ACP registry has no Antigravity build for this platform.")

    def test_a_binary_without_sha256_is_never_offered(self):
        registry = copy.deepcopy(REGISTRY)
        for agent in registry["agents"]:
            for target in agent["distribution"].get("binary", {}).values():
                target.pop("sha256")
        self.assertEqual(self.plan("claude-acp", registry=registry)["kind"], "npx")
        antigravity = self.plan("antigravity-acp", registry=registry)
        self.assertEqual((antigravity["kind"], antigravity["problem"]),
                         (None, "The ACP registry gives no sha256 for the Antigravity build for linux-x86_64, "
                                "so it cannot be verified."))

    def test_unsafe_registry_values_are_refused(self):
        sha256 = "a" * 64
        cases = {"version": ("version", "../../x"), "cmd": ("cmd", "/bin/sh"), "parent cmd": ("cmd", "../sh"),
                 "args": ("args", "acp"), "sha256": ("sha256", "abc"), "drive cmd": ("cmd", "a/D:x"),
                 "version newline": ("version", "1.0.0\n"), "sha256 newline": ("sha256", sha256 + "\n")}
        for label, (field, value) in cases.items():
            with self.subTest(label):
                registry = copy.deepcopy(REGISTRY)
                agent = next(a for a in registry["agents"] if a["id"] == "antigravity-acp")
                if field == "version":
                    agent["version"] = value
                else:
                    agent["distribution"]["binary"]["linux-x86_64"][field] = value
                plan = self.plan("antigravity-acp", registry=registry)
                self.assertEqual((plan["kind"], plan["ready"]), (None, False))
                self.assertIn("The ACP registry entry for Antigravity is not valid", plan["problem"])

    def test_an_npx_package_must_pin_a_concrete_version(self):
        for package in ("@google/gemini-cli@latest", "@google/gemini-cli@next", "@google/gemini-cli@^0.73.0",
                        "@google/gemini-cli@0.73.0\n", "@google/gemini-cli"):
            with self.subTest(package=package):
                registry = copy.deepcopy(REGISTRY)
                agent = next(a for a in registry["agents"] if a["id"] == "gemini")
                agent["distribution"]["npx"]["package"] = package
                plan = self.plan("gemini", registry=registry)
                self.assertEqual((plan["kind"], plan["ready"]), (None, False))
                self.assertEqual(plan["problem"], "The ACP registry entry for Gemini is not valid: npx package %r."
                                 % package)
        prerelease = copy.deepcopy(REGISTRY)
        agent = next(a for a in prerelease["agents"] if a["id"] == "gemini")
        agent["distribution"]["npx"]["package"] = "@google/gemini-cli@0.74.0-preview.1+b2"
        self.assertTrue(self.plan("gemini", registry=prerelease)["ready"])

    def test_an_agent_missing_from_the_registry_is_unavailable(self):
        registry = {"version": "1.0.0", "agents": []}
        plan = self.plan("gemini", registry=registry)
        self.assertEqual((plan["kind"], plan["problem"]), (None, "The ACP registry does not list Gemini."))

    def test_only_curated_agents_can_be_planned(self):
        with self.assertRaises(KeyError):
            self.plan("dimcode")


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)

    def test_probe_adds_the_download_size_from_a_head_request(self):
        self.server.routes["/a.tar.gz"] = b"x" * 1234
        plan = binary_plan(self.server.url("/a.tar.gz"), b"x" * 1234)
        probed = agents.probe(plan, allow_loopback_http=True)
        self.assertEqual(probed["size"], 1234)
        self.assertEqual(self.server.requests, [("HEAD", "/a.tar.gz")], "nothing is downloaded")
        self.assertIsNone(plan["size"], "the plan given is not changed")

    def test_a_failed_head_leaves_the_size_unknown(self):
        plan = binary_plan(self.server.url("/missing"), b"x")
        self.assertIsNone(agents.probe(plan, allow_loopback_http=True)["size"])

    def test_probe_checks_the_node_version_the_npm_package_states(self):
        self.server.routes["/@google/gemini-cli/0.73.0"] = json.dumps({"engines": {"node": ">=20"}}).encode()
        for node, ready, problem in (("v24.21.0", True, None), ("v20.0.0", True, None),
                                     ("v18.19.1", False, "Node.js v18.19.1 is too old: Gemini needs Node.js 20 "
                                                         "or newer.")):
            with self.subTest(node=node):
                plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE),
                                   node_version=lambda path, node=node: node)
                probed = agents.probe(plan, allow_loopback_http=True, npm_url=self.server.url(""))
                self.assertEqual((probed["node_min"], probed["ready"], probed["problem"]), ("20", ready, problem))

    def test_probe_adds_the_npm_package_size(self):
        path = "/@google/gemini-cli/0.73.0"
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE), node_version=lambda p: "v24.0.0")
        for unpacked, size in ((12345, 12345), ("12345", None), (True, None), (-1, None), (None, None)):
            with self.subTest(unpacked=unpacked):
                dist = {} if unpacked is None else {"unpackedSize": unpacked}
                self.server.routes[path] = json.dumps({"engines": {"node": ">=20"}, "dist": dist}).encode()
                probed = agents.probe(plan, allow_loopback_http=True, npm_url=self.server.url(""))
                self.assertEqual((probed["size"], probed["node_min"]), (size, "20"))

    def test_unreadable_engines_are_not_enforced(self):
        self.server.routes["/@agentclientprotocol/codex-acp/2.16.0"] = json.dumps({"engines": {"node": "^18 || >=20"}}).encode()
        plan = agents.plan(REGISTRY, "codex-acp", "linux-x86_64", which=which(NODE), node_version=lambda p: "v16.0.0")
        probed = agents.probe(plan, allow_loopback_http=True, npm_url=self.server.url(""))
        self.assertEqual((probed["node_min"], probed["ready"]), (None, True))

    def test_a_truncated_or_malformed_response_leaves_the_plan_unprobed(self):
        # Review R3-001 advisory: http.client errors (IncompleteRead, BadStatusLine) are not OSError.
        self.server.routes["/garbage"] = bad_status_line
        self.server.routes["/@google/gemini-cli/0.73.0"] = truncated_chunked
        self.assertIsNone(agents.probe(binary_plan(self.server.url("/garbage"), b"x"), allow_loopback_http=True)["size"])
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE), node_version=lambda p: "v24.0.0")
        self.assertEqual(agents.probe(plan, allow_loopback_http=True, npm_url=self.server.url("")), plan)

    def test_probe_refuses_plain_http_outside_tests(self):
        plan = binary_plan(self.server.url("/a.tar.gz"), b"x")
        self.assertIsNone(agents.probe(plan)["size"])
        self.assertEqual(self.server.requests, [])


class FetchRegistryTests(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        with open(os.path.join(HERE, "fixtures", "acp_registry", "registry.json"), "rb") as f:
            self.server.routes["/registry.json"] = f.read()

    def test_the_default_url_is_the_official_https_registry(self):
        self.assertEqual(agents.REGISTRY_URL, "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json")

    def test_plain_http_is_refused_before_connecting(self):
        for url in ("http://cdn.agentclientprotocol.com/registry.json", self.server.url("/registry.json"),
                    "file:///etc/passwd", "ftp://example.com/r.json"):
            with self.subTest(url=url):
                with self.assertRaises(AgentError) as cm:
                    agents.fetch_registry(url)
                self.assertEqual(str(cm.exception), "Refusing %s: only https:// URLs are allowed." % url)
        self.assertEqual(self.server.requests, [])

    def test_loopback_http_only_when_the_test_allows_it(self):
        self.assertEqual(agents.fetch_registry(self.server.url("/registry.json"), allow_loopback_http=True), REGISTRY)

    def test_a_redirect_to_plain_http_elsewhere_is_refused(self):
        target = "http://localhost:%d/registry.json" % self.server.httpd.server_address[1]
        self.server.routes["/moved"] = (302, {"Location": target}, b"")
        with self.assertRaises(AgentError) as cm:
            agents.fetch_registry(self.server.url("/moved"), allow_loopback_http=True)
        self.assertEqual(str(cm.exception), "Refusing %s: only https:// URLs are allowed." % target)
        self.assertEqual(self.server.requests, [("GET", "/moved")])

    def test_a_registry_over_the_size_cap_is_refused(self):
        with self.assertRaises(AgentError) as cm:
            agents.fetch_registry(self.server.url("/registry.json"), allow_loopback_http=True, max_bytes=100)
        self.assertEqual(str(cm.exception), "The ACP registry is larger than 100 bytes; refusing it.")

    def test_not_json_or_no_agents_is_an_error(self):
        self.server.routes["/bad"] = b"<html>"
        self.server.routes["/empty"] = b"{}"
        for path in ("/bad", "/empty"):
            with self.subTest(path=path):
                with self.assertRaises(AgentError) as cm:
                    agents.fetch_registry(self.server.url(path), allow_loopback_http=True)
                self.assertTrue(str(cm.exception).startswith("The ACP registry is not valid"), str(cm.exception))

    def test_a_truncated_or_malformed_response_is_an_agent_error(self):
        # Review R3-001 advisory.
        for path, route in (("/truncated", truncated_chunked), ("/garbage", bad_status_line)):
            with self.subTest(path=path):
                self.server.routes[path] = route
                with self.assertRaises(AgentError) as cm:
                    agents.fetch_registry(self.server.url(path), allow_loopback_http=True)
                self.assertTrue(str(cm.exception).startswith("Cannot read the ACP registry %s: "
                                                             % self.server.url(path)), str(cm.exception))

    def test_an_http_error_is_an_agent_error(self):
        with self.assertRaises(AgentError) as cm:
            agents.fetch_registry(self.server.url("/nope"), allow_loopback_http=True)
        self.assertIn("Cannot read the ACP registry", str(cm.exception))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        self.root = tempfile.mkdtemp(prefix="maxfcagent-agents-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.outside = tempfile.mkdtemp(prefix="maxfcagent-outside-test-")
        self.addCleanup(shutil.rmtree, self.outside, True)

    def serve(self, data, path="/claude.tar.gz"):
        self.server.routes[path] = data
        return self.server.url(path)

    def install(self, plan, **kwargs):
        kwargs.setdefault("allow_loopback_http", True)
        return agents.install(plan, self.root, **kwargs)

    def assert_nothing_installed(self):
        agents_dir = os.path.join(self.root, "agents")
        self.assertEqual(os.listdir(agents_dir) if os.path.isdir(agents_dir) else [], [])
        self.assertEqual(agents.installed(self.root), {})
        self.assertEqual(os.listdir(self.outside), [])

    def test_a_symlink_chain_made_to_escape_later_cannot_carry_a_hard_link_outside(self):
        # Review R1-001: 'l' -> 'p/q/r/../../..' resolves to the tree when it is made (p, q, r do not exist yet);
        # the symlinks p, q and r -> '.' made after it turn it into <tree>/../../.., the install root here
        # (<root>/agents/.partial-*/tree); a hard link written through 'l' would then land outside the tree.
        victim = os.path.join(self.root, "victim")
        with open(victim, "wb") as f:
            f.write(b"keep")
        data = tar_bytes([("claude-agent-acp", "file", b"evil"), ("l", "symlink", "p/q/r/../../.."),
                          ("p", "symlink", "."), ("q", "symlink", "."), ("r", "symlink", "."),
                          ("l/victim", "hardlink", "claude-agent-acp")])
        with self.assertRaises(agents.AgentError):
            self.install(binary_plan(self.serve(data), data))
        with open(victim, "rb") as f:
            self.assertEqual(f.read(), b"keep", "nothing was written outside the install directory")
        self.assertEqual(agents.installed(self.root), {})

    def test_hard_links_are_copied_before_any_symlink_exists(self):
        # Review R1-001: a hard link whose path runs through a symlink in the archive is refused.
        data = tar_bytes([("claude-agent-acp", "file", b"x"), ("d", "symlink", "."),
                          ("d/copy", "hardlink", "claude-agent-acp")])
        with self.assertRaises(agents.AgentError):
            self.install(binary_plan(self.serve(data), data))
        self.assertEqual(agents.installed(self.root), {})

    def test_a_tar_gz_install_is_verified_extracted_executable_and_discoverable(self):
        data = tar_bytes([("./", "dir"), ("./claude-agent-acp", "file", AGENT_BINARY, 0o644),
                          ("./lib/", "dir"), ("./lib/x.so", "file", b"lib"), ("./lib/y.so", "symlink", "x.so")])
        plan = binary_plan(self.serve(data), data, args=["--acp"])
        progress = []
        manifest = self.install(plan, progress=lambda done, total: progress.append((done, total)))
        final = os.path.join(self.root, "agents", "claude-acp", "0.118.0")
        cmd = os.path.join(final, "claude-agent-acp")
        self.assertEqual(manifest, {"id": "claude-acp", "version": "0.118.0", "kind": "binary",
                                    "sha256": plan["sha256"], "url": plan["url"], "cmd": "claude-agent-acp",
                                    "args": ["--acp"], "dir": final})
        with open(os.path.join(final, agents.MANIFEST), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {k: v for k, v in manifest.items() if k != "dir"})
        self.assertTrue(os.access(cmd, os.X_OK))
        with open(cmd, "rb") as f:
            self.assertEqual(f.read(), AGENT_BINARY)
        self.assertEqual(os.readlink(os.path.join(final, "lib", "y.so")), "x.so")
        self.assertEqual(progress[-1], (len(data), len(data)))
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "agents"))), ["claude-acp"])
        self.assertEqual(os.listdir(os.path.join(self.root, "agents", "claude-acp")), ["0.118.0"])
        self.assertEqual(agents.installed(self.root), {"claude-acp": manifest})
        self.assertEqual(agents.launch_argv(manifest, which({})), [cmd, "--acp"])

    def test_zip_tar_bz2_and_raw_downloads_install(self):
        cases = {
            "zip": (zip_bytes([("claude-agent-acp", "file", AGENT_BINARY, 0o755)]), "zip", "./claude-agent-acp"),
            "tar.bz2": (tar_bytes([("bin/agent", "file", AGENT_BINARY, 0o755)], "w:bz2"), "tar.bz2", "bin/agent"),
            "raw": (AGENT_BINARY, "raw", "./cli_windows_x64.exe"),
        }
        for number, (label, (data, archive, cmd)) in enumerate(cases.items()):
            with self.subTest(label):
                plan = binary_plan(self.serve(data, "/" + label), data, cmd=cmd, archive=archive,
                                   agent_id="antigravity-acp", version="1.0.%d" % number)
                manifest = self.install(plan)
                path = os.path.join(manifest["dir"], *cmd.split("/"))
                self.assertTrue(os.access(path, os.X_OK), path)
                with open(path, "rb") as f:
                    self.assertEqual(f.read(), AGENT_BINARY)

    def test_a_sha256_mismatch_is_refused_before_extracting_and_installs_nothing(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        plan = dict(binary_plan(self.serve(data), data), sha256="0" * 64)
        with mock.patch.object(agents, "_extract", side_effect=AssertionError("extracted")) as extract:
            with self.assertRaises(AgentError) as cm:
                self.install(plan)
        extract.assert_not_called()
        self.assertEqual(str(cm.exception), "The Claude download does not match its sha256 (expected %s, got %s); "
                                            "nothing was installed." % ("0" * 64, hashlib.sha256(data).hexdigest()))
        self.assert_nothing_installed()

    def test_the_sha256_from_the_registry_may_be_uppercase(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        plan = binary_plan(self.serve(data), data)
        plan["sha256"] = plan["sha256"].upper()
        self.assertEqual(self.install(plan)["sha256"], plan["sha256"].lower())

    def test_unsafe_archives_are_refused_and_install_nothing(self):
        outside = self.outside
        cases = {
            "parent": (tar_bytes([("../evil", "file", b"x")]), "'../evil': it leaves the install directory"),
            "nested parent": (tar_bytes([("a/../../evil", "file", b"x")]),
                              "'a/../../evil': it leaves the install directory"),
            "absolute": (tar_bytes([(os.path.join(outside, "evil"), "file", b"x")]),
                         "%r: it leaves the install directory" % os.path.join(outside, "evil")),
            "symlink outside": (tar_bytes([("claude-agent-acp", "file", b"x"), ("link", "symlink", outside)]),
                                "'link': it links outside the install directory"),
            "symlink parent": (tar_bytes([("claude-agent-acp", "file", b"x"), ("link", "symlink", "../..")]),
                               "'link': it links outside the install directory"),
            "symlink chain": (tar_bytes([("claude-agent-acp", "file", b"x"), ("l", "symlink", "z/../x"),
                                         ("z", "symlink", ".")]), "'l': it links outside the install directory"),
            "write through symlink": (tar_bytes([("claude-agent-acp", "file", b"x"), ("d", "symlink", outside),
                                                 ("d/evil", "file", b"x")]), "'d': it links outside the install "
                                                                             "directory"),
            "hardlink outside": (tar_bytes([("claude-agent-acp", "file", b"x"), ("h", "hardlink", "/etc/passwd")]),
                                 "'h': it links outside the install directory"),
            "device": (tar_bytes([("claude-agent-acp", "file", b"x"), ("dev", "chr")]),
                       "'dev': it is a device or special file"),
            "fifo": (tar_bytes([("claude-agent-acp", "file", b"x"), ("pipe", "fifo")]),
                     "'pipe': it is a device or special file"),
            "duplicate": (tar_bytes([("claude-agent-acp", "file", b"x"), ("claude-agent-acp", "file", b"y")]),
                          "'claude-agent-acp': it appears twice"),
            "link over a folder": (tar_bytes([("claude-agent-acp", "file", b"x"), ("d/f", "file", b"x"),
                                              ("d", "symlink", "lib")]), "'d': it clashes with another entry"),
            "parent folder entry": (tar_bytes([("../", "dir"), ("claude-agent-acp", "file", b"x")]),
                                    "'..': it leaves the install directory"),
            "zip parent": (zip_bytes([("../evil", "file", b"x")]), "'../evil': it leaves the install directory"),
            "zip symlink": (zip_bytes([("claude-agent-acp", "file", b"x"), ("l", "symlink", outside)]),
                            "'l': it links outside the install directory"),
            "zip drive": (zip_bytes([("C:/evil", "file", b"x")]), "'C:/evil': it leaves the install directory"),
            "later drive": (tar_bytes([("claude-agent-acp", "file", b"x"), ("x/D:evil", "file", b"x")]),
                            "'x/D:evil': it leaves the install directory"),
            "zip later drive": (zip_bytes([("claude-agent-acp", "file", b"x"), ("x/D:evil", "file", b"x")]),
                                "'x/D:evil': it leaves the install directory"),
            "windows dot dot": (tar_bytes([("claude-agent-acp", "file", b"x"), ("a/.. /evil", "file", b"x")]),
                                "'a/.. /evil': it leaves the install directory"),
        }
        for label, (data, reason) in cases.items():
            with self.subTest(label):
                archive = "zip" if label.startswith("zip") else "tar.gz"
                plan = binary_plan(self.serve(data, "/" + label.replace(" ", "-")), data, archive=archive)
                with self.assertRaises(AgentError) as cm:
                    self.install(plan)
                self.assertEqual(str(cm.exception), "Refusing the Claude archive entry %s; nothing was installed."
                                 % reason)
                self.assert_nothing_installed()

    def test_a_file_whose_final_path_leaves_the_tree_is_never_written(self):
        # Defense in depth: even if a name got past _relative_parts, the file is not written outside.
        real = agents._relative_parts
        escape = lambda path: ["..", "..", "..", "evil"] if path == "evil" else real(path)  # noqa: E731
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY), ("evil", "file", b"x")])
        with mock.patch.object(agents, "_relative_parts", escape):
            with self.assertRaises(AgentError) as cm:
                self.install(binary_plan(self.serve(data), data))
        self.assertEqual(str(cm.exception), "Refusing the Claude archive entry 'evil': it leaves the install "
                                            "directory; nothing was installed.")
        self.assertFalse(os.path.lexists(os.path.join(self.root, "evil")))
        self.assert_nothing_installed()

    def test_a_hand_built_plan_with_an_escaping_cmd_is_an_agent_error(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        for cmd in ("../sh", "/bin/sh", "x/D:evil", None):
            with self.subTest(cmd=cmd):
                with self.assertRaises(AgentError) as cm:
                    self.install(binary_plan(self.serve(data), data, cmd=cmd))
                self.assertEqual(str(cm.exception), "The Claude plan's cmd %r is not valid; nothing was installed."
                                 % (cmd,))
        self.assertEqual(self.server.requests, [])
        self.assert_nothing_installed()

    def test_a_version_folder_without_a_manifest_is_replaced(self):
        final = os.path.join(self.root, "agents", "claude-acp", "0.118.0")
        os.makedirs(os.path.join(final, "junk"))
        with open(os.path.join(final, "junk", "file"), "wb") as f:
            f.write(b"junk")
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        manifest = self.install(binary_plan(self.serve(data), data))
        self.assertEqual(manifest["dir"], final)
        self.assertEqual(sorted(os.listdir(final)), sorted(["claude-agent-acp", agents.MANIFEST]))
        self.assertEqual(os.listdir(os.path.join(self.root, "agents")), ["claude-acp"], "nothing set aside remains")
        self.assertEqual(agents.installed(self.root), {"claude-acp": manifest})

    def test_a_valid_install_is_left_untouched(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        plan = binary_plan(self.serve(data), data)
        first = self.install(plan)
        extra = os.path.join(first["dir"], "user-file")
        with open(extra, "wb") as f:
            f.write(b"keep")
        before = sorted(os.listdir(first["dir"]))
        self.assertEqual(self.install(plan), first)
        self.assertEqual(sorted(os.listdir(first["dir"])), before)
        with open(extra, "rb") as f:
            self.assertEqual(f.read(), b"keep")

    def test_old_staging_leftovers_are_removed(self):
        agents_dir = os.path.join(self.root, "agents")
        old = os.path.join(agents_dir, ".partial-old")
        os.makedirs(os.path.join(old, "tree"))
        with open(os.path.join(old, "download"), "wb") as f:
            f.write(b"part")
        past = time.time() - agents.STALE_PARTIAL_SECONDS - 60
        for path in (os.path.join(old, "tree"), os.path.join(old, "download"), old):
            os.utime(path, (past, past))
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        self.install(binary_plan(self.serve(data), data))
        self.assertEqual(os.listdir(agents_dir), ["claude-acp"])

    def test_a_live_staging_folder_of_another_install_is_kept(self):
        # Review R3-001: another FreeCAD, or a cancelled worker still reading, may be using a fresh .partial-*.
        agents_dir = os.path.join(self.root, "agents")
        fresh = os.path.join(agents_dir, ".partial-fresh")
        streaming = os.path.join(agents_dir, ".partial-streaming")
        os.makedirs(os.path.join(fresh, "tree"))
        os.makedirs(os.path.join(streaming, "tree"))
        past = time.time() - agents.STALE_PARTIAL_SECONDS - 60
        os.utime(os.path.join(streaming, "tree"), (past, past))
        with open(os.path.join(streaming, "download"), "wb") as f:
            f.write(b"arriving")
        os.utime(streaming, (past, past))  # streaming into the download file leaves the folder's mtime old
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        self.install(binary_plan(self.serve(data), data))
        self.assertEqual(sorted(os.listdir(agents_dir)), [".partial-fresh", ".partial-streaming", "claude-acp"])
        with open(os.path.join(streaming, "download"), "rb") as f:
            self.assertEqual(f.read(), b"arriving")

    def test_a_download_cut_short_is_reported_as_incomplete(self):
        # Review R3-002: the server announces 1000 bytes and closes after 500.
        def short(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "1000")
            handler.end_headers()
            handler.wfile.write(b"x" * 500)
            handler.wfile.flush()
            handler.close_connection = True

        self.server.routes["/short"] = short
        plan = binary_plan(self.server.url("/short"), b"x" * 1000)
        with self.assertRaises(AgentError) as cm:
            self.install(plan)
        self.assertEqual(str(cm.exception), "The Claude download was incomplete (500 of 1000 bytes); nothing was "
                                            "installed. Try again.")
        self.assert_nothing_installed()

    def test_cancel_is_honoured_on_a_slow_download(self):
        stop = threading.Event()
        self.addCleanup(stop.set)

        def drip(handler):  # 100 bytes every 0.5 s of an announced 10 MB
            handler.send_response(200)
            handler.send_header("Content-Length", str(10 * 1024 * 1024))
            handler.end_headers()
            try:
                while not stop.is_set():
                    handler.wfile.write(b"x" * 100)
                    handler.wfile.flush()
                    stop.wait(0.5)
            except OSError:
                pass

        self.server.routes["/slow"] = drip
        plan = binary_plan(self.server.url("/slow"), b"never")
        started = time.monotonic()
        outcome = []

        def run():
            try:
                self.install(plan, cancelled=lambda: time.monotonic() > started + 1)
            except Exception as exc:
                outcome.append(exc)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive(), "the install ignored cancel for 5 s")
        self.assertIsInstance(outcome[0], InstallCancelled)
        self.assert_nothing_installed()

    def test_a_download_slower_than_the_deadline_is_stopped(self):
        stop = threading.Event()
        self.addCleanup(stop.set)

        def drip(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "1000000")
            handler.end_headers()
            try:
                while not stop.is_set():
                    handler.wfile.write(b"x" * 100)
                    handler.wfile.flush()
                    stop.wait(0.2)
            except OSError:
                pass

        self.server.routes["/slow"] = drip
        plan = binary_plan(self.server.url("/slow"), b"never")
        with mock.patch.object(agents, "DOWNLOAD_MIN_SECONDS", 1), \
                mock.patch.object(agents, "DOWNLOAD_MIN_RATE", 10 * 1024 * 1024):
            started = time.monotonic()
            with self.assertRaises(AgentError) as cm:
                self.install(plan)
        self.assertLess(time.monotonic() - started, 4)
        self.assertEqual(str(cm.exception), "The Claude download is too slow: it did not finish in 1 seconds; "
                                            "nothing was installed.")
        self.assert_nothing_installed()

    def test_a_missing_cmd_is_refused(self):
        data = tar_bytes([("other", "file", b"x")])
        with self.assertRaises(AgentError) as cm:
            self.install(binary_plan(self.serve(data), data))
        self.assertEqual(str(cm.exception), "The Claude archive has no file ./claude-agent-acp; nothing was installed.")
        self.assert_nothing_installed()

    def test_the_download_size_cap(self):
        data = tar_bytes([("claude-agent-acp", "file", os.urandom(300 * 1024), 0o755)])
        for label, headers in (("announced", {}), ("not announced", {"Content-Length": None})):
            with self.subTest(label):
                path = "/big-" + label.replace(" ", "-")
                self.server.routes[path] = (200, headers, data)
                with self.assertRaises(AgentError) as cm:
                    self.install(binary_plan(self.server.url(path), data), max_bytes=100 * 1024)
                self.assertEqual(str(cm.exception), "The Claude download is larger than 102400 bytes; "
                                                    "nothing was installed.")
                self.assert_nothing_installed()

    def test_the_unpacked_size_cap(self):
        data = tar_bytes([("claude-agent-acp", "file", b"\0" * (300 * 1024), 0o755)])
        with mock.patch.object(agents, "EXTRACT_MAX", 100 * 1024):
            with self.assertRaises(AgentError) as cm:
                self.install(binary_plan(self.serve(data), data))
        self.assertEqual(str(cm.exception), "The Claude archive unpacks to more than 102400 bytes; "
                                            "nothing was installed.")
        self.assert_nothing_installed()

    def test_hard_link_copies_count_toward_the_unpacked_size_cap(self):
        # Review R1-001 advisory: each hard link is unpacked as a full copy.
        data = tar_bytes([("claude-agent-acp", "file", b"\0" * (60 * 1024), 0o755),
                          ("copy", "hardlink", "claude-agent-acp")])
        with mock.patch.object(agents, "EXTRACT_MAX", 100 * 1024):
            with self.assertRaises(AgentError) as cm:
                self.install(binary_plan(self.serve(data), data))
        self.assertEqual(str(cm.exception), "The Claude archive unpacks to more than 102400 bytes; "
                                            "nothing was installed.")
        self.assert_nothing_installed()

    def test_a_zip_symlink_target_is_read_with_a_cap(self):
        # Review R1-002 advisory: archive.read() has no cap; a target over 4 KiB is refused.
        data = zip_bytes([("claude-agent-acp", "file", AGENT_BINARY, 0o755), ("l", "symlink", "a" * 5000)])
        with mock.patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("read without a cap")):
            with self.assertRaises(AgentError) as cm:
                self.install(binary_plan(self.serve(data), data, archive="zip"))
        self.assertEqual(str(cm.exception), "Refusing the Claude archive entry 'l': its link target is longer than "
                                            "4096 bytes; nothing was installed.")
        self.assert_nothing_installed()

    def test_a_cancel_just_before_the_final_rename_leaves_nothing(self):
        # Review R3-002 advisory: cancel is checked right before the rename, after its folder is made.
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE), node_version=lambda p: "v24.0.0")
        parent = os.path.join(self.root, "agents", "gemini")
        with self.assertRaises(InstallCancelled) as cm:
            self.install(plan, cancelled=lambda: os.path.isdir(parent))
        self.assertEqual(str(cm.exception), "Install cancelled; nothing was installed.")
        self.assert_nothing_installed()

    def test_a_concurrent_install_of_the_same_version_is_used(self):
        # Review R4-001 advisory: another FreeCAD installs the same version first; the rename then fails.
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY, 0o755)])
        plan = binary_plan(self.serve(data), data)
        final = os.path.join(self.root, "agents", "claude-acp", "0.118.0")
        rename = os.rename

        def racing(src, dst):
            if dst == final and not os.path.lexists(final):
                shutil.copytree(src, final)  # the other install finishes first
            return rename(src, dst)

        with mock.patch.object(agents.os, "rename", racing):
            manifest = self.install(plan)
        self.assertEqual(manifest["dir"], final)
        self.assertEqual(agents.installed(self.root), {"claude-acp": manifest})
        self.assertEqual(os.listdir(os.path.join(self.root, "agents")), ["claude-acp"], "no staging folder remains")

    def test_cancel_during_the_download_leaves_nothing(self):
        data = tar_bytes([("claude-agent-acp", "file", os.urandom(512 * 1024), 0o755)])
        plan = binary_plan(self.serve(data), data)
        flag = threading.Event()
        with self.assertRaises(InstallCancelled) as cm:
            self.install(plan, progress=lambda done, total: flag.set(), cancelled=flag.is_set)
        self.assertEqual(str(cm.exception), "Install cancelled; nothing was installed.")
        self.assert_nothing_installed()

    def test_cancel_during_extraction_leaves_nothing(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY, 0o755), ("b", "file", b"b")])
        calls = []

        def cancelled():
            calls.append(1)
            return len(calls) > 3  # after the download

        with self.assertRaises(InstallCancelled):
            self.install(binary_plan(self.serve(data), data), cancelled=cancelled)
        self.assert_nothing_installed()

    def test_install_refuses_plain_http_outside_tests(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        with self.assertRaises(AgentError) as cm:
            agents.install(binary_plan(self.serve(data), data), self.root)
        self.assertIn("only https:// URLs are allowed", str(cm.exception))
        self.assertEqual(self.server.requests, [])
        self.assert_nothing_installed()

    def test_an_installed_version_is_kept_and_reused(self):
        data = tar_bytes([("claude-agent-acp", "file", AGENT_BINARY)])
        plan = binary_plan(self.serve(data), data)
        first = self.install(plan)
        self.server.requests.clear()
        self.assertEqual(self.install(plan), first)
        self.assertEqual(self.server.requests, [], "nothing downloaded again")

    def test_an_unready_plan_installs_nothing(self):
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which({}), node_version=lambda p: None)
        with self.assertRaises(AgentError) as cm:
            agents.install(plan, self.root)
        self.assertEqual(str(cm.exception), "Node.js is not installed: npx and node must be on PATH.")
        self.assert_nothing_installed()

    def test_an_npx_install_pins_the_package_and_downloads_nothing(self):
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE), node_version=lambda p: "v24.0.0")
        manifest = self.install(plan)
        final = os.path.join(self.root, "agents", "gemini", "0.73.0")
        self.assertEqual(manifest, {"id": "gemini", "version": "0.73.0", "kind": "npx",
                                    "package": "@google/gemini-cli@0.73.0", "args": ["--acp"], "dir": final})
        self.assertEqual(os.listdir(final), [agents.MANIFEST])
        self.assertEqual(self.server.requests, [])
        self.assertEqual(agents.installed(self.root), {"gemini": manifest})
        self.assertEqual(agents.launch_argv(manifest, which({"npx": "/usr/bin/npx"})),
                         [native("/usr/bin/npx"), "-y", "@google/gemini-cli@0.73.0", "--acp"])
        self.assertIsNone(agents.launch_argv(manifest, which({})), "without npx it cannot start")


class RelativePartsTests(unittest.TestCase):
    def test_drives_and_names_windows_turns_into_dots_are_refused(self):
        for path in ("x/D:evil", "a/c:x", "D:x", "a\\D:x", "a/x:", "a/.. ", "a/. ", "a/...", "a/x.", "a/x ", "..",
                     "a/../b", "/a", "\\a", "", "."):
            with self.subTest(path=path):
                self.assertIsNone(agents._relative_parts(path))

    def test_relative_paths_keep_their_parts(self):
        self.assertEqual(agents._relative_parts("./bin//agent.exe"), ["bin", "agent.exe"])
        self.assertEqual(agents._relative_parts("lib\\x.so"), ["lib", "x.so"])


class InstalledTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="maxfcagent-agents-test-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, agent_id, version, manifest, cmd=b"x", mode=0o755):
        folder = os.path.join(self.root, "agents", agent_id, version)
        os.makedirs(folder)
        if manifest.get("kind") == "binary" and cmd is not None:
            path = os.path.join(folder, manifest["cmd"])
            with open(path, "wb") as f:
                f.write(cmd)
            os.chmod(path, mode)
        with open(os.path.join(folder, agents.MANIFEST), "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        return folder

    def binary(self, agent_id, version, cmd="agent"):
        return {"id": agent_id, "version": version, "kind": "binary", "sha256": "a" * 64, "url": "https://x/y",
                "cmd": cmd, "args": []}

    def test_no_root_or_no_agents_is_empty(self):
        self.assertEqual(agents.installed(os.path.join(self.root, "missing")), {})
        self.assertEqual(agents.installed(self.root), {})

    def test_the_highest_version_wins(self):
        for version in ("0.9.0", "0.10.0", "0.2.1"):
            self.put("claude-acp", version, self.binary("claude-acp", version))
        self.assertEqual(agents.installed(self.root)["claude-acp"]["version"], "0.10.0")

    def test_broken_or_foreign_installs_are_ignored(self):
        self.put("claude-acp", "1.0.0", self.binary("codex-acp", "1.0.0"))  # id does not match its folder
        self.put("codex-acp", "1.0.0", self.binary("codex-acp", "2.0.0"))  # version does not match
        self.put("gemini", "1.0.0", self.binary("gemini", "1.0.0", cmd="../agent"))  # cmd outside
        if not WINDOWS:  # where every file is executable
            self.put("antigravity-acp", "1.0.0", self.binary("antigravity-acp", "1.0.0"), mode=0o644)
        os.makedirs(os.path.join(self.root, "agents", "dimcode", "1.0.0"))  # not curated
        os.makedirs(os.path.join(self.root, "agents", ".partial-x"))  # a staging folder
        folder = os.path.join(self.root, "agents", "claude-acp", "2.0.0")
        os.makedirs(folder)
        with open(os.path.join(folder, agents.MANIFEST), "w") as f:
            f.write("{not json")
        self.assertEqual(agents.installed(self.root), {})

    # Update and uninstall (S3 of odd/tasks/agent-config.md)

    def path(self, *parts):
        return os.path.join(self.root, "agents", *parts)

    def target(self):
        """A folder outside the agents folder, holding one file, that a link points at."""
        target = os.path.join(self.root, "elsewhere")
        os.makedirs(target)
        with open(os.path.join(target, "keep"), "w"):
            pass
        return target

    def test_only_a_higher_version_is_newer(self):
        for version, than, newer in (("0.74.0", "0.73.0", True), ("0.10.0", "0.9.0", True), ("1.0.0", "0.99.9", True),
                                     ("0.73.0", "0.73.0", False), ("0.72.9", "0.73.0", False),
                                     ("0.73.0-preview.1", "0.73.0", False), ("0.72.0", "0.73.0-preview.1", False)):
            with self.subTest(version=version, than=than):
                self.assertIs(agents.is_newer(version, than), newer)

    def test_uninstall_removes_every_version_of_that_agent_only(self):
        for version in ("0.9.0", "0.10.0"):
            self.put("claude-acp", version, self.binary("claude-acp", version))
        os.symlink(self.target(), self.path("claude-acp", "linked"))
        gemini = self.put("gemini", "1.0.0", self.binary("gemini", "1.0.0"))
        agents.uninstall(self.root, "claude-acp")
        self.assertEqual(os.listdir(self.path()), ["gemini"], "no staging folder is left either")
        self.assertEqual(sorted(os.listdir(gemini)), ["agent", agents.MANIFEST])
        self.assertEqual(os.listdir(os.path.join(self.root, "elsewhere")), ["keep"])

    def test_uninstall_of_a_missing_folder_is_no_error(self):
        agents.uninstall(self.root, "gemini")
        self.assertEqual(os.listdir(self.root), [])

    def test_uninstall_refuses_an_agent_that_is_not_curated(self):
        self.put("gemini", "1.0.0", self.binary("gemini", "1.0.0"))
        os.makedirs(self.path("dimcode"))
        for agent_id in ("dimcode", "..", "", "gemini/1.0.0"):
            with self.subTest(agent_id=agent_id), self.assertRaises(AgentError):
                agents.uninstall(self.root, agent_id)
        self.assertEqual(sorted(os.listdir(self.path())), ["dimcode", "gemini"])
        self.assertIn("gemini", agents.installed(self.root))

    def test_uninstall_never_deletes_through_a_link(self):
        target = self.target()
        os.makedirs(self.path())
        os.symlink(target, self.path("gemini"))
        with self.assertRaises(AgentError) as cm:
            agents.uninstall(self.root, "gemini")
        self.assertIn(self.path("gemini"), str(cm.exception))
        self.assertTrue(os.path.islink(self.path("gemini")))
        self.assertEqual(os.listdir(target), ["keep"])

        other = os.path.join(self.root, "other")
        os.makedirs(os.path.join(target, "gemini"))
        os.makedirs(other)
        os.symlink(target, os.path.join(other, "agents"))
        with self.assertRaises(AgentError) as cm:
            agents.uninstall(other, "gemini")
        self.assertIn(os.path.join(other, "agents"), str(cm.exception))
        self.assertEqual(sorted(os.listdir(target)), ["gemini", "keep"])

    def test_an_uninstall_that_cannot_move_the_folder_changes_nothing(self):
        folder = self.put("gemini", "1.0.0", self.binary("gemini", "1.0.0"))
        with mock.patch.object(agents.os, "rename", side_effect=PermissionError(13, "in use")), \
                self.assertRaises(AgentError) as cm:
            agents.uninstall(self.root, "gemini")
        self.assertIn(self.path("gemini"), str(cm.exception))
        self.assertIn("in use", str(cm.exception))
        self.assertEqual(os.listdir(self.path()), ["gemini"])
        self.assertEqual(sorted(os.listdir(folder)), ["agent", agents.MANIFEST])

    def test_files_left_by_an_uninstall_look_removed_and_the_next_install_sweeps_them(self):
        self.put("gemini", "1.0.0", self.binary("gemini", "1.0.0"))
        with mock.patch.object(agents.shutil, "rmtree", side_effect=PermissionError(13, "in use")), \
                self.assertRaises(AgentError) as cm:
            agents.uninstall(self.root, "gemini")
        self.assertIn(self.path("gemini"), str(cm.exception))
        self.assertIn("in use", str(cm.exception))
        self.assertEqual(agents.installed(self.root), {})
        [left] = os.listdir(self.path())
        self.assertTrue(left.startswith(".partial-"), left)
        agents._remove_leftovers(self.path(), time.time() + 60)
        self.assertEqual(os.listdir(self.path()), [])

    def test_remove_older_keeps_everything_but_older_installs(self):
        for version in ("0.9.0", "0.10.0", "0.11.0", "0.12.0"):
            self.put("claude-acp", version, self.binary("claude-acp", version))
        self.put("claude-acp", "0.1.0", self.binary("claude-acp", "0.2.0"))  # no valid manifest
        os.makedirs(self.path("claude-acp", "0.3.0"))  # no manifest
        linked = self.put("claude-acp", "0.4.0", self.binary("claude-acp", "0.4.0"))
        os.rename(linked, os.path.join(self.root, "0.4.0"))
        os.symlink(os.path.join(self.root, "0.4.0"), linked)
        self.put("gemini", "0.1.0", self.binary("gemini", "0.1.0"))
        agents.remove_older(self.root, "claude-acp", "0.11.0")
        self.assertEqual(sorted(os.listdir(self.path("claude-acp"))), ["0.1.0", "0.11.0", "0.12.0", "0.3.0", "0.4.0"])
        self.assertEqual(sorted(os.listdir(linked)), ["agent", agents.MANIFEST])
        self.assertEqual(os.listdir(self.path("gemini")), ["0.1.0"])
        self.assertEqual(sorted(os.listdir(self.path())), ["claude-acp", "gemini"])

    def test_remove_older_does_not_go_through_a_linked_agent_folder(self):
        folder = self.put("gemini", "0.1.0", self.binary("gemini", "0.1.0"))
        moved = os.path.join(self.root, "moved")
        os.rename(os.path.dirname(folder), moved)
        os.symlink(moved, self.path("gemini"))
        agents.remove_older(self.root, "gemini", "0.2.0")
        self.assertEqual(os.listdir(moved), ["0.1.0"])

    def test_remove_older_leaves_what_it_cannot_remove(self):
        for version in ("0.1.0", "0.2.0"):
            self.put("gemini", version, self.binary("gemini", version))
        with mock.patch.object(agents.os, "rename", side_effect=PermissionError(13, "in use")):
            agents.remove_older(self.root, "gemini", "0.2.0")
        self.assertEqual(sorted(os.listdir(self.path("gemini"))), ["0.1.0", "0.2.0"])
        agents.remove_older(self.root, "codex-acp", "0.2.0")  # nothing installed: no error


class InstallDialogLogicTests(unittest.TestCase):
    """install_dialog's Qt-free parts: the rows it shows, the Node.js help and the worker job."""

    @classmethod
    def setUpClass(cls):
        class QtStub(types.ModuleType):
            def __getattr__(self, name):
                if name.startswith("__"):
                    raise AttributeError(name)
                cls_ = type(name, (), {})
                setattr(self, name, cls_)
                return cls_

        importlib.import_module("freecad.maxfcagent.chat.theme")  # imported for good, not under the stubs
        qt = {name: QtStub("PySide." + name) for name in ("QtCore", "QtGui", "QtWidgets")}
        modules = {"PySide": types.SimpleNamespace(**qt), **{"PySide." + n: m for n, m in qt.items()}}
        with mock.patch.dict(sys.modules, modules):
            sys.modules.pop("freecad.maxfcagent.chat.install_dialog", None)
            cls.dialog = importlib.import_module("freecad.maxfcagent.chat.install_dialog")
        vars(sys.modules["freecad.maxfcagent.chat"]).pop("install_dialog", None)

    def test_rows_say_what_from_where_size_sha256_and_destination(self):
        plan = dict(agents.plan(REGISTRY, "antigravity-acp", "linux-x86_64", which=which({})), size=117410993)
        rows = self.dialog.rows(plan, "/home/u/.local/share/FreeCAD/MaxFCAgent")
        self.assertEqual(rows, [
            ("Agent", "Google Antigravity 1.5.29"),
            ("From", plan["url"]),
            ("Size", "117.4 MB"),
            ("SHA-256", plan["sha256"] + " (checked before anything is unpacked)"),
            ("Installs to", os.path.join("/home/u/.local/share/FreeCAD/MaxFCAgent", "agents", "antigravity-acp",
                                         "1.5.29")),
        ])
        self.assertEqual(self.dialog.rows(dict(plan, size=None), "/r")[2], ("Size", "unknown"))

    def test_rows_for_npx(self):
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE), node_version=lambda p: "v24.1.0")
        self.assertEqual(self.dialog.rows(plan, "/r"), [
            ("Agent", "Gemini CLI 0.73.0"),
            ("From", "npm package @google/gemini-cli@0.73.0, run with npx (it downloads the package on first "
                     "start)"),
            ("Node.js", "v24.1.0"),
        ])

    def test_rows_for_npx_show_the_package_size(self):
        plan = agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which(NODE), node_version=lambda p: "v24.1.0")
        self.assertEqual(self.dialog.rows(dict(plan, size=2048), "/r")[2],
                         ("Size", "2.0 KB (the npm package only; its dependencies are not included)"))

    def test_node_help_names_the_minimum_the_link_and_a_hint_per_os(self):
        plan = dict(agents.plan(REGISTRY, "gemini", "linux-x86_64", which=which({})), node_min="20")
        hints = {"linux": "On Linux, install the nodejs and npm packages of your distribution or use nodejs.org.",
                 "darwin": "On macOS, use the installer from nodejs.org or run \"brew install node\".",
                 "win32": "On Windows, use the Windows installer (.msi) from nodejs.org."}
        for system, hint in hints.items():
            with self.subTest(system=system):
                self.assertEqual(self.dialog.node_help(plan, system),
                                 "Gemini runs with npx, which comes with Node.js 20 or newer. Node.js is not "
                                 "installed: npx and node must be on PATH. Install Node.js from "
                                 "https://nodejs.org/, then restart FreeCAD. " + hint)
        self.assertIn("comes with Node.js. Node.js", self.dialog.node_help(dict(plan, node_min=None), "linux"))

    def test_the_sign_in_note(self):
        self.assertEqual(self.dialog.SIGN_IN_NOTE, "The agent may ask you to sign in on first use.")

    def test_sizes(self):
        # Review R3-004 advisory: KB and MB are 1000 and 1000000 bytes.
        self.assertEqual([self.dialog.size_text(n) for n in (None, 512, 999, 1000, 2048, 208881638)],
                         ["unknown", "512 bytes", "999 bytes", "1.0 KB", "2.0 KB", "208.9 MB"])

    def wait(self, job):
        events, deadline = [], time.monotonic() + 5
        while time.monotonic() < deadline:
            events += job.poll()
            if events and events[-1][0] in ("done", "failed", "cancelled"):
                return events
            time.sleep(0.01)
        self.fail("the job did not finish: %r" % events)

    def test_a_job_runs_off_the_calling_thread_and_reports_through_its_queue(self):
        threads = []

        def work(progress, cancelled):
            threads.append(threading.current_thread())
            progress(1, 2)
            progress(2, 2)
            return "result"

        job = self.dialog.Job(work)
        job.start()
        self.assertEqual(self.wait(job), [("progress", 1, 2), ("progress", 2, 2), ("done", "result")])
        self.assertIsNot(threads[0], threading.current_thread())
        self.assertFalse(job.running)

    def test_a_failure_and_a_cancel_are_events(self):
        def fail(progress, cancelled):
            raise AgentError("bad sha")

        def crash(progress, cancelled):
            raise ValueError("boom")

        started = threading.Event()

        def until_cancelled(progress, cancelled):
            started.set()
            while not cancelled():
                time.sleep(0.005)
            raise InstallCancelled("Install cancelled; nothing was installed.")

        for work, expected in ((fail, ("failed", "bad sha")), (crash, ("failed", "ValueError: boom"))):
            job = self.dialog.Job(work)
            job.start()
            self.assertEqual(self.wait(job), [expected])
        job = self.dialog.Job(until_cancelled)
        job.start()
        started.wait(5)
        job.cancel()
        self.assertEqual(self.wait(job), [("cancelled",)])

    def test_stylesheet_colors_come_from_the_theme(self):
        import re

        from freecad.maxfcagent.chat import theme
        roles = {"window": (37, 42, 58), "base": (28, 32, 48), "alternate_base": (44, 50, 68),
                 "text": (220, 224, 232), "window_text": (220, 224, 232), "button": (58, 74, 102),
                 "button_text": (230, 234, 240), "highlight": (48, 140, 198), "highlighted_text": (255, 255, 255),
                 "mid": (70, 76, 94), "placeholder_text": (120, 128, 146)}
        tokens = theme.tokens(roles)
        used = set(re.findall(r"#[0-9a-fA-F]{6}\b", self.dialog.stylesheet(tokens)))
        self.assertTrue(used)
        self.assertLessEqual(used, {v for k, v in tokens.items() if k != "is_dark"})
        self.assertIn(tokens["error"], used)


if __name__ == "__main__":
    unittest.main()
