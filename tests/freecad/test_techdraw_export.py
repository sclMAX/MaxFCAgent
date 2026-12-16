# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.export (S2 export, S4), driven through the public registry API."""

import os
import shutil
import tempfile

from _support import DocTestCase


class TechDrawExportTest(DocTestCase):
    def setUp(self):
        super().setUp()
        self.body = self.make_plate()[0]
        self.page = self.call("techdraw.page", {})["name"]
        self.call("techdraw.view", {"page": self.page, "objects": [self.body]})
        self.out = tempfile.mkdtemp(prefix="maxfcagent-export-")
        self.addCleanup(shutil.rmtree, self.out, True)

    def path(self, name):
        return os.path.join(self.out, name)

    def test_dxf_writes_the_page(self):
        path = self.path("plate.dxf")
        before = self.snapshot()
        result = self.call("techdraw.export", {"page": self.page, "format": "dxf", "path": path})
        self.assertEqual(result["page"], self.page)
        self.assertEqual(result["format"], "dxf")
        self.assertEqual(result["path"], path)
        self.assertEqual(result["bytes"], os.path.getsize(path))
        self.assertGreater(result["bytes"], 0)
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        self.assertIn("SECTION", text)
        self.assertIn("ENTITIES", text)
        self.assertEqual(self.snapshot(), before)

    def test_extension_is_case_insensitive(self):
        path = self.path("plate.DXF")
        result = self.call("techdraw.export", {"page": self.page, "format": "dxf", "path": path})
        self.assertGreater(result["bytes"], 0)

    def test_pdf_headless_needs_the_gui_and_writes_nothing(self):
        path = self.path("plate.pdf")
        err = self.call_error("techdraw.export", {"page": self.page, "format": "pdf", "path": path})
        self.assertEqual(err.code, "gui_required")
        self.assertIn("GUI", err.message)
        self.assertIn("dxf", err.message)
        self.assertFalse(os.path.exists(path))

    def test_existing_file_is_refused_and_left_unchanged(self):
        path = self.path("plate.dxf")
        with open(path, "wb") as handle:
            handle.write(b"user data")
        err = self.call_error("techdraw.export", {"page": self.page, "format": "dxf", "path": path})
        self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.path"))
        self.assertIn("overwrite", err.message)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"user data")

    def test_overwrite_replaces_the_file(self):
        path = self.path("plate.dxf")
        with open(path, "wb") as handle:
            handle.write(b"user data")
        result = self.call("techdraw.export", {"page": self.page, "format": "dxf", "path": path, "overwrite": True})
        with open(path, "rb") as handle:
            data = handle.read()
        self.assertNotEqual(data, b"user data")
        self.assertIn(b"ENTITIES", data)
        self.assertEqual(result["bytes"], len(data))

    def test_bad_paths_are_invalid_params(self):
        cases = {
            "relative": "plate.dxf",
            "missing directory": self.path(os.path.join("nope", "plate.dxf")),
            "wrong extension": self.path("plate.pdf"),
        }
        for label, path in cases.items():
            with self.subTest(label):
                err = self.call_error("techdraw.export", {"page": self.page, "format": "dxf", "path": path})
                self.assertEqual((err.code, err.details["path"]), ("invalid_params", "params.path"))
                self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.join(os.getcwd(), "plate.dxf")))

    def test_page_must_be_a_page(self):
        err = self.call_error("techdraw.export", {"page": self.body, "format": "dxf", "path": self.path("a.dxf")})
        self.assertEqual((err.code, err.details["path"]), ("bad_reference", "params.page"))
        self.assertEqual(err.details["options"], [self.page])
        self.assertEqual(os.listdir(self.out), [])
