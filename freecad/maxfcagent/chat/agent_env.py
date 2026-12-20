# SPDX-License-Identifier: LGPL-3.0-only
"""The agent process's environment (S4b): an allowlist, so FreeCAD's own variables and unrelated secrets stay out.

Passes PATH, HOME, the locale, XDG_*, TERM and the proxies, plus the variables of the provider in use. A custom
command (or the agent command without providers) gets every provider's variables: which agent it runs is unknown.
Then the provider's fixed variables are set (S2b): codex-acp starts in its ``read-only`` mode.
"""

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
ALL_PROVIDER_PREFIXES = tuple(sorted({prefix for prefixes in PROVIDER_PREFIXES.values() for prefix in prefixes}))


def agent_environment(environ, provider_id):
    """The variables of ``environ`` the agent of ``provider_id`` gets, as a new dict. Names match case-sensitively;
    a provider id without its own prefixes ("custom", None) gets every provider's. The provider's fixed variables
    (``PROVIDER_FIXED``) are then set."""
    prefixes = COMMON_PREFIXES + PROVIDER_PREFIXES.get(provider_id, ALL_PROVIDER_PREFIXES)
    env = {name: value for name, value in environ.items() if name in COMMON_NAMES or name.startswith(prefixes)}
    env.update(PROVIDER_FIXED.get(provider_id, {}))
    return env
