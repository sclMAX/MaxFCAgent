# SPDX-License-Identifier: LGPL-3.0-only
"""S3, S3a (odd/tasks/security-hardening.md): the one path checker every MCP file read and write goes through
(freecad/maxfcagent/path_policy.py). Only the active document's folder, the chat session folder and the folders
listed in MaxFCAgent's preferences may be used; FreeCAD is not needed (its two sources are patched). S6
(odd/tasks/agent-config.md): a folder marked read-only in the preferences may be read but not written."""

import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: host_os, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from host_os import WINDOWS  # noqa: E402
from freecad.maxfcagent import path_policy  # noqa: E402
from freecad.maxfcagent.errors import ToolError  # noqa: E402

HINT = ("Save the document in the project folder, add the folder in Edit > Preferences > MaxFCAgent or, for one chat "
        "only, with the chat's \"Add folder…\" button.")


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
        self.preferences, self.read_only = [], []
        self.saved = []  # what the policy wrote to the preferences, in order

        def get_string(key, default=""):
            lists = {"AllowedFolders": self.preferences, "ReadOnlyFolders": self.read_only}
            return os.pathsep.join(lists[key]) or default

        def set_string(key, value):
            self.saved.append((key, value))

        group = types.SimpleNamespace(GetString=get_string, SetString=set_string)
        for patcher in (mock.patch.object(path_policy, "_document_folder", lambda: self.document),
                        mock.patch.dict(sys.modules, {"FreeCAD": types.SimpleNamespace(ParamGet=lambda path: group)})):
            patcher.start()
            self.addCleanup(patcher.stop)
        path_policy.set_session_folder(self.allowed)
        self.addCleanup(path_policy.set_session_folder, None)

    def folder(self, name):
        path = os.path.join(self.root, *name.split("/"))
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


class ReadOnlyFoldersTest(PolicyTestCase):
    """S6 (odd/tasks/agent-config.md, L12): the deepest folder of the two preference lists that holds the path
    decides, and read-only wins a tie. The document's and the session's folder never lift a mark."""

    CHANGE = ("To change it: Edit > Preferences > MaxFCAgent, or the Folders tab of the chat's settings.")

    def assertMarked(self, path, folder):
        """Writing ``path`` is refused by the mark on ``folder``; reading it is allowed."""
        self.assertEqual(path_policy.check(path, write=False), path)
        error = self.assertRefused(path, True, [path, "the folder %s, which is marked read-only" % folder, self.CHANGE])
        self.assertNotIn("outside the folders", error.message)

    def assertWritable(self, path):
        for write in (False, True):
            self.assertEqual(path_policy.check(path, write=write), path)

    def test_a_marked_folder_is_read_and_not_written(self):
        library = self.folder("library")
        self.read_only = [library]
        self.assertMarked(self.file(library, "bolt.step"), library)
        self.assertMarked(os.path.join(library, "new.step"), library)

    def test_a_marked_folder_inside_an_allowed_one(self):
        self.preferences = [self.outside]
        marked = self.folder("outside/marked")
        self.read_only = [marked]
        self.assertMarked(os.path.join(marked, "a.step"), marked)
        self.assertWritable(os.path.join(self.outside, "a.step"))
        self.assertWritable(os.path.join(self.folder("outside/marked-twin"), "a.step"))

    def test_an_allowed_folder_inside_a_marked_one(self):
        library = self.folder("library")
        mine = self.folder("library/mine")
        self.read_only, self.preferences = [library], [mine]
        self.assertWritable(os.path.join(mine, "a.step"))
        self.assertMarked(os.path.join(library, "a.step"), library)
        deeper = self.folder("library/mine/deeper")
        self.read_only.append(deeper)
        self.assertMarked(os.path.join(deeper, "a.step"), deeper)

    def test_the_document_and_the_session_folder_do_not_lift_a_mark(self):
        library = self.folder("library")
        below = self.folder("library/sub/project")
        self.read_only = [library]
        for document, session in ((library, None), (below, None), (None, library), (None, below)):
            with self.subTest(document=document, session=session):
                self.document = document
                path_policy.set_session_folder(session)
                self.assertMarked(os.path.join(document or session, "a.step"), library)
        self.preferences = [below]  # listing the subfolder does
        self.assertWritable(os.path.join(below, "a.step"))

    def test_the_same_folder_in_both_lists_is_read_only(self):
        alias = os.path.join(self.root, "alias")
        os.symlink(self.outside, alias)
        self.read_only = [self.outside]
        for listed in (self.outside, self.outside + os.sep, alias):
            with self.subTest(listed=listed):
                self.preferences = [listed]
                self.assertMarked(os.path.join(self.outside, "a.step"), self.outside)
                self.assertEqual(path_policy.preference_folders(), [])

    def test_a_link_in_a_writable_folder_into_a_marked_one(self):
        library = self.folder("library")
        self.read_only = [library]
        os.symlink(library, os.path.join(self.allowed, "door"))
        self.assertMarked(os.path.join(self.allowed, "door", "a.step"), library)
        link = os.path.join(self.allowed, "plate.FCStd")  # FreeCAD saves in place through such a link
        os.symlink(self.file(library, "plate.FCStd"), link)
        self.assertMarked(link, library)

    def test_a_mark_through_a_link_follows_its_target(self):
        alias = os.path.join(self.root, "alias")
        os.symlink(self.folder("allowed/library"), alias)
        self.read_only = [alias]
        self.assertMarked(os.path.join(self.allowed, "library", "a.step"), alias)

    def test_a_mark_is_saved_by_its_real_path(self):
        """F1: the link can be replaced in a writable folder, the folder it names stays marked."""
        library = self.folder("library")
        alias = os.path.join(self.allowed, "alias")
        os.symlink(library, alias)
        path_policy.set_preference_folders([self.allowed], [alias, library])
        self.assertEqual(dict(self.saved), {"AllowedFolders": self.allowed, "ReadOnlyFolders": library})

    def test_saving_does_not_turn_a_planted_link_into_an_allowed_folder(self):
        """A listed folder that was missing, now a link the agent made to a folder below the mark: pressing OK keeps
        the entry as written, so the mark holds."""
        library, below = self.folder("library"), self.folder("library/bolts")
        alias = os.path.join(self.allowed, "old")
        os.symlink(below, alias)
        path_policy.set_preference_folders([alias], [library])
        self.assertEqual(dict(self.saved), {"AllowedFolders": alias, "ReadOnlyFolders": library})
        self.preferences, self.read_only = [alias], [library]
        self.assertMarked(os.path.join(alias, "a.step"), library)
        self.assertMarked(os.path.join(below, "a.step"), library)

    def test_an_allowed_folder_replaced_by_a_link_does_not_lift_a_mark(self):
        """N2: a listed folder that was missing, now a link the agent made to a folder below the mark."""
        library, below = self.folder("library"), self.folder("library/bolts")
        alias = os.path.join(self.allowed, "old")
        self.read_only, self.preferences = [library], [alias]
        os.symlink(below, alias)
        self.assertMarked(os.path.join(alias, "a.step"), library)
        self.assertMarked(os.path.join(below, "a.step"), library)
        real_realpath = os.path.realpath  # a real folder again right after its link was looked up: a race
        with mock.patch.object(path_policy.os.path, "realpath",
                               lambda path: path if path == alias else real_realpath(path)):
            self.assertEqual(path_policy.deciding_mark(below, [alias], [library]), library)
        drawings = self.folder("drawings")  # with no mark involved a listed link still gives access
        os.unlink(alias)
        os.symlink(drawings, alias)
        self.assertWritable(os.path.join(drawings, "a.step"))

    def test_a_mark_whose_real_path_the_list_cannot_hold_is_saved_as_given(self):
        names = ["lib%srary" % os.pathsep]
        if not WINDOWS:  # which has no name that ends so
            names += ["library ", "library\n"]
        for index, name in enumerate(names):
            with self.subTest(name=name):
                alias = os.path.join(self.root, "alias%d" % index)
                os.symlink(self.folder(name), alias)
                path_policy.set_preference_folders([], [alias])
                self.assertEqual(self.saved[-2], ("ReadOnlyFolders", alias))
        path_policy.set_preference_folders([], ["relative/folder"])  # not resolved against the working directory
        self.assertEqual(self.saved[-2], ("ReadOnlyFolders", "relative/folder"))

    def test_the_labels_of_a_refusal_are_computed_only_when_refusing(self):
        self.read_only = [self.folder("library")]
        path = self.file(self.allowed, "a.step")
        with mock.patch.object(path_policy, "read_only_mark", side_effect=AssertionError("computed")):
            self.assertEqual(path_policy.check(path, write=False), path)

    def test_a_mark_holds_for_another_spelling_of_the_folder(self):
        """A file system that ignores case (macOS): os.path.realpath keeps the spelling it was given."""
        library = self.folder("allowed/library")
        self.read_only = [library]
        real_lstat = os.lstat
        spelled = os.path.join(self.allowed, "LIBRARY")

        def lstat(path, **kwargs):
            return real_lstat(path.replace(spelled, library), **kwargs)

        with mock.patch.object(path_policy.os, "lstat", lstat):
            self.assertRefused(os.path.join(spelled, "a.step"), True, ["marked read-only"])

    def test_missing_and_relative_marks_are_ignored(self):
        self.read_only = [os.path.join(self.allowed, "gone"), "relative/folder"]
        self.assertWritable(os.path.join(self.allowed, "a.step"))

    def test_an_outside_path_is_refused_without_presenting_a_marked_folder_as_writable(self):
        library = self.folder("library")
        self.document = self.folder("library/project")
        self.read_only = [library]
        path = os.path.join(self.outside, "a.step")
        error = self.assertRefused(path, True, ["may use: %s. %s" % (self.allowed, HINT)])
        self.assertEqual(error.details["allowed"], [self.allowed])
        error = self.assertRefused(path, False, ["%s (read-only)" % library, self.allowed + ", "])
        self.assertEqual(set(error.details["allowed"]), {self.document, self.allowed, library})

    def test_writable_folders_leaves_out_the_marked_ones(self):
        self.document = self.folder("library/project")
        self.read_only, self.preferences = [os.path.join(self.root, "library")], [self.outside]
        self.assertEqual(path_policy.writable_folders(), [self.allowed, self.outside])

    def test_saving_keeps_the_two_lists_disjoint(self):
        alias = os.path.join(self.root, "alias")
        os.symlink(self.outside, alias)
        path_policy.set_preference_folders([self.allowed, self.outside, alias], [self.outside])
        self.assertEqual(dict(self.saved), {"AllowedFolders": self.allowed, "ReadOnlyFolders": self.outside})
        self.assertEqual(self.saved[0][0], "ReadOnlyFolders", "a mark is saved before the folder leaves the other list")


class SessionGrantTest(PolicyTestCase):
    """S5 (odd/tasks/agent-config.md, L19): a folder the user gives to the current chat only."""

    def assertOutside(self, path):
        for write in (False, True):
            self.assertRefused(path, write, ["is outside"])

    def assertWritable(self, path):
        for write in (False, True):
            self.assertEqual(path_policy.check(path, write=write), path)

    def assertNotGranted(self, folder, words):
        granted, problem = path_policy.grant_session_folder(folder)
        self.assertIsNone(granted)
        self.assertEqual(problem, "%s was not given to this chat: %s" % (folder, words))
        self.assertEqual(path_policy.session_grants(), [])

    def test_a_granted_folder_is_read_and_written_until_the_session_ends(self):
        path = os.path.join(self.outside, "a.step")
        for end in (self.allowed, None):  # another session starts in its place, or it just ends
            with self.subTest(end=end):
                self.assertOutside(path)
                self.assertEqual(path_policy.grant_session_folder(self.outside), (self.outside, None))
                self.assertWritable(path)
                self.assertEqual(path_policy.session_grants(), [self.outside])
                self.assertEqual(path_policy.allowed_folders(), [self.allowed, self.outside])
                path_policy.set_session_folder(end)
                self.assertEqual(path_policy.session_grants(), [])
                self.assertOutside(path)
        self.assertEqual(self.saved, [], "nothing goes to the preferences")

    def test_a_revoked_folder_is_refused_again_and_the_others_stay(self):
        other = self.folder("another")
        path_policy.grant_session_folder(self.outside)
        path_policy.grant_session_folder(other)
        path_policy.revoke_session_folder(self.outside)
        self.assertEqual(path_policy.session_grants(), [other])
        self.assertOutside(os.path.join(self.outside, "a.step"))

    def test_a_folder_a_mark_covers_is_not_granted(self):
        library, below = self.folder("library"), self.folder("library/bolts")
        self.read_only = [library]
        why = ("it is in the folder %s, which is marked read-only. To change it: Edit > Preferences > MaxFCAgent, or "
               "the Folders tab of the chat's settings." % library)
        for folder in (library, below):
            with self.subTest(folder=folder):
                self.assertNotGranted(folder, why)
                self.assertRefused(os.path.join(folder, "a.step"), True, ["marked read-only"])

    def test_a_granted_parent_of_a_marked_folder_does_not_lift_the_mark(self):
        marked = self.folder("outside/marked")
        self.read_only = [marked]
        self.assertEqual(path_policy.grant_session_folder(self.outside), (self.outside, None))
        self.assertWritable(os.path.join(self.outside, "a.step"))
        self.assertRefused(os.path.join(marked, "a.step"), True, ["marked read-only"])

    def test_a_mark_set_after_the_grant_wins_also_above_it(self):
        below = self.folder("library/bolts")
        path_policy.grant_session_folder(below)
        self.assertWritable(os.path.join(below, "a.step"))
        self.read_only = [os.path.join(self.root, "library")]
        self.assertRefused(os.path.join(below, "a.step"), True, ["marked read-only"])

    def test_a_folder_the_tools_may_already_write_is_not_granted_again(self):
        why = "MaxFCAgent's tools may already write there."
        self.assertNotGranted(self.allowed, why)
        self.assertNotGranted(self.folder("allowed/sub"), why)
        path_policy.grant_session_folder(self.outside)
        self.assertEqual(path_policy.grant_session_folder(self.outside)[0], None)
        self.assertEqual(path_policy.session_grants(), [self.outside])

    def test_the_active_documents_folder_is_granted_to_outlast_the_document(self):
        self.document = self.outside
        self.assertEqual(path_policy.grant_session_folder(self.outside), (self.outside, None))
        self.document = None  # another document becomes active
        self.assertWritable(os.path.join(self.outside, "a.step"))

    def test_a_missing_folder_a_file_and_a_relative_path_are_not_granted(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)  # a relative path does not lead to another drive of Windows
        for folder in (os.path.join(self.root, "gone"), self.file(self.outside, "a.txt"),
                       os.path.relpath(self.outside), "", self.outside + "\x00"):
            with self.subTest(folder=folder):
                self.assertNotGranted(folder, "it is not the absolute path of an existing folder.")

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs a file system that takes any bytes in a name")
    def test_a_folder_whose_real_name_is_not_utf8_is_not_granted(self):
        """Verification F1: the message that tells the agent of it could not be sent."""
        real, alias = os.fsencode(self.root) + b"/Dise\xf1o", os.path.join(self.root, "alias")
        os.mkdir(real)
        os.symlink(real, alias)
        self.assertNotGranted(alias, "the name of the folder it leads to is not valid UTF-8 text.")

    def test_a_link_is_stored_as_its_target(self):
        alias = os.path.join(self.root, "alias")
        os.symlink(self.outside, alias)
        self.assertEqual(path_policy.grant_session_folder(alias), (self.outside, None))
        os.unlink(alias)
        os.symlink(self.folder("other"), alias)  # repointing the link does not move the grant
        self.assertWritable(os.path.join(self.outside, "a.step"))
        self.assertOutside(os.path.join(alias, "a.step"))

    def test_a_granted_folder_replaced_by_a_link_or_gone_is_ignored(self):
        granted, other = self.folder("parent/granted"), self.folder("other/granted")
        for replaced, target in ((granted, other), (os.path.dirname(granted), os.path.dirname(other))):
            with self.subTest(replaced=replaced):
                path_policy.set_session_folder(self.allowed)
                path_policy.grant_session_folder(granted)
                os.rename(replaced, replaced + "-moved")
                self.assertEqual(path_policy.session_grants(), [])
                self.assertOutside(os.path.join(granted, "a.step"))
                os.symlink(target, replaced)
                self.assertEqual(path_policy.allowed_folders(), [self.allowed])
                self.assertOutside(os.path.join(granted, "a.step"))
                self.assertOutside(os.path.join(other, "a.step"))
                os.unlink(replaced)
                os.rename(replaced + "-moved", replaced)


if __name__ == "__main__":
    unittest.main()
