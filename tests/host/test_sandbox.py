# SPDX-License-Identifier: LGPL-3.0-only
"""S1, S1a agent sandbox (freecad/maxfcagent/chat/sandbox.py): host python, no FreeCAD, no Qt.

The last class runs the real bwrap, when it is installed, on a temporary home, project and runtime folder only."""

import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import sandbox  # noqa: E402
from freecad.maxfcagent.chat.providers import ChatError  # noqa: E402

AGENT = ["/usr/bin/claude-agent-acp"]
BWRAP = "/usr/bin/bwrap"
HEAD = [BWRAP, "--die-with-parent", "--new-session", "--unshare-user", "--unshare-pid", "--unshare-ipc",
        "--unshare-uts", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
OFF = "The agent runs without a sandbox: it can write wherever your user can. The sandbox is turned off in " \
      "Edit > Preferences > MaxFCAgent."
MISSING = ("Cannot start the agent in its sandbox: bwrap was not found. Install bubblewrap, or turn the sandbox off "
           "in Edit > Preferences > MaxFCAgent.")


class SandboxArgvTests(unittest.TestCase):
    def test_the_minimal_sandbox_binds_only_the_cwd_writable(self):
        self.assertEqual(sandbox.sandbox_argv(AGENT, cwd="/p", bwrap=BWRAP),
                         HEAD + ["--bind", "/p", "/p", "--chdir", "/p", "--", *AGENT])

    def test_runtime_dir_is_hidden_then_the_bridge_folder_read_only_then_writable_then_masks(self):
        argv = sandbox.sandbox_argv(
            AGENT + ["--x"], cwd="/p", writable=["/h/.claude", "/p", "/extra"], hidden_dirs=["/h/.ssh", "/h/.aws"],
            hidden_files=["/h/.netrc"], runtime_dir="/run/user/1", bridge_dir="/run/user/1/maxfcagent", bwrap=BWRAP)
        self.assertEqual(argv, HEAD + [
            "--tmpfs", "/run/user/1", "--ro-bind", "/run/user/1/maxfcagent", "/run/user/1/maxfcagent",
            "--bind", "/p", "/p", "--bind", "/h/.claude", "/h/.claude", "--bind", "/extra", "/extra",
            "--tmpfs", "/h/.ssh", "--tmpfs", "/h/.aws", "--ro-bind", "/dev/null", "/h/.netrc",
            "--chdir", "/p", "--", *AGENT, "--x"])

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

    def mkdir(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def touch(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path

    def prepare(self, provider_id="claude", enabled=True, allowed=(), platform="linux", which=None):
        which = which or (lambda name: BWRAP if name == "bwrap" else None)
        return sandbox.prepare(AGENT, self.project, self.bridge_file, provider_id, enabled=enabled, allowed=allowed,
                               platform=platform, which=which, environ=self.environ)


class PrepareTests(HomeFixture):
    def test_off_linux_the_agent_starts_as_it_is_without_a_line(self):
        for platform in ("darwin", "win32"):
            with self.subTest(platform):
                self.assertEqual(self.prepare(platform=platform), (AGENT, None))
                self.assertEqual(self.prepare(platform=platform, which=lambda name: None), (AGENT, None))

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
        state = [os.path.join(self.home, rel) for rel in sandbox.STATE_PATHS["claude"]]
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "--bind"], [self.project] + state)
        for path in state:
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o700, path)

    def test_a_custom_command_creates_no_state_folders(self):
        """Its agent is unknown: only the state folders that already exist are bound."""
        self.mkdir("home", ".claude")
        argv, _ = self.prepare("custom")
        self.assertEqual([argv[i + 1] for i, arg in enumerate(argv) if arg == "--bind"],
                         [self.project, os.path.join(self.home, ".claude")])
        self.assertFalse(os.path.exists(os.path.join(self.home, ".npm")))

    def test_existing_credential_folders_are_emptied_and_files_blanked_last(self):
        dirs = [".ssh", ".gnupg", ".aws", ".config/gcloud", ".azure", ".config/gh", ".kube", ".docker",
                ".local/share/keyrings", ".password-store"]
        for rel in dirs:
            self.mkdir("home", rel)
        files = [self.touch("home", ".netrc"), self.touch("home", ".git-credentials")]
        argv, _ = self.prepare("custom")
        tail = argv[argv.index("--bind") + 3:argv.index("--chdir")]
        self.assertEqual(tail, [arg for rel in dirs for arg in ("--tmpfs", os.path.join(self.home, rel))]
                         + [arg for path in files for arg in ("--ro-bind", "/dev/null", path)])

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

    def test_without_a_runtime_dir_only_the_bridge_folder_is_bound(self):
        del self.environ["XDG_RUNTIME_DIR"]
        argv, _ = self.prepare()
        self.assertEqual(argv[len(HEAD):len(HEAD) + 3], ["--ro-bind", self.bridge_dir, self.bridge_dir])
        self.assertNotIn(self.runtime, argv)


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


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bwrap"), "needs Linux and bwrap")
class RealBwrapTests(HomeFixture):
    """The argv prepare builds, run by the real bwrap on temporary folders only. They live in /var/tmp: the sandbox
    gives /tmp a private tmpfs, where writes would succeed and vanish."""

    TEMP = "/var/tmp"

    def run_inside(self, script, allowed=()):
        self.environ["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
        argv, _ = sandbox.prepare(["/bin/sh", "-c", script], self.project, self.bridge_file, "claude", enabled=True,
                                  allowed=allowed, platform=sys.platform, environ=self.environ)
        result = subprocess.run(argv, cwd=self.project, env=self.environ, capture_output=True, text=True, timeout=30)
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


if __name__ == "__main__":
    unittest.main()
