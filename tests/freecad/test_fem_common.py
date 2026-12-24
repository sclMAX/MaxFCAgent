# SPDX-License-Identifier: LGPL-3.0-only
"""fem_common (wave 10 T1, S2): the binary lookup reads preferences without writing them (FEM preferences, then the
FreeCAD bundle's bin, then PATH), the missing-binary error names what to install, and each solver gets its own
working directory under the system temp dir."""

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent.errors import ToolError
from freecad.maxfcagent.tools import fem_common as fc

ROOT = "User parameter:BaseApp"
NAMES = ("ccx", "gmsh", "ElmerSolver", "ElmerGrid", "z88r", "mystran", "netgen", "pyNastran")


def tree(group, path=ROOT):
    """Every parameter group under ``group`` with its entries, to prove a lookup wrote nothing."""
    found = {path: sorted(map(repr, group.GetContents() or []))}
    for name in group.GetGroups():
        found.update(tree(group.GetGroup(name), path + "/" + name))
    return found


def program(folder, name, code=0, body=""):
    """An executable shell script ``folder/name`` that runs ``body`` and exits with ``code``."""
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as script:
        script.write("#!/bin/sh\n%sexit %d\n" % (body, code))
    os.chmod(path, 0o700)
    return os.path.realpath(path)


class FemCommonTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-test-fem-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = self.folder  # only this test's programs are on PATH
        probes = mock.patch.dict(fc._NETGEN_PROBES, clear=True)  # no probe cached by another test leaks in or out
        probes.start()
        self.addCleanup(probes.stop)

    def only_preferred_python(self):
        """Hide the bundled python (and python3: PATH is this test's folder), so only the preference is probed."""
        home = mock.patch.object(fc.App, "getHomePath", return_value=self.folder + os.sep)
        home.start()
        self.addCleanup(home.stop)

    def preference(self, group, key, value):
        """Set a FEM preference for this test only (the profile is the run's throwaway FREECAD_USER_HOME)."""
        fem = App.ParamGet(ROOT + "/Preferences/Mod/Fem")
        made = not fem.HasGroup(group)
        fem.GetGroup(group).SetString(key, value)

        def undo():
            fem.GetGroup(group).RemString(key)
            if made:
                fem.RemGroup(group)

        self.addCleanup(undo)


class BinaryLookupTest(FemCommonTestCase):
    def test_the_lookup_writes_no_preference(self):
        before = tree(App.ParamGet(ROOT))
        for name in NAMES:
            fc.find_binary(name)
            with self.subTest(name=name):
                self.assertEqual(tree(App.ParamGet(ROOT)), before)

    def test_the_bundle_bin_is_searched(self):
        bundled = os.path.join(App.getHomePath(), "bin", "ccx")
        self.assertTrue(os.access(bundled, os.X_OK), "the 26.3 bundle ships ccx (L2)")
        self.assertEqual(fc.find_binary("ccx"), os.path.realpath(bundled))

    def test_path_is_searched_after_the_bundle(self):
        self.assertIsNone(fc.find_binary("z88r"))
        found = program(self.folder, "z88r")
        self.assertEqual(fc.find_binary("z88r"), found)
        for name in ("ccx", "gmsh"):  # in the bundle and on PATH: the bundle's wins
            with self.subTest(name=name):
                program(self.folder, name)
                self.assertEqual(fc.find_binary(name), os.path.realpath(os.path.join(App.getHomePath(), "bin",
                                                                                     name)))  # fmt: skip

    def test_a_preference_comes_first(self):
        own = program(self.folder, "my-ccx")
        self.preference("Ccx", "ccxBinaryPath", own)
        self.assertEqual(fc.find_binary("ccx"), own)
        self.preference("Elmer", "gridBinaryPath", program(self.folder, "my-grid"))
        self.assertEqual(fc.find_binary("ElmerGrid"), os.path.realpath(os.path.join(self.folder, "my-grid")))
        self.assertIsNone(fc.find_binary("ElmerSolver"))  # the same group, another key

    def test_a_missing_preferred_program_falls_back(self):
        self.preference("Ccx", "ccxBinaryPath", os.path.join(self.folder, "gone"))
        self.assertEqual(fc.find_binary("ccx"), os.path.realpath(os.path.join(App.getHomePath(), "bin", "ccx")))

    def test_netgen_needs_a_python_that_imports_it(self):
        self.assertIsNone(fc.find_binary("netgen"))  # the bundled python has no netgen (L2)
        python = program(self.folder, "netgen-python")  # exits 0: "import netgen" works
        self.preference("Netgen", "NetgenPythonPath", python)
        self.assertEqual(fc.find_binary("netgen"), python)

    def test_the_netgen_probe_does_not_import_from_the_working_directory(self):
        planted = os.path.join(self.folder, "planted")
        os.makedirs(planted)
        marker = os.path.join(self.folder, "ran")
        with open(os.path.join(planted, "netgen.py"), "w", encoding="utf-8") as module:
            module.write("open(%r, 'w').close()\n" % marker)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(planted)  # the bundled python (a candidate) has no netgen of its own (L2)
        self.assertEqual((fc.find_binary("netgen"), os.path.exists(marker)), (None, False))

    def test_a_netgen_python_is_probed_once_until_it_changes(self):
        count = os.path.join(self.folder, "count")
        python = program(self.folder, "netgen-python", body="echo x >> %s\n" % count)
        self.preference("Netgen", "NetgenPythonPath", python)
        self.assertEqual((fc.find_binary("netgen"), fc.find_binary("netgen")), (python, python))
        self.assertEqual(open(count).read(), "x\n")  # found once, then cached
        os.utime(python, ns=(time.time_ns(), os.stat(python).st_mtime_ns + 10**9))
        self.assertEqual(fc.find_binary("netgen"), python)
        self.assertEqual(open(count).read(), "x\nx\n")  # a changed interpreter is probed again
        missing = os.path.join(self.folder, "missing")
        self.preference("Netgen", "NetgenPythonPath", program(self.folder, "plain-python", 1,
                                                               "echo x >> %s\n" % missing))  # fmt: skip
        self.assertEqual((fc.find_binary("netgen"), fc.find_binary("netgen")), (None, None))
        self.assertEqual(open(missing).read(), "x\nx\n")  # a miss is not cached: a later install is seen

    def test_a_netgen_probe_that_times_out_is_reported_and_not_repeated(self):
        count = os.path.join(self.folder, "count")
        sleep = shutil.which("sleep", path="/usr/bin:/bin")
        python = program(self.folder, "hung-python", body="echo x >> %s\nexec %s 5\n" % (count, sleep))
        self.preference("Netgen", "NetgenPythonPath", python)
        self.only_preferred_python()
        with mock.patch.object(fc, "_PROBE_TIMEOUT", 0.5):
            for _ in range(2):
                start = time.monotonic()
                with self.assertRaises(ToolError) as cm:
                    fc.require_binary("fem.test", "netgen")
                err = cm.exception
                self.assertEqual((err.code, err.details["binary"], err.details["timed_out"]),
                                 ("execution_error", "netgen", [python]))  # fmt: skip
                self.assertIn("%s timed out" % python, err.message)
            self.assertLess(time.monotonic() - start, 0.4)  # the second lookup did not wait again
        self.assertEqual(open(count).read(), "x\n")

    def test_a_netgen_probe_that_timed_out_is_tried_again_later(self):
        count, hang = os.path.join(self.folder, "count"), os.path.join(self.folder, "hang")
        sleep = shutil.which("sleep", path="/usr/bin:/bin")
        python = program(self.folder, "slow-python", body="echo x >> %s\nif [ -e %s ]; then exec %s 5; fi\n" % (
            count, hang, sleep))  # fmt: skip
        open(hang, "w").close()  # a cold first start that is too slow
        self.preference("Netgen", "NetgenPythonPath", python)
        self.only_preferred_python()
        with mock.patch.object(fc, "_PROBE_RETRY", 1.5):
            with mock.patch.object(fc, "_PROBE_TIMEOUT", 0.5):  # only the hung leg is short
                self.assertIsNone(fc.find_binary("netgen"))
            os.remove(hang)  # now it imports netgen (e.g. a warm start, or netgen installed)
            self.assertIsNone(fc.find_binary("netgen"))  # within the retry time: not probed again
            self.assertEqual(open(count).read(), "x\n")
            time.sleep(1.6)
            self.assertEqual(fc.find_binary("netgen"), python)  # after it: probed again and found
        self.assertEqual(open(count).read(), "x\nx\n")

    def test_an_unusable_temp_dir_makes_netgen_a_miss(self):
        python = program(self.folder, "netgen-python")  # exits 0: "import netgen" works
        self.preference("Netgen", "NetgenPythonPath", python)
        with mock.patch.object(tempfile, "tempdir", os.path.join(self.folder, "gone")):  # mkdtemp fails
            self.assertIsNone(fc.find_binary("netgen"))
            with self.assertRaises(ToolError) as cm:
                fc.require_binary("fem.test", "netgen")
        self.assertEqual((cm.exception.code, cm.exception.details["binary"]), ("execution_error", "netgen"))
        self.assertEqual(fc.find_binary("netgen"), python)  # the miss was not cached

    def test_pynastran_is_a_module_of_freecads_python(self):
        self.assertIsNone(fc.find_binary("pyNastran"))  # missing from the bundle (L2)
        os.makedirs(os.path.join(self.folder, "pyNastran"))
        open(os.path.join(self.folder, "pyNastran", "__init__.py"), "w").close()
        sys.path.insert(0, self.folder)
        self.addCleanup(sys.path.remove, self.folder)
        self.assertEqual(fc.find_binary("pyNastran"), os.path.realpath(os.path.join(self.folder, "pyNastran",
                                                                              "__init__.py")))

    def test_the_missing_error_names_what_to_install(self):
        for name, words in (("z88r", ("z88r", "Z88")), ("ElmerSolver", ("ElmerSolver", "Elmer")),
                            ("mystran", ("mystran", "MYSTRAN")), ("netgen", ("netgen", "Netgen")),
                            ("pyNastran", ("pyNastran", "pip"))):  # fmt: skip
            with self.subTest(name=name):
                with self.assertRaises(ToolError) as cm:
                    fc.require_binary("fem.test", name)
                err = cm.exception
                self.assertEqual((err.code, err.details["binary"]), ("execution_error", name))
                self.assertTrue(err.message.startswith("fem.test needs "), err.message)
                for word in words:
                    self.assertIn(word, err.message)
        self.assertEqual(fc.require_binary("fem.test", "ccx"), fc.find_binary("ccx"))

    def test_an_unknown_name_is_a_programming_error(self):
        with self.assertRaises(KeyError):
            fc.find_binary("abaqus")


class WorkingDirectoryTest(unittest.TestCase):
    def test_a_fresh_empty_directory_under_the_system_temp_dir(self):
        first, second = fc.working_dir("ccx"), fc.working_dir("ccx")
        for folder in (first, second):
            self.addCleanup(os.rmdir, folder)
            self.assertEqual(os.path.dirname(folder), os.path.realpath(tempfile.gettempdir()))
            self.assertTrue(os.path.basename(folder).startswith("maxfcagent-fem-ccx-"))
            self.assertEqual(os.listdir(folder), [])
        self.assertNotEqual(first, second)
