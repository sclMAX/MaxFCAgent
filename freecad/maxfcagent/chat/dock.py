# SPDX-License-Identifier: LGPL-3.0-only
"""The chat dock (S5): a thin PySide view over ChatController, with the agent run by a QProcess.

Everything runs on the Qt main thread: QProcess delivers the agent's output through signals there.
Closing the dock or quitting FreeCAD terminates the agent process.
"""

import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from .. import gui_bridge, turns
from .controller import ChatController, read_agent_preference, render_html, resolve_command, session_cwd

TERMINATE_WAIT_MS = 3000
START_WAIT_MS = 10000

_state = {"dock": None, "quit_hooked": False}


class QProcessTransport:
    """The controller's transport: one QProcess per agent process."""

    def __init__(self, on_stdout, on_stderr, on_exit):
        self._on_stdout, self._on_stderr, self._on_exit = on_stdout, on_stderr, on_exit
        self._program = None
        proc = self._proc = QtCore.QProcess()
        proc.readyReadStandardOutput.connect(self._read_stdout)
        proc.readyReadStandardError.connect(self._read_stderr)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)

    def start(self, program, args, cwd):
        self._program = program
        self._proc.setProgram(program)
        self._proc.setArguments(list(args))
        self._proc.setWorkingDirectory(cwd)
        self._proc.start()
        self._proc.waitForStarted(START_WAIT_MS)  # a failure arrives through errorOccurred

    def write(self, data):
        if self._proc.write(data) < 0:
            raise OSError("cannot write to the agent: %s" % self._proc.errorString())

    def terminate(self):
        proc = self._proc
        if proc.state() == QtCore.QProcess.ProcessState.NotRunning:
            return
        proc.closeWriteChannel()
        proc.terminate()
        if not proc.waitForFinished(TERMINATE_WAIT_MS):
            proc.kill()
            proc.waitForFinished(TERMINATE_WAIT_MS)

    def _read_stdout(self):
        data = self._proc.readAllStandardOutput().data()
        if data:
            self._on_stdout(data)

    def _read_stderr(self):
        data = self._proc.readAllStandardError().data()
        if data:
            self._on_stderr(data)

    def _finished(self, code, status):
        self._read_stderr()
        self._read_stdout()
        if status == QtCore.QProcess.ExitStatus.CrashExit:
            self._on_exit("the agent crashed")
        else:
            self._on_exit("agent exited with code %d" % code)

    def _error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:  # no finished signal follows
            self._on_exit("could not start the agent %s: %s" % (self._program, self._proc.errorString()))


class ChatDock(QtWidgets.QDockWidget):
    """The chat panel. Its buttons call the controller; the controller tells it what to redraw."""

    def __init__(self, parent=None):
        super().__init__("MaxFCAgent chat", parent)
        self.setObjectName("MaxFCAgentChat")
        body = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(body)
        self.view = QtWidgets.QTextBrowser()
        layout.addWidget(self.view)
        self.permission_box = QtWidgets.QWidget()
        self.permission_layout = QtWidgets.QVBoxLayout(self.permission_box)
        layout.addWidget(self.permission_box)
        self.input = QtWidgets.QPlainTextEdit()
        self.input.setPlaceholderText("Ask the agent…")
        self.input.setMaximumHeight(100)
        layout.addWidget(self.input)
        row = QtWidgets.QHBoxLayout()
        self.send_button = QtWidgets.QPushButton("Send")
        self.stop_button = QtWidgets.QPushButton("Stop")
        self.new_button = QtWidgets.QPushButton("New chat")
        self.undo_button = QtWidgets.QPushButton("Deshacer turno")
        self.undo_button.setToolTip("Undo every step the last agent turn left, together")
        for button in (self.send_button, self.stop_button, self.new_button, self.undo_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.setWidget(body)
        self._permission_widgets = []
        self.controller = ChatController(
            self, QProcessTransport, start_bridge=lambda: gui_bridge.start(),
            agent_command=lambda: resolve_command(read_agent_preference()), session_cwd=session_cwd,
            selection=lambda: Gui.Selection.getSelectionEx(), turns=turns)
        self.send_button.clicked.connect(self._send)
        self.stop_button.clicked.connect(self.controller.stop)
        self.new_button.clicked.connect(self.controller.start)
        self.undo_button.clicked.connect(self.controller.undo_turn)
        self.state_changed()

    def _send(self):
        if self.controller.send(self.input.toPlainText()):
            self.input.clear()

    # View interface (ChatController)

    def transcript_changed(self):
        self.view.setHtml(render_html(self.controller.transcript))
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def permissions_changed(self):
        for widget in self._permission_widgets:
            widget.hide()
            widget.deleteLater()
        self._permission_widgets = []
        for request_id, entry in self.controller.permissions.items():
            label = QtWidgets.QLabel("The agent asks permission for: %s" % entry["title"])
            label.setWordWrap(True)
            self.permission_layout.addWidget(label)
            self._permission_widgets.append(label)
            for option in entry["options"]:
                button = QtWidgets.QPushButton(option.get("name") or option["optionId"])
                button.clicked.connect(
                    lambda *_, r=request_id, o=option["optionId"]: self.controller.choose_permission(r, o))
                self.permission_layout.addWidget(button)
                self._permission_widgets.append(button)

    def state_changed(self):
        controller = self.controller
        self.send_button.setEnabled(controller.can_send)
        self.stop_button.setEnabled(controller.can_stop)
        self.undo_button.setEnabled(controller.can_undo)

    def closeEvent(self, event):
        self.controller.close()
        super().closeEvent(event)


def open_chat():
    """Show the chat dock; start the bridge and an agent session unless one is already running."""
    dock = _state["dock"]
    if dock is None:
        dock = ChatDock(Gui.getMainWindow())
        Gui.getMainWindow().addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
        _state["dock"] = dock
    if not _state["quit_hooked"]:
        QtCore.QCoreApplication.instance().aboutToQuit.connect(_quit)
        _state["quit_hooked"] = True
    dock.show()
    dock.raise_()
    if not dock.controller.running:
        dock.controller.start()
    return dock


def _quit():
    dock = _state["dock"]
    if dock is not None:
        dock.controller.close()
