# SPDX-License-Identifier: LGPL-3.0-only
"""The agents the user adds to the chat with a name and a command of their own: programs that speak ACP over standard
input and output. They are the JSON string ``CustomAgents`` in the addon's preference group. Before it there was one,
the ``AgentCommand`` string: it is still offered and listed, with the id "custom", and moves to the list when edited.

MaxFCAgent cannot limit their own tools: only the sandbox does. Qt-free.
"""

import json
import re
import shutil
import uuid

from ..i18n import translate
from . import agents, providers

PREF_CUSTOM = "CustomAgents"
NAME_LENGTH = 60  # characters
_ID = re.compile(r"custom(:[A-Za-z0-9._-]{1,64})?")


def _line(value):
    """``value`` as one line of text, or "" when it is not one."""
    value = value.strip() if isinstance(value, str) else ""
    return value if value.isprintable() else ""


def _items():
    """The list in the preference, whatever its items are; empty when it is no list."""
    import FreeCAD as App

    try:
        items = json.loads(App.ParamGet(providers.PREF_GROUP).GetString(PREF_CUSTOM, "") or "[]")
    except (ValueError, RecursionError):  # an edited or damaged preference: start over
        return []
    return items if isinstance(items, list) else []


def _entry(item):
    """``item`` as ``{"id", "name", "command"}``, or None when it is not valid."""
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not _ID.fullmatch(item["id"]):
        return None
    name, command = _line(item.get("name"))[:NAME_LENGTH].strip(), _line(item.get("command"))
    return {"id": item["id"], "name": name, "command": command} if name and command else None


def stored():
    """The valid agents of the list, without the one of ``AgentCommand``."""
    old = providers.read_agent_preference().strip()
    found = {}
    for entry in map(_entry, _items()):
        if entry and not (old and entry["id"] == "custom"):
            found.setdefault(entry["id"], entry)
    return list(found.values())


def entries():
    """Every custom agent, the one of ``AgentCommand`` first."""
    old = providers.read_agent_preference().strip()
    return [{"id": "custom", "name": translate("MaxFCAgent", "Custom"), "command": old}] * bool(old) + stored()


def new_id():
    return "custom:%s" % uuid.uuid4()


def _write(provider_id, entry):
    """Put ``entry``, or nothing for None, in the place of the one with ``provider_id``, or at the end. What is not
    valid stays as it is."""
    import FreeCAD as App

    kept, pending = [], [entry] if entry else []
    for item in _items():
        if isinstance(item, dict) and item.get("id") == provider_id:
            kept, pending = kept + pending, []
        else:
            kept.append(item)
    group = App.ParamGet(providers.PREF_GROUP)
    group.SetString(PREF_CUSTOM, json.dumps(kept + pending))
    if provider_id == "custom":
        group.SetString(providers.PREF_AGENT_COMMAND, "")


def save(entry, which=shutil.which):
    """Keep ``entry``, in the place of the one with its id if there is one. ChatError, with the text for the user, when
    something in it is not valid; nothing is saved then."""
    name, command = _line(entry["name"])[:NAME_LENGTH].strip(), _line(entry["command"])
    if entry["name"].strip() and not name:
        raise providers.ChatError(translate("MaxFCAgent", "The name has a character that cannot be shown."))
    if entry["command"].strip() and not command:
        raise providers.ChatError(translate("MaxFCAgent", "The command has a character that cannot be shown."))
    if not name:
        raise providers.ChatError(translate("MaxFCAgent", "Enter a name."))
    if not command:
        raise providers.ChatError(translate("MaxFCAgent", "Enter the command."))
    taken = [agent["name"] for agent in agents.CURATED]
    taken += [other["name"] for other in entries() if other["id"] != entry["id"]]
    if name.casefold() in [other.casefold() for other in taken]:
        raise providers.ChatError(translate("MaxFCAgent", "There is already an agent called %s.") % name)
    providers.custom_argv(command, which)
    _write(entry["id"], {"id": entry["id"], "name": name, "command": command})


def remove(provider_id):
    """Forget the agent, its saved picks and the saved choice of it."""
    _write(provider_id, None)
    providers.forget(provider_id)
