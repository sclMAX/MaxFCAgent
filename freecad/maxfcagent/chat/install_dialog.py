# SPDX-License-Identifier: LGPL-3.0-only
"""The Install dialog for a curated agent (S5): what will be installed, from where, its size, the sha256 that is
checked and where it goes; Install and Cancel; a progress bar; errors in plain words.

Opening the dialog reads the ACP registry and builds the plan; nothing is downloaded until Install is clicked. An
npx-only agent without Node.js gets an explanation (the minimum version, nodejs.org, a hint for this OS) and no
Install button. For an agent MaxFCAgent installed the same dialog updates it: it offers the registry's version only
when it is newer than the installed one, else it says the agent is up to date. The network work runs in a ``Job``: a
worker thread with no Qt objects that reports through a queue, which the dialog polls with ``QTimer.singleShot``.
Cancel sets the job's flag; the install checks it between chunks and leaves nothing behind. Every color comes from
theme.tokens(theme.palette_roles(self.palette())), rebuilt on QEvent.PaletteChange and QEvent.StyleChange.
"""

import html
import queue
import sys
import threading

from PySide import QtCore, QtWidgets

from ..i18n import translate
from . import agents, theme
from .api_client import ApiError
from .keyring_store import KeyStoreError

POLL_MS = 50
SIGN_IN_NOTE = translate("MaxFCAgent", "The agent may ask you to sign in on first use.")
NODE_URL = "https://nodejs.org/"
NODE_HINTS = {
    "linux": translate("MaxFCAgent",
                       "On Linux, install the nodejs and npm packages of your distribution or use nodejs.org."),
    "darwin": translate("MaxFCAgent", "On macOS, use the installer from nodejs.org or run \"brew install node\"."),
    "win32": translate("MaxFCAgent", "On Windows, use the Windows installer (.msi) from nodejs.org."),
}
READING = translate("MaxFCAgent", "Reading the ACP registry…")


# Qt-free decisions


def size_text(size):
    """"208.9 MB", "2.0 KB" (1000-based), "512 bytes", or "unknown" for None."""
    if size is None:
        return translate("MaxFCAgent", "unknown")
    if size < 1000:
        return translate("MaxFCAgent", "%d bytes") % size
    if size < 1000 * 1000:
        return "%.1f KB" % (size / 1000)
    return "%.1f MB" % (size / (1000 * 1000))


def rows(plan, root, installed_version=None):
    """[(label, value)] describing what Install does for a plan that has a kind; an update also shows
    ``installed_version``."""
    shown = [(translate("MaxFCAgent", "Agent"), "%s %s" % (plan["title"], plan["version"]))]
    if installed_version is not None:
        shown.append((translate("MaxFCAgent", "Installed version"), installed_version))
    if plan["kind"] == "binary":
        shown += [(translate("MaxFCAgent", "From"), plan["url"]),
                  (translate("MaxFCAgent", "Size"), size_text(plan["size"])),
                  ("SHA-256", translate("MaxFCAgent", "%s (checked before anything is unpacked)") % plan["sha256"]),
                  (translate("MaxFCAgent", "Installs to"), agents.install_dir(root, plan))]
    elif plan["kind"] == "npx":
        shown.append((translate("MaxFCAgent", "From"),
                      translate("MaxFCAgent", "npm package %s, run with npx (it downloads the package on first "
                                              "start)") % plan["package"]))
        if plan.get("size") is not None:  # unknown, or a plan made without probe
            shown.append((translate("MaxFCAgent", "Size"),
                          translate("MaxFCAgent", "%s (the npm package only; its dependencies are not included)")
                          % size_text(plan["size"])))
        shown.append(("Node.js", plan["node"] or translate("MaxFCAgent", "not found")))
    return shown


def node_help(plan, system=None):
    """Why an npx agent cannot run yet and how to get Node.js."""
    system = sys.platform if system is None else system
    needs = translate("MaxFCAgent", "Node.js %s or newer") % plan["node_min"] if plan.get("node_min") else "Node.js"
    hint = NODE_HINTS["linux" if system.startswith("linux") else system] if (
        system.startswith("linux") or system in NODE_HINTS) else ""
    text = translate("MaxFCAgent", "%s runs with npx, which comes with %s. %s Install Node.js from %s, then restart "
                                   "FreeCAD.") % (plan["name"], needs, plan["problem"], NODE_URL)
    return (text + " " + hint) if hint else text


def stylesheet(t):
    """The dialog's QSS from theme tokens ``t``, set on its inner body."""
    return """
QWidget#installBody {{ background: {window}; }}
QLabel {{ color: {window_text}; background: transparent; }}
QLabel#details {{ color: {text}; background: {base}; border: 1px solid {border}; border-radius: 6px; padding: 8px; }}
QLabel#note {{ color: {muted}; }}
QLabel#error {{ color: {error}; }}
QProgressBar {{ background: {base}; color: {text}; border: 1px solid {border}; border-radius: 4px;
    text-align: center; }}
QProgressBar::chunk {{ background: {accent}; }}
QPushButton {{ background: {button}; color: {button_text}; border: 1px solid {border}; border-radius: 13px;
    padding: 3px 14px; min-height: 20px; }}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton#install {{ background: {accent}; color: {accent_text}; }}
QPushButton:disabled {{ color: {muted}; background: {window}; }}
""".format(**t)


# Work done off the GUI thread


def build_plan(provider_id):
    """The probed install plan for curated provider ``provider_id`` (reads the registry; downloads nothing)."""
    entry = agents.curated(provider_id)
    return agents.probe(agents.plan(agents.fetch_registry(), entry["id"], agents.platform_key()))


def run_install(plan, root, progress, cancelled):
    return agents.install(plan, root, progress=progress, cancelled=cancelled)


def _finish_after_cancel(job, provider_id, on_installed):
    """Poll a cancelled install job to its end, without its dialog; one that finished anyway (the cancel came
    after its last check) is reported, so the agent installed is used."""
    if any(event[0] == "done" for event in job.poll()):
        on_installed(provider_id)
    if job.running:
        QtCore.QTimer.singleShot(POLL_MS, lambda: _finish_after_cancel(job, provider_id, on_installed))


class Job:
    """Runs ``work(progress, cancelled)`` in a worker thread. ``poll()`` returns what happened since the last
    poll: ("progress", done, total), then one of ("done", result), ("failed", message), ("cancelled",)."""

    def __init__(self, work):
        self._work = work
        self._events = queue.Queue()
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, name="MaxFCAgent install", daemon=True)
        self.running = False

    def start(self):
        self.running = True
        self._thread.start()

    def cancel(self):
        self._cancel.set()

    def _run(self):
        try:
            result = self._work(lambda done, total: self._events.put(("progress", done, total)), self._cancel.is_set)
        except agents.InstallCancelled:
            self._events.put(("cancelled",))
        except (agents.AgentError, ApiError, KeyStoreError) as exc:  # their text is for the user
            self._events.put(("failed", str(exc)))
        except Exception as exc:  # a bug or an unexpected OS error: shown, never lost in the thread
            self._events.put(("failed", "%s: %s" % (type(exc).__name__, exc)))
        else:
            self._events.put(("done", result))

    def poll(self):
        events = []
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                return events
            events.append(event)
            if event[0] != "progress":
                self.running = False


# Qt widget


def fit_height(dialog, event):
    """For the ``event()`` of a dialog with texts that wrap: never lower than they need at its width. Qt does not see to
    it, and they would be cut or overlap."""
    if event.type() in (QtCore.QEvent.Type.LayoutRequest, QtCore.QEvent.Type.Resize) and dialog.layout():
        dialog.setMinimumHeight(dialog.layout().minimumHeightForWidth(dialog.width()))


class InstallDialog(QtWidgets.QDialog):
    """Install curated provider ``provider_id`` under ``root``, or update it from ``installed_version``;
    ``on_installed(provider_id)`` after success."""

    def __init__(self, provider_id, root, on_installed, parent=None, installed_version=None):
        super().__init__(parent)
        self._installed_version = installed_version
        self._provider_id, self._root, self._on_installed = provider_id, root, on_installed
        self._entry = agents.curated(provider_id)
        self._plan = None
        self._job = None
        title, action = ((translate("MaxFCAgent", "Install %s"), translate("MaxFCAgent", "Install"))
                         if installed_version is None else
                         (translate("MaxFCAgent", "Update %s"), translate("MaxFCAgent", "Update")))
        self.setWindowTitle(title % self._entry["name"])
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        self._body.setObjectName("installBody")
        self._body.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self._body)
        layout = QtWidgets.QVBoxLayout(self._body)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        self.status = self._label("status")
        self.details = self._label("details", selectable=True)
        self.help = self._label("help")
        self.help.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.help.setOpenExternalLinks(True)
        self.note = self._label("note")
        self.error = self._label("error", selectable=True)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.hide()
        for widget in (self.status, self.details, self.help, self.note, self.progress, self.error):
            layout.addWidget(widget)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = self._button(translate("MaxFCAgent", "Cancel"), self._cancel)
        self.install_button = self._button(action, self._install)
        self.install_button.setObjectName("install")
        self.install_button.setEnabled(False)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.install_button)
        layout.addLayout(buttons)
        self.rejected.connect(self._stop_job)  # Esc and the window's close button cancel too
        self._apply_theme()
        self.status.setText(READING)
        self.status.show()
        self._run(lambda progress, cancelled: build_plan(provider_id), "plan")

    def _label(self, name, selectable=False):
        label = QtWidgets.QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        if name != "help":
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        if selectable:
            label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        label.hide()
        return label

    def _button(self, text, callback):
        button = QtWidgets.QPushButton(text)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda *_: callback())
        return button

    # Jobs

    def _run(self, work, phase):
        self._job = Job(work)
        self._phase = phase
        self._job.start()
        QtCore.QTimer.singleShot(POLL_MS, self._poll)

    def _poll(self):
        job = self._job
        if job is None:
            return
        for event in job.poll():
            if self._job is not job:
                return
            self._event(event)
        if self._job is job and job.running:
            QtCore.QTimer.singleShot(POLL_MS, self._poll)

    def _event(self, event):
        kind = event[0]
        if kind == "progress":
            done, total = event[1], event[2]
            if total:
                self.progress.setRange(0, 1000)
                self.progress.setValue(min(1000, done * 1000 // total))
            else:
                self.progress.setRange(0, 0)  # busy: the size is unknown
            return
        self._job = None
        if kind == "failed":
            self._show_error(event[1])
        elif kind == "done" and self._phase == "plan":
            self._show_plan(event[1])
        elif kind == "done":
            self.progress.hide()
            self._on_installed(self._provider_id)
            self.accept()

    def _close_only(self):
        self.install_button.setEnabled(False)
        self.install_button.hide()
        self.cancel_button.setText(translate("MaxFCAgent", "Close"))

    def _show_plan(self, plan):
        if self._installed_version is not None and plan["version"] is not None \
                and not agents.is_newer(plan["version"], self._installed_version):
            self.status.setText(translate("MaxFCAgent", "%s %s is up to date.")
                                % (self._entry["name"], self._installed_version))
            self._close_only()
            return
        self._plan = plan
        self.status.hide()
        if plan["kind"] is not None:
            self.details.setText("\n".join("%s: %s" % row for row in rows(plan, self._root, self._installed_version)))
            self.details.show()
        if plan["ready"]:
            self.note.setText(SIGN_IN_NOTE)
            self.note.show()
            self.install_button.setEnabled(True)
            return
        self._close_only()
        if plan["kind"] == "npx":
            text = html.escape(node_help(plan))
            self.help.setText(text.replace(NODE_URL, '<a href="%s">%s</a>' % (NODE_URL, NODE_URL)))
            self.help.show()
        else:
            self._show_error(plan["problem"])

    def _show_error(self, message):
        self.status.hide()
        self.progress.hide()
        self.error.setText(message)
        self.error.show()
        if self._plan is not None and self._plan["ready"]:
            self.install_button.setText(translate("MaxFCAgent", "Try again"))
            self.install_button.setEnabled(True)
        else:
            self.install_button.setEnabled(False)
            self.cancel_button.setText(translate("MaxFCAgent", "Close"))

    def _install(self):
        plan = self._plan
        if plan is None or not plan["ready"] or self._job is not None:
            return
        self.install_button.setEnabled(False)
        self.error.hide()
        self.status.setText(translate("MaxFCAgent", "Downloading and checking %s…") % plan["title"]
                            if plan["kind"] == "binary"
                            else translate("MaxFCAgent", "Saving the npx command for %s…") % plan["title"])
        self.status.show()
        self.progress.setValue(0)
        self.progress.show()
        root = self._root
        self._run(lambda progress, cancelled: run_install(plan, root, progress, cancelled), "install")

    def _stop_job(self):
        job, self._job = self._job, None
        if job is not None:
            job.cancel()
            if self._phase == "install":
                _finish_after_cancel(job, self._provider_id, self._on_installed)

    def _cancel(self):
        self._stop_job()
        self.reject()

    # Qt events

    def event(self, event):
        handled = super().event(event)
        fit_height(self, event)
        return handled

    # Theme

    def _apply_theme(self):
        qss = stylesheet(theme.tokens(theme.palette_roles(self.palette())))
        if qss != self._body.styleSheet():
            self._body.setStyleSheet(qss)

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)
