# SPDX-License-Identifier: LGPL-3.0-only
"""A click on a folder's "Read only" switch (freecad/maxfcagent/chat/settings_widgets.py) with Qt's own geometry.
freecadcmd has no Qt GUI application, so the list and the mouse event are stand-ins."""

import types
import unittest

from PySide import QtCore

from freecad.maxfcagent.chat.settings_widgets import FolderDelegate

CHECKED, UNCHECKED = QtCore.Qt.CheckState.Checked, QtCore.Qt.CheckState.Unchecked
LEFT, RIGHT = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.RightButton
PRESS, RELEASE = QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.MouseButtonRelease


class Item:
    state = UNCHECKED

    def checkState(self):  # noqa: N802
        return self.state

    def setCheckState(self, state):  # noqa: N802
        self.state = state


class FolderSwitchTests(unittest.TestCase):
    def setUp(self):
        self.items = [Item(), Item()]

    def send(self, x, y, button=LEFT, kind=RELEASE):
        """An event at ``x``, ``y`` for the second row, 400 x 48 pixels at y 48; whether the delegate took it."""
        event = types.SimpleNamespace(type=lambda: kind, button=lambda: button, position=lambda: QtCore.QPointF(x, y))
        delegate = types.SimpleNamespace(_folders=types.SimpleNamespace(item=self.items.__getitem__))
        option = types.SimpleNamespace(rect=QtCore.QRect(0, 48, 400, 48))
        return FolderDelegate.editorEvent(delegate, event, None, option, types.SimpleNamespace(row=lambda: 1))

    def states(self):
        return [item.state for item in self.items]

    def test_a_click_on_the_switch_turns_that_folder_read_only_and_back(self):
        self.assertTrue(self.send(370, 72))
        self.assertEqual(self.states(), [UNCHECKED, CHECKED])
        self.assertTrue(self.send(370, 72))
        self.assertEqual(self.states(), [UNCHECKED, UNCHECKED])

    def test_anything_else_changes_nothing(self):
        for label, args in (("the path", (100, 72)), ("the switch's text", (330, 72)), ("the row above", (370, 40)),
                            ("the right button", (370, 72, RIGHT)), ("the press", (370, 72, LEFT, PRESS))):
            with self.subTest(label):
                self.assertFalse(self.send(*args))
                self.assertEqual(self.states(), [UNCHECKED, UNCHECKED])


if __name__ == "__main__":
    unittest.main()
