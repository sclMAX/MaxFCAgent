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
FAKE_FLOCK = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_FLOCK_LOG"
[ "$1" = -n ] && exit "${FAKE_PROBE_CODE:-0}"
exit "${FAKE_CODE:-0}"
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

    def run_dev(self, **env):
        out, err = io.StringIO(), io.StringIO()
        # A runtime dir this user owns: CI runners are not uid 1000, so /run/user/1000 is not writable there.
        self.runtime = os.path.join(self.tmp, "runtime")
        os.makedirs(self.runtime, mode=0o700, exist_ok=True)
        environ = dict(self.env, XDG_RUNTIME_DIR=self.runtime, **env)
        with mock.patch.dict(os.environ, environ, clear=True), mock.patch.object(sys, "argv", ["freecad-dev.py"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.dev.main()
        return code, out.getvalue(), err.getvalue()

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
