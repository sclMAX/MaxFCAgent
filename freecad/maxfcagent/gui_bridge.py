# SPDX-License-Identifier: LGPL-3.0-only
"""The bridge inside the FreeCAD GUI (S8): served by a Qt timer on the main thread.

Every request, and so every registry call, runs on the Qt main thread, one at a time, in arrival order.
The bridge starts only when the user runs MaxFCAgent_StartBridge, which asks first, or connects the chat to an agent.
"""

import time

import FreeCAD as App
from PySide import QtCore

from . import path_policy
from .bridge import Bridge
from .i18n import translate

POLL_MS = 50
ERROR_LOG_INTERVAL = 10.0  # seconds between two reports of the same poll error
MAX_CONSECUTIVE_FAILURES = 100  # failing polls in a row (5 s at POLL_MS) before the bridge stops

_state = {"bridge": None, "timer": None, "busy": False, "quit_hooked": False, "stop_requested": False}
_errors = {"failures": 0, "last": None, "logged_at": 0.0, "repeats": 0}


def is_running():
    return _state["bridge"] is not None


def client_gone():
    """Whether the client of the request the bridge is running has left (``Bridge.client_gone``)."""
    return is_running() and _state["bridge"].client_gone()


def notice():
    """What the user is told when the bridge starts (S8, odd/tasks/release-0.1.md)."""
    return translate("MaxFCAgent", "Any agent or program of your user that connects to the MaxFCAgent bridge can "
                                   "inspect and change the open documents, and read and write files in the allowed "
                                   "folders.")


def start():
    """Start the bridge (if not running), say what a client can do, and print where its bridge file is."""
    bridge = _state["bridge"]
    if bridge is None:
        bridge = Bridge().start()
        timer = QtCore.QTimer()
        timer.setInterval(POLL_MS)
        timer.timeout.connect(_poll)
        timer.start()
        _state.update(bridge=bridge, timer=timer)
        _errors.update(failures=0, last=None, repeats=0)
        if not _state["quit_hooked"]:
            QtCore.QCoreApplication.instance().aboutToQuit.connect(stop)
            _state["quit_hooked"] = True
        App.Console.PrintMessage(notice() + "\n")
    App.Console.PrintMessage(
        "MaxFCAgent bridge listening on 127.0.0.1:%d. Bridge file: %s\n" % (bridge.port, bridge.bridge_file)
    )
    return bridge


def stop():
    """Stop the bridge and remove its bridge file; during a request, once that request ends. The folders the user
    allowed end at once, and so does a dialog that asks for one."""
    bridge, timer = _state["bridge"], _state["timer"]
    if bridge is None:
        return
    path_policy.end_approvals()
    if _state["busy"]:  # called from a nested event loop: closing the sockets now would break the request
        if not _state["stop_requested"]:
            App.Console.PrintMessage("MaxFCAgent bridge: stop deferred until the current request ends\n")
        _state["stop_requested"] = True
        return
    failed = False
    try:
        for what, step in (("the timer", timer.stop), ("the bridge", bridge.stop)):
            try:
                step()
            except Exception as exc:
                failed = True
                App.Console.PrintError("MaxFCAgent bridge: stopping %s failed: %s: %s\n"
                                       % (what, type(exc).__name__, exc))
    finally:
        _state.update(bridge=None, timer=None, stop_requested=False)
    if not failed:
        App.Console.PrintMessage("MaxFCAgent bridge stopped. Removed bridge file: %s\n" % bridge.bridge_file)


def _poll():
    # A tool may spin a nested event loop (recompute, view update); never start a second request inside it.
    if _state["busy"] or _state["bridge"] is None:
        return
    _state["busy"] = True
    try:
        _state["bridge"].poll(0)
    except Exception as exc:  # keep serving after an I/O failure
        _poll_failed("%s: %s" % (type(exc).__name__, exc))
    else:
        _errors["failures"] = 0
    finally:
        _state["busy"] = False
    if _state["stop_requested"]:
        stop()


def _poll_failed(error):
    """Report ``error`` at most once per ERROR_LOG_INTERVAL; stop after MAX_CONSECUTIVE_FAILURES in a row."""
    _errors["failures"] += 1
    if _errors["failures"] >= MAX_CONSECUTIVE_FAILURES:
        App.Console.PrintError(
            "MaxFCAgent bridge stopped after %d consecutive poll failures (last: %s). "
            "Start it again with MaxFCAgent > Start agent bridge, in the MaxFCAgent workbench.\n"
            % (_errors["failures"], error)
        )
        _state["stop_requested"] = True
        return
    now = time.monotonic()
    if error == _errors["last"] and now - _errors["logged_at"] < ERROR_LOG_INTERVAL:
        _errors["repeats"] += 1
        return
    repeats = ""
    if error == _errors["last"] and _errors["repeats"]:
        repeats = " (repeated %d more times)" % _errors["repeats"]
    App.Console.PrintError("MaxFCAgent bridge: %s%s\n" % (error, repeats))
    _errors.update(last=error, logged_at=now, repeats=0)
