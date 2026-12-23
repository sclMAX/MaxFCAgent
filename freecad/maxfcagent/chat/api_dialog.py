# SPDX-License-Identifier: LGPL-3.0-only
"""The dialog that adds or edits a provider reached through an API key (S7, S8 of odd/tasks/agent-config.md), opened
from the API tab of the chat's settings.

The key is kept (``api_providers.KEYS``) and the model list read on worker threads, as ``install_dialog.Job``s, so the
dialog stays alive while the keyring asks to be unlocked or a server is slow. Cancel ends them. The key field hides what
is typed, is emptied when the key is saved and never shows a saved one. What a server or the keyring says is shown as
plain text. The decisions are the Qt-free functions, tested on the host; the colors come from theme.tokens, as in the
Install dialog.
"""

import re

from PySide import QtCore, QtWidgets

from ..i18n import translate
from . import agents, api_providers, install_dialog, theme
from .api_client import ApiError, Cancel
from .keyring_store import KEYRING, SESSION, KeyStoreError

OTHER = translate("MaxFCAgent", "Other")
LOOKING = "looking"  # besides KEYRING, SESSION and None (KeyStore.where): the saved key is still looked for
NAME_LENGTH = 60  # characters
WIDTH = 420  # pixels, at least


# Qt-free decisions


def fill(preset, name, url):
    """``(name, address)`` once ``preset`` (None for Other) is picked. A name or an address that no preset gave is
    the user's: the name stays, and the address does under Other."""
    given = [p.name for p in api_providers.PRESETS]
    if preset is None:
        return "" if name in given else name, "" if api_providers.preset_of(url) else url
    return preset.name if not name.strip() or name in given else name, preset.url


def models_of(text):
    """The model names in ``text``: one per line, or separated by commas."""
    return list(dict.fromkeys(name.strip() for name in re.split(r"[,\n]", text) if name.strip()))


def with_model(text, model, checked):
    """``text`` once ``model`` was checked or unchecked in the list."""
    names = [name for name in models_of(text) if name != model]
    return "\n".join([*names, model] if checked else names)


def matches(filter_text, model):
    """Whether ``model`` has every word of the filter."""
    return all(word in model.casefold() for word in filter_text.casefold().split())


def _moved(url, saved_url):
    return saved_url is not None and not api_providers.same_server(url, saved_url)


def key_note(url, saved_url=None, where=None):
    """What the dialog says below the key field. ``saved_url`` is the address of the provider being edited, and
    ``where`` its key is: a result of ``KeyStore.where``, LOOKING, or the text of the keyring's error."""
    try:
        needed, moved = api_providers.needs_key(url), _moved(url, saved_url)
    except (ApiError, KeyStoreError):  # the address is still being typed
        return translate("MaxFCAgent", "The key is kept in the system keyring.")
    if where is not None and moved:
        return translate("MaxFCAgent", "The address is on another server: enter the key again. The saved one is not "
                                       "sent there.")
    if where == KEYRING:
        return translate("MaxFCAgent", "Saved: leave empty to keep it.")
    if where == SESSION:
        return translate("MaxFCAgent", "Saved only until FreeCAD closes: leave empty to keep it.")
    if where == LOOKING:
        return translate("MaxFCAgent", "Looking for the saved key…")
    if where is not None:
        return where + " " + translate("MaxFCAgent", "Leave empty to keep the saved key, if there is one.")
    if needed:
        return translate("MaxFCAgent", "This provider needs a key.")
    return translate("MaxFCAgent", "No key is needed for most servers on this computer.")


def key_missing(url, saved_url, where):
    """Whether the provider cannot be saved without a key typed for it."""
    return api_providers.needs_key(url) and (where is None or _moved(url, saved_url))


def stylesheet(t):
    """The dialog's QSS from theme tokens ``t``: the Install dialog's, and the fields it does not have."""
    return install_dialog.stylesheet(t) + """
QLineEdit, QPlainTextEdit, QListWidget {{ background: {base}; color: {text}; border: 1px solid {border};
    border-radius: 6px; padding: 3px 6px; selection-background-color: {accent}; selection-color: {accent_text}; }}
QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus, QPushButton:focus {{ border-color: {accent}; }}
QPushButton#install:focus {{ border-color: {window_text}; }}
QPushButton#install:disabled {{ color: {muted}; background: {window}; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QListWidget:disabled {{ color: {muted}; }}
""".format(**t)


# Work done off the GUI thread


def save_key(keys, entry, key, new, cancelled):
    """Keep the key; returns the text that says it is only in memory, or None. A ``new`` provider that is cancelled
    meanwhile leaves none behind. An edit has replaced the earlier key by then: it is finished."""
    note = keys.save(entry["id"], entry["url"], key)
    if new and cancelled():
        keys.delete(entry["id"])
        raise agents.InstallCancelled
    return note


def _finish_after_cancel(job, on_done):
    """Poll a cancelled save to its end, without its dialog: ``on_done()`` when the key was replaced anyway, so that
    the provider goes with its key."""
    if any(event[0] == "done" for event in job.poll()):
        on_done()
    if job.running:
        QtCore.QTimer.singleShot(install_dialog.POLL_MS, lambda: _finish_after_cancel(job, on_done))


# Qt widget


class ApiDialog(QtWidgets.QDialog):
    """Add a provider, or edit ``entry``; ``on_saved(entry, new)`` once its key, if one was typed, is kept.
    ``in_use``: the chat runs with it now."""

    def __init__(self, entry, on_saved, parent=None, in_use=False):
        super().__init__(parent)
        self.setMinimumWidth(WIDTH)
        self._new, self._on_saved = entry is None, on_saved
        self._entry = entry or {"id": api_providers.new_id(), "name": "", "url": "", "models": [], "images": False}
        self._saved_url = None if self._new else entry["url"]
        self._where = None if self._new else LOOKING
        self._jobs = {}  # name -> (its Job, what else ends it or None)
        self._saving = None  # the entry whose key is being saved
        self.setWindowTitle(translate("MaxFCAgent", "Add provider") if self._new else
                            translate("MaxFCAgent", "Edit %s") % entry["name"])
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        self._body.setObjectName("installBody")
        self._body.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self._body)
        layout = QtWidgets.QVBoxLayout(self._body)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        self.form = QtWidgets.QWidget()
        layout.addWidget(self.form, 1)
        self._build_form()
        self.in_use_note = self._label("note")
        self.status = self._label("status")
        self.error = self._label("error")
        for label in (self.in_use_note, self.status, self.error):
            layout.addWidget(label)
        if in_use:
            self._show(self.in_use_note, translate(
                "MaxFCAgent", "The chat is using this provider: the changes apply from the next New chat."))
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = self._button(translate("MaxFCAgent", "Cancel"), self._cancel)
        self.save_button = self._button(translate("MaxFCAgent", "Add") if self._new else
                                        translate("MaxFCAgent", "Save"), self._save)
        self.save_button.setObjectName("install")
        self.save_button.setDefault(True)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)
        order = (self.preset, self.name, self.url, self.key, self.models, self.fetch_button, self.filter, self.list,
                 self.images, self.cancel_button, self.save_button)
        for before, after in zip(order, order[1:]):
            self.setTabOrder(before, after)
        self.rejected.connect(self._stop_jobs)  # Esc and the window's close button cancel too
        self._apply_theme()
        if self._new:
            self._pick_preset(0)
        else:
            self.name.setText(entry["name"])
            self.url.setText(entry["url"])
            self.models.setPlainText("\n".join(entry["models"]))
            self.images.setChecked(entry["images"])
            keys, provider_id, url = api_providers.KEYS, entry["id"], entry["url"]
            self._run("look", lambda progress, cancelled: keys.where(provider_id, url))
        self._show_key_note()
        self.name.setFocus()

    def _build_form(self):
        grid = QtWidgets.QGridLayout(self.form)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        self.preset = QtWidgets.QComboBox()
        for preset in api_providers.PRESETS:
            self.preset.addItem(preset.name)
        self.preset.addItem(OTHER)
        self.preset.currentIndexChanged.connect(self._pick_preset)
        self.name = QtWidgets.QLineEdit()
        self.name.setMaxLength(NAME_LENGTH)
        self.url = QtWidgets.QLineEdit()
        self.url.textChanged.connect(lambda *_: self._address_changed())
        self.key = QtWidgets.QLineEdit()
        self.key.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.key_note = self._label("note")
        self.key_note.show()
        self.models = QtWidgets.QPlainTextEdit()
        self.models.setTabChangesFocus(True)
        self.models.setPlaceholderText(translate("MaxFCAgent", "One name per line; the first is the default"))
        self.models.setFixedHeight(self.models.fontMetrics().lineSpacing() * 3 + 18)
        self.models.textChanged.connect(self._show_checks)
        self.fetch_button = self._button(translate("MaxFCAgent", "Fetch list"), self._fetch)
        self.picker = QtWidgets.QWidget()  # the provider's list, once there is one
        picker = QtWidgets.QVBoxLayout(self.picker)
        picker.setContentsMargins(0, 0, 0, 0)
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText(translate("MaxFCAgent", "Filter the list"))
        self.filter.setAccessibleName(translate("MaxFCAgent", "Filter the list"))
        self.filter.textChanged.connect(lambda *_: self._apply_filter())
        self.list = QtWidgets.QListWidget()
        self.list.setAccessibleName(translate("MaxFCAgent", "The provider's models"))
        self.list.setMinimumHeight(110)
        self.list.itemChanged.connect(self._model_checked)
        picker.addWidget(self.filter)
        picker.addWidget(self.list, 1)
        self.picker.hide()
        self.images = QtWidgets.QCheckBox(translate("MaxFCAgent", "This model accepts images"))
        for line, (text, field) in enumerate((
                (translate("MaxFCAgent", "&Preset:"), self.preset), (translate("MaxFCAgent", "&Name:"), self.name),
                (translate("MaxFCAgent", "&Address:"), self.url), (translate("MaxFCAgent", "API &key:"), self.key),
                (None, self.key_note), (translate("MaxFCAgent", "&Models:"), self.models))):
            if text:
                label = QtWidgets.QLabel(text)
                label.setBuddy(field)
                grid.addWidget(label, line, 0)
            grid.addWidget(field, line, 1)
        grid.addWidget(self.fetch_button, 6, 1, QtCore.Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(self.picker, 7, 1)
        grid.addWidget(self.images, 8, 1)
        grid.setRowStretch(9, 1)
        self._grid = grid

    def _label(self, name):
        label = QtWidgets.QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        label.hide()
        return label

    def _button(self, text, callback):
        button = QtWidgets.QPushButton(text)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda *_: callback())
        return button

    @staticmethod
    def _show(label, text):
        label.setText(text)
        label.show()

    # The fields

    def _pick_preset(self, index):
        presets = api_providers.PRESETS
        name, url = fill(presets[index] if 0 <= index < len(presets) else None, self.name.text(), self.url.text())
        self.name.setText(name)
        self.url.setText(url)

    def _address_changed(self):
        """The preset shown is that of the address, or Other."""
        known = api_providers.preset_of(self.url.text())
        blocked = self.preset.blockSignals(True)
        try:
            self.preset.setCurrentIndex(api_providers.PRESETS.index(known) if known else len(api_providers.PRESETS))
        finally:
            self.preset.blockSignals(blocked)
        self._show_key_note()

    def _show_key_note(self):
        self.key_note.setText(key_note(self.url.text().strip(), self._saved_url, self._where))

    def _show_checks(self):
        """The names in the field are the choice: the list's check marks follow them."""
        names, states = models_of(self.models.toPlainText()), QtCore.Qt.CheckState
        blocked = self.list.blockSignals(True)
        try:
            for item in self._items():
                item.setCheckState(states.Checked if item.text() in names else states.Unchecked)
        finally:
            self.list.blockSignals(blocked)

    def _items(self):
        return [self.list.item(row) for row in range(self.list.count())]

    def _model_checked(self, item):
        checked = item.checkState() == QtCore.Qt.CheckState.Checked
        self.models.setPlainText(with_model(self.models.toPlainText(), item.text(), checked))

    def _apply_filter(self):
        for item in self._items():
            item.setHidden(not matches(self.filter.text(), item.text()))

    # Jobs

    def _run(self, name, work, stop=None):
        job = install_dialog.Job(work)
        self._jobs[name] = (job, stop)
        job.start()
        QtCore.QTimer.singleShot(install_dialog.POLL_MS, lambda: self._poll(name, job))

    def _poll(self, name, job):
        if self._jobs.get(name, (None,))[0] is not job:  # stopped
            return
        for event in job.poll():
            del self._jobs[name]
            {"look": self._looked, "fetch": self._fetched, "save": self._key_saved}[name](*event)
        if job.running:
            QtCore.QTimer.singleShot(install_dialog.POLL_MS, lambda: self._poll(name, job))

    def _stop(self, name):
        job, stop = self._jobs.pop(name, (None, None))
        if job is not None:
            job.cancel()
            if stop is not None:
                stop()
        return job

    def _stop_jobs(self):
        self.key.setText("")
        self._stop("look")
        self._stop("fetch")
        job = self._stop("save")
        if job is not None:
            entry, new, on_saved = self._saving, self._new, self._on_saved
            _finish_after_cancel(job, lambda: on_saved(entry, new))

    def _cancel(self):
        self._stop_jobs()
        self.reject()

    def _looked(self, kind, result=None):
        self._where = result  # where the key is, or the keyring's error
        self._show_key_note()

    def _fetch(self):
        """Ask the provider for its models, with the key typed or, if none is, the saved one."""
        self.error.hide()
        entry = dict(self._entry, name=self.name.text(), url=self.url.text().strip())
        try:
            client = api_providers.KeyedClient(entry, api_providers.KEYS, self.key.text().strip())
        except ApiError as exc:
            self._show(self.error, str(exc))
            return
        cancel = Cancel()
        self.fetch_button.setEnabled(False)
        self._show(self.status, translate("MaxFCAgent", "Asking %s for its models…") % client.server)
        self._run("fetch", lambda progress, cancelled: client.models(cancel), cancel.cancel)

    def _fetched(self, kind, result=None):
        self.fetch_button.setEnabled(True)
        self.status.hide()
        if kind != "done":
            self._show(self.error, result)
            return
        if not result:
            self._show(self.status, translate("MaxFCAgent", "The provider lists no models. Type their names."))
            return
        self.list.clear()
        self.list.addItems(result)
        self._show_checks()
        self._apply_filter()
        self._grid.setRowStretch(7, 1)  # the list takes the room there is
        self._grid.setRowStretch(9, 0)
        self.picker.show()
        self.filter.setFocus()

    def _save(self):
        if "save" in self._jobs:
            return
        self.error.hide()
        key = self.key.text().strip()
        try:
            entry = api_providers.checked(dict(
                self._entry, name=self.name.text(), url=self.url.text(), models=models_of(self.models.toPlainText()),
                images=self.images.isChecked()))
            if not key and key_missing(entry["url"], self._saved_url, self._where):
                raise ApiError(translate("MaxFCAgent", "Enter the API key."))
        except ApiError as exc:
            self._show(self.error, str(exc))
            return
        self._stop("fetch")
        self._saving = entry
        if not key:
            self._key_saved("done")
            return
        self.form.setEnabled(False)
        self.save_button.setEnabled(False)
        self._show(self.status, translate("MaxFCAgent", "Saving the key… The system keyring may ask you to unlock it."))
        keys, new = api_providers.KEYS, self._new
        self._run("save", lambda progress, cancelled: save_key(keys, entry, key, new, cancelled))

    def _key_saved(self, kind, result=None):
        self.status.hide()
        if kind != "done":
            self.form.setEnabled(True)
            self.save_button.setEnabled(True)
            self._show(self.error, result)
            self.key.setFocus()
            return
        self.key.setText("")
        self._on_saved(self._saving, self._new)
        if result is None:
            self.accept()
            return
        self._show(self.status, result)  # saved, but the key only in memory: the user has to read it
        self.key_note.hide()
        self.save_button.hide()
        self.cancel_button.setText(translate("MaxFCAgent", "Close"))
        self.cancel_button.setDefault(True)
        self.cancel_button.setFocus()

    # Qt events

    def keyPressEvent(self, event):
        """Enter in the filter goes to the list instead of saving."""
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and self.filter.hasFocus():
            self.list.setFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event):
        handled = super().event(event)
        install_dialog.fit_height(self, event)
        return handled

    def _apply_theme(self):
        qss = stylesheet(theme.tokens(theme.palette_roles(self.palette())))
        if qss != self._body.styleSheet():
            self._body.setStyleSheet(qss)

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)
