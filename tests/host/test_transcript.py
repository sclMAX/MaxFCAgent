"""S2, S5-S7 chat transcript (freecad/maxfcagent/chat/transcript.py): its Qt-free decisions, without Qt.

The module defines a QScrollArea subclass, so it is imported with a minimal PySide stub; only its Qt-free
functions run here. tools/freecadcmd-locked runs the widget itself.
"""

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


def _import_transcript():
    qtwidgets = types.SimpleNamespace(**{name: type(name, (), {}) for name in (
        "QScrollArea", "QFrame", "QWidget", "QLabel", "QPushButton")})
    qtcore = types.SimpleNamespace(QEvent=mock.MagicMock(), Qt=mock.MagicMock(), QTimer=mock.MagicMock())
    qtgui = types.SimpleNamespace(QPixmap=mock.MagicMock())
    modules = {"PySide": types.SimpleNamespace(QtCore=qtcore, QtGui=qtgui, QtWidgets=qtwidgets),
               "PySide.QtCore": qtcore, "PySide.QtGui": qtgui, "PySide.QtWidgets": qtwidgets}
    name = "freecad.maxfcagent.chat.transcript"
    with mock.patch.dict(sys.modules, modules):
        sys.modules.pop(name, None)
        module = importlib.import_module(name)
    sys.modules.pop(name, None)
    return module


transcript = _import_transcript()

DARK = {
    "window": (37, 42, 58), "base": (28, 32, 48), "alternate_base": (44, 50, 68), "text": (87, 199, 217),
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


def tool(call_id, status="completed", command=None, title="call_command"):
    return {"kind": "tool", "id": call_id, "title": title, "status": status, "toolKind": "other",
            "command": command}


class RenderItemsTest(unittest.TestCase):
    def test_each_message_is_one_item_and_consecutive_tools_fold_into_one_group(self):
        entries = [
            {"kind": "info", "text": "Session ready."},
            {"kind": "user", "text": "Read my notes", "attachments": [], "selection": "Pad001 · Face6"},
            tool("t1", command="annotation.list"), tool("t2", title="Read file"),
            {"kind": "agent", "text": "**3 notes**"},
            tool("t3", command="partdesign.pocket"),
            {"kind": "error", "text": "Cannot attach plano.dwg."},
        ]
        self.assertEqual(transcript.render_items(entries), [
            {"kind": "info", "text": "Session ready."},
            {"kind": "user", "text": "Read my notes", "attachments": (), "selection": "Pad001 · Face6"},
            {"kind": "tools", "key": "t1",
             "steps": (("annotation.list", "completed"), ("Read file", "completed"))},
            {"kind": "agent", "text": "**3 notes**"},
            {"kind": "tools", "key": "t3", "steps": (("partdesign.pocket", "completed"),)},
            {"kind": "error", "text": "Cannot attach plano.dwg."},
        ])

    def test_a_step_shows_the_command_when_present_else_the_title(self):
        items = transcript.render_items([tool("a", command="partdesign.pad"), tool("b", command=None, title="Bash"),
                                         tool("c", command="", title="Edit")])
        self.assertEqual(items[0]["steps"], (("partdesign.pad", "completed"), ("Bash", "completed"),
                                             ("Edit", "completed")))

    def test_user_attachments_keep_name_mime_and_data(self):
        entry = {"kind": "user", "text": "Here", "selection": "",
                 "attachments": [{"name": "markup-1.png", "mimeType": "image/png", "data": "iVBO"},
                                 {"name": "plano.pdf", "mimeType": "application/pdf", "data": None}]}
        [item] = transcript.render_items([entry])
        self.assertEqual(item["attachments"], (("markup-1.png", "image/png", "iVBO"),
                                               ("plano.pdf", "application/pdf", None)))

    def test_old_entries_without_the_new_keys_are_tolerated(self):
        entries = [{"kind": "user", "text": "hi"}, {"kind": "tool", "id": "x"}, {"kind": "agent"},
                   {"kind": "user", "text": "again", "attachments": None, "selection": None},
                   {"kind": "weird", "text": "shown as info"}]
        self.assertEqual(transcript.render_items(entries), [
            {"kind": "user", "text": "hi", "attachments": (), "selection": ""},
            {"kind": "tools", "key": "x", "steps": (("tool call", "pending"),)},
            {"kind": "agent", "text": ""},
            {"kind": "user", "text": "again", "attachments": (), "selection": ""},
            {"kind": "info", "text": "shown as info"},
        ])

    def test_a_group_without_an_id_is_keyed_by_its_position(self):
        entries = [{"kind": "info", "text": "a"}, {"kind": "tool", "id": None, "status": "completed"}]
        self.assertEqual(transcript.render_items(entries)[1]["key"], "group-1")

    def test_items_are_snapshots_so_a_growing_entry_shows_as_a_change(self):
        entries = [{"kind": "agent", "text": "Hel"}, tool("t", status="pending")]
        old = transcript.render_items(entries)
        entries[0]["text"] += "lo"
        entries[1]["status"] = "completed"
        self.assertEqual(old, [{"kind": "agent", "text": "Hel"},
                               {"kind": "tools", "key": "t", "steps": (("call_command", "pending"),)}])


class GroupSummaryTest(unittest.TestCase):
    def test_all_completed_is_a_check(self):
        steps = (("a", "completed"),) * 5
        self.assertEqual(transcript.group_summary(steps), ("⚙ 5 steps", [("✓", "done")]))

    def test_one_step_is_singular(self):
        self.assertEqual(transcript.group_summary((("a", "completed"),)), ("⚙ 1 step", [("✓", "done")]))

    def test_any_pending_or_in_progress_step_shows_it_is_running(self):
        for status in ("pending", "in_progress"):
            steps = (("a", "completed"), ("b", status))
            self.assertEqual(transcript.group_summary(steps), ("⚙ 2 steps", [("◌ running", "running")]), status)

    def test_failed_steps_show_the_passed_count_green_and_the_failed_count_red(self):
        steps = (("a", "completed"),) * 38 + (("b", "failed"),) * 6
        self.assertEqual(transcript.group_summary(steps), ("⚙ 44 steps", [("38 ✓", "done"), ("6 ✗", "failed")]))

    def test_all_failed_shows_only_the_failures(self):
        steps = (("a", "failed"), ("b", "failed"))
        self.assertEqual(transcript.group_summary(steps), ("⚙ 2 steps", [("2 ✗", "failed")]))

    def test_running_wins_over_failed_while_the_group_is_still_going(self):
        steps = (("a", "failed"), ("b", "in_progress"))
        self.assertEqual(transcript.group_summary(steps)[1], [("◌ running", "running")])

    def test_each_step_has_a_status_symbol(self):
        self.assertEqual(transcript.step_symbol("completed"), ("✓", "done"))
        self.assertEqual(transcript.step_symbol("failed"), ("✗", "failed"))
        self.assertEqual(transcript.step_symbol("in_progress"), ("◌", "running"))
        self.assertEqual(transcript.step_symbol("pending"), ("◌", "running"))
        self.assertEqual(transcript.step_symbol("something new"), ("◌", "running"))


class ElapsedTest(unittest.TestCase):
    def test_seconds_under_a_minute(self):
        self.assertEqual(transcript.format_elapsed(0), "0 s")
        self.assertEqual(transcript.format_elapsed(12.9), "12 s")
        self.assertEqual(transcript.format_elapsed(59.99), "59 s")

    def test_minutes_and_padded_seconds(self):
        self.assertEqual(transcript.format_elapsed(60), "1 min 00 s")
        self.assertEqual(transcript.format_elapsed(125), "2 min 05 s")

    def test_a_clock_going_backwards_shows_zero(self):
        self.assertEqual(transcript.format_elapsed(-3), "0 s")

    def test_working_text(self):
        self.assertEqual(transcript.working_text(12.4), "working… 12 s · Esc stops")


class DiffTest(unittest.TestCase):
    A, B = {"kind": "agent", "text": "a"}, {"kind": "agent", "text": "ab"}
    U, I = {"kind": "user", "text": "u", "attachments": (), "selection": ""}, {"kind": "info", "text": "i"}

    def test_nothing_changed_touches_nothing(self):
        self.assertEqual(transcript.diff_items([self.U, self.A], [self.U, self.A]),
                         transcript.Diff([], [], [], []))

    def test_a_growing_last_entry_updates_only_that_index(self):
        self.assertEqual(transcript.diff_items([self.U, self.A], [self.U, self.B]),
                         transcript.Diff(update=[1], replace=[], append=[], remove=[]))

    def test_new_entries_are_appended(self):
        self.assertEqual(transcript.diff_items([self.U], [self.U, self.A, self.I]),
                         transcript.Diff(update=[], replace=[], append=[1, 2], remove=[]))

    def test_a_shorter_list_removes_the_tail(self):
        self.assertEqual(transcript.diff_items([self.U, self.A, self.I], [self.U]),
                         transcript.Diff(update=[], replace=[], append=[], remove=[1, 2]))

    def test_a_different_kind_at_an_index_is_replaced(self):
        self.assertEqual(transcript.diff_items([self.I, self.A], [self.U, self.B]),
                         transcript.Diff(update=[1], replace=[0], append=[], remove=[]))


class UndoTest(unittest.TestCase):
    ITEMS = [{"kind": "user"}, {"kind": "agent"}, {"kind": "tools"}, {"kind": "agent"}, {"kind": "info"}]

    def test_undo_goes_under_the_last_agent_bubble(self):
        self.assertEqual(transcript.undo_index(self.ITEMS, can_undo=True, busy=False), 3)

    def test_no_undo_when_the_controller_cannot_undo(self):
        self.assertIsNone(transcript.undo_index(self.ITEMS, can_undo=False, busy=False))

    def test_no_undo_while_a_turn_runs(self):
        self.assertIsNone(transcript.undo_index(self.ITEMS, can_undo=True, busy=True))

    def test_no_undo_without_an_agent_bubble(self):
        self.assertIsNone(transcript.undo_index([{"kind": "user"}], can_undo=True, busy=False))


class PermissionRoleTest(unittest.TestCase):
    def test_allow_once_is_primary_rejects_are_deny_others_plain(self):
        self.assertEqual(transcript.permission_role("allow_once"), "primary")
        self.assertEqual(transcript.permission_role("allow_always"), "plain")
        self.assertEqual(transcript.permission_role("reject_once"), "deny")
        self.assertEqual(transcript.permission_role("reject_always"), "deny")
        self.assertEqual(transcript.permission_role(None), "plain")


class ScrollTest(unittest.TestCase):
    def test_at_bottom_allows_a_few_pixels_of_slack(self):
        self.assertTrue(transcript.is_at_bottom(100, 100))
        self.assertTrue(transcript.is_at_bottom(97, 100))
        self.assertFalse(transcript.is_at_bottom(50, 100))
        self.assertTrue(transcript.is_at_bottom(0, 0))


class StylesheetTest(unittest.TestCase):
    def test_every_color_comes_from_the_palette_tokens(self):
        for roles in (DARK, LIGHT):
            tokens = theme.tokens(roles)
            qss = transcript.stylesheet(tokens, 10)
            allowed = {value for key, value in tokens.items() if key != "is_dark"}
            for color in re.findall(r"#[0-9a-fA-F]{3,8}\b", qss):
                self.assertIn(color, allowed)
            for r, g, b in re.findall(r"rgba\((\d+),\s*(\d+),\s*(\d+),", qss):
                self.assertIn(theme.hex_color((int(r), int(g), int(b))), allowed)

    def test_dark_and_light_palettes_give_different_stylesheets(self):
        self.assertNotEqual(transcript.stylesheet(theme.tokens(DARK), 10),
                            transcript.stylesheet(theme.tokens(LIGHT), 10))


if __name__ == "__main__":
    unittest.main()
