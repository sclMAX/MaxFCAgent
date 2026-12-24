# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's settings dialog (S1-S4, S7 of odd/tasks/agent-config.md), opened by the top bar's "Add…" and ⚙.

A bar at the left picks the tab. The Agents tab has a card per curated agent with its state, its Web switch, an
Install… button for a missing one, Update… and Uninstall for one MaxFCAgent installed, and Edit… and Remove for one
the user added (``custom_agents``). Any other can be taken out of the chat and added back. The API tab has a card per
provider reached through an API key, with Edit… and Remove, and adds one (``api_dialog``). The Folders tab is the page
of Edit > Preferences > MaxFCAgent (``preferences.AllowedFoldersPage``): the same list and sandbox switch, saved by
OK. The rows are decided by the Qt-free ``agent_rows`` and ``api_rows``, tested on the host. OK also saves the Agents
tab's Web switches (S9). The colors come from FreeCAD's theme (theme.tokens), as in the chat.
"""

import html
import shutil

from PySide import QtCore, QtWidgets

from .. import preferences
from ..i18n import translate
from . import agents, providers, settings_widgets
from .api_client import ApiClient
from .topbar import elided

API_TEXT_LENGTH = 40  # characters of a name, a server or a model shown in a card of the API tab
AVATAR = 36  # pixels
AVATAR_COLORS = {"claude": (217, 119, 87), "codex": (16, 163, 127), "gemini": (76, 141, 246),
                 "antigravity": (139, 92, 246)}
API_COLOR = (14, 165, 190)  # of every provider with a key
CUSTOM_COLOR = (217, 160, 40)  # of every custom agent
COMMAND_LENGTH = 70  # characters of a custom agent's command shown in its card

# Qt-free decisions


def agent_rows(offered, installed, which=shutil.which, customs=(), hidden=()):
    """One ``{"id", "name", "state", "ready", "installable", "installed"}`` per ``agents.CURATED`` entry, in that order
    with the ones to install last.
    ``offered`` is ``providers.available()`` (what the chat would run) and ``installed`` is ``agents.installed()``: an
    agent there is "installed" also when the chat runs another one or cannot run it, and "ready" when it can.
    ``customs`` are ``custom_agents.entries()``: their rows, with "custom", come before the ones to install.
    ``hidden`` are ``providers.hidden()``: the user took them out of the chat, and they can only be added back."""
    argvs = {p["id"]: p["argv"] for p in offered}
    rows = [{"id": entry["provider"], "name": entry["name"],
             "state": _state(argvs.get(entry["provider"]), installed.get(entry["id"]), which),
             "ready": entry["provider"] in argvs,
             "installable": entry["provider"] not in argvs and entry["id"] not in installed,
             "installed": entry["id"] in installed, "hidden": False} for entry in agents.CURATED]
    for row in rows:
        if row["id"] in hidden:
            row.update(state=translate("MaxFCAgent", "Removed from the chat"), ready=False, installable=False,
                       installed=False, hidden=True)
    rows += [_custom_row(entry, which) for entry in customs]
    return sorted(rows, key=lambda row: row["installable"] or row.get("hidden", False))


def _custom_row(entry, which):
    state, ready = translate("MaxFCAgent", "Command: %s") % elided(entry["command"], COMMAND_LENGTH), True
    try:
        providers.custom_argv(entry["command"], which)
    except providers.ChatError as exc:
        state, ready = str(exc), False
    return {"id": entry["id"], "name": entry["name"], "state": state, "ready": ready, "installable": False,
            "installed": False, "custom": True}


def _state(argv, manifest, which):
    """Where the agent that ``argv`` starts comes from; None is an agent the chat does not offer."""
    launch = None if manifest is None else agents.launch_argv(manifest, which)
    if launch is not None and argv in (None, launch):
        return translate("MaxFCAgent", "Installed by MaxFCAgent, version %s") % manifest["version"]
    if argv is None:
        if manifest is not None:
            return translate("MaxFCAgent", "Installed by MaxFCAgent, version %s; needs npx (Node.js) on PATH") \
                % manifest["version"]
        return translate("MaxFCAgent", "Not installed")
    if argv[1:] == ["-y", providers.DEFAULT_PACKAGE]:
        return translate("MaxFCAgent", "Runs through npx: %s") % providers.DEFAULT_PACKAGE
    return translate("MaxFCAgent", "On PATH: %s") % argv[0]


def api_rows(entries):
    """One ``{"id", "name", "server", "models"}`` per entry of ``api_providers.entries()``, by name as the chat offers
    them; "models" is the default one and how many more there are."""
    return [{"id": entry["id"], "name": entry["name"], "server": ApiClient(entry["url"]).server,
             "models": _models(entry["models"])}
            for entry in sorted(entries, key=lambda entry: entry["name"].casefold())]


def _models(names):
    first = elided(names[0], API_TEXT_LENGTH) if names else ""
    return "%s +%d" % (first, len(names) - 1) if len(names) > 1 else first


def stylesheet(t):
    """The dialog's QSS from theme tokens ``t``, set on its inner body."""
    return """
QWidget#settingsBody {{ background: {window}; }}
QWidget#sidebar {{ background: {base}; border-right: 1px solid {border}; }}
QScrollArea, QWidget#page {{ background: transparent; border: 0; }}
QLabel {{ color: {window_text}; background: transparent; border: 0; }}
QLabel#brand {{ color: {text}; font-size: 15px; font-weight: bold; }}
QLabel#title {{ font-size: 20px; font-weight: bold; }}
QLabel#name {{ color: {text}; font-size: 14px; font-weight: bold; }}
QLabel#note, QLabel#detail {{ color: {muted}; }}
QLabel#ready, QLabel#missing {{ border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: bold; }}
QLabel#ready {{ color: {success}; border: 1px solid {success}; }}
QLabel#missing {{ color: {muted}; border: 1px solid {border}; }}
QLabel#empty {{ color: {muted}; border: 1px dashed {border}; border-radius: 10px; padding: 28px; }}
QFrame#card {{ background: {base}; border: 1px solid {border}; border-radius: 10px; }}
QFrame#callout {{ background: {user_bubble}; border: 0; border-radius: 10px; }}
QFrame#callout QLabel {{ color: {text}; }}
QListWidget#folders {{ background: {base}; border: 1px solid {border}; border-radius: 10px; padding: 4px; outline: 0; }}
QListWidget#folders:focus {{ border-color: {muted}; }}
QPushButton {{ background: {button}; color: {button_text}; border: 1px solid {border}; border-radius: 13px;
    padding: 3px 14px; min-height: 20px; }}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:focus {{ border-color: {window_text}; }}
QPushButton#danger:hover, QPushButton#danger:focus {{ color: {error}; border-color: {error}; }}
QPushButton:disabled {{ color: {muted}; background: transparent; border-color: {border}; }}
QPushButton#primary {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: bold; }}
QPushButton#primary:hover, QPushButton#primary:focus {{ border-color: {window_text}; }}
QPushButton#nav {{ background: transparent; color: {text}; border: 1px solid transparent; border-radius: 8px;
    padding: 7px 10px; text-align: left; }}
QPushButton#nav:hover {{ background: {code_bg}; }}
QPushButton#nav:checked {{ background: {user_bubble}; font-weight: bold; }}
QPushButton#nav:focus {{ border-color: {muted}; }}
""".format(**t)


# Qt widget


class ConfigDialog(QtWidgets.QDialog):
    """The settings, showing ``rows`` (``agent_rows``); ``on_install(provider_id)`` runs for an Install… click,
    ``on_update`` and ``on_uninstall`` for the other two buttons. ``apis`` are ``api_rows``; ``on_add_api()``,
    ``on_edit_api(provider_id)`` and ``on_remove_api(provider_id)`` run for the buttons of that tab,
    and the next three for the custom agents; ``on_hide(provider_id)`` takes an agent MaxFCAgent did not install out of
    the chat, and ``on_restore`` adds it back."""

    def __init__(self, rows, on_install, on_update, on_uninstall, apis, on_add_api, on_edit_api, on_remove_api,
                 on_add_custom, on_edit_custom, on_remove_custom, on_hide, on_restore, parent=None):
        super().__init__(parent)
        self._on_install, self._on_update, self._on_uninstall = on_install, on_update, on_uninstall
        self._on_edit_api, self._on_remove_api = on_edit_api, on_remove_api
        self._on_edit_custom, self._on_remove_custom = on_edit_custom, on_remove_custom
        self._on_hide, self._on_restore = on_hide, on_restore
        self._rows = self._api_rows = None  # the rows shown
        self.web_boxes = {}  # provider id -> its Web switch
        self._webs = {}  # provider id -> the state of the one it had before its row was replaced
        self._agents = self._apis = None  # the widgets holding them, replaced by set_agents and set_apis
        self._icons = []  # (its widget's setter, icon, size); a theme's accent can be too dark to draw them
        self.setWindowTitle(translate("MaxFCAgent", "MaxFCAgent settings"))
        self.setMinimumSize(720, 440)
        self.resize(800, 580)
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body = QtWidgets.QWidget()
        self._body.setObjectName("settingsBody")
        self._body.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self._body)
        columns = QtWidgets.QHBoxLayout(self._body)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)
        columns.addWidget(self._build_sidebar())
        main = QtWidgets.QVBoxLayout()
        main.setContentsMargins(20, 18, 20, 16)
        main.setSpacing(12)
        columns.addLayout(main, 1)
        self.pages = QtWidgets.QStackedWidget()
        main.addWidget(self.pages, 1)
        self.nav_buttons = []  # one per page, in their order

        terms = translate(
            "MaxFCAgent",
            "Agents and models are third-party services. Before using one here, check that the terms of its provider "
            "and of your account allow it. You are responsible for that use, its costs and any limit or suspension of "
            "your account; MaxFCAgent accepts no liability for them.",
        )  # fmt: skip
        agents_tab, self._agents_layout = self._page()
        self._agents_layout.addWidget(self._callout(translate(
            "MaxFCAgent",
            "Web: the agent's own search and page tools. A change applies from the next New chat. It does not cut the "
            "network: the agent's service, the programs it runs and its MCP servers still have it. The web of a "
            "custom command cannot be turned off here.",
        )))  # fmt: skip
        self._agents_layout.addWidget(self._callout(terms))
        self._agents_layout.addStretch(1)  # below the cards and the note
        self.add_agent_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Add agent…"))
        self.add_agent_button.clicked.connect(lambda *_: on_add_custom())
        self._add_page(agents_tab, "agents", translate("MaxFCAgent", "Agents"), self.add_agent_button)

        api_tab, self._api_layout = self._page()
        self._api_layout.addWidget(self._label(translate(
            "MaxFCAgent",
            "MaxFCAgent's own agent works with any model behind an OpenAI-compatible API. It can use only MaxFCAgent's "
            "tools and has no web search. Your messages and the data of the model it reads go to the provider's "
            "server. The API keys are kept in the system keyring, which Antigravity can read.",
        ), "note"))  # fmt: skip
        self._api_layout.addWidget(self._callout(terms))
        self._api_layout.addStretch(1)
        self.add_api_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Add provider…"))
        self.add_api_button.clicked.connect(lambda *_: on_add_api())
        self._add_page(api_tab, "plug", translate("MaxFCAgent", "API"), self.add_api_button)

        self.folders_page = preferences.AllowedFoldersPage()
        self.folders_page.loadSettings()
        self.folders_page.form.setObjectName("page")
        self.folders_page.form.layout().setContentsMargins(0, 0, 0, 0)
        self._add_page(self.folders_page.form, "folder", translate("MaxFCAgent", "Folders"))

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton(translate("MaxFCAgent", "Cancel"))
        self.cancel_button.clicked.connect(lambda *_: self.reject())
        self.ok_button = QtWidgets.QPushButton(translate("MaxFCAgent", "OK"))
        self.ok_button.setObjectName("primary")
        self.ok_button.clicked.connect(lambda *_: self._save())
        self.ok_button.setDefault(True)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        main.addLayout(buttons)
        self.set_agents(rows)
        self.set_apis(apis)
        self.show_page(0)
        self._apply_theme()

    # Building blocks

    def _build_sidebar(self):
        sidebar = QtWidgets.QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        sidebar.setFixedWidth(176)
        self._nav = QtWidgets.QVBoxLayout(sidebar)
        self._nav.setContentsMargins(12, 20, 12, 12)
        self._nav.setSpacing(4)
        self._nav.addWidget(self._label("MaxFCAgent", "brand"))
        self._nav.addSpacing(12)
        self._nav.addStretch(1)
        return sidebar

    @staticmethod
    def _page():
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        return page, layout

    def _add_page(self, page, icon, title, action=None):
        """Show ``page``, which scrolls, under its title and the button ``action``, and add its button to the bar."""
        holder, layout = self._page()
        header = QtWidgets.QHBoxLayout()
        header.addWidget(self._label(title, "title"))
        header.addStretch(1)
        if action is not None:
            header.addWidget(action)
        layout.addLayout(header)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        layout.addWidget(scroll, 1)
        self.pages.addWidget(holder)
        index = len(self.nav_buttons)
        button = QtWidgets.QPushButton(title)
        button.setObjectName("nav")
        button.setCheckable(True)
        button.setAutoExclusive(True)
        button.setAutoDefault(False)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda *_: self.show_page(index))
        self._icons.append((button.setIcon, icon, 18))
        self._nav.insertWidget(2 + index, button)  # after the name and its space
        self.nav_buttons.append(button)

    def show_page(self, index):
        self.pages.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)

    @staticmethod
    def _label(text, name):
        label = QtWidgets.QLabel(text)
        label.setObjectName(name)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        label.setWordWrap(name in ("note", "detail"))
        return label

    def _callout(self, text):
        callout = QtWidgets.QFrame()
        callout.setObjectName("callout")
        layout = QtWidgets.QHBoxLayout(callout)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)
        icon = QtWidgets.QLabel()
        self._icons.append((icon.setPixmap, "info", 20))
        layout.addWidget(icon, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._label(text, "note"), 1)
        return callout

    def _card(self, name, color):
        """A card with its avatar and its name: ``(card, top, details)``, the row to add its buttons to and the column
        for the lines below."""
        card = QtWidgets.QFrame()
        card.setObjectName("card")
        layout = QtWidgets.QHBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)
        avatar = self._label(name[:1].upper(), "avatar")
        avatar.setFixedSize(AVATAR, AVATAR)
        avatar.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        rgb = "%d, %d, %d" % color
        avatar.setStyleSheet("background: rgba(%s, 45); color: rgb(%s); border-radius: 10px; font-size: 17px; "
                             "font-weight: bold;" % (rgb, rgb))
        layout.addWidget(avatar, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        details = QtWidgets.QVBoxLayout()
        details.setSpacing(4)
        layout.addLayout(details, 1)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(8)
        title = self._label(elided(name, API_TEXT_LENGTH), "name")
        title.setToolTip("<p>%s</p>" % html.escape(name))
        top.addWidget(title)
        details.addLayout(top)
        return card, top, details

    @staticmethod
    def _button(row, text, callback, provider_id, name=""):
        button = QtWidgets.QPushButton(text)
        button.setObjectName(name)
        button.clicked.connect(lambda *_: callback(provider_id))
        row.addWidget(button)
        return button

    # The rows

    def _keep_webs(self):
        self._webs.update((provider_id, box.isChecked()) for provider_id, box in self.web_boxes.items())

    def set_agents(self, rows):
        """Show ``rows`` in the Agents tab instead of the ones there. The same rows keep their widgets: new ones would
        lose the keyboard focus and could drop a click. The Web switches keep their state, saved or not."""
        if rows == self._rows:
            return
        self._rows = rows
        self._keep_webs()
        self.web_boxes = {}
        if self._agents is not None:
            self._agents.hide()
            self._agents.deleteLater()
        self._agents, cards = self._page()
        self.install_buttons, self.update_buttons, self.uninstall_buttons = {}, {}, {}  # provider id -> its button
        self.custom_edit_buttons, self.custom_remove_buttons = {}, {}
        self.hide_buttons, self.restore_buttons = {}, {}
        middle = QtCore.Qt.AlignmentFlag.AlignVCenter
        for row in rows:
            provider_id = row["id"]
            card, top, details = self._card(row["name"], AVATAR_COLORS.get(provider_id, CUSTOM_COLOR))
            if row["ready"]:
                top.addWidget(self._label(translate("MaxFCAgent", "Ready"), "ready"), 0, middle)
            removed = row.get("hidden", False)
            if row["installable"] or removed:
                top.addWidget(self._label(row["state"], "missing"), 0, middle)
            else:
                details.addWidget(self._label(row["state"], "detail"))
            top.addStretch(1)
            if removed:
                self.restore_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Add back"), self._on_restore, provider_id)
            elif provider_id in providers.PREF_WEB:
                box = self.web_boxes[provider_id] = settings_widgets.Switch(translate("MaxFCAgent", "Web"))
                box.setAccessibleName("%s: %s" % (row["name"], translate("MaxFCAgent", "Web")))
                box.setChecked(self._webs.get(provider_id, providers.web_enabled(provider_id)))
                top.addWidget(box)
            elif not row.get("custom"):  # the note below says it of those
                details.addWidget(self._label(translate("MaxFCAgent", "The web cannot be turned off here"), "detail"))
            if row["installable"]:
                self.install_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Install…"), self._on_install, provider_id)
            if row["installed"]:
                self.update_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Update…"), self._on_update, provider_id)
                self.uninstall_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Uninstall"), self._on_uninstall, provider_id, "danger")
            elif row["ready"] and not row.get("custom"):
                self.hide_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Remove"), self._on_hide, provider_id, "danger")
            if row.get("custom"):
                self.custom_edit_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Edit…"), self._on_edit_custom, provider_id)
                self.custom_remove_buttons[provider_id] = self._button(
                    top, translate("MaxFCAgent", "Remove"), self._on_remove_custom, provider_id, "danger")
            cards.addWidget(card)
        self._agents_layout.insertWidget(0, self._agents)

    def set_apis(self, rows):
        """Show ``rows`` in the API tab, as ``set_agents`` does in its own."""
        if rows == self._api_rows:
            return
        self._api_rows = rows
        if self._apis is not None:
            self._apis.hide()
            self._apis.deleteLater()
        self._apis, cards = self._page()
        self.edit_buttons, self.remove_buttons = {}, {}  # provider id -> its button
        for row in rows:
            card, top, details = self._card(row["name"], API_COLOR)
            # The end of a server is its domain, whose owner gets the key: a long start must not hide it
            server = self._label(elided(row["server"], API_TEXT_LENGTH, True), "detail")
            server.setToolTip("<p>%s</p>" % html.escape(row["server"]))
            details.addWidget(server)
            if row["models"]:
                details.addWidget(self._label(row["models"], "detail"))
            top.addStretch(1)
            self.edit_buttons[row["id"]] = self._button(
                top, translate("MaxFCAgent", "Edit…"), self._on_edit_api, row["id"])
            self.remove_buttons[row["id"]] = self._button(
                top, translate("MaxFCAgent", "Remove"), self._on_remove_api, row["id"], "danger")
            cards.addWidget(card)
        if not rows:
            empty = self._label(translate("MaxFCAgent", "No providers yet"), "empty")
            empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            cards.addWidget(empty)
        self._api_layout.insertWidget(1, self._apis)  # below the note

    # Theme

    def _apply_theme(self):
        t = settings_widgets.tokens()
        qss = stylesheet(t)
        if qss == self._body.styleSheet():
            return
        self._body.setStyleSheet(qss)
        for show, icon, size in self._icons:
            show(settings_widgets.pixmap(icon, t["text"], size, self.devicePixelRatioF()))

    def changeEvent(self, event):  # noqa: N802
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.StyleChange):
            self._apply_theme()
        super().changeEvent(event)

    def _save(self):
        self.folders_page.saveSettings()
        self._keep_webs()
        for provider_id, enabled in self._webs.items():
            if enabled != providers.web_enabled(provider_id):
                providers.save_web(provider_id, enabled)
        self.accept()
