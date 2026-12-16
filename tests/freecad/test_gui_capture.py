# SPDX-License-Identifier: LGPL-3.0-only
"""S3 current-view capture (tools/gui.py) under FreeCADCmd.

Headless there is no 3D view, so the capture paths run against a stand-in FreeCADGui whose view records
every call: that pins which camera and size calls each capture makes. Only a GUI run shows the real image.
"""

import base64
import os
import sys
import types
from unittest import mock

import FreeCAD as App
from _support import DocTestCase

from freecad.maxfcagent.tools import gui

PNG = b"\x89PNG\r\n\x1a\n" + b"view"


class RecordingView:
    """A 3D view: ``saveImage`` writes PNG; any other call (camera, fit, ...) is recorded."""

    def __init__(self):
        self.calls = []
        self.paths = []

    def saveImage(self, path, width, height, background):
        self.calls.append(("saveImage", width, height, background))
        self.paths.append(path)
        with open(path, "wb") as image:
            image.write(PNG)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args: self.calls.append((name, *args))


class GuiCaptureTest(DocTestCase):
    def with_gui(self, view, active=True):
        gui_doc = types.SimpleNamespace(ActiveView=view)
        fake = types.SimpleNamespace(getDocument=lambda name: gui_doc, ActiveDocument=gui_doc if active else None)
        for patch in (mock.patch.object(App, "GuiUp", 1), mock.patch.dict(sys.modules, {"FreeCADGui": fake})):
            patch.start()
            self.addCleanup(patch.stop)

    def assertGuiRequired(self, message_part):
        with self.assertRaises(gui.ToolError) as cm:
            gui.capture_current_view()
        self.assertEqual(cm.exception.code, "gui_required")
        self.assertIn(message_part, cm.exception.message)

    def test_current_view_capture_headless_is_gui_required(self):
        self.assertGuiRequired("needs the FreeCAD GUI")

    def test_current_view_capture_keeps_the_camera_and_the_view_size(self):
        view = RecordingView()
        self.with_gui(view)
        self.assertEqual(gui.capture_current_view(), PNG)
        self.assertEqual(view.calls, [("saveImage", -1, -1, "Current")], "no refit, no camera change, view size")
        self.assertFalse(os.path.exists(view.paths[0]), "the temporary image is removed")

    def test_no_active_3d_view_is_a_clear_message(self):
        for name, view, active in (("no document", None, False), ("not a 3D view", object(), True)):
            with self.subTest(name):
                self.with_gui(view, active)
                self.assertGuiRequired("there is no active 3D view or TechDraw page to capture")
                self.doCleanups()

    def test_view_screenshot_still_orients_fits_and_sizes(self):
        view = RecordingView()
        self.with_gui(view)
        shot = self.call("view.screenshot", {"view": "iso"})
        self.assertEqual(shot, {"mime": "image/png", "data": base64.b64encode(PNG).decode("ascii"),
                                "width": 800, "height": 600})
        self.assertEqual(view.calls, [("viewIsometric",), ("fitAll",), ("saveImage", 800, 600, "Current")])
        view.calls.clear()
        self.call("view.screenshot", {"width": 320, "height": 200})
        self.assertEqual(view.calls, [("fitAll",), ("saveImage", 320, 200, "Current")])
        self.assertFalse(any(os.path.exists(path) for path in view.paths))

    def test_page_screenshot_headless_is_gui_required(self):
        page = self.call("techdraw.page", {})["name"]
        err = self.call_error("view.screenshot", {"page": page})
        self.assertEqual(err.code, "gui_required")
        self.assertIn("needs the FreeCAD GUI", err.message)

    def test_page_screenshot_takes_no_camera_view(self):
        page = self.call("techdraw.page", {})["name"]
        view = RecordingView()
        self.with_gui(view)
        err = self.call_error("view.screenshot", {"page": page, "view": "iso"})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.view"))
        self.assertIn("a page has no camera", err.message)
        self.assertEqual(view.calls, [], "nothing is captured")

    def test_page_screenshot_of_an_unknown_page_lists_the_pages(self):
        page = self.call("techdraw.page", {})["name"]
        view = RecordingView()
        self.with_gui(view)
        err = self.call_error("view.screenshot", {"page": "Pgae"})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.page"))
        self.assertEqual(err.details["options"], [page])
        self.assertEqual(view.calls, [], "nothing is captured")

    def test_page_screenshot_of_a_page_without_template_says_so(self):
        page = self.doc.addObject("TechDraw::DrawPage", "Bare").Name
        view = RecordingView()
        self.with_gui(view)
        err = self.call_error("view.screenshot", {"page": page})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.page"))
        self.assertIn("has no template", err.message)
        self.assertEqual(view.calls, [], "nothing is captured")

    def test_page_screenshot_size_limits_are_in_the_schema(self):
        page = self.call("techdraw.page", {})["name"]
        for size in ({"width": 15}, {"height": 4097}):
            with self.subTest(size):
                self.assertEqual(self.call_error("view.screenshot", dict(page=page, **size)).code, "invalid_params")

    def test_headless_capture_message_names_no_view_kind(self):
        self.assertGuiRequired("capturing a view needs the FreeCAD GUI")

    def test_page_supersampling_stays_bounded(self):
        # Drawn at least 1600 px wide for thin hatching, but never past MAX_SIZE x MAX_SIZE pixels in all.
        self.assertEqual(gui._supersample(800, 566), 2)
        self.assertEqual(gui._supersample(2000, 1414), 1)
        for width, height in ((16, 4096), (50, 4096), (4096, 16), (16, 16)):
            with self.subTest(width=width, height=height):
                factor = gui._supersample(width, height)
                self.assertGreaterEqual(factor, 1)
                self.assertLessEqual(width * factor * height * factor, gui.MAX_SIZE * gui.MAX_SIZE)
