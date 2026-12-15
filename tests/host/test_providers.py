# SPDX-License-Identifier: LGPL-3.0-only
"""Chat providers (freecad/maxfcagent/chat/providers.py): host python, no FreeCAD, no Qt."""

import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import controller  # noqa: E402
from freecad.maxfcagent.chat import providers  # noqa: E402
from freecad.maxfcagent.chat.providers import ChatError  # noqa: E402

GROUP = "User parameter:BaseApp/Preferences/Mod/MaxFCAgent"
ALL = {"claude-agent-acp": "/usr/bin/claude-agent-acp", "codex-acp": "/usr/bin/codex-acp", "npx": "/usr/bin/npx",
       "agy": "/home/u/.local/bin/agy", "my-agent": "/opt/bin/my-agent"}


def which(found):
    return lambda name: found.get(name)


class FakeParams:
    """A FreeCAD parameter group: GetString/SetString on a dict."""

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.sets = []

    def GetString(self, key, default=""):
        return self.values.get(key, default)

    def SetString(self, key, value):
        self.sets.append((key, value))
        self.values[key] = value


class FreeCADStub:
    def __init__(self, values=None):
        self.params = FakeParams(values)
        self.groups = []

    def __enter__(self):
        def param_get(path):
            self.groups.append(path)
            return self.params

        self._patch = mock.patch.dict(sys.modules, {"FreeCAD": types.SimpleNamespace(ParamGet=param_get)})
        self._patch.start()
        return self

    def __exit__(self, *exc):
        self._patch.stop()


class AvailableProvidersTests(unittest.TestCase):
    def test_every_resolvable_provider_is_offered_in_order_with_its_argv(self):
        offered = providers.available_providers("my-agent --x 'a b'", which=which(ALL))
        self.assertEqual(offered, [
            {"id": "claude", "name": "Claude", "argv": ["/usr/bin/claude-agent-acp"]},
            {"id": "codex", "name": "Codex", "argv": ["/usr/bin/codex-acp"]},
            {"id": "antigravity", "name": "Antigravity", "argv": ["/home/u/.local/bin/agy", "acp"]},
            {"id": "custom", "name": "Custom", "argv": ["/opt/bin/my-agent", "--x", "a b"]},
        ])

    def test_claude_falls_back_to_npx(self):
        offered = providers.available_providers("", which=which({"npx": "/usr/bin/npx"}))
        self.assertEqual(offered, [{"id": "claude", "name": "Claude",
                                    "argv": ["/usr/bin/npx", "-y", "@agentclientprotocol/claude-agent-acp"]}])

    def test_unresolvable_providers_are_not_offered(self):
        cases = {
            "no codex, no custom": ("", {"claude-agent-acp": "/usr/bin/claude-agent-acp"}, ["claude"]),
            "blank custom": ("   ", {"codex-acp": "/usr/bin/codex-acp"}, ["codex"]),
            "custom not found": ("missing-agent", {"codex-acp": "/usr/bin/codex-acp"}, ["codex"]),
            "custom unparsable": ("agent 'open", {"codex-acp": "/usr/bin/codex-acp"}, ["codex"]),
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

    def test_nothing_offered_raises_the_default_install_hint(self):
        with self.assertRaises(ChatError) as cm:
            providers.available_providers("", which=which({}))
        self.assertEqual(str(cm.exception),
                         "Cannot find the agent: neither claude-agent-acp nor npx is on PATH. Install it with "
                         "\"npm install -g @agentclientprotocol/claude-agent-acp\" or set the agent command in the "
                         "preference User parameter:BaseApp/Preferences/Mod/MaxFCAgent/AgentCommand.")

    def test_nothing_offered_with_a_custom_command_raises_its_problem(self):
        with self.assertRaises(ChatError) as cm:
            providers.available_providers("missing-agent", which=which({}))
        self.assertEqual(str(cm.exception),
                         "Cannot find the agent command 'missing-agent' set in the preference "
                         "User parameter:BaseApp/Preferences/Mod/MaxFCAgent/AgentCommand.")


class ChooseProviderTests(unittest.TestCase):
    OFFERED = [{"id": "claude"}, {"id": "codex"}, {"id": "custom"}]

    def test_the_saved_choice_wins_when_offered(self):
        self.assertEqual(providers.choose_provider(self.OFFERED, "codex"), "codex")

    def test_default_is_custom_when_offered(self):
        for saved in ("", "gemini"):
            with self.subTest(saved=saved):
                self.assertEqual(providers.choose_provider(self.OFFERED, saved), "custom")

    def test_default_is_the_first_offered_without_custom(self):
        self.assertEqual(providers.choose_provider(self.OFFERED[:2], ""), "claude")
        self.assertEqual(providers.choose_provider(self.OFFERED[1:2], "custom"), "codex")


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

    def test_available_uses_the_agent_command_preference(self):
        with FreeCADStub({"AgentCommand": "my-agent --y"}):
            offered = providers.available(which=which({"my-agent": "/opt/bin/my-agent"}))
        self.assertEqual(offered, [{"id": "custom", "name": "Custom", "argv": ["/opt/bin/my-agent", "--y"]}])

    def test_controller_still_exports_the_command_helpers(self):
        for name in ("resolve_command", "read_agent_preference", "ChatError", "PREF_GROUP"):
            self.assertIs(getattr(controller, name), getattr(providers, name), name)


if __name__ == "__main__":
    unittest.main()
