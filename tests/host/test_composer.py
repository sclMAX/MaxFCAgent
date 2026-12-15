"""S1, S2, S6 composer decisions (freecad/maxfcagent/chat/composer.py) without Qt: keys, files, attachments, icons."""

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


def load_composer():
    qt = {name: _QtStub("PySide." + name) for name in ("QtCore", "QtGui", "QtSvg", "QtWidgets")}
    modules = {"PySide": types.SimpleNamespace(**qt), **{"PySide." + name: module for name, module in qt.items()}}
    with mock.patch.dict(sys.modules, modules):  # also drops the modules imported under the stubs
        for name in ("freecad.maxfcagent.chat.composer", "freecad.maxfcagent.chat.markup_editor"):
            sys.modules.pop(name, None)
        return importlib.import_module("freecad.maxfcagent.chat.composer")


composer = load_composer()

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


class FakeUrl:
    def __init__(self, path, local=True):
        self.path, self.local = path, local

    def isLocalFile(self):
        return self.local

    def toLocalFile(self):
        return self.path if self.local else ""


class FakeMime:
    def __init__(self, urls=()):
        self._urls = list(urls)

    def hasUrls(self):
        return bool(self._urls)

    def urls(self):
        return list(self._urls)


class KeyActionTest(unittest.TestCase):
    def test_enter_sends_and_shift_enter_inserts_a_newline_busy_or_not(self):
        for busy in (False, True):
            self.assertEqual(composer.key_action("enter", False, busy), "send")
            self.assertEqual(composer.key_action("enter", True, busy), "newline")

    def test_escape_stops_only_while_busy(self):
        self.assertEqual(composer.key_action("escape", False, True), "stop")
        self.assertEqual(composer.key_action("escape", True, True), "stop")
        self.assertIsNone(composer.key_action("escape", False, False))

    def test_other_keys_are_left_to_the_editor(self):
        self.assertIsNone(composer.key_action("a", False, False))
        self.assertIsNone(composer.key_action(None, True, True))


class SendButtonTest(unittest.TestCase):
    def test_idle_shows_send_enabled_only_when_sending_is_possible(self):
        self.assertEqual(composer.send_button(False, True),
                         {"icon": "send", "tooltip": "Send (Enter)", "busy": False, "enabled": True})
        self.assertEqual(composer.send_button(False, False),
                         {"icon": "send", "tooltip": "Send (Enter)", "busy": False, "enabled": False})

    def test_busy_shows_stop_always_enabled(self):
        for can_send in (False, True):
            self.assertEqual(composer.send_button(True, can_send),
                             {"icon": "stop", "tooltip": "Stop (Esc)", "busy": True, "enabled": True})


class FileFilterTest(unittest.TestCase):
    def test_keeps_pdf_png_and_jpeg_in_any_case_in_order(self):
        paths = ["/a/plan.PDF", "/a/notes.txt", "/a/shot.png", "/a/x.Jpg", "/a/y.jpeg", "/a/model.FCStd", "/a/noext"]
        self.assertEqual(composer.attachable_paths(paths), ["/a/plan.PDF", "/a/shot.png", "/a/x.Jpg", "/a/y.jpeg"])

    def test_accept_drop_returns_the_attachable_local_files(self):
        mime = FakeMime([FakeUrl("/a/plan.pdf"), FakeUrl("/a/readme.md"), FakeUrl("/a/remote.png", local=False),
                         FakeUrl("/a/shot.jpg")])
        self.assertEqual(composer.accept_drop(mime), ["/a/plan.pdf", "/a/shot.jpg"])

    def test_accept_drop_without_files_is_empty(self):
        self.assertEqual(composer.accept_drop(FakeMime()), [])
        self.assertEqual(composer.accept_drop(FakeMime([FakeUrl("/a/readme.md")])), [])


class PasteActionTest(unittest.TestCase):
    def test_image_files_are_attached_as_files_before_any_image_data(self):
        self.assertEqual(composer.paste_action(["/a/shot.png"], True, True), ("files", ["/a/shot.png"]))

    def test_image_data_is_attached_as_an_image(self):
        self.assertEqual(composer.paste_action([], True, True), ("image", None))
        self.assertEqual(composer.paste_action(["/a/readme.md"], True, True), ("image", None))

    def test_text_only_or_attaching_disabled_pastes_text(self):
        self.assertEqual(composer.paste_action([], False, True), ("text", None))
        self.assertEqual(composer.paste_action(["/a/readme.md"], False, True), ("text", None))
        self.assertEqual(composer.paste_action(["/a/shot.png"], True, False), ("text", None))


class PasteNamesTest(unittest.TestCase):
    def test_names_count_up_per_composer(self):
        names = composer.PasteNames()
        self.assertEqual([names.next(), names.next(), names.next()], ["pasted-1.png", "pasted-2.png", "pasted-3.png"])
        self.assertEqual(composer.PasteNames().next(), "pasted-1.png")


class AttachmentViewTest(unittest.TestCase):
    def test_an_image_with_png_bytes_is_a_thumbnail(self):
        view = composer.attachment_view({"name": "markup-2.png", "mimeType": "image/png", "png": b"\x89PNG..."})
        self.assertEqual(view, {"kind": "thumbnail", "name": "markup-2.png",
                                "tooltip": "markup-2.png — click to open in Mark up",
                                "remove_tooltip": "Remove markup-2.png"})

    def test_a_pdf_is_a_chip_with_its_size(self):
        view = composer.attachment_view({"name": "plano-placa.pdf", "mimeType": "application/pdf", "png": None,
                                         "size": 245760})
        self.assertEqual(view, {"kind": "chip", "name": "plano-placa.pdf", "badge": "PDF", "size": "240 KB",
                                "tooltip": "plano-placa.pdf", "remove_tooltip": "Remove plano-placa.pdf"})

    def test_other_files_and_images_without_bytes_are_chips_badged_by_extension(self):
        view = composer.attachment_view({"name": "photo.jpeg", "mimeType": "image/jpeg", "png": None})
        self.assertEqual((view["kind"], view["badge"], view["size"]), ("chip", "JPEG", ""))
        self.assertEqual(composer.attachment_view({"name": "blob", "mimeType": None, "png": None})["badge"], "FILE")

    def test_size_labels(self):
        self.assertEqual(composer.size_label(None), "")
        self.assertEqual(composer.size_label(0), "0 B")
        self.assertEqual(composer.size_label(1023), "1023 B")
        self.assertEqual(composer.size_label(1024), "1 KB")
        self.assertEqual(composer.size_label(245760), "240 KB")
        self.assertEqual(composer.size_label(1572864), "1.5 MB")


class SelectionLabelTest(unittest.TestCase):
    def test_label_names_the_selection_and_is_empty_without_one(self):
        self.assertEqual(composer.selection_label("Pad001 · Face6"), "Selection: Pad001 · Face6")
        self.assertEqual(composer.selection_label(""), "")
        self.assertEqual(composer.selection_label(None), "")


class IconTest(unittest.TestCase):
    def test_recolor_replaces_every_current_color(self):
        svg = '<svg><path stroke="currentColor"/><rect fill="currentColor"/></svg>'
        self.assertEqual(composer.recolor_svg(svg, "#a1b2c3"),
                         '<svg><path stroke="#a1b2c3"/><rect fill="#a1b2c3"/></svg>')

    def test_every_icon_exists_and_is_recolored_by_the_theme(self):
        self.assertEqual(set(composer.ICONS), {"screenshot", "markup", "attach", "note", "send", "stop", "remove",
                                              "selection", "drop"})
        for name in composer.ICONS:
            with self.subTest(icon=name):
                svg = composer.icon_svg(name, "#123456")
                self.assertIn("<svg", svg)
                self.assertIn("#123456", svg)
                self.assertNotIn("currentColor", svg)


class StylesheetTest(unittest.TestCase):
    def test_every_color_comes_from_the_palette_tokens(self):
        for roles in (DARK, LIGHT):
            tokens = theme.tokens(roles)
            qss = composer.stylesheet(tokens)
            used = set(re.findall(r"#[0-9a-fA-F]{6}\b", qss))
            self.assertTrue(used)
            self.assertLessEqual(used, {value for value in tokens.values() if isinstance(value, str)})

    def test_a_palette_switch_changes_the_stylesheet(self):
        self.assertNotEqual(composer.stylesheet(theme.tokens(DARK)), composer.stylesheet(theme.tokens(LIGHT)))


class TextsTest(unittest.TestCase):
    def test_commands_hint_and_placeholder(self):
        self.assertEqual([command[1] for command in composer.COMMANDS],
                         ["Screenshot", "Mark up…", "Attach file…", "Add note"])
        self.assertEqual(composer.HINT, "Enter sends · Shift+Enter new line · Esc stops")
        self.assertEqual(composer.PLACEHOLDER, "Ask the agent… (Ctrl+V pastes images)")
        self.assertEqual(composer.DROP_TEXT, "Drop PDF or images to attach")


if __name__ == "__main__":
    unittest.main()
