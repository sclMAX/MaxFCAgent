# SPDX-License-Identifier: LGPL-3.0-only
"""What the user accepts before the first connection to a service (freecad/maxfcagent/chat/consent.py): no FreeCAD."""

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the shared helpers, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from test_providers import FreeCADStub  # noqa: E402
from freecad.maxfcagent.chat import agents, consent  # noqa: E402

CLAUDE = {"id": "claude", "name": "Claude", "argv": ["/a/claude"]}
CUSTOM = {"id": "custom:1", "name": "Goose", "argv": ["/a/goose", "acp"]}


def api(url, provider_id="api:1"):
    return {"id": provider_id, "name": "Mine", "kind": "api", "url": url, "models": ["m"]}


class ConsentTests(unittest.TestCase):
    def test_each_service_is_asked_once(self):
        with FreeCADStub() as freecad:
            for provider in (CLAUDE, CUSTOM, api("https://api.deepseek.com")):
                self.assertTrue(consent.needed(provider))
                consent.give(provider)
                self.assertFalse(consent.needed(provider))
            self.assertTrue(consent.needed(dict(CLAUDE, id="codex")))
            self.assertEqual([key for key, _ in freecad.params.sets], ["Consents"] * 3)

    def test_another_program_server_or_kind_of_data_is_asked_again(self):
        with FreeCADStub():
            for provider in (CLAUDE, CUSTOM, api("https://api.deepseek.com/v1")):
                consent.give(provider)
            self.assertFalse(consent.needed(dict(CLAUDE, argv=["/b/claude"])), "the same service")
            self.assertFalse(consent.needed(api("https://api.deepseek.com", "api:2")), "the same server")
            self.assertTrue(consent.needed(dict(CUSTOM, argv=["/a/goose", "--other"])))
            self.assertTrue(consent.needed(api("https://openrouter.ai/api/v1")))
            with mock.patch.object(consent, "VERSION", consent.VERSION + 1):
                self.assertTrue(consent.needed(CLAUDE))

    def test_a_command_is_not_kept_as_it_is(self):
        """It may hold a key."""
        with FreeCADStub() as freecad:
            consent.give(dict(CUSTOM, argv=["/a/goose", "--token", "s3cret"]))
            self.assertNotIn("s3cret", freecad.params.values["Consents"])
            self.assertNotIn("goose", freecad.params.values["Consents"])

    def test_a_server_on_this_computer_is_not_asked_for(self):
        with FreeCADStub() as freecad:
            self.assertFalse(consent.needed(api("http://localhost:11434/v1")))
            consent.give(api("http://localhost:11434/v1"))
            self.assertEqual(freecad.params.sets, [])

    def test_a_damaged_preference_asks_again(self):
        for text in ("no json", "{}"):
            with self.subTest(text), FreeCADStub({"Consents": text}):
                self.assertTrue(consent.needed(CLAUDE))

    def test_the_question_names_the_service_and_every_kind_of_data(self):
        for provider, who in ((CLAUDE, "Claude, a service of Anthropic,"), (CUSTOM, "Goose, the program you added,"),
                              (api("https://api.deepseek.com"), "Mine gets this at api.deepseek.com:")):
            text = consent.question(provider)
            self.assertTrue(text.startswith(who), text)
            for part in ("messages", "files and images", "selection", "names, sizes", "pictures", "paths", "errors",
                         "terms"):
                self.assertIn(part, text)

    def test_it_says_when_the_agent_will_run_without_a_sandbox(self):
        """There is none on Windows and macOS. An API has no process of its own."""
        said = "there is no sandbox on this system, so the agent can write wherever your user can"
        for platform, provider, expected in (("win32", CLAUDE, True), ("darwin", CUSTOM, True),
                                             ("linux", CLAUDE, False),
                                             ("win32", api("https://a.example"), False)):
            with self.subTest(platform=platform, provider=provider["id"]), \
                    mock.patch.object(consent.sandbox.sys, "platform", platform):
                self.assertEqual(said in consent.question(provider), expected)

    def test_every_curated_agent_has_its_company(self):
        self.assertEqual(set(consent.COMPANIES), {entry["provider"] for entry in agents.CURATED})


if __name__ == "__main__":
    unittest.main()
