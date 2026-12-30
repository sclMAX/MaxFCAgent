# SPDX-License-Identifier: LGPL-3.0-only
"""The chat's agent providers (Claude, Codex, Gemini, Antigravity, custom commands): their launch commands and
the saved choice. The providers reached through an API key (``api_providers``) are offered after them.

Only providers whose command resolves on this machine are offered. A curated agent (``agents.CURATED``) resolves
from PATH first, then from what MaxFCAgent installed in ``install_root()``, then (Claude only) from ``npx``; the
settings dialog (config_dialog) lists the others and can install them. The user's last choice is the
``Provider`` string in the addon's preference group; the ``AgentCommand`` string there is a custom command, and the
others are those of ``custom_agents``.
"""

import json
import os
import shlex
import shutil

from ..i18n import translate
from . import agents
from .api_client import ApiClient

PREF_GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
PREF_AGENT_COMMAND = "AgentCommand"
PREF_PROVIDER = "Provider"
# S9 (odd/tasks/agent-config.md): provider id -> the bool that keeps its web tools on, True when unset
PREF_WEB = {"claude": "WebClaude", "codex": "WebCodex", "gemini": "WebGemini"}
PREF_HIDDEN = "HiddenAgents"  # JSON list of the ids of the curated agents the user took out of the chat
PREF_PICKS = "ConfigPicks"  # JSON: provider id -> {config id: value}, the saved model and effort picks (S8)
# The session modes the chat may switch an agent to (S9b of security-followups; S1, S2 of followups-3): Codex stays
# read-only (its INITIAL_AGENT_MODE), Claude keeps the modes that never approve a call beyond its pre-approved tools.
ALLOWED_MODES = {"codex": ("read-only",), "claude": ("default", "plan", "dontAsk")}
DEFAULT_ADAPTER = "claude-agent-acp"
DEFAULT_PACKAGE = "@agentclientprotocol/claude-agent-acp@0.100.0"  # pinned (S4): npx runs this exact version
CODEX_ADAPTER = "codex-acp"
# Claude's own tools in a chat session (S2a): read and search files, and the web; no shell, no writes, no subagents.
# The MCP tools come on top: claude-agent-acp merges the session's mcpServers apart from this list.
CLAUDE_TOOLS = ("Read", "Glob", "Grep", "WebSearch", "WebFetch")
CLAUDE_WEB_TOOLS = ("WebSearch", "WebFetch")  # left out when Claude's web switch is off
# S10: approved without asking in the chat: only the MaxFCAgent MCP server's tools, whose files path_policy asks for. For
# its own tools (S7, odd/tasks/release-0.1.md) Claude decides: it reads in the session's folder and asks for the rest.
CLAUDE_PREAPPROVED = ("mcp__maxfcagent",)
ANTIGRAVITY_CLI = "agy"  # Antigravity's CLI; `agy acp` is its ACP stdio server


class ChatError(Exception):
    """The chat cannot start; the message says why and what to do."""


def read_agent_preference():
    """The user's agent launch command, or "" for the default."""
    import FreeCAD as App

    return App.ParamGet(PREF_GROUP).GetString(PREF_AGENT_COMMAND, "")


def saved():
    """The provider id the user chose last, or ""."""
    import FreeCAD as App

    return App.ParamGet(PREF_GROUP).GetString(PREF_PROVIDER, "")


def save(provider_id):
    """Remember ``provider_id`` as the user's choice."""
    import FreeCAD as App

    App.ParamGet(PREF_GROUP).SetString(PREF_PROVIDER, provider_id)


def web_enabled(provider_id):
    """The web switch of ``provider_id`` (S9): True also for a provider without one."""
    import FreeCAD as App

    return provider_id not in PREF_WEB or App.ParamGet(PREF_GROUP).GetBool(PREF_WEB[provider_id], True)


def save_web(provider_id, enabled):
    """Set the web switch of ``provider_id``, one of ``PREF_WEB``. It stays when the agent is uninstalled."""
    import FreeCAD as App

    App.ParamGet(PREF_GROUP).SetBool(PREF_WEB[provider_id], bool(enabled))


def hidden():
    """The ids of the curated agents the user took out of the chat."""
    import FreeCAD as App

    try:
        found = json.loads(App.ParamGet(PREF_GROUP).GetString(PREF_HIDDEN, "") or "[]")
    except ValueError:  # an edited or damaged preference: none
        return []
    return [item for item in found if isinstance(item, str)] if isinstance(found, list) else []


def set_hidden(provider_id, out):
    """Take a curated agent ``out`` of the chat, or offer it again."""
    import FreeCAD as App

    kept = [item for item in hidden() if item != provider_id]
    App.ParamGet(PREF_GROUP).SetString(PREF_HIDDEN, json.dumps(kept + [provider_id] * out))


def _all_picks():
    import FreeCAD as App

    try:
        picks = json.loads(App.ParamGet(PREF_GROUP).GetString(PREF_PICKS, "") or "{}")
    except ValueError:  # an edited or damaged preference: start over
        return {}
    return picks if isinstance(picks, dict) else {}


def saved_picks(provider_id):
    """The model and effort picks saved for ``provider_id``, as ``{config id: value}`` (S8)."""
    picks = _all_picks().get(provider_id)
    return dict(picks) if isinstance(picks, dict) else {}


def save_pick(provider_id, config_id, value):
    """Save ``value`` as the pick of config option ``config_id`` for ``provider_id`` (S8)."""
    import FreeCAD as App

    picks = _all_picks()
    if not isinstance(picks.get(provider_id), dict):
        picks[provider_id] = {}
    picks[provider_id][config_id] = value
    App.ParamGet(PREF_GROUP).SetString(PREF_PICKS, json.dumps(picks, sort_keys=True))


def forget(provider_id):
    """Drop the picks saved for ``provider_id``, and the saved choice when it is that one."""
    import FreeCAD as App

    picks = _all_picks()
    if picks.pop(provider_id, None) is not None:
        App.ParamGet(PREF_GROUP).SetString(PREF_PICKS, json.dumps(picks, sort_keys=True))
    if saved() == provider_id:
        save("")


def _split(command):
    """``command`` as argv. On Windows backslashes are path separators, not escapes, so a path such as
    ``"C:\\Program Files\\agent.exe"`` survives; as in Windows, only double quotes group words (also inside
    an argument), and ``'`` and ``#`` are ordinary characters."""
    if os.name != "nt":
        return shlex.split(command)
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.quotes = '"'
    lexer.commenters = ""
    return list(lexer)


def resolve_command(preference, which=shutil.which):
    """The agent's argv with an absolute program: the ``preference`` command, else the Claude adapter."""
    where = "%s/%s" % (PREF_GROUP, PREF_AGENT_COMMAND)
    if preference.strip():
        try:
            argv = _split(preference)
        except ValueError as exc:
            raise ChatError("Cannot parse the agent command preference %s: %s" % (where, exc)) from None
        program = which(argv[0])
        if program is None:
            raise ChatError("Cannot find the agent command %r set in the preference %s." % (argv[0], where))
        return [os.path.abspath(program), *argv[1:]]
    program = which(DEFAULT_ADAPTER)
    if program is not None:
        return [os.path.abspath(program)]
    npx = which("npx")
    if npx is not None:
        return [os.path.abspath(npx), "-y", DEFAULT_PACKAGE]
    raise ChatError("Cannot find the agent: neither %s nor npx is on PATH. Install it with \"npm install -g %s\" "
                    "or set the agent command in the preference %s." % (DEFAULT_ADAPTER, DEFAULT_PACKAGE, where))


def is_custom(provider_id):
    """Whether it is a command of the user's: the one of ``AgentCommand`` or one of ``custom_agents``."""
    return provider_id is not None and (provider_id == "custom" or provider_id.startswith("custom:"))


def custom_argv(command, which=shutil.which):
    """The argv of a command of ``custom_agents``, with an absolute program. ChatError, for the user, when it has none."""
    try:
        argv = _split(command)
    except ValueError as exc:
        raise ChatError(translate("MaxFCAgent", "The command cannot be read: %s") % exc) from None
    program = which(argv[0]) if argv else None
    if program is None:
        raise ChatError(translate("MaxFCAgent", "The program %s was not found.") % (argv[0] if argv else ""))
    return [os.path.abspath(program), *argv[1:]]


def _on_path(which, name, *args):
    program = which(name)
    if program is None:
        raise ChatError("Cannot find %s on PATH." % name)
    return [os.path.abspath(program), *args]


def install_root():
    """Where MaxFCAgent installs agents: ``<FreeCAD user data dir>/MaxFCAgent``."""
    import FreeCAD as App

    return os.path.join(App.getUserAppDataDir(), "MaxFCAgent")


def _installed(installed, agent_id, which):
    manifest = installed.get(agent_id)
    argv = agents.launch_argv(manifest, which) if manifest else None
    if argv is None:
        raise ChatError("%s is not installed." % agent_id)
    return argv


def _first(*resolvers):
    """The first resolver's argv that does not raise ChatError; else the last one's error."""
    for resolve in resolvers[:-1]:
        try:
            return resolve()
        except ChatError:
            pass
    return resolvers[-1]()


def _offered_apis(entries, taken):
    """``entries`` (``api_providers.entries()``) by name, with ``kind: "api"``. A name that repeats another one's,
    those ``taken`` by the agents included, is told apart by the server and, for the same server, by a number."""
    names = [name.casefold() for name in [*taken, *(entry["name"] for entry in entries)]]
    used, offered = set(), []
    for entry in sorted(entries, key=lambda entry: entry["name"].casefold()):
        name = entry["name"]
        if names.count(name.casefold()) > 1:
            name = "%s (%s)" % (name, ApiClient(entry["url"]).server)
        number, first = 1, name
        while name.casefold() in used:
            number += 1
            name = "%s %d" % (first, number)
        used.add(name.casefold())
        offered.append(dict(entry, name=name, kind="api"))
    return offered


def available_providers(custom_command, which=shutil.which, installed=None, apis=(), customs=(), hidden=()):
    """The offered providers, in order, as ``{"id", "name", "argv"}``: ``claude``, ``codex``, ``gemini``, ``antigravity``
    and, when ``custom_command`` is not blank, ``custom``; then ``customs``, which are ``custom_agents.stored()``;
    each only when its command resolves. Then ``apis``, which are ``api_providers.entries()``, as ``_offered_apis``
    gives them. ``installed`` is ``agents.installed()`` and ``hidden`` the ids not to offer. Raises ChatError when
    there is none: the custom command's problem if one is set, else where to add an agent."""
    installed = installed or {}

    def mine(agent_id):
        return lambda: _installed(installed, agent_id, which)

    candidates = [("claude", "Claude", lambda: _first(lambda: _on_path(which, DEFAULT_ADAPTER), mine("claude-acp"),
                                                      lambda: resolve_command("", which))),
                  ("codex", "Codex", lambda: _first(lambda: _on_path(which, CODEX_ADAPTER), mine("codex-acp"))),
                  ("gemini", "Gemini", mine("gemini")),
                  ("antigravity", "Antigravity", lambda: _first(lambda: _on_path(which, ANTIGRAVITY_CLI, "acp"),
                                                                mine("antigravity-acp")))]
    if custom_command.strip():
        candidates.append(("custom", translate("MaxFCAgent", "Custom"), lambda: resolve_command(custom_command, which)))
    candidates += [(entry["id"], entry["name"], lambda command=entry["command"]: custom_argv(command, which))
                   for entry in customs]
    offered, problems = [], {}
    for provider_id, name, resolve in candidates:
        try:
            if provider_id not in hidden:
                offered.append({"id": provider_id, "name": name, "argv": resolve()})
        except ChatError as exc:
            problems[provider_id] = exc
    offered += _offered_apis(apis, [provider["name"] for provider in offered])
    if not offered:
        raise problems.get("custom") or ChatError(translate(
            "MaxFCAgent", "There is no agent to use. Add one in the chat's settings (⚙)."))
    return offered


def available(which=shutil.which):
    """``available_providers`` with the ``AgentCommand`` preference as the custom command, the agents MaxFCAgent
    installed, those of ``custom_agents`` and the providers of the ``ApiProviders`` preference."""
    from . import api_providers, custom_agents  # which use this module

    return available_providers(read_agent_preference(), which, agents.installed(install_root()),
                               api_providers.entries(), custom_agents.stored(), hidden())


def session_meta(provider_id, web=True):
    """The ``session/new`` ``_meta`` of ``provider_id``, or None. Claude (S2, S2a): claude-agent-acp spreads
    ``_meta.claudeCode.options`` into its SDK options; ``tools`` lists the built-in tools it keeps, and empty
    ``settingSources`` keep the user's and the project's settings (hooks, permission rules, MCP servers) from adding
    any back. S10: claude-agent-acp reads the user's ``permissions.defaultMode`` itself, so
    ``allowDangerouslySkipPermissions`` false keeps a ``bypassPermissions`` there from approving every call;
    ``strictMcpConfig`` and ``disableClaudeAiConnectors`` load only the session's MCP servers (no claude.ai
    connectors); ``allowedTools`` pre-approves ``CLAUDE_PREAPPROVED``. S9: without ``web`` the web tools are not
    in ``tools``. No other provider takes anything here: Codex starts read-only through its environment (agent_env),
    the web of Codex and Gemini is switched off in web_switch, and the rest rely on the sandbox."""
    if provider_id == "claude":
        left_out = () if web else CLAUDE_WEB_TOOLS
        return {"claudeCode": {"options": {
            "tools": [tool for tool in CLAUDE_TOOLS if tool not in left_out], "settingSources": [],
            "allowDangerouslySkipPermissions": False, "strictMcpConfig": True,
            "settings": {"disableClaudeAiConnectors": True},
            "allowedTools": list(CLAUDE_PREAPPROVED)}}}
    return None


def choose_provider(offered, saved_id):
    """The provider to use: ``saved_id`` when offered, else ``custom``, which the user set, when offered. Else None: the
    user has to pick one, no service is picked for them."""
    ids = [p["id"] for p in offered]
    if saved_id in ids:
        return saved_id
    return "custom" if "custom" in ids else None
