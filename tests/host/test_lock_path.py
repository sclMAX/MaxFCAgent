"""S6: the shared FreeCAD lock path (S10) and the launchers' feedback, with a fake ``flock`` (no FreeCAD)."""

import contextlib
import fcntl
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = os.path.join(REPO, "tools")
LOCKED = os.path.join(TOOLS, "freecadcmd-locked")
FREECADCMD = os.path.join(REPO, ".freecad-test", "26.3", "squashfs-root", "usr", "bin", "freecadcmd")
UID = os.getuid()
FALLBACK_DIR = "/tmp/freecad-agents-%d" % UID
FALLBACK = FALLBACK_DIR + "/freecad-agents.lock"
# Records its arguments; a leading ``-n`` (a probe) exits $FAKE_PROBE_CODE, anything else $FAKE_CODE.
# With $FAKE_FLOCK_RUN it records the lock state file instead and runs the command after ``-w <s> <lock>``.
FAKE_FLOCK = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_FLOCK_LOG"
[ "$1" = -n ] && exit "${FAKE_PROBE_CODE:-0}"
if [ -n "$FAKE_FLOCK_RUN" ]; then
    cat "$MAXFCAGENT_LOCK_STATE_FILE" >> "$FAKE_FLOCK_LOG"
    shift 3
    exec "$@"
fi
exit "${FAKE_CODE:-0}"
"""
# Stands in for nice once the lock is held: records the lock state file ($FAKE_STATE), whether
# MAXFCAGENT_LOCK_STATE_FILE reached it, and its arguments.
FAKE_NICE = """#!/bin/sh
cat "$FAKE_STATE" >> "$FAKE_FLOCK_LOG"
printf 'env %s\\n' "${MAXFCAGENT_LOCK_STATE_FILE-unset}" >> "$FAKE_FLOCK_LOG"
printf 'nice %s\\n' "$*" >> "$FAKE_FLOCK_LOG"
"""


def load(filename):
    spec = importlib.util.spec_from_file_location(filename.replace("-", "_")[:-3], os.path.join(TOOLS, filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeFlockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        with open(os.path.join(bindir, "flock"), "w") as fh:
            fh.write(FAKE_FLOCK)
        os.chmod(os.path.join(bindir, "flock"), 0o700)
        self.flock_log = os.path.join(self.tmp, "flock.log")
        self.env = {k: v for k, v in os.environ.items() if k != "XDG_RUNTIME_DIR"}
        self.env.update(PATH=bindir + os.pathsep + os.environ.get("PATH", ""), FAKE_FLOCK_LOG=self.flock_log)
        # The fallback dir is a real per-uid dir in /tmp: remove it afterwards if this test created it.
        if not os.path.exists(FALLBACK_DIR):
            self.addCleanup(lambda: os.path.isdir(FALLBACK_DIR) and not os.listdir(FALLBACK_DIR)
                            and os.rmdir(FALLBACK_DIR))

    def flock_calls(self):
        with open(self.flock_log) as fh:
            return [line.split() for line in fh]


class FreecadcmdLockedTest(FakeFlockTest):
    def run_locked(self, **env):
        proc = subprocess.run([LOCKED, "script.py", "--flag"], env=dict(self.env, **env), capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        (call,) = self.flock_calls()
        return call

    def test_this_users_lock_stays_in_run_user_1000(self):
        self.assertEqual(self.run_locked(XDG_RUNTIME_DIR="/run/user/1000"),
                         ["-w", "1800", "/run/user/1000/freecad-agents.lock", "nice", "-n", "10", FREECADCMD,
                          "script.py", "--flag"])

    def test_lock_follows_xdg_runtime_dir(self):
        self.assertEqual(self.run_locked(XDG_RUNTIME_DIR="/run/user/4242")[2], "/run/user/4242/freecad-agents.lock")

    def test_without_xdg_runtime_dir_the_lock_is_in_a_private_per_uid_temp_dir(self):
        self.assertEqual(self.run_locked()[2], FALLBACK)
        st = os.lstat(FALLBACK_DIR)
        self.assertTrue(stat.S_ISDIR(st.st_mode))
        self.assertEqual((st.st_uid, stat.S_IMODE(st.st_mode)), (UID, 0o700))

    def test_exit_code_is_passed_through(self):
        proc = subprocess.run([LOCKED, "x.py"], env=dict(self.env, FAKE_CODE="5"), timeout=30)
        self.assertEqual(proc.returncode, 5)

    def run_with_state(self, state):
        nice = os.path.join(self.tmp, "bin", "nice")
        with open(nice, "w") as fh:
            fh.write(FAKE_NICE)
        os.chmod(nice, 0o700)
        return subprocess.run([LOCKED, "script.py", "--flag"], capture_output=True, text=True, timeout=30,
                              env=dict(self.env, XDG_RUNTIME_DIR="/run/user/4242", FAKE_FLOCK_RUN="1",
                                       MAXFCAGENT_LOCK_STATE_FILE=state, FAKE_STATE=state))

    def test_lock_state_file_says_waiting_until_the_lock_is_held(self):
        # S9: the MCP server's --headless start-up budget must not count the time queued on the lock.
        proc = self.run_with_state(os.path.join(self.tmp, "lock-state"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        flock, at_flock, at_nice, nice_env, nice_call = self.flock_calls()
        self.assertEqual(flock[:3], ["-w", "1800", "/run/user/4242/freecad-agents.lock"])
        self.assertEqual((at_flock, at_nice), (["waiting"], ["locked"]))
        self.assertEqual(nice_call, ["nice", "-n", "10", FREECADCMD, "script.py", "--flag"])

    def test_lock_state_variable_does_not_reach_freecad(self):
        # S10: FreeCAD and whatever it starts do not inherit the launcher's state file.
        proc = self.run_with_state(os.path.join(self.tmp, "lock-state"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.flock_calls()[3], ["env", "unset"])

    def test_failed_locked_write_stops_the_launch(self):
        # S10: a state file that cannot be written (its parent is a file) must not let FreeCAD start unannounced.
        parent = os.path.join(self.tmp, "not-a-dir")
        open(parent, "w").close()
        proc = self.run_with_state(os.path.join(parent, "lock-state"))
        self.assertNotEqual(proc.returncode, 0)
        calls = self.flock_calls()
        self.assertEqual(calls[0][:3], ["-w", "1800", "/run/user/4242/freecad-agents.lock"])
        self.assertNotIn("nice", [call[0] for call in calls if call], "FreeCAD must not be launched")


class PythonLaunchersLockPathTest(unittest.TestCase):
    def test_same_path_as_the_shell_launcher(self):
        for filename in ("freecad-dev.py", "run_eval.py"):
            module = load(filename)
            with self.subTest(filename=filename):
                self.assertEqual(module.lock_path({"XDG_RUNTIME_DIR": "/run/user/1000"}),
                                 "/run/user/1000/freecad-agents.lock")
                self.assertEqual(module.lock_path({"XDG_RUNTIME_DIR": "/run/user/4242"}),
                                 "/run/user/4242/freecad-agents.lock")
                self.assertEqual(module.lock_path({}), FALLBACK)
                self.assertEqual(module.lock_path({"XDG_RUNTIME_DIR": ""}), FALLBACK)


class FreecadDevTest(FakeFlockTest):
    def setUp(self):
        super().setUp()
        self.dev = load("freecad-dev.py")
        self.profile = os.path.join(self.tmp, "profile")
        apprun = os.path.join(self.tmp, "AppRun")
        with open(apprun, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(apprun, 0o700)
        for name, value in (("PROFILE", self.dev.Path(self.profile)), ("APPRUN", self.dev.Path(apprun))):
            patcher = mock.patch.object(self.dev, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_dev(self, *argv, **env):
        out, err = io.StringIO(), io.StringIO()
        # A runtime dir this user owns: CI runners are not uid 1000, so /run/user/1000 is not writable there.
        self.runtime = os.path.join(self.tmp, "runtime")
        os.makedirs(self.runtime, mode=0o700, exist_ok=True)
        environ = dict(self.env, XDG_RUNTIME_DIR=self.runtime, **env)
        with mock.patch.dict(os.environ, environ, clear=True), \
                mock.patch.object(sys, "argv", ["freecad-dev.py", *argv]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.dev.main()
            except SystemExit as exc:  # parser.error
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def mod_dir(self):
        return os.path.join(self.profile, "data", "FreeCAD", "Mod")

    def workbench(self, name, parent="src"):
        path = os.path.join(self.tmp, parent, name)
        os.makedirs(path)
        return os.path.realpath(path)

    def snapshot(self):
        entries = {}
        for dirpath, dirnames, filenames in os.walk(self.profile):
            for name in dirnames + filenames:
                path = os.path.join(dirpath, name)
                entries[path] = os.readlink(path) if os.path.islink(path) else None
        return entries

    def assert_not_launched(self):
        self.assertFalse(os.path.exists(self.flock_log), "FreeCAD must not be launched")

    def test_without_mod_only_maxfcagent_is_linked(self):
        code, out, err = self.run_dev("doc.FCStd")
        self.assertEqual(code, 0, err)
        self.assertEqual(os.listdir(self.mod_dir()), ["MaxFCAgent"])
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "MaxFCAgent")), os.path.realpath(REPO))
        probe, launch = self.flock_calls()
        self.assertEqual(launch[-1], "doc.FCStd")

    def test_mod_is_linked_under_its_basename(self):
        frame = self.workbench("MaxProFrame")
        code, out, err = self.run_dev("--mod", frame, "part.FCStd")
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(os.listdir(self.mod_dir())), ["MaxFCAgent", "MaxProFrame"])
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "MaxProFrame")), frame)
        probe, launch = self.flock_calls()
        self.assertEqual(launch[-1], "part.FCStd")

    def test_mod_is_repeatable(self):
        frame, other = self.workbench("MaxProFrame"), self.workbench("Other")
        code, out, err = self.run_dev("--mod", frame, "--mod", other)
        self.assertEqual(code, 0, err)
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "MaxProFrame")), frame)
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "Other")), other)

    def test_mod_is_linked_under_the_basename_it_was_given(self):
        # S10: a link (or an alias such as a worktree) is named as given, not after the directory it resolves to.
        frame = self.workbench("MaxProFrame")
        alias = os.path.join(self.tmp, "aliases", "Frame")
        os.makedirs(os.path.dirname(alias))
        os.symlink(frame, alias)
        code, out, err = self.run_dev("--mod", alias + "/")
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(os.listdir(self.mod_dir())), ["Frame", "MaxFCAgent"])
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "Frame")), frame)

    def test_mod_dot_is_linked_under_the_current_directory_name(self):
        frame = self.workbench("MaxProFrame")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(frame)
        code, out, err = self.run_dev("--mod", ".")
        self.assertEqual(code, 0, err)
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "MaxProFrame")), frame)

    def test_mod_without_a_name_is_refused(self):
        code, out, err = self.run_dev("--mod", "/")
        self.assertEqual(code, 2)
        self.assertIn("--mod / has no name to link it under", err)
        self.assertFalse(os.path.exists(self.profile), "the profile must be left unchanged")
        self.assert_not_launched()

    def test_two_mods_with_the_same_name_are_refused_naming_both(self):
        frame, elsewhere = self.workbench("MaxProFrame"), self.workbench("MaxProFrame", parent="old")
        code, out, err = self.run_dev("--mod", frame, "--mod", elsewhere)
        self.assertEqual(code, 2)
        self.assertIn("--mod %s and --mod %s are different directories with the same name MaxProFrame"
                      % (frame, elsewhere), err)
        self.assertFalse(os.path.exists(self.profile), "the profile must be left unchanged")
        self.assert_not_launched()

    def test_rerun_leaves_existing_links_alone(self):
        frame = self.workbench("MaxProFrame")
        self.assertEqual(self.run_dev("--mod", frame)[0], 0)
        before = self.snapshot()
        code, out, err = self.run_dev("--mod", frame)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.flock_calls()), 4)  # two probes, two launches

    def test_missing_mod_path_is_refused(self):
        missing = os.path.join(self.tmp, "nope", "MaxProFrame")
        code, out, err = self.run_dev("--mod", missing)
        self.assertEqual(code, 2)
        self.assertIn("--mod %s is not an existing directory" % missing, err)
        self.assertFalse(os.path.exists(self.profile), "the profile must be left unchanged")
        self.assert_not_launched()

    def test_clash_with_a_different_target_is_refused_and_nothing_changes(self):
        frame, elsewhere = self.workbench("MaxProFrame"), self.workbench("MaxProFrame", parent="old")
        other = self.workbench("Other")
        self.assertEqual(self.run_dev("--mod", elsewhere)[0], 0)
        os.remove(self.flock_log)
        before = self.snapshot()
        code, out, err = self.run_dev("--mod", other, "--mod", frame)
        self.assertEqual(code, 2)
        self.assertIn("Refusing to replace existing module path: %s" % os.path.join(self.mod_dir(), "MaxProFrame"),
                      err)
        self.assertEqual(self.snapshot(), before)  # Other was not linked either
        self.assert_not_launched()

    def test_mod_named_maxfcagent_is_refused_unless_it_is_this_checkout(self):
        # The checkout under a directory name other than MaxFCAgent, as in a worktree.
        checkout = self.workbench("phase2-worktree")
        patcher = mock.patch.object(self.dev, "ROOT", self.dev.Path(checkout))
        patcher.start()
        self.addCleanup(patcher.stop)
        impostor = self.workbench("MaxFCAgent")
        code, out, err = self.run_dev("--mod", impostor)
        self.assertEqual(code, 2)
        self.assertIn("Refusing to replace existing module path: %s" % os.path.join(self.mod_dir(), "MaxFCAgent"),
                      err)
        self.assertFalse(os.path.exists(self.profile))
        self.assert_not_launched()
        alias = os.path.join(self.tmp, "alias", "MaxFCAgent")  # an alias of the checkout, named MaxFCAgent
        os.makedirs(os.path.dirname(alias))
        os.symlink(checkout, alias)
        code, out, err = self.run_dev("--mod", alias)
        self.assertEqual(code, 0, err)
        self.assertEqual(os.listdir(self.mod_dir()), ["MaxFCAgent"])
        self.assertEqual(os.readlink(os.path.join(self.mod_dir(), "MaxFCAgent")), checkout)

    def test_says_it_waits_when_the_lock_is_held(self):
        code, out, err = self.run_dev(FAKE_PROBE_CODE="75")
        self.assertEqual(code, 0, err)
        lock = os.path.join(self.runtime, "freecad-agents.lock")
        self.assertIn("Waiting for the shared FreeCAD lock %s" % lock, out)
        probe, launch = self.flock_calls()
        self.assertEqual(probe[:4], ["-n", "-E", "75", lock])
        self.assertEqual(launch[:3], ["-w", "1800", lock])

    def test_no_wait_message_when_the_lock_is_free(self):
        code, out, err = self.run_dev()
        self.assertEqual(code, 0, err)
        self.assertNotIn("Waiting", out)

    def test_failure_prints_exit_code_and_log_path(self):
        code, out, err = self.run_dev(FAKE_CODE="3")
        self.assertEqual(code, 3)
        self.assertIn("FreeCAD exited with code 3; see the log: %s" % os.path.join(self.profile, "FreeCAD.log"),
                      err)


class RunEvalLockTest(unittest.TestCase):
    def setUp(self):
        self.eval = load("run_eval.py")
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def wait(self, lock):
        out = io.StringIO()
        with mock.patch.object(self.eval, "LOCK", lock), contextlib.redirect_stdout(out):
            try:
                return self.eval.wait_for_lock(), out.getvalue(), None
            except SystemExit as exc:
                return None, out.getvalue(), exc

    def test_lock_that_cannot_be_opened_is_an_error_not_busy(self):
        lock = os.path.join(self.tmp, "freecad-agents.lock")
        open(lock, "w").close()
        os.chmod(lock, 0)  # e.g. a lock file of another user
        waited, out, exc = self.wait(lock)
        self.assertIsNotNone(exc, "the run must not start")
        self.assertIn("cannot open the shared FreeCAD lock %s (flock exit 66: " % lock, str(exc.code))
        self.assertNotIn("busy", out + str(exc.code))

    def test_busy_lock_is_waited_for(self):
        lock = os.path.join(self.tmp, "freecad-agents.lock")
        holder = open(lock, "w")
        self.addCleanup(holder.close)
        fcntl.flock(holder, fcntl.LOCK_EX)
        threading.Timer(1.0, fcntl.flock, (holder, fcntl.LOCK_UN)).start()
        started = time.monotonic()
        waited, out, exc = self.wait(lock)
        self.assertIsNone(exc)
        self.assertIn("lock busy, waiting", out)
        self.assertGreaterEqual(time.monotonic() - started, 0.9)
        self.assertGreater(waited, 0)

    def test_free_lock_starts_at_once(self):
        waited, out, exc = self.wait(os.path.join(self.tmp, "freecad-agents.lock"))
        self.assertEqual((waited, out, exc), (0.0, "", None))


if __name__ == "__main__":
    unittest.main()
