# SPDX-License-Identifier: LGPL-3.0-only
"""The chat dock (S1, S5): a thin PySide view over ChatController, with the agent run by a QProcess.

Top bar (provider, model, effort, New chat), then the transcript (its "↶ undo" link undoes the last turn),
then the composer. Everything runs on the Qt main thread: QProcess delivers the agent's output through signals
there, and MaxFCAgent's own agent, which has no process, is polled by a timer. Closing the dock or quitting FreeCAD
terminates the agent process, or stops the timer.
"""

import base64
import os

import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from .. import gui_bridge, path_policy, turns
from ..commands import NOTE_COMMAND
from ..i18n import translate
from . import agents, api_dialog, api_providers, config_dialog, consent, custom_agents, custom_dialog, install_dialog
from . import providers, sandbox
from .composer import Composer, FileDropFilter
from .controller import ChatController, new_session_folder, read_agent_preference, resolve_command, session_cwd
from .markup_editor import MarkupEditor
from .topbar import TopBar, agent_label, context_line, session_state
from .transcript import Transcript

TERMINATE_WAIT_MS = 3000
START_WAIT_MS = 10000
# Streamed chunks arrive many per second and each redraw diffs the whole transcript on the main thread, which
# also runs the agent's tool calls: redraw at most once per this interval.
REDRAW_DELAY_MS = 50
API_POLL_MS = 40  # between two polls of MaxFCAgent's own agent while it works: its text looks live
API_IDLE_MS = 250  # while it waits for the user

_state = {"dock": None, "quit_hooked": False}
# Terminated transports, kept referenced until control returns to the event loop: the controller drops
# a transport from inside its QProcess's own signals (exit, version mismatch), and a QProcess freed
# during its own emission crashes FreeCAD. The same goes for the timer of a PollTransport.
_retired = set()
# Native file dialogs may match patterns case-sensitively; a drawing saved as PLANO.PDF must show.
ATTACH_FILTER = translate("MaxFCAgent", "PDF and images (*.pdf *.png *.jpg *.jpeg *.PDF *.PNG *.JPG *.JPEG)")


def capture_current_view():
    """PNG bytes of the active tab (3D view or TechDraw page) as the user sees it (tools.gui is imported only once
    the chat runs)."""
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

    def start(self, program, args, cwd, env):
        self._program = program
        self._proc.setProgram(program)
        self._proc.setArguments(list(args))
        self._proc.setWorkingDirectory(cwd)
        environment = QtCore.QProcessEnvironment()  # empty: the agent gets only ``env``, nothing inherited
        for name, value in env.items():
            environment.insert(name, value)
        self._proc.setProcessEnvironment(environment)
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
            self._deliver(self._on_exit, translate("MaxFCAgent", "the agent crashed"))
        else:
            self._deliver(self._on_exit, translate("MaxFCAgent", "agent exited with code %d") % code)

    def _error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:  # no finished signal follows
            self._deliver(self._on_exit,
                          translate("MaxFCAgent", "could not start the agent %s: %s")
                          % (self._program, self._proc.errorString()))


class PollTransport:
    """The controller's transport for MaxFCAgent's own agent: a timer polls it while its session is open.

    Its tools run in the poll, on the main thread, and a tool may spin a nested event loop, in which this timer and
    the bridge's go on. ``gui_bridge``'s busy mark keeps them apart: neither starts a call inside one of the other."""

    def __init__(self, agent):
        self._agent, self._polling, self._terminated = agent, False, False
        self._timer = QtCore.QTimer()
        self._timer.setInterval(API_POLL_MS)
        self._timer.timeout.connect(self._poll)

    def start(self):
        self._timer.start()

    def terminate(self):
        self._terminated = True
        self._timer.stop()
        self._agent.close()
        _retired.add(self)
        if not self._polling:  # else _poll does, once it is out of any nested event loop
            self._release()

    def _release(self):
        QtCore.QTimer.singleShot(0, lambda: _retired.discard(self))

    def _poll(self):
        bridge = gui_bridge._state
        if bridge["busy"]:
            return
        bridge["busy"] = self._polling = True
        try:
            self._agent.poll()
        finally:
            bridge["busy"] = self._polling = False
            self._timer.setInterval(API_POLL_MS if self._agent.busy else API_IDLE_MS)
            if self._terminated:
                self._release()
            if bridge["stop_requested"]:  # asked for meanwhile, and put off as during a request of the bridge
                gui_bridge.stop()


def document_name():
    """The active document's file name if it was saved, else its label; "" with no document."""
    import FreeCAD as App

    doc = App.ActiveDocument
    if doc is None:
        return ""
    path = getattr(doc, "FileName", "")
    return os.path.basename(path) if path else doc.Label


def composer_attachment(attachment):
    """A pending controller attachment as the composer shows it: {name, mimeType, png (images), size}."""
    block = attachment["block"]
    if block["type"] == "image":
        png = base64.b64decode(block["data"])
        return {"name": attachment["name"], "mimeType": attachment["mimeType"], "png": png, "size": len(png)}
    encoded = block["resource"]["blob"]
    size = len(encoded) * 3 // 4 - encoded[-2:].count("=")  # the file's size, without decoding it
    return {"name": attachment["name"], "mimeType": attachment["mimeType"], "png": None, "size": size}


class SelectionObserver:
    """A FreeCAD selection observer that calls ``changed()`` on every selection change."""

    def __init__(self, changed):
        self._changed = changed

    def addSelection(self, *args):
        self._changed()

    def removeSelection(self, *args):
        self._changed()

    def setSelection(self, *args):
        self._changed()

    def clearSelection(self, *args):
        self._changed()


class ChatDock(QtWidgets.QDockWidget):
    """The chat panel: TopBar, Transcript (it takes the stretch) and Composer. Their callbacks call the
    controller; the controller tells the dock what to redraw. ``make_api_agent`` is the controller's."""

    def __init__(self, parent=None, make_api_agent=None):
        super().__init__(translate("MaxFCAgent", "MaxFCAgent chat"), parent)
        self.setObjectName("MaxFCAgentChat")
        body = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.topbar = TopBar(self._pick_provider, self._pick_config, lambda: self._connect(new_chat=True),
                             on_settings=self._open_settings, on_add_folder=self._add_folder,
                             listed_folders=self._listed_folders, on_remove_folder=self._remove_folder,
                             on_connect=self._connect, on_disconnect=self._disconnect)
        self.config_dialog = None
        self.install_dialog = None
        self.api_dialog = None
        self.custom_dialog = None
        self.transcript = Transcript(lambda: self.controller.undo_turn(),
                                     lambda request_id, option_id: self.controller.choose_permission(
                                         request_id, option_id))
        self.composer = Composer(
            on_send=self._send, on_stop=lambda: self.controller.stop(),
            on_screenshot=lambda: self.controller.attach_screenshot(), on_markup=self._mark_up,
            on_attach=self._attach_files, on_add_note=lambda: Gui.runCommand(NOTE_COMMAND),
            on_paste_image=lambda name, png: self.controller.add_image(name, png), on_files=self._add_files,
            on_open_attachment=self._open_attachment,
            on_remove_attachment=lambda index: self.controller.remove_attachment(index))
        layout.addWidget(self.topbar)
        layout.addWidget(self.transcript, 1)
        layout.addWidget(self.composer)
        self.setWidget(body)
        # Files dropped anywhere on the dock attach; the composer shows the drop overlay.
        self.drop_filter = FileDropFilter(self._add_files, self.composer.set_drop_active,
                                          lambda: self.controller.can_attach, self)
        self.drop_filter.install(self)
        self._selection_observer = None
        self._redraw_pending = False
        self._picked = None  # the provider picked in the top bar, to connect to
        self._send_when_ready = False  # the user sent a message before connecting: it is still in the composer
        self._markups = 0  # markups attached so far: names them markup-1.png, markup-2.png, ...
        self._shown_folder = None  # the new session folder the context line shows, until a refused start removes it
        self.controller = ChatController(
            self, QProcessTransport, start_bridge=lambda: gui_bridge.start(),
            agent_command=lambda: resolve_command(read_agent_preference()), session_cwd=self._session_cwd,
            selection=lambda: Gui.Selection.getSelectionEx(), turns=turns, capture=lambda: capture_current_view(),
            providers=providers, new_session_folder=self._new_session_folder, sandbox=sandbox.for_chat,
            make_api_agent=make_api_agent, make_api_transport=PollTransport,
            may_start=lambda provider: not consent.needed(provider))
        self.state_changed()
        self.config_changed()

    def _session_cwd(self):
        """The saved active document's folder, or None; the top bar's context line shows it with the document."""
        cwd = session_cwd()
        if cwd:
            self._shown_folder = None  # an earlier session folder is no longer what the line shows
            self.topbar.set_context(context_line(document_name(), cwd))
        return cwd

    def _new_session_folder(self):
        """A new session folder, made when no saved document gives one; the context line shows it."""
        folder = self._shown_folder = new_session_folder()
        self.topbar.set_context(context_line(document_name(), folder))
        return folder

    def _send(self, text):
        """Send ``text``. Without a connection to the agent picked, connect first: the text stays in the composer until
        the session is up."""
        if self._waiting():
            if text.strip():
                self._connect(then_send=True)
            return False
        sent = self.controller.send(text)
        self._show_selection()
        return sent

    # The connection: nothing starts until the user asks for it

    def _pick_provider(self, provider_id):
        """The provider to connect to; the chat that runs goes on until then."""
        self._picked = provider_id
        self._send_when_ready = False  # it was for the one shown before
        self.state_changed()
        self.config_changed()

    def _pick(self):
        """The id of the provider the top bar shows: the one picked, the one in use, or the last one used. None when
        the user has still to pick one."""
        controller = self.controller
        ids = [provider["id"] for provider in controller.providers]
        if self._picked in ids:
            return self._picked
        if controller.running and controller.provider in ids:
            return controller.provider
        return providers.choose_provider(controller.providers, providers.saved())

    def _waiting(self):
        """Whether the provider shown is still to be connected."""
        return not self.controller.running or self._pick() != self.controller.provider

    def _connect(self, then_send=False, new_chat=False):
        """Connect, New chat, or a message without a connection: ask what has to be asked, then start a chat with the
        provider shown. New chat asks only for a service not accepted yet: the one in use may have been edited."""
        controller = self.controller
        self._send_when_ready = False
        picked = self._pick()
        controller.look()  # its program or its server may have changed; with no provider this says why
        if picked is None:
            if controller.providers:
                self.topbar.offer_providers()
            return
        if picked != self._pick():  # gone: another one is shown now, or none, and the user has not chosen it
            return
        provider = next(item for item in controller.providers if item["id"] == picked)
        texts = [consent.question(provider)] if consent.needed(provider) else []
        if controller.running and (texts or not new_chat):
            texts.append(translate("MaxFCAgent", "The current chat ends."))
        if texts:
            texts.append(translate("MaxFCAgent", "Connect to %s?") % provider["name"])
            buttons = QtWidgets.QMessageBox.StandardButton
            if QtWidgets.QMessageBox.question(self, "MaxFCAgent", "\n\n".join(texts), buttons.Yes | buttons.No,
                                              buttons.No) != buttons.Yes:
                return
        consent.give(provider)
        if picked != providers.choose_provider(controller.providers, providers.saved()):
            providers.save(picked)
        self._picked = None
        controller.provider = picked
        controller.start()
        self._send_when_ready = then_send and controller.running  # else the transcript says why
        self._send_waiting()

    def _disconnect(self):
        self._send_when_ready = False
        self.controller.close()

    def _send_waiting(self):
        """The session is up: send the message the user wrote before connecting."""
        if self._send_when_ready and self.controller.can_send:
            self._send_when_ready = False
            self.composer.send()

    def _add_folder(self):
        """The top bar's Add folder…: the user picks a folder for this chat only."""
        session = self.controller.session
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, translate("MaxFCAgent", "Choose a folder for this chat"))
        if folder and self.controller.session == session:  # not for a chat that started while the dialog was open
            self.controller.grant_folder(folder)

    @staticmethod
    def _listed_folders():
        """The folders of the settings, as (path, read_only)."""
        return [(folder, False) for folder in path_policy.preference_folders()] + [
            (folder, True) for folder in path_policy.read_only_folders()]

    def _remove_folder(self, folder):
        """The ✕ of a folder in the top bar's list: one given to this chat goes at once, one of the settings after
        asking."""
        if folder in [path for path, _ in self._listed_folders()]:
            text = translate("MaxFCAgent", "Take %s off the folders of the settings, for every chat?") % folder
            if folder in path_policy.read_only_folders():
                text += "\n\n" + translate("MaxFCAgent", "It is read only: without that mark, MaxFCAgent's tools may "
                                                         "write in it if a folder they may use holds it.")
            buttons = QtWidgets.QMessageBox.StandardButton
            if QtWidgets.QMessageBox.question(self, "MaxFCAgent", text, buttons.Yes | buttons.No,
                                              buttons.No) != buttons.Yes:
                return
            path_policy.remove_preference_folder(folder)
        self.controller.folder_removed(folder)

    def _agent_rows(self):
        programs = [provider for provider in self.controller.providers if "argv" in provider]  # not the APIs
        return config_dialog.agent_rows(programs, agents.installed(providers.install_root()),
                                        customs=custom_agents.entries(), hidden=providers.hidden())

    def _api_rows(self):
        return config_dialog.api_rows(api_providers.entries())

    def _open_settings(self):
        """The top bar's ⚙ or "Add…": the settings dialog, on its Agents tab."""
        dialog = self.config_dialog = config_dialog.ConfigDialog(
            self._agent_rows(), self._install_agent, self._update_agent, self._uninstall_agent, self._api_rows(),
            lambda: self._open_api_dialog(None), self._edit_api, self._remove_api,
            lambda: self._open_custom_dialog(None), self._edit_custom, self._remove_custom,
            self._hide_agent, self._restore_agent, self)
        dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda *_: self._config_dialog_closed(dialog))
        dialog.open()  # window-modal; the dock is its parent

    def _config_dialog_closed(self, dialog):
        if self.config_dialog is dialog:
            self.config_dialog = None
        self.state_changed()  # its folders may be others

    def _install_agent(self, provider_id):
        """An Install… button of the settings was clicked: the Install dialog says what it would install; nothing
        starts yet."""
        self._open_install_dialog(provider_id, self._agent_installed)

    def _update_agent(self, provider_id):
        """An Update… button of the settings was clicked: the Install dialog, which offers only a newer version."""
        manifest = agents.installed(providers.install_root()).get(agents.curated(provider_id)["id"])
        self._open_install_dialog(provider_id, self._agent_updated, manifest["version"] if manifest else None)

    def _settings_parent(self):
        """The parent of a dialog opened from the settings."""
        return self if self.config_dialog is None else self.config_dialog

    def _open_install_dialog(self, provider_id, on_installed, installed_version=None):
        dialog = self.install_dialog = install_dialog.InstallDialog(
            provider_id, providers.install_root(), on_installed, self._settings_parent(), installed_version)
        dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)  # each click makes a new one; a closed one goes
        dialog.finished.connect(lambda *_: self._install_dialog_closed(dialog))
        dialog.open()  # window-modal

    def _install_dialog_closed(self, dialog):
        if self.install_dialog is dialog:
            self.install_dialog = None

    def _agent_installed(self, provider_id):
        """Show the agent just installed, ready to connect. A chat that already uses it starts again with it."""
        if self.controller.running and provider_id == self.controller.provider:
            self.controller.start()
            return
        self._picked = provider_id
        self._refresh_providers()

    def _refresh_providers(self):
        """Offer what is found now, without touching the running chat."""
        try:
            self.controller.providers = providers.available()
        except providers.ChatError:  # none is
            self.controller.providers = []
        self.state_changed()

    def _agent_updated(self, provider_id):
        """Use the new version, in a new chat only when this agent is the one in use, then remove the older ones."""
        if self.controller.running and provider_id == self.controller.provider:
            self.controller.start()
        else:
            self._refresh_providers()
        root, agent_id = providers.install_root(), agents.curated(provider_id)["id"]
        agents.remove_older(root, agent_id, agents.installed(root)[agent_id]["version"])

    def _uninstall_agent(self, provider_id):
        """An Uninstall button of the settings was clicked: ask, then remove the agent. The one in use is stopped
        first."""
        entry = agents.curated(provider_id)

        def uninstall():
            try:
                agents.uninstall(providers.install_root(), entry["id"])
            except agents.AgentError as exc:
                return str(exc)

        self._remove_provider(provider_id, translate(
            "MaxFCAgent", "Uninstall %s? MaxFCAgent removes the files it installed. The agent's sign-in is kept.")
            % entry["name"], uninstall)

    def _remove_provider(self, provider_id, text, remove):
        """Ask ``text``, then ``remove()``, which returns what went wrong or None. The chat of the provider in use is
        stopped first. Whether the user said yes."""
        if self.controller.running and provider_id == self.controller.provider:
            text += "\n\n" + translate("MaxFCAgent", "It is the agent in use: the current chat ends.")
        buttons = QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(self._settings_parent(), "MaxFCAgent", text, buttons.Yes | buttons.No,
                                          buttons.No) != buttons.Yes:
            return False
        if self.controller.running and provider_id == self.controller.provider:
            self._disconnect()
        problem = remove()
        self.controller.look()
        self.config_changed()  # the one shown may be another
        if problem is not None:
            QtWidgets.QMessageBox.warning(self._settings_parent(), "MaxFCAgent", problem)
        return True

    # The agents with a command of the user's

    def _edit_custom(self, provider_id):
        for entry in custom_agents.entries():
            if entry["id"] == provider_id:
                self._open_custom_dialog(entry)

    def _open_custom_dialog(self, entry):
        """Add an agent, or edit ``entry``."""
        in_use = entry is not None and self.controller.running and entry["id"] == self.controller.provider
        dialog = self.custom_dialog = custom_dialog.CustomDialog(
            entry, self._provider_saved, self._settings_parent(), in_use)
        dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda *_: self._custom_dialog_closed(dialog))
        dialog.open()  # window-modal

    def _custom_dialog_closed(self, dialog):
        if self.custom_dialog is dialog:
            self.custom_dialog = None

    def _remove_custom(self, provider_id):
        name = next((entry["name"] for entry in custom_agents.entries() if entry["id"] == provider_id), "")
        self._remove_provider(provider_id, translate(
            "MaxFCAgent", "Remove %s? MaxFCAgent forgets its command; the program stays installed.") % name,
            lambda: custom_agents.remove(provider_id))

    def _hide_agent(self, provider_id):
        """A Remove button of an agent MaxFCAgent did not install was clicked: ask, then take it out of the chat."""
        self._remove_provider(provider_id, translate(
            "MaxFCAgent", "Remove %s from the chat? The program stays installed, and you can add it back in the "
                          "settings.") % agents.curated(provider_id)["name"],
            lambda: providers.set_hidden(provider_id, True))

    def _restore_agent(self, provider_id):
        """Offer it again, and show it unless a chat runs."""
        providers.set_hidden(provider_id, False)
        self._provider_saved({"id": provider_id}, True)

    def _provider_saved(self, entry, new):
        """Offer what was added or edited, and show a new one unless a chat runs, which goes on."""
        if new and not self.controller.running:
            self._picked = entry["id"]
        self._refresh_providers()

    # The providers reached through an API key (the API tab of the settings)

    def _edit_api(self, provider_id):
        for entry in api_providers.entries():
            if entry["id"] == provider_id:
                self._open_api_dialog(entry)

    def _open_api_dialog(self, entry):
        """Add a provider, or edit ``entry``."""
        in_use = entry is not None and self.controller.running and entry["id"] == self.controller.provider
        dialog = self.api_dialog = api_dialog.ApiDialog(
            entry, self._api_saved, self._delete_key, self._settings_parent(), in_use)
        dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda *_: self._api_dialog_closed(dialog))
        dialog.open()  # window-modal

    def _api_dialog_closed(self, dialog):
        if self.api_dialog is dialog:
            self.api_dialog = None

    def _api_saved(self, entry, new):
        """Keep the provider, whose key is saved, and offer it."""
        if not api_providers.put(entry, new):  # removed while its key was being saved
            self._delete_key(entry["id"])
            return
        api_providers.KEYS.edited(entry["id"])  # the chat may ask the keyring again
        self._provider_saved(entry, new)

    def _remove_api(self, provider_id):
        """A Remove button of the API tab was clicked: ask, then remove the provider, and its key also when the chat
        has gone on by the time the keyring answers."""
        name = next((entry["name"] for entry in api_providers.entries() if entry["id"] == provider_id), "")
        if self._remove_provider(provider_id, translate(
                "MaxFCAgent", "Remove %s? Its API key is removed from the system keyring too.") % name,
                lambda: api_providers.remove(provider_id)):
            self._delete_key(provider_id)

    def _delete_key(self, provider_id, before=""):
        """Delete the key of a provider that is gone. Quitting FreeCAD does not wait for the keyring: the id is
        remembered until it answers, for ``retry_removals``. A failure is told, after the text ``before``, and that is
        the end of it."""
        api_providers.set_removal(provider_id, True)
        keys = api_providers.KEYS
        job = install_dialog.Job(lambda progress, cancelled: keys.delete(provider_id))
        job.start()
        self._poll_delete(job, provider_id, before)

    def _poll_delete(self, job, provider_id, before):
        for event in job.poll():
            if event[0] == "failed":
                QtWidgets.QMessageBox.warning(self._settings_parent(), "MaxFCAgent", before + event[1])
            api_providers.set_removal(provider_id, False)
        if job.running:
            QtCore.QTimer.singleShot(install_dialog.POLL_MS, lambda: self._poll_delete(job, provider_id, before))

    def retry_removals(self):
        """Delete the keys whose removal the end of an earlier FreeCAD cut short."""
        for provider_id in api_providers.pending_removals():
            self._delete_key(provider_id, translate(
                "MaxFCAgent", "MaxFCAgent tried again to remove the API key of a provider you removed.") + "\n")

    def _pick_config(self, config_id, value):
        if not self.controller.set_config(config_id, value):
            self.config_changed()  # show the agent's value again

    def _attach_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, translate("MaxFCAgent", "Attach files"), "",
                                                          ATTACH_FILTER)
        self._add_files(paths)

    def _add_files(self, paths):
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

    def _open_attachment(self, index):
        """A thumbnail was clicked: mark up that image; Attach puts the marked image in its place."""
        attachments = self.controller.attachments
        if not 0 <= index < len(attachments) or attachments[index]["block"]["type"] != "image":
            return
        name = attachments[index]["name"]
        png = base64.b64decode(attachments[index]["block"]["data"])
        MarkupEditor(png, lambda marked: self.controller.replace_image(index, name, marked), self).open()

    def _show_selection(self):
        self.composer.set_selection(self.controller.selection_summary())

    def _show_agent(self):
        controller = self.controller
        self.transcript.set_agent_label(
            agent_label(controller.providers, controller.provider, controller.config_option("model")))

    def observe_selection(self):
        """Keep the composer's selection chip current while the dock is open."""
        if self._selection_observer is None:
            self._selection_observer = SelectionObserver(self._show_selection)
            Gui.Selection.addObserver(self._selection_observer)
        self._show_selection()

    def _forget_selection(self):
        if self._selection_observer is not None:
            Gui.Selection.removeObserver(self._selection_observer)
            self._selection_observer = None

    # View interface (ChatController)

    def transcript_changed(self):
        if not self._redraw_pending:
            self._redraw_pending = True
            QtCore.QTimer.singleShot(REDRAW_DELAY_MS, self._redraw)

    def _redraw(self):
        self._redraw_pending = False
        self.transcript.set_entries(self.controller.transcript, self.controller.can_undo)

    def permissions_changed(self):
        self.transcript.set_permissions(self.controller.permissions)

    def attachments_changed(self):
        self.composer.set_attachments([composer_attachment(a) for a in self.controller.attachments])

    def config_changed(self):
        controller = self.controller
        options = [None, None] if self._waiting() else [controller.config_option(category)
                                                        for category in ("model", "thought_level")]
        self.topbar.set_options(*options)
        self._show_agent()

    def state_changed(self):
        controller = self.controller
        if self._shown_folder and not os.path.isdir(self._shown_folder):  # a refused start removed it
            self._shown_folder = None
            self.topbar.set_context(context_line(document_name(), None))
        self.composer.set_busy(controller.can_stop)
        waiting = self._waiting()
        self.composer.set_can_send(controller.can_send or (waiting and not controller.can_stop))
        self.composer.set_can_attach(controller.can_attach)
        self.transcript.set_busy_since(controller.busy_since)
        self.topbar.set_providers(controller.providers, self._pick())
        self.topbar.set_connection(controller.running, waiting, bool(controller.providers))
        self.topbar.set_grants(controller.can_attach, controller.granted_folders)
        # of the agent shown, which may not be the one in use
        self.topbar.set_state(session_state(not waiting, controller.can_attach, controller.can_stop))
        if self.config_dialog is not None:  # an agent installed or removed from it shows so
            self.config_dialog.set_agents(self._agent_rows())
            self.config_dialog.set_apis(self._api_rows())
        self._show_agent()
        self.transcript_changed()  # the transcript's "↶ undo" follows can_undo
        if self._send_when_ready and not controller.running:
            self._send_when_ready = False
        elif self._send_when_ready and controller.can_send:
            QtCore.QTimer.singleShot(0, self._send_waiting)  # after what the controller is doing

    # Qt events

    def keyPressEvent(self, event):
        """Esc anywhere in the dock stops the running turn."""
        if event.key() == QtCore.Qt.Key.Key_Escape and self.controller.can_stop:
            self.controller.stop()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self._forget_selection()
        self.controller.close()
        super().closeEvent(event)


def _chat_dock():
    """The chat dock, made hidden the first time."""
    dock = _state["dock"]
    if dock is None:
        dock = ChatDock(Gui.getMainWindow(), api_providers.make_agent)
        dock.hide()  # else Qt shows it when it is added
        Gui.getMainWindow().addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
        _state["dock"] = dock
        dock.retry_removals()
    if not _state["quit_hooked"]:
        QtCore.QCoreApplication.instance().aboutToQuit.connect(_quit)
        _state["quit_hooked"] = True
    return dock


def open_settings():
    """Open the chat's settings dialog, without showing the dock if it is not. It starts no agent and no bridge."""
    dock = _chat_dock()
    if not dock.controller.running:
        dock._refresh_providers()
    dock._open_settings()


def open_chat():
    """Show the chat dock. It starts no agent and no bridge: the user connects."""
    dock = _chat_dock()
    dock.show()
    dock.raise_()
    dock.observe_selection()
    if not dock.controller.running:
        dock.topbar.set_context(context_line(document_name(), session_cwd()))  # where a chat would work
        dock.controller.look()
    return dock


def _quit():
    dock = _state["dock"]
    if dock is not None:
        dock.controller.close()
