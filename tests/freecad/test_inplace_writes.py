# SPDX-License-Identifier: LGPL-3.0-only
"""S7a, S8a (odd/tasks/security-followups.md): a subfolder of an export path that an agent with a shell swaps for a
symbolic link after the path check never makes a tool write outside the allowed folders. The swap is simulated by
running it right after the check (or after the folder was resolved). A card path compared across drives is "not
inside" the User library, never a ValueError."""

import errno
import glob
import os
import shutil
import stat
import tempfile
from unittest import mock

from freecad.maxfcagent import path_policy
from freecad.maxfcagent.errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from freecad.maxfcagent.tools import cam_check, cam_post, material as material_tool, model_io, safe_write
from freecad.maxfcagent.tools import spreadsheet_io, techdraw_export

from _cam_support import CamTestCase
from _support import DocTestCase, outside_folder
from test_material import UserLibraryTestCase, tree


class Swap:
    """``self.sub``: a folder inside an allowed folder; ``swap`` moves it to ``sub-moved`` and puts a symbolic link
    to ``self.outside`` (outside every allowed folder) in its place."""

    def make_folders(self):
        self.allowed = tempfile.mkdtemp(prefix="maxfcagent-race-")  # inside the test run's allowed folder
        self.addCleanup(shutil.rmtree, self.allowed, True)
        self.sub = os.path.join(self.allowed, "sub")
        os.mkdir(self.sub)
        self.moved = self.sub + "-moved"
        self.outside = outside_folder(self)

    def swap(self):
        os.rename(self.sub, self.moved)
        os.symlink(self.outside, self.sub)

    def swapping_after(self, module, name):
        """``module.name`` patched to swap the folder right after it ran (the window between check and write)."""
        real = getattr(module, name)

        def call(*args, **kwargs):
            result = real(*args, **kwargs)
            self.swap()
            return result

        return mock.patch.object(module, name, call)

    def assertNothingOutside(self):
        self.assertEqual(sorted(os.listdir(self.outside)), [])


def write_bytes(data):
    def write(temp):
        with open(temp, "wb") as handle:
            handle.write(data)

    return write


class WriteAtomicTest(Swap, DocTestCase):
    def setUp(self):
        super().setUp()
        self.make_folders()
        self.path = os.path.join(self.sub, "part.step")

    def test_the_temp_file_is_closed_before_it_is_put_in_place(self):
        """R3-001: Windows cannot rename a file that is still open, so no descriptor on the temp file is left open
        when it is placed (checked here through /proc/self/fd), for a new file and for an overwrite."""
        def open_on(folder, temp):
            target = os.path.realpath(os.path.join(folder.path, temp))
            return [fd for fd in os.listdir("/proc/self/fd")
                    if os.path.realpath(os.path.join("/proc/self/fd", fd)) == target]

        for method, overwrite in (("place_new", False), ("replace", True)):
            with self.subTest(overwrite=overwrite):
                seen, real = [], getattr(safe_write.Folder, method)

                def placing(folder, temp, name, *args, **kwargs):
                    seen.append(open_on(folder, temp))
                    return real(folder, temp, name, *args, **kwargs)

                with mock.patch.object(safe_write.Folder, method, placing):
                    safe_write.write_atomic(self.path, write_bytes(b"data"), overwrite, "model.export")
                self.assertEqual(seen, [[]])
                with open(self.path, "rb") as handle:
                    self.assertEqual(handle.read(), b"data")

    def test_a_subfolder_swapped_after_the_check_is_refused(self):
        safe_write.check_target(self.path, (".step",), False)
        self.swap()
        with self.assertRaises(ToolError) as cm:
            safe_write.write_atomic(self.path, write_bytes(b"data"), False, "model.export")
        self.assertEqual(cm.exception.code, INVALID_PARAMS)
        self.assertIn(self.path, cm.exception.message)
        self.assertIn("outside the folders MaxFCAgent may use", cm.exception.message)
        self.assertNothingOutside()
        self.assertEqual(os.listdir(self.moved), [])

    def test_a_subfolder_swapped_after_it_was_resolved_is_refused_at_the_link(self):
        safe_write.check_target(self.path, (".step",), False)
        real_realpath, armed = os.path.realpath, [True]

        def realpath(path, *args, **kwargs):
            result = real_realpath(path, *args, **kwargs)
            if armed and path == self.sub:  # the folder is resolved inside; the link appears right after
                armed.clear()
                self.swap()
            return result

        with mock.patch("os.path.realpath", realpath):
            with self.assertRaises(ToolError) as cm:
                safe_write.write_atomic(self.path, write_bytes(b"data"), False, "model.export")
        self.assertEqual(cm.exception.code, EXECUTION_ERROR)
        for word in ("model.export", self.sub, "symbolic link", "no file was written"):
            self.assertIn(word, cm.exception.message)
        self.assertNothingOutside()
        self.assertEqual(os.listdir(self.moved), [])

    def test_a_failing_copy_mode_sync_or_temp_folder_is_a_tool_error(self):
        """R4-001: a full disk (or an I/O error) while the file is copied into the opened folder, its mode set or
        synced, or the private temporary folder made, is the write step's ToolError; nothing is left behind. S3
        (odd/tasks/followups-3.md): only a failure while staging in the system's temporary folder names that
        folder, so the user knows which file system to free."""
        def private_folders():
            return set(glob.glob(os.path.join(tempfile.gettempdir(), "maxfcagent-write-*")))

        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        before = private_folders()
        staging = " (while staging it in the temporary folder %s)" % tempfile.gettempdir()
        for target, name, where in ((safe_write.shutil, "copyfileobj", ""), (safe_write.os, "fchmod", ""),
                                    (safe_write.os, "fsync", ""),
                                    (safe_write.tempfile, "mkdtemp", staging)):  # fmt: skip
            with self.subTest(name=name):
                with mock.patch.object(target, name, full):
                    with self.assertRaises(ToolError) as cm:
                        safe_write.write_atomic(self.path, write_bytes(b"data"), False, "model.export")
                self.assertEqual(cm.exception.code, EXECUTION_ERROR)
                self.assertEqual(cm.exception.message, "model.export: writing %r failed: %s%s; no file was written"
                                 % (self.path, os.strerror(errno.ENOSPC), where))  # fmt: skip
                self.assertEqual(os.listdir(self.sub), [])
                self.assertEqual(private_folders(), before)

    def private_folders(self):
        return set(glob.glob(os.path.join(tempfile.gettempdir(), "maxfcagent-write-*")))

    def assertStagingFailed(self, write, reason, staged=True):
        """S3 (odd/tasks/followups-3.md): ``write_atomic`` with ``write`` fails with ``reason``, naming the temporary
        folder only when ``staged``; nothing is left in the target folder or the system's temporary folder."""
        before = self.private_folders()
        with self.assertRaises(ToolError) as cm:
            safe_write.write_atomic(self.path, write, False, "model.export")
        where = " (while staging it in the temporary folder %s)" % tempfile.gettempdir() if staged else ""
        self.assertEqual(cm.exception.code, EXECUTION_ERROR)
        self.assertEqual(cm.exception.message, "model.export: writing %r failed: %s%s; no file was written"
                         % (self.path, reason, where))  # fmt: skip
        self.assertEqual(os.listdir(self.sub), [])
        self.assertEqual(self.private_folders(), before)

    def test_an_exporter_failing_with_an_os_error_names_the_temporary_folder(self):
        """R3-003: the exporter writes into the private staging folder, so its OSError for a full file system
        (ENOSPC, EDQUOT: a full /tmp) names that folder; another OSError or failure of the exporter does not
        (followups-4 S4)."""
        def failing(exc):
            def write(temp):
                write_bytes(b"data")(temp)
                raise exc

            return write

        with self.subTest("ENOSPC"):
            self.assertStagingFailed(failing(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))),
                                     os.strerror(errno.ENOSPC))
        with self.subTest("EDQUOT"):
            self.assertStagingFailed(failing(OSError(errno.EDQUOT, os.strerror(errno.EDQUOT))),
                                     os.strerror(errno.EDQUOT))
        with self.subTest("EACCES"):  # not about the temporary folder's space: no pointer to it
            self.assertStagingFailed(failing(OSError(errno.EACCES, os.strerror(errno.EACCES))),
                                     os.strerror(errno.EACCES), staged=False)
        with self.subTest("no strerror"):  # the message names the user's path, never the staged file
            def unnamed(temp):
                raise OSError("cannot write %s" % temp)

            self.assertStagingFailed(unnamed, "cannot write %s" % self.path, staged=False)
        with self.subTest("ValueError"):
            self.assertStagingFailed(failing(ValueError("bad shape")), "bad shape", staged=False)

    def test_creating_or_reopening_the_staged_file_failing_names_the_temporary_folder(self):
        """R3-004: the O_CREAT|O_EXCL creation of the staged file and its reopening for reading are staging too."""
        real_open = os.open

        def no_staged_create(path, flags, *args, **kwargs):
            if flags & os.O_CREAT and os.path.basename(os.path.dirname(str(path))).startswith("maxfcagent-write-"):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return real_open(path, flags, *args, **kwargs)

        with self.subTest("create"), mock.patch.object(safe_write.os, "open", no_staged_create):
            self.assertStagingFailed(write_bytes(b"data"), os.strerror(errno.ENOSPC))

        def unreadable(path, *args, **kwargs):
            raise OSError(errno.EIO, os.strerror(errno.EIO))

        with self.subTest("reopen"), mock.patch.object(safe_write, "open", unreadable, create=True):
            self.assertStagingFailed(write_bytes(b"data"), os.strerror(errno.EIO))

    def test_a_folder_that_cannot_be_read_is_a_tool_error(self):
        """R3-003: a folder on the way without read permission (write and search only) is a ToolError naming it,
        whether it is below the allowed folder or the allowed folder itself; nothing is written."""
        locked = os.path.join(self.sub, "locked")
        os.mkdir(locked)
        os.chmod(locked, 0o300)
        self.addCleanup(os.chmod, locked, stat.S_IRWXU)
        path = os.path.join(locked, "part.step")
        for root in (None, locked):
            with self.subTest(root=root):
                with self.assertRaises(ToolError) as cm:
                    safe_write.write_atomic(path, write_bytes(b"data"), False, "model.export", root=root)
                self.assertEqual(cm.exception.code, EXECUTION_ERROR)
                self.assertEqual(cm.exception.message, "model.export: cannot open the folder %s: %s; no file was "
                                 "written" % (locked, os.strerror(errno.EACCES)))  # fmt: skip
                os.chmod(locked, stat.S_IRWXU)
                self.assertEqual(os.listdir(locked), [])
                os.chmod(locked, 0o300)

    def test_a_subfolder_swapped_during_the_export_gets_nothing_outside(self):
        def write(temp):
            write_bytes(b"data")(temp)
            self.swap()  # the exporter is still running: the folder was already opened

        size = safe_write.write_atomic(self.path, write, False, "model.export")
        self.assertEqual(size, 4)
        self.assertNothingOutside()
        self.assertEqual(os.listdir(self.moved), ["part.step"])  # the folder that was checked and opened
        with open(os.path.join(self.moved, "part.step"), "rb") as handle:
            self.assertEqual(handle.read(), b"data")


class ReadOnlyTest(Swap, DocTestCase):
    """S6 (odd/tasks/agent-config.md): ``self.outside`` is a folder marked read-only inside the same allowed folder;
    a folder swapped for a link into it after the check gets no file there."""

    def setUp(self):
        super().setUp()
        self.make_folders()
        self.outside = os.path.join(self.allowed, "library")
        os.mkdir(self.outside)
        self.path = os.path.join(self.sub, "part.step")
        self.listed = []
        for name, value in (("preference_folders", lambda: self.listed),
                            ("read_only_folders", lambda: [self.outside])):
            patcher = mock.patch.object(path_policy, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def assertMarked(self, root=None):
        with self.assertRaises(ToolError) as cm:
            safe_write.write_atomic(self.path, write_bytes(b"data"), False, "model.export", root=root)
        self.assertEqual(cm.exception.code, INVALID_PARAMS)
        for word in (self.path, self.outside, "marked read-only"):
            self.assertIn(word, cm.exception.message)
        self.assertNothingOutside()

    def test_a_folder_swapped_for_a_link_into_a_marked_folder_is_refused(self):
        safe_write.check_target(self.path, (".step",), False)
        self.swap()
        self.assertMarked()
        self.assertEqual(os.listdir(self.moved), [])

    def test_the_allowed_folder_itself_swapped_while_it_is_opened_is_refused(self):
        """The folder opened is checked, not its path: here the path was still the allowed folder's when resolved."""
        self.listed = [self.sub]  # the deepest writable folder, so the one open_folder starts from
        real_open, armed = os.open, [True]

        def swapping_open(path, *args, **kwargs):
            if armed and path == self.sub:
                armed.clear()
                self.swap()
            return real_open(path, *args, **kwargs)

        with mock.patch.object(safe_write.os, "open", swapping_open):
            self.assertMarked()
        self.assertEqual((armed, os.listdir(self.moved)), ([], []))

    def test_a_root_the_caller_gives_does_not_lift_the_mark(self):
        self.path = os.path.join(self.outside, "part.step")
        self.assertMarked(root=self.allowed)
        self.assertMarked(root=self.outside)

    def test_where_files_are_placed_by_path_the_mark_holds_too(self):
        safe_write.check_target(self.path, (".step",), False)
        self.swap()
        with mock.patch.object(safe_write, "_AT", False):
            self.assertMarked()

    def test_a_writable_folder_beside_or_inside_the_marked_one_still_works(self):
        inside = os.path.join(self.outside, "mine")
        os.mkdir(inside)
        self.listed = [inside]
        for folder in (self.sub, inside):
            path = os.path.join(folder, "part.step")
            safe_write.check_target(path, (".step",), False)
            self.assertEqual(safe_write.write_atomic(path, write_bytes(b"data"), False, "model.export"), 4)


class ToolsTest(Swap, DocTestCase):
    def setUp(self):
        super().setUp()
        self.make_folders()
        self.box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()

    def assertRefusedOutside(self, tool, params, module, name):
        with self.swapping_after(module, name):
            err = self.call_error(tool, params)
        self.assertIn(err.code, (INVALID_PARAMS, EXECUTION_ERROR))
        self.assertIn(params["path"], err.message)
        self.assertNothingOutside()
        self.assertEqual(os.listdir(self.moved), [])
        return err

    def test_spreadsheet_export(self):
        self.doc.addObject("Spreadsheet::Sheet", "Sheet").set("A1", "1")
        self.doc.recompute()
        path = os.path.join(self.sub, "a.csv")
        self.assertRefusedOutside("spreadsheet.export", {"sheet": "Sheet", "path": path}, spreadsheet_io, "check_target")

    def test_techdraw_export(self):
        page = self.call("techdraw.page", {})["name"]
        self.call("techdraw.view", {"page": page, "objects": ["Box"]})
        path = os.path.join(self.sub, "a.dxf")
        self.assertRefusedOutside("techdraw.export", {"page": page, "format": "dxf", "path": path}, techdraw_export,
                                  "check_target")  # fmt: skip

    def test_model_export(self):
        path = os.path.join(self.sub, "a.step")
        self.assertRefusedOutside("model.export", {"objects": ["Box"], "path": path}, model_io, "check_target")


class SpreadsheetEmptyTest(DocTestCase):
    def test_an_empty_sheet_still_exports_an_empty_file(self):
        self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        self.doc.recompute()
        path = os.path.join(tempfile.mkdtemp(prefix="maxfcagent-empty-"), "empty.csv")
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        result = self.call("spreadsheet.export", {"sheet": "Sheet", "path": path})
        self.assertEqual((result["range"], result["cells"], result["bytes"]), (None, 0, 0))
        self.assertEqual(os.path.getsize(path), 0)
        self.assertEqual(os.listdir(os.path.dirname(path)), ["empty.csv"])


class CamTest(Swap, CamTestCase):
    def setUp(self):
        super().setUp()
        self.make_folders()

    def assertRefusedOutside(self, tool, params, module, name):
        with self.swapping_after(module, name):
            err = self.call_error(tool, params)
        self.assertIn(params["path"], err.message)
        self.assertNothingOutside()
        self.assertEqual(os.listdir(self.moved), [])

    def test_cam_sanity_report(self):
        path = os.path.join(self.sub, "setup.html")
        self.assertRefusedOutside("cam.sanity", {"path": path}, cam_check, "check_target")

    def test_cam_post(self):
        from freecad.maxfcagent.tools import cam_common

        cam_common.create_operation(self.job, "Profile", "test", "")
        path = os.path.join(self.sub, "out.nc")
        self.assertRefusedOutside("cam.post", {"post": "grbl", "path": path}, cam_post, "_outputs")


class MaterialTest(Swap, UserLibraryTestCase):
    def test_a_folder_swapped_after_the_card_path_check_gets_no_card_outside(self):
        self.create("Dir/Card.FCMat", models=["Density"], physical={"Density": 3})
        self.sub, self.moved = self.card_file("Dir"), self.card_file("Dir-moved")
        self.outside = outside_folder(self)
        with self.swapping_after(material_tool, "_target"):
            error = self.call_error("material.create", {"path": "Dir/Card.FCMat", "models": ["Density"],
                                                        "physical": {"Density": 4}, "overwrite": True})  # fmt: skip
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertIn("symbolic link", error.message)
        self.assertNothingOutside()
        self.assertEqual(tree(self.moved), ["Card.FCMat"])

    def test_a_card_in_a_user_library_marked_read_only_is_refused(self):
        """S6 (odd/tasks/agent-config.md): the library is no allowed folder, but its mark holds too."""
        uuid = self.create("Card.FCMat", models=["Density"], physical={"Density": 3})["uuid"]

        def state():
            with open(self.card_file("Card.FCMat"), "rb") as handle:
                return os.listdir(self.user_dir), os.stat(self.user_dir).st_mtime_ns, handle.read()

        before = state()
        with mock.patch.object(path_policy, "read_only_folders", lambda: [self.user_dir]):
            for tool, params in (("material.create", {"path": "Dir/Card.FCMat", "models": ["Density"]}),
                                 ("material.create", {"path": "Card.FCMat", "models": ["Density"], "overwrite": True}),
                                 ("material.edit", {"uuid": uuid})):
                with self.subTest(tool=tool, path=params.get("path")):
                    error = self.call_error(tool, dict(params, physical={"Density": 4}))
                    self.assertEqual(error.code, INVALID_PARAMS)
                    self.assertIn("marked read-only", error.message)
                    self.assertEqual(state(), before, "not even a temporary file (F4)")

    def test_a_card_path_on_another_drive_is_not_inside_the_user_library(self):
        def commonpath(paths):
            raise ValueError("Paths don't have the same drive")

        with mock.patch("os.path.commonpath", commonpath):
            error = self.call_error("material.create", {"path": "Card.FCMat", "models": ["Density"]})
        self.assertEqual((error.code, error.details["path"]), (INVALID_PARAMS, "params.path"))
        self.assertIn("leaves the User library", error.message)
        self.assertEqual(tree(self.user_dir), [])
