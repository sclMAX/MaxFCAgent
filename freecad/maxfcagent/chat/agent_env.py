# SPDX-License-Identifier: LGPL-3.0-only
"""The agent process's environment (S4b): an allowlist, so FreeCAD's own variables and unrelated secrets stay out.

Passes PATH, HOME, the locale, XDG_*, TERM and the proxies, plus the variables of the provider in use. A custom
command (or the agent command without providers) gets every provider's variables: which agent it runs is unknown.
Then the provider's fixed variables are set (S2b): codex-acp starts in its ``read-only`` mode.
On Windows the system's own variables also pass, and names match case-insensitively (S8a).
"""

import json
import os

COMMON_NAMES = frozenset(("PATH", "HOME", "LANG", "LANGUAGE", "TERM") + tuple(
    name for proxy in ("http_proxy", "https_proxy", "no_proxy", "all_proxy") for name in (proxy, proxy.upper())))
COMMON_PREFIXES = ("LC_", "XDG_")
PROVIDER_PREFIXES = {
    "claude": ("ANTHROPIC_", "CLAUDE_"),
    "codex": ("OPENAI_", "CODEX_"),
    "gemini": ("GEMINI_", "GOOGLE_"),
    "antigravity": ("GOOGLE_", "ANTIGRAVITY_"),
}
# Set for the provider whatever the environment holds; codex-acp reads INITIAL_AGENT_MODE (its README).
PROVIDER_FIXED = {"codex": {"INITIAL_AGENT_MODE": "read-only"}}
# Windows' own variables, without which programs there do not start or find their folders.
WINDOWS_NAMES = frozenset(("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP",
                           "TMP", "COMSPEC", "PATHEXT", "PROGRAMDATA"))
WINDOWS_PREFIXES = ("PROGRAMFILES",)
ALL_PROVIDER_PREFIXES = tuple(sorted({prefix for prefixes in PROVIDER_PREFIXES.values() for prefix in prefixes}))


def codex_config(inherited, **settings):
    """``(text, lost)``: the CODEX_CONFIG for codex-acp, which merges it into the session's configuration: ``inherited``
    with ``settings`` and without the apps of the user's ChatGPT account, which reach beyond FreeCAD and the web switch.
    ``lost``: what it held is not a JSON object, with which codex-acp would not start or would keep the apps."""
    try:
        config = json.loads(inherited) if inherited else {}  # codex-acp takes an empty one as none
    except (ValueError, RecursionError):
        config = None
    lost = not isinstance(config, dict)
    config = {} if lost else config
    features = config.get("features")
    config["features"] = dict(features if isinstance(features, dict) else {}, apps=False)
    return json.dumps(dict(config, **settings)), lost


def agent_environment(environ, provider_id, *, windows=None):
    """The variables of ``environ`` the agent of ``provider_id`` gets, as a new dict. Names match case-sensitively,
    except on Windows (``windows``, by default whether this is Windows), where its own variables pass too; a provider
    id without its own prefixes ("custom", None) gets every provider's. The provider's fixed variables
    (``PROVIDER_FIXED``) are then set, and Codex's ``codex_config``."""
    if windows is None:
        windows = os.name == "nt"
    names, prefixes = COMMON_NAMES, COMMON_PREFIXES + PROVIDER_PREFIXES.get(provider_id, ALL_PROVIDER_PREFIXES)
    if windows:
        names, prefixes = names | WINDOWS_NAMES, prefixes + WINDOWS_PREFIXES

    def passes(name):
        key = name.upper() if windows else name
        return key in names or key.startswith(prefixes)

    env = {name: value for name, value in environ.items() if passes(name)}
    env.update(PROVIDER_FIXED.get(provider_id, {}))
    if provider_id == "codex":
        env["CODEX_CONFIG"], _ = codex_config(env.get("CODEX_CONFIG"))
    return env
