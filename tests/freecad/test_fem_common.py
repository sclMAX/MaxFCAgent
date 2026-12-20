# SPDX-License-Identifier: LGPL-3.0-only
"""fem_common (wave 10 T1, S2): the binary lookup reads preferences without writing them (FEM preferences, then the
FreeCAD bundle's bin, then PATH), the missing-binary error names what to install, and each solver gets its own
working directory under the system temp dir."""

import os
import shutil
import sys
import tempfile
import unittest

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


def program(folder, name, code=0):
    """An executable shell script ``folder/name`` that exits with ``code``."""
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as script:
        script.write("#!/bin/sh\nexit %d\n" % code)
    os.chmod(path, 0o755)
    return os.path.realpath(path)


class FemCommonTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="maxfcagent-test-fem-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = self.folder  # only this test's programs are on PATH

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
