# SPDX-License-Identifier: LGPL-3.0-only
"""S3, S3a (odd/tasks/security-hardening.md): the one path checker every MCP file read and write goes through
(freecad/maxfcagent/path_policy.py). Only the active document's folder, the chat session folder and the folders
listed in MaxFCAgent's preferences may be used; FreeCAD is not needed (its two sources are patched)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import path_policy  # noqa: E402
from freecad.maxfcagent.errors import ToolError  # noqa: E402

HINT = "Save the document in the project folder, or add the folder in Edit > Preferences > MaxFCAgent."


class PreferenceTextTest(unittest.TestCase):
    def test_folders_round_trip_through_the_preference_text(self):
        folders = ["/home/me/parts", "/srv/shared cad"]
        text = path_policy.serialize_folders(folders)
        self.assertEqual(text, os.pathsep.join(folders))
        self.assertEqual(path_policy.parse_folders(text), folders)

    def test_parse_drops_empty_entries_blanks_and_repeats(self):
        text = os.pathsep.join(["", " /a ", "/b", "", "/a"])
        self.assertEqual(path_policy.parse_folders(text), ["/a", "/b"])
        self.assertEqual(path_policy.parse_folders(""), [])


class PolicyTestCase(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-policy-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.allowed = self.folder("allowed")
        self.outside = self.folder("outside")
        self.document = None
        self.preferences = []
        for name, value in (("_document_folder", lambda: self.document),
                            ("preference_folders", lambda: list(self.preferences))):  # fmt: skip
            patcher = mock.patch.object(path_policy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        path_policy.set_session_folder(self.allowed)
        self.addCleanup(path_policy.set_session_folder, None)

    def folder(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path)
        return path

    def file(self, folder, name, text="data"):
        path = os.path.join(folder, name)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def assertRefused(self, path, write, words):
        with self.assertRaises(ToolError) as cm:
            path_policy.check(path, write=write)
        error = cm.exception
        self.assertEqual((error.code, error.details["path"]), ("invalid_params", "params.path"))
        for word in words:
            self.assertIn(word, error.message)
        return error


class AllowedFoldersTest(PolicyTestCase):
    def test_document_session_and_preference_folders_in_that_order(self):
        self.document = self.folder("project")
        extra = self.folder("extra")
        self.preferences = [extra]
        self.assertEqual(path_policy.allowed_folders(), [self.document, self.allowed, extra])

    def test_missing_relative_and_repeated_folders_are_left_out(self):
        self.preferences = [os.path.join(self.root, "gone"), "relative/folder", self.allowed]
        self.assertEqual(path_policy.allowed_folders(), [self.allowed])

    def test_folders_are_real_paths(self):
        link = os.path.join(self.root, "link")
        os.symlink(self.outside, link)
        self.preferences = [link]
        self.assertEqual(path_policy.allowed_folders(), [self.allowed, self.outside])

    def test_no_session_folder(self):
        path_policy.set_session_folder(None)
        self.assertEqual(path_policy.allowed_folders(), [])


class CheckTest(PolicyTestCase):
    def test_reads_and_writes_inside_an_allowed_folder_pass(self):
        path = self.file(self.allowed, "part.step")
        self.assertEqual(path_policy.check(path, write=False), path)
        new = os.path.join(self.allowed, "sub", "new.step")
        os.makedirs(os.path.dirname(new))
        self.assertEqual(path_policy.check(new, write=True), new)

    def test_a_path_outside_is_refused_naming_the_allowed_folders(self):
        path = self.file(self.outside, "secret.csv")
        for write in (False, True):
            with self.subTest(write=write):
                error = self.assertRefused(path, write, [path, "is outside the folders MaxFCAgent may use: "
                                                         + self.allowed, HINT])  # fmt: skip
                self.assertEqual(error.details["allowed"], [self.allowed])

    def test_with_no_allowed_folder_the_message_says_none(self):
        path_policy.set_session_folder(None)
        self.assertRefused(os.path.join(self.allowed, "a.step"), True, ["MaxFCAgent may use: none.", HINT])

    def test_relative_and_home_paths_are_refused(self):
        for path in ("part.step", "./part.step", "~/part.step", "~"):
            with self.subTest(path=path):
                self.assertRefused(path, False, ["give an absolute file path", repr(path)])

    def test_a_nul_character_is_refused(self):
        for write in (False, True):
            with self.subTest(write=write):
                self.assertRefused(os.path.join(self.allowed, "a\x00b.csv"), write, ["NUL character"])

    def test_dot_dot_cannot_leave_an_allowed_folder(self):
        path = self.file(self.outside, "secret.csv")
        escape = os.path.join(self.allowed, "..", "outside", "secret.csv")
        self.assertRefused(escape, False, ["is outside"])
        self.assertRefused(escape, True, ["is outside"])
        self.assertRefused(os.path.join(self.allowed, ".."), True, ["is outside"])
        self.assertTrue(os.path.isfile(path))

    def test_a_symbolic_link_cannot_leave_an_allowed_folder(self):
        secret = self.file(self.outside, "secret.csv")
        os.symlink(secret, os.path.join(self.allowed, "link.csv"))
        os.symlink(self.outside, os.path.join(self.allowed, "door"))
        self.assertRefused(os.path.join(self.allowed, "link.csv"), False, ["is outside"])
        self.assertRefused(os.path.join(self.allowed, "door", "secret.csv"), False, ["is outside"])
        self.assertRefused(os.path.join(self.allowed, "door", "new.csv"), True, ["is outside"])

    def test_a_folder_sharing_a_name_prefix_is_not_inside(self):
        twin = self.folder("allowed-twin")
        self.assertRefused(self.file(twin, "a.csv"), False, ["is outside"])

    def test_a_path_on_another_windows_drive_is_outside(self):
        """S8a: Windows' commonpath raises ValueError across drives; that means "not inside", not a crash."""
        import ntpath
        with mock.patch.object(path_policy.os.path, "commonpath", ntpath.commonpath):
            self.assertFalse(path_policy._inside("D:\\data\\a.csv", "C:\\project"))
            self.assertTrue(path_policy._inside("C:\\project\\a.csv", "C:\\project"))

    def test_the_allowed_folder_itself_may_be_read(self):
        self.assertEqual(path_policy.check(self.allowed, write=False), self.allowed)

    def test_also_adds_read_only_folders_for_one_call(self):
        path = self.file(self.outside, "font.ttf")
        self.assertEqual(path_policy.check(path, write=False, also=(self.outside,)), path)
        self.assertRefused(path, False, ["is outside"])

    def test_the_field_names_the_parameter(self):
        with self.assertRaises(ToolError) as cm:
            path_policy.check("x.FCStd", write=True, field="params.file")
        self.assertEqual(cm.exception.details["path"], "params.file")
        self.assertTrue(cm.exception.message.startswith("params.file: "))


if __name__ == "__main__":
    unittest.main()
