"""headless_serve.py under the real FreeCADCmd 26.3, launched through tools/freecadcmd-locked (S10).

Skipped when the extracted 26.3 binary is missing.
"""

import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FREECADCMD = os.path.join(REPO, ".freecad-test", "26.3", "squashfs-root", "usr", "bin", "freecadcmd")
LOCKED = os.path.join(REPO, "tools", "freecadcmd-locked")
SERVE = os.path.join(REPO, "freecad", "maxfcagent", "headless_serve.py")
# Includes waiting for the shared FreeCAD lock (S10), which another session may hold.
START_TIMEOUT = 1800 + 120
SKIP_REASON = "FreeCAD 26.3 not extracted at %s (see S4 in odd/tasks/phase0-spike.md)" % FREECADCMD


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@unittest.skipUnless(os.access(FREECADCMD, os.X_OK), SKIP_REASON)
class HeadlessServeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.bridge_file = os.path.join(self.tmp, "run", "bridge.json")
        self.log = open(os.path.join(self.tmp, "freecad.log"), "wb")
        env = dict(os.environ, MAXFCAGENT_BRIDGE_FILE=self.bridge_file)
        self.proc = subprocess.Popen([LOCKED, SERVE], stdin=subprocess.PIPE, stdout=self.log,
                                     stderr=subprocess.STDOUT, env=env)
        self.info = self.wait_for_file()

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        if self.proc.stdin:
            self.proc.stdin.close()
        self.log.close()
        if self.info and alive(self.info["pid"]):
            os.kill(self.info["pid"], signal.SIGKILL)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def output(self):
        self.log.flush()
        with open(self.log.name, "rb") as fh:
            return fh.read().decode("utf-8", "replace")

    def wait_for_file(self):
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if os.path.exists(self.bridge_file):
                with open(self.bridge_file) as fh:
                    return json.load(fh)
            if self.proc.poll() is not None:
                self.fail("headless bridge exited with %s before writing the bridge file:\n%s"
                          % (self.proc.returncode, self.output()))
            time.sleep(0.2)
        self.fail("no bridge file after %d s:\n%s" % (START_TIMEOUT, self.output()))

    def request(self, method, params=None, token=None):
        with socket.create_connection(("127.0.0.1", self.info["port"]), timeout=60) as sock:
            req = {"id": 1, "token": token or self.info["token"], "method": method, "params": params or {}}
            sock.sendall(json.dumps(req).encode() + b"\n")
            with sock.makefile("rb") as reader:
                return json.loads(reader.readline())

    def wait_exit(self, timeout=30):
        try:
            code = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.fail("headless bridge did not exit:\n" + self.output())
        deadline = time.monotonic() + 10
        while alive(self.info["pid"]) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(alive(self.info["pid"]), "FreeCADCmd still running")
        return code

    def test_serves_without_a_document_and_exits_on_stdin_eof(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.bridge_file).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.bridge_file)).st_mode), 0o700)
        self.assertEqual(set(self.info), {"port", "token", "pid", "version"})
        ping = self.request("ping")
        self.assertEqual(ping, {"id": 1, "ok": True, "result": {"version": self.info["version"]}})
        self.assertEqual(self.request("ping", token="0" * 64)["error"]["code"], "unauthorized")
        inspect = self.request("inspect")
        self.assertEqual(inspect["error"]["code"], "bad_reference", "no document is created by default")
        self.proc.stdin.close()
        self.assertEqual(self.wait_exit(), 0, self.output())
        self.assertFalse(os.path.exists(self.bridge_file), "bridge file removed on exit")

    def test_exits_cleanly_on_sigterm(self):
        self.assertTrue(self.request("ping")["ok"])
        os.kill(self.info["pid"], signal.SIGTERM)
        self.assertEqual(self.wait_exit(), 0, self.output())
        self.assertFalse(os.path.exists(self.bridge_file), "bridge file removed on exit")

    def test_exits_when_its_launcher_dies(self):
        # The MCP server terminates the flock wrapper, which does not forward the signal.
        self.assertTrue(self.request("ping")["ok"])
        self.proc.terminate()
        self.wait_exit()
        deadline = time.monotonic() + 10
        while os.path.exists(self.bridge_file) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(os.path.exists(self.bridge_file), "bridge file removed on exit")


if __name__ == "__main__":
    unittest.main()
