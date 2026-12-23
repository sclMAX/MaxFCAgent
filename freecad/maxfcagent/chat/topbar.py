# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's top bar (S1, S5): provider, model and effort selectors with the ⚙ settings button (S1, S2 of
odd/tasks/agent-config.md), then the session's context line with Add folder… (S5 there) and New chat. A turn is
undone from the transcript's "↶ undo" link.

Controller-agnostic: the dock passes callbacks in and calls the setters. The decisions (combo contents, the
agent label, the context line, the stylesheet) are the Qt-free functions below, tested on the host. Every color
comes from theme.tokens(theme.palette_roles(self.palette())), rebuilt on QEvent.PaletteChange and
QEvent.StyleChange (S6).
"""

from PySide import QtCore, QtWidgets

from ..i18n import translate
from . import theme

NEW_CHAT = translate("MaxFCAgent", "New chat")
PROVIDER_TOOLTIP = translate("MaxFCAgent", "The agent provider. Changing the provider starts a new chat.")
MODEL_TOOLTIP = translate("MaxFCAgent", "The model the agent offers")
EFFORT_TOOLTIP = translate("MaxFCAgent", "The reasoning effort the agent offers")
NEW_CHAT_TOOLTIP = translate("MaxFCAgent", "Stop this agent and start a fresh agent and session")
ADD_FOLDER = translate("MaxFCAgent", "Add folder…")
ADD_FOLDER_TOOLTIP = translate("MaxFCAgent", "Let MaxFCAgent's tools read and write in another folder, for this chat "
                                             "only")
ADD_ITEM = translate("MaxFCAgent", "Add…")
ADD_DATA = "settings:add"  # the "Add…" entry's data: opens the settings, is no provider id
SETTINGS_TOOLTIP = translate("MaxFCAgent", "Settings: agents, API providers and folders")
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


def context_tooltip(text, granted):
    """The context line's tooltip: its whole ``text``, then the folders the user gave to this chat."""
    return "\n".join([text, translate("MaxFCAgent", "Folders given to this chat:"), *granted]) if granted else text


def stylesheet(t):
    """The top bar's QSS from theme tokens ``t``, set on its inner body and styling widgets by object name."""
    return """
QWidget#topBody {{ background: {window}; border-bottom: 1px solid {border}; }}
QComboBox {{ background: {base}; color: {text}; border: 1px solid {border}; border-radius: 13px;
    padding: 3px 10px; min-height: 20px; }}
QComboBox:hover, QComboBox:focus {{ border-color: {accent}; }}
QComboBox#provider {{ font-weight: bold; }}
QComboBox::drop-down {{ border: 0; width: 18px; }}
QComboBox QAbstractItemView {{ background: {base}; color: {text}; selection-background-color: {accent};
    selection-color: {accent_text}; border: 1px solid {border}; }}
QPushButton#topButton {{ background: {button}; color: {button_text}; border: 1px solid {border};
    border-radius: 13px; padding: 3px 11px; min-height: 20px; }}
QPushButton#topButton:hover {{ border-color: {accent}; }}
QPushButton#topButton:disabled {{ color: {muted}; background: {window}; }}
QLabel#context {{ color: {muted}; background: transparent; }}
""".format(**t)


# Qt widget


class TopBar(QtWidgets.QWidget):
    """Provider, model and effort combos and the settings button; context line, Add folder… and New chat.

    Callbacks in: on_provider(provider_id), on_config(config_id, value), on_new_chat(),
    on_settings() for the settings button and the "Add…" entry (the combo then shows the current provider again),
    on_add_folder().
    Setters out: set_providers, set_options, set_context, set_grants. Refills block the combos' signals, so
    showing the controller's state never calls back into it."""

    def __init__(self, on_provider, on_config, on_new_chat, on_settings, on_add_folder, parent=None):
        super().__init__(parent)
        self._on_provider, self._on_config, self._on_settings = on_provider, on_config, on_settings
        self._provider_index = -1
        self._granted = []  # the folders given to this chat, for the context line's tooltip
        self._context = ""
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

        selectors = QtWidgets.QHBoxLayout()
        selectors.setSpacing(6)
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
        self.settings_button = self._button("⚙", SETTINGS_TOOLTIP, on_settings)
        self.settings_button.setAccessibleName(SETTINGS_TOOLTIP)
        # else it takes half the row while the model selector, the one that stretches, is hidden
        self.settings_button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        selectors.addWidget(self.settings_button)
        layout.addLayout(selectors)

        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(6)
        self.context = QtWidgets.QLabel()
        self.context.setObjectName("context")
        self.context.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.context.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        actions.addWidget(self.context, 1)
        self.folder_button = self._button(ADD_FOLDER, ADD_FOLDER_TOOLTIP, on_add_folder)
        self.folder_button.setAccessibleName(ADD_FOLDER_TOOLTIP)
        actions.addWidget(self.folder_button)
        self.new_button = self._button(NEW_CHAT, NEW_CHAT_TOOLTIP, on_new_chat)
        actions.addWidget(self.new_button)
        layout.addLayout(actions)
        self._apply_theme()

    # Setters

    def set_providers(self, providers, current):
        items, index = provider_items(providers, current)
        self._provider_index = index
        self._fill(self.provider_combo, items, index)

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
        self.context.setToolTip(context_tooltip(self._context, granted))

    # Internals

    def _combo(self, name, tooltip):
        combo = QtWidgets.QComboBox()
        combo.setObjectName(name)
        combo.setAccessibleName(name.capitalize())
        combo.setToolTip(tooltip)
        combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        combo.setMinimumWidth(80)  # else the panel is never narrower than an API's long model name
        return combo

    def _button(self, text, tooltip, callback):
        button = QtWidgets.QPushButton(text)
        button.setObjectName("topButton")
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
        qss = stylesheet(theme.tokens(theme.palette_roles(self.palette())))
        if qss != self._body.styleSheet():
            self._body.setStyleSheet(qss)

    def changeEvent(self, event):
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)
