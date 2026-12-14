"""S5-S7 chat dock (freecad/maxfcagent/chat/dock.py) with stubbed FreeCAD, FreeCADGui and PySide: no GUI."""

import importlib
import json
import os
import sys
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from test_chat_controller import FakeTurns  # noqa: E402


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class Widget:
    """Any Qt widget or layout: records its constructor args; unknown methods are mocks."""

    instances = []

    def __init__(self, *args, **kwargs):
        self.args = args
        Widget.instances.append(self)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        attr = mock.MagicMock(name=name)
        setattr(self, name, attr)
        return attr

    def closeEvent(self, event):
        pass


class QPushButton(Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.clicked = Signal()


def widget_class(name):
    return type(name, (Widget,), {})


class ByteArray:
    def __init__(self, data):
        self._data = data

    def data(self):
        return self._data


class QProcess:
    """Records what the transport does; tests emit its signals as Qt would."""

    instances = []

    class ProcessState:
        NotRunning, Starting, Running = 0, 1, 2

    class ProcessError:
        FailedToStart, Crashed = 0, 1

    class ExitStatus:
        NormalExit, CrashExit = 0, 1

    def __init__(self):
        self.readyReadStandardOutput = Signal()
        self.readyReadStandardError = Signal()
        self.finished = Signal()
        self.errorOccurred = Signal()
        self.program, self.arguments, self.cwd = None, None, None
        self.written = []
        self.stdout, self.stderr = b"", b""
        self.running = False
        self.calls = []
        QProcess.instances.append(self)

    def setProgram(self, program):
        self.program = program

    def setArguments(self, args):
        self.arguments = list(args)

    def setWorkingDirectory(self, cwd):
        self.cwd = cwd

    def start(self):
        self.calls.append("start")
        self.running = True

    def waitForStarted(self, ms):
        return self.running

    def state(self):
        return QProcess.ProcessState.Running if self.running else QProcess.ProcessState.NotRunning

    def write(self, data):
        self.written.append(bytes(data))
        return len(data)

    def readAllStandardOutput(self):
        data, self.stdout = self.stdout, b""
        return ByteArray(data)

    def readAllStandardError(self):
        data, self.stderr = self.stderr, b""
        return ByteArray(data)

    def errorString(self):
        return "No such file or directory"

    def closeWriteChannel(self):
        self.calls.append("closeWriteChannel")

    def terminate(self):
        self.calls.append("terminate")

    def kill(self):
        self.calls.append("kill")

    def waitForFinished(self, ms):
        self.calls.append("waitForFinished")
        if self.running:
            self.running = False
            self.finished.emit(-1 if "kill" in self.calls else 0, QProcess.ExitStatus.NormalExit)
        return True

    # test helpers

    def out(self, msg):
        self.stdout += json.dumps(dict(msg, jsonrpc="2.0")).encode("utf-8") + b"\n"
        self.readyReadStandardOutput.emit()

    def messages(self):
        return [json.loads(chunk.decode("utf-8")) for chunk in self.written]


class ChatDockTest(unittest.TestCase):
    def setUp(self):
        Widget.instances, QProcess.instances = [], []
        self.about_to_quit = Signal()
        app = types.SimpleNamespace(aboutToQuit=self.about_to_quit)
        qtcore = types.SimpleNamespace(QProcess=QProcess, Qt=mock.MagicMock(name="Qt"),
                                       QCoreApplication=types.SimpleNamespace(instance=lambda: app))
        qtwidgets = types.SimpleNamespace(QPushButton=QPushButton, **{name: widget_class(name) for name in (
            "QDockWidget", "QWidget", "QVBoxLayout", "QHBoxLayout", "QTextBrowser", "QPlainTextEdit", "QLabel")})
        self.main_window = mock.MagicMock(name="main_window")
        self.selection = []
        params = types.SimpleNamespace(GetString=lambda key, default="": sys.executable + " fake-agent.py")
        modules = {
            "FreeCAD": types.SimpleNamespace(ParamGet=lambda path: params, ActiveDocument=None,
                                             Console=mock.MagicMock()),
            "FreeCADGui": types.SimpleNamespace(
                getMainWindow=lambda: self.main_window,
                Selection=types.SimpleNamespace(getSelectionEx=lambda: list(self.selection))),
            "PySide": types.SimpleNamespace(QtCore=qtcore, QtWidgets=qtwidgets),
            "PySide.QtCore": qtcore,
            "PySide.QtWidgets": qtwidgets,
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("freecad.maxfcagent.chat.dock", "freecad.maxfcagent.gui_bridge", "freecad.maxfcagent.turns"):
            sys.modules.pop(name, None)
            self.addCleanup(sys.modules.pop, name, None)
        self.dock_module = importlib.import_module("freecad.maxfcagent.chat.dock")
        self.bridge_starts = 0
        self.turns = FakeTurns()
        for target, value in ((self.dock_module.gui_bridge, ("start", self.start_bridge)),
                              (self.dock_module, ("turns", self.turns))):
            patch = mock.patch.object(target, *value)
            patch.start()
            self.addCleanup(patch.stop)

    def start_bridge(self):
        self.bridge_starts += 1
        return types.SimpleNamespace(bridge_file="/run/test/bridge.json")

    def open(self):
        dock = self.dock_module.open_chat()
        return dock, QProcess.instances[-1]

    def ready(self):
        dock, proc = self.open()
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        return dock, proc

    def test_open_chat_starts_bridge_and_agent_once(self):
        dock, proc = self.open()
        self.assertEqual(self.bridge_starts, 1)
        self.assertEqual((proc.program, proc.arguments, proc.cwd),
                         (sys.executable, ["fake-agent.py"], os.path.expanduser("~")))
        self.assertEqual(proc.messages()[0]["method"], "initialize")
        self.main_window.addDockWidget.assert_called_once()
        self.assertIs(self.main_window.addDockWidget.call_args[0][1], dock)
        self.assertEqual(len(self.about_to_quit.slots), 1)
        again = self.dock_module.open_chat()
        self.assertIs(again, dock)
        self.assertEqual((len(QProcess.instances), self.bridge_starts), (1, 1))
        self.assertEqual(len(self.about_to_quit.slots), 1)

    def test_closing_the_dock_terminates_the_agent(self):
        dock, proc = self.ready()
        dock.closeEvent(mock.MagicMock(name="event"))
        self.assertIn("terminate", proc.calls)
        self.assertFalse(proc.running)
        self.assertFalse(dock.controller.can_send)
        self.dock_module.open_chat()
        self.assertEqual(len(QProcess.instances), 2, "reopening starts a fresh agent")

    def test_quitting_freecad_terminates_the_agent(self):
        dock, proc = self.ready()
        self.about_to_quit.emit()
        self.assertIn("terminate", proc.calls)
        self.assertFalse(proc.running)

    def test_stubborn_agent_is_killed(self):
        dock, proc = self.ready()

        def wait(ms):  # ignores SIGTERM until killed
            proc.calls.append("waitForFinished")
            return "kill" in proc.calls

        proc.waitForFinished = wait
        dock.controller.close()
        self.assertEqual(proc.calls, ["start", "closeWriteChannel", "terminate", "waitForFinished", "kill",
                                      "waitForFinished"])

    def test_exit_reports_code_and_stderr_and_ends_the_turn(self):
        dock, proc = self.ready()
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        self.assertEqual(self.turns.calls, ["begin"])
        proc.stderr = b"fatal: not logged in\n"
        proc.readyReadStandardError.emit()
        proc.running = False
        proc.finished.emit(1, QProcess.ExitStatus.NormalExit)
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors[0], "agent exited with code 1")
        self.assertEqual(errors[-1], "Agent stderr (last lines):\nfatal: not logged in")
        self.assertEqual(self.turns.calls, ["begin", "end"])

    def test_failed_start_is_reported(self):
        def fail(proc, ms):
            proc.running = False
            proc.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
            return False

        with mock.patch.object(QProcess, "waitForStarted", fail):
            dock = self.dock_module.open_chat()
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors[0], "could not start the agent %s: No such file or directory" % sys.executable)
        self.assertEqual(QProcess.instances[-1].written, [], "nothing is sent to a process that did not start")
        self.assertFalse(dock.controller.can_send)

    def test_permission_button_click_answers_that_option_only(self):
        dock, proc = self.ready()
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        proc.out({"id": 9, "method": "session/request_permission", "params": {
            "sessionId": "sess_1", "toolCall": {"toolCallId": "c1", "title": "Pad"}, "options": [
                {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]}})
        buttons = {b.args[0]: b for b in Widget.instances if isinstance(b, QPushButton) and b.args}
        self.assertNotIn(9, [m.get("id") for m in proc.messages() if "result" in m], "no answer before a click")
        buttons["Reject"].clicked.emit()
        answers = [m for m in proc.messages() if "result" in m]
        self.assertEqual(answers, [{"jsonrpc": "2.0", "id": 9,
                                    "result": {"outcome": {"outcome": "selected", "optionId": "reject-once"}}}])
        buttons["Allow once"].clicked.emit()  # a stale button of the answered request
        self.assertEqual(len([m for m in proc.messages() if "result" in m]), 1)

    def test_undo_button_shows_turn_error(self):
        dock, proc = self.ready()
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        proc.out({"id": proc.messages()[-1]["id"], "result": {"stopReason": "end_turn"}})
        dock.undo_button.setEnabled.assert_called_with(True)
        self.turns.undo_error = "the turn left no undo steps"
        dock.undo_button.clicked.emit()
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["the turn left no undo steps"])

    def test_commands_register_the_chat_next_to_the_bridge_commands(self):
        added = {}
        sys.modules["FreeCADGui"].addCommand = lambda name, command: added.update({name: command})
        sys.modules.pop("freecad.maxfcagent.commands", None)
        self.addCleanup(sys.modules.pop, "freecad.maxfcagent.commands", None)
        commands = importlib.import_module("freecad.maxfcagent.commands")
        commands.register()
        self.assertEqual(sorted(added), sorted(commands.COMMANDS))
        self.assertEqual(commands.COMMANDS,
                         ["MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge"])
        self.assertIsInstance(added["MaxFCAgent_StartBridge"], commands.StartBridge)
        self.assertIsInstance(added["MaxFCAgent_StopBridge"], commands.StopBridge)
        added["MaxFCAgent_OpenChat"].Activated()
        self.assertEqual(len(QProcess.instances), 1, "the chat opened and started one agent")
        self.assertEqual(self.bridge_starts, 1)


if __name__ == "__main__":
    unittest.main()
