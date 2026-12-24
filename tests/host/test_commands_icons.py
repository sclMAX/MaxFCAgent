# SPDX-License-Identifier: LGPL-3.0-only
"""S3: every MaxFCAgent command has an SVG icon with explicit colours, with stubbed FreeCAD and FreeCADGui."""

# Audited: the XML parsed is this repository's own icons (added nosec B314 B405)
import importlib
import os
import sys
import types
import unittest
import xml.etree.ElementTree as ET  # nosec B405
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)


class CommandIconsTest(unittest.TestCase):
    def setUp(self):
        self.added = {}
        modules = {
            "FreeCAD": types.SimpleNamespace(ActiveDocument=None, GuiUp=True, Console=mock.MagicMock(),
                                             ParamGet=lambda path: mock.MagicMock()),
            "FreeCADGui": types.SimpleNamespace(addCommand=lambda name, command: self.added.update({name: command})),
            "PySide": types.SimpleNamespace(QtCore=types.SimpleNamespace(QTimer=mock.MagicMock())),
        }
        modules["PySide.QtCore"] = modules["PySide"].QtCore
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("freecad.maxfcagent.commands", "freecad.maxfcagent.gui_bridge", "freecad.maxfcagent.annotations"):
            sys.modules.pop(name, None)
            self.addCleanup(sys.modules.pop, name, None)

    def test_every_command_has_an_svg_pixmap_with_explicit_colours(self):
        commands = importlib.import_module("freecad.maxfcagent.commands")
        commands.register()
        self.assertEqual(sorted(self.added), sorted(commands.COMMANDS))
        pixmaps = set()
        for name in commands.COMMANDS:
            with self.subTest(command=name):
                resources = self.added[name].GetResources()
                self.assertTrue(resources["MenuText"] and resources["ToolTip"])
                pixmap = resources["Pixmap"]
                self.assertTrue(os.path.isabs(pixmap), pixmap)
                self.assertTrue(pixmap.endswith(".svg") and os.path.isfile(pixmap), pixmap)
                with open(pixmap, encoding="utf-8") as fh:
                    text = fh.read()
                self.assertEqual(ET.fromstring(text).tag, "{http://www.w3.org/2000/svg}svg")  # nosec B314
                self.assertNotIn("currentColor", text)
                self.assertIn("SPDX-License-Identifier: LGPL-3.0-only", text)
                pixmaps.add(pixmap)
        self.assertEqual(len(pixmaps), len(commands.COMMANDS), "one icon per command")


if __name__ == "__main__":
    unittest.main()
