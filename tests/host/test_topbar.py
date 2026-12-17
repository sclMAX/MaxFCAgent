"""S1, S3, S6, S7 chat top bar decisions (freecad/maxfcagent/chat/topbar.py) without Qt: combo contents, the
agent label, the context line and the stylesheet."""

import importlib
import os
import re
import sys
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import theme  # noqa: E402


class _QtStub(types.ModuleType):
    """A PySide module for import only: every name is an empty class (the widgets are not built here)."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        cls = type(name, (), {})
        setattr(self, name, cls)
        return cls


def load_topbar():
    qt = {name: _QtStub("PySide." + name) for name in ("QtCore", "QtGui", "QtWidgets")}
    modules = {"PySide": types.SimpleNamespace(**qt), **{"PySide." + name: module for name, module in qt.items()}}
    with mock.patch.dict(sys.modules, modules):  # also drops the modules imported under the stubs
        sys.modules.pop("freecad.maxfcagent.chat.topbar", None)
        return importlib.import_module("freecad.maxfcagent.chat.topbar")


topbar = load_topbar()

DARK = {
    "window": (37, 42, 58), "base": (28, 32, 48), "alternate_base": (44, 50, 68), "text": (220, 224, 232),
    "window_text": (220, 224, 232), "button": (58, 74, 102), "button_text": (230, 234, 240),
    "highlight": (48, 140, 198), "highlighted_text": (255, 255, 255), "mid": (70, 76, 94),
    "placeholder_text": (120, 128, 146),
}
LIGHT = {
    "window": (239, 239, 239), "base": (255, 255, 255), "alternate_base": (247, 247, 247), "text": (20, 20, 20),
    "window_text": (20, 20, 20), "button": (225, 225, 225), "button_text": (20, 20, 20),
    "highlight": (48, 140, 198), "highlighted_text": (255, 255, 255), "mid": (160, 160, 160),
    "placeholder_text": (128, 128, 128),
}
PROVIDERS = [{"id": "claude", "name": "Claude", "argv": ["/bin/claude-agent-acp"]},
             {"id": "codex", "name": "Codex", "argv": ["/bin/codex-acp"]}]
# As ChatController.config_option returns it: grouped values already flattened.
MODEL = {"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "opus",
         "options": [{"value": "default", "name": "Default (recommended)"}, {"value": "opus", "name": "Opus"},
                     {"value": "sonnet"}]}


class ProviderItemsTest(unittest.TestCase):
    def test_names_with_ids_and_the_current_one_selected(self):
        self.assertEqual(topbar.provider_items(PROVIDERS, "codex"), ([("Claude", "claude"), ("Codex", "codex")], 1))

    def test_none_offered_is_empty_with_nothing_selected(self):
        self.assertEqual(topbar.provider_items([], None), ([], -1))

    def test_not_installed_agents_follow_as_install_entries(self):
        missing = [{"id": "gemini", "name": "Gemini"}, {"id": "antigravity", "name": "Antigravity"}]
        self.assertEqual(topbar.provider_items(PROVIDERS, "codex", missing), (
            [("Claude", "claude"), ("Codex", "codex"), ("Gemini — install…", "install:gemini"),
             ("Antigravity — install…", "install:antigravity")], 1))
        self.assertEqual(topbar.provider_items([], None, missing[:1]), ([("Gemini — install…", "install:gemini")], -1))

    def test_an_install_entry_names_the_agent_to_install(self):
        self.assertEqual(topbar.install_target("install:gemini"), "gemini")
        self.assertIsNone(topbar.install_target("gemini"))
        self.assertIsNone(topbar.install_target(None))


class OptionItemsTest(unittest.TestCase):
    def test_an_option_the_agent_does_not_offer_hides_the_combo(self):
        self.assertIsNone(topbar.option_items(None))

    def test_value_names_in_order_with_the_current_value_selected(self):
        self.assertEqual(topbar.option_items(MODEL), (
            [("Default (recommended)", "default"), ("Opus", "opus"), ("sonnet", "sonnet")], 1))

    def test_a_current_value_that_is_not_offered_selects_nothing(self):
        self.assertEqual(topbar.option_items(dict(MODEL, currentValue="haiku"))[1], -1)

    def test_an_option_without_values_is_an_empty_combo(self):
        self.assertEqual(topbar.option_items({"id": "model", "currentValue": "x"}), ([], -1))


class AgentLabelTest(unittest.TestCase):
    def test_provider_and_current_model_names(self):
        self.assertEqual(topbar.agent_label(PROVIDERS, "claude", MODEL), "Claude · Opus")

    def test_provider_only_when_the_agent_offers_no_model(self):
        self.assertEqual(topbar.agent_label(PROVIDERS, "codex", None), "Codex")

    def test_agent_when_no_provider_is_known(self):
        self.assertEqual(topbar.agent_label([], None, None), "Agent")
        self.assertEqual(topbar.agent_label([], None, MODEL), "Agent · Opus")

    def test_a_model_value_without_a_name_shows_its_value(self):
        self.assertEqual(topbar.agent_label(PROVIDERS, "claude", dict(MODEL, currentValue="sonnet")),
                         "Claude · sonnet")


class ContextLineTest(unittest.TestCase):
    def test_document_and_folder_as_in_the_artboard(self):
        self.assertEqual(topbar.context_line("Placa.FCStd", "/home/max/Documentos/placas"),
                         "Placa.FCStd · /home/max/Documentos/placas")

    def test_folder_only_without_a_document(self):
        self.assertEqual(topbar.context_line("", "/home/max"), "/home/max")

    def test_empty_before_any_session(self):
        self.assertEqual(topbar.context_line("", ""), "")


class TextsTest(unittest.TestCase):
    def test_buttons_and_the_provider_tooltip(self):
        self.assertEqual(topbar.NEW_CHAT, "New chat")
        self.assertFalse(hasattr(topbar, "UNDO_TURN"), "a turn is undone from the transcript's ↶ undo link")
        self.assertIn("Changing the provider starts a new chat", topbar.PROVIDER_TOOLTIP)


class StylesheetTest(unittest.TestCase):
    def test_every_color_comes_from_the_palette_tokens(self):
        for roles in (DARK, LIGHT):
            tokens = theme.tokens(roles)
            qss = topbar.stylesheet(tokens)
            used = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", qss))
            self.assertTrue(used)
            self.assertLessEqual(used, {v for k, v in tokens.items() if k != "is_dark"})

    def test_a_palette_switch_changes_the_stylesheet(self):
        self.assertNotEqual(topbar.stylesheet(theme.tokens(DARK)), topbar.stylesheet(theme.tokens(LIGHT)))


if __name__ == "__main__":
    unittest.main()
