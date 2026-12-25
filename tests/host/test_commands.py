# SPDX-License-Identifier: LGPL-3.0-only
"""S8 (odd/tasks/release-0.1.md): the Start agent bridge command warns and asks before it starts the bridge. FreeCAD,
FreeCADGui and PySide are stand-ins."""

import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import test_annotation_commands  # noqa: E402


class StartBridgeTest(test_annotation_commands.GuiStubTestCase):
    def setUp(self):
        super().setUp()
        self.answer = "no"
        self.questions = []

        def warning(*args):
            self.questions.append(args)
            return self.answer

        sys.modules["PySide"].QtWidgets.QMessageBox = types.SimpleNamespace(
            warning=warning, StandardButton=types.SimpleNamespace(Yes=_Flag("yes"), No=_Flag("no")))
        patcher = mock.patch.object(self.commands.gui_bridge, "start")
        self.start = patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_says_what_a_program_can_do_and_starts_only_on_yes(self):
        self.commands.StartBridge().Activated()
        parent, title, text, choices, default = self.questions[0]
        self.assertEqual((parent, title, choices, default), (self.main_window, "MaxFCAgent", "yes|no", "no"))
        for words in ("Any agent or program of your user", "inspect and change the open documents",
                      "read and write files in the allowed folders", "Start"):
            self.assertIn(words, text)
        self.start.assert_not_called()
        self.answer = "yes"
        self.commands.StartBridge().Activated()
        self.start.assert_called_once_with()


class _Flag(str):
    def __or__(self, other):
        return "%s|%s" % (self, other)


if __name__ == "__main__":
    unittest.main()
