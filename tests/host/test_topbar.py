"""S1, S3, S6, S7 chat top bar decisions (freecad/maxfcagent/chat/topbar.py) without Qt: combo contents, the
agent label, the context line and the stylesheet."""

import importlib
import os
import re
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: host_os, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from host_os import native  # noqa: E402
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
    def test_offered_names_with_ids_then_add_and_the_current_one_selected(self):
        self.assertEqual(topbar.provider_items(PROVIDERS, "codex"), (
            [("Claude", "claude"), ("Codex", "codex"), ("Add…", "settings:add")], 1))

    def test_a_long_name_is_elided(self):
        items, _ = topbar.provider_items([{"name": "n" * 40, "id": "a"}, {"name": "n" * 41, "id": "b"}], "a")
        self.assertEqual([name for name, _ in items[:2]], ["n" * 40, "n" * 39 + "…"])

    def test_none_offered_is_only_add_with_nothing_selected(self):
        self.assertEqual(topbar.provider_items([], None), ([("Add…", "settings:add")], -1))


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


    def test_the_tooltip_lists_the_folders_given_to_the_chat(self):
        self.assertEqual(topbar.context_tooltip("a.FCStd · /p", []), "a.FCStd · /p")
        self.assertEqual(topbar.context_tooltip("a.FCStd · /p", ["/x", "/y"]),
                         "a.FCStd · /p\nFolders given to this chat:\n/x\n/y")


class ShortContextTest(unittest.TestCase):
    def test_the_home_folder_is_a_tilde(self):
        placas, maxim, data = native("/home/max/placas"), native("/home/maxim/placas"), native("/data/home/max/x")
        for text, shown in (("a.FCStd · " + placas, "a.FCStd · " + os.path.join("~", "placas")),
                            (native("/home/max"), "~"), (maxim, maxim), (data, data), ("", "")):
            with self.subTest(text):
                self.assertEqual(topbar.short_context(text, native("/home/max")), shown)


class FolderEntriesTest(unittest.TestCase):
    def test_the_chats_folder_then_those_of_the_settings_then_the_given_ones(self):
        home, given = native("/home/max"), native("/data/R&D")
        own, lib, img = (os.path.join(home, name) for name in ("p", "lib", "img"))
        self.assertEqual(topbar.folder_entries("a.FCStd · " + own, [(lib, True), (img, False)], [given], home), [
            (os.path.join("~", "p") + " (the chat's folder)", own, False),
            (os.path.join("~", "lib") + " (read only)", lib, True), (os.path.join("~", "img"), img, True),
            (native("/data/R&&D") + " (this chat only)", given, True)])

    def test_the_chats_folder_is_not_repeated(self):
        self.assertEqual(topbar.folder_entries("/p", [("/p", False)], [], "/home/max"),
                         [("/p (the chat's folder)", "/p", False)])

    def test_a_given_folder_that_is_in_the_settings_too_is_not_repeated(self):
        self.assertEqual(topbar.folder_entries("", [("/x", False)], ["/x"], "/home/max"), [("/x", "/x", True)])

    def test_only_the_given_ones_without_a_folder_in_the_context_line(self):
        self.assertEqual(topbar.folder_entries("a.FCStd", [], ["/x"], "/home/max"),
                         [("/x (this chat only)", "/x", True)])

    def test_a_long_path_is_cut_in_the_middle(self):
        [(text, path, _)] = topbar.folder_entries("", [("/" + "a" * 50 + "/" + "b" * 50, False)], [], "/home/max")
        self.assertEqual((len(text), text[:3], text[-3:], len(path)), (topbar.PATH_LENGTH, "/aa", "bbb", 102))


class SessionStateTest(unittest.TestCase):
    def test_what_the_status_dot_says(self):
        for running, up, busy, state in ((False, False, False, "stopped"), (True, False, False, "starting"),
                                         (True, True, False, "ready"), (True, True, True, "working")):
            self.assertEqual(topbar.session_state(running, up, busy), state)
        self.assertEqual(set(topbar.STATES), {"stopped", "starting", "ready", "working"})


class TextsTest(unittest.TestCase):
    def test_buttons_and_the_provider_tooltip(self):
        self.assertEqual(topbar.NEW_CHAT, "New chat")
        self.assertFalse(hasattr(topbar, "UNDO_TURN"), "a turn is undone from the transcript's ↶ undo link")
        self.assertIn("Picking one connects nothing", topbar.PROVIDER_TOOLTIP)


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
