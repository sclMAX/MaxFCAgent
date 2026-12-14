# SPDX-License-Identifier: LGPL-3.0-only
"""The chat dock (S5): a thin PySide view over ChatController, with the agent run by a QProcess.

Everything runs on the Qt main thread: QProcess delivers the agent's output through signals there.
Closing the dock or quitting FreeCAD terminates the agent process.
"""

import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from .. import gui_bridge, turns
from .markup_editor import MarkupEditor
from .controller import ChatController, read_agent_preference, render_html, resolve_command, session_cwd

TERMINATE_WAIT_MS = 3000
START_WAIT_MS = 10000
# Streamed chunks arrive many per second and each redraw re-renders the whole transcript on the main
# thread, which also runs the agent's tool calls: redraw at most once per this interval.
REDRAW_DELAY_MS = 50

_state = {"dock": None, "quit_hooked": False}
# Terminated transports, kept referenced until control returns to the event loop: the controller drops
# a transport from inside its QProcess's own signals (exit, version mismatch), and a QProcess freed
# during its own emission crashes FreeCAD.
_retired = set()
# Native file dialogs may match patterns case-sensitively; a drawing saved as PLANO.PDF must show.
ATTACH_FILTER = "PDF and images (*.pdf *.png *.jpg *.jpeg *.PDF *.PNG *.JPG *.JPEG)"


def capture_current_view():
    """PNG bytes of the active 3D view as the user sees it (tools.gui is imported only once the chat runs)."""
    from ..tools.gui import capture_current_view as capture

    return capture()


class QProcessTransport:
    """The controller's transport: one QProcess per agent process."""

    def __init__(self, on_stdout, on_stderr, on_exit):
        self._on_stdout, self._on_stderr, self._on_exit = on_stdout, on_stderr, on_exit
        self._program = None
        self._terminated = False
        self._delivering = 0  # > 0 while a callback runs from one of the QProcess's own signals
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
            raise OSError(self._proc.errorString())  # the client reports it as "cannot write to the agent"

    def terminate(self):
        """Stop the agent; this transport is then retired. From inside one of the QProcess's own signals
        the blocking wait is left to the next event-loop pass instead of re-entering the process. A second call
        does nothing: the QProcess is released once."""
        if self._terminated:
            return
        self._terminated = True
        _retired.add(self)
        proc = self._proc
        if proc.state() != QtCore.QProcess.ProcessState.NotRunning:
            proc.closeWriteChannel()
            proc.terminate()
            if not self._delivering:
                self._wait()
        QtCore.QTimer.singleShot(0, self._release)

    def _wait(self):
        proc = self._proc
        if proc.state() != QtCore.QProcess.ProcessState.NotRunning and not proc.waitForFinished(TERMINATE_WAIT_MS):
            proc.kill()
            proc.waitForFinished(TERMINATE_WAIT_MS)

    def _release(self):
        """Back in the event loop: finish stopping the agent, then let the QProcess go."""
        self._wait()
        self._proc.deleteLater()
        _retired.discard(self)

    def _deliver(self, callback, arg):
        self._delivering += 1
        try:
            callback(arg)
        finally:
            self._delivering -= 1

    def _read_stdout(self):
        data = self._proc.readAllStandardOutput().data()
        if data:
            self._deliver(self._on_stdout, data)

    def _read_stderr(self):
        data = self._proc.readAllStandardError().data()
        if data:
            self._deliver(self._on_stderr, data)

    def _finished(self, code, status):
        self._read_stderr()
        self._read_stdout()
        if status == QtCore.QProcess.ExitStatus.CrashExit:
            self._deliver(self._on_exit, "the agent crashed")
        else:
            self._deliver(self._on_exit, "agent exited with code %d" % code)

    def _error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:  # no finished signal follows
            self._deliver(self._on_exit,
                          "could not start the agent %s: %s" % (self._program, self._proc.errorString()))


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
        self.attachment_box = QtWidgets.QWidget()
        self.attachment_layout = QtWidgets.QGridLayout(self.attachment_box)
        layout.addWidget(self.attachment_box)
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
        attach_row = QtWidgets.QHBoxLayout()
        self.screenshot_button = QtWidgets.QPushButton("Screenshot")
        self.screenshot_button.setToolTip("Attach the 3D view as you see it to the next message")
        self.markup_button = QtWidgets.QPushButton("Mark up…")
        self.markup_button.setToolTip("Draw on a capture of the 3D view and attach it to the next message")
        self.attach_button = QtWidgets.QPushButton("Attach file…")
        self.attach_button.setToolTip("Attach a PDF, PNG or JPEG file to the next message")
        for button in (self.screenshot_button, self.markup_button, self.attach_button):
            attach_row.addWidget(button)
        layout.addLayout(attach_row)
        self.setWidget(body)
        self._permission_widgets = []
        self._attachment_widgets = []
        self._redraw_pending = False
        self._markups = 0  # markups attached so far: names them markup-1.png, markup-2.png, ...
        self.controller = ChatController(
            self, QProcessTransport, start_bridge=lambda: gui_bridge.start(),
            agent_command=lambda: resolve_command(read_agent_preference()), session_cwd=session_cwd,
            selection=lambda: Gui.Selection.getSelectionEx(), turns=turns, capture=lambda: capture_current_view())
        self.send_button.clicked.connect(self._send)
        self.screenshot_button.clicked.connect(self.controller.attach_screenshot)
        self.markup_button.clicked.connect(self._mark_up)
        self.attach_button.clicked.connect(self._attach_files)
        self.stop_button.clicked.connect(self.controller.stop)
        self.new_button.clicked.connect(self.controller.start)
        self.undo_button.clicked.connect(self.controller.undo_turn)
        self.state_changed()

    def _send(self):
        if self.controller.send(self.input.toPlainText()):
            self.input.clear()

    def _attach_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Attach files", "", ATTACH_FILTER)
        for path in paths:
            self.controller.add_file(path)

    def _mark_up(self):
        """Open the markup editor on a fresh capture; a failed capture is shown and opens nothing."""
        png = self.controller.capture_view()
        if png is not None:
            MarkupEditor(png, self._attach_markup, self).open()  # window-modal; the dock is its parent

    def _attach_markup(self, png):
        self._markups += 1
        self.controller.add_image("markup-%d.png" % self._markups, png)

    # View interface (ChatController)

    def transcript_changed(self):
        if not self._redraw_pending:
            self._redraw_pending = True
            QtCore.QTimer.singleShot(REDRAW_DELAY_MS, self._redraw)

    def _redraw(self):
        self._redraw_pending = False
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
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # what the user approves is what they read
            label.setWordWrap(True)
            self.permission_layout.addWidget(label)
            self._permission_widgets.append(label)
            for option in entry["options"]:
                # "&&": a lone "&" would be hidden as a keyboard mnemonic
                button = QtWidgets.QPushButton(str(option.get("name") or option["optionId"]).replace("&", "&&"))
                button.clicked.connect(
                    lambda *_, r=request_id, o=option["optionId"]: self.controller.choose_permission(r, o))
                self.permission_layout.addWidget(button)
                self._permission_widgets.append(button)

    def attachments_changed(self):
        for widget in self._attachment_widgets:
            self.attachment_layout.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self._attachment_widgets = []
        for index, attachment in enumerate(self.controller.attachments):
            label = QtWidgets.QLabel(attachment["name"])
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # a file name is not markup
            button = QtWidgets.QPushButton("Remove")
            button.clicked.connect(lambda *_, i=index: self.controller.remove_attachment(i))
            self.attachment_layout.addWidget(label, index, 0)
            self.attachment_layout.addWidget(button, index, 1)
            self._attachment_widgets += [label, button]

    def state_changed(self):
        controller = self.controller
        self.send_button.setEnabled(controller.can_send)
        self.stop_button.setEnabled(controller.can_stop)
        self.undo_button.setEnabled(controller.can_undo)
        self.screenshot_button.setEnabled(controller.can_attach)
        self.markup_button.setEnabled(controller.can_attach)
        self.attach_button.setEnabled(controller.can_attach)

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
