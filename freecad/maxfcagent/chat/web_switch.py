# SPDX-License-Identifier: LGPL-3.0-only
"""How a chat starts an agent whose web switch is off (S9, odd/tasks/agent-config.md), without Qt.

The switch is ``providers.web_enabled``. Off means without the agent's own search and page tools, not without network.
ACP has no switch for them, so each agent has its own way:

- Claude: ``providers.session_meta`` leaves its two web tools out;
- Codex: ``web_search`` in its ``CODEX_CONFIG`` (``agent_env.codex_config``, which always leaves out the apps of the
  user's ChatGPT account: without its own search a real session searched through one of them);
- Gemini: ``--admin-policy`` loads ``GEMINI_POLICY``, which denies its two web tools. Gemini ignores it when the system
  has policies of its own. Its warning, ``GEMINI_IGNORES``, goes to stderr, but in ACP mode only when it exits (0.74.1),
  so ``turn_off`` looks at the system's folder too.
"""

import os
import sys

from ..i18n import translate
from .agent_env import codex_config

# Its real path: the sandbox binds it (sandbox.prepare).
GEMINI_POLICY = os.path.join(os.path.dirname(os.path.realpath(__file__)), "gemini-no-web.toml")
GEMINI_IGNORES = "Ignoring --admin-policy"


def gemini_system_policies():
    """The folder whose .toml files make Gemini ignore ``--admin-policy``."""
    if sys.platform == "darwin":
        return "/Library/Application Support/GeminiCli/policies"
    if sys.platform == "win32":
        return "C:\\ProgramData\\gemini-cli\\policies"
    return "/etc/gemini-cli/policies"


def turn_off(provider_id, argv, env):
    """``(argv, env, kind, line)``: what starts the agent of ``provider_id`` with its web off instead of ``argv`` and
    ``env``, and the transcript line that says so, an "error" when it could not be done."""
    line = translate("MaxFCAgent", "Web search is off for this agent.")
    if provider_id == "codex":
        return argv, dict(env, CODEX_CONFIG=codex_config(env.get("CODEX_CONFIG"), web_search="disabled")[0]), "info", line
    if provider_id == "gemini":
        problem = _gemini_problem()
        if problem:
            return argv, env, "error", still_on(problem)
        return [*argv, "--admin-policy", GEMINI_POLICY], env, "info", line
    return argv, env, "info", line


def still_on(reason):
    """The line for a switch that is off and has no effect."""
    return translate("MaxFCAgent", "The web could not be switched off for this agent, so it may still search and read "
                                   "pages: %s") % reason


def gemini_ignored():
    """The line for Gemini's own warning."""
    return still_on(translate("MaxFCAgent", "Gemini ignores MaxFCAgent's policy."))


def _gemini_problem():
    """Why Gemini would not load ``GEMINI_POLICY``, of which it says nothing in time, or None."""
    folder = gemini_system_policies()
    try:
        own = any(name.endswith(".toml") for name in os.listdir(folder))
    except OSError:  # Gemini goes on with the option too
        own = False
    if own:
        return translate("MaxFCAgent", "Gemini ignores MaxFCAgent's policy because this computer has its own in %s.") \
            % folder
    if "," in GEMINI_POLICY or not os.access(GEMINI_POLICY, os.R_OK):  # the option takes a list split at commas
        return translate("MaxFCAgent", "Gemini cannot use the file %s.") % GEMINI_POLICY
    return None
