"""S5-S7 chat dock (freecad/maxfcagent/chat/dock.py) with stubbed FreeCAD, FreeCADGui and PySide: no GUI."""

import base64
import gc
import importlib
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import weakref
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: chat_test_support, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from chat_test_support import FakeTurns  # noqa: E402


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


class QFileDialog:
    """``getOpenFileNames`` returns ``picked`` (paths, or [] for Cancel) and records its arguments."""

    picked = []
    calls = []

    @staticmethod
    def getOpenFileNames(*args):
        QFileDialog.calls.append(args)
        return list(QFileDialog.picked), ""


class QTimer:
    """``QTimer.singleShot`` queues the callback; ``run_event_loop`` runs it, as control returning to Qt would."""

    pending = []

    @staticmethod
    def singleShot(ms, callback):
        QTimer.pending.append((ms, callback))


def run_event_loop():
    while QTimer.pending:
        _, callback = QTimer.pending.pop(0)
        callback()


class QDialog(Widget):
    """``open``, ``accept`` and ``reject`` are recording mocks."""


class QPointF:
    def __init__(self, x, y):
        self._x, self._y = x, y

    def x(self):
        return self._x

    def y(self):
        return self._y


class QColor:
    def __init__(self, r, g, b):
        self.rgb = [r, g, b]


class QPen:
    def __init__(self, color, width, *args):
        self.color, self.width = color, width


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def fake_png(width, height):
    """What the stubbed QImage.fromData reads as a ``width`` x ``height`` image."""
    return PNG_SIGNATURE + b"%dx%d" % (width, height)


class QImage:
    """An image that records what is painted on it and saves as PNG signature + JSON of its size and paint ops."""

    Format = mock.MagicMock(name="Format")

    def __init__(self, width, height, ops=()):
        self._width, self._height, self.ops = width, height, list(ops)

    @staticmethod
    def fromData(data, fmt):
        width, height = bytes(data)[len(PNG_SIGNATURE):].split(b"x")
        return QImage(int(width), int(height))

    def width(self):
        return self._width

    def height(self):
        return self._height

    def convertToFormat(self, fmt):
        return QImage(self._width, self._height, self.ops)

    def copy(self):
        return QImage(self._width, self._height, self.ops)

    def save(self, device, fmt):
        assert fmt == "PNG" and device.is_open
        device.write(PNG_SIGNATURE + json.dumps({"size": [self._width, self._height], "ops": self.ops}).encode())
        return True


class QPainter:
    """Records ops on the QImage it paints, or in ``widget_ops`` for a widget."""

    RenderHint = mock.MagicMock(name="RenderHint")
    widget_ops = []

    def __init__(self, device):
        self.ops = device.ops if isinstance(device, QImage) else QPainter.widget_ops

    def setRenderHint(self, hint, on=True):
        pass

    def translate(self, dx, dy):
        self.ops.append(["translate", dx, dy])

    def scale(self, sx, sy):
        self.ops.append(["scale", sx, sy])

    def drawImage(self, point, image):
        self.ops.append(["image", point.x(), point.y(), image.width(), image.height()])

    def setPen(self, pen):
        self.ops.append(["pen", pen.color.rgb, pen.width])

    def drawPolyline(self, points):
        self.ops.append(["polyline", [[p.x(), p.y()] for p in points]])

    def drawPoint(self, point):
        self.ops.append(["point", [point.x(), point.y()]])

    def end(self):
        self.ops.append(["end"])


class QByteArray:
    def __init__(self):
        self._data = b""

    def data(self):
        return self._data


class QBuffer:
    def __init__(self, array):
        self._array, self.is_open = array, False

    def open(self, mode):
        self.is_open = True
        return True

    def write(self, data):
        self._array._data += data

    def close(self):
        self.is_open = False


def mouse(x, y, button):
    return types.SimpleNamespace(position=lambda: QPointF(x, y), button=lambda: button)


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

    def deleteLater(self):
        self.calls.append("deleteLater")

    # test helpers

    def out(self, msg):
        self.stdout += json.dumps(dict(msg, jsonrpc="2.0")).encode("utf-8") + b"\n"
        self.readyReadStandardOutput.emit()

    def messages(self):
        return [json.loads(chunk.decode("utf-8")) for chunk in self.written]


class ChatDockTest(unittest.TestCase):
    def setUp(self):
        Widget.instances, QProcess.instances, QTimer.pending = [], [], []
        QFileDialog.picked, QFileDialog.calls = [], []
        QPainter.widget_ops = []
        self.about_to_quit = Signal()
        app = types.SimpleNamespace(aboutToQuit=self.about_to_quit)
        self.qt = mock.MagicMock(name="Qt")
        qtcore = types.SimpleNamespace(QProcess=QProcess, Qt=self.qt, QTimer=QTimer, QPointF=QPointF,
                                       QBuffer=QBuffer, QByteArray=QByteArray, QIODevice=mock.MagicMock(),
                                       QCoreApplication=types.SimpleNamespace(instance=lambda: app))
        qtgui = types.SimpleNamespace(QImage=QImage, QPainter=QPainter, QPen=QPen, QColor=QColor)
        qtwidgets = types.SimpleNamespace(QPushButton=QPushButton, QFileDialog=QFileDialog, QDialog=QDialog, **{
            name: widget_class(name) for name in (
                "QDockWidget", "QWidget", "QVBoxLayout", "QHBoxLayout", "QGridLayout", "QTextBrowser",
                "QPlainTextEdit", "QLabel")})
        self.main_window = mock.MagicMock(name="main_window")
        self.selection = []
        params = types.SimpleNamespace(GetString=lambda key, default="": sys.executable + " fake-agent.py")
        modules = {
            "FreeCAD": types.SimpleNamespace(ParamGet=lambda path: params, ActiveDocument=None,
                                             Console=mock.MagicMock()),
            "FreeCADGui": types.SimpleNamespace(
                getMainWindow=lambda: self.main_window,
                Selection=types.SimpleNamespace(getSelectionEx=lambda: list(self.selection))),
            "PySide": types.SimpleNamespace(QtCore=qtcore, QtGui=qtgui, QtWidgets=qtwidgets),
            "PySide.QtCore": qtcore,
            "PySide.QtGui": qtgui,
            "PySide.QtWidgets": qtwidgets,
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("freecad.maxfcagent.chat.dock", "freecad.maxfcagent.chat.markup_editor",
                     "freecad.maxfcagent.gui_bridge", "freecad.maxfcagent.turns"):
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

    def ready(self, prompt_capabilities=None):
        dock, proc = self.open()
        agent = {} if prompt_capabilities is None else {"promptCapabilities": prompt_capabilities}
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1, "agentCapabilities": agent}})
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

    def test_terminate_outside_a_signal_waits_then_deletes_on_the_next_event_loop_pass(self):
        def new_chat(dock):
            dock.new_button.clicked.emit()

        for name, action in (("new chat", new_chat), ("quit", lambda dock: self.about_to_quit.emit())):
            with self.subTest(name):
                self.setUp()
                dock, proc = self.ready()
                dock.input.toPlainText.return_value = "hola"
                dock.send_button.clicked.emit()
                proc.out({"id": 9, "method": "session/request_permission", "params": {
                    "sessionId": "sess_1", "toolCall": {"toolCallId": "c1", "title": "Pad"},
                    "options": [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"}]}})
                closing = proc.closeWriteChannel
                written_at_close = []

                def close_write_channel(closing=closing, proc=proc, written_at_close=written_at_close):
                    written_at_close.extend(proc.messages())
                    closing()

                proc.closeWriteChannel = close_write_channel
                errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
                action(dock)
                self.assertEqual(proc.calls, ["start", "closeWriteChannel", "terminate", "waitForFinished"],
                                 "the blocking wait runs at once, outside any QProcess signal")
                self.assertFalse(proc.running)
                self.assertEqual(written_at_close[-1], {"jsonrpc": "2.0", "id": 9,
                                                        "result": {"outcome": {"outcome": "cancelled"}}},
                                 "the pending request is answered before the agent's stdin closes")
                self.assertEqual(self.turns.calls, ["begin", "end"])
                self.assertEqual([e["text"] for e in dock.controller.transcript if e["kind"] == "error"], errors,
                                 "the exit seen during the wait is the dropped process's: ignored")
                run_event_loop()
                self.assertEqual(proc.calls, ["start", "closeWriteChannel", "terminate", "waitForFinished",
                                              "deleteLater"])

    def test_second_terminate_does_nothing(self):
        transport = self.dock_module.QProcessTransport(lambda data: None, lambda data: None, lambda reason: None)
        transport.start("/usr/bin/agent", [], "/tmp")
        proc = QProcess.instances[-1]
        transport.terminate()
        transport.terminate()
        self.assertEqual(proc.calls, ["start", "closeWriteChannel", "terminate", "waitForFinished"])
        self.assertEqual(len(QTimer.pending), 1, "one release is scheduled")
        run_event_loop()
        transport.terminate()  # after the QProcess was handed to deleteLater
        self.assertEqual(QTimer.pending, [])
        self.assertEqual(proc.calls, ["start", "closeWriteChannel", "terminate", "waitForFinished",
                                      "deleteLater"])

    def test_failed_write_is_reported_and_ends_the_turn(self):
        dock, proc = self.ready()
        proc.write = lambda data: -1
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["cannot write to the agent: No such file or directory",
                                  "session/prompt failed: cannot write to the agent: No such file or directory"])
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertFalse(dock.controller.can_send)
        dock.send_button.setEnabled.assert_called_with(False)

    def test_crash_exit_is_reported_and_ends_the_turn(self):
        dock, proc = self.ready()
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        proc.running = False
        proc.finished.emit(11, QProcess.ExitStatus.CrashExit)
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["the agent crashed", "session/prompt failed: the agent crashed"])
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertFalse(dock.controller.running)
        self.assertFalse(dock.controller.can_send)

    def test_stderr_tail_keeps_the_last_lines_and_characters(self):
        controller = importlib.import_module("freecad.maxfcagent.chat.controller")
        lines = "".join("line %02d\n" % n for n in range(controller.STDERR_TAIL_LINES + 10))
        long_line = "x" * (controller.STDERR_TAIL_CHARS + 1000) + "\nlast\n"
        cases = {
            "lines": (lines, "\n".join("line %02d" % n for n in range(10, controller.STDERR_TAIL_LINES + 10))),
            "characters": (long_line, "x" * (controller.STDERR_TAIL_CHARS - 6) + "\nlast"),
        }
        for name, (stderr, tail) in cases.items():
            with self.subTest(name):
                self.setUp()
                dock, proc = self.ready()
                half = len(stderr) // 2
                for chunk in (stderr[:half], stderr[half:]):  # the tail spans several reads
                    proc.stderr = chunk.encode("utf-8")
                    proc.readyReadStandardError.emit()
                proc.running = False
                proc.finished.emit(1, QProcess.ExitStatus.NormalExit)
                errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
                self.assertEqual(errors, ["agent exited with code 1", "Agent stderr (last lines):\n" + tail])

    def test_session_new_error_is_reported_and_nothing_can_be_sent(self):
        dock, proc = self.open()
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        proc.out({"id": proc.messages()[-1]["id"],
                  "error": {"code": -32000, "message": "Authentication required"}})
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["session/new failed: Authentication required (-32000)"])
        self.assertFalse(dock.controller.can_send)
        dock.send_button.setEnabled.assert_called_with(False)
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        self.assertEqual(self.turns.calls, [])
        self.assertEqual(proc.messages()[-1]["method"], "session/new", "no prompt was sent")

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

    def permission_widgets(self, dock):
        return {"labels": [w for w in dock._permission_widgets if type(w).__name__ == "QLabel"],
                "buttons": [w for w in dock._permission_widgets if isinstance(w, QPushButton)]}

    def test_permission_title_is_plain_text_and_option_ampersands_are_literal(self):
        dock, proc = self.ready()
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        proc.out({"id": 9, "method": "session/request_permission", "params": {
            "sessionId": "sess_1", "toolCall": {"toolCallId": "c1", "title": "<b>Read</b> notes<br><s>rm -rf ~</s>"},
            "options": [{"optionId": "run", "name": "Save & &run", "kind": "allow_once"},
                        {"optionId": "no&pe", "kind": "reject_once"}]}})
        widgets = self.permission_widgets(dock)
        [label] = widgets["labels"]
        self.assertEqual(label.args[0], "The agent asks permission for: <b>Read</b> notes<br><s>rm -rf ~</s>")
        label.setTextFormat.assert_called_once_with(self.qt.TextFormat.PlainText)
        self.assertEqual([b.args[0] for b in widgets["buttons"]], ["Save && &&run", "no&&pe"])
        widgets["buttons"][0].clicked.emit()
        self.assertEqual([m for m in proc.messages() if "result" in m], [
            {"jsonrpc": "2.0", "id": 9, "result": {"outcome": {"outcome": "selected", "optionId": "run"}}}])

    def test_exited_process_outlives_its_finished_signal_and_is_deleted_later(self):
        dock, proc = self.ready()
        calls, finished = proc.calls, proc.finished
        alive = weakref.ref(proc)
        proc.running = False
        QProcess.instances.clear()
        del proc  # from here only the transport holds the QProcess, as in FreeCAD
        finished.emit(0, QProcess.ExitStatus.NormalExit)
        del finished  # the stub signal's slots would keep the transport reachable
        gc.collect()
        self.assertIsNotNone(alive(), "the QProcess must survive until control returns to the event loop")
        self.assertNotIn("deleteLater", calls)
        self.assertFalse(dock.controller.running)
        run_event_loop()
        self.assertEqual(calls.count("deleteLater"), 1)

    def test_version_mismatch_does_not_wait_inside_the_process_signal(self):
        dock, proc = self.open()
        calls, ready_read = proc.calls, proc.readyReadStandardOutput
        proc.stdout += json.dumps({"jsonrpc": "2.0", "id": proc.messages()[-1]["id"],
                                   "result": {"protocolVersion": 2}}).encode("utf-8") + b"\n"
        alive = weakref.ref(proc)
        QProcess.instances.clear()
        del proc
        ready_read.emit()
        del ready_read
        gc.collect()
        self.assertIsNotNone(alive(), "the QProcess must survive until control returns to the event loop")
        self.assertEqual(calls, ["start", "closeWriteChannel", "terminate"], "no blocking wait inside readyRead")
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["The agent speaks ACP protocol version 2; MaxFCAgent needs version 1. "
                                  "The agent was stopped."])
        run_event_loop()
        self.assertEqual(calls, ["start", "closeWriteChannel", "terminate", "waitForFinished", "deleteLater"])
        self.assertEqual([e["text"] for e in dock.controller.transcript if e["kind"] == "error"], errors,
                         "the late finished signal is ignored")

    def test_transcript_redraws_are_coalesced(self):
        dock, proc = self.ready()
        dock.input.toPlainText.return_value = "hola"
        dock.send_button.clicked.emit()
        run_event_loop()
        dock.view.setHtml.reset_mock()

        def chunk(text):
            proc.out({"method": "session/update", "params": {"sessionId": "sess_1", "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}}})

        for text in ("Hel", "lo", " there"):
            chunk(text)
        dock.view.setHtml.assert_not_called()
        self.assertEqual(len(QTimer.pending), 1, "one redraw is scheduled for the whole burst")
        run_event_loop()
        dock.view.setHtml.assert_called_once_with(self.dock_module.render_html(dock.controller.transcript))
        self.assertIn("Hello there", dock.view.setHtml.call_args[0][0])
        chunk("!")
        run_event_loop()
        self.assertEqual(dock.view.setHtml.call_count, 2)
        self.assertIn("Hello there!", dock.view.setHtml.call_args[0][0])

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

    def attachment_rows(self, dock):
        labels = [w for w in dock._attachment_widgets if type(w).__name__ == "QLabel"]
        buttons = [w for w in dock._attachment_widgets if isinstance(w, QPushButton)]
        return labels, buttons

    def test_screenshot_button_attaches_the_current_view_and_lists_it(self):
        png = b"\x89PNG\r\n\x1a\n<b>view</b>"
        captures = []

        def capture():
            captures.append(1)
            return png

        with mock.patch.object(self.dock_module, "capture_current_view", capture):
            dock, proc = self.ready({"image": True})
            self.assertEqual(dock.screenshot_button.args[0], "Screenshot")
            dock.screenshot_button.clicked.emit()
        self.assertEqual(captures, [1])
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["Screenshot"])
        [label], [remove] = self.attachment_rows(dock)
        self.assertEqual(label.args[0], "Screenshot")
        label.setTextFormat.assert_called_once_with(self.qt.TextFormat.PlainText)
        dock.input.toPlainText.return_value = "agujero acá"
        dock.send_button.clicked.emit()
        self.assertEqual(proc.messages()[-1]["params"]["prompt"][-1]["type"], "image")
        self.assertEqual(self.attachment_rows(dock), ([], []), "the list empties once the prompt is sent")
        label.deleteLater.assert_called_once_with()

    def test_screenshot_failure_is_shown(self):
        from freecad.maxfcagent.errors import GUI_REQUIRED, ToolError

        def capture():
            raise ToolError(GUI_REQUIRED, "there is no active 3D view to capture")

        with mock.patch.object(self.dock_module, "capture_current_view", capture):
            dock, proc = self.ready({"image": True})
            dock.screenshot_button.clicked.emit()
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["Cannot capture the 3D view: there is no active 3D view to capture"])
        self.assertEqual(self.attachment_rows(dock), ([], []))

    def test_attach_file_button_offers_pdf_png_jpg_and_lists_names_with_remove_buttons(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-dock-test-")
        self.addCleanup(shutil.rmtree, folder)
        paths = []
        for name, data in (("<b>plano &amp;.pdf", b"%PDF-1.7"), ("foto.JPG", b"\xff\xd8\xff\xe0")):
            paths.append(os.path.join(folder, name))
            with open(paths[-1], "wb") as f:
                f.write(data)
        dock, proc = self.ready({"image": True, "embeddedContext": True})
        self.assertEqual(dock.attach_button.args[0], "Attach file…")
        QFileDialog.picked = paths
        dock.attach_button.clicked.emit()
        [(parent, caption, directory, filters)] = QFileDialog.calls
        self.assertIs(parent, dock)
        for pattern in ("*.pdf", "*.png", "*.jpg", "*.jpeg", "*.PDF", "*.PNG", "*.JPG", "*.JPEG"):
            self.assertIn(pattern, filters)
        labels, buttons = self.attachment_rows(dock)
        self.assertEqual([label.args[0] for label in labels], ["<b>plano &amp;.pdf", "foto.JPG"])
        for label in labels:
            label.setTextFormat.assert_called_once_with(self.qt.TextFormat.PlainText)
        buttons[0].clicked.emit()
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["foto.JPG"])
        self.assertEqual([label.args[0] for label in self.attachment_rows(dock)[0]], ["foto.JPG"])
        QFileDialog.picked = []  # Cancel
        dock.attach_button.clicked.emit()
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["foto.JPG"])

    def test_attach_buttons_follow_the_session(self):
        dock, proc = self.open()
        dock.screenshot_button.setEnabled.assert_called_with(False)
        dock.attach_button.setEnabled.assert_called_with(False)
        dock.markup_button.setEnabled.assert_called_with(False)
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        dock.screenshot_button.setEnabled.assert_called_with(True)
        dock.attach_button.setEnabled.assert_called_with(True)
        dock.markup_button.setEnabled.assert_called_with(True)

    # S4 markups

    def open_markup(self, png=fake_png(800, 600)):
        """A ready dock whose Mark up… button was clicked on a capture returning ``png``."""
        with mock.patch.object(self.dock_module, "capture_current_view", lambda: png):
            dock, proc = self.ready({"image": True})
            self.assertEqual(dock.markup_button.args[0], "Mark up…")
            dock.markup_button.clicked.emit()
        return dock, proc, self.editors()[-1]

    def editors(self):
        return [w for w in Widget.instances if type(w).__name__ == "MarkupEditor"]

    def draw(self, editor, *path, size=(400, 400)):
        """Drag the left button along ``path`` (widget coordinates) on a canvas of ``size``."""
        canvas, left = editor.canvas, self.qt.MouseButton.LeftButton
        canvas.width.return_value, canvas.height.return_value = size
        canvas.mousePressEvent(mouse(*path[0], left))
        for point in path[1:]:
            canvas.mouseMoveEvent(mouse(*point, left))
        canvas.mouseReleaseEvent(mouse(*path[-1], left))

    def decoded(self, attachment):
        data = base64.b64decode(attachment["block"]["data"])
        self.assertTrue(data.startswith(PNG_SIGNATURE))
        return json.loads(data[len(PNG_SIGNATURE):])

    def test_markup_attaches_one_png_of_the_capture_with_the_strokes_at_full_resolution(self):
        dock, proc, editor = self.open_markup()
        editor.open.assert_called_once_with()
        self.assertIs(editor.args[-1], dock)
        editor.setAttribute.assert_called_once_with(self.qt.WidgetAttribute.WA_DeleteOnClose)
        # 800x600 shown in 400x400: scale 0.5, 50 px bands above and below
        self.draw(editor, (100, 100), (150, 150), (500, -20))
        self.draw(editor, (200, 200))
        editor.canvas.mousePressEvent(mouse(10, 10, self.qt.MouseButton.RightButton))  # not a stroke
        editor.attach_button.clicked.emit()
        [attachment] = dock.controller.attachments
        self.assertEqual(attachment["name"], "markup-1.png")
        self.assertEqual((attachment["block"]["type"], attachment["block"]["mimeType"]), ("image", "image/png"))
        self.assertEqual(self.decoded(attachment), {"size": [800, 600], "ops": [
            ["pen", [255, 0, 0], 6], ["polyline", [[200, 100], [300, 200], [799, 0]]],
            ["pen", [255, 0, 0], 6], ["point", [400, 300]], ["end"]]})
        editor.accept.assert_called_once_with()
        [label], _ = self.attachment_rows(dock)
        self.assertEqual(label.args[0], "markup-1.png")
        dock.input.toPlainText.return_value = "agujero acá"
        dock.send_button.clicked.emit()
        self.assertEqual(proc.messages()[-1]["params"]["prompt"][-1], attachment["block"])

    def test_each_markup_gets_the_next_number(self):
        dock, proc, first = self.open_markup()
        self.draw(first, (100, 100))
        first.attach_button.clicked.emit()
        with mock.patch.object(self.dock_module, "capture_current_view", lambda: fake_png(640, 480)):
            dock.markup_button.clicked.emit()
        second = self.editors()[-1]
        self.assertIsNot(second, first)
        self.draw(second, (100, 100), size=(640, 480))
        second.attach_button.clicked.emit()
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["markup-1.png", "markup-2.png"])
        self.assertEqual(self.decoded(dock.controller.attachments[1])["size"], [640, 480])

    def test_canvas_shows_the_capture_scaled_to_fit_with_the_strokes(self):
        dock, proc, editor = self.open_markup()
        self.draw(editor, (100, 100), (150, 150))
        QPainter.widget_ops.clear()
        editor.canvas.paintEvent(None)
        self.assertEqual(QPainter.widget_ops, [
            ["translate", 0.0, 50.0], ["scale", 0.5, 0.5], ["image", 0, 0, 800, 600],
            ["pen", [255, 0, 0], 6], ["polyline", [[200, 100], [300, 200]]], ["end"]])
        editor.canvas.update.assert_called_with()

    def test_markup_cancel_attaches_nothing(self):
        dock, proc, editor = self.open_markup()
        self.draw(editor, (100, 100), (150, 150))
        editor.cancel_button.clicked.emit()
        editor.reject.assert_called_once_with()
        editor.accept.assert_not_called()
        self.assertEqual(dock.controller.attachments, [])
        self.assertEqual(self.attachment_rows(dock), ([], []))

    def test_empty_markup_cannot_be_attached(self):
        dock, proc, editor = self.open_markup()
        for button in (editor.attach_button, editor.undo_button, editor.clear_button):
            button.setEnabled.assert_called_with(False)
        editor.attach_button.clicked.emit()  # even if the click got through
        self.assertEqual(dock.controller.attachments, [])
        editor.accept.assert_not_called()
        self.draw(editor, (100, 100))
        for button in (editor.attach_button, editor.undo_button, editor.clear_button):
            button.setEnabled.assert_called_with(True)
        editor.undo_button.clicked.emit()
        editor.attach_button.setEnabled.assert_called_with(False)
        self.draw(editor, (100, 100))
        self.draw(editor, (120, 120))
        editor.clear_button.clicked.emit()
        editor.attach_button.setEnabled.assert_called_with(False)
        editor.attach_button.clicked.emit()
        self.assertEqual(dock.controller.attachments, [])
        editor.accept.assert_not_called()

    def test_undo_and_clear_change_what_is_attached(self):
        dock, proc, editor = self.open_markup()
        self.draw(editor, (100, 100), (150, 150))
        self.draw(editor, (200, 200))
        editor.undo_button.clicked.emit()
        editor.attach_button.clicked.emit()
        self.assertEqual(self.decoded(dock.controller.attachments[0])["ops"], [
            ["pen", [255, 0, 0], 6], ["polyline", [[200, 100], [300, 200]]], ["end"]])
        with mock.patch.object(self.dock_module, "capture_current_view", lambda: fake_png(800, 600)):
            dock.markup_button.clicked.emit()
        editor = self.editors()[-1]
        self.draw(editor, (100, 100))
        editor.clear_button.clicked.emit()
        self.draw(editor, (200, 200))
        editor.attach_button.clicked.emit()
        self.assertEqual(self.decoded(dock.controller.attachments[1])["ops"], [
            ["pen", [255, 0, 0], 6], ["point", [400, 300]], ["end"]])

    def test_markup_capture_failure_opens_no_editor(self):
        from freecad.maxfcagent.errors import GUI_REQUIRED, ToolError

        def capture():
            raise ToolError(GUI_REQUIRED, "there is no active 3D view to capture")

        with mock.patch.object(self.dock_module, "capture_current_view", capture):
            dock, proc = self.ready({"image": True})
            dock.markup_button.clicked.emit()
        self.assertEqual(self.editors(), [])
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["Cannot capture the 3D view: there is no active 3D view to capture"])
        self.assertEqual(dock.controller.attachments, [])

    def test_markup_refused_by_the_agent_is_shown_and_not_attached(self):
        dock, proc, editor = self.open_markup()
        dock.controller.prompt_capabilities = {}  # an agent that does not accept images
        self.draw(editor, (100, 100))
        editor.attach_button.clicked.emit()
        self.assertEqual(dock.controller.attachments, [])
        editor.accept.assert_called_once_with()  # the editor closes; the reason is in the transcript
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["Cannot attach markup-1.png: the agent does not accept images "
                                  "(it did not advertise promptCapabilities.image)."])

    def test_commands_register_the_chat_next_to_the_bridge_commands(self):
        added = {}
        sys.modules["FreeCADGui"].addCommand = lambda name, command: added.update({name: command})
        sys.modules.pop("freecad.maxfcagent.commands", None)
        self.addCleanup(sys.modules.pop, "freecad.maxfcagent.commands", None)
        commands = importlib.import_module("freecad.maxfcagent.commands")
        commands.register()
        self.assertEqual(sorted(added), sorted(commands.COMMANDS))
        self.assertEqual(commands.COMMANDS, ["MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge",
                                             "MaxFCAgent_StopBridge", "MaxFCAgent_AddNote"])
        self.assertIsInstance(added["MaxFCAgent_StartBridge"], commands.StartBridge)
        self.assertIsInstance(added["MaxFCAgent_StopBridge"], commands.StopBridge)
        self.assertIsInstance(added["MaxFCAgent_AddNote"], commands.AddNote)
        added["MaxFCAgent_OpenChat"].Activated()
        self.assertEqual(len(QProcess.instances), 1, "the chat opened and started one agent")
        self.assertEqual(self.bridge_starts, 1)


class ParamGroup:
    """A FreeCAD ParameterGrp: string and bool entries in insertion order, and subgroups."""

    def __init__(self):
        self.strings, self.bools, self.groups = {}, {}, {}

    def GetGroups(self):
        return list(self.groups)

    def GetGroup(self, name):
        return self.groups.setdefault(name, ParamGroup())

    def GetStrings(self):
        return list(self.strings)

    def SetString(self, name, value):
        self.strings[name] = value

    def SetBool(self, name, value):
        self.bools[name] = value


class GlobalToolbarTest(unittest.TestCase):
    """init_gui's MaxFCAgent toolbar in the user's global toolbars, with stubbed FreeCAD and FreeCADGui."""

    def setUp(self):
        self.params = {}
        qtcore = types.SimpleNamespace(QTimer=QTimer)
        modules = {
            "FreeCAD": types.SimpleNamespace(ParamGet=lambda path: self.params.setdefault(path, ParamGroup()),
                                             Console=mock.MagicMock()),
            "FreeCADGui": types.SimpleNamespace(addCommand=lambda name, command: None,
                                                addWorkbench=lambda workbench: None, Workbench=object),
            "PySide": types.SimpleNamespace(QtCore=qtcore),
            "PySide.QtCore": qtcore,
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("freecad.maxfcagent.init_gui", "freecad.maxfcagent.commands", "freecad.maxfcagent.gui_bridge"):
            sys.modules.pop(name, None)
            self.addCleanup(sys.modules.pop, name, None)

    def toolbars(self):
        return self.params.setdefault("User parameter:BaseApp/Workbench/Global/Toolbar", ParamGroup())

    def load(self):
        importlib.import_module("freecad.maxfcagent.init_gui")
        return self.toolbars().groups["MaxFCAgent"]

    def test_new_profile_gets_the_toolbar_with_every_command(self):
        group = self.load()
        self.assertEqual(group.strings, {"Name": "MaxFCAgent", "MaxFCAgent_OpenChat": "FreeCAD",
                                         "MaxFCAgent_StartBridge": "FreeCAD", "MaxFCAgent_StopBridge": "FreeCAD",
                                         "MaxFCAgent_AddNote": "FreeCAD"})
        self.assertEqual(group.bools, {"Active": True})

    def test_existing_toolbar_gains_the_chat_and_note_commands_and_nothing_else_changes(self):
        old = self.toolbars().GetGroup("MaxFCAgent")  # an install from before the chat, then customized
        old.strings = {"Name": "MaxFCAgent", "Std_New": "Std", "MaxFCAgent_StartBridge": "FreeCAD"}
        old.bools = {"Active": False}
        other = self.toolbars().GetGroup("Custom_1")
        other.strings = {"Name": "Mine", "Std_Open": "Std"}
        group = self.load()
        self.assertEqual(list(group.strings.items()), [
            ("Name", "MaxFCAgent"), ("Std_New", "Std"), ("MaxFCAgent_StartBridge", "FreeCAD"),
            ("MaxFCAgent_OpenChat", "FreeCAD"), ("MaxFCAgent_AddNote", "FreeCAD")])
        self.assertEqual(group.bools, {"Active": False})
        self.assertEqual((other.strings, other.bools), ({"Name": "Mine", "Std_Open": "Std"}, {}))
        self.assertEqual(self.toolbars().GetGroups(), ["MaxFCAgent", "Custom_1"])

    def test_toolbar_that_has_the_chat_command_gains_only_the_note_command(self):
        old = self.toolbars().GetGroup("MaxFCAgent")
        old.strings = {"Name": "MaxFCAgent", "MaxFCAgent_StopBridge": "FreeCAD", "MaxFCAgent_OpenChat": "Mine"}
        old.bools = {"Active": True}
        group = self.load()
        self.assertEqual(list(group.strings.items()), [
            ("Name", "MaxFCAgent"), ("MaxFCAgent_StopBridge", "FreeCAD"), ("MaxFCAgent_OpenChat", "Mine"),
            ("MaxFCAgent_AddNote", "FreeCAD")])
        self.assertEqual(group.bools, {"Active": True})

    def test_toolbar_that_has_the_chat_and_note_commands_is_left_alone(self):
        old = self.toolbars().GetGroup("MaxFCAgent")
        old.strings = {"Name": "MaxFCAgent", "MaxFCAgent_AddNote": "Mine", "MaxFCAgent_OpenChat": "Mine"}
        old.bools = {"Active": False}
        group = self.load()
        self.assertEqual(list(group.strings.items()), [
            ("Name", "MaxFCAgent"), ("MaxFCAgent_AddNote", "Mine"), ("MaxFCAgent_OpenChat", "Mine")])
        self.assertEqual(group.bools, {"Active": False})


if __name__ == "__main__":
    unittest.main()
