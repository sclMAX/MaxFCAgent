# SPDX-License-Identifier: LGPL-3.0-only
"""Chat providers (freecad/maxfcagent/chat/providers.py): host python, no FreeCAD, no Qt."""

import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: host_os, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from host_os import native  # noqa: E402
from freecad.maxfcagent.chat import agents, controller  # noqa: E402
from freecad.maxfcagent.chat import providers  # noqa: E402
from freecad.maxfcagent.chat.providers import ChatError  # noqa: E402

GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
ALL = {"claude-agent-acp": "/usr/bin/claude-agent-acp", "codex-acp": "/usr/bin/codex-acp", "npx": "/usr/bin/npx",
       "agy": "/home/u/.local/bin/agy", "my-agent": "/opt/bin/my-agent"}


def which(found):
    return lambda name: found.get(name)


class FakeParams:
    """A FreeCAD parameter group: GetString/SetString and GetBool/SetBool on a dict."""

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.sets = []

    def GetString(self, key, default=""):
        return self.values.get(key, default)

    def SetString(self, key, value):
        self.sets.append((key, value))
        self.values[key] = value

    GetBool, SetBool = GetString, SetString


class FreeCADStub:
    def __init__(self, values=None, user_data="/nonexistent/FreeCAD/"):
        self.params = FakeParams(values)
        self.groups = []
        self.user_data = user_data

    def __enter__(self):
        def param_get(path):
            self.groups.append(path)
            return self.params

        freecad = types.SimpleNamespace(ParamGet=param_get, getUserAppDataDir=lambda: self.user_data)
        self._patch = mock.patch.dict(sys.modules, {"FreeCAD": freecad})
        self._patch.start()
        return self

    def __exit__(self, *exc):
        self._patch.stop()


class AvailableProvidersTests(unittest.TestCase):
    def test_every_resolvable_provider_is_offered_in_order_with_its_argv(self):
        offered = providers.available_providers('my-agent --x "a b"', which=which(ALL))
        self.assertEqual(offered, [
            {"id": "claude", "name": "Claude", "argv": [native("/usr/bin/claude-agent-acp")]},
            {"id": "codex", "name": "Codex", "argv": [native("/usr/bin/codex-acp")]},
            {"id": "antigravity", "name": "Antigravity", "argv": [native("/home/u/.local/bin/agy"), "acp"]},
            {"id": "custom", "name": "Custom", "argv": [native("/opt/bin/my-agent"), "--x", "a b"]},
        ])

    def test_claude_falls_back_to_npx(self):
        offered = providers.available_providers("", which=which({"npx": "/usr/bin/npx"}))
        self.assertEqual(offered, [{"id": "claude", "name": "Claude",
                                    "argv": [native("/usr/bin/npx"), "-y",
                                             "@agentclientprotocol/claude-agent-acp@0.100.0"]}])

    def test_claude_npx_fallback_pins_a_concrete_version(self):
        [claude] = providers.available_providers("", which=which({"npx": "/usr/bin/npx"}))
        package = claude["argv"][-1]
        self.assertTrue(agents._NPM_PACKAGE.fullmatch(package), package)
        self.assertTrue(package.startswith("@agentclientprotocol/claude-agent-acp@"), package)

    def test_unresolvable_providers_are_not_offered(self):
        cases = {
            "no codex, no custom": ("", {"claude-agent-acp": "/usr/bin/claude-agent-acp"}, ["claude"]),
            "blank custom": ("   ", {"codex-acp": "/usr/bin/codex-acp"}, ["codex"]),
            "custom not found": ("missing-agent", {"codex-acp": "/usr/bin/codex-acp"}, ["codex"]),
            "custom unparsable": ('agent "open', {"codex-acp": "/usr/bin/codex-acp"}, ["codex"]),
            "only custom": ("my-agent", {"my-agent": "/opt/bin/my-agent"}, ["custom"]),
            "only antigravity": ("", {"agy": "/home/u/.local/bin/agy"}, ["antigravity"]),
        }
        for label, (custom, found, ids) in cases.items():
            with self.subTest(label):
                offered = providers.available_providers(custom, which=which(found))
                self.assertEqual([p["id"] for p in offered], ids)

    def test_antigravity_runs_the_acp_subcommand_of_agy(self):
        offered = providers.available_providers("", which=which({"agy": "bin/agy"}))
        self.assertEqual(offered, [{"id": "antigravity", "name": "Antigravity",
                                    "argv": [os.path.abspath("bin/agy"), "acp"]}])

    def test_programs_are_absolute(self):
        offered = providers.available_providers("", which=which({"codex-acp": "bin/codex-acp"}))
        self.assertEqual(offered[0]["argv"], [os.path.abspath("bin/codex-acp")])

    def test_nothing_offered_says_where_to_add_an_agent(self):
        with self.assertRaises(ChatError) as cm:
            providers.available_providers("", which=which({}))
        self.assertEqual(str(cm.exception), "There is no agent to use. Add one in the chat's settings (⚙).")

    def test_nothing_offered_with_a_custom_command_raises_its_problem(self):
        with self.assertRaises(ChatError) as cm:
            providers.available_providers("missing-agent", which=which({}))
        self.assertEqual(str(cm.exception),
                         "Cannot find the agent command 'missing-agent' set in the preference "
                         "User parameter:BaseApp/Preferences/Mod/MaxFCAgent/AgentCommand.")


NPX = native("/usr/bin/npx")


def installed(agent_id, *cmd):
    """The program of an installed binary agent, by the parts of its ``cmd``."""
    return os.path.join("/data/MaxFCAgent/agents/%s/1.0.0" % agent_id, *cmd)


def binary(agent_id, cmd, *args):
    """An installed binary agent's manifest as agents.installed returns it."""
    folder = "/data/MaxFCAgent/agents/%s/1.0.0" % agent_id
    return {"id": agent_id, "version": "1.0.0", "kind": "binary", "sha256": "a" * 64, "url": "https://x/y",
            "cmd": cmd, "args": list(args), "dir": folder}


def npx(agent_id, package, *args):
    return {"id": agent_id, "version": "1.0.0", "kind": "npx", "package": package, "args": list(args),
            "dir": "/data/MaxFCAgent/agents/%s/1.0.0" % agent_id}


INSTALLED = {
    "claude-acp": binary("claude-acp", "claude-agent-acp"),
    "codex-acp": npx("codex-acp", "@agentclientprotocol/codex-acp@2.16.0"),
    "gemini": npx("gemini", "@google/gemini-cli@0.73.0", "--acp"),
    "antigravity-acp": binary("antigravity-acp", "antigravity", "acp", "--process-per-session"),
}


class CuratedAgentTests(unittest.TestCase):
    """S5: Claude, Codex, Gemini and Antigravity: on PATH, else installed by MaxFCAgent, else npx (Claude's
    pinned fallback), else not offered."""

    def argv(self, provider_id, found, installed):
        offered = providers.available_providers("", which=which(found), installed=installed)
        return next((p["argv"] for p in offered if p["id"] == provider_id), None)

    def test_all_four_installed_are_offered_in_order_with_absolute_argv(self):
        offered = providers.available_providers("my-agent", which=which({"npx": "/usr/bin/npx",
                                                                         "my-agent": "/opt/bin/my-agent"}),
                                                installed=INSTALLED)
        self.assertEqual(offered, [
            {"id": "claude", "name": "Claude", "argv": [installed("claude-acp", "claude-agent-acp")]},
            {"id": "codex", "name": "Codex", "argv": [NPX, "-y", "@agentclientprotocol/codex-acp@2.16.0"]},
            {"id": "gemini", "name": "Gemini", "argv": [NPX, "-y", "@google/gemini-cli@0.73.0", "--acp"]},
            {"id": "antigravity", "name": "Antigravity",
             "argv": [installed("antigravity-acp", "antigravity"), "acp", "--process-per-session"]},
            {"id": "custom", "name": "Custom", "argv": [native("/opt/bin/my-agent")]},
        ])

    def test_on_path_wins_over_installed(self):
        for provider_id, argv in (("claude", [native("/usr/bin/claude-agent-acp")]),
                                  ("codex", [native("/usr/bin/codex-acp")]),
                                  ("antigravity", [native("/home/u/.local/bin/agy"), "acp"])):
            with self.subTest(provider_id):
                self.assertEqual(self.argv(provider_id, ALL, INSTALLED), argv)

    def test_installed_wins_over_claude_pinned_npx(self):
        self.assertEqual(self.argv("claude", {"npx": "/usr/bin/npx"}, INSTALLED),
                         [installed("claude-acp", "claude-agent-acp")])
        pinned = {"claude-acp": npx("claude-acp", "@agentclientprotocol/claude-agent-acp@0.118.0")}
        self.assertEqual(self.argv("claude", {"npx": "/usr/bin/npx"}, pinned),
                         [NPX, "-y", "@agentclientprotocol/claude-agent-acp@0.118.0"])
        self.assertEqual(self.argv("claude", {"npx": "/usr/bin/npx"}, {}),
                         [NPX, "-y", "@agentclientprotocol/claude-agent-acp@0.100.0"])

    def test_an_npx_install_without_npx_is_not_offered(self):
        offered = providers.available_providers("", which=which({"claude-agent-acp": "/usr/bin/claude-agent-acp"}),
                                                installed=INSTALLED)
        self.assertEqual([p["id"] for p in offered], ["claude", "antigravity"])

    def test_gemini_is_offered_only_when_installed(self):
        self.assertIsNone(self.argv("gemini", ALL, {}))
        self.assertEqual(self.argv("gemini", ALL, {"gemini": binary("gemini", "bin/gemini", "--acp")}),
                         [installed("gemini", "bin", "gemini"), "--acp"])

    def test_install_root_is_in_the_freecad_user_data_dir(self):
        with FreeCADStub(user_data="/home/u/.local/share/FreeCAD/"):
            self.assertEqual(providers.install_root(), "/home/u/.local/share/FreeCAD/MaxFCAgent")

    def test_available_reads_what_maxfcagent_installed(self):
        data = tempfile.mkdtemp(prefix="maxfcagent-providers-test-")
        self.addCleanup(shutil.rmtree, data, True)
        folder = os.path.join(data, "MaxFCAgent", "agents", "gemini", "0.73.0")
        os.makedirs(folder)
        with open(os.path.join(folder, "maxfcagent-install.json"), "w", encoding="utf-8") as f:
            json.dump({"id": "gemini", "version": "0.73.0", "kind": "npx", "package": "@google/gemini-cli@0.73.0",
                       "args": ["--acp"]}, f)
        with FreeCADStub(user_data=data + os.sep):
            offered = providers.available(which=which({"npx": "/usr/bin/npx"}))
        self.assertEqual(offered, [
            {"id": "claude", "name": "Claude",
             "argv": [NPX, "-y", "@agentclientprotocol/claude-agent-acp@0.100.0"]},
            {"id": "gemini", "name": "Gemini", "argv": [NPX, "-y", "@google/gemini-cli@0.73.0", "--acp"]}])


class ChooseProviderTests(unittest.TestCase):
    OFFERED = [{"id": "claude"}, {"id": "codex"}, {"id": "custom"}]

    def test_the_saved_choice_wins_when_offered(self):
        self.assertEqual(providers.choose_provider(self.OFFERED, "codex"), "codex")

    def test_default_is_custom_when_offered(self):
        for saved in ("", "gemini"):
            with self.subTest(saved=saved):
                self.assertEqual(providers.choose_provider(self.OFFERED, saved), "custom")

    def test_none_is_picked_for_the_user_without_custom(self):
        for offered, saved in ((self.OFFERED[:2], ""), (self.OFFERED[1:2], "custom"), ([], "claude")):
            with self.subTest(offered=offered, saved=saved):
                self.assertIsNone(providers.choose_provider(offered, saved))


class PreferenceTests(unittest.TestCase):
    def test_saved_reads_the_provider_string_of_the_addon_group(self):
        with FreeCADStub({"Provider": "codex"}) as freecad:
            self.assertEqual(providers.saved(), "codex")
        self.assertEqual(freecad.groups, [GROUP])

    def test_saved_is_empty_when_unset(self):
        with FreeCADStub():
            self.assertEqual(providers.saved(), "")

    def test_save_writes_the_provider_string(self):
        with FreeCADStub({"AgentCommand": "x"}) as freecad:
            providers.save("codex")
        self.assertEqual(freecad.groups, [GROUP])
        self.assertEqual(freecad.params.sets, [("Provider", "codex")])
        self.assertEqual(freecad.params.values, {"AgentCommand": "x", "Provider": "codex"})

    def test_picks_round_trip_per_provider(self):
        """S8 (followups-3): the model and effort picks are a JSON string in the addon group, per provider."""
        with FreeCADStub() as freecad:
            self.assertEqual(providers.saved_picks("claude"), {})
            providers.save_pick("claude", "model", "opus")
            providers.save_pick("claude", "effort", "high")
            providers.save_pick("codex", "model", "gpt-5")
            self.assertEqual(providers.saved_picks("claude"), {"model": "opus", "effort": "high"})
            self.assertEqual(providers.saved_picks("codex"), {"model": "gpt-5"})
        self.assertEqual(json.loads(freecad.params.values["ConfigPicks"]),
                         {"claude": {"model": "opus", "effort": "high"}, "codex": {"model": "gpt-5"}})

    def test_a_damaged_picks_preference_reads_as_none_and_is_replaced(self):
        for damaged in ("{not json", "[1, 2]", '{"claude": "opus"}'):
            with self.subTest(damaged), FreeCADStub({"ConfigPicks": damaged}) as freecad:
                self.assertEqual(providers.saved_picks("claude"), {})
                providers.save_pick("claude", "model", "opus")
                self.assertEqual(json.loads(freecad.params.values["ConfigPicks"])["claude"], {"model": "opus"})

    def test_available_uses_the_agent_command_preference(self):
        with FreeCADStub({"AgentCommand": "my-agent --y"}):
            offered = providers.available(which=which({"my-agent": "/opt/bin/my-agent"}))
        self.assertEqual(offered, [{"id": "custom", "name": "Custom", "argv": [native("/opt/bin/my-agent"), "--y"]}])

    def test_claude_sessions_get_only_read_search_and_web_tools_and_no_user_settings(self):
        """S2, S2a: Claude keeps the MCP tools plus Read, Glob, Grep, WebSearch and WebFetch; no shell, no writes.
        S10: the user's defaultMode cannot turn on bypassPermissions, only the session's MCP servers load (no claude.ai
        connectors), and only the MaxFCAgent tools are pre-approved: for its own file and web tools Claude asks
        (S7 of odd/tasks/release-0.1.md)."""
        self.assertEqual(providers.session_meta("claude"), {"claudeCode": {"options": {
            "tools": ["Read", "Glob", "Grep", "WebSearch", "WebFetch"], "settingSources": [],
            "allowDangerouslySkipPermissions": False, "strictMcpConfig": True,
            "settings": {"disableClaudeAiConnectors": True},
            "allowedTools": ["mcp__maxfcagent"]}}})

    def test_the_web_switch_is_a_bool_for_each_of_three_agents_on_by_default(self):
        """S9 (odd/tasks/agent-config.md)."""
        for provider_id, key in (("claude", "WebClaude"), ("codex", "WebCodex"), ("gemini", "WebGemini")):
            with self.subTest(provider_id), FreeCADStub() as freecad:
                self.assertIs(providers.web_enabled(provider_id), True)
                providers.save_web(provider_id, False)
                self.assertEqual((freecad.params.sets, set(freecad.groups)), ([(key, False)], {GROUP}))
                self.assertEqual([p for p in ("claude", "codex", "gemini") if not providers.web_enabled(p)],
                                 [provider_id])
                providers.save_web(provider_id, True)
                self.assertIs(providers.web_enabled(provider_id), True)

    def test_a_provider_without_a_web_switch_is_never_off(self):
        """S9: no preference is read for it, not even one left there by hand."""
        with FreeCADStub({"WebCustom": False, "WebAntigravity": False}) as freecad:
            for provider_id in ("antigravity", "custom", "api:1", None):
                self.assertIs(providers.web_enabled(provider_id), True)
        self.assertEqual(freecad.groups, [])

    def test_other_providers_get_no_session_meta(self):
        for provider_id in ("codex", "gemini", "antigravity", "custom", None):
            with self.subTest(provider_id):
                self.assertIsNone(providers.session_meta(provider_id))

    def test_each_claude_session_meta_is_a_fresh_copy(self):
        providers.session_meta("claude")["claudeCode"]["options"]["tools"].append("Bash")
        self.assertNotIn("Bash", providers.session_meta("claude")["claudeCode"]["options"]["tools"])

    def test_controller_still_exports_the_command_helpers(self):
        for name in ("resolve_command", "read_agent_preference", "ChatError", "PREF_GROUP"):
            self.assertIs(getattr(controller, name), getattr(providers, name), name)


if __name__ == "__main__":
    unittest.main()
