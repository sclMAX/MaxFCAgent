"""S5 GUI bridge lifecycle (gui_bridge.py) with stubbed FreeCAD, PySide and Bridge: host python, no GUI."""

import importlib
import os
import sys
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)


class Console:
    def __init__(self):
        self.messages, self.errors = [], []

    def PrintMessage(self, text):
        self.messages.append(text)

    def PrintError(self, text):
        self.errors.append(text)


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class QTimer:
    instances = []

    def __init__(self):
        self.timeout = Signal()
        self.active = False
        self.stop_error = None
        QTimer.instances.append(self)

    def setInterval(self, ms):
        self.interval = ms

    def start(self):
        self.active = True

    def stop(self):
        if self.stop_error:
            raise self.stop_error
        self.active = False

    def fire(self):
        """One timer tick, as Qt delivers it."""
        for slot in self.timeout.slots:
            slot()


class FakeBridge:
    """Stands in for bridge.Bridge; ``on_poll`` scripts what one poll does."""

    instances = []

    def __init__(self):
        self.port = 4321
        self.bridge_file = "/run/test/bridge.json"
        self.polls = 0
        self.stops = 0
        self.on_poll = None
        self.stop_error = None
        FakeBridge.instances.append(self)

    def start(self):
        return self

    def poll(self, timeout=0):
        self.polls += 1
        if self.on_poll:
            self.on_poll()

    def stop(self):
        self.stops += 1
        if self.stop_error:
            raise self.stop_error


class GuiBridgeTest(unittest.TestCase):
    def setUp(self):
        QTimer.instances, FakeBridge.instances = [], []
        self.console = Console()
        self.about_to_quit = Signal()
        app = types.SimpleNamespace(aboutToQuit=self.about_to_quit)
        qtcore = types.SimpleNamespace(QTimer=QTimer, QCoreApplication=types.SimpleNamespace(instance=lambda: app))
        modules = {
            "FreeCAD": types.SimpleNamespace(Console=self.console),
            "PySide": types.SimpleNamespace(QtCore=qtcore),
            "PySide.QtCore": qtcore,
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop("freecad.maxfcagent.gui_bridge", None)
        self.gui = importlib.import_module("freecad.maxfcagent.gui_bridge")
        self.addCleanup(sys.modules.pop, "freecad.maxfcagent.gui_bridge", None)
        bridge_patch = mock.patch.object(self.gui, "Bridge", FakeBridge)
        bridge_patch.start()
        self.addCleanup(bridge_patch.stop)

    def start(self):
        bridge = self.gui.start()
        return bridge, QTimer.instances[-1]

    def test_start_is_idempotent(self):
        first, timer = self.start()
        second = self.gui.start()
        self.assertIs(first, second)
        self.assertEqual((len(FakeBridge.instances), len(QTimer.instances)), (1, 1))
        self.assertTrue(timer.active)
        self.assertEqual(self.about_to_quit.slots, [self.gui.stop], "quit hook connected once")
        self.assertTrue(self.gui.is_running())

    def test_starting_it_says_what_a_program_that_connects_can_do(self):
        """S8 (odd/tasks/release-0.1.md): the chat starts it without a dialog, so the report view says it."""
        self.start()
        self.gui.start()  # it runs already: not said again
        self.assertEqual(self.console.messages.count(self.gui.notice() + "\n"), 1)
        for words in ("Any agent or program of your user", "inspect and change the open documents",
                      "read and write files in the allowed folders"):
            self.assertIn(words, self.gui.notice())

    def test_stopping_it_ends_the_approvals_also_during_a_request(self):
        """S6 (odd/tasks/release-0.1.md): that closes a dialog that is open, and what it answers is not kept."""
        bridge, timer = self.start()
        with mock.patch.object(self.gui.path_policy, "end_approvals") as end:
            self.gui.stop()
            end.assert_called_once_with()
            bridge, timer = self.start()
            end.reset_mock()
            seen = []

            def stop_inside():
                self.gui.stop()
                seen.append(end.call_count)

            bridge.on_poll = stop_inside
            timer.fire()
        self.assertEqual(seen, [1], "at once, although the stop itself waits for the request")
        self.assertFalse(self.gui.is_running())

    def test_client_gone_is_the_running_bridges(self):
        self.assertFalse(self.gui.client_gone())
        bridge, _timer = self.start()
        for gone in (True, False):
            bridge.client_gone = lambda gone=gone: gone
            self.assertEqual(self.gui.client_gone(), gone)

    def test_stop_when_not_running_is_a_noop(self):
        self.gui.stop()
        self.assertFalse(self.gui.is_running())
        self.assertEqual((self.console.messages, self.console.errors), ([], []))
        self.assertEqual(FakeBridge.instances, [])

    def test_stop_stops_timer_and_bridge(self):
        bridge, timer = self.start()
        self.gui.stop()
        self.assertFalse(self.gui.is_running())
        self.assertEqual((bridge.stops, timer.active), (1, False))
        self.assertIn("MaxFCAgent bridge stopped. Removed bridge file: /run/test/bridge.json\n", self.console.messages)

    def test_stop_is_exception_safe(self):
        bridge, timer = self.start()
        timer.stop_error = RuntimeError("timer gone")
        bridge.stop_error = OSError("cannot remove")
        self.gui.stop()  # does not raise
        self.assertFalse(self.gui.is_running(), "state cleared although stopping failed")
        self.assertEqual(bridge.stops, 1, "the bridge is stopped although the timer failed")
        self.assertEqual(self.console.errors, [
            "MaxFCAgent bridge: stopping the timer failed: RuntimeError: timer gone\n",
            "MaxFCAgent bridge: stopping the bridge failed: OSError: cannot remove\n",
        ])
        self.assertFalse(any("Removed bridge file" in m for m in self.console.messages))
        self.gui.start()
        self.assertEqual(len(FakeBridge.instances), 2, "a new bridge can start afterwards")

    def test_busy_guard_never_nests_a_second_request(self):
        bridge, timer = self.start()
        bridge.on_poll = timer.fire  # a tool spins a nested event loop: the timer fires inside the request
        timer.fire()
        self.assertEqual(bridge.polls, 1)
        bridge.on_poll = None
        timer.fire()
        self.assertEqual(bridge.polls, 2, "the guard is released after the request")

    def test_serving_continues_after_an_exception(self):
        bridge, timer = self.start()

        def fail():
            raise OSError("socket trouble")

        bridge.on_poll = fail
        timer.fire()
        self.assertEqual(self.console.errors, ["MaxFCAgent bridge: OSError: socket trouble\n"])
        bridge.on_poll = None
        timer.fire()
        self.assertEqual(bridge.polls, 2)
        self.assertTrue(self.gui.is_running())

    def test_stop_during_a_request_is_deferred_until_it_ends(self):
        bridge, timer = self.start()
        seen = {}

        def stop_inside():
            self.gui.stop()  # e.g. the Stop command, run from a nested event loop
            seen.update(stops=bridge.stops, running=self.gui.is_running(), timer=timer.active)

        bridge.on_poll = stop_inside
        timer.fire()
        self.assertEqual(seen, {"stops": 0, "running": True, "timer": True}, "nothing stopped mid-request")
        self.assertIn("MaxFCAgent bridge: stop deferred until the current request ends\n", self.console.messages)
        self.assertEqual((bridge.stops, timer.active, self.gui.is_running()), (1, False, False))

    def test_repeated_identical_errors_are_rate_limited(self):
        bridge, timer = self.start()

        def fail():
            raise OSError("socket trouble")

        bridge.on_poll = fail
        clock = mock.Mock(return_value=100.0)
        with mock.patch.object(self.gui.time, "monotonic", clock):
            for _ in range(5):
                timer.fire()
            self.assertEqual(self.console.errors, ["MaxFCAgent bridge: OSError: socket trouble\n"])
            clock.return_value = 100.0 + self.gui.ERROR_LOG_INTERVAL
            timer.fire()
        self.assertEqual(self.console.errors[1],
                         "MaxFCAgent bridge: OSError: socket trouble (repeated 4 more times)\n")
        self.assertEqual(len(self.console.errors), 2)

    def test_bridge_stops_after_too_many_consecutive_failures(self):
        bridge, timer = self.start()

        def fail():
            raise OSError("socket trouble")

        bridge.on_poll = fail
        for _ in range(self.gui.MAX_CONSECUTIVE_FAILURES - 1):
            timer.fire()
        bridge.on_poll = None
        timer.fire()  # a success resets the count
        bridge.on_poll = fail
        for _ in range(self.gui.MAX_CONSECUTIVE_FAILURES - 1):
            timer.fire()
        self.assertTrue(self.gui.is_running())
        timer.fire()
        self.assertFalse(self.gui.is_running())
        self.assertEqual((bridge.stops, timer.active), (1, False))
        self.assertEqual(self.console.errors[-1],
                         "MaxFCAgent bridge stopped after %d consecutive poll failures (last: OSError: socket "
                         "trouble). Start it again with MaxFCAgent > Start agent bridge, in the MaxFCAgent "
                         "workbench.\n" % self.gui.MAX_CONSECUTIVE_FAILURES)


if __name__ == "__main__":
    unittest.main()
