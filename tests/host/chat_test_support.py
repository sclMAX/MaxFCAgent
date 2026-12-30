"""Shared chat test helpers. Test modules import this next to them, however the suite is invoked."""

import sys
import threading
import types
from unittest import mock

from test_theme import DARK

import freecad.maxfcagent.chat
from freecad.maxfcagent.chat import theme
from freecad.maxfcagent.chat.keyring_store import KEYRING, KeyStoreError, url_origin


def fake_settings_widgets(case, switch=None, delegate=None):
    """Put a stub of chat/settings_widgets.py, which paints with Qt, in its place until test ``case`` ends:
    ``switch`` and ``delegate`` are two of its classes; the others are the stubs of the Qt ones they extend."""
    widgets = getattr(sys.modules.get("PySide"), "QtWidgets", None)
    module = types.SimpleNamespace(Switch=switch, FolderDelegate=delegate, tokens=lambda: theme.tokens(DARK),
                                   pixmap=lambda name, color, size, ratio: (name, color, size),
                                   avatar=lambda letter, color, size, ratio: (letter, color),
                                   show_below=lambda popup, button: popup.show(),
                                   Combo=getattr(widgets, "QComboBox", None), Elided=getattr(widgets, "QLabel", None))
    for patch in (mock.patch.dict(sys.modules, {"freecad.maxfcagent.chat.settings_widgets": module}),
                  mock.patch.object(freecad.maxfcagent.chat, "settings_widgets", module, create=True)):
        patch.start()
        case.addCleanup(patch.stop)


class FakeKeyStore:
    """In the place of ``KeyStore``, with the keys in ``saved``: ``{id: (origin, key)}``. ``calls`` has
    ``(method, id, thread name)``; ``fail`` is the text of the KeyStoreError the next calls raise, ``note`` what
    ``save`` returns, and while ``open`` is not set the calls wait, as for the user at an unlock prompt."""

    def __init__(self):
        self.saved, self.calls, self.fail, self.note = {}, [], None, None
        self.open, self.waiting = threading.Event(), threading.Event()
        self.open.set()

    def __call__(self):
        return self

    def _called(self, name, provider_id):
        assert threading.current_thread() is not threading.main_thread(), "the GUI thread called the keyring"
        self.calls.append((name, provider_id, threading.current_thread().name))
        self.waiting.set()
        assert self.open.wait(20)
        if self.fail:
            raise KeyStoreError(self.fail)

    def save(self, provider_id, url, key):
        self._called("save", provider_id)
        self.saved[provider_id] = (url_origin(url), key)
        return self.note

    def read(self, provider_id, url):
        self._called("read", provider_id)
        origin, key = self.saved.get(provider_id, (None, None))
        return key if origin == url_origin(url) else None

    def where(self, provider_id, url):
        return None if self.read(provider_id, url) is None else KEYRING

    def delete(self, provider_id):
        self._called("delete", provider_id)
        self.saved.pop(provider_id, None)


class FakeProviders:
    """Stands in for freecad.maxfcagent.chat.providers: ``offered`` is what ``available()`` returns (or an
    exception it raises), ``saved_id`` the stored choice (None: the first offered, unless there is a custom
    one); ``save`` calls are recorded in ``saves``;
    ``web_off`` holds the ids whose web switch is off."""

    def __init__(self, offered, saved_id=None):
        self.offered = offered
        if saved_id is None:
            ids = [] if isinstance(offered, Exception) else [p["id"] for p in offered]
            saved_id = ids[0] if ids and "custom" not in ids else ""
        self.saved_id = saved_id
        self.saves = []
        self.picks = {}
        self.web_off = set()

    def available(self):
        if isinstance(self.offered, Exception):
            raise self.offered
        return [dict(p) for p in self.offered]

    def saved(self):
        return self.saved_id

    def save(self, provider_id):
        self.saves.append(provider_id)
        self.saved_id = provider_id

    def web_enabled(self, provider_id):
        return provider_id not in self.web_off

    def saved_picks(self, provider_id):
        return dict(self.picks.get(provider_id, {}))

    def save_pick(self, provider_id, config_id, value):
        self.picks.setdefault(provider_id, {})[config_id] = value


class FakeTurns:
    """Stands in for freecad.maxfcagent.turns, with its begin/end pairing rule."""

    class TurnError(Exception):
        pass

    def __init__(self):
        self.calls = []
        self.running = False
        self.undo_result = {"Unnamed": 3}
        self.undo_error = None

    def begin(self):
        if self.running:
            raise self.TurnError("a turn is already running; end it first")
        self.running = True
        self.calls.append("begin")

    def end(self):
        if not self.running:
            raise self.TurnError("no turn is running")
        self.running = False
        self.calls.append("end")
        return {}

    def undo_turn(self):
        self.calls.append("undo")
        if self.undo_error:
            raise self.TurnError(self.undo_error)
        return dict(self.undo_result)
