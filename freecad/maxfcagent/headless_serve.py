# SPDX-License-Identifier: LGPL-3.0-only
"""Headless MaxFCAgent bridge (S8): ``<FreeCADCmd> <repo>/freecad/maxfcagent/headless_serve.py``.

Serves the bridge from the main thread until SIGTERM, stdin EOF (when stdin is a pipe or socket) or the
death of the launching process. Honours ``MAXFCAGENT_BRIDGE_FILE``. Creates no document: the agent
calls ``document.create``. Run it through the S10 lock, e.g. ``tools/freecadcmd-locked``.
"""

import os
import signal
import stat
import sys

POLL_INTERVAL = 0.5
PR_SET_PDEATHSIG = 1


def _expose_package():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if root not in sys.path:
        sys.path.insert(0, root)
    # FreeCAD imported its ``freecad`` namespace package before the repo root was on sys.path.
    import freecad

    pkg_dir = os.path.join(root, "freecad")
    if pkg_dir not in freecad.__path__:
        freecad.__path__.insert(0, pkg_dir)


def _term_on_parent_death():
    """Ask Linux for SIGTERM when the launcher dies: flock(1) does not forward the SIGTERM it gets."""
    try:
        import ctypes

        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGTERM, 0, 0, 0)
    except (OSError, AttributeError, TypeError):  # TypeError: Windows' CDLL takes no None
        pass  # not Linux: SIGTERM and stdin EOF still stop the bridge


def _stop_fem_solvers():
    """Kill the FEM solvers still running: fem_run's atexit handler does it, but this script leaves with os._exit.
    Only when FEM's run module was imported; a failure is printed and the bridge still exits."""
    fem_run = sys.modules.get("freecad.maxfcagent.tools.fem_run")
    if fem_run is None:
        return
    try:
        fem_run._kill_all()
    except Exception:
        import traceback

        traceback.print_exc()


def main():
    _expose_package()
    from freecad.maxfcagent.bridge import Bridge

    state = {"stop": False}

    def request_stop(*_args):
        state["stop"] = True

    signal.signal(signal.SIGTERM, request_stop)
    _term_on_parent_death()
    if os.getppid() == 1:
        return 0  # the launcher is already gone

    bridge = Bridge().start()
    try:
        mode = os.fstat(0).st_mode
        if stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):

            def read_stdin():
                if not os.read(0, 4096):
                    request_stop()

            bridge.add_reader(0, read_stdin)
        print("MaxFCAgent bridge on 127.0.0.1:%d, bridge file %s" % (bridge.port, bridge.bridge_file))
        sys.stdout.flush()
        while not state["stop"]:
            bridge.poll(POLL_INTERVAL)
    finally:
        _stop_fem_solvers()  # first: a failing bridge.stop() must not leave solvers running
        bridge.stop()
    print("MaxFCAgent bridge stopped")
    return 0


# FreeCADCmd runs a script file with __name__ set to the file's base name, not "__main__".
if __name__ in ("__main__", "headless_serve"):
    try:
        code = main()
    except BaseException:
        import traceback

        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    # FreeCADCmd drops buffered output on sys.exit; flush, then leave hard.
    os._exit(code)
