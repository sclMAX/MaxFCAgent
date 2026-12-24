"""S1 UI text goes through FreeCAD's translator (freecad/maxfcagent/i18n.py): each chat module's labels, tooltips
and messages are translated, and without FreeCAD.Qt (the host, a bare freecadcmd stub) the English text stays."""

# Audited: a folder name to show, an npx plan shows none and nothing is written there (added nosec B108)
import importlib
import os
import sys
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import i18n  # noqa: E402

CALLS = []


def marked(context, text):
    """A translator that shows which text it got: "‹New chat›"."""
    CALLS.append((context, text))
    return "‹%s›" % text


def freecad_with_translator():
    return types.SimpleNamespace(Qt=types.SimpleNamespace(translate=marked))


class _AnyAttribute(type):
    """A stub Qt class: subclassable, and any attribute (Qt.AlignmentFlag.AlignLeft, QEvent.Type) is a mock."""

    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return mock.MagicMock()


class _QtStub(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        cls = _AnyAttribute(name, (), {})
        setattr(self, name, cls)
        return cls


def load_translated(name):
    """Import ``freecad.maxfcagent.chat.<name>`` afresh under Qt stubs and the marking translator."""
    qt = {part: _QtStub("PySide." + part) for part in ("QtCore", "QtGui", "QtSvg", "QtWidgets")}
    modules = {"PySide": types.SimpleNamespace(**qt), **{"PySide." + part: module for part, module in qt.items()},
               "FreeCAD": freecad_with_translator()}
    importlib.import_module("freecad.maxfcagent.chat.theme")  # imported for good, not under the stubs
    with mock.patch.dict(sys.modules, modules):  # also drops the modules imported under the stubs
        for module in ("markup", "markup_editor", name):
            sys.modules.pop("freecad.maxfcagent.chat." + module, None)
        loaded = importlib.import_module("freecad.maxfcagent.chat." + name)
    chat = sys.modules["freecad.maxfcagent.chat"]
    for module in ("markup", "markup_editor", name):
        vars(chat).pop(module, None)
    return loaded


class HelperTests(unittest.TestCase):
    def test_without_freecad_the_text_stays_english(self):
        with mock.patch.dict(sys.modules):
            sys.modules.pop("FreeCAD", None)
            self.assertEqual(i18n.translate("MaxFCAgent", "New chat"), "New chat")

    def test_a_freecad_without_qt_keeps_the_text(self):
        with mock.patch.dict(sys.modules, {"FreeCAD": types.SimpleNamespace(Console=None)}):
            self.assertEqual(i18n.translate("MaxFCAgent", "New chat"), "New chat")

    def test_freecad_qt_translates_with_the_context(self):
        CALLS.clear()
        with mock.patch.dict(sys.modules, {"FreeCAD": freecad_with_translator()}):
            self.assertEqual(i18n.translate("MaxFCAgent", "New chat"), "‹New chat›")
        self.assertEqual(CALLS, [("MaxFCAgent", "New chat")])

    def test_noop_marks_without_translating(self):
        with mock.patch.dict(sys.modules, {"FreeCAD": freecad_with_translator()}):
            self.assertEqual(i18n.QT_TRANSLATE_NOOP("MaxFCAgent_OpenChat", "Agent chat"), "Agent chat")


class ModuleTextTests(unittest.TestCase):
    def setUp(self):  # text built when a function runs is translated then, not at import
        translator = mock.patch.dict(sys.modules, {"FreeCAD": freecad_with_translator()})
        translator.start()
        self.addCleanup(translator.stop)

    def test_top_bar(self):
        topbar = load_translated("topbar")
        self.assertEqual(topbar.NEW_CHAT, "‹New chat›")
        self.assertEqual(topbar.NEW_CHAT_TOOLTIP, "‹Stop this agent and start a fresh agent and session›")
        items, _ = topbar.provider_items([], None)
        self.assertEqual(items, [("‹Add…›", "settings:add")])  # the data stays a protocol key
        self.assertEqual(topbar.agent_label([], "x", None), "‹Agent›")

    def test_composer(self):
        composer = load_translated("composer")
        self.assertEqual(composer.HINT, "‹Enter sends · Shift+Enter new line · Esc stops›")
        self.assertEqual(composer.COMMANDS[0][:3], ("screenshot_button", "‹Screenshot›",
                                                     "‹attach the 3D view as you see it to the next message›"))
        self.assertEqual(composer.send_button(False, True)["tooltip"], "‹Send (Enter)›")
        self.assertEqual(composer.send_button(True, True)["tooltip"], "‹Stop (Esc)›")
        self.assertEqual(composer.selection_label("Box"), "‹Selection: Box›")
        self.assertEqual(composer.attachment_view({"name": "a.png", "png": b"x"})["remove_tooltip"], "‹Remove a.png›")

    def test_markup_editor(self):
        editor = load_translated("markup_editor")
        self.assertEqual(editor.TOOLS[1], ("pen", "‹Pen›", "‹Pen: drag to draw freehand›"))
        self.assertEqual([name for name, _ in editor.COLORS], ["‹Red›", "‹Yellow›", "‹Green›", "‹Blue›"])
        self.assertEqual([name for name, _ in editor.WIDTHS], ["‹Thin›", "‹Medium›", "‹Thick›"])

    def test_transcript(self):
        transcript = load_translated("transcript")
        self.assertEqual(transcript.group_summary([("a", "completed")])[0], "‹⚙ 1 step›")
        self.assertEqual(transcript.group_summary([("a", "running"), ("b", "completed")]),
                         ("‹⚙ 2 steps›", [("‹◌ running›", transcript.RUNNING)]))
        self.assertEqual(transcript.working_text(5), "‹working… 5 s · Esc stops›")

    def test_install_dialog(self):
        dialog = load_translated("install_dialog")
        self.assertEqual(dialog.SIGN_IN_NOTE, "‹The agent may ask you to sign in on first use.›")
        self.assertEqual(dialog.READING, "‹Reading the ACP registry…›")
        plan = {"kind": "npx", "title": "Gemini CLI", "version": "1.0", "package": "@google/gemini-cli", "node": None}
        self.assertEqual(dialog.rows(plan, "/tmp"), [  # nosec B108
            ("‹Agent›", "Gemini CLI 1.0"),
            ("‹From›", "‹npm package @google/gemini-cli, run with npx (it downloads the package on first start)›"),
            ("Node.js", "‹not found›")])
        self.assertIn(("‹Installed version›", "0.9"), dialog.rows(plan, "/tmp", "0.9"))  # nosec B108

    def test_api_dialog(self):
        dialog = load_translated("api_dialog")
        self.assertEqual(dialog.OTHER, "‹Other›")
        self.assertEqual(dialog.key_note("https://api.example.com"), "‹This provider needs a key.›")
        self.assertEqual(dialog.fill(None, "DeepSeek", ""), ("", ""))  # a preset's name is not translated


if __name__ == "__main__":
    unittest.main()
