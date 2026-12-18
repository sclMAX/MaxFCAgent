# SPDX-License-Identifier: LGPL-3.0-only
"""CAM fixtures (wave 4): a 50x50x10 block with a through hole and a top pocket, its Job, and every CAM
asset and machine directory pointed into a temp dir for the test class. After the class, the temp dir must
still be empty and the user's ``CamAssets`` profile directory exactly as it was (odd/tasks/wave4-cam.md T2)."""

import builtins
import contextlib
import os
import pathlib
import shutil
import tempfile
from unittest import mock

import FreeCAD as App
import Part

from freecad.maxfcagent.tools import cam_common

from _support import DocTestCase

PROFILE_CAM = os.path.join(App.getUserAppDataDir(), "CamAssets")


def tree(path):
    """Everything under ``path`` with its mtime and size (the root's own mtime too); None if it is absent."""
    if not os.path.exists(path):
        return None
    entries = [(".", os.stat(path).st_mtime_ns, 0)]
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            full = os.path.join(root, name)
            stat = os.stat(full)
            entries.append((os.path.relpath(full, path), stat.st_mtime_ns, stat.st_size))
    return sorted(entries)


@contextlib.contextmanager
def planted_user_shapes():
    """``(user dir, opened files)``: 26.3's asset manager reads <CamAssets>/Tools/Shape/<id>.fcstd before the
    bundled shape, and a .FCStd can carry Python features that run on load. Plant another shape (ballend) there
    under every bundled id and record every file opened meanwhile.

    Note: test_cam_tools.py keeps its own copy of this helper; it may not be edited in T2's fix, so it does not
    import this one yet."""
    user_store = cam_common.cam_module("Path.Tool.camassets").user_asset_store
    user = tempfile.mkdtemp(prefix="maxfcagent-user-shape-")
    os.makedirs(os.path.join(user, "Tools", "Shape"))
    bundled = cam_common.bundled_assets_dir() / "Shape"
    for shape in bundled.glob("*.fcstd"):
        shutil.copyfile(str(bundled / "ballend.fcstd"), os.path.join(user, "Tools", "Shape", shape.name))
    opened = []
    real_open, real_read = builtins.open, pathlib.Path.read_bytes

    def spy_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    def spy_read(path):
        opened.append(str(path))
        return real_read(path)

    saved = user_store._base_dir
    user_store.set_dir(pathlib.Path(user))
    try:
        with mock.patch.object(builtins, "open", spy_open), mock.patch.object(pathlib.Path, "read_bytes", spy_read):
            yield user, opened
    finally:
        user_store._base_dir = saved
        shutil.rmtree(user)


class CamTestCase(DocTestCase):
    """Each test gets the model ``Part`` and the Job from ``cam.job_create`` (``self.job``, its result
    ``self.job_result``)."""

    @classmethod
    def setUpClass(cls):
        cls._profile = tree(PROFILE_CAM)
        cls.cam_dir = tempfile.mkdtemp(prefix="maxfcagent-cam-")
        prefs = cam_common.cam_module("Path.Preferences")
        camassets = cam_common.cam_module("Path.Tool.camassets")
        machine = cam_common.cam_module("Machine.models.machine").MachineFactory
        here = pathlib.Path(cls.cam_dir)
        cls._saved = (prefs.getAssetPath, prefs.getDefaultAssetPath, camassets.user_asset_store._base_dir,
                      machine._config_dir)  # fmt: skip
        prefs.getAssetPath = prefs.getDefaultAssetPath = lambda: here
        camassets.user_asset_store.set_dir(here)
        machine._config_dir = here / "Machines"

    @classmethod
    def tearDownClass(cls):
        prefs = cam_common.cam_module("Path.Preferences")
        camassets = cam_common.cam_module("Path.Tool.camassets")
        machine = cam_common.cam_module("Machine.models.machine").MachineFactory
        prefs.getAssetPath, prefs.getDefaultAssetPath, base, machine._config_dir = cls._saved
        camassets.user_asset_store._base_dir = base
        written = [entry[0] for entry in tree(cls.cam_dir)[1:]]
        shutil.rmtree(cls.cam_dir, True)
        if written:
            raise AssertionError("CAM wrote asset files: %s" % written)
        if tree(PROFILE_CAM) != cls._profile:
            raise AssertionError("the user profile %s changed" % PROFILE_CAM)

    def setUp(self):
        super().setUp()
        self.model = self.make_model()
        self.job_result = self.call("cam.job_create", {"models": [self.model]})
        self.job = self.doc.getObject(self.job_result["name"])

    def make_model(self, name="Part"):
        """A 50x50x10 block at the origin with a 10 mm through hole at (15, 25) and a 15x20x4 pocket in its
        top face from (28, 15)."""
        block = Part.makeBox(50, 50, 10)
        hole = Part.makeCylinder(5, 10, App.Vector(15, 25, 0))
        pocket = Part.makeBox(15, 20, 4, App.Vector(28, 15, 6))
        feature = self.doc.addObject("Part::Feature", name)
        feature.Shape = block.cut(hole).cut(pocket).removeSplitter()
        self.doc.recompute()
        return feature.Name

    def face(self, normal, z=None, obj=None):
        """Name of the planar face of ``obj`` (default the model) with that normal (and centre height)."""
        shape = self.doc.getObject(obj or self.model).Shape
        for index, face in enumerate(shape.Faces, 1):
            if face.findPlane() is None:
                continue
            center = face.CenterOfMass
            if face.normalAt(0, 0).isEqual(App.Vector(*normal), 1e-6) and (z is None or abs(center.z - z) < 1e-6):
                return "Face%d" % index
        self.fail("no planar face with normal %s at z %s" % (normal, z))

    def hole_wall(self):
        for index, face in enumerate(self.shape(self.model).Faces, 1):
            if face.Surface.__class__.__name__ == "Cylinder":
                return "Face%d" % index
        self.fail("no cylindrical face")

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before), err.message)
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err
