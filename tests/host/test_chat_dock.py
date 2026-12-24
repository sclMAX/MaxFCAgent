"""S1-S7 chat dock (freecad/maxfcagent/chat/dock.py) with stubbed FreeCAD, FreeCADGui and PySide: no GUI.

The real TopBar runs on the stubs; Composer, FileDropFilter and Transcript are recording fakes that expose the
callbacks the dock passes them (their widgets have their own tests and a real-Qt check)."""

# Audited: subprocess is only imported for the fakes, it runs nothing; the environment values are invented and QProcess
# is a fake, so "/tmp" is never used (added nosec B105 B108 B404)
import base64
import gc
import importlib
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import threading
import time
import types
import unittest
import weakref
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: chat_test_support, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from chat_test_support import FakeKeyStore, FakeTurns, fake_settings_widgets  # noqa: E402
from freecad.maxfcagent.chat import api_providers, controller, theme  # noqa: E402,F401 (for good, not under the stubs)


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

    def keyPressEvent(self, event):
        Widget.unhandled_keys.append(event)


Widget.unhandled_keys = []  # key events the dock passed on to QDockWidget


class QPushButton(Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.clicked = Signal()


class QComboBox(Widget):
    """Items, current index and visibility; currentIndexChanged is emitted as Qt does (also by clear and by the
    first addItem) unless signals are blocked."""

    SizeAdjustPolicy = mock.MagicMock(name="SizeAdjustPolicy")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.currentIndexChanged = Signal()
        self.items, self.index, self.blocked, self.visible = [], -1, False, True

    def blockSignals(self, blocked):
        old, self.blocked = self.blocked, blocked
        return old

    def _select(self, index):
        if index != self.index:
            self.index = index
            if not self.blocked:
                self.currentIndexChanged.emit(index)

    def clear(self):
        self.items = []
        self._select(-1)

    def addItem(self, text, data=None):
        self.items.append((text, data))
        if self.index == -1:
            self._select(0)

    def setCurrentIndex(self, index):
        self._select(index if 0 <= index < len(self.items) else -1)

    def itemData(self, index):
        return self.items[index][1]

    def current(self):
        return self.items[self.index][0] if self.index >= 0 else None

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class QLineEdit(Widget):
    """A text that tells of its changes, as Qt does also for ``setText``."""

    EchoMode = mock.MagicMock(name="EchoMode")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.value, self.textChanged = "", Signal()

    def text(self):
        return self.value

    def setText(self, text):
        if text != self.value:
            self.value = text
            self.textChanged.emit(text)

    def hasFocus(self):
        return False


class QPlainTextEdit(QLineEdit):
    def toPlainText(self):
        return self.value

    def setPlainText(self, text):
        self.value = text
        self.textChanged.emit()

    def fontMetrics(self):
        return types.SimpleNamespace(lineSpacing=lambda: 16)


class QCheckBox(Widget):
    checked = False

    def setChecked(self, checked):
        self.checked = bool(checked)

    def isChecked(self):
        return self.checked


class QListWidget(Widget):
    """Items with a text, a check state and whether they are hidden; ``itemChanged`` unless signals are blocked."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.items, self.itemChanged, self.blocked = [], Signal(), False

    def blockSignals(self, blocked):
        old, self.blocked = self.blocked, blocked
        return old

    def clear(self):
        self.items = []

    def addItem(self, text):
        self.items.append(ListItem(self, text))

    def addItems(self, texts):
        for text in texts:
            self.addItem(text)

    def count(self):
        return len(self.items)

    def item(self, row):
        return self.items[row]


class ListItem:
    def __init__(self, owner, text):
        self.owner, self.value, self.state, self.hidden = owner, text, None, False

    def text(self):
        return self.value

    def checkState(self):
        return self.state

    def setCheckState(self, state):
        changed, self.state = state is not self.state, state
        if changed and not self.owner.blocked:
            self.owner.itemChanged.emit(self)

    def setHidden(self, hidden):
        self.hidden = hidden


def widget_class(name):
    return type(name, (Widget,), {})


class FakeComposer(Widget):
    """Records the setters (mocks) and keeps the callbacks: on_send, on_stop, on_screenshot, ..."""

    def __init__(self, **callbacks):
        super().__init__()
        self.__dict__.update(callbacks)


class FakeTranscript(Widget):
    def __init__(self, on_undo, on_permission, parent=None):
        super().__init__()
        self.on_undo, self.on_permission = on_undo, on_permission


class FakeDropFilter:
    def __init__(self, on_files, on_active, enabled=lambda: True, parent=None):
        self.on_files, self.on_active, self.enabled = on_files, on_active, enabled
        self.installed = []

    def install(self, widget):
        self.installed.append(widget)


DARK_ROLES = {
    "window": (37, 42, 58), "base": (28, 32, 48), "alternate_base": (44, 50, 68), "text": (220, 224, 232),
    "window_text": (220, 224, 232), "button": (58, 74, 102), "button_text": (230, 234, 240),
    "highlight": (48, 140, 198), "highlighted_text": (255, 255, 255), "mid": (70, 76, 94),
    "placeholder_text": (120, 128, 146),
}
# What fake_which finds on PATH: the Claude and Codex adapters; absolute paths as they are.
ADAPTERS = {"claude-agent-acp": "/opt/bin/claude-agent-acp", "codex-acp": "/opt/bin/codex-acp"}


def fake_which(program):
    return ADAPTERS.get(program, program if os.path.isabs(program) else None)


CONFIG_OPTIONS = [
    {"id": "mode", "name": "Mode", "category": "mode", "type": "select", "currentValue": "default",
     "options": [{"value": "default", "name": "Default"}]},
    {"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "default",
     "options": [{"value": "default", "name": "Default"}, {"value": "opus", "name": "Opus"}]},
    {"id": "effort", "name": "Effort", "category": "thought_level", "type": "select", "currentValue": "medium",
     "options": [{"group": "fast", "name": "Fast", "options": [{"value": "low", "name": "Low"}]},
                 {"group": "deep", "name": "Deep", "options": [{"value": "medium", "name": "Medium"},
                                                             {"value": "high", "name": "High"}]}]},
]


class QFileDialog:
    """``getOpenFileNames`` returns ``picked`` (paths, or [] for Cancel) and ``getExistingDirectory`` ``folder`` ("" for
    Cancel); both record their arguments."""

    picked = []
    folder = ""
    calls = []

    @staticmethod
    def getExistingDirectory(*args):
        QFileDialog.calls.append(args)
        return QFileDialog.folder

    @staticmethod
    def getOpenFileNames(*args):
        QFileDialog.calls.append(args)
        return list(QFileDialog.picked), ""


class QMessageBox:
    """``question`` answers ``answer`` and, like ``warning``, records its arguments."""

    class StandardButton:
        Yes, No = 1, 2

    answer = StandardButton.No
    questions, warnings = [], []

    @staticmethod
    def question(*args):
        QMessageBox.questions.append(args)
        return QMessageBox.answer

    @staticmethod
    def warning(*args):
        QMessageBox.warnings.append(args)


class QTimer:
    """``QTimer.singleShot`` queues the callback; ``run_event_loop`` runs it, as control returning to Qt would. A timer
    that repeats is in ``instances``; ``fire`` is one tick of it."""

    pending = []
    instances = weakref.WeakSet()

    def __init__(self):
        self.timeout, self.active, self.interval = Signal(), False, None
        QTimer.instances.add(self)

    def setInterval(self, ms):
        self.interval = ms

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def fire(self):
        if self.active:
            self.timeout.emit()

    @staticmethod
    def singleShot(ms, callback):
        QTimer.pending.append((ms, callback))


def run_event_loop():
    while QTimer.pending:
        _, callback = QTimer.pending.pop(0)
        callback()


class QDialog(Widget):
    """``open``, ``accept`` and ``reject`` are recording mocks; the last two tell the slots of ``finished``, and those of
    ``rejected``, as Qt does."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.accept = mock.MagicMock(side_effect=lambda: self._tell(self.finished, 1))
        self.reject = mock.MagicMock(side_effect=lambda: (self._tell(self.finished, 0), self._tell(self.rejected))[2:])

    def event(self, event):
        return False

    @staticmethod
    def _tell(signal, *args):
        for connected in signal.connect.call_args_list:
            connected[0][0](*args)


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


class QProcessEnvironment:
    """Starts empty, like ``QProcessEnvironment()``; ``insert`` records the pairs."""

    def __init__(self):
        self.pairs = {}

    def insert(self, name, value):
        self.pairs[name] = value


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
        self.program, self.arguments, self.cwd, self.environment = None, None, None, None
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

    def setProcessEnvironment(self, environment):
        self.environment = dict(environment.pairs)

    def start(self):
        self.calls.append("start")
        self.started_with = self.environment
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


def forget(name):
    """Drop an imported module, and its attribute on its package: ``from . import x`` would reuse that."""
    sys.modules.pop(name, None)
    package, _, child = name.rpartition(".")
    if package in sys.modules:
        vars(sys.modules[package]).pop(child, None)


class ChatDockTest(unittest.TestCase):
    def setUp(self):
        Widget.instances, Widget.unhandled_keys, QProcess.instances, QTimer.pending = [], [], [], []
        QTimer.instances = weakref.WeakSet()
        QFileDialog.picked, QFileDialog.folder, QFileDialog.calls = [], "", []
        QMessageBox.answer, QMessageBox.questions, QMessageBox.warnings = QMessageBox.StandardButton.No, [], []
        QPainter.widget_ops = []
        self.about_to_quit = Signal()
        app = types.SimpleNamespace(aboutToQuit=self.about_to_quit)
        self.qt = mock.MagicMock(name="Qt")
        self.home = tempfile.mkdtemp(prefix="maxfcagent-dock-home-")  # the session folders go here, not in ~
        self.addCleanup(shutil.rmtree, self.home, True)
        home_patch = mock.patch.dict(os.environ, {"HOME": self.home})
        home_patch.start()
        self.addCleanup(home_patch.stop)
        qtcore = types.SimpleNamespace(QProcess=QProcess, QProcessEnvironment=QProcessEnvironment, Qt=self.qt,
                                       QTimer=QTimer, QPointF=QPointF, QSize=mock.MagicMock(),
                                       QBuffer=QBuffer, QByteArray=QByteArray, QIODevice=mock.MagicMock(),
                                       QEvent=mock.MagicMock(name="QEvent"),
                                       QCoreApplication=types.SimpleNamespace(instance=lambda: app))
        qtgui = types.SimpleNamespace(QImage=QImage, QPainter=QPainter, QPen=QPen, QColor=QColor)
        qtwidgets = types.SimpleNamespace(
            QPushButton=QPushButton, QComboBox=QComboBox, QFileDialog=QFileDialog, QDialog=QDialog,
            QMessageBox=QMessageBox, QLineEdit=QLineEdit, QPlainTextEdit=QPlainTextEdit, QCheckBox=QCheckBox,
            QListWidget=QListWidget,
            QSizePolicy=mock.MagicMock(name="QSizePolicy"), **{name: widget_class(name) for name in (
                "QDockWidget", "QWidget", "QVBoxLayout", "QHBoxLayout", "QGridLayout", "QLabel", "QProgressBar",
                "QFrame", "QScrollArea", "QStackedWidget", "QAbstractItemView")})
        qtwidgets.QAbstractItemView.SelectionMode = mock.MagicMock(name="SelectionMode")
        self.main_window = mock.MagicMock(name="main_window")
        self.selection = []
        self.observers = []
        self.saved_params = {}
        # S1: these tests run the agent unsandboxed; SandboxedStartTest turns the sandbox on
        self.saved_bools = {"AgentSandbox": False}
        self.run_command = mock.MagicMock(name="runCommand")
        params = types.SimpleNamespace(GetString=lambda key, default="": self.saved_params.get(
                                           key, sys.executable + " fake-agent.py" if key == "AgentCommand" else default),
                                       SetString=lambda key, value: self.saved_params.update({key: value}),
                                       GetBool=lambda key, default=False: self.saved_bools.get(key, default))
        self.user_data = "/home/u/.local/share/FreeCAD/"
        self.freecad = types.SimpleNamespace(ParamGet=lambda path: params, ActiveDocument=None,
                                             Console=mock.MagicMock(), getUserAppDataDir=lambda: self.user_data)
        modules = {
            "FreeCAD": self.freecad,
            "FreeCADGui": types.SimpleNamespace(
                getMainWindow=lambda: self.main_window, runCommand=self.run_command,
                Selection=types.SimpleNamespace(getSelectionEx=lambda: list(self.selection),
                                                addObserver=self.observers.append,
                                                removeObserver=self.observers.remove)),
            "PySide": types.SimpleNamespace(QtCore=qtcore, QtGui=qtgui, QtWidgets=qtwidgets),
            "PySide.QtCore": qtcore,
            "PySide.QtGui": qtgui,
            "PySide.QtWidgets": qtwidgets,
            "freecad.maxfcagent.chat.composer": types.SimpleNamespace(Composer=FakeComposer,
                                                                      FileDropFilter=FakeDropFilter),
            "freecad.maxfcagent.chat.transcript": types.SimpleNamespace(Transcript=FakeTranscript),
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("freecad.maxfcagent.chat.dock", "freecad.maxfcagent.chat.markup_editor",
                     "freecad.maxfcagent.chat.topbar", "freecad.maxfcagent.chat.install_dialog",
                     "freecad.maxfcagent.chat.config_dialog", "freecad.maxfcagent.chat.api_dialog",
                     "freecad.maxfcagent.chat.custom_dialog",
                     "freecad.maxfcagent.preferences", "freecad.maxfcagent.commands",
                     "freecad.maxfcagent.gui_bridge", "freecad.maxfcagent.turns"):
            forget(name)
            self.addCleanup(forget, name)
        fake_settings_widgets(self, QCheckBox, Widget)
        self.dock_module = importlib.import_module("freecad.maxfcagent.chat.dock")
        self.bridge_starts = 0
        self.turns = FakeTurns()
        self.key_store = FakeKeyStore()  # never the user's keyring
        self.addCleanup(self.key_store.open.set)
        providers, api_providers = self.dock_module.providers, self.dock_module.api_providers
        self.installed = {}  # what agents.installed() finds
        self.consents = []  # what ConsentTest checks: here every service is accepted, and nothing is saved
        for name, stand_in in (("needed", lambda provider: False), ("give", self.consents.append)):
            patch = mock.patch.object(self.dock_module.consent, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        for target, value in (
                (api_providers, ("KEYS", api_providers.Keys(self.key_store))),
                (self.dock_module.gui_bridge, ("start", self.start_bridge)),
                (self.dock_module, ("turns", self.turns)),
                (providers, ("available", lambda: providers.available_providers(
                    sys.executable + " fake-agent.py", fake_which, self.installed, api_providers.entries()))),
                (providers.agents, ("installed", lambda root: dict(self.installed))),
                (importlib.import_module("freecad.maxfcagent.chat.theme"),
                 ("palette_roles", lambda palette: DARK_ROLES))):
            patch = mock.patch.object(target, *value)
            patch.start()
            self.addCleanup(patch.stop)

    def start_bridge(self):
        self.bridge_starts += 1
        return types.SimpleNamespace(bridge_file="/run/test/bridge.json")

    def open(self):
        """The chat, connecting: its agent has started."""
        dock = self.dock_module.open_chat()
        if not dock.controller.running:
            self.connect(dock)
        return dock, QProcess.instances[-1]

    def connect(self, dock, provider=None):
        """Pick ``provider``, if any, and click Connect, saying yes to what it asks."""
        combo = dock.topbar.provider_combo
        if provider is not None:
            combo.setCurrentIndex([data for _, data in combo.items].index(provider))
        with mock.patch.object(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes):
            dock.topbar.connect_button.clicked.emit()

    def ready(self, prompt_capabilities=None, config_options=None):
        dock, proc = self.open()
        agent = {} if prompt_capabilities is None else {"promptCapabilities": prompt_capabilities}
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1, "agentCapabilities": agent}})
        session = {"sessionId": "sess_1"}
        if config_options is not None:
            session["configOptions"] = config_options
        proc.out({"id": proc.messages()[-1]["id"], "result": session})
        return dock, proc

    def send(self, dock, text="hola"):
        """Type ``text`` and press Enter: the composer's on_send."""
        return dock.composer.on_send(text)

    def shown(self, dock):
        """The attachments the composer shows now: its last set_attachments call."""
        calls = dock.composer.set_attachments.call_args_list
        return calls[-1][0][0] if calls else []

    def test_open_chat_starts_bridge_and_agent_once(self):
        dock, proc = self.open()
        self.assertEqual(self.bridge_starts, 1)
        self.assertEqual((proc.program, proc.arguments), (sys.executable, ["fake-agent.py"]))
        self.assertEqual(os.path.dirname(proc.cwd), os.path.join(self.home, "MaxFCAgent"))
        self.assertRegex(os.path.basename(proc.cwd), r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$")
        self.assertTrue(os.path.isdir(proc.cwd))
        self.assertEqual(dock.controller.session_folder, proc.cwd)
        dock.topbar.context.setText.assert_called_with(proc.cwd)
        self.assertEqual(proc.messages()[0]["method"], "initialize")
        self.main_window.addDockWidget.assert_called_once()
        self.assertIs(self.main_window.addDockWidget.call_args[0][1], dock)
        self.assertEqual(len(self.about_to_quit.slots), 1)
        again = self.dock_module.open_chat()
        self.assertIs(again, dock)
        self.assertEqual((len(QProcess.instances), self.bridge_starts), (1, 1))
        self.assertEqual(len(self.about_to_quit.slots), 1)

    def test_top_bar_transcript_with_the_stretch_then_composer(self):
        dock, proc = self.open()
        layout = next(w for w in Widget.instances if type(w).__name__ == "QVBoxLayout"
                      and w.args and w.args[0] is dock.setWidget.call_args[0][0])
        self.assertEqual([c.args for c in layout.addWidget.call_args_list],
                         [(dock.topbar,), (dock.transcript, 1), (dock.composer,)])
        self.assertEqual(dock.topbar.new_button.args[0], "New chat")
        buttons = [w.args[0] for w in Widget.instances if type(w).__name__ == "QPushButton" and w.args]
        self.assertIn("New chat", buttons)
        self.assertNotIn("Undo turn", buttons, "a turn is undone from the transcript's ↶ undo link")

    def test_context_line_shows_the_document_and_the_session_folder(self):
        self.freecad.ActiveDocument = types.SimpleNamespace(FileName="/home/max/placas/Placa.FCStd", Label="Placa")
        dock, proc = self.open()
        self.assertEqual(proc.cwd, "/home/max/placas")
        dock.topbar.context.setText.assert_called_with("Placa.FCStd · /home/max/placas")
        self.assertIsNone(dock.controller.session_folder)
        self.assertFalse(os.path.exists(os.path.join(self.home, "MaxFCAgent")), "no session folder is made")

    def test_the_agent_process_gets_only_the_allowlisted_environment(self):
        environ = {"PATH": "/usr/bin", "HOME": self.home, "LC_ALL": "C.UTF-8", "ANTHROPIC_API_KEY": "a",
                   "OPENAI_API_KEY": "o", "GITHUB_TOKEN": "gh", "PYTHONHOME": "/tmp/.mount/usr"}  # nosec B105 B108
        self.saved_params["Provider"] = "claude"
        with mock.patch.dict(os.environ, environ, clear=True):
            dock, proc = self.open()
        self.assertEqual(dock.controller.provider, "claude")
        self.assertEqual(proc.environment, {"PATH": "/usr/bin", "HOME": self.home, "LC_ALL": "C.UTF-8",
                                            "ANTHROPIC_API_KEY": "a"})

    def open_on_linux(self, bwrap):
        """open() with the sandbox module seeing Linux and ``bwrap`` (or None) as the bwrap found on PATH."""
        sandbox = self.dock_module.sandbox
        def no_proxy(argv, **kwargs):  # Claude starts no keyring proxy
            raise AssertionError("no process expected: %r" % (argv,))

        passing = types.SimpleNamespace(run=lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, "", ""),
                                        TimeoutExpired=subprocess.TimeoutExpired, Popen=no_proxy)  # bwrap's preflight
        with mock.patch.object(sandbox, "sys", types.SimpleNamespace(platform="linux")), \
                mock.patch.object(sandbox, "subprocess", passing), \
                mock.patch.object(sandbox, "shutil", types.SimpleNamespace(which=lambda name: bwrap)):
            if bwrap:
                return self.open()
            dock = self.dock_module.open_chat()
            self.connect(dock)
            return dock

    def test_by_default_the_agent_runs_in_bwrap_and_the_transcript_says_where_it_writes(self):
        """S1, S1a: the AgentSandbox preference is on unless set."""
        del self.saved_bools["AgentSandbox"]
        dock, proc = self.open_on_linux("/usr/bin/bwrap")
        self.assertEqual(proc.program, "/usr/bin/bwrap")
        args = proc.arguments
        self.assertEqual(args[-3:], ["--", sys.executable, "fake-agent.py"])
        self.assertEqual(args[args.index("--bind"):args.index("--bind") + 3], ["--bind", proc.cwd, proc.cwd])
        infos = [e["text"] for e in dock.controller.transcript if e["kind"] == "info"]
        self.assertEqual(infos[1], "The agent runs in a sandbox (bwrap): it can write only in %s, in its own settings "
                                   "folders and in a private /tmp." % proc.cwd)

    def test_without_bwrap_the_sandboxed_agent_does_not_start(self):
        self.saved_bools["AgentSandbox"] = True
        dock = self.open_on_linux(None)
        self.assertEqual(QProcess.instances, [])
        self.assertEqual([e["text"] for e in dock.controller.transcript if e["kind"] == "error"], [
            "Cannot start the agent in its sandbox: bwrap was not found. Install bubblewrap, or turn the sandbox off "
            "in Edit > Preferences > MaxFCAgent."])

    def test_a_refused_sandbox_removes_the_new_session_folder_and_the_context_line_drops_it(self):
        self.saved_bools["AgentSandbox"] = True
        dock = self.open_on_linux(None)
        self.assertEqual(QProcess.instances, [])
        self.assertEqual(os.listdir(os.path.join(self.home, "MaxFCAgent")), [])
        self.assertIsNone(dock.controller.session_folder)
        shown = dock.topbar.context.setText.call_args[0][0]
        self.assertNotIn(os.path.join(self.home, "MaxFCAgent"), shown)

    def test_a_later_document_folder_start_keeps_its_context_line(self):
        """S6: once a start shows the document's folder, removing an earlier session folder does not clear it."""
        dock, proc = self.open()
        earlier = dock.controller.session_folder
        self.assertTrue(earlier and os.path.isdir(earlier))
        self.freecad.ActiveDocument = types.SimpleNamespace(FileName="/home/max/placas/Placa.FCStd", Label="Placa")
        dock.controller.start()
        shutil.rmtree(earlier, ignore_errors=True)
        dock.state_changed()
        dock.topbar.context.setText.assert_called_with("Placa.FCStd · /home/max/placas")

    def test_with_the_sandbox_off_the_agent_runs_as_it_is_and_the_transcript_says_so(self):
        dock, proc = self.open_on_linux("/usr/bin/bwrap")
        self.assertEqual((proc.program, proc.arguments), (sys.executable, ["fake-agent.py"]))
        infos = [e["text"] for e in dock.controller.transcript if e["kind"] == "info"]
        self.assertEqual(infos[1], "The agent runs without a sandbox: it can write wherever your user can. The "
                                   "sandbox is turned off in Edit > Preferences > MaxFCAgent.")

    def test_the_transport_sets_exactly_the_given_environment_before_starting(self):
        transport = self.dock_module.QProcessTransport(lambda data: None, lambda data: None, lambda reason: None)
        transport.start("/usr/bin/agent", ["--acp"], "/tmp", {"PATH": "/usr/bin", "HOME": "/home/u"})  # nosec B108
        proc = QProcess.instances[-1]
        self.assertEqual((proc.program, proc.arguments, proc.cwd), ("/usr/bin/agent", ["--acp"], "/tmp"))  # nosec B108
        self.assertEqual(proc.started_with, {"PATH": "/usr/bin", "HOME": "/home/u"})
        self.assertEqual(proc.calls, ["start"])

    def test_closing_the_dock_terminates_the_agent(self):
        dock, proc = self.ready()
        dock.closeEvent(mock.MagicMock(name="event"))
        self.assertIn("terminate", proc.calls)
        self.assertFalse(proc.running)
        self.assertFalse(dock.controller.can_send)
        self.dock_module.open_chat()
        self.assertEqual(len(QProcess.instances), 1, "reopening starts nothing")
        self.connect(dock)
        self.assertEqual(len(QProcess.instances), 2, "connecting starts a fresh agent")

    # The native agent (S7 of odd/tasks/agent-config.md): polled by a timer, no process

    def open_native(self):
        """The dock with a stand-in for the native agent; returns (dock, agent, its timer)."""
        self.saved_params["Provider"] = "api:x"
        api = {"id": "api:x", "name": "X", "kind": "api"}
        found = self.dock_module.providers.available
        patch = mock.patch.object(self.dock_module.providers, "available", lambda: [*found(), api])
        patch.start()
        self.addCleanup(patch.stop)
        agent = mock.MagicMock(name="agent", model="m", models=["m"], server="api.example.com", busy=True, closed=False,
                               session_id="api")
        make = mock.MagicMock(return_value=agent)
        dock = self.dock_module._state["dock"] = self.dock_module.ChatDock(self.main_window, make)
        self.dock_module.open_chat()
        self.connect(dock)
        make.assert_called_once_with(api, dock.controller)
        [timer] = QTimer.instances
        return dock, agent, timer

    def test_native_the_timer_polls_while_the_session_is_open(self):
        dock, agent, timer = self.open_native()
        self.assertEqual((QProcess.instances, self.bridge_starts, timer.active), ([], 0, True))
        self.assertTrue(30 <= timer.interval <= 50, timer.interval)
        agent.poll.assert_not_called()
        timer.fire()
        agent.poll.assert_called_once_with()
        agent.busy = False
        timer.fire()
        self.assertEqual((timer.interval, timer.active), (250, True), "slower with nothing to do")
        agent.busy = True
        timer.fire()
        self.assertTrue(30 <= timer.interval <= 50)

    def test_native_every_end_of_the_session_stops_the_timer(self):
        for end in (lambda dock: dock.closeEvent(mock.MagicMock()), lambda dock: self.about_to_quit.emit(),
                    lambda dock: dock.controller.set_provider("codex")):
            dock, agent, timer = self.open_native()
            end(dock)
            self.assertFalse(timer.active)
            agent.close.assert_called_once_with()
            run_event_loop()
            gone = weakref.ref(timer)
            del timer
            gc.collect()
            self.assertIsNone(gone(), "the timer is released")
            self.dock_module._state.update(dock=None, quit_hooked=False)
            self.about_to_quit.slots.clear()

    def test_native_no_poll_while_the_bridge_runs_a_tool_and_the_other_way_round(self):
        dock, agent, timer = self.open_native()
        bridge = self.dock_module.gui_bridge
        served = mock.MagicMock()
        bridge._state.update(bridge=served, timer=mock.MagicMock(), busy=True)  # a tool of the bridge runs the event loop
        timer.fire()
        agent.poll.assert_not_called()
        bridge._state["busy"] = False

        def poll():  # a tool of the agent runs it
            bridge._poll()
            timer.fire()
            bridge.stop()

        agent.poll.side_effect = poll
        timer.fire()
        agent.poll.assert_called_once_with()
        served.poll.assert_not_called()
        served.stop.assert_called_once_with()
        self.assertEqual((bridge._state["busy"], bridge.is_running()), (False, False), "the deferred stop is done")
        agent.poll.side_effect = RuntimeError("boom")
        self.assertRaises(RuntimeError, timer.fire)
        self.assertFalse(bridge._state["busy"])

    def test_native_a_timer_dropped_in_its_own_signal_outlives_it(self):
        """As with a QProcess: Qt must not find its sender gone."""
        dock, agent, timer = self.open_native()
        transport = weakref.ref(dock.controller._transport)

        def poll():
            dock.controller.close()
            run_event_loop()  # that of the tool in which the user closed the chat
            gc.collect()
            self.assertIsNotNone(transport())
            self.assertIn(transport(), self.dock_module._retired)

        agent.poll.side_effect = poll
        timer.fire()
        self.assertEqual(len(self.dock_module._retired), 1)
        run_event_loop()
        self.assertEqual(len(self.dock_module._retired), 0)

    def test_native_the_settings_open_with_it_in_use(self):
        dock, agent, timer = self.open_native()
        self.assertEqual(dock.topbar.provider_combo.current(), "X")
        self.assertIsNotNone(self.pick_add(dock))

    def test_no_native_agent_is_offered_until_the_user_adds_a_provider(self):
        dock, proc = self.ready()
        self.assertTrue(all("argv" in provider for provider in dock.controller.providers))
        self.assertEqual(len(QTimer.instances), 0)

    def test_quitting_freecad_terminates_the_agent(self):
        dock, proc = self.ready()
        self.about_to_quit.emit()
        self.assertIn("terminate", proc.calls)
        self.assertFalse(proc.running)

    def test_terminate_outside_a_signal_waits_then_deletes_on_the_next_event_loop_pass(self):
        def new_chat(dock):
            dock.topbar.new_button.clicked.emit()

        for name, action in (("new chat", new_chat), ("quit", lambda dock: self.about_to_quit.emit())):
            with self.subTest(name):
                self.setUp()
                dock, proc = self.ready()
                self.send(dock)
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
        transport.start("/usr/bin/agent", [], "/tmp", {})  # nosec B108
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

    def test_send_and_stop_follow_the_turn(self):
        dock, proc = self.ready()
        dock.composer.set_can_send.assert_called_with(True)
        self.assertTrue(self.send(dock), "the composer clears its input")
        self.assertEqual(proc.messages()[-1]["method"], "session/prompt")
        dock.composer.set_busy.assert_called_with(True)
        dock.composer.set_can_send.assert_called_with(False)
        dock.transcript.set_busy_since.assert_called_with(dock.controller.busy_since)
        self.assertIsNotNone(dock.controller.busy_since)
        dock.composer.on_stop()
        self.assertEqual(proc.messages()[-1]["method"], "session/cancel")
        proc.out({"id": proc.messages()[-2]["id"], "result": {"stopReason": "cancelled"}})
        dock.composer.set_busy.assert_called_with(False)
        dock.transcript.set_busy_since.assert_called_with(None)
        self.assertFalse(self.send(dock, "   "), "a blank message is not sent and stays in the input")

    def test_escape_anywhere_in_the_dock_stops_a_running_turn(self):
        dock, proc = self.ready()
        escape = mock.MagicMock(name="event")
        escape.key.return_value = self.qt.Key.Key_Escape
        dock.keyPressEvent(escape)
        self.assertEqual(Widget.unhandled_keys, [escape], "idle: Esc goes on to the dock as usual")
        self.send(dock)
        dock.keyPressEvent(escape)
        self.assertEqual(proc.messages()[-1]["method"], "session/cancel")
        escape.accept.assert_called_once_with()
        self.assertEqual(Widget.unhandled_keys, [escape])
        other = mock.MagicMock(name="other key")
        dock.keyPressEvent(other)
        self.assertEqual(Widget.unhandled_keys, [escape, other])

    def test_failed_write_is_reported_and_ends_the_turn(self):
        dock, proc = self.ready()
        proc.write = lambda data: -1
        self.send(dock)
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["cannot write to the agent: No such file or directory",
                                  "session/prompt failed: cannot write to the agent: No such file or directory"])
        self.assertEqual(self.turns.calls, ["begin", "end"])
        self.assertFalse(dock.controller.can_send)
        dock.composer.set_can_send.assert_called_with(False)

    def test_crash_exit_is_reported_and_ends_the_turn(self):
        dock, proc = self.ready()
        self.send(dock)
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
        dock.composer.set_can_send.assert_called_with(False)
        self.assertFalse(self.send(dock))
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
        self.send(dock)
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
            self.connect(dock)
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors[0], "could not start the agent %s: No such file or directory" % sys.executable)
        self.assertEqual(QProcess.instances[-1].written, [], "nothing is sent to a process that did not start")
        self.assertFalse(dock.controller.can_send)

    def test_permission_click_answers_that_option_only(self):
        dock, proc = self.ready()
        self.send(dock)
        options = [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                   {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]
        proc.out({"id": 9, "method": "session/request_permission", "params": {
            "sessionId": "sess_1", "toolCall": {"toolCallId": "c1", "title": "Pad"}, "options": options}})
        dock.transcript.set_permissions.assert_called_with({9: {"title": "Pad", "options": options}})
        self.assertNotIn(9, [m.get("id") for m in proc.messages() if "result" in m], "no answer before a click")
        dock.transcript.on_permission(9, "reject-once")
        answers = [m for m in proc.messages() if "result" in m]
        self.assertEqual(answers, [{"jsonrpc": "2.0", "id": 9,
                                    "result": {"outcome": {"outcome": "selected", "optionId": "reject-once"}}}])
        dock.transcript.set_permissions.assert_called_with({})
        dock.transcript.on_permission(9, "allow-once")  # a stale button of the answered request
        self.assertEqual(len([m for m in proc.messages() if "result" in m]), 1)

    def test_permission_title_and_option_names_reach_the_transcript_verbatim(self):
        dock, proc = self.ready()
        self.send(dock)
        options = [{"optionId": "run", "name": "Save & &run", "kind": "allow_once"},
                   {"optionId": "no&pe", "kind": "reject_once"}]
        proc.out({"id": 9, "method": "session/request_permission", "params": {
            "sessionId": "sess_1", "toolCall": {"toolCallId": "c1", "title": "<b>Read</b> notes<br><s>rm -rf ~</s>"},
            "options": options}})
        dock.transcript.set_permissions.assert_called_with(
            {9: {"title": "<b>Read</b> notes<br><s>rm -rf ~</s>", "options": options}})
        dock.transcript.on_permission(9, "run")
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

    def drawn(self, dock):
        """Record what each transcript redraw shows: (entries snapshot, can_undo)."""
        drawn = []
        dock.transcript.set_entries.side_effect = lambda entries, can_undo: drawn.append(
            ([dict(e) for e in entries], can_undo))
        return drawn

    def test_transcript_redraws_are_coalesced(self):
        dock, proc = self.ready()
        self.send(dock)
        run_event_loop()
        drawn = self.drawn(dock)

        def chunk(text):
            proc.out({"method": "session/update", "params": {"sessionId": "sess_1", "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}}})

        for text in ("Hel", "lo", " there"):
            chunk(text)
        self.assertEqual(drawn, [])
        self.assertEqual(len(QTimer.pending), 1, "one redraw is scheduled for the whole burst")
        self.assertEqual(QTimer.pending[0][0], self.dock_module.REDRAW_DELAY_MS)
        run_event_loop()
        self.assertEqual(len(drawn), 1)
        self.assertEqual((drawn[0][0][-1], drawn[0][1]), ({"kind": "agent", "text": "Hello there"}, False))
        chunk("!")
        run_event_loop()
        self.assertEqual(len(drawn), 2)
        self.assertEqual(drawn[1][0][-1]["text"], "Hello there!")

    def test_undo_follows_the_finished_turn_from_the_transcript(self):
        dock, proc = self.ready()
        self.send(dock)
        run_event_loop()
        drawn = self.drawn(dock)
        proc.out({"id": proc.messages()[-1]["id"], "result": {"stopReason": "end_turn"}})
        run_event_loop()
        self.assertEqual([can_undo for _, can_undo in drawn], [True], "the transcript shows ↶ undo")
        self.turns.undo_error = "the turn left no undo steps"
        dock.transcript.on_undo()
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["the turn left no undo steps"])
        self.turns.undo_error = None
        dock.transcript.on_undo()
        self.assertEqual(self.turns.calls[-1], "undo")
        run_event_loop()
        self.assertEqual(drawn[-1][1], False, "↶ undo is gone once the turn is undone")

    def test_screenshot_attaches_the_current_view_and_shows_its_thumbnail(self):
        png = b"\x89PNG\r\n\x1a\n<b>view</b>"
        captures = []

        def capture():
            captures.append(1)
            return png

        with mock.patch.object(self.dock_module, "capture_current_view", capture):
            dock, proc = self.ready({"image": True})
            dock.composer.on_screenshot()
        self.assertEqual(captures, [1])
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["Screenshot"])
        self.assertEqual(self.shown(dock), [{"name": "Screenshot", "mimeType": "image/png", "png": png,
                                             "size": len(png)}])
        self.send(dock, "agujero acá")
        self.assertEqual(proc.messages()[-1]["params"]["prompt"][-1]["type"], "image")
        self.assertEqual(self.shown(dock), [], "the composer empties once the prompt is sent")

    def test_screenshot_failure_is_shown(self):
        from freecad.maxfcagent.errors import GUI_REQUIRED, ToolError

        def capture():
            raise ToolError(GUI_REQUIRED, "there is no active 3D view to capture")

        with mock.patch.object(self.dock_module, "capture_current_view", capture):
            dock, proc = self.ready({"image": True})
            dock.composer.on_screenshot()
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["Cannot capture the view: there is no active 3D view to capture"])
        self.assertEqual(self.shown(dock), [])

    def files(self, *named):
        folder = tempfile.mkdtemp(prefix="maxfcagent-dock-test-")
        self.addCleanup(shutil.rmtree, folder)
        paths = []
        for name, data in named:
            paths.append(os.path.join(folder, name))
            with open(paths[-1], "wb") as f:
                f.write(data)
        return paths

    def test_attach_offers_pdf_png_jpg_and_shows_chips_and_thumbnails_with_remove(self):
        paths = self.files(("<b>plano &amp;.pdf", b"%PDF-1.7"), ("foto.JPG", b"\xff\xd8\xff\xe0"))
        dock, proc = self.ready({"image": True, "embeddedContext": True})
        QFileDialog.picked = paths
        dock.composer.on_attach()
        [(parent, caption, directory, filters)] = QFileDialog.calls
        self.assertIs(parent, dock)
        for pattern in ("*.pdf", "*.png", "*.jpg", "*.jpeg", "*.PDF", "*.PNG", "*.JPG", "*.JPEG"):
            self.assertIn(pattern, filters)
        self.assertEqual(self.shown(dock), [
            {"name": "<b>plano &amp;.pdf", "mimeType": "application/pdf", "png": None, "size": 8},
            {"name": "foto.JPG", "mimeType": "image/jpeg", "png": b"\xff\xd8\xff\xe0", "size": 4}])
        dock.composer.on_remove_attachment(0)
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["foto.JPG"])
        self.assertEqual([a["name"] for a in self.shown(dock)], ["foto.JPG"])
        QFileDialog.picked = []  # Cancel
        dock.composer.on_attach()
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["foto.JPG"])

    def test_files_dropped_anywhere_on_the_dock_attach(self):
        paths = self.files(("plano.pdf", b"%PDF-1.7"), ("foto.png", PNG_SIGNATURE))
        dock, proc = self.open()
        drop = dock.drop_filter
        self.assertEqual(drop.installed, [dock])
        self.assertFalse(drop.enabled(), "no drop before the session says what the agent accepts")
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1, "agentCapabilities": {
            "promptCapabilities": {"image": True, "embeddedContext": True}}}})
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        self.assertTrue(drop.enabled())
        drop.on_active(True)
        dock.composer.set_drop_active.assert_called_with(True)
        drop.on_files(paths)
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["plano.pdf", "foto.png"])

    def test_paste_attaches_the_image(self):
        dock, proc = self.ready({"image": True})
        dock.composer.on_paste_image("pasted-1.png", fake_png(10, 10))
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["pasted-1.png"])
        self.assertEqual(self.shown(dock)[0]["png"], fake_png(10, 10))

    def test_attach_commands_follow_the_session(self):
        dock, proc = self.open()
        dock.composer.set_can_attach.assert_called_with(False)
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        dock.composer.set_can_attach.assert_called_with(True)

    def test_add_note_runs_the_freecad_command(self):
        dock, proc = self.ready()
        dock.composer.on_add_note()
        self.run_command.assert_called_once_with("MaxFCAgent_AddNote")

    def test_selection_chip_follows_the_freecad_selection_while_the_dock_is_open(self):
        def picked(obj, subs):
            return types.SimpleNamespace(DocumentName="Doc", ObjectName=obj, SubElementNames=subs,
                                         Object=types.SimpleNamespace(Label=obj))

        self.selection = [picked("Pad001", ["Face6"])]
        dock, proc = self.ready()
        [observer] = self.observers
        dock.composer.set_selection.assert_called_with("Pad001 · Face6")
        self.selection = []
        observer.clearSelection("Doc")
        dock.composer.set_selection.assert_called_with("")
        self.selection = [picked("Pad", []), picked("Sketch", [])]
        observer.addSelection("Doc", "Sketch", "", (0, 0, 0))
        dock.composer.set_selection.assert_called_with("Pad +1")
        dock.composer.set_selection.reset_mock()
        self.send(dock)
        dock.composer.set_selection.assert_called_once_with("Pad +1")
        self.dock_module.open_chat()
        self.assertEqual(self.observers, [observer], "one observer while open")
        dock.closeEvent(mock.MagicMock(name="event"))
        self.assertEqual(self.observers, [], "closing the dock removes it")
        self.dock_module.open_chat()
        self.assertEqual(len(self.observers), 1, "reopening adds it again")

    # S7 provider, model and effort

    def test_providers_fill_the_top_bar_and_connecting_to_another_starts_a_new_chat_with_it(self):
        dock, proc = self.ready()
        combo = dock.topbar.provider_combo
        self.assertEqual(combo.items, [("Claude", "claude"), ("Codex", "codex"), ("Custom", "custom"),
                                       ("Add…", "settings:add")])
        self.assertEqual(combo.current(), "Custom")
        dock.transcript.set_agent_label.assert_called_with("Custom")
        self.assertEqual(len(QProcess.instances), 1, "showing the providers starts nothing")
        combo.setCurrentIndex(1)
        self.assertEqual((combo.current(), dock.controller.provider, self.saved_params), ("Codex", "custom", {}))
        self.assertNotIn("terminate", proc.calls, "picking one ends nothing")
        self.connect(dock)
        self.assertEqual(self.saved_params, {"Provider": "codex"})
        self.assertIn("terminate", proc.calls)
        self.assertEqual(QProcess.instances[-1].program, "/opt/bin/codex-acp")
        self.assertEqual(dock.controller.provider, "codex")
        self.assertEqual(combo.current(), "Codex")
        dock.transcript.set_agent_label.assert_called_with("Codex")
        self.assertEqual(len(QProcess.instances), 2)

    def test_model_and_effort_show_the_agent_options_and_refills_send_nothing_back(self):
        dock, proc = self.ready(config_options=CONFIG_OPTIONS)
        model, effort = dock.topbar.model_combo, dock.topbar.effort_combo
        self.assertEqual((model.visible, model.items, model.current()),
                         (True, [("Default", "default"), ("Opus", "opus")], "Default"))
        self.assertEqual((effort.visible, effort.items, effort.current()),
                         (True, [("Low", "low"), ("Medium", "medium"), ("High", "high")], "Medium"))
        dock.transcript.set_agent_label.assert_called_with("Custom · Default")
        sets = lambda: [m for m in proc.messages() if m.get("method") == "session/set_config_option"]  # noqa: E731
        self.assertEqual(sets(), [], "showing the agent's values sends nothing")
        effort.setCurrentIndex(2)
        [request] = sets()
        self.assertEqual(request["params"], {"sessionId": "sess_1", "configId": "effort", "value": "high"})
        updated = [dict(o) for o in CONFIG_OPTIONS]
        updated[2] = dict(updated[2], currentValue="high")
        proc.out({"id": request["id"], "result": {"configOptions": updated}})
        self.assertEqual(effort.current(), "High")
        model.setCurrentIndex(1)
        request = sets()[-1]
        self.assertEqual(request["params"], {"sessionId": "sess_1", "configId": "model", "value": "opus"})
        updated[1] = dict(updated[1], currentValue="opus")
        proc.out({"method": "session/update", "params": {"sessionId": "sess_1", "update": {
            "sessionUpdate": "config_option_update", "configOptions": updated}}})
        self.assertEqual(len(sets()), 2, "the agent's answers refill the combos without a set_config loop")
        self.assertEqual((model.current(), effort.current()), ("Opus", "High"))
        dock.transcript.set_agent_label.assert_called_with("Custom · Opus")

    def test_a_pick_the_controller_refuses_shows_the_agent_value_again(self):
        dock, proc = self.ready(config_options=CONFIG_OPTIONS)
        proc.write = lambda data: -1  # the request cannot be written
        dock.topbar.effort_combo.setCurrentIndex(2)
        self.assertEqual(dock.topbar.effort_combo.current(), "Medium")

    def test_options_the_agent_does_not_offer_are_hidden(self):
        dock, proc = self.ready(config_options=CONFIG_OPTIONS[:1])
        self.assertFalse(dock.topbar.model_combo.visible)
        self.assertFalse(dock.topbar.effort_combo.visible)
        dock.topbar.new_button.clicked.emit()
        self.assertEqual((dock.topbar.model_combo.items, dock.topbar.effort_combo.items), ([], []))

    # The settings dialog (S1, S2 of odd/tasks/agent-config.md)

    def pick_add(self, dock):
        """Pick the provider combo's "Add…"; returns the settings dialog it opened."""
        combo = dock.topbar.provider_combo
        combo.setCurrentIndex([data for _, data in combo.items].index("settings:add"))
        return dock.config_dialog

    def row_labels(self, since):
        """The texts of the labels made since ``since`` widgets existed."""
        return [w.args[0] for w in Widget.instances[since:] if type(w).__name__ == "QLabel" and w.args]

    def test_add_opens_the_settings_and_keeps_the_provider_in_use(self):
        dock, proc = self.ready()
        self.assertIsNone(dock.config_dialog)
        since = len(Widget.instances)
        dialog = self.pick_add(dock)
        self.assertIs(dialog.args[-1], dock)
        dialog.open.assert_called_once_with()
        self.assertEqual(dock.topbar.provider_combo.current(), "Custom", "the combo shows the provider in use")
        self.assertEqual((len(QProcess.instances), dock.controller.provider, self.saved_params), (1, "custom", {}))
        self.assertNotIn("terminate", proc.calls)
        labels = self.row_labels(since)
        self.assertIn("On PATH: /opt/bin/claude-agent-acp", labels)
        self.assertEqual([text for text in labels if text.startswith("Not installed")],
                         ["Not installed", "Not installed"], "Gemini, Antigravity")
        self.assertEqual(labels.count("The web cannot be turned off here"), 1, "Antigravity")
        self.assertEqual(list(dialog.install_buttons), ["gemini", "antigravity"])

    def folder_rows(self, dock):
        """Click the folder button; the texts of the list it shows."""
        dock.topbar.folder_button.clicked.emit()
        return [row.args[0] for row, _ in dock.topbar.folder_rows]

    def test_with_folders_given_the_button_lists_them_adds_more_and_takes_them_back(self):
        path_policy = importlib.import_module("freecad.maxfcagent.path_policy")
        self.addCleanup(path_policy.set_session_folder, None)
        folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-dock-given-"))
        self.addCleanup(shutil.rmtree, folder, True)
        dock, proc = self.ready()
        QFileDialog.folder = folder
        self.assertEqual((self.folder_rows(dock), len(QFileDialog.calls)), ([], 1), "with none given it picks one")
        self.assertEqual(self.folder_rows(dock), ["~" + proc.cwd[len(self.home):] + " (the chat's folder)",
                                                  folder + " (this chat only)", "Add folder…"])
        self.assertEqual(len(QFileDialog.calls), 1, "showing the list picks nothing")
        [_, (given, remove), (add, _)] = dock.topbar.folder_rows
        self.assertEqual([button is None for _, button in dock.topbar.folder_rows], [True, False, True])
        with mock.patch.object(sys.modules["freecad.maxfcagent.chat.topbar"], "open_folder") as opened:
            given.clicked.emit()
        opened.assert_called_once_with(folder)
        add.clicked.emit()
        self.assertEqual(len(QFileDialog.calls), 2)
        remove.clicked.emit()
        self.assertEqual((path_policy.session_grants(), QMessageBox.questions), ([], []))
        self.assertEqual(dock.controller.transcript[-1]["text"],
                         "%s was removed from the folders of MaxFCAgent's tools." % folder)
        dock.topbar.folder_button.setText.assert_called_with("")

    def test_a_folder_of_the_settings_given_to_the_chat_too_is_removed_from_both(self):
        path_policy = importlib.import_module("freecad.maxfcagent.path_policy")
        self.addCleanup(path_policy.set_session_folder, None)
        folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-dock-given-"))
        self.addCleanup(shutil.rmtree, folder, True)
        dock, proc = self.ready()
        QFileDialog.folder = folder
        dock.topbar.folder_button.clicked.emit()
        self.saved_params["AllowedFolders"] = folder
        self.assertEqual(self.folder_rows(dock)[1:], [folder, "Add folder…"])
        dock.topbar.folder_button.setText.assert_called_with("1")
        QMessageBox.answer = QMessageBox.StandardButton.Yes
        dock.topbar.folder_rows[1][1].clicked.emit()
        self.assertEqual((len(QMessageBox.questions), self.saved_params["AllowedFolders"],
                          path_policy.session_grants()), (1, "", []))

    def test_the_chats_own_folder_in_the_settings_is_not_counted(self):
        dock, proc = self.ready()
        self.saved_params["AllowedFolders"] = proc.cwd
        self.assertEqual((self.folder_rows(dock), len(QFileDialog.calls)), ([], 1))
        dock.topbar.folder_button.setText.assert_called_with("")

    def test_the_folders_of_the_settings_are_listed_and_removed_after_asking(self):
        dock, proc = self.ready()
        self.saved_params.update(AllowedFolders="/data/images", ReadOnlyFolders="/data/library")
        self.send(dock)  # any change of state counts them again
        dock.topbar.folder_button.setText.assert_called_with("2")
        self.assertEqual(self.folder_rows(dock)[1:], ["/data/images", "/data/library (read only)", "Add folder…"])
        self.assertEqual(QFileDialog.calls, [])
        saved = dict(self.saved_params)
        for row, warned in ((1, False), (2, True)):
            dock.topbar.folder_rows[row][1].clicked.emit()
            self.assertEqual("may write in it" in QMessageBox.questions[-1][2], warned)
        self.assertEqual(self.saved_params, saved, "No keeps them")
        QMessageBox.answer = QMessageBox.StandardButton.Yes
        dock.topbar.folder_rows[2][1].clicked.emit()
        self.assertEqual((self.saved_params["AllowedFolders"], self.saved_params["ReadOnlyFolders"]),
                         ("/data/images", ""))
        self.folder_rows(dock)
        dock.topbar.folder_rows[1][1].clicked.emit()
        self.assertEqual(self.saved_params["AllowedFolders"], "")

    # Connecting is the user's click (S6 of odd/tasks/release-0.1.md)

    def connection(self, dock):
        """What the top bar offers: (Disconnect, Connect, New chat)."""
        bar = dock.topbar
        return tuple(button.setVisible.call_args[0][0] for button in (bar.disconnect_button, bar.connect_button,
                                                                      bar.new_button))

    def test_opening_the_chat_connects_nothing_until_connect_is_clicked(self):
        dock = self.dock_module.open_chat()
        self.assertEqual((QProcess.instances, self.bridge_starts, self.saved_params), ([], 0, {}))
        self.assertEqual(dock.topbar.provider_combo.current(), "Custom")
        self.assertEqual(self.connection(dock), (False, True, False))
        dock.topbar.connect_button.clicked.emit()
        self.assertEqual((len(QProcess.instances), self.bridge_starts, QMessageBox.questions), (1, 1, []))
        self.assertEqual(self.connection(dock), (True, False, True))

    def test_disconnect_stops_the_agent_and_keeps_the_conversation(self):
        dock, proc = self.ready()
        before = list(dock.controller.transcript)
        dock.topbar.disconnect_button.clicked.emit()
        self.assertIn("terminate", proc.calls)
        self.assertEqual((dock.controller.running, dock.controller.transcript), (False, before))
        self.assertEqual(self.connection(dock), (False, True, False))

    def test_connecting_to_another_agent_asks_before_ending_the_chat(self):
        dock, proc = self.ready()
        combo = dock.topbar.provider_combo
        combo.setCurrentIndex(1)
        self.assertEqual(self.connection(dock), (True, True, False))
        dock.topbar.status.setToolTip.assert_called_with("Not connected")
        dock.topbar.connect_button.clicked.emit()  # No
        self.assertEqual(QMessageBox.questions[0][2], "The current chat ends.\n\nConnect to Codex?")
        self.assertEqual((len(QProcess.instances), self.saved_params), (1, {}))
        combo.setCurrentIndex(2)
        self.assertEqual(self.connection(dock), (True, False, True), "back to the one in use")
        self.assertNotIn("terminate", proc.calls)

    def test_a_message_written_before_connecting_goes_once_the_session_is_up(self):
        dock = self.dock_module.open_chat()
        dock.composer.set_can_send.assert_called_with(True)
        dock.composer.send.side_effect = lambda: dock.composer.on_send("hola")
        self.assertFalse(dock.composer.on_send("hola"), "it stays in the composer")
        [proc] = QProcess.instances
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        run_event_loop()
        dock.composer.send.assert_not_called()
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        run_event_loop()
        dock.composer.send.assert_called_once_with()
        self.assertEqual(proc.messages()[-1]["method"], "session/prompt")

    def test_that_message_is_not_sent_when_the_agent_fails_or_the_user_says_no(self):
        for says_no in (False, True):
            with self.subTest(says_no=says_no):
                self.setUp()
                dock = self.dock_module.open_chat()
                with mock.patch.object(self.dock_module.consent, "needed", lambda provider: says_no):
                    dock.composer.on_send("hola")
                if not says_no:
                    QProcess.instances[-1].finished.emit(1, QProcess.ExitStatus.NormalExit)
                self.assertFalse(dock.controller.running)
                self.connect(dock)
                proc = QProcess.instances[-1]
                proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
                proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
                run_event_loop()
                dock.composer.send.assert_not_called()

    def test_picking_another_agent_cancels_the_message_that_waits(self):
        dock = self.dock_module.open_chat()
        dock.composer.on_send("hola")
        proc = QProcess.instances[-1]
        dock.topbar.provider_combo.setCurrentIndex(1)
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        run_event_loop()
        dock.composer.send.assert_not_called()

    def test_taking_out_the_agent_picked_shows_the_options_of_the_one_in_use_again(self):
        dock, proc = self.ready(config_options=CONFIG_OPTIONS)
        dock.topbar.provider_combo.setCurrentIndex(1)
        self.assertFalse(dock.topbar.model_combo.visible)
        QMessageBox.answer = QMessageBox.StandardButton.Yes
        hidden = []
        with mock.patch.object(self.dock_module.providers, "set_hidden", lambda *args: hidden.append(args)), \
                mock.patch.dict(ADAPTERS):
            del ADAPTERS["codex-acp"]
            dock._hide_agent("codex")
        self.assertEqual((hidden, dock.topbar.provider_combo.current()), ([("codex", True)], "Custom"))
        self.assertTrue(dock.topbar.model_combo.visible)

    def test_a_new_chat_with_an_accepted_agent_asks_nothing(self):
        dock, proc = self.ready()
        dock.topbar.new_button.clicked.emit()
        self.assertEqual((len(QProcess.instances), QMessageBox.questions), (2, []))

    def test_connect_starts_only_the_agent_it_showed(self):
        """Its program went away meanwhile: the next one is shown, not started."""
        self.saved_params["Provider"] = "codex"
        dock = self.dock_module.open_chat()
        self.assertEqual(dock.topbar.provider_combo.current(), "Codex")
        with mock.patch.dict(ADAPTERS):
            del ADAPTERS["codex-acp"]
            self.connect(dock)
            self.assertEqual((QProcess.instances, dock.topbar.provider_combo.current()), ([], "Custom"))
            self.connect(dock)
        self.assertEqual(len(QProcess.instances), 1)

    def test_nothing_starts_until_what_is_sent_is_accepted(self):
        dock = self.dock_module.open_chat()
        with mock.patch.object(self.dock_module.consent, "needed", lambda provider: provider not in self.consents):
            dock.topbar.connect_button.clicked.emit()  # No
            self.assertEqual((QProcess.instances, self.bridge_starts, self.consents), ([], 0, []))
            text = QMessageBox.questions[0][2]
            self.assertIn("your messages", text)
            self.assertTrue(text.endswith("Connect to Custom?"))
            self.connect(dock)
        self.assertEqual((len(QProcess.instances), [provider["id"] for provider in self.consents]), (1, ["custom"]))

    def test_the_status_dot_follows_the_session(self):
        dock, proc = self.open()
        said = dock.topbar.status.setToolTip
        said.assert_called_with("Starting…")
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        said.assert_called_with("Ready")
        self.send(dock)
        said.assert_called_with("Working…")
        dock.controller.close()
        dock.state_changed()
        said.assert_called_with("Not connected")

    def test_the_gear_button_opens_the_settings(self):
        dock, proc = self.ready()
        gear = dock.topbar.settings_button
        self.assertEqual(gear.args, ("",), "an icon")
        gear.setObjectName.assert_called_once_with("iconButton")
        gear.setToolTip.assert_called_once_with("Settings: agents, API providers and folders")
        gear.setAccessibleName.assert_called_once_with("Settings: agents, API providers and folders")
        gear.clicked.emit()
        dock.config_dialog.open.assert_called_once_with()
        self.assertEqual(len(QProcess.instances), 1)

    # A folder for this chat only (S5 of odd/tasks/agent-config.md)

    def test_the_folder_button_gives_the_picked_folder_to_this_chat(self):
        path_policy = importlib.import_module("freecad.maxfcagent.path_policy")
        self.addCleanup(path_policy.set_session_folder, None)
        folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-dock-given-"))
        self.addCleanup(shutil.rmtree, folder, True)
        dock, proc = self.open()
        button, tooltip = dock.topbar.folder_button, dock.topbar.context.setToolTip
        text = "Let MaxFCAgent's tools read and write in another folder, for this chat only"
        self.assertEqual(button.args, ("",), "an icon")
        button.setToolTip.assert_called_once_with("Add folder…\n" + text)
        button.setAccessibleName.assert_called_once_with("Add folder…")
        button.setEnabled.assert_called_with(False)
        proc.out({"id": proc.messages()[-1]["id"], "result": {"protocolVersion": 1}})
        button.setEnabled.assert_called_with(False)
        proc.out({"id": proc.messages()[-1]["id"], "result": {"sessionId": "sess_1"}})
        button.setEnabled.assert_called_with(True)
        before = list(dock.controller.transcript)
        button.clicked.emit()  # Cancel
        self.assertEqual(QFileDialog.calls, [(dock, "Choose a folder for this chat")])
        self.assertEqual((dock.controller.transcript, path_policy.session_grants()), (before, []))
        QFileDialog.folder = folder
        button.clicked.emit()
        self.assertEqual(path_policy.session_grants(), [folder])
        button.setText.assert_called_with("1")
        self.assertEqual(len(dock.controller.transcript), len(before) + 1)
        tooltip.assert_called_with("%s\nFolders given to this chat:\n%s" % (proc.cwd, folder))
        dock.topbar.context.setText.assert_called_with(proc.cwd)
        self.assertEqual(self.saved_params, {}, "nothing goes to the preferences")
        dock.topbar.new_button.clicked.emit()
        button.setEnabled.assert_called_with(False)
        button.setText.assert_called_with("")
        self.assertEqual(path_policy.session_grants(), [])
        tooltip.assert_called_with(QProcess.instances[-1].cwd)

    def test_a_folder_picked_after_the_agent_exited_is_not_given(self):
        path_policy = importlib.import_module("freecad.maxfcagent.path_policy")
        dock, proc = self.ready()

        def exits_meanwhile(*args):  # the dialog runs the event loop
            proc.running = False
            proc.finished.emit(1, QProcess.ExitStatus.NormalExit)
            return self.home

        with mock.patch.object(QFileDialog, "getExistingDirectory", exits_meanwhile):
            dock.topbar.folder_button.clicked.emit()
        self.assertEqual(path_policy.session_grants(), [])
        dock.topbar.folder_button.setEnabled.assert_called_with(False)

    def test_a_folder_picked_for_a_replaced_chat_is_not_given(self):  # verification F2
        path_policy = importlib.import_module("freecad.maxfcagent.path_policy")
        self.addCleanup(path_policy.set_session_folder, None)
        dock, _ = self.ready()

        def replaced(*args):
            dock.controller.start()
            proc = QProcess.instances[-1]
            for result in ({"protocolVersion": 1}, {"sessionId": "sess_2"}):
                proc.out({"id": proc.messages()[-1]["id"], "result": result})
            return self.home

        with mock.patch.object(QFileDialog, "getExistingDirectory", replaced):
            dock.topbar.folder_button.clicked.emit()
        self.assertTrue(dock.controller.can_attach)
        self.assertEqual(path_policy.session_grants(), [])

    def test_a_closed_settings_dialog_is_released(self):
        dock, proc = self.ready()
        first = self.pick_add(dock)
        first.setAttribute.assert_called_once_with(self.qt.WidgetAttribute.WA_DeleteOnClose)
        first.finished.connect.call_args[0][0](0)
        self.assertIsNone(dock.config_dialog)
        second = self.pick_add(dock)
        self.assertIsNot(second, first)
        first.finished.connect.call_args[0][0](0)  # a late signal of the first never drops the second
        self.assertIs(dock.config_dialog, second)

    def test_without_providers_the_combo_offers_only_add(self):
        def none_found():
            raise self.dock_module.providers.ChatError("Cannot find the agent")

        with mock.patch.object(self.dock_module.providers, "available", none_found):
            dock = self.dock_module.open_chat()
        combo = dock.topbar.provider_combo
        self.assertEqual((combo.items, combo.current()), ([("Add…", "settings:add")], None))
        combo.setEnabled.assert_not_called()  # a combo is enabled unless told otherwise
        dialog = self.pick_add(dock)
        dialog.open.assert_called_once_with()
        self.assertIsNone(combo.current())
        self.assertEqual(list(dialog.install_buttons), ["claude", "codex", "gemini", "antigravity"])

    # S5 installing an agent from the settings dialog

    GEMINI_PLAN = {"id": "gemini", "provider": "gemini", "name": "Gemini", "title": "Gemini CLI", "version": "0.73.0",
                   "kind": "npx", "ready": True, "problem": None, "package": "@google/gemini-cli@0.73.0",
                   "args": ["--acp"], "npx": "/usr/bin/npx", "node": "v24.1.0", "node_min": "20"}
    GEMINI = {"id": "gemini", "version": "0.73.0", "kind": "binary", "sha256": "a" * 64, "url": "https://x/y",
              "cmd": "gemini", "args": ["--acp"], "dir": "/data/MaxFCAgent/agents/gemini/0.73.0"}

    def pick_install(self, plan=None, install=None, buttons="install_buttons"):
        """A ready dock whose settings dialog's Install… button for Gemini (or the one in ``buttons``) was clicked,
        with the registry plan ``plan`` and ``install`` as the installer; returns (dock, proc, dialog, calls)."""
        calls = []
        dialog_module = importlib.import_module("freecad.maxfcagent.chat.install_dialog")

        def build_plan(provider_id):
            calls.append(("plan", provider_id))
            return dict(plan or self.GEMINI_PLAN)

        def run_install(plan, root, progress, cancelled):
            calls.append(("install", plan["id"], root))
            if install is not None:
                return install(progress, cancelled)
            progress(5, 10)
            self.installed["gemini"] = self.GEMINI
            return self.GEMINI

        for name, value in (("build_plan", build_plan), ("run_install", run_install)):
            patch = mock.patch.object(dialog_module, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        dock, proc = self.ready()
        getattr(self.pick_add(dock), buttons)["gemini"].clicked.emit()
        return dock, proc, dock.install_dialog, calls

    def test_an_install_button_opens_the_dialog_and_nothing_downloads_before_install(self):
        dock, proc, dialog, calls = self.pick_install()
        self.assertEqual(dock.topbar.provider_combo.current(), "Custom", "the combo shows the provider in use")
        self.assertEqual((len(QProcess.instances), dock.controller.provider), (1, "custom"), "no new chat")
        self.assertIs(dialog.args[-1], dock.config_dialog)
        dialog.open.assert_called_once_with()
        dialog.setWindowTitle.assert_called_with("Install Gemini")
        dialog.install_button.setEnabled.assert_called_with(False)
        run_event_loop()  # the registry is read off the GUI thread
        self.assertEqual(calls, [("plan", "gemini")])
        dialog.details.setText.assert_called_with(
            "Agent: Gemini CLI 0.73.0\nFrom: npm package @google/gemini-cli@0.73.0, run with npx (it downloads the "
            "package on first start)\nNode.js: v24.1.0")
        dialog.note.setText.assert_called_with("The agent may ask you to sign in on first use.")
        dialog.install_button.setEnabled.assert_called_with(True)
        self.assertEqual(calls, [("plan", "gemini")], "nothing is installed without the Install click")

    def test_a_closed_install_dialog_is_released(self):
        # Review R3-003: each pick makes a new dialog; a closed one is deleted and the dock lets go of it.
        dock, proc, first, calls = self.pick_install()
        first.setAttribute.assert_called_once_with(self.qt.WidgetAttribute.WA_DeleteOnClose)
        run_event_loop()
        first.finished.connect.call_args[0][0](0)  # the user closed it
        self.assertIsNone(dock.install_dialog)
        dock.config_dialog.install_buttons["gemini"].clicked.emit()
        second = dock.install_dialog
        self.assertIsNot(second, first)
        second.setAttribute.assert_called_once_with(self.qt.WidgetAttribute.WA_DeleteOnClose)
        first.finished.connect.call_args[0][0](0)  # a late signal of the first never drops the second
        self.assertIs(dock.install_dialog, second)

    def test_install_shows_the_agent_ready_to_connect(self):
        dock, proc, dialog, calls = self.pick_install()
        run_event_loop()
        since = len(Widget.instances)
        dialog.install_button.clicked.emit()
        run_event_loop()
        self.assertEqual(calls, [("plan", "gemini"), ("install", "gemini", "/home/u/.local/share/FreeCAD/MaxFCAgent")])
        dialog.progress.setValue.assert_any_call(500)
        dialog.accept.assert_called_once_with()
        self.assertNotIn("terminate", proc.calls, "the chat goes on")
        self.assertEqual(dock.topbar.provider_combo.current(), "Gemini")
        dock.topbar.connect_button.setVisible.assert_called_with(True)
        self.connect(dock)
        self.assertEqual(self.saved_params, {"Provider": "gemini"})
        self.assertIn("terminate", proc.calls)
        self.assertEqual((QProcess.instances[-1].program, QProcess.instances[-1].arguments),
                         ("/data/MaxFCAgent/agents/gemini/0.73.0/gemini", ["--acp"]))
        self.assertEqual(dock.controller.provider, "gemini")
        combo = dock.topbar.provider_combo
        self.assertEqual(combo.current(), "Gemini")
        self.assertEqual([data for _, data in combo.items], ["claude", "codex", "gemini", "custom",
                                                             "settings:add"])
        self.assertIn("Installed by MaxFCAgent, version 0.73.0", self.row_labels(since))
        self.assertEqual(list(dock.config_dialog.install_buttons), ["antigravity"], "the open settings follow")

    def test_cancel_during_install_stops_it_and_selects_nothing(self):
        started, finished = threading.Event(), threading.Event()

        def install(progress, cancelled):
            started.set()
            try:
                while not cancelled():
                    time.sleep(0.005)
                raise self.dock_module.install_dialog.agents.InstallCancelled("Install cancelled; nothing was installed.")
            finally:
                finished.set()

        dock, proc, dialog, calls = self.pick_install(install=install)
        run_event_loop()
        dialog.install_button.clicked.emit()
        self.assertTrue(started.wait(5))
        dialog.cancel_button.clicked.emit()
        self.assertTrue(finished.wait(5), "the worker saw the cancel")
        run_event_loop()
        dialog.reject.assert_called_once_with()
        dialog.accept.assert_not_called()
        self.assertEqual((dock.controller.provider, len(QProcess.instances), self.saved_params), ("custom", 1, {}))

    def test_an_install_that_completes_despite_a_late_cancel_is_selected(self):
        # Review R3-002 advisory: a cancel after the install's last check; the agent is installed, so it is used.
        started = threading.Event()

        def install(progress, cancelled):
            started.set()
            while not cancelled():
                time.sleep(0.005)
            self.installed["gemini"] = self.GEMINI
            return self.GEMINI

        dock, proc, dialog, calls = self.pick_install(install=install)
        run_event_loop()
        dialog.install_button.clicked.emit()
        self.assertTrue(started.wait(5))
        dialog.cancel_button.clicked.emit()
        run_event_loop()
        dialog.reject.assert_called_once_with()
        dialog.accept.assert_not_called()
        self.assertEqual(dock.topbar.provider_combo.current(), "Gemini")

    def test_a_failed_install_is_shown_plainly_and_can_be_tried_again(self):
        def install(progress, cancelled):
            raise self.dock_module.install_dialog.agents.AgentError("The Gemini download does not match its sha256.")

        dock, proc, dialog, calls = self.pick_install(install=install)
        run_event_loop()
        dialog.install_button.clicked.emit()
        run_event_loop()
        dialog.error.setText.assert_called_with("The Gemini download does not match its sha256.")
        dialog.error.show.assert_called_with()
        dialog.install_button.setEnabled.assert_called_with(True)
        dialog.install_button.setText.assert_called_with("Try again")
        dialog.accept.assert_not_called()
        self.assertEqual((dock.controller.provider, len(QProcess.instances)), ("custom", 1))

    def test_an_npx_agent_without_node_explains_node_and_installs_nothing(self):
        plan = dict(self.GEMINI_PLAN, npx=None, node=None, ready=False,
                    problem="Node.js is not installed: npx and node must be on PATH.")
        dock, proc, dialog, calls = self.pick_install(plan=plan)
        run_event_loop()
        text = dialog.help.setText.call_args[0][0]
        self.assertIn("Gemini runs with npx, which comes with Node.js 20 or newer.", text)
        self.assertIn('<a href="https://nodejs.org/">https://nodejs.org/</a>', text)
        dialog.help.show.assert_called_with()
        dialog.install_button.setEnabled.assert_called_with(False)
        dialog.install_button.hide.assert_called_with()
        dialog.install_button.clicked.emit()  # even if the click got through
        run_event_loop()
        self.assertEqual(calls, [("plan", "gemini")])

    def test_a_registry_error_is_shown(self):
        dialog_module = importlib.import_module("freecad.maxfcagent.chat.install_dialog")

        def build_plan(provider_id):
            raise dialog_module.agents.AgentError("Cannot read the ACP registry: timed out")

        with mock.patch.object(dialog_module, "build_plan", build_plan):
            dock, proc = self.ready()
            self.pick_add(dock).install_buttons["antigravity"].clicked.emit()
            run_event_loop()
        dock.install_dialog.error.setText.assert_called_with("Cannot read the ACP registry: timed out")
        dock.install_dialog.install_button.setEnabled.assert_called_with(False)

    # Update and uninstall from the settings dialog (S3 of odd/tasks/agent-config.md)

    OLD_GEMINI = dict(GEMINI, version="0.72.0", dir="/data/MaxFCAgent/agents/gemini/0.72.0")
    ROOT = "/home/u/.local/share/FreeCAD/MaxFCAgent"

    def pick_update(self, provider="custom", plan=None):
        """``pick_install`` for the Update… button of Gemini 0.72.0, with ``provider`` in use; also the list
        ``remove_older`` calls go to, each with how many agent processes had been started by then."""
        self.installed["gemini"] = self.OLD_GEMINI
        self.saved_params["Provider"] = provider
        removed = []
        patch = mock.patch.object(self.dock_module.agents, "remove_older",
                                  lambda *args: removed.append((*args, len(QProcess.instances))))
        patch.start()
        self.addCleanup(patch.stop)
        return (*self.pick_install(plan=plan, buttons="update_buttons"), removed)

    def test_update_shows_the_installed_version_and_installs_nothing_before_the_click(self):
        dock, proc, dialog, calls, removed = self.pick_update()
        dialog.setWindowTitle.assert_called_with("Update Gemini")
        self.assertEqual(dialog.install_button.args, ("Update",))
        run_event_loop()
        text = dialog.details.setText.call_args[0][0]
        self.assertIn("Agent: Gemini CLI 0.73.0\n", text)
        self.assertIn("Installed version: 0.72.0", text)
        dialog.install_button.setEnabled.assert_called_with(True)
        self.assertEqual((calls, removed), ([("plan", "gemini")], []))

    def test_an_agent_without_a_newer_version_is_up_to_date(self):
        for version in ("0.72.0", "0.71.0"):
            with self.subTest(registry=version):
                self.setUp()
                dock, proc, dialog, calls, removed = self.pick_update(plan=dict(self.GEMINI_PLAN, version=version))
                run_event_loop()
                dialog.status.setText.assert_called_with("Gemini 0.72.0 is up to date.")
                dialog.status.hide.assert_called_once_with()  # only while the dialog was built
                dialog.install_button.hide.assert_called_with()
                dialog.cancel_button.setText.assert_called_with("Close")
                dialog.install_button.clicked.emit()  # even if the click got through
                run_event_loop()
                self.assertEqual((calls, removed), ([("plan", "gemini")], []))

    def test_an_update_the_registry_cannot_offer_shows_why(self):
        plan = dict(self.GEMINI_PLAN, version=None, kind=None, ready=False,
                    problem="The ACP registry does not list Gemini.")
        dock, proc, dialog, calls, removed = self.pick_update(plan=plan)
        run_event_loop()
        dialog.error.setText.assert_called_with("The ACP registry does not list Gemini.")

    def test_updating_the_agent_in_use_starts_a_new_chat_then_removes_the_older_versions(self):
        dock, proc, dialog, calls, removed = self.pick_update("gemini")
        self.assertEqual(proc.program, "/data/MaxFCAgent/agents/gemini/0.72.0/gemini")
        run_event_loop()
        dialog.install_button.clicked.emit()
        run_event_loop()
        self.assertIn("terminate", proc.calls)
        self.assertEqual(QProcess.instances[-1].program, "/data/MaxFCAgent/agents/gemini/0.73.0/gemini")
        self.assertEqual(dock.controller.provider, "gemini")
        self.assertEqual(removed, [(self.ROOT, "gemini", "0.73.0", 2)])
        dialog.accept.assert_called_once_with()

    def test_updating_another_agent_keeps_the_running_chat(self):
        dock, proc, dialog, calls, removed = self.pick_update("codex")
        run_event_loop()
        since = len(Widget.instances)
        dialog.install_button.clicked.emit()
        run_event_loop()
        self.assertNotIn("terminate", proc.calls)
        self.assertEqual((len(QProcess.instances), dock.controller.provider, self.saved_params),
                         (1, "codex", {"Provider": "codex"}))
        self.assertTrue(dock.controller.can_send)
        self.assertEqual(dock.topbar.provider_combo.current(), "Codex")
        self.assertIn("Installed by MaxFCAgent, version 0.73.0", self.row_labels(since))
        self.assertEqual(removed, [(self.ROOT, "gemini", "0.73.0", 1)])

    def pick_uninstall(self, provider, answer, error=None):
        """A ready dock with ``provider`` in use whose settings dialog's Uninstall button for Gemini was clicked
        and the question answered ``answer``; returns (dock, proc, calls), ``calls`` holding what ``uninstall`` got
        and whether the agent running before had been stopped by then."""
        self.installed["gemini"] = self.GEMINI
        self.saved_params["Provider"] = provider
        QMessageBox.answer = answer
        calls = []

        def uninstall(root, agent_id):
            calls.append((root, agent_id, "terminate" in proc.calls and not proc.running))
            if error is not None:
                raise self.dock_module.agents.AgentError(error)
            del self.installed["gemini"]

        patch = mock.patch.object(self.dock_module.agents, "uninstall", uninstall)
        patch.start()
        self.addCleanup(patch.stop)
        dock, proc = self.ready()
        self.pick_add(dock).uninstall_buttons["gemini"].clicked.emit()
        return dock, proc, calls

    def test_uninstall_asks_first_and_no_changes_nothing(self):
        for provider, ends in (("gemini", True), ("codex", False)):
            with self.subTest(provider=provider):
                self.setUp()
                dock, proc, calls = self.pick_uninstall(provider, QMessageBox.StandardButton.No)
                [(parent, _, text, _, default)] = QMessageBox.questions
                self.assertIs(parent, dock.config_dialog)
                self.assertIn("Uninstall Gemini?", text)
                self.assertIn("sign-in is kept", text)
                self.assertEqual("the current chat ends" in text, ends)
                self.assertEqual(default, QMessageBox.StandardButton.No)
                self.assertEqual((calls, len(QProcess.instances), dock.controller.provider), ([], 1, provider))
                self.assertNotIn("terminate", proc.calls)
                self.assertEqual(list(dock.config_dialog.uninstall_buttons), ["gemini"])

    def test_uninstalling_the_agent_in_use_stops_it_first_and_shows_the_next_provider(self):
        dock, proc, calls = self.pick_uninstall("gemini", QMessageBox.StandardButton.Yes)
        self.assertEqual(calls, [(self.ROOT, "gemini", True)], "its process was gone before the removal")
        self.assertEqual((len(QProcess.instances), dock.controller.running), (1, False))
        self.assertEqual(dock.topbar.provider_combo.current(), "Custom")
        self.assertNotIn("gemini", [data for _, data in dock.topbar.provider_combo.items])
        self.assertEqual(list(dock.config_dialog.uninstall_buttons), [])
        self.assertEqual(QMessageBox.warnings, [])

    def test_uninstalling_an_agent_keeps_its_web_switch(self):
        """S9: it is still off when the agent is installed again."""
        self.saved_bools["WebGemini"] = False
        dock, proc, calls = self.pick_uninstall("gemini", QMessageBox.StandardButton.Yes)
        self.assertIn("--admin-policy", proc.arguments)
        self.assertEqual(self.saved_bools, {"AgentSandbox": False, "WebGemini": False})
        self.assertIs(dock.config_dialog.web_boxes["gemini"].isChecked(), False)
        self.installed["gemini"] = self.GEMINI
        dock._agent_installed("gemini")
        self.assertIn("--admin-policy", QProcess.instances[-1].arguments)

    def test_uninstalling_another_agent_keeps_the_running_chat(self):
        dock, proc, calls = self.pick_uninstall("codex", QMessageBox.StandardButton.Yes)
        self.assertEqual(calls, [(self.ROOT, "gemini", False)])
        self.assertNotIn("terminate", proc.calls)
        self.assertEqual((len(QProcess.instances), dock.controller.provider), (1, "codex"))
        self.assertTrue(dock.controller.can_send)
        combo = dock.topbar.provider_combo
        self.assertEqual((combo.current(), [data for _, data in combo.items]),
                         ("Codex", ["claude", "codex", "custom", "settings:add"]))
        self.assertEqual(list(dock.config_dialog.install_buttons), ["gemini", "antigravity"])

    def test_the_install_dialog_grows_to_show_the_whole_plan(self):
        """Its texts wrap: without this the checksum and the folder were cut."""
        dock, _ = self.ready()
        dock._open_settings()
        dock.config_dialog.install_buttons["gemini"].clicked.emit()
        dialog = dock.install_dialog
        dialog.layout.return_value.minimumHeightForWidth.return_value = 236
        dialog.event(mock.MagicMock(type=lambda: sys.modules["PySide.QtCore"].QEvent.Type.LayoutRequest))
        dialog.setMinimumHeight.assert_called_with(236)

    def test_uninstalling_the_only_agent_shows_that_none_is_found(self):
        providers = self.dock_module.providers
        with mock.patch.object(providers, "available", lambda: providers.available_providers(
                "", lambda name: None, self.installed)):
            dock, proc, calls = self.pick_uninstall("gemini", QMessageBox.StandardButton.Yes)
        self.assertEqual((len(calls), len(QProcess.instances)), (1, 1))
        self.assertEqual((dock.topbar.provider_combo.items, dock.topbar.provider_combo.current()),
                         ([("Add…", "settings:add")], None))
        self.assertEqual(dock.controller.transcript[-1]["kind"], "error")
        self.assertIn("There is no agent to use", dock.controller.transcript[-1]["text"])

    def test_a_failed_removal_is_reported_and_the_rows_show_what_is_installed(self):
        for provider, running in (("codex", True), ("gemini", False)):  # the agent in use was stopped
            with self.subTest(provider=provider):
                self.setUp()
                dock, proc, calls = self.pick_uninstall(provider, QMessageBox.StandardButton.Yes,
                                                        error="Cannot remove /data/gemini: in use")
                [(parent, _, text)] = QMessageBox.warnings
                self.assertIs(parent, dock.config_dialog)
                self.assertEqual(text, "Cannot remove /data/gemini: in use")
                self.assertEqual((len(QProcess.instances), dock.controller.running), (1, running))
                self.assertEqual(list(dock.config_dialog.uninstall_buttons), ["gemini"])

    # S4 markups

    def open_markup(self, png=fake_png(800, 600)):
        """A ready dock whose Mark up… command was clicked on a capture returning ``png``."""
        with mock.patch.object(self.dock_module, "capture_current_view", lambda: png):
            dock, proc = self.ready({"image": True})
            dock.composer.on_markup()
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
        self.assertEqual([a["name"] for a in self.shown(dock)], ["markup-1.png"])
        self.send(dock, "agujero acá")
        self.assertEqual(proc.messages()[-1]["params"]["prompt"][-1], attachment["block"])

    def test_each_markup_gets_the_next_number(self):
        dock, proc, first = self.open_markup()
        self.draw(first, (100, 100))
        first.attach_button.clicked.emit()
        with mock.patch.object(self.dock_module, "capture_current_view", lambda: fake_png(640, 480)):
            dock.composer.on_markup()
        second = self.editors()[-1]
        self.assertIsNot(second, first)
        self.draw(second, (100, 100), size=(640, 480))
        second.attach_button.clicked.emit()
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["markup-1.png", "markup-2.png"])
        self.assertEqual(self.decoded(dock.controller.attachments[1])["size"], [640, 480])

    def test_a_thumbnail_click_marks_up_that_image_in_its_place(self):
        dock, proc = self.ready({"image": True})
        dock.composer.on_paste_image("pasted-1.png", fake_png(320, 200))
        dock.composer.on_paste_image("pasted-2.png", fake_png(640, 480))
        first = dict(dock.controller.attachments[0])
        dock.composer.on_open_attachment(1)
        editor = self.editors()[-1]
        self.assertIs(editor.args[-1], dock)
        editor.open.assert_called_once_with()
        self.draw(editor, (100, 100), size=(640, 480))
        editor.attach_button.clicked.emit()
        self.assertEqual([a["name"] for a in dock.controller.attachments], ["pasted-1.png", "pasted-2.png"])
        self.assertEqual(dock.controller.attachments[0], first)
        self.assertEqual(self.decoded(dock.controller.attachments[1]), {"size": [640, 480], "ops": [  # that image
            ["pen", [255, 0, 0], 6], ["point", [100, 100]], ["end"]]})
        self.assertEqual(self.shown(dock)[1]["png"], base64.b64decode(dock.controller.attachments[1]["block"]["data"]))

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
        self.assertEqual(self.shown(dock), [])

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
            dock.composer.on_markup()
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
            dock.composer.on_markup()
        self.assertEqual(self.editors(), [])
        errors = [e["text"] for e in dock.controller.transcript if e["kind"] == "error"]
        self.assertEqual(errors, ["Cannot capture the view: there is no active 3D view to capture"])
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
        self.main_window.addDockWidget.assert_called_once()
        self.assertEqual((QProcess.instances, self.bridge_starts), ([], 0), "opening the chat starts nothing")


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

    def RemString(self, name):
        self.strings.pop(name, None)

    def SetBool(self, name, value):
        self.bools[name] = value

    def GetBool(self, name, default=False):
        return self.bools.get(name, default)


class GlobalToolbarTest(unittest.TestCase):
    """init_gui's MaxFCAgent toolbar in the user's global toolbars, with stubbed FreeCAD and FreeCADGui."""

    def setUp(self):
        self.params = {}
        self.language_calls = []
        self.preference_pages = []
        qtcore = types.SimpleNamespace(QTimer=QTimer)
        qtwidgets = types.SimpleNamespace()
        modules = {
            "FreeCAD": types.SimpleNamespace(ParamGet=lambda path: self.params.setdefault(path, ParamGroup()),
                                             Console=mock.MagicMock()),
            "FreeCADGui": types.SimpleNamespace(
                addCommand=lambda name, command: self.language_calls.append("command"),
                addWorkbench=lambda workbench: None, Workbench=object,
                addIconPath=lambda path: None,
                addLanguagePath=lambda path: self.language_calls.append(("path", path)),
                updateLocale=lambda: self.language_calls.append("locale"),
                addPreferencePage=lambda page, group: self.preference_pages.append((page, group))),
            "PySide": types.SimpleNamespace(QtCore=qtcore, QtWidgets=qtwidgets),
            "PySide.QtCore": qtcore,
            "PySide.QtWidgets": qtwidgets,
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        fake_settings_widgets(self)
        package = vars(importlib.import_module("freecad.maxfcagent"))
        for name in ("freecad.maxfcagent.init_gui", "freecad.maxfcagent.commands", "freecad.maxfcagent.gui_bridge",
                     "freecad.maxfcagent.preferences"):
            sys.modules.pop(name, None)
            self.addCleanup(sys.modules.pop, name, None)
            # "from freecad.maxfcagent import commands" takes the package attribute an earlier test left; the
            # attribute is put back afterwards, so the stub-bound module does not leak into later tests either
            attribute = name.rsplit(".", 1)[1]
            if attribute in package:
                self.addCleanup(package.__setitem__, attribute, package[attribute])
            else:
                self.addCleanup(package.pop, attribute, None)
            package.pop(attribute, None)

    def toolbars(self):
        return self.params.setdefault("User parameter:BaseApp/Workbench/Global/Toolbar", ParamGroup())

    def load(self):
        importlib.import_module("freecad.maxfcagent.init_gui")
        return self.toolbars().groups["MaxFCAgent"]

    def test_the_allowed_folders_page_is_in_the_preferences(self):
        """S3a: Edit > Preferences > MaxFCAgent lists the folders the tools may use."""
        self.load()
        from freecad.maxfcagent import preferences

        self.assertEqual(self.preference_pages, [(preferences.AllowedFoldersPage, "MaxFCAgent")])

    def test_translations_load_before_the_commands_register(self):
        """S1, S3: FreeCAD loads MaxFCAgent_<locale>.qm from the package's translations folder."""
        self.load()
        folder = os.path.join(REPO, "freecad", "maxfcagent", "translations")
        self.assertEqual(self.language_calls[:2], [("path", folder), "locale"])
        self.assertIn("command", self.language_calls[2:])

    def test_new_profile_gets_a_toolbar_with_only_the_chat_command(self):
        group = self.load()
        self.assertEqual(group.strings, {"Name": "MaxFCAgent", "MaxFCAgent_OpenChat": "FreeCAD"})
        self.assertEqual(group.bools, {"Active": True})

    def old_toolbar(self, *commands_, active=False):
        old = self.toolbars().GetGroup("MaxFCAgent")
        old.strings = {"Name": "MaxFCAgent", **{name: "FreeCAD" for name in commands_}}
        old.bools = {"Active": active}
        return old

    def test_toolbar_with_the_old_default_set_is_reduced_to_the_chat_command(self):
        self.old_toolbar("MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge",
                         "MaxFCAgent_AddNote")
        other = self.toolbars().GetGroup("Custom_1")
        other.strings = {"Name": "Mine", "Std_Open": "Std"}
        group = self.load()
        self.assertEqual(list(group.strings.items()), [("Name", "MaxFCAgent"), ("MaxFCAgent_OpenChat", "FreeCAD")])
        self.assertEqual(group.bools, {"Active": False})
        self.assertEqual((other.strings, other.bools), ({"Name": "Mine", "Std_Open": "Std"}, {}))
        self.assertEqual(self.toolbars().GetGroups(), ["MaxFCAgent", "Custom_1"])

    def test_toolbars_with_the_earlier_bridge_defaults_are_reduced_to_the_chat_command(self):
        for old in (("MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge"),
                    ("MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge", "MaxFCAgent_OpenChat")):
            with self.subTest(old=old):
                self.setUp()
                self.old_toolbar(*old, active=True)
                group = self.load()
                self.assertEqual(list(group.strings.items()),
                                 [("Name", "MaxFCAgent"), ("MaxFCAgent_OpenChat", "FreeCAD")])
                self.assertEqual(group.bools, {"Active": True})

    def test_customized_toolbar_is_left_alone(self):
        for strings in ({"Name": "MaxFCAgent", "MaxFCAgent_OpenChat": "FreeCAD", "Std_New": "Std"},
                        {"Name": "MaxFCAgent", "MaxFCAgent_AddNote": "FreeCAD"},
                        {"Name": "MaxFCAgent", "MaxFCAgent_StartBridge": "FreeCAD", "Std_New": "Std"},
                        {"Name": "Agent", "MaxFCAgent_OpenChat": "Mine", "MaxFCAgent_StartBridge": "FreeCAD",
                         "MaxFCAgent_StopBridge": "FreeCAD", "MaxFCAgent_AddNote": "FreeCAD", "Std_New": "Std"}):
            with self.subTest(strings=strings):
                self.setUp()
                old = self.toolbars().GetGroup("MaxFCAgent")
                old.strings, old.bools = dict(strings), {"Active": False}
                group = self.load()
                self.assertEqual(list(group.strings.items()), list(strings.items()))
                self.assertEqual(group.bools, {"Active": False})

    def restart(self):
        sys.modules.pop("freecad.maxfcagent.init_gui")
        return self.load()

    def test_a_removed_chat_button_is_not_re_added(self):
        for old in ((), ("MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge",
                         "MaxFCAgent_AddNote")):
            with self.subTest(old=old):
                self.setUp()
                if old:
                    self.old_toolbar(*old)
                group = self.load()
                group.RemString("MaxFCAgent_OpenChat")  # the user removes the chat button
                group = self.restart()
                self.assertEqual(list(group.strings.items()), [("Name", "MaxFCAgent")])
                self.assertEqual(self.toolbars().GetGroups(), ["MaxFCAgent"])

    def test_the_migration_runs_once(self):
        # After the first start, a toolbar the user rebuilds into an earlier default set is theirs to keep.
        for rebuilt in (("MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge"),
                        ("MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge")):
            with self.subTest(rebuilt=rebuilt):
                self.setUp()
                self.load()
                group = self.old_toolbar(*rebuilt, active=True)
                group = self.restart()
                self.assertEqual(list(group.strings.items()),
                                 [("Name", "MaxFCAgent")] + [(name, "FreeCAD") for name in rebuilt])

    def test_a_deleted_toolbar_is_not_recreated(self):
        self.load()
        del self.toolbars().groups["MaxFCAgent"]  # the user deletes the toolbar
        sys.modules.pop("freecad.maxfcagent.init_gui")
        importlib.import_module("freecad.maxfcagent.init_gui")
        self.assertEqual(self.toolbars().GetGroups(), [])


if __name__ == "__main__":
    unittest.main()
