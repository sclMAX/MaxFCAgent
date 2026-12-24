# SPDX-License-Identifier: LGPL-3.0-only
"""What the user is told, and has to accept, before the chat first connects to a service (G1 of
odd/tasks/release-0.1.md): which one it is and every kind of data it gets. It is asked once per service, and again
when what is sent changes (``VERSION``). A model server on this computer sends nothing out, so it is not asked for.
Qt-free.
"""

import hashlib
import json

from ..i18n import translate
from . import providers, sandbox
from .api_client import ApiClient

PREF_CONSENTS = "Consents"  # JSON list of the ``_key`` of each service the user accepted
VERSION = 1  # raise it when ``question`` tells of a new kind of data
COMPANIES = {"claude": "Anthropic", "codex": "OpenAI", "gemini": "Google", "antigravity": "Google"}


def _key(provider):
    """What tells the service of ``provider``, one of ``providers.available()``, from the others; None on this computer.
    An API is its server, and a command of the user's is a digest of the whole command, which may hold a key."""
    if provider.get("kind") == "api":
        client = ApiClient(provider["url"])
        service = None if client.local else "api:" + client.server
    elif providers.is_custom(provider["id"]):
        service = "custom:" + hashlib.sha256(json.dumps(provider["argv"]).encode("utf-8")).hexdigest()
    else:
        service = provider["id"]
    return service and "%d:%s" % (VERSION, service)


def _given():
    import FreeCAD as App

    try:
        found = json.loads(App.ParamGet(providers.PREF_GROUP).GetString(PREF_CONSENTS, "") or "[]")
    except ValueError:  # an edited or damaged preference: ask again
        return []
    return found if isinstance(found, list) else []


def needed(provider):
    """Whether the user has still to accept what connecting to ``provider`` sends."""
    key = _key(provider)
    return key is not None and key not in _given()


def give(provider):
    """Remember that the user accepted it."""
    import FreeCAD as App

    if needed(provider):
        App.ParamGet(providers.PREF_GROUP).SetString(PREF_CONSENTS, json.dumps([*_given(), _key(provider)]))


def question(provider):
    """What the user is asked to accept, as plain text. On a system without a sandbox it says so; one turned off in the
    preferences is told at the start of each chat (``sandbox.prepare``)."""
    name = provider["name"]
    if provider.get("kind") == "api":
        who = translate("MaxFCAgent", "%s gets this at %s:") % (name, ApiClient(provider["url"]).server)
    elif providers.is_custom(provider["id"]):
        who = translate("MaxFCAgent", "%s, the program you added, gets this and may send it to its own service:") % name
    else:
        who = translate("MaxFCAgent", "%s, a service of %s, gets this:") % (name, COMPANIES[provider["id"]])
    alone = [] if provider.get("kind") == "api" or sandbox.exists() else [
        translate("MaxFCAgent", "Careful: there is no sandbox on this system, so the agent can write wherever your "
                                "user can."), ""]
    return "\n".join([
        who,
        "• " + translate("MaxFCAgent", "your messages, and the files and images you attach;"),
        "• " + translate("MaxFCAgent", "your selection, and the names, sizes and other data the tools read from your "
                                       "documents;"),
        "• " + translate("MaxFCAgent", "pictures of the 3D view or of a drawing, when the agent asks for one;"),
        "• " + translate("MaxFCAgent", "the paths of your document and of the folders the chat may use, the files the "
                                       "agent reads, and the errors of the tools."),
        "",
        *alone,
        translate("MaxFCAgent", "Check that its terms and your account allow this use. This is asked once for each "
                                "service."),
    ])
