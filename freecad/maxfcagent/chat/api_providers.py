# SPDX-License-Identifier: LGPL-3.0-only
"""The providers reached through an API key (S7, S8 of odd/tasks/agent-config.md), without Qt: the ``ApiProviders``
preference, their keys while FreeCAD runs, and the agent of a chat with one.

The preference is a JSON list of ``{"id": "api:<uuid>", "name", "url", "models", "images"}``, the first model being the
default. It never holds a key: keys are in the system keyring (``keyring_store``), which may ask the user to unlock it,
so ``Keys`` and the requests of ``KeyedClient`` are for a worker thread. The rest is for FreeCAD's main thread.
"""

import json
import re
import threading
import uuid
from typing import NamedTuple

from ..i18n import translate
from . import providers
from .api_agent import ApiAgent
from .api_client import Answer, ApiClient, ApiError
from .api_tools import agent_tools
from .keyring_store import KeyStore, KeyStoreError, _SessionKey, url_origin

PREF_APIS = "ApiProviders"
PREF_DAMAGED = "ApiProvidersDamaged"  # a copy of the first text of PREF_APIS that was no list, for the user
PREF_REMOVALS = "ApiKeysToRemove"  # JSON list of the ids whose key the keyring has not answered to have removed
NAME_LENGTH, URL_LENGTH, MODEL_LENGTH = 60, 500, 200  # characters
_ID = re.compile(r"api:[A-Za-z0-9._-]{1,64}")


class Preset(NamedTuple):
    name: str
    url: str
    models_url: str | None = None  # of the model list when it is not ``<url>/models``


OPENCODE_GO = Preset("OpenCode Go", "https://opencode.ai/inference/go/openai/v1",
                     "https://opencode.ai/inference/go/v1/models")
PRESETS = (Preset("DeepSeek", "https://api.deepseek.com"), Preset("NaN", "https://api.nan.builders/v1"), OPENCODE_GO,
           Preset("OpenRouter", "https://openrouter.ai/api/v1"), Preset("Ollama", "http://localhost:11434/v1"))


# The servers that document PDF files in Chat Completions (a ``file`` part with ``file_data``), as ``url_origin`` gives
# them: https://openrouter.ai/docs/guides/overview/multimodal/pdfs, for any of its models, and
# https://developers.openai.com/api/docs/guides/file-inputs
PDF_SERVERS = ("https://openrouter.ai:443", "https://api.openai.com:443")


def preset_of(url):
    """The preset with the address ``url``, or None."""
    return next((preset for preset in PRESETS if preset.url == url.strip().rstrip("/")), None)


def needs_key(url):
    """A server on this computer (Ollama...) may work without a key; any other has to know who asks."""
    return not ApiClient(url).local


def same_server(url, other):
    """Whether a key saved for ``other`` may go to ``url``."""
    return url_origin(url) == url_origin(other)


# The preference


def _line(value):
    """``value`` as one line of text to show, or "" when it is not one."""
    value = value.strip() if isinstance(value, str) else ""
    return value if value.isprintable() else ""


def checked(entry):
    """``entry`` as it is kept. ApiError, with the text for the user, when it is not a valid one."""
    entry = entry if isinstance(entry, dict) else {}
    provider_id, name, url, models = (entry.get(field) for field in ("id", "name", "url", "models"))
    if not isinstance(provider_id, str) or not _ID.fullmatch(provider_id):
        raise ApiError("invalid provider id")  # only in a preference edited by hand: not shown
    name, url = _line(name)[:NAME_LENGTH].strip(), _line(url)
    if not name:
        raise ApiError(translate("MaxFCAgent", "Enter a name."))
    if len(url) > URL_LENGTH:
        raise ApiError(translate("MaxFCAgent", "The address can have at most %d characters.") % URL_LENGTH)
    ApiClient(url)
    models = [model for model in map(_line, models if isinstance(models, list) else ()) if model]
    if not models:
        raise ApiError(translate("MaxFCAgent", "Enter at least one model."))
    if any(len(model) > MODEL_LENGTH for model in models):
        raise ApiError(translate("MaxFCAgent", "A model name can have at most %d characters.") % MODEL_LENGTH)
    return {"id": provider_id, "name": name, "url": url, "models": list(dict.fromkeys(models)),
            "images": entry.get("images") is True}


def _short_models(item):
    """``item`` without the model names that are too long: one of them does not take the provider away."""
    models = item.get("models") if isinstance(item, dict) else None
    if not isinstance(models, list):
        return item
    return dict(item, models=[model for model in models if len(_line(model)) <= MODEL_LENGTH])


def _stored():
    """The preference, which may have been edited by hand or damaged: ``(its text, [(entry or None, item)])``, None
    for an item that is not valid. The list is None when the text is no list."""
    import FreeCAD as App

    text = App.ParamGet(providers.PREF_GROUP).GetString(PREF_APIS, "")
    try:
        items = json.loads(text or "[]")
        json.dumps(items)  # it has to be written again
    except (ValueError, RecursionError):
        items = None
    if not isinstance(items, list):
        return text, None
    stored = []
    for item in items:
        try:
            stored.append((checked(_short_models(item)), item))
        except ApiError:
            stored.append((None, item))
    return text, stored


def entries():
    """The valid entries of the preference."""
    found = {}
    for entry, _ in _stored()[1] or ():
        if entry:
            found.setdefault(entry["id"], entry)
    return list(found.values())


def _write(provider_id, entry):
    """Put ``entry``, or nothing for None, in the place of the one with ``provider_id``, or at the end. What cannot be
    read stays as it is."""
    import FreeCAD as App

    group, (text, stored) = App.ParamGet(providers.PREF_GROUP), _stored()
    if stored is None and not group.GetString(PREF_DAMAGED, ""):
        group.SetString(PREF_DAMAGED, text)
    kept, pending = [], [entry] if entry else []
    for found, item in stored or ():
        if found and found["id"] == provider_id:
            kept, pending = kept + pending, []
        else:
            kept.append(found or item)
    group.SetString(PREF_APIS, json.dumps(kept + pending))


def new_id():
    return "api:%s" % uuid.uuid4()


def put(entry, new):
    """Keep ``entry``: a ``new`` one, or in the place of the one with its id. False when that one was removed."""
    entry = checked(entry)
    if not new and entry["id"] not in [item["id"] for item in entries()]:
        return False
    _write(entry["id"], entry)
    return True


def remove(provider_id):
    """Forget the entry, its saved picks and the saved choice of it. Its key is for ``KEYS.delete``."""
    _write(provider_id, None)
    providers.forget(provider_id)


def _removals():
    import FreeCAD as App

    try:
        found = json.loads(App.ParamGet(providers.PREF_GROUP).GetString(PREF_REMOVALS, "") or "[]")
    except (ValueError, RecursionError):
        return []
    return [item for item in found if isinstance(item, str) and _ID.fullmatch(item)] if isinstance(found, list) else []


def set_removal(provider_id, pending):
    """Remember that the key of a removed provider is still to be deleted, or that the keyring has answered."""
    import FreeCAD as App

    kept = [item for item in _removals() if item != provider_id]
    App.ParamGet(providers.PREF_GROUP).SetString(PREF_REMOVALS, json.dumps(kept + [provider_id] * pending))


def pending_removals():
    """The ids of ``set_removal`` still pending, without a provider that is back (the preference edited by hand)."""
    offered = [entry["id"] for entry in entries()]
    return [provider_id for provider_id in _removals() if provider_id not in offered]


# The keys


class Keys:
    """The key of each provider, read from the keyring once and then kept in memory until a save, a delete or
    ``forget``. The calls block, also while another one waits for the user to unlock the keyring, except ``version``,
    ``edited``, ``saved_for``, ``forget`` and the ``read`` of a key in memory."""

    def __init__(self, make_store=KeyStore):
        self._make_store = make_store
        self._keyring = threading.Lock()  # one call at a time; held for as long as an unlock prompt is open
        self._state = threading.Lock()  # for the three below, only for a moment
        # By server too: a chat goes on with the old one after its provider was moved to another server
        self._held = {}  # {(provider id, origin): _SessionKey}
        self._versions = {}  # {provider id: how many times its key was saved, deleted or forgotten, or it was edited}
        self._saved_for = {}  # {provider id: the origin of the last key saved}

    def version(self, provider_id):
        """Changes when what ``read`` gave before, a key or none, may no longer be true."""
        with self._state:
            return self._versions.get(provider_id, 0)

    def _held_key(self, provider_id, origin):
        with self._state:
            held = self._held.get((provider_id, origin))
            return None if held is None else held.key

    def read(self, provider_id, url):
        """The key saved for the server of ``url``, or None. Raises KeyStoreError."""
        origin = url_origin(url)
        key = self._held_key(provider_id, origin)
        if key is not None:
            return key
        with self._keyring:
            key = self._held_key(provider_id, origin)  # another call may have read it meanwhile
            if key is not None:
                return key
            version = self.version(provider_id)
            key = self._make_store().read(provider_id, url)
            with self._state:
                if key is not None and self._versions.get(provider_id, 0) == version:
                    self._held[provider_id, origin] = _SessionKey(origin, key)
            return key

    def where(self, provider_id, url):
        """``KeyStore.where``."""
        with self._keyring:
            return self._make_store().where(provider_id, url)

    def save(self, provider_id, url, key):
        """``KeyStore.save``."""
        with self._keyring:
            note = self._make_store().save(provider_id, url, key)  # when it raises nothing has changed
            with self._state:
                self._saved_for[provider_id] = url_origin(url)
            self.forget(provider_id, url)
            return note

    def saved_for(self, provider_id):
        """The origin of the last key saved since FreeCAD started, or None."""
        with self._state:
            return self._saved_for.get(provider_id)

    def delete(self, provider_id):
        """``KeyStore.delete``."""
        with self._keyring:
            try:
                self._make_store().delete(provider_id)
            finally:
                self._drop(lambda held: held[0] == provider_id, provider_id)

    def edited(self, provider_id):
        """Let a chat that found no key, or whose keyring failed, look again. A key in memory stays."""
        self._drop(lambda held: False, provider_id)

    def forget(self, provider_id, url):
        """Read the key for the server of ``url`` again next time: that server refused it, or another was saved."""
        origin = url_origin(url)
        self._drop(lambda held: held == (provider_id, origin), provider_id)

    def _drop(self, chosen, provider_id):
        with self._state:
            self._held = {held: key for held, key in self._held.items() if not chosen(held)}
            self._versions[provider_id] = self._versions.get(provider_id, 0) + 1


KEYS = Keys()


# The agent of a chat


class _Lookup:
    """What the keyring gave a chat, on a thread of its own: ``key`` (a _SessionKey) or None, and why not, if the
    keyring said."""

    def __init__(self, keys, provider_id, url):
        self.version = keys.version(provider_id)
        self.key = self.problem = None
        self.done, self.wake = False, threading.Event()  # wake: it is done, or the one who waits was cancelled
        threading.Thread(target=self._run, args=(keys, provider_id, url), name="MaxFCAgent API key",
                         daemon=True).start()

    def _run(self, keys, provider_id, url):
        try:
            key = keys.read(provider_id, url)
            self.key = key and _SessionKey(url_origin(url), key)
        except KeyStoreError as exc:
            self.problem = str(exc)
        except Exception as exc:  # whatever it is, the caller is waiting
            self.problem = "%s: %s" % (type(exc).__name__, exc)
        self.done = True
        self.wake.set()

    def wait(self, cancel):
        """Until it is done or ``cancel``."""
        self.wake.clear()
        if not self.done:  # looked at after the clear, so that its end is not missed
            cancel._interrupts(self.wake.set)
            self.wake.wait()
            cancel._interrupts(None)


class KeyedClient:
    """The ``ApiClient`` of one chat with ``entry``, whose key it takes at each request, on that request's thread: the
    ``typed`` one or that of ``keys``. The keyring is asked once in a chat, also when it has no key, and again only when
    the key was saved or the provider edited since, when the server refused the key or, for a server that needs one,
    when the keyring failed: that ended the turn, so it is asked once for each message. ApiError for a bad address."""

    def __init__(self, entry, keys, typed=None):
        self._id, self._name, self._url, self._keys = entry["id"], entry["name"], entry["url"], keys
        self._client = ApiClient(self._url, typed)  # that of the last request
        # OpenCode Go asks for an id for each conversation
        self._headers = {"x-opencode-session": uuid.uuid4().hex} if same_server(self._url, OPENCODE_GO.url) else None
        self._typed = typed and _SessionKey(url_origin(self._url), typed)
        self._lookup = None  # the last _Lookup
        self._saved_for = keys.saved_for(self._id)  # when the chat began: another one later is a move

    @property
    def server(self):
        return self._client.server

    def shown(self, text):
        return self._client.shown(text)

    def chat(self, body, on_text, cancel):
        """``ApiClient.chat``. A key that is missing for a server that needs one is an ApiError."""
        key, problem = self._key(cancel)
        if cancel.cancelled:
            return Answer({"role": "assistant", "content": ""}, None, None, True)
        if key is None and not self._client.local:
            if problem:
                raise ApiError(problem + "\n" + translate("MaxFCAgent", "Your next message asks the keyring again."))
            if self._keys.saved_for(self._id) not in (self._saved_for, url_origin(self._url)):
                raise ApiError(translate("MaxFCAgent", "%s was edited and now uses another server. Start a New chat to "
                                                       "use it.") % self._name)
            raise ApiError(translate("MaxFCAgent", "There is no API key for %s. Enter it in the chat's settings (⚙), on "
                                                   "the API tab.") % self._name)
        self._client = ApiClient(self._url, key, self._headers)
        try:
            return self._client.chat(body, on_text, cancel)
        except ApiError as exc:
            if exc.status == 401 and key is not None:
                self._keys.forget(self._id, self._url)
            raise

    def models(self, cancel):
        """The provider's models in alphabetical order, or None when cancelled. Without a key the server decides:
        some lists are public."""
        key, _ = self._key(cancel)
        preset = preset_of(self._url)
        models = ApiClient(self._url, key, self._headers).models(cancel, preset and preset.models_url)
        return models and sorted({_line(model) for model in models} - {""}, key=lambda model: (model.casefold(), model))

    def _key(self, cancel):
        """``(key or None, why the keyring did not give it or None)``. A cancel leaves the look-up behind at the unlock
        prompt, and the next request takes its result; a server on this computer does not wait for it again."""
        if self._typed:
            return self._typed.key, None
        lookup = self._lookup
        failed = lookup is not None and lookup.done and lookup.problem and not self._client.local
        if lookup is None or failed or lookup.version != self._keys.version(self._id):
            lookup = self._lookup = _Lookup(self._keys, self._id, self._url)
        elif self._client.local and not lookup.done:
            return None, None
        lookup.wait(cancel)
        return lookup.key and lookup.key.key, lookup.problem


def make_agent(provider, listener):
    """The controller's ``make_api_agent``: the agent of a new chat with ``provider``, an entry."""
    tools, run_tool = agent_tools(provider["images"])
    return ApiAgent(KeyedClient(provider, KEYS), provider["models"][0], tools, run_tool, listener,
                    models=provider["models"], images=provider["images"],
                    pdfs=url_origin(provider["url"]) in PDF_SERVERS)
