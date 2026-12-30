# SPDX-License-Identifier: LGPL-3.0-only
"""S4b agent environment allowlist (freecad/maxfcagent/chat/agent_env.py): host python, no FreeCAD, no Qt."""

# Audited: invented environment values, no real secret and no path that is opened (added nosec B105 B108)
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat.agent_env import agent_environment  # noqa: E402

COMMON = {"PATH": "/usr/bin", "HOME": "/home/u", "LANG": "es_AR.UTF-8", "LANGUAGE": "es", "LC_ALL": "C.UTF-8",
          "LC_NUMERIC": "C", "XDG_RUNTIME_DIR": "/run/user/1000", "XDG_CONFIG_HOME": "/home/u/.config",
          "TERM": "xterm-256color", "HTTPS_PROXY": "http://p:3128", "https_proxy": "http://p:3128",
          "HTTP_PROXY": "http://p:3128", "http_proxy": "http://p:3128", "NO_PROXY": "localhost",
          "no_proxy": "localhost", "ALL_PROXY": "socks5://p:1080", "all_proxy": "socks5://p:1080"}
DROPPED = {"AWS_SECRET_ACCESS_KEY": "aws", "GITHUB_TOKEN": "gh", "PYTHONHOME": "/tmp/.mount/usr",  # nosec B105 B108
           "LD_LIBRARY_PATH": "/tmp/.mount/usr/lib", "PYTHONPATH": "/x", "SSH_AUTH_SOCK": "/run/ssh"}  # nosec B108
PROVIDER_VARS = {"ANTHROPIC_API_KEY": "a", "CLAUDE_CONFIG_DIR": "c", "OPENAI_API_KEY": "o", "CODEX_HOME": "x",
                 "GEMINI_API_KEY": "g", "GOOGLE_CLOUD_PROJECT": "p", "ANTIGRAVITY_HOME": "y"}
ENVIRON = {**COMMON, **DROPPED, **PROVIDER_VARS}


class AgentEnvironmentTests(unittest.TestCase):
    def test_secrets_and_library_paths_are_dropped(self):
        for provider_id in ("claude", "codex", "gemini", "antigravity", "custom", None):
            with self.subTest(provider_id):
                env = agent_environment(ENVIRON, provider_id)
                for name in DROPPED:
                    self.assertNotIn(name, env)

    def test_the_common_variables_pass_unchanged(self):
        for provider_id in ("claude", "codex", "custom"):
            with self.subTest(provider_id):
                env = agent_environment(ENVIRON, provider_id)
                self.assertEqual({k: env[k] for k in COMMON}, COMMON)

    def test_each_provider_gets_only_its_own_prefixes(self):
        cases = {
            "claude": {"ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR"},
            "codex": {"OPENAI_API_KEY", "CODEX_HOME"},
            "gemini": {"GEMINI_API_KEY", "GOOGLE_CLOUD_PROJECT"},
            "antigravity": {"GOOGLE_CLOUD_PROJECT", "ANTIGRAVITY_HOME"},
        }
        fixed = {"codex": {"INITIAL_AGENT_MODE", "CODEX_CONFIG"}}
        for provider_id, own in cases.items():
            with self.subTest(provider_id):
                env = agent_environment(ENVIRON, provider_id)
                self.assertEqual(set(env), set(COMMON) | own | fixed.get(provider_id, set()))

    def test_anthropic_key_passes_to_claude_but_not_to_codex(self):
        self.assertEqual(agent_environment(ENVIRON, "claude")["ANTHROPIC_API_KEY"], "a")
        self.assertNotIn("ANTHROPIC_API_KEY", agent_environment(ENVIRON, "codex"))

    def test_a_custom_command_or_no_provider_gets_every_provider_prefix(self):
        for provider_id in ("custom", None):
            with self.subTest(provider_id):
                self.assertEqual(agent_environment(ENVIRON, provider_id), {**COMMON, **PROVIDER_VARS})

    def test_codex_starts_read_only(self):
        """S2b: codex-acp starts in its read-only mode; an inherited value cannot change it."""
        for environ in (ENVIRON, dict(ENVIRON, INITIAL_AGENT_MODE="agent-full-access")):
            with self.subTest(environ.get("INITIAL_AGENT_MODE")):
                self.assertEqual(agent_environment(environ, "codex")["INITIAL_AGENT_MODE"], "read-only")

    def test_only_codex_gets_the_initial_agent_mode(self):
        environ = dict(ENVIRON, INITIAL_AGENT_MODE="agent-full-access")
        for provider_id in ("claude", "gemini", "antigravity", "custom", None):
            with self.subTest(provider_id):
                self.assertNotIn("INITIAL_AGENT_MODE", agent_environment(environ, provider_id))

    def test_prefixes_and_names_match_case_sensitively(self):
        with mock.patch.object(os, "name", "posix"):
            env = agent_environment({"path": "/x", "lc_all": "C", "Anthropic_Api_Key": "a", "PATHX": "/y"}, "claude")
        self.assertEqual(env, {})

    def test_windows_gets_its_own_system_variables_case_insensitively(self):
        """S8a: on Windows the system's own variables pass, in any case, and names match case-insensitively."""
        environ = {"Path": "C:\\bin", "SystemRoot": "C:\\Windows", "USERPROFILE": "C:\\Users\\u",
                   "APPDATA": "a", "LOCALAPPDATA": "l", "TEMP": "t", "TMP": "t", "ComSpec": "cmd.exe",
                   "PATHEXT": ".EXE", "windir": "C:\\Windows", "ProgramData": "p", "ProgramFiles": "f",
                   "ProgramFiles(x86)": "f86", "CommonProgramFiles": "c", "SystemDrive": "C:",
                   "Anthropic_Api_Key": "k", "SECRET_TOKEN": "s", "PYTHONPATH": "x"}  # nosec B105
        env = agent_environment(environ, "claude", windows=True)
        self.assertEqual(env, {name: value for name, value in environ.items()
                               if name not in ("SECRET_TOKEN", "PYTHONPATH", "CommonProgramFiles")})

    def test_windows_names_do_not_pass_on_posix(self):
        env = agent_environment({"SYSTEMROOT": "C:\\Windows", "USERPROFILE": "u", "APPDATA": "a"}, "claude",
                                windows=False)
        self.assertEqual(env, {})

    def test_the_input_is_not_changed(self):
        environ = dict(ENVIRON)
        agent_environment(environ, "claude")
        self.assertEqual(environ, ENVIRON)


class ProviderRestrictionTests(unittest.TestCase):
    """S2a, S2b: only Claude gets the tools allowlist _meta, only Codex the read-only mode."""

    def test_meta_only_for_claude_and_read_only_only_for_codex(self):
        from freecad.maxfcagent.chat import providers

        self.assertEqual(providers.session_meta("claude"), {"claudeCode": {"options": {
            "tools": ["Read", "Glob", "Grep", "WebSearch", "WebFetch"], "settingSources": [],
            "allowDangerouslySkipPermissions": False, "strictMcpConfig": True,
            "settings": {"disableClaudeAiConnectors": True},
            "allowedTools": ["mcp__maxfcagent"]}}})
        for pid in ("codex", "gemini", "antigravity", "custom", None):
            self.assertIsNone(providers.session_meta(pid))
        env = {"INITIAL_AGENT_MODE": "agent-full-access"}
        self.assertEqual(agent_environment(env, "codex")["INITIAL_AGENT_MODE"], "read-only")
        self.assertNotIn("INITIAL_AGENT_MODE", agent_environment(env, "custom"))


if __name__ == "__main__":
    unittest.main()
