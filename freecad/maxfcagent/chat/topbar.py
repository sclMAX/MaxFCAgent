# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's top bar (S1, S5): provider, model and effort selectors with the ⚙ settings button (S1, S2 of
odd/tasks/agent-config.md), then a dot with the session's state, its context line, Add folder… (S5 there) and New
chat. A turn is undone from the transcript's "↶ undo" link.

Controller-agnostic: the dock passes callbacks in and calls the setters. The decisions (combo contents, the
agent label, the context line, the stylesheet) are the Qt-free functions below, tested on the host. Every color
comes from theme.tokens(theme.palette_roles(self.palette())), rebuilt on QEvent.PaletteChange and
QEvent.StyleChange (S6).
"""

import os

from PySide import QtCore, QtGui, QtWidgets

from ..i18n import translate
from . import settings_widgets, theme

NEW_CHAT = translate("MaxFCAgent", "New chat")
CONNECT = translate("MaxFCAgent", "Connect")
PROVIDER_TOOLTIP = translate("MaxFCAgent", "The agent provider. Picking one connects nothing: click Connect.")
MODEL_TOOLTIP = translate("MaxFCAgent", "The model the agent offers")
EFFORT_TOOLTIP = translate("MaxFCAgent", "The reasoning effort the agent offers")
NEW_CHAT_TOOLTIP = translate("MaxFCAgent", "Stop this agent and start a fresh agent and session")
CONNECT_TOOLTIP = translate("MaxFCAgent", "Start this agent and a new chat with it")
DISCONNECT_TOOLTIP = translate("MaxFCAgent", "Disconnect: stop the agent and end this chat")
ADD_FOLDER = translate("MaxFCAgent", "Add folder…")
ADD_FOLDER_TOOLTIP = translate("MaxFCAgent", "Let MaxFCAgent's tools read and write in another folder, for this chat "
                                             "only")
ADD_ITEM = translate("MaxFCAgent", "Add…")
ADD_DATA = "settings:add"  # the "Add…" entry's data: opens the settings, is no provider id
SETTINGS_TOOLTIP = translate("MaxFCAgent", "Settings: agents, API providers and folders")
# What the dot says, and the token of its color
STATES = {"stopped": (translate("MaxFCAgent", "Not connected"), "muted"),
          "starting": (translate("MaxFCAgent", "Starting…"), "warning"),
          "ready": (translate("MaxFCAgent", "Ready"), "success"),
          "working": (translate("MaxFCAgent", "Working…"), "warning")}
PATH_LENGTH = 60  # characters of a folder in the list of the folder button
NAME_LENGTH = 40  # characters of a provider's name shown in the combo


# Qt-free decisions


def elided(text, length, start=False):
    """``text`` in at most ``length`` characters, cut at its end, or at its ``start``."""
    if len(text) <= length:
        return text
    return "…" + text[1 - length:] if start else text[:length - 1] + "…"


def provider_items(providers, current):
    """([(name, id)], index of ``current`` or -1) for the provider combo: the offered ones, then "Add…"."""
    items = [(elided(p["name"], NAME_LENGTH), p["id"]) for p in providers]
    ids = [provider_id for _, provider_id in items]
    return [*items, (ADD_ITEM, ADD_DATA)], ids.index(current) if current in ids else -1


def option_items(option):
    """([(name, value)], index of the current value or -1) for a select config option whose values are already
    flattened (``ChatController.config_option``); None when the agent does not offer the option."""
    if option is None:
        return None
    items = [(v.get("name") or v["value"], v["value"]) for v in option.get("options") or ()
             if isinstance(v, dict) and isinstance(v.get("value"), str)]
    values = [value for _, value in items]
    current = option.get("currentValue")
    return items, values.index(current) if current in values else -1


def agent_label(providers, current, model):
    """The header above agent bubbles: "Claude · Opus"; the provider alone without a model option."""
    name = next((p["name"] for p in providers if p["id"] == current), translate("MaxFCAgent", "Agent"))
    if model is None:
        return name
    items, index = option_items(model)
    model_name = items[index][0] if index >= 0 else model.get("currentValue")
    return "%s · %s" % (name, model_name) if model_name else name


def context_line(document, folder):
    """"Placa.FCStd · /home/max/Documentos/placas": the active document and the session's folder."""
    return " · ".join(part for part in (document, folder) if part)


def short_context(text, home):
    """``context_line`` as it is shown: the folder with the user's ``home`` as "~"."""
    document, separator, folder = text.rpartition(" · ")
    if folder == home or folder.startswith(home + os.sep):
        folder = "~" + folder[len(home):]
    return document + separator + folder


def folder_entries(context, listed, granted, home):
    """[(text, path, whether it can be removed)] for the list of the folder button: the chat's own folder, taken from
    its ``context_line``, the ``listed`` ones of the settings, as (path, read_only), and the ones ``granted`` to
    this chat."""
    own = context.rpartition(" · ")[2]
    found = [(own, translate("MaxFCAgent", "(the chat's folder)"))] if os.path.isabs(own) else []
    found += [(path, translate("MaxFCAgent", "(read only)") if read_only else "") for path, read_only in listed
              if read_only or path != own]
    found += [(path, translate("MaxFCAgent", "(this chat only)")) for path in granted
              if path not in [folder for folder, _ in listed]]
    return [((_path_text(path, home) + " " + kind).rstrip(), path, not (path == own and index == 0))
            for index, (path, kind) in enumerate(found)]


def _path_text(path, home):
    text = short_context(path, home)
    if len(text) > PATH_LENGTH:
        half = PATH_LENGTH // 2
        text = text[:half - 1] + "…" + text[-half:]
    return text.replace("&", "&&")  # a button takes one as the mark of a shortcut


def session_state(running, up, busy):
    """The key of ``STATES`` for an agent that is ``running``, whose session is ``up`` and with a turn (``busy``)."""
    if not running:
        return "stopped"
    return "working" if busy else "ready" if up else "starting"


def context_tooltip(text, granted):
    """The context line's tooltip: its whole ``text``, then the folders the user gave to this chat."""
    return "\n".join([text, translate("MaxFCAgent", "Folders given to this chat:"), *granted]) if granted else text


def stylesheet(t):
    """The top bar's QSS from theme tokens ``t``, set on its inner body and styling widgets by object name."""
    return """
QWidget#topBody {{ background: {window}; border-bottom: 1px solid {border}; }}
QFrame#selectors {{ background: {base}; border: 1px solid {border}; border-radius: 10px; }}
QComboBox {{ background: transparent; color: {text}; border: 1px solid transparent; border-radius: 8px;
    padding: 4px 4px 4px 8px; min-height: 20px; }}
QComboBox:hover {{ background: {code_bg}; }}
QComboBox:focus {{ background: {code_bg}; border-color: {border}; }}
QComboBox#provider {{ font-weight: bold; }}
QComboBox::drop-down {{ border: 0; width: 18px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{ background: {base}; color: {text}; selection-background-color: {accent};
    selection-color: {accent_text}; border: 1px solid {border}; }}
QPushButton {{ border-radius: 8px; min-width: 0; min-height: 20px; }}
QPushButton#iconButton {{ background: transparent; color: {text}; border: 1px solid transparent; padding: 4px 6px; }}
QPushButton#iconButton:hover {{ background: {code_bg}; }}
QPushButton#iconButton:focus {{ border-color: {muted}; }}
QPushButton#newChat {{ background: {user_bubble}; color: {text}; border: 1px solid {accent}; padding: 3px 10px;
    font-weight: bold; }}
QPushButton#connect {{ background: {accent}; color: {accent_text}; border: 1px solid {accent}; padding: 3px 10px;
    font-weight: bold; }}
QPushButton#connect:hover, QPushButton#connect:focus {{ border-color: {text}; }}
QPushButton#connect:disabled {{ background: transparent; color: {muted}; border-color: {border}; }}
QPushButton#newChat:hover, QPushButton#newChat:focus {{ border-color: {text}; }}
QLabel#context {{ background: transparent; }}
QFrame#folders {{ background: {base}; border: 1px solid {border}; }}
QFrame#folders QLabel {{ color: {muted}; background: transparent; padding: 4px 8px; }}
QPushButton#folder {{ background: transparent; color: {text}; border: 1px solid transparent; padding: 4px 8px;
    text-align: left; }}
QPushButton#folder:hover {{ background: {user_bubble}; }}
QPushButton#folder:focus {{ border-color: {muted}; }}
""".format(**t)


# Qt widget


def open_folder(path):
    """Show ``path`` in the system's file manager."""
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))


class TopBar(QtWidgets.QWidget):
    """Provider, model and effort combos and the settings button; status dot, context line, Add folder…, Disconnect,
    and New chat or Connect.

    Callbacks in: on_provider(provider_id), on_config(config_id, value), on_new_chat(),
    on_connect(), on_disconnect(),
    on_settings() for the settings button and the "Add…" entry (the combo then shows the current provider again),
    on_add_folder() for the folder button and, once there are folders to list, for "Add folder…" in that list;
    listed_folders() returns those of the settings, as (path, read_only), and on_remove_folder(path)
    takes one of them, or one given to the chat, away.
    Setters out: set_providers, set_options, set_context, set_grants, set_state, set_connection. Refills block the
    combos' signals, so showing the controller's state never calls back into it."""

    def __init__(self, on_provider, on_config, on_new_chat, on_settings, on_add_folder, listed_folders,
                 on_remove_folder, on_connect, on_disconnect, parent=None):
        super().__init__(parent)
        self._on_provider, self._on_config, self._on_settings = on_provider, on_config, on_settings
        self._on_add_folder, self._listed_folders = on_add_folder, listed_folders
        self._on_remove_folder = on_remove_folder
        self.folder_rows = []
        self._provider_index = -1
        self._granted = []  # the folders given to this chat, for the context line's tooltip
        self._context = ""
        self._state = "stopped"
        self._tokens = None  # the theme's colors in use
        self._option_ids = {}  # combo -> the config option id it shows
        # The stylesheet goes on this body, not on the bar: a widget with its own stylesheet gets its
        # pre-stylesheet palette back on every re-polish, which would hide palette changes from _apply_theme.
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        self._body.setObjectName("topBody")
        self._body.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self._body)
        layout = QtWidgets.QVBoxLayout(self._body)
        layout.setContentsMargins(10, 7, 10, 6)
        layout.setSpacing(6)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        card = QtWidgets.QFrame()
        card.setObjectName("selectors")
        selectors = QtWidgets.QHBoxLayout(card)
        selectors.setContentsMargins(2, 2, 2, 2)
        selectors.setSpacing(2)
        self.provider_combo = self._combo("provider", PROVIDER_TOOLTIP)
        self.provider_combo.currentIndexChanged.connect(self._provider_picked)
        self.model_combo = self._combo("model", MODEL_TOOLTIP)
        self.effort_combo = self._combo("effort", EFFORT_TOOLTIP)
        for combo in (self.model_combo, self.effort_combo):
            combo.currentIndexChanged.connect(lambda index, combo=combo: self._option_picked(combo, index))
            combo.hide()
        selectors.addWidget(self.provider_combo)
        selectors.addWidget(self.model_combo, 1)
        selectors.addWidget(self.effort_combo)
        top.addWidget(card, 1)
        self.settings_button = self._button("iconButton", "", SETTINGS_TOOLTIP, on_settings)
        self.settings_button.setAccessibleName(SETTINGS_TOOLTIP)
        top.addWidget(self.settings_button)
        layout.addLayout(top)

        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(6)
        self.status = QtWidgets.QLabel()  # the dot
        self.status.setFixedSize(8, 8)
        actions.addSpacing(4)
        actions.addWidget(self.status)
        actions.addSpacing(2)
        self.context = settings_widgets.Elided()
        self.context.shorten = lambda text: short_context(text, os.path.expanduser("~"))
        self.context.setObjectName("context")
        self.context.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.context.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        actions.addWidget(self.context, 1)
        self.folder_button = self._button(
            "iconButton", "", "%s\n%s" % (ADD_FOLDER, ADD_FOLDER_TOOLTIP), self._folder_clicked)
        self.folder_button.setAccessibleName(ADD_FOLDER)
        actions.addWidget(self.folder_button)
        self.disconnect_button = self._button("iconButton", "", DISCONNECT_TOOLTIP, on_disconnect)
        self.disconnect_button.setAccessibleName(DISCONNECT_TOOLTIP)
        actions.addWidget(self.disconnect_button)
        self.connect_button = self._button("connect", CONNECT, CONNECT_TOOLTIP, on_connect)
        actions.addWidget(self.connect_button)
        self.new_button = self._button("newChat", NEW_CHAT, NEW_CHAT_TOOLTIP, on_new_chat)
        actions.addWidget(self.new_button)
        layout.addLayout(actions)
        self._apply_theme()

    # Setters

    def set_providers(self, providers, current):
        items, index = provider_items(providers, current)
        self._provider_index = index
        self.provider_combo.setPlaceholderText(translate("MaxFCAgent", "Pick an agent") if providers else
                                               translate("MaxFCAgent", "No agent"))
        self._fill(self.provider_combo, items, index)
        for row, (name, provider_id) in enumerate(items):
            if provider_id != ADD_DATA:
                self.provider_combo.setItemIcon(row, settings_widgets.avatar(
                    name[:1].upper(), theme.provider_color(provider_id), 18, self.devicePixelRatioF()))

    def offer_providers(self):
        """Open the provider list: the user has to pick one."""
        self.provider_combo.showPopup()

    def set_options(self, model, effort):
        """Show the model and effort config options (``ChatController.config_option``); None hides one."""
        for combo, option in ((self.model_combo, model), (self.effort_combo, effort)):
            shown = option_items(option)
            if shown is None or not shown[0]:
                self._option_ids.pop(combo, None)
                self._fill(combo, [], -1)
                combo.hide()
                continue
            self._option_ids[combo] = option.get("id")
            self._fill(combo, *shown)
            combo.setToolTip("%s: %s" % (option.get("name") or option.get("id"),
                                         MODEL_TOOLTIP if combo is self.model_combo else EFFORT_TOOLTIP))
            combo.show()

    def set_context(self, text):
        self._context = text
        self.context.setText(text)
        self.context.setToolTip(context_tooltip(text, self._granted))

    def set_grants(self, enabled, granted):
        """Whether the session can take a folder now, and the ones it was given."""
        self._granted = granted
        self.folder_button.setEnabled(enabled)
        self._count_folders()
        self.context.setToolTip(context_tooltip(self._context, granted))

    def set_state(self, state):
        """Show ``state``, a key of ``STATES``, in the dot."""
        self._state = state
        self.status.setToolTip(STATES[state][0])
        self.status.setAccessibleName(STATES[state][0])
        self._paint_state()

    def set_connection(self, running, waiting, possible):
        """Offer Disconnect while an agent is ``running``, and Connect instead of New chat while the agent picked is
        ``waiting`` for it; there has to be one (``possible``)."""
        self.disconnect_button.setVisible(running)
        self.connect_button.setVisible(waiting)
        self.connect_button.setEnabled(possible)
        self.new_button.setVisible(not waiting)

    # Internals

    def _count_folders(self):
        """Show how many folders the chat may use besides its own; returns the ``folder_entries``."""
        entries = folder_entries(self._context, self._listed_folders(), self._granted, os.path.expanduser("~"))
        self.folder_button.setText(str(sum(removable for _, _, removable in entries) or ""))
        return entries

    def _folder_clicked(self):
        """Pick a folder or, when the chat may use more than its own, list them first."""
        entries = self._count_folders()
        if not any(removable for _, _, removable in entries):
            self._on_add_folder()
            return
        popup = QtWidgets.QFrame(self._body, QtCore.Qt.WindowType.Popup)  # there it takes the bar's stylesheet
        popup.setObjectName("folders")
        popup.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        grid = QtWidgets.QGridLayout(popup)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(2)
        grid.setColumnStretch(0, 1)
        grid.addWidget(QtWidgets.QLabel(translate("MaxFCAgent", "Folders this chat may use")), 0, 0, 1, 2)
        self.folder_rows = []  # (its button, that of its ✕ or None)

        def button(name, icon, text, tooltip, callback):
            made = self._button(name, text, tooltip, lambda: (popup.close(), callback()))
            made.setIcon(settings_widgets.pixmap(icon, self._tokens["text"], 16, self.devicePixelRatioF()))
            return made

        for line, (text, path, removable) in enumerate(entries, 1):
            row = button("folder", "folder", text, translate("MaxFCAgent", "Open %s") % path,
                         lambda path=path: open_folder(path))
            grid.addWidget(row, line, 0)
            remove = None
            if removable:
                tooltip = translate("MaxFCAgent", "Remove %s") % path
                remove = button("iconButton", "remove", "", tooltip, lambda path=path: self._on_remove_folder(path))
                remove.setAccessibleName(tooltip)
                grid.addWidget(remove, line, 1)
            self.folder_rows.append((row, remove))
        add = button("folder", "folder_add", ADD_FOLDER, ADD_FOLDER_TOOLTIP, self._on_add_folder)
        grid.addWidget(add, len(entries) + 1, 0, 1, 2)
        self.folder_rows.append((add, None))
        settings_widgets.show_below(popup, self.folder_button)

    def _paint_state(self):
        self.status.setStyleSheet("background: %s; border-radius: 4px;" % self._tokens[STATES[self._state][1]])

    def _combo(self, name, tooltip):
        combo = settings_widgets.Combo()
        combo.setIconSize(QtCore.QSize(18, 18))
        combo.setObjectName(name)
        combo.setAccessibleName(name.capitalize())
        combo.setToolTip(tooltip)
        combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        # else the panel is never narrower than an API's long model name
        combo.setMinimumWidth(100 if name == "model" else 60)
        return combo

    def _button(self, name, text, tooltip, callback):
        button = QtWidgets.QPushButton(text)
        button.setObjectName(name)
        button.setIconSize(QtCore.QSize(16, 16))
        button.setToolTip(tooltip)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda *_: callback())
        return button

    @staticmethod
    def _fill(combo, items, index):
        """Replace the combo's items without emitting currentIndexChanged."""
        blocked = combo.blockSignals(True)
        try:
            combo.clear()
            for text, data in items:
                combo.addItem(text, data)
            combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(blocked)

    def _provider_picked(self, index):
        if index < 0:
            return
        data = self.provider_combo.itemData(index)
        if data != ADD_DATA:
            self._on_provider(data)
            return
        blocked = self.provider_combo.blockSignals(True)
        try:
            self.provider_combo.setCurrentIndex(self._provider_index)
        finally:
            self.provider_combo.blockSignals(blocked)
        self._on_settings()

    def _option_picked(self, combo, index):
        config_id = self._option_ids.get(combo)
        if index >= 0 and config_id is not None:
            self._on_config(config_id, combo.itemData(index))

    def _apply_theme(self):
        tokens = theme.tokens(theme.palette_roles(self.palette()))
        qss = stylesheet(tokens)
        if qss == self._body.styleSheet():
            return
        self._tokens = tokens
        self._body.setStyleSheet(qss)
        for button, icon in ((self.settings_button, "settings"), (self.folder_button, "folder_add"),
                             (self.new_button, "new_chat"), (self.disconnect_button, "unplug")):
            button.setIcon(settings_widgets.pixmap(icon, tokens["text"], 18, self.devicePixelRatioF()))
        self.connect_button.setIcon(settings_widgets.pixmap("plug", tokens["accent_text"], 18,
                                                            self.devicePixelRatioF()))
        self._paint_state()

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)
