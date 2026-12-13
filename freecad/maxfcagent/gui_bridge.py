# SPDX-License-Identifier: LGPL-3.0-only
"""The bridge inside the FreeCAD GUI (S8): served by a Qt timer on the main thread.

Every request, and so every registry call, runs on the Qt main thread, one at a time, in arrival order.
The bridge starts only when the user runs MaxFCAgent_StartBridge.
"""

import FreeCAD as App
from PySide import QtCore

from .bridge import Bridge

POLL_MS = 50

_state = {"bridge": None, "timer": None, "busy": False, "quit_hooked": False}


def is_running():
    return _state["bridge"] is not None


def start():
    """Start the bridge (if not running) and print where its bridge file is."""
    bridge = _state["bridge"]
    if bridge is None:
        bridge = Bridge().start()
        timer = QtCore.QTimer()
        timer.setInterval(POLL_MS)
        timer.timeout.connect(_poll)
        timer.start()
        _state.update(bridge=bridge, timer=timer)
        if not _state["quit_hooked"]:
            QtCore.QCoreApplication.instance().aboutToQuit.connect(stop)
            _state["quit_hooked"] = True
    App.Console.PrintMessage(
        "MaxFCAgent bridge listening on 127.0.0.1:%d. Bridge file: %s\n" % (bridge.port, bridge.bridge_file)
    )
    return bridge


def stop():
    """Stop the bridge and remove its bridge file."""
    bridge, timer = _state["bridge"], _state["timer"]
    if bridge is None:
        return
    timer.stop()
    bridge.stop()
    _state.update(bridge=None, timer=None)
    App.Console.PrintMessage("MaxFCAgent bridge stopped. Removed bridge file: %s\n" % bridge.bridge_file)


def _poll():
    # A tool may spin a nested event loop (recompute, view update); never start a second request inside it.
    if _state["busy"] or _state["bridge"] is None:
        return
    _state["busy"] = True
    try:
        _state["bridge"].poll(0)
    except Exception as exc:  # keep serving after an I/O failure
        App.Console.PrintError("MaxFCAgent bridge: %s: %s\n" % (type(exc).__name__, exc))
    finally:
        _state["busy"] = False
