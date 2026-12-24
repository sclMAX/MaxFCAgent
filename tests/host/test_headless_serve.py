"""headless_serve.py under the real FreeCADCmd 26.3, launched through tools/freecadcmd-locked (S10).

Skipped when the extracted 26.3 binary is missing.
"""

# Audited: runs this repository's launcher and script, no shell (added nosec B404 B603)
import contextlib
import importlib.util
import io
import json
import os
import shutil
import signal
import socket
import stat
import subprocess  # nosec B404
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FREECADCMD = os.path.join(REPO, ".freecad-test", "26.3", "squashfs-root", "usr", "bin", "freecadcmd")
LOCKED = os.path.join(REPO, "tools", "freecadcmd-locked")
SERVE = os.path.join(REPO, "freecad", "maxfcagent", "headless_serve.py")
# Includes waiting for the shared FreeCAD lock (S10), which another session may hold.
START_TIMEOUT = 1800 + 120
SKIP_REASON = "FreeCAD 26.3 not extracted at %s (see S4 in odd/tasks/phase0-spike.md)" % FREECADCMD
STEEL = "92589471-a6cb-4bbc-b748-d425a17dea7d"  # CalculiX-Steel
# Fake Elmer programs first on the bridge's PATH: the solver starts a child and writes both pids (as test_fem_run).
FAKE_ELMER = {"ElmerGrid": "echo ElmerGrid\n", "ElmerSolver": 'echo solving\nsleep 60 &\necho "$$ $!" > pids\nwait\n'}
RUN_TIMEOUT = 300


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
        fake = os.path.join(self.tmp, "bin")
        os.mkdir(fake)
        for name, body in FAKE_ELMER.items():
            with open(os.path.join(fake, name), "w", encoding="utf-8") as script:
                script.write("#!/bin/sh\n" + body)
            os.chmod(os.path.join(fake, name), 0o700)
        env = dict(os.environ, MAXFCAGENT_BRIDGE_FILE=self.bridge_file,
                   PATH=fake + os.pathsep + os.environ.get("PATH", ""))
        self.proc = subprocess.Popen([LOCKED, SERVE], stdin=subprocess.PIPE, stdout=self.log,  # nosec B603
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
        self.assertIsNone(inspect["result"]["document"], "no document is created by default")
        self.proc.stdin.close()
        self.assertEqual(self.wait_exit(), 0, self.output())
        self.assertFalse(os.path.exists(self.bridge_file), "bridge file removed on exit")

    def call(self, tool, params):
        reply = self.request("call", {"tool": tool, "params": params})
        self.assertTrue(reply.get("ok"), (tool, reply))
        return reply["result"]

    def test_running_fem_solvers_are_killed_when_the_bridge_exits(self):
        """T5 D5: the bridge leaves with os._exit, which skips fem_run's atexit; it kills running solvers itself."""
        self.call("document.create", {})
        box = self.call("part.primitive", {"shape": "box", "length": 100, "width": 10, "height": 10})["name"]
        self.call("fem.analysis", {})
        self.call("fem.material", {"kind": "solid", "uuid": STEEL})
        self.call("fem.mechanical_constraint", {"type": "fixed", "references": [{"object": box, "sub": "Face1"}]})
        self.call("fem.mesh_gmsh", {"shape": box, "max_size": 20, "order": 1})
        self.call("fem.solver", {"kind": "elmer"})
        self.call("fem.equation", {"kind": "elasticity"})
        run = self.call("fem.solve", {})
        work = run["working_dir"]
        self.addCleanup(shutil.rmtree, work, True)
        pids = os.path.join(work, "pids")
        deadline = time.monotonic() + RUN_TIMEOUT
        while not (os.path.exists(pids) and open(pids, encoding="ascii").read().endswith("\n")):
            self.assertLess(time.monotonic(), deadline, "the fake solver never started")
            self.call("fem.status", {"run": run["run"]})  # starts ElmerSolver once ElmerGrid exited
            time.sleep(0.05)
        with open(pids, encoding="ascii") as found:
            shell, sleep = map(int, found.read().split())
        self.addCleanup(lambda: [os.kill(p, signal.SIGKILL) for p in (shell, sleep) if alive(p)])
        self.assertTrue(alive(shell) and alive(sleep))
        self.proc.stdin.close()
        self.assertEqual(self.wait_exit(), 0, self.output())
        deadline = time.monotonic() + 10
        while (alive(shell) or alive(sleep)) and time.monotonic() < deadline:
            time.sleep(0.1)  # orphaned zombies are reaped by init
        self.assertFalse(alive(shell), "the solver outlived the bridge")
        self.assertFalse(alive(sleep), "the solver's child outlived the bridge")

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


class StopFemSolversTest(unittest.TestCase):
    """headless_serve.main in this Python, with a fake bridge and a fake fem_run (no FreeCAD needed)."""

    def test_solvers_are_killed_even_when_the_bridge_fails_to_stop(self):
        """L14 R3-005: bridge.stop() raising does not skip killing the FEM solvers."""
        spec = importlib.util.spec_from_file_location("maxfcagent_headless_serve_under_test", SERVE)
        serve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(serve)  # not run: its __name__ is neither __main__ nor headless_serve
        killed = []

        class Bridge:
            port, bridge_file = 0, "bridge.json"

            def start(self):
                return self

            def add_reader(self, fd, callback):
                pass

            def poll(self, timeout):
                raise RuntimeError("poll failed")

            def stop(self):
                raise RuntimeError("stop failed")

        package = types.ModuleType("freecad")
        bridge = types.ModuleType("freecad.maxfcagent.bridge")
        bridge.Bridge = Bridge
        fem_run = types.ModuleType("freecad.maxfcagent.tools.fem_run")
        fem_run._kill_all = lambda: killed.append(True)
        modules = {"freecad": package, "freecad.maxfcagent": package, "freecad.maxfcagent.bridge": bridge,
                   "freecad.maxfcagent.tools.fem_run": fem_run}
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        with mock.patch.dict(sys.modules, modules), mock.patch.object(serve, "_expose_package"), \
                mock.patch.object(serve, "_term_on_parent_death"), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                serve.main()
        self.assertEqual(killed, [True], "the FEM solvers were not killed")


class WindowsTest(unittest.TestCase):
    def test_a_start_without_prctl_goes_on(self):
        """On Windows ctypes.CDLL(None) raises TypeError: there is no prctl, and the bridge still starts."""
        spec = importlib.util.spec_from_file_location("maxfcagent_headless_serve_nt", SERVE)
        serve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(serve)
        with mock.patch("ctypes.CDLL", side_effect=TypeError("argument of type 'NoneType' is not iterable")) as cdll:
            serve._term_on_parent_death()
        cdll.assert_called_once()


if __name__ == "__main__":
    unittest.main()
