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
_ID = re.compile(r"api:[A-Za-z0-9._-]{1,64}")


class Preset(NamedTuple):
    name: str
    url: str
    models_url: str | None = None  # of the model list when it is not ``<url>/models``


OPENCODE_GO = Preset("OpenCode Go", "https://opencode.ai/inference/go/openai/v1",
                     "https://opencode.ai/inference/go/v1/models")
PRESETS = (Preset("DeepSeek", "https://api.deepseek.com"), Preset("NaN", "https://api.nan.builders/v1"), OPENCODE_GO,
           Preset("OpenRouter", "https://openrouter.ai/api/v1"), Preset("Ollama", "http://localhost:11434/v1"))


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
    name, url = _line(name), _line(url)
    if not name:
        raise ApiError(translate("MaxFCAgent", "Enter a name."))
    ApiClient(url)
    models = [model for model in map(_line, models if isinstance(models, list) else ()) if model]
    if not models:
        raise ApiError(translate("MaxFCAgent", "Enter at least one model."))
    return {"id": provider_id, "name": name, "url": url, "models": list(dict.fromkeys(models)),
            "images": entry.get("images") is True}


def entries():
    """The valid entries of the preference, which may have been edited by hand or damaged."""
    import FreeCAD as App

    try:
        items = json.loads(App.ParamGet(providers.PREF_GROUP).GetString(PREF_APIS, "") or "[]")
    except (ValueError, RecursionError):
        return []
    found = {}
    for item in items if isinstance(items, list) else ():
        try:
            entry = checked(item)
        except ApiError:
            continue
        found.setdefault(entry["id"], entry)
    return list(found.values())


def _write(items):
    import FreeCAD as App

    App.ParamGet(providers.PREF_GROUP).SetString(PREF_APIS, json.dumps(items))


def new_id():
    return "api:%s" % uuid.uuid4()


def put(entry, new):
    """Keep ``entry``: a ``new`` one, or in the place of the one with its id. False when that one was removed."""
    entry, items = checked(entry), entries()
    if not new and entry["id"] not in [item["id"] for item in items]:
        return False
    _write([*items, entry] if new else [entry if item["id"] == entry["id"] else item for item in items])
    return True


def remove(provider_id):
    """Forget the entry, its saved picks and the saved choice of it. Its key is for ``KEYS.delete``."""
    _write([item for item in entries() if item["id"] != provider_id])
    providers.forget(provider_id)


# The keys


class Keys:
    """The key of each provider, read from the keyring once and then kept in memory until a save, a delete or
    ``forget``. The calls block, also while another one waits for the user to unlock the keyring."""

    def __init__(self, make_store=KeyStore):
        # By server too: a chat goes on with the old one after its provider was moved to another server
        self._make_store, self._held = make_store, {}  # {(provider id, origin): _SessionKey}
        self._lock = threading.Lock()  # else a read under way could keep the key that a save has just replaced

    def read(self, provider_id, url):
        """The key saved for the server of ``url``, or None. Raises KeyStoreError."""
        origin = url_origin(url)
        with self._lock:
            held = self._held.get((provider_id, origin))
            if held is not None:
                return held.key
            key = self._make_store().read(provider_id, url)
            if key is not None:
                self._held[provider_id, origin] = _SessionKey(origin, key)
            return key

    def where(self, provider_id, url):
        """``KeyStore.where``."""
        with self._lock:
            return self._make_store().where(provider_id, url)

    def save(self, provider_id, url, key):
        """``KeyStore.save``."""
        with self._lock:
            self.forget(provider_id, url)
            return self._make_store().save(provider_id, url, key)

    def delete(self, provider_id):
        """``KeyStore.delete``."""
        with self._lock:
            self._held = {held: key for held, key in self._held.items() if held[0] != provider_id}
            self._make_store().delete(provider_id)

    def forget(self, provider_id, url):
        """Read the key for the server of ``url`` again next time, when that server refused it for example."""
        self._held.pop((provider_id, url_origin(url)), None)


KEYS = Keys()


# The agent of a chat


class KeyedClient:
    """The ``ApiClient`` of one chat with ``entry``, whose key it takes at each request, on that request's thread: the
    ``typed`` one or that of ``keys``. ApiError for a bad address."""

    def __init__(self, entry, keys, typed=None):
        self._id, self._name, self._url, self._keys = entry["id"], entry["name"], entry["url"], keys
        self._client = ApiClient(self._url, typed)  # that of the last request
        # OpenCode Go asks for an id for each conversation
        self._headers = {"x-opencode-session": uuid.uuid4().hex} if same_server(self._url, OPENCODE_GO.url) else None
        self._typed = typed and _SessionKey(url_origin(self._url), typed)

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
            raise ApiError(problem or translate(
                "MaxFCAgent", "There is no API key for %s. Enter it in the chat's settings (⚙), on the API tab.")
                % self._name)
        self._client = ApiClient(self._url, key, self._headers)
        try:
            return self._client.chat(body, on_text, cancel)
        except ApiError as exc:
            if exc.status == 401:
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
        """``(key or None, why the keyring did not give it or None)``. A cancel leaves the read behind at the unlock
        prompt; a key it still gets is kept for the next request."""
        if self._typed:
            return self._typed.key, None
        done, outcome = threading.Event(), []

        def read():
            try:
                outcome.append((self._keys.read(self._id, self._url), None))
            except KeyStoreError as exc:
                outcome.append((None, str(exc)))
            except Exception as exc:  # whatever it is, the caller is waiting
                outcome.append(exc)
            done.set()

        cancel._interrupts(done.set)
        threading.Thread(target=read, name="MaxFCAgent API key", daemon=True).start()
        done.wait()
        cancel._interrupts(None)
        if cancel.cancelled:
            return None, None
        if isinstance(outcome[0], Exception):
            raise outcome[0]
        return outcome[0]


def make_agent(provider, listener):
    """The controller's ``make_api_agent``: the agent of a new chat with ``provider``, an entry."""
    tools, run_tool = agent_tools(provider["images"])
    return ApiAgent(KeyedClient(provider, KEYS), provider["models"][0], tools, run_tool, listener,
                    models=provider["models"], images=provider["images"])
