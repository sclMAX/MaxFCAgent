# SPDX-License-Identifier: LGPL-3.0-only
"""S1, S1a agent sandbox (freecad/maxfcagent/chat/sandbox.py): host python, no FreeCAD, no Qt.

The last class runs the real bwrap, when it is installed, on a temporary home, project and runtime folder only."""

# Audited: runs bwrap, xdg-dbus-proxy and this Python with argument lists, no shell; the /tmp and /var/tmp paths are
# expected arguments, or the parent of a new private folder made by mkdtemp (added nosec B108 B404 B603)
import os
import posixpath
import shutil
import signal
import socket
import subprocess  # nosec B404
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: host_os, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from host_os import WINDOWS  # noqa: E402
from freecad.maxfcagent.chat import sandbox, web_switch  # noqa: E402
from freecad.maxfcagent.chat.providers import ChatError  # noqa: E402

AGENT = ["/usr/bin/claude-agent-acp"]
NO_SANDBOX = "The agent runs without a sandbox: there is none on this system. It can write wherever your user can."
BWRAP = "/usr/bin/bwrap"
NO_SOCKETS = "the sandbox is only for Linux, and Python has no Unix sockets here"
NO_DRIVES = "the sandbox is only for Linux, and it compares its /dev and /tmp with folders that have a drive here"
HEAD = [BWRAP, "--die-with-parent", "--new-session", "--unshare-user", "--unshare-pid", "--unshare-ipc",
        "--unshare-uts", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]  # nosec B108
GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
OFF = "The agent runs without a sandbox: it can write wherever your user can. The sandbox is turned off in " \
      "Edit > Preferences > MaxFCAgent."
MISSING = ("Cannot start the agent in its sandbox: bwrap was not found. Install bubblewrap, or turn the sandbox off "
           "in Edit > Preferences > MaxFCAgent.")
HOME_REFUSED = ("Cannot start the agent in its sandbox: its project folder is your home folder (or contains it), "
                "so the sandbox would let the agent write anywhere in it. Save the document in a project folder, or "
                "turn the sandbox off in Edit > Preferences > MaxFCAgent.")
UNUSABLE = ("Cannot start the agent in its sandbox: bwrap cannot create a sandbox on this system (%s). Turn the "
            "sandbox off in Edit > Preferences > MaxFCAgent.")
PROXY = "/usr/bin/xdg-dbus-proxy"
KEYRING = "Its keyring is reachable through a filtered D-Bus proxy (org.freedesktop.secrets only)."
NO_PROXY = ("Antigravity cannot reach your keyring in the sandbox (xdg-dbus-proxy was not found), so it may not sign "
            "in. Install xdg-dbus-proxy, or turn the sandbox off in Edit > Preferences > MaxFCAgent.")
NO_BUS = ("Antigravity cannot reach your keyring in the sandbox (no session D-Bus was found), so it may not sign in. "
          "Turn the sandbox off in Edit > Preferences > MaxFCAgent if it does not.")
PROXY_FAILED = ("Cannot start the agent in its sandbox: xdg-dbus-proxy, which gives Antigravity its keyring, did not "
                "start (%s). Turn the sandbox off in Edit > Preferences > MaxFCAgent.")
ANTIGRAVITY_CLI = [".gemini/antigravity-cli/settings.json", ".gemini/antigravity-cli/mcp_config.json",
                   ".gemini/antigravity-cli/plugins", ".gemini/antigravity-cli/skills", ".gemini/antigravity-cli/mcp",
                   ".gemini/antigravity-cli/bin", ".gemini/antigravity-cli/builtin"]


class FakeProxy:
    """Stands in for the xdg-dbus-proxy process: ``ready`` writes the sync byte on its --fd, ``hang`` keeps that fd
    open without writing, else it exits at once (exit code 1) and its end closes."""

    def __init__(self, argv, mode, **kwargs):
        self.argv, self.kwargs, self.calls = argv, kwargs, []
        fd = int(argv[1].split("=", 1)[1])
        assert fd in kwargs["pass_fds"], (fd, kwargs)
        self.peer = os.dup(fd)  # the proxy's end, as the child would hold it
        self.returncode = None
        if mode == "ready":
            os.write(self.peer, b"x")
        elif mode == "exit":
            os.close(self.peer)
            self.peer, self.returncode = None, 1

    def poll(self):
        self.calls.append("poll")
        return self.returncode

    def wait(self, timeout=None):
        self.calls.append("wait")
        if self.returncode is None:
            raise subprocess.TimeoutExpired(self.argv, timeout)
        return self.returncode

    def kill(self):
        self.calls.append("kill")
        self.returncode = -9

    def close_peer(self):
        if self.peer is not None:
            os.close(self.peer)
            self.peer = None

    def parent_end_closed(self):
        """The parent's end of the socketpair is closed: reading the proxy's end gives EOF."""
        os.set_blocking(self.peer, False)
        try:
            return os.read(self.peer, 1) == b""
        except BlockingIOError:
            return False


class SandboxArgvTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(sandbox.os, "path", posixpath)  # bwrap's paths, on any system
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_minimal_sandbox_binds_only_the_cwd_writable(self):
        self.assertEqual(sandbox.sandbox_argv(AGENT, cwd="/p", bwrap=BWRAP),
                         HEAD + ["--bind", "/p", "/p", "--chdir", "/p", "--", *AGENT])

    def test_runtime_dir_is_hidden_then_the_bridge_folder_read_only_then_writable_then_read_only_then_masks(self):
        argv = sandbox.sandbox_argv(
            AGENT + ["--x"], cwd="/p", writable=["/h/.claude", "/p", "/extra"],
            readonly=["/h/.claude/settings.json", "/h/.claude/hooks"], hidden_dirs=["/h/.ssh", "/h/.aws"],
            hidden_files=["/h/.netrc"], runtime_dir="/run/user/1", bridge_dir="/run/user/1/maxfcagent", bwrap=BWRAP)
        self.assertEqual(argv, HEAD + [
            "--tmpfs", "/run/user/1", "--ro-bind", "/run/user/1/maxfcagent", "/run/user/1/maxfcagent",
            "--bind", "/p", "/p", "--bind", "/h/.claude", "/h/.claude", "--bind", "/extra", "/extra",
            "--ro-bind", "/h/.claude/settings.json", "/h/.claude/settings.json",
            "--ro-bind", "/h/.claude/hooks", "/h/.claude/hooks",
            "--tmpfs", "/h/.ssh", "--tmpfs", "/h/.aws", "--ro-bind", "/dev/null", "/h/.netrc",
            "--chdir", "/p", "--", *AGENT, "--x"])

    def test_folder_binds_go_parent_first_and_a_marked_folder_is_read_only(self):
        """S6 (odd/tasks/agent-config.md): a bind covers the ones before it, so a folder comes before those in it."""
        argv = sandbox.sandbox_argv(AGENT, cwd="/a/m/w", writable=["/a", "/h/.claude"], marked=["/a/m", "/a/m/w/r"],
                                    readonly=["/h/.claude/hooks"], bwrap=BWRAP)
        self.assertEqual(argv, HEAD + [
            "--bind", "/a", "/a", "--ro-bind", "/a/m", "/a/m", "--bind", "/a/m/w", "/a/m/w",
            "--bind", "/h/.claude", "/h/.claude", "--ro-bind", "/a/m/w/r", "/a/m/w/r",
            "--ro-bind", "/h/.claude/hooks", "/h/.claude/hooks", "--chdir", "/a/m/w", "--", *AGENT])

    def test_the_folders_down_to_a_marked_one_are_pinned_with_the_mode_they_had(self):
        """F1: a folder bound on itself cannot be renamed, so a mark below it keeps its path."""
        def binds(argv):
            return [(arg, argv[i + 1]) for i, arg in enumerate(argv) if i >= len(HEAD) and arg in ("--bind", "--ro-bind")]

        argv = sandbox.sandbox_argv(AGENT, cwd="/p", writable=["/p/a/m/x/w"], marked=["/p/a/m", "/p/a/m/x/w/b/n"],
                                    bwrap=BWRAP)
        self.assertEqual(binds(argv), [
            ("--bind", "/p"), ("--bind", "/p/a"), ("--ro-bind", "/p/a/m"), ("--bind", "/p/a/m/x/w"),
            ("--bind", "/p/a/m/x/w/b"), ("--ro-bind", "/p/a/m/x/w/b/n")])  # /p/a/m/x is read-only: not touched
        argv = sandbox.sandbox_argv(AGENT, cwd="/p", writable=["/p/x/w"], marked=["/p/x/w/m"], bwrap=BWRAP)
        self.assertEqual(binds(argv), [("--bind", "/p"), ("--bind", "/p/x"), ("--bind", "/p/x/w"),
                                       ("--ro-bind", "/p/x/w/m")])  # above an inner writable folder too
        argv = sandbox.sandbox_argv(AGENT, cwd="/p", writable=["/p/x/w"], marked=["/q/a/m"], bwrap=BWRAP)
        self.assertEqual(binds(argv), [("--bind", "/p"), ("--bind", "/p/x"), ("--bind", "/p/x/w"),
                                       ("--ro-bind", "/q/a/m")])  # else a link at /p/x/w to /q/a/m/sub lifts the mark
        argv = sandbox.sandbox_argv(AGENT, cwd="/p", writable=["/p/x/w"], bwrap=BWRAP)
        self.assertEqual(binds(argv), [("--bind", "/p"), ("--bind", "/p/x/w")])  # without a mark, as before

    def test_a_marked_folder_is_never_writable_nor_uncovers_a_private_mount(self):
        argv = sandbox.sandbox_argv(AGENT, cwd="/p", writable=["/p", "/x"], marked=["/p", "/x"], bwrap=BWRAP)
        self.assertEqual(argv, HEAD + ["--ro-bind", "/p", "/p", "--ro-bind", "/x", "/x", "--chdir", "/p", "--", *AGENT])
        # They hold /tmp or the runtime folder: left as they are.
        for marked in ("/", "/tmp", "/run", "/run/user/1"):  # nosec B108
            with self.subTest(marked):
                argv = sandbox.sandbox_argv(AGENT, cwd="/p", marked=[marked], runtime_dir="/run/user/1", bwrap=BWRAP)
                self.assertEqual(argv, HEAD + ["--tmpfs", "/run/user/1", "--bind", "/p", "/p", "--chdir", "/p", "--",
                                               *AGENT])
        argv = sandbox.sandbox_argv(AGENT, cwd="/tmp", marked=["/tmp"], bwrap=BWRAP)  # nosec B108
        self.assertEqual(argv, HEAD + ["--chdir", "/tmp", "--", *AGENT])  # nosec B108
        argv = sandbox.sandbox_argv(AGENT, cwd="/p", writable=["/run"], marked=["/run/user"],
                                    runtime_dir="/run/user/1", bwrap=BWRAP)
        self.assertIn(["--ro-bind", "/run/user", "/run/user"], [argv[i:i + 3] for i in range(len(argv))])

    def test_the_system_socket_list_leaves_dns_and_the_runtime_dir_alone(self):
        """/run/systemd/resolve (resolv.conf points there) and /run/user stay as they are; LXD and Incus are hidden."""
        self.assertEqual(sandbox.SYSTEM_SOCKET_DIRS,
                         ("/run/dbus", "/run/libvirt", "/run/podman", "/run/containerd", "/var/run/docker",
                          "/var/lib/lxd", "/var/snap/lxd/common/lxd", "/var/lib/incus", "/run/lxd", "/run/incus"))
        self.assertEqual(sandbox.SYSTEM_SOCKET_FILES,
                         ("/run/docker.sock", "/var/run/docker.sock", "/var/lib/lxd/unix.socket",
                          "/var/snap/lxd/common/lxd/unix.socket", "/var/lib/incus/unix.socket",
                          "/run/lxd/unix.socket", "/run/incus/unix.socket"))

    def test_the_network_is_shared(self):
        self.assertNotIn("--unshare-net", sandbox.sandbox_argv(AGENT, cwd="/p", bwrap=BWRAP))
        self.assertNotIn("--unshare-all", sandbox.sandbox_argv(AGENT, cwd="/p", bwrap=BWRAP))


class HomeFixture(unittest.TestCase):
    TEMP = None  # the system temp folder the fixture's root goes in; None: tempfile's default

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-sandbox-", dir=self.TEMP))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = self.mkdir("home")
        self.project = self.mkdir("project")
        self.runtime = self.mkdir("run")
        self.bridge_dir = self.mkdir("run", "maxfcagent")
        self.bridge_file = os.path.join(self.bridge_dir, "bridge.json")
        with open(self.bridge_file, "w") as fh:
            fh.write('{"port": 1}')
        self.environ = {"HOME": self.home, "XDG_RUNTIME_DIR": self.runtime, "PATH": "/usr/bin:/bin"}
        # the real /run/dbus, /run/libvirt... are left out of the argv unless a test points these at its own folders
        for name in ("SYSTEM_SOCKET_DIRS", "SYSTEM_SOCKET_FILES"):
            patch = mock.patch.object(sandbox, name, ())
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(sandbox, "_PREFLIGHT_PASSED", set())  # each test starts unchecked
        patch.start()
        self.addCleanup(patch.stop)
        self.preflights = []

    def passing_preflight(self, argv, **kwargs):
        self.preflights.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "", "")

    def mkdir(self, *parts):
        path = os.path.normpath(os.path.join(self.root, *parts))
        os.makedirs(path, exist_ok=True)
        return path

    def home_path(self, rel):
        return os.path.normpath(os.path.join(self.home, rel))

    def touch(self, *parts):
        path = os.path.normpath(os.path.join(self.root, *parts))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path

    def launch(self, provider_id="claude", enabled=True, allowed=(), platform="linux", which=None, run=None,
               cwd=None, popen=None, **kwargs):
        """``sandbox.prepare``'s whole answer: ``(argv, line, stop)``; a ``stop`` left is called at cleanup."""
        which = which or (lambda name: BWRAP if name == "bwrap" else None)
        result = sandbox.prepare(AGENT, cwd or self.project, self.bridge_file, provider_id, enabled=enabled,
                                 allowed=allowed, platform=platform, which=which, environ=self.environ,
                                 run=run or self.passing_preflight, popen=popen or self.unexpected_popen, **kwargs)
        self.assertEqual(len(result), 3)
        if result[2] is not None:
            self.addCleanup(result[2])
        return result

    def prepare(self, *args, **kwargs):
        """The argv and line of ``launch``, which starts no proxy."""
        argv, line, stop = self.launch(*args, **kwargs)
        self.assertIsNone(stop)
        return argv, line

    def unexpected_popen(self, argv, **kwargs):
        raise AssertionError("no process expected: %r" % (argv,))

    def socket_file(self, *parts):
        """A Unix socket bound at the fixture path ``parts`` (closed at cleanup; the file stays)."""
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        server.listen(1)
        self.addCleanup(server.close)
        return path


class PrepareTests(HomeFixture):
    def test_off_linux_the_agent_starts_as_it_is_and_the_line_says_there_is_no_sandbox(self):
        for platform in ("darwin", "win32"):
            with self.subTest(platform):
                self.assertEqual(self.prepare(platform=platform), (AGENT, NO_SANDBOX))
                self.assertEqual(self.prepare(platform=platform, which=lambda name: None), (AGENT, NO_SANDBOX))

    def test_turned_off_on_linux_starts_unsandboxed_and_says_so(self):
        self.assertEqual(self.prepare(enabled=False, which=lambda name: None), (AGENT, OFF))

    def test_without_bwrap_nothing_starts(self):
        with self.assertRaises(ChatError) as caught:
            self.prepare(which=lambda name: None)
        self.assertEqual(str(caught.exception), MISSING)

    def test_a_bare_home_gets_the_runtime_dir_hidden_the_bridge_readable_and_the_project_writable(self):
        argv, note = self.prepare("custom")  # custom: no state folders are created
        self.assertEqual(argv, HEAD + [
            "--tmpfs", self.runtime, "--ro-bind", self.bridge_dir, self.bridge_dir,
            "--bind", self.project, self.project, "--chdir", self.project, "--", *AGENT])
        self.assertEqual(note, "The agent runs in a sandbox (bwrap): it can write only in %s, in its own settings "
                               "folders and in a private /tmp." % self.project)

    def test_existing_allowed_folders_are_writable_and_named_in_the_line(self):
        allowed = self.mkdir("allowed")
        argv, note = self.prepare("custom", allowed=[allowed, os.path.join(self.root, "gone"), "relative/x", allowed])
        self.assertEqual(argv[argv.index("--chdir") - 6:argv.index("--chdir")],
                         ["--bind", self.project, self.project, "--bind", allowed, allowed])
        self.assertIn("only in %s, %s, in its own" % (self.project, allowed), note)

    def test_each_provider_gets_its_own_existing_state_paths(self):
        state = {rel: (self.touch("home", rel) if rel.endswith(".json") else self.mkdir("home", rel))
                 for rel in (".claude", ".claude.json", ".cache/claude", ".cache/claude-cli-nodejs",
                             ".local/share/claude", ".npm", ".codex", ".gemini", ".cache/antigravity")}
        # ~/.claude.json is not among them: Claude's atomic write needs a temporary file in the home folder itself
        expected = {
            "claude": [".claude", ".cache/claude", ".cache/claude-cli-nodejs", ".local/share/claude", ".npm"],
            "codex": [".codex", ".npm"],
            "gemini": [".gemini", ".npm"],
            "antigravity": [".gemini", ".cache/antigravity", ".npm"],
            "custom": [".claude", ".cache/claude", ".cache/claude-cli-nodejs", ".local/share/claude", ".npm",
                       ".codex", ".gemini", ".cache/antigravity"],
            None: [".claude", ".cache/claude", ".cache/claude-cli-nodejs", ".local/share/claude", ".npm", ".codex",
                   ".gemini", ".cache/antigravity"],
        }
        for provider_id, rels in expected.items():
            with self.subTest(provider_id):
                argv, _ = self.prepare(provider_id)
                binds = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--bind"]
                self.assertEqual(binds, [self.project] + [state[rel] for rel in rels])

    def test_a_first_run_gets_its_missing_state_folders_created_and_bound(self):
        """The home is read-only inside, so an agent that never ran (no ~/.claude, no ~/.npm for npx) could not create
        them there: they are created first, private, and bound like existing ones."""
        argv, _ = self.prepare("claude")
        state = [self.home_path(rel) for rel in sandbox.STATE_PATHS["claude"]]
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "--bind"], [self.project] + state)
        for path in () if WINDOWS else state:  # it has no such modes
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o700, path)

    def test_a_custom_command_creates_no_state_folders(self):
        """Its agent is unknown: only the state folders that already exist are bound."""
        self.mkdir("home", ".claude")
        argv, _ = self.prepare("custom")
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "--bind"],
                         [self.project, os.path.join(self.home, ".claude")])
        self.assertFalse(os.path.exists(os.path.join(self.home, ".npm")))

    def test_existing_credential_folders_are_emptied_and_files_blanked_last(self):
        """Each one made with its real kind (browser profiles are folders, the X cookie a file) is hidden."""
        dirs = [".ssh", ".gnupg", ".aws", ".config/gcloud", ".azure", ".config/gh", ".kube", ".docker",
                ".local/share/keyrings", ".password-store", ".mozilla", ".thunderbird", ".config/google-chrome",
                ".config/chromium", ".config/BraveSoftware", ".var/app/org.mozilla.firefox",
                ".var/app/org.mozilla.Thunderbird", ".var/app/com.google.Chrome", ".var/app/org.chromium.Chromium",
                ".var/app/com.brave.Browser"]
        for rel in dirs:
            self.mkdir("home", rel)
        self.mkdir("home", ".var", "app", "org.freecad.FreeCAD")  # other Flatpak apps stay visible
        files = [self.touch("home", rel) for rel in (".netrc", ".git-credentials", ".npmrc", ".pypirc", ".Xauthority")]
        argv, _ = self.prepare("custom")
        tail = argv[argv.index("--bind") + 3:argv.index("--chdir")]
        self.assertEqual(tail, [arg for rel in dirs for arg in ("--tmpfs", self.home_path(rel))]
                         + [arg for path in files for arg in ("--ro-bind", "/dev/null", path)])

    def test_the_x_authority_file_the_environment_names_is_blanked(self):
        """$XAUTHORITY, often in the runtime folder; once when it is ~/.Xauthority; not when missing, a folder or
        relative."""
        cookie = self.touch("run", "xauth_test")
        for value, expected in ((cookie, [cookie]), (os.path.join(self.root, "gone"), []),
                                (self.mkdir("xauth-dir"), []), ("relative/xauth", [])):
            with self.subTest(value):
                self.environ["XAUTHORITY"] = value
                argv, _ = self.prepare("custom")
                self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "/dev/null"], expected)
        home_cookie = self.touch("home", ".Xauthority")
        self.environ["XAUTHORITY"] = home_cookie
        argv, _ = self.prepare("custom")
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "/dev/null"], [home_cookie])

    def test_each_provider_gets_its_existing_settings_bound_read_only_over_its_state(self):
        """Settings, hooks, plugins and instructions inside the writable state folders are bound read-only after them;
        logins and sessions stay writable."""
        rels = {
            "claude": [".claude/settings.json", ".claude/settings.local.json", ".claude/hooks", ".claude/plugins",
                       ".claude/agents", ".claude/commands", ".claude/skills", ".claude/output-styles",
                       ".claude/CLAUDE.md"],
            "codex": [".codex/config.toml", ".codex/hooks.json", ".codex/plugins", ".codex/packages", ".codex/rules",
                      ".codex/AGENTS.md"],
            "gemini": [".gemini/settings.json", ".gemini/settings.json.bak", ".gemini/config", ".gemini/extensions",
                       ".gemini/commands", ".gemini/GEMINI.md"] + ANTIGRAVITY_CLI,
        }
        for rel in (rel for group in rels.values() for rel in group):
            if os.path.splitext(rel)[1] or rel.endswith(".bak"):
                self.touch("home", rel)
            else:
                self.mkdir("home", rel)
        for rel in (".claude/.credentials.json", ".claude/projects/s.jsonl", ".codex/auth.json",
                    ".codex/sessions/s.jsonl", ".gemini/oauth_creds.json", ".gemini/tmp/s.json",
                    ".gemini/antigravity-cli/brain/b.json", ".gemini/antigravity-cli/conversations/c.json",
                    ".gemini/antigravity-cli/state.db", ".gemini/antigravity-cli/log/l.txt"):
            self.touch("home", rel)
        expected = {"claude": rels["claude"], "codex": rels["codex"], "gemini": rels["gemini"],
                    "antigravity": rels["gemini"], "custom": rels["claude"] + rels["codex"] + rels["gemini"],
                    None: rels["claude"] + rels["codex"] + rels["gemini"]}
        for provider_id, want in expected.items():
            with self.subTest(provider_id):
                argv, _, _ = self.launch(provider_id)  # no xdg-dbus-proxy: Antigravity starts no proxy
                last_bind = max(i for i, arg in enumerate(argv) if arg == "--bind")
                self.assertEqual(argv[last_bind + 3:argv.index("--chdir")],
                                 [arg for rel in want for arg in ("--ro-bind", self.home_path(rel), self.home_path(rel))])

    def test_missing_settings_are_neither_created_nor_bound(self):
        argv, _ = self.prepare("claude")
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, ".claude"))), [])
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "--ro-bind" and i >= len(HEAD)],
                         [self.bridge_dir])

    def test_a_credential_path_of_the_wrong_kind_or_missing_is_left_alone(self):
        self.touch("home", ".ssh")  # a file where a folder is expected
        self.mkdir("home", ".netrc")  # a folder where a file is expected
        argv, _ = self.prepare()
        self.assertNotIn(os.path.join(self.home, ".ssh"), argv)
        self.assertNotIn(os.path.join(self.home, ".netrc"), argv)

    def test_symbolic_links_are_resolved_so_the_real_folder_is_hidden(self):
        real = self.mkdir("elsewhere", "ssh")
        os.symlink(real, os.path.join(self.home, ".ssh"))
        argv, _ = self.prepare()
        self.assertIn(real, argv)
        self.assertEqual(argv[argv.index(real) - 1], "--tmpfs")

    def test_a_symlinked_cwd_is_bound_by_its_real_path(self):
        """bwrap cannot mount on a symbolic link: the project folder is bound and entered by its real path."""
        real = self.mkdir("real")
        link = os.path.join(self.home, "projlink")
        os.symlink(real, link)
        argv, note = self.prepare("custom", cwd=link)
        self.assertIn(["--bind", real, real], [argv[i:i + 3] for i in range(len(argv))])
        self.assertEqual(argv[argv.index("--chdir") + 1], real)
        self.assertNotIn(link, argv)
        self.assertIn("only in %s, in its own" % real, note)

    @unittest.skipIf(WINDOWS, NO_SOCKETS)
    def test_existing_system_daemon_sockets_are_hidden_once_each(self):
        """The system D-Bus, libvirt, podman, containerd and docker sockets: their folders emptied, the docker socket
        file blanked; missing ones, and a symbolic link to one already listed, are skipped."""
        dbus, libvirt = self.mkdir("sys", "dbus"), self.mkdir("sys", "libvirt")
        os.symlink(dbus, os.path.join(self.root, "sys", "dbus-link"))
        docker = self.socket_file("sys", "docker.sock")
        os.symlink(docker, os.path.join(self.root, "sys", "docker-link.sock"))
        self.touch("sys", "plain.sock")  # a regular file is not a socket
        sys_path = lambda name: os.path.join(self.root, "sys", name)  # noqa: E731
        with mock.patch.object(sandbox, "SYSTEM_SOCKET_DIRS", (sys_path("dbus"), sys_path("gone"), sys_path("libvirt"),
                                                                sys_path("dbus-link"))), \
                mock.patch.object(sandbox, "SYSTEM_SOCKET_FILES", (sys_path("docker.sock"), sys_path("docker-link.sock"),
                                                                 sys_path("plain.sock"), sys_path("gone.sock"))):
            argv, _ = self.prepare("custom")
        tail = argv[argv.index("--bind") + 3:argv.index("--chdir")]
        self.assertEqual(tail, ["--tmpfs", dbus, "--tmpfs", libvirt, "--ro-bind", "/dev/null", docker])

    def test_a_project_folder_that_is_the_home_or_above_it_is_refused(self):
        """The project folder is bound writable: the home folder (or /) would let the agent write anywhere in it."""
        link = os.path.join(self.root, "home-link")
        os.symlink(self.home, link)
        top = os.path.join(os.path.splitdrive(self.root)[0], os.sep)
        for cwd in (self.home, self.home + "/", link, self.root, top):
            with self.subTest(cwd), self.assertRaises(ChatError) as caught:
                self.prepare(cwd=cwd)
            self.assertEqual(str(caught.exception), HOME_REFUSED)
        self.assertEqual(self.preflights, [])
        self.assertEqual(os.listdir(self.home), [], "no state folder is made")

    def test_a_folder_inside_the_home_still_starts(self):
        inside = self.mkdir("home", "projects", "plate")
        argv, _ = self.prepare("custom", cwd=inside)
        self.assertEqual(argv[argv.index("--chdir") + 1], inside)

    def test_with_the_sandbox_off_the_home_folder_still_starts(self):
        self.assertEqual(self.prepare(enabled=False, cwd=self.home), (AGENT, OFF))

    def test_an_allowed_folder_that_is_the_home_or_above_it_is_not_bound_nor_named(self):
        allowed = self.mkdir("allowed")
        argv, note = self.prepare("custom", allowed=[self.home, self.root, allowed])
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "--bind"], [self.project, allowed])
        self.assertIn("only in %s, %s, in its own" % (self.project, allowed), note)

    def folder_binds(self, argv):
        """``(option, folder)`` of the folder binds, in order, without the bridge's."""
        return [(arg, argv[i + 1]) for i, arg in enumerate(argv)
                if arg in ("--bind", "--ro-bind") and i >= len(HEAD) and argv[i + 1] != self.bridge_dir]

    @unittest.skipIf(WINDOWS, NO_DRIVES)
    def test_marked_folders_are_bound_read_only_and_not_named(self):
        """S6: inside a writable folder, around one, and in both lists (read-only wins)."""
        inner, library, mine = self.mkdir("project", "inner"), self.mkdir("library"), self.mkdir("library", "mine")
        both = self.mkdir("both")
        argv, note = self.prepare("custom", allowed=[mine, both],
                                  read_only=[inner, library, both, os.path.join(self.root, "gone"), "relative/x"])
        self.assertEqual(self.folder_binds(argv), [
            ("--bind", self.project), ("--ro-bind", library), ("--bind", mine), ("--ro-bind", inner),
            ("--ro-bind", both)])
        self.assertEqual(note, "The agent runs in a sandbox (bwrap): it can write only in %s, %s, in its own settings "
                               "folders and in a private /tmp." % (self.project, mine))

    @unittest.skipIf(WINDOWS, NO_DRIVES)
    def test_a_marked_session_folder_is_read_only_and_the_line_names_no_folder(self):
        """S6 (L12): marked itself, or below a marked folder; an allowed folder in between lifts the mark."""
        below = self.mkdir("project", "sub")
        for cwd in (self.project, below):
            with self.subTest(cwd):
                argv, note = self.prepare("custom", cwd=cwd, read_only=[self.project])
                self.assertEqual(dict(map(reversed, self.folder_binds(argv))),
                                 {self.project: "--ro-bind", cwd: "--ro-bind"})
                self.assertEqual(argv[argv.index("--chdir") + 1], cwd)
                self.assertEqual(note, "The agent runs in a sandbox (bwrap): it can write only in its own settings "
                                       "folders and in a private /tmp.")
        argv, _ = self.prepare("custom", cwd=self.mkdir("project", "sub", "deep"), allowed=[below],
                               read_only=[self.project])
        self.assertEqual(self.folder_binds(argv), [("--ro-bind", self.project), ("--bind", below),
                                                   ("--bind", os.path.join(below, "deep"))])

    @unittest.skipIf(WINDOWS, NO_DRIVES)
    def test_a_mark_that_cannot_be_bound_in_a_writable_folder_is_named(self):
        """(b): it does not exist or cannot be examined when the chat starts."""
        gone, state = os.path.join(self.project, "x", "gone"), self.mkdir("home", ".claude")
        in_state = os.path.join(state, "gone")
        marked = self.mkdir("project", "marked")
        others = [os.path.join(self.root, "gone"), os.path.join(marked, "gone"), "relative/gone", marked]
        argv, note = self.prepare("custom", read_only=[gone, *others, in_state])
        self.assertNotIn(gone, argv)
        self.assertTrue(note.endswith(" in a private /tmp. These read-only folders were not found or cannot be examined, "
                                      "so the agent may write there until the next New chat: %s, %s." % (gone, in_state)),
                        note)
        self.assertNotIn("until the next New chat", self.prepare("custom", read_only=others)[1])

    @unittest.skipIf(WINDOWS, NO_DRIVES)
    def test_the_settings_and_the_hidden_paths_come_after_a_marked_folder(self):
        settings, ssh = self.touch("home", ".claude", "settings.json"), self.mkdir("home", ".ssh")
        state = os.path.join(self.home, ".claude")
        projects = self.mkdir("home", ".claude", "projects")
        argv, _ = self.prepare("custom", read_only=[self.home, projects])
        self.assertEqual(self.folder_binds(argv), [("--bind", self.project), ("--ro-bind", self.home),
                                                   ("--bind", state), ("--ro-bind", projects), ("--ro-bind", settings)])
        self.assertGreater(argv.index(ssh), argv.index(settings))
        argv, _ = self.prepare("custom", read_only=[state])
        self.assertIn(("--ro-bind", state), self.folder_binds(argv))
        self.assertNotIn(("--bind", state), self.folder_binds(argv))

    def test_bwrap_is_checked_once_with_a_user_namespace_before_starting(self):
        self.prepare()
        self.assertEqual(len(self.preflights), 1)
        argv, kwargs = self.preflights[0]
        self.assertEqual(argv, [BWRAP, "--ro-bind", "/", "/", "--unshare-user", "--", "true"])
        self.assertTrue(kwargs.get("timeout"))
        self.assertEqual((kwargs.get("capture_output"), kwargs.get("text")), (True, True))

    def test_a_passing_preflight_is_not_repeated_for_the_same_bwrap(self):
        """Once per process and bwrap path: a second chat does not run bwrap again on the GUI thread."""
        self.prepare()
        self.prepare("custom")
        self.assertEqual([argv[0] for argv, _ in self.preflights], [BWRAP])
        self.prepare(which=lambda name: "/opt/bwrap")
        self.assertEqual([argv[0] for argv, _ in self.preflights], [BWRAP, "/opt/bwrap"])

    def test_a_failing_preflight_is_checked_again_next_time(self):
        def failing(argv, **kwargs):
            self.preflights.append((argv, kwargs))
            return subprocess.CompletedProcess(argv, 1, "", "bwrap: setting up uid map: Permission denied\n")

        for _ in range(2):
            with self.assertRaises(ChatError):
                self.prepare(run=failing)
        self.prepare()
        self.prepare()
        self.assertEqual(len(self.preflights), 3)

    def test_a_bwrap_that_cannot_make_its_sandbox_stops_the_start_with_its_first_error_line(self):
        def failing(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, "", "bwrap: setting up uid map: Permission denied\nmore\n")

        with self.assertRaises(ChatError) as caught:
            self.prepare("custom", run=failing)
        self.assertEqual(str(caught.exception), UNUSABLE % "bwrap: setting up uid map: Permission denied")

    def test_a_preflight_that_times_out_or_cannot_run_stops_the_start(self):
        def timing_out(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

        def silent(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 3, "", "")

        def missing(argv, **kwargs):
            raise FileNotFoundError(2, "No such file or directory", argv[0])

        for runner, detail in ((timing_out, "timed out after 10 seconds"), (silent, "exit code 3"),
                               (missing, "[Errno 2] No such file or directory: '%s'" % BWRAP)):
            with self.subTest(detail), self.assertRaises(ChatError) as caught:
                self.prepare("custom", run=runner)
            self.assertEqual(str(caught.exception), UNUSABLE % detail)

    def test_without_a_runtime_dir_only_the_bridge_folder_is_bound(self):
        del self.environ["XDG_RUNTIME_DIR"]
        argv, _ = self.prepare()
        self.assertEqual(argv[len(HEAD):len(HEAD) + 3], ["--ro-bind", self.bridge_dir, self.bridge_dir])
        self.assertNotIn(self.runtime, argv)


@unittest.skipIf(WINDOWS, NO_SOCKETS)
class KeyringProxyTests(HomeFixture):
    """S2 (odd/tasks/antigravity-keyring.md): Antigravity alone reaches the keyring through a filtered D-Bus proxy
    started outside the sandbox; its socket is bound at $XDG_RUNTIME_DIR/bus inside."""

    def setUp(self):
        super().setUp()
        self.session_bus = self.socket_file("session", "bus")
        self.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + self.session_bus
        self.proxies = []
        self.mode = "ready"
        self.tools = {"bwrap": BWRAP, "xdg-dbus-proxy": PROXY}
        self.pairs = []  # every socketpair the start made
        real_socketpair = socket.socketpair

        def socketpair(*args):
            self.pairs.append(real_socketpair(*args))
            return self.pairs[-1]

        patch = mock.patch.object(sandbox.socket, "socketpair", socketpair)
        patch.start()
        self.addCleanup(patch.stop)

    def assert_sockets_closed(self):
        self.assertTrue(self.pairs)
        self.assertEqual([sock.fileno() for pair in self.pairs for sock in pair], [-1] * 2 * len(self.pairs))

    def popen(self, argv, **kwargs):
        proxy = FakeProxy(argv, self.mode, **kwargs)
        self.addCleanup(proxy.close_peer)
        self.proxies.append(proxy)
        return proxy

    def start(self, provider_id="antigravity", **kwargs):
        return self.launch(provider_id, which=self.tools.get, popen=self.popen, **kwargs)

    def bus_binds(self, argv):
        return [argv[i:i + 3] for i, arg in enumerate(argv) if arg == "--ro-bind" and argv[i + 2].endswith("/bus")]

    def private_folders(self):
        return [name for name in os.listdir(self.runtime) if name not in ("maxfcagent", "bus")]

    def test_antigravity_gets_the_proxy_socket_at_the_runtime_bus_after_the_runtime_tmpfs(self):
        argv, line, stop = self.start()
        folders = self.private_folders()
        self.assertEqual(len(folders), 1)
        folder = os.path.join(self.runtime, folders[0])
        self.assertTrue(folders[0].startswith("maxfcagent-dbus-"), folders)
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        socket_path = os.path.join(folder, "bus")
        [proxy] = self.proxies
        self.assertEqual(proxy.argv, [PROXY, proxy.argv[1], "unix:path=" + self.session_bus, socket_path, "--filter",
                                      "--talk=org.freedesktop.secrets"])
        self.assertRegex(proxy.argv[1], r"^--fd=\d+$")
        self.assertEqual(argv[len(HEAD):len(HEAD) + 8], [
            "--tmpfs", self.runtime, "--ro-bind", self.bridge_dir, self.bridge_dir,
            "--ro-bind", socket_path, os.path.join(self.runtime, "bus")])
        self.assertEqual(self.bus_binds(argv), [["--ro-bind", socket_path, os.path.join(self.runtime, "bus")]])
        self.assertTrue(line.endswith(" in a private /tmp. " + KEYRING), line)
        self.assertTrue(callable(stop))

    def test_the_stop_closes_the_proxy_fd_waits_for_it_and_removes_its_folder(self):
        _, _, stop = self.start()
        [proxy] = self.proxies
        self.assertFalse(proxy.parent_end_closed(), "the proxy runs while the session does")
        proxy.returncode = 0  # it exits once its --fd closes
        stop()
        self.assertTrue(proxy.parent_end_closed())
        self.assertIn("wait", proxy.calls)
        self.assertEqual(self.private_folders(), [])
        stop()  # a second call changes nothing
        self.assertEqual(self.private_folders(), [])

    def test_a_proxy_that_does_not_exit_after_its_fd_closes_is_killed(self):
        _, _, stop = self.start()
        [proxy] = self.proxies
        stop()
        self.assertEqual(proxy.calls[-2:], ["kill", "wait"])
        self.assertEqual(self.private_folders(), [])

    def test_without_dbus_session_bus_address_the_runtime_bus_socket_is_used(self):
        del self.environ["DBUS_SESSION_BUS_ADDRESS"]
        bus = self.socket_file("run", "bus")
        self.start()
        self.assertEqual(self.proxies[0].argv[2], "unix:path=" + bus)

    def test_a_stale_unix_path_address_falls_back_to_the_runtime_bus_or_to_no_bus(self):
        """R4: DBUS_SESSION_BUS_ADDRESS left from an ended session names a path that is no socket."""
        for address in ("unix:path=%s/gone" % self.root, "unix:path=%s/gone,guid=0123abcd" % self.root,
                        "unix:guid=0123abcd,path=" + self.touch("session", "file")):
            with self.subTest(address):
                self.environ["DBUS_SESSION_BUS_ADDRESS"] = address
                argv, line, stop = self.start()
                self.assertEqual((self.bus_binds(argv), stop, self.proxies), ([], None, []))
                self.assertTrue(line.endswith(" in a private /tmp. " + NO_BUS), line)
        bus = self.socket_file("run", "bus")
        self.start()
        self.assertEqual(self.proxies[0].argv[2], "unix:path=" + bus)

    def test_a_live_unix_path_or_another_transport_is_passed_through_unchecked(self):
        for address in ("unix:path=%s,guid=0123abcd" % self.session_bus, "unix:abstract=/tmp/dbus-x,guid=0123abcd",
                        "tcp:host=127.0.0.1,port=1"):
            with self.subTest(address):
                self.proxies.clear()
                self.environ["DBUS_SESSION_BUS_ADDRESS"] = address
                self.start()
                self.assertEqual(self.proxies[0].argv[2], address)

    def test_empty_leftover_proxy_folders_are_removed_at_the_start(self):
        """R3-002: a crash leaves the proxy's folder empty; only empty maxfcagent-dbus-* folders go, and (S4,
        odd/tasks/followups-3.md) only those older than 30 seconds: a younger one may be another FreeCAD's proxy
        folder in the instant before its proxy binds."""
        old = self.mkdir("run", "maxfcagent-dbus-old")
        young = self.mkdir("run", "maxfcagent-dbus-young")
        future = self.mkdir("run", "maxfcagent-dbus-future")
        live = self.touch("run", "maxfcagent-dbus-live", "bus")
        other = self.mkdir("run", "maxfcagent-other")
        named = self.touch("run", "maxfcagent-dbus-file")
        target = self.mkdir("run", "link-target")
        link = os.path.join(os.path.dirname(target), "maxfcagent-dbus-link")
        os.symlink(target, link)
        now = time.time()
        for path in (old, live, other, named, target):
            os.utime(path, (now - 31, now - 31))
        os.utime(link, (now - 31, now - 31), follow_symlinks=False)
        os.utime(young, (now - 1, now - 1))  # R3-005: far from the 30 s line, even on a slow machine
        os.utime(future, (now + 3600, now + 3600))  # a clock set back: not old
        self.start()
        self.assertFalse(os.path.exists(old))
        for path in (young, future, live, other, named, target):
            self.assertTrue(os.path.exists(path), path)
        self.assertTrue(os.path.islink(link), "an old link to an old empty folder is kept")
        kept = ("maxfcagent-dbus-young", "maxfcagent-dbus-future", "maxfcagent-dbus-live", "maxfcagent-other",
                "maxfcagent-dbus-file", "maxfcagent-dbus-link", "link-target")
        self.assertEqual(len([name for name in self.private_folders() if name not in kept]), 1)

    def test_unix_path_unescapes_a_percent_escaped_path_and_leaves_a_list_of_addresses_alone(self):
        """R3-005: a %-escaped path is the socket's real path; a list of addresses has no single path (None), so the
        address is passed through unchecked."""
        self.assertEqual(sandbox._unix_path("unix:path=/tmp/a%20b/bus"), "/tmp/a b/bus")  # nosec B108
        self.assertIsNone(sandbox._unix_path("unix:path=/a;unix:path=/b"))
        self.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/a;unix:path=/b"
        self.start()
        self.assertEqual(self.proxies[0].argv[2], "unix:path=/a;unix:path=/b")

    def test_without_xdg_dbus_proxy_antigravity_starts_as_before_and_the_line_says_why(self):
        del self.tools["xdg-dbus-proxy"]
        argv, line, stop = self.start()
        self.assertEqual((self.bus_binds(argv), stop, self.proxies, self.private_folders()), ([], None, [], []))
        self.assertEqual(argv, self.launch("antigravity")[0])
        self.assertTrue(line.endswith(" in a private /tmp. " + NO_PROXY), line)

    def test_without_a_session_bus_antigravity_starts_as_before_and_the_line_says_why(self):
        del self.environ["DBUS_SESSION_BUS_ADDRESS"]
        self.touch("run", "bus")  # a regular file is not the bus
        for runtime in (self.runtime, None):
            with self.subTest(runtime=runtime):
                if runtime is None:  # no $XDG_RUNTIME_DIR: no place for the bus inside either
                    self.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/1000/bus"
                    del self.environ["XDG_RUNTIME_DIR"]
                argv, line, stop = self.start()
                self.assertEqual((self.bus_binds(argv), stop, self.proxies), ([], None, []))
                self.assertTrue(line.endswith(" in a private /tmp. " + NO_BUS), line)

    def test_a_proxy_that_is_not_ready_in_time_stops_the_start_and_leaves_nothing(self):
        self.mode = "hang"
        with mock.patch.object(sandbox, "PROXY_TIMEOUT", 1), self.assertRaises(ChatError) as caught:
            self.start()
        self.assertEqual(str(caught.exception), PROXY_FAILED % "timed out after 1 seconds")
        self.assertIn("kill", self.proxies[0].calls)
        self.assertEqual(self.private_folders(), [])
        self.assert_sockets_closed()

    def test_a_proxy_that_exits_or_cannot_run_stops_the_start_and_leaves_nothing(self):
        self.mode = "exit"
        with self.assertRaises(ChatError) as caught:
            self.start()
        self.assertEqual(str(caught.exception), PROXY_FAILED % "exit code 1")
        self.assertEqual(self.private_folders(), [])
        self.assert_sockets_closed()

        def missing(argv, **kwargs):
            raise FileNotFoundError(2, "No such file or directory", argv[0])

        with self.assertRaises(ChatError) as caught:
            self.launch("antigravity", which=self.tools.get, popen=missing)
        self.assertEqual(str(caught.exception),
                         PROXY_FAILED % "[Errno 2] No such file or directory: '%s'" % PROXY)
        self.assertEqual(self.private_folders(), [])
        self.assert_sockets_closed()

    def test_any_failure_to_make_the_socketpair_or_run_the_proxy_stops_the_start_and_leaves_nothing(self):
        """R3-001: not only OSError; the socketpair is made inside the guarded part too."""
        def invalid(argv, **kwargs):
            raise ValueError("bad argument")

        with self.assertRaises(ChatError) as caught:
            self.launch("antigravity", which=self.tools.get, popen=invalid)
        self.assertEqual(str(caught.exception), PROXY_FAILED % "bad argument")
        self.assertEqual(self.private_folders(), [])
        self.assert_sockets_closed()

        def no_sockets(*args):
            raise OSError(24, "Too many open files")

        with mock.patch.object(sandbox.socket, "socketpair", no_sockets), self.assertRaises(ChatError) as caught:
            self.start()
        self.assertEqual(str(caught.exception), PROXY_FAILED % "[Errno 24] Too many open files")
        self.assertEqual((self.private_folders(), self.proxies), ([], []))

    def test_no_other_provider_gets_the_proxy_or_the_bus(self):
        self.socket_file("run", "bus")
        for provider_id in ("claude", "codex", "gemini", "custom", None):
            with self.subTest(provider_id):
                argv, line, stop = self.start(provider_id)
                self.assertEqual((self.bus_binds(argv), stop, self.proxies, self.private_folders()), ([], None, [], []))
                self.assertNotIn("keyring", line)

    def test_off_linux_or_with_the_sandbox_off_antigravity_starts_no_proxy(self):
        self.assertEqual(self.start(platform="darwin"), (AGENT, NO_SANDBOX, None))
        self.assertEqual(self.start(enabled=False), (AGENT, OFF, None))
        self.assertEqual(self.proxies, [])


class PreferenceTests(unittest.TestCase):
    def freecad(self, bools):
        sets = []
        params = types.SimpleNamespace(GetBool=lambda key, default: bools.get(key, default),
                                       SetBool=lambda key, value: sets.append((key, value)))
        groups = []
        freecad = types.SimpleNamespace(ParamGet=lambda path: groups.append(path) or params)
        return mock.patch.dict(sys.modules, {"FreeCAD": freecad}), groups, sets

    def test_the_sandbox_is_on_unless_the_preference_turns_it_off(self):
        for bools, expected in (({}, True), ({"AgentSandbox": False}, False), ({"AgentSandbox": True}, True)):
            patch, groups, _ = self.freecad(bools)
            with self.subTest(bools), patch:
                self.assertIs(sandbox.enabled(), expected)
                self.assertEqual(groups, [GROUP])

    def test_set_enabled_writes_the_bool(self):
        patch, groups, sets = self.freecad({})
        with patch:
            sandbox.set_enabled(False)
        self.assertEqual((groups, sets), ([GROUP], [("AgentSandbox", False)]))

    def test_the_chat_passes_both_folder_lists(self):
        """S6: the sandbox gets the folders the preferences allow and the ones they mark read-only."""
        strings = {"AllowedFolders": "/data/a", "ReadOnlyFolders": "/data/b"}
        params = types.SimpleNamespace(GetBool=lambda key, default: default,
                                       GetString=lambda key, default: strings.get(key, default))
        with mock.patch.dict(sys.modules, {"FreeCAD": types.SimpleNamespace(ParamGet=lambda path: params)}), \
                mock.patch.object(sandbox, "prepare") as prepare:
            sandbox.for_chat(AGENT, "/p", "/run/b.json", "claude")
        prepare.assert_called_once_with(AGENT, "/p", "/run/b.json", "claude", enabled=True, allowed=["/data/a"],
                                        read_only=["/data/b"])


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bwrap"), "needs Linux and bwrap")
class RealBwrapTests(HomeFixture):
    """The argv prepare builds, run by the real bwrap on temporary folders only. They live in /var/tmp: the sandbox
    gives /tmp a private tmpfs, where writes would succeed and vanish."""

    TEMP = "/var/tmp"  # nosec B108

    def run_inside(self, script, allowed=(), cwd=None, provider_id="claude", popen=None, **kwargs):
        """``script`` (or an argv) run in the sandbox with the chat's environment (no DBUS_SESSION_BUS_ADDRESS);
        the decision's argv and stop are kept in ``self.argv`` and ``self.stop``."""
        self.environ["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
        cwd = cwd or self.project
        try:
            self.argv, _, self.stop = sandbox.prepare(
                ["/bin/sh", "-c", script] if isinstance(script, str) else script, cwd, self.bridge_file, provider_id,
                enabled=True, allowed=allowed, platform=sys.platform, environ=self.environ, popen=popen, **kwargs)
        except ChatError as exc:  # the preflight ran the real bwrap
            if "uid map" in str(exc) or "No permissions" in str(exc):
                self.skipTest("bwrap cannot create a user namespace here: %s" % exc)
            raise
        if self.stop is not None:
            self.addCleanup(self.stop)
        env = {key: value for key, value in self.environ.items() if key != "DBUS_SESSION_BUS_ADDRESS"}
        result = subprocess.run(self.argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=30)  # nosec B603
        if result.returncode != 0 and ("setting up uid map" in result.stderr or "No permissions" in result.stderr):
            self.skipTest("bwrap cannot create a user namespace here: %s" % result.stderr.strip())
        return result

    def test_writes_land_only_in_the_project_allowed_and_state_folders(self):
        allowed = self.mkdir("allowed")
        self.mkdir("home", ".claude")
        result = self.run_inside(
            'touch "$PWD/in-project" "%s/in-allowed" "$HOME/.claude/state" /tmp/private; '
            'touch "$HOME/outside" 2>/dev/null && echo home-writable; '
            'touch "%s/outside" 2>/dev/null && echo root-writable; echo done' % (allowed, self.root),
            allowed=[allowed])
        self.assertEqual((result.returncode, result.stdout), (0, "done\n"), result.stderr)
        for path in (os.path.join(self.project, "in-project"), os.path.join(allowed, "in-allowed"),
                     os.path.join(self.home, ".claude", "state")):
            self.assertTrue(os.path.isfile(path), path)
        self.assertFalse(os.path.exists(os.path.join(self.home, "outside")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "outside")))

    TRY = 'try() { touch "$1/new" 2>/dev/null && echo "$2 written" || echo "$2 refused"; }; '

    def test_a_marked_project_folder_cannot_be_written(self):
        """S6: the session's folder marked, or below a marked folder; the agent still starts in it and reads it."""
        self.touch("project", "sub", "plate.txt")
        for cwd in (self.project, os.path.join(self.project, "sub")):
            with self.subTest(cwd):
                result = self.run_inside(self.TRY + 'pwd; try "$PWD" cwd; ls -A', cwd=cwd, read_only=[self.project])
                seen = "sub" if cwd == self.project else "plate.txt"
                self.assertEqual((result.returncode, result.stdout), (0, "%s\ncwd refused\n%s\n" % (cwd, seen)),
                                 result.stderr)

    def test_marked_inside_writable_and_allowed_inside_marked(self):
        """S6: each folder's own mark decides, whichever holds the other."""
        inner, library, mine = self.mkdir("project", "inner"), self.mkdir("library"), self.mkdir("library", "mine")
        result = self.run_inside(self.TRY + 'try "$PWD" project; try "%s" inner; try "%s" library; try "%s" mine; '
                                 'mv "%s" "$PWD/moved" 2>/dev/null && echo inner-moved; echo done'
                                 % (inner, library, mine, inner), allowed=[mine], read_only=[library, inner])
        self.assertEqual((result.returncode, result.stdout),
                         (0, "project written\ninner refused\nlibrary refused\nmine written\ndone\n"), result.stderr)
        self.assertEqual((os.listdir(inner), os.listdir(library), os.listdir(mine)), ([], ["mine"], ["new"]))

    def test_a_folder_holding_a_marked_one_cannot_be_renamed(self):
        """F1: the mark is on a path; renaming a folder above it would leave the marked one unprotected. Also between
        two marks, above an allowed folder and in the agent's own state folders."""
        first = self.mkdir("project", "g", "a", "m")
        second = self.mkdir("project", "g", "a", "m", "x", "w", "b", "n")
        allowed = os.path.join(first, "x", "w")
        state = self.mkdir("home", ".claude", "projects", "m")
        parents = [os.path.join(self.project, "g"), os.path.join(self.project, "g", "a"), first,
                   os.path.join(first, "x"), allowed, os.path.join(allowed, "b"), second, os.path.dirname(state), state]
        script = self.TRY + "".join('mv "%s" "%s-moved" 2>/dev/null && echo "moved %s"; ' % (p, p, p) for p in parents)
        script += "".join('try "%s" "%s"; ' % (path, name) for path, name in (
            (parents[0], "g"), (parents[1], "a"), (first, "m"), (parents[3], "x"), (allowed, "w"), (parents[5], "b"),
            (second, "n"), (os.path.dirname(state), "projects"), (state, "state")))
        result = self.run_inside(script + "mkdir plain && mv plain plain2 && echo plain moved", allowed=[allowed],
                                 read_only=[first, second, state])
        self.assertEqual((result.returncode, result.stdout), (0, "g written\na written\nm refused\nx refused\n"
                         "w written\nb written\nn refused\nprojects written\nstate refused\nplain moved\n"),
                         result.stderr)
        self.assertEqual((os.listdir(second), os.listdir(state)), ([], []))

    def test_a_marked_folder_under_tmp_is_seen_read_only(self):
        """S6: the sandbox's /tmp is private; a folder listed under the real one is still there, read-only."""
        folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-sandbox-", dir="/tmp"))  # nosec B108
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "bolt.txt"), "w") as fh:
            fh.write("bolt")
        for cwd in (None, folder):
            with self.subTest(cwd):
                result = self.run_inside(self.TRY + 'cat "%s/bolt.txt"; echo; try "%s" library; try /tmp private'
                                         % (folder, folder), cwd=cwd, read_only=[folder])
                self.assertEqual((result.returncode, result.stdout),
                                 (0, "bolt\nlibrary refused\nprivate written\n"), result.stderr)
        self.assertEqual(os.listdir(folder), ["bolt.txt"])

    def test_settings_inside_a_writable_state_folder_stay_read_only(self):
        settings = self.touch("home", ".claude", "settings.json")
        with open(settings, "w") as fh:
            fh.write("{}")
        hooks = self.mkdir("home", ".claude", "hooks")
        result = self.run_inside(
            'cat "$HOME/.claude/settings.json"; echo; echo x >> "$HOME/.claude/settings.json" 2>/dev/null '
            '&& echo settings-writable; touch "$HOME/.claude/hooks/h" 2>/dev/null && echo hooks-writable; '
            'mv "$HOME/.claude/settings.json" "$HOME/.claude/moved" 2>/dev/null && echo settings-movable; '
            'touch "$HOME/.claude/.credentials.json" && echo sibling-written')
        self.assertEqual((result.returncode, result.stdout), (0, "{}\nsibling-written\n"), result.stderr)
        with open(settings) as fh:
            self.assertEqual(fh.read(), "{}")
        self.assertEqual(os.listdir(hooks), [])
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".claude", ".credentials.json")))

    def test_the_x_authority_cookie_in_the_runtime_folder_cannot_be_read(self):
        cookie = self.touch("run", "xauth_test")
        with open(cookie, "w") as fh:
            fh.write("cookie")
        self.environ["XAUTHORITY"] = cookie
        result = self.run_inside('cat "$XAUTHORITY" 2>/dev/null || echo unreadable')
        self.assertEqual((result.returncode, result.stdout), (0, "unreadable\n"), result.stderr)

    def test_credentials_are_hidden_the_runtime_dir_emptied_and_the_bridge_readable(self):
        self.touch("home", ".ssh", "id_test")
        self.touch("run", "bus")
        with open(self.touch("home", ".netrc"), "w") as fh:
            fh.write("machine example.com password test\n")
        # bwrap mounts the /dev/null bind nodev: the blanked file cannot even be opened
        result = self.run_inside('ls -A "$HOME/.ssh"; echo ssh-listed; cat "$HOME/.netrc" 2>/dev/null || echo unreadable; '
                                 'ls -A "%s"; cat "%s"' % (self.runtime, self.bridge_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'ssh-listed\nunreadable\nmaxfcagent\n{"port": 1}')

    def test_system_daemon_sockets_cannot_be_reached(self):
        """A fixture daemon folder with a socket inside, and a socket file: both gone inside, so connecting fails."""
        bus = self.socket_file("sys", "dbus", "system_bus_socket")
        docker = self.socket_file("sys", "docker.sock")
        with mock.patch.object(sandbox, "SYSTEM_SOCKET_DIRS", (os.path.dirname(bus),)), \
                mock.patch.object(sandbox, "SYSTEM_SOCKET_FILES", (docker,)):
            result = self.run_inside('test -S "%s" || echo bus-hidden; test -S "%s" || echo docker-hidden; '
                                     'ls -A "%s"; echo listed' % (bus, docker, os.path.dirname(bus)))
        self.assertEqual((result.returncode, result.stdout), (0, "bus-hidden\ndocker-hidden\nlisted\n"), result.stderr)
        self.assertTrue(os.path.exists(bus) and os.path.exists(docker), "the real sockets are untouched")

    def test_antigravity_writes_its_working_state_but_not_its_config(self):
        """S3: ~/.gemini/antigravity-cli holds its working state (brain/, conversations, databases, logs): only its
        config is read-only."""
        settings = self.touch("home", ".gemini", "antigravity-cli", "settings.json")
        plugin = self.touch("home", ".gemini", "antigravity-cli", "builtin", "plugins", "p", "plugin.json")
        for path in (settings, plugin):
            with open(path, "w") as fh:
                fh.write("{}")
        cli = os.path.join(self.home, ".gemini", "antigravity-cli")
        result = self.run_inside(
            'mkdir -p "%s/brain/s1" && touch "%s/brain/s1/step" "%s/state.db" && echo state-written; '
            'echo x >> "%s/settings.json" 2>/dev/null && echo settings-writable; '
            'echo x >> "%s/builtin/plugins/p/plugin.json" 2>/dev/null && echo builtin-writable; '
            'touch "%s/builtin/plugins/p/new.js" 2>/dev/null && echo builtin-extendable; echo done'
            % (cli, cli, cli, cli, cli, cli), provider_id="antigravity")
        self.assertEqual((result.returncode, result.stdout), (0, "state-written\ndone\n"), result.stderr)
        self.assertTrue(os.path.isfile(os.path.join(cli, "brain", "s1", "step")))
        for path in (settings, plugin):
            with open(path) as fh:
                self.assertEqual(fh.read(), "{}")
        self.assertEqual(os.listdir(os.path.dirname(plugin)), ["plugin.json"])

    def session_bus(self):
        """This machine's session bus address (DBUS_SESSION_BUS_ADDRESS, else $XDG_RUNTIME_DIR/bus); skips without
        one or without xdg-dbus-proxy and busctl."""
        if not (shutil.which("xdg-dbus-proxy") and shutil.which("busctl")):
            self.skipTest("needs xdg-dbus-proxy and busctl")
        address = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
        runtime_bus = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent", "bus")
        if not address and sandbox._is_socket(runtime_bus):
            address = "unix:path=" + runtime_bus
        if not address:
            self.skipTest("no session D-Bus")
        return address

    def run_with_proxy(self, script):
        """``script`` run as Antigravity in the sandbox, its keyring proxy a real xdg-dbus-proxy on this machine's
        session bus; returns ``(result, proxy process)``."""
        self.environ["DBUS_SESSION_BUS_ADDRESS"] = self.session_bus()
        procs = []

        def popen(argv, **kwargs):
            procs.append(subprocess.Popen(argv, **kwargs))  # nosec B603
            return procs[-1]

        result = self.run_inside(script, provider_id="antigravity", popen=popen)
        [proxy] = procs
        return result, proxy

    def test_antigravity_reaches_the_session_bus_only_through_the_filtered_proxy(self):
        """S2: through the proxy bound at $XDG_RUNTIME_DIR/bus, the bus answers (ListNames) but systemd does not; the
        stop ends the proxy and removes its folder."""
        result, proxy = self.run_with_proxy(
            'busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 '
            'org.freedesktop.systemd1.Manager GetDefaultTarget >/dev/null 2>&1 && echo systemd-reached; '
            'busctl --user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus ListNames '
            '>/dev/null && echo bus-answers')
        self.assertEqual((result.returncode, result.stdout), (0, "bus-answers\n"), result.stderr)
        [socket_path] = [self.argv[i + 1] for i, arg in enumerate(self.argv)
                         if arg == "--ro-bind" and self.argv[i + 2] == os.path.join(self.runtime, "bus")]
        self.assertIsNone(proxy.poll(), "the proxy runs while the session does")
        self.stop()
        self.assertIsNotNone(proxy.poll(), "the stop ended the proxy")
        self.assertFalse(os.path.exists(os.path.dirname(socket_path)))

    def test_the_proxy_refuses_monitoring_the_environment_names_and_other_services(self):
        """S2 (L5 verify): BecomeMonitor, AddMatch eavesdrop=true, UpdateActivationEnvironment, owning
        org.freedesktop.secrets and org.freedesktop.Notifications are refused; ListNames still answers.

        S5 (odd/tasks/followups-3.md): each refusal is the D-Bus error busctl prints for it. The proxy answers the
        driver calls it filters with org.freedesktop.DBus.Error.AccessDenied, which busctl prints as "Access
        denied" (sd-bus maps the name to EACCES), and hides every name but the secrets service, so the Notifications
        call fails with org.freedesktop.DBus.Error.ServiceUnknown. Under a dbus-run-session bus Notifications has no
        owner, which is ServiceUnknown too: that one check proves the filter only on a desktop bus. The environment
        probe sends an empty dictionary, which the bus accepts as a no-op: had the filter regressed, it would have
        changed nothing."""
        call = "busctl --user call org.freedesktop.DBus /org/freedesktop/DBus "
        denied, unknown = "Call failed: Access denied", "Call failed: org.freedesktop.DBus.Error.ServiceUnknown"
        checks = (
            ("monitor", call + "org.freedesktop.DBus.Monitoring BecomeMonitor asu 0 0", denied),
            ("eavesdrop", call + "org.freedesktop.DBus AddMatch s eavesdrop=true", denied),
            ("environment", call + "org.freedesktop.DBus UpdateActivationEnvironment 'a{ss}' 0", denied),
            ("secrets-owned", call + "org.freedesktop.DBus RequestName su org.freedesktop.secrets 4", denied),
            ("notifications", "busctl --user call org.freedesktop.Notifications /org/freedesktop/Notifications "
                              "org.freedesktop.Notifications GetServerInformation", unknown),
        )
        # R3-002: busctl prints its errors in the user's language; C keeps "Access denied" English.
        result, _ = self.run_with_proxy("export LC_ALL=C LANG=C; " + "; ".join('echo "%s: $(%s 2>&1 && echo allowed)"' % (name, command)
                                                  for name, command, _ in checks)
                                        + "; %s org.freedesktop.DBus ListNames >/dev/null && echo bus-answers" % call)
        self.assertEqual((result.returncode, result.stdout),
                         (0, "".join("%s: %s\n" % (name, error) for name, _, error in checks) + "bus-answers\n"),
                         result.stderr)

    def test_the_proxy_exits_when_the_process_holding_its_fd_is_killed(self):
        """S2: --fd ends the proxy when FreeCAD dies without its stop (SIGKILL)."""
        address = self.session_bus()
        holder = subprocess.Popen(  # nosec B603
            [sys.executable, "-c", "import shutil, subprocess, sys, time; sys.path.insert(0, sys.argv[1]); "
             "from freecad.maxfcagent.chat import sandbox; "
             "_, stop = sandbox._start_keyring_proxy(shutil.which('xdg-dbus-proxy'), sys.argv[2], sys.argv[3], "
             "subprocess.Popen); print(stop._process.pid, flush=True); time.sleep(60)", REPO, address, self.runtime],
            stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        pid = int(holder.stdout.readline())
        holder.stdout.close()
        self.addCleanup(self.kill_if_alive, pid)
        self.assertTrue(self.alive(pid), "the proxy runs while its holder does")
        holder.send_signal(signal.SIGKILL)
        holder.wait()
        deadline = time.monotonic() + 10  # R3-003: a loaded machine may take seconds; it stops as soon as it is gone
        while self.alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(self.alive(pid), "the proxy is gone within 10 s")

    @staticmethod
    def alive(pid):
        """``pid`` runs: it exists and is neither a zombie (Z) nor, as its new parent reaps it, dead (X)."""
        try:
            with open("/proc/%d/stat" % pid) as fh:
                return fh.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
        except OSError:
            return False

    def kill_if_alive(self, pid):
        if self.alive(pid):
            os.kill(pid, signal.SIGKILL)

    def test_the_web_policy_of_gemini_can_be_read_also_when_the_addon_is_in_a_folder_the_sandbox_hides(self):
        """S9: Gemini says nothing of a policy file it does not find, so its web tools would stay on."""
        with open(web_switch.GEMINI_POLICY, encoding="utf-8") as policy:
            text = policy.read()
        folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-addon-",  # private inside
                                                   dir="/tmp"))  # nosec B108
        self.addCleanup(shutil.rmtree, folder, True)
        for path in (web_switch.GEMINI_POLICY, shutil.copy(web_switch.GEMINI_POLICY, folder)):
            with self.subTest(path), mock.patch.object(web_switch, "GEMINI_POLICY", path):
                agent = ["/bin/sh", "-c", 'cat "$2"; touch "$2" 2>/dev/null && echo written', "sh", "--admin-policy", path]
                result = self.run_inside(agent, provider_id="gemini")
                self.assertEqual((result.returncode, result.stdout), (1, text), result.stderr)

    def test_a_symlinked_project_folder_starts(self):
        link = os.path.join(self.root, "projlink")
        os.symlink(self.project, link)
        result = self.run_inside('touch in-link; pwd', cwd=link, provider_id="custom")
        self.assertEqual((result.returncode, result.stdout), (0, self.project + "\n"), result.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.project, "in-link")))


if __name__ == "__main__":
    unittest.main()
