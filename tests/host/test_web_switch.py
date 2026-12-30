# SPDX-License-Identifier: LGPL-3.0-only
"""S9 (odd/tasks/agent-config.md) the web switch of an agent (freecad/maxfcagent/chat/web_switch.py) and what the real
ChatController starts with it: the exact argv, environment and _meta, and what the chat says. Host python, no
FreeCAD, no Qt."""

# Audited: the XML parsed is this repository's own package.xml (added nosec B314 B405)
import json
import os
import shutil
import sys
import tempfile
import tomllib
import unittest
import xml.etree.ElementTree as ET  # nosec B405
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the shared helpers, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

import test_chat_controller as acp  # noqa: E402 (its fake process and view)
from chat_test_support import FakeProviders  # noqa: E402
from freecad.maxfcagent.chat import web_switch  # noqa: E402
from freecad.maxfcagent.chat.controller import ChatController  # noqa: E402

POLICY = os.path.join(REPO, "freecad", "maxfcagent", "chat", "gemini-no-web.toml")
GEMINI = {"id": "gemini", "name": "Gemini", "argv": ["/usr/bin/npx", "-y", "@google/gemini-cli@0.74.1", "--acp"]}
OFF = "Web search is off for this agent."
NO_APPS = {"features": {"apps": False}}
CONFIG_LOST = "The environment variable CODEX_CONFIG is not a JSON object, so this agent starts without what it holds."
STILL_ON = "The web could not be switched off for this agent, so it may still search and read pages: "
WARNING = ("Security Warning: Ignoring --admin-policy because system policies are already defined in "
           "/etc/gemini-cli/policies\n")
ENVIRON = {"PATH": "/usr/bin", "HOME": "/home/u"}


class PolicyFileTests(unittest.TestCase):
    def test_the_policy_denies_both_web_tools_above_any_other_rule(self):
        with open(POLICY, "rb") as policy:
            self.assertEqual(tomllib.load(policy), {"rule": [
                {"toolName": ["google_web_search", "web_fetch"], "decision": "deny", "priority": 999}]})

    def test_it_is_the_file_given_to_gemini_and_inside_what_the_addon_installs(self):
        """The addon manager installs the repository, whose content is the folder package.xml names."""
        self.assertEqual(web_switch.GEMINI_POLICY, os.path.realpath(POLICY))
        folder = ET.parse(os.path.join(REPO, "package.xml")).find(".//{*}content/{*}other/{*}subdirectory").text  # nosec B314
        installed = os.path.realpath(os.path.join(REPO, folder))
        self.assertEqual(os.path.commonpath([installed, web_switch.GEMINI_POLICY]), installed)


class SwitchCase(acp.Base):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-web-switch-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.policies = os.path.join(self.folder, "policies")  # in the place of the system's Gemini policies
        patch = mock.patch.object(web_switch, "gemini_system_policies", lambda: self.policies)
        patch.start()
        self.addCleanup(patch.stop)

    def start(self, provider, off=True, environ=None):
        """The transport of a new chat with ``provider``, every web switch ``off`` or on."""
        self.providers = FakeProviders([provider])
        if off:
            self.providers.web_off.update(("claude", "codex", "gemini"))
        self.ctl = ChatController(
            self.view, acp.FakeTransport, start_bridge=self.start_bridge, agent_command=list,
            session_cwd=lambda: acp.CWD, selection=list, turns=self.turns, capture=acp.no_capture,
            providers=self.providers)
        with mock.patch.dict(os.environ, dict(ENVIRON, **(environ or {})), clear=True):
            self.ctl.start()
        return self.transport

    def argv(self, transport):
        return [transport.started[0], *transport.started[1]]

    def meta(self, transport):
        transport.reply({"id": transport.last()["id"], "result": {"protocolVersion": 1}})
        new = transport.last()
        self.assertEqual(new["method"], "session/new")
        return new["params"].get("_meta")

    def said(self):
        """What the chat said after "Starting the agent"."""
        return [(e["kind"], e["text"]) for e in self.ctl.transcript[1:]]


class ClaudeTests(SwitchCase):
    def options(self, *web):
        return {"claudeCode": {"options": {
            "tools": ["Read", "Glob", "Grep", *web], "settingSources": [], "allowDangerouslySkipPermissions": False,
            "strictMcpConfig": True, "settings": {"disableClaudeAiConnectors": True},
            "allowedTools": ["mcp__maxfcagent"]}}}

    def test_off_takes_the_web_tools_out_of_the_list(self):
        t = self.start(acp.CLAUDE)
        self.assertEqual((self.argv(t), t.env), (acp.CLAUDE["argv"], ENVIRON))
        self.assertEqual(self.said(), [("info", OFF)])
        self.assertEqual(self.meta(t), self.options())

    def test_on_is_as_before(self):
        t = self.start(acp.CLAUDE, off=False)
        self.assertEqual((self.argv(t), t.env, self.said()), (acp.CLAUDE["argv"], ENVIRON, []))
        self.assertEqual(self.meta(t), self.options("WebSearch", "WebFetch"))

    def test_a_change_waits_for_the_next_new_chat(self):
        t = self.start(acp.CLAUDE)
        self.providers.web_off.clear()  # while the agent answers initialize
        self.assertEqual(self.meta(t), self.options(), "what the chat said at its start holds")
        self.ctl.start()
        self.assertEqual(self.meta(self.transport), self.options("WebSearch", "WebFetch"))
        self.assertEqual([text for _, text in self.said()].count(OFF), 1)


class CodexTests(SwitchCase):
    """The apps of the user's ChatGPT account are never there (L46): one of them searched the web in a real session."""

    def config(self, transport):
        self.assertEqual(transport.env, dict(ENVIRON, INITIAL_AGENT_MODE="read-only",
                                             CODEX_CONFIG=transport.env["CODEX_CONFIG"]))
        self.assertEqual(self.argv(transport), acp.CODEX["argv"])
        self.assertIsNone(self.meta(transport))
        return json.loads(transport.env["CODEX_CONFIG"])

    def test_the_apps_are_off_with_the_web_on_and_off(self):
        for inherited in ({}, {"CODEX_CONFIG": ""}):  # codex-acp takes an empty one as none
            for off, config, said in ((False, NO_APPS, []), (True, dict(NO_APPS, web_search="disabled"),
                                                              [("info", OFF)])):
                with self.subTest(inherited=inherited, off=off):
                    self.assertEqual(self.config(self.start(acp.CODEX, off, inherited)), config)
                    self.assertEqual(self.said(), said)

    def test_the_other_keys_of_an_inherited_config_stay(self):
        config = {"model": "gpt-5", "web_search": "live", "features": {"x": True, "apps": True}}
        for off, web in ((False, "live"), (True, "disabled")):
            with self.subTest(off=off):
                t = self.start(acp.CODEX, off, {"CODEX_CONFIG": json.dumps(config)})
                self.assertEqual(self.config(t), dict(config, web_search=web, features={"x": True, "apps": False}))

    def test_features_that_are_no_object_are_replaced(self):
        self.assertEqual(self.config(self.start(acp.CODEX, False, {"CODEX_CONFIG": '{"features": "x"}'})), NO_APPS)

    def test_an_unusable_config_is_replaced_and_the_chat_says_so(self):
        # the last one nests too deep for the parser; Windows takes no variable over 32767 characters
        for inherited in ("[1, 2]", '"text"', "null", "{not json", "web_search = 'live'", "[" * 30000):
            for off, config, said in ((False, NO_APPS, [("info", CONFIG_LOST)]),
                                      (True, dict(NO_APPS, web_search="disabled"),
                                       [("info", CONFIG_LOST), ("info", OFF)])):
                with self.subTest(inherited=inherited[:20], off=off):
                    self.assertEqual(self.config(self.start(acp.CODEX, off, {"CODEX_CONFIG": inherited})), config)
                    self.assertEqual(self.said(), said)


class GeminiTests(SwitchCase):
    WITH_POLICY = [*GEMINI["argv"], "--admin-policy", os.path.realpath(POLICY)]

    def test_off_adds_the_policy_file(self):
        t = self.start(GEMINI)
        self.assertEqual((self.argv(t), t.env), (self.WITH_POLICY, ENVIRON))
        self.assertEqual(self.said(), [("info", OFF)])
        self.assertIsNone(self.meta(t))

    def test_on_is_as_before_also_when_gemini_warns(self):
        os.mkdir(self.policies)
        self.write("company.toml")
        t = self.start(GEMINI, off=False)
        self.assertEqual((self.argv(t), t.env), (GEMINI["argv"], ENVIRON))
        t.on_stderr(WARNING.encode())
        self.assertEqual(self.said(), [])

    def write(self, name):
        with open(os.path.join(self.policies, name), "w", encoding="utf-8"):
            pass

    def test_system_policies_make_gemini_ignore_the_file_and_the_chat_says_so(self):
        """In ACP mode Gemini 0.74.1 prints its warning only when it exits, so the chat looks at the folder itself."""
        os.mkdir(self.policies)
        self.write("readme.txt")
        self.start(GEMINI)
        self.assertEqual(self.said(), [("info", OFF)], "only .toml files are policies")
        self.write("company.toml")
        t = self.start(GEMINI)
        told = ("error", STILL_ON + "Gemini ignores MaxFCAgent's policy because this computer has its own in %s."
                % self.policies)
        self.assertEqual(self.said(), [told])
        t.on_stderr(WARNING.encode())
        self.assertEqual(self.said(), [told], "told once")

    def test_the_warning_of_gemini_is_told_once_also_in_pieces(self):
        t = self.start(GEMINI)
        t.on_stderr(b"Loaded cached credentials.\n" + WARNING[:40].encode())
        self.assertEqual(self.said(), [("info", OFF)])
        t.on_stderr(WARNING[40:].encode() + b"x" * 5000)  # more than the chat keeps
        t.on_stderr(WARNING.encode())
        self.assertEqual(self.said(), [("info", OFF), ("error", STILL_ON + "Gemini ignores MaxFCAgent's policy.")])
        self.start(GEMINI).on_stderr(WARNING.encode())
        self.assertEqual(self.said()[-1][0], "error", "a new chat tells it again")

    def test_a_policy_file_gemini_would_not_read_is_told(self):
        """Gemini says nothing of a file it does not find, and takes a comma as the end of a path."""
        comma = os.path.join(self.folder, "a,b.toml")
        with open(comma, "w", encoding="utf-8"):
            pass
        for policy in (os.path.join(self.folder, "gone.toml"), comma):
            with self.subTest(policy), mock.patch.object(web_switch, "GEMINI_POLICY", policy):
                t = self.start(GEMINI)
                self.assertEqual(self.said(), [("error", STILL_ON + "Gemini cannot use the file %s." % policy)])
                self.assertEqual(self.argv(t), GEMINI["argv"])


class OtherAgentTests(SwitchCase):
    def test_a_custom_command_is_left_alone_also_when_it_runs_the_same_program(self):
        for argv in (acp.CLAUDE["argv"], acp.CODEX["argv"], GEMINI["argv"]):
            for off in (True, False):
                with self.subTest(argv=argv, off=off):
                    t = self.start({"id": "custom", "name": "Custom", "argv": argv}, off, {"CODEX_CONFIG": "[1]"})
                    self.assertEqual((self.argv(t), t.env), (argv, dict(ENVIRON, CODEX_CONFIG="[1]")))
                    self.assertEqual(self.said(), [
                        ("info", "Custom command: its own tools are not limited, and the sandbox is off.")])
                    self.assertIsNone(self.meta(t))
                    t.on_stderr(WARNING.encode())
                    self.assertEqual(len(self.said()), 1)

    def test_antigravity_is_left_alone(self):
        t = self.start({"id": "antigravity", "name": "Antigravity", "argv": ["/usr/bin/agy", "acp"]})
        self.assertEqual((self.argv(t), t.env, self.said()), (["/usr/bin/agy", "acp"], ENVIRON, []))
        self.assertIsNone(self.meta(t))


if __name__ == "__main__":
    unittest.main()
