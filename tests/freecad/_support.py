# SPDX-License-Identifier: LGPL-3.0-only
"""Shared fixtures: every test drives FreeCAD through the public registry API."""

import json
import math
import os
import shutil
import tempfile
import unittest

import FreeCAD as App

from freecad.maxfcagent import path_policy
from freecad.maxfcagent.registry import ToolError
from freecad.maxfcagent.tools import build_registry

PLATE_VOLUME = 100 * 60 * 8
# The system temp dir before allow_test_folder moved tempfile's into the allowed test folder: outside_folder's home.
SYSTEM_TEMP = tempfile.gettempdir()


def allow_test_folder():
    """A new folder the tools may use for the whole run (S3a: the chat session folder), made tempfile's default
    directory so every temp file and folder the tests make is inside it. Returns it; the caller removes it."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-tests-", dir=SYSTEM_TEMP))
    tempfile.tempdir = folder
    path_policy.set_session_folder(folder)
    return folder


def outside_folder(test):
    """A new folder outside every folder the tools may use, removed after ``test``."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="maxfcagent-outside-", dir=SYSTEM_TEMP))
    test.addCleanup(shutil.rmtree, folder, True)
    return folder


def rectangle_sketch(width, height, corner=(0, 0)):
    """Geometry and constraints of a fully constrained rectangle (DoF 0)."""
    return {
        "geometry": [{"type": "rectangle", "corner": list(corner), "width": width, "height": height}],
        "constraints": [
            {"type": "lock", "geo1": 0, "pos1": "start"},
            {"type": "distance", "geo1": 0, "value": width},
            {"type": "distance", "geo1": 1, "value": height},
        ],
    }


class DocTestCase(unittest.TestCase):
    def setUp(self):
        self.reg = build_registry()
        self.doc_name = self.call("document.create", {"name": "MaxFCAgentTest"})["document"]
        self.doc = App.getDocument(self.doc_name)

    def tearDown(self):
        if self.doc_name in App.listDocuments():
            App.closeDocument(self.doc_name)

    def call(self, tool, params=None):
        result = self.reg.call(tool, params or {})
        json.dumps(result)  # results must cross the bridge as JSON
        return result

    def call_error(self, tool, params):
        with self.assertRaises(ToolError) as cm:
            self.reg.call(tool, params)
        json.dumps(cm.exception.to_dict())
        return cm.exception

    def snapshot(self):
        return sorted(o.Name for o in self.doc.Objects), self.doc.UndoCount

    def shape(self, name):
        return self.doc.getObject(name).Shape

    def make_plate(self):
        """100x60x8 plate in Body; returns (body, sketch, pad) names."""
        body = self.call("partdesign.body", {})["name"]
        params = {"body": body, "plane": "XY"}
        params.update(rectangle_sketch(100, 60))
        sketch = self.call("sketch.create", params)["name"]
        pad = self.call("partdesign.pad", {"sketch": sketch, "length": 8})["name"]
        self.assertAlmostEqual(self.shape(body).Volume, PLATE_VOLUME, places=3)
        return body, sketch, pad

    def find_face(self, obj, normal):
        topo = self.call("shape.topology", {"object": obj})
        for face in topo["faces"]:
            if face.get("normal") and all(abs(a - b) < 1e-6 for a, b in zip(face["normal"], normal)):
                return face["name"]
        self.fail("no face with normal %s on %s" % (normal, obj))

    def assertVectorAlmostEqual(self, actual, expected, places=6):
        self.assertEqual(len(actual), len(expected))
        for a, b in zip(actual, expected):
            self.assertAlmostEqual(a, b, places=places)


def circle_area(radius):
    return math.pi * radius * radius
