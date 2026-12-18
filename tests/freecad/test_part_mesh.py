# SPDX-License-Identifier: LGPL-3.0-only
"""part.from_mesh and part.curve_net (wave 3, T11)."""

import json
import os
import shutil
import tempfile

import FreeCAD as App
import MeshPart
import Part

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS

from _support import DocTestCase


class PartMeshTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def mesh(self, shape, name="Mesh", at=(0, 0, 0)):
        mesh = self.doc.addObject("Mesh::Feature", name)
        if shape is not None:
            mesh.Mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.1)
        mesh.Placement.Base = App.Vector(*at)
        self.doc.recompute()
        return mesh

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before))
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class FromMeshTest(PartMeshTestCase):
    def test_sewn_shell_follows_the_mesh_placement_and_leaves_the_mesh(self):
        mesh = self.mesh(Part.makeBox(10, 10, 10), at=(100, 0, 0))
        result = self.call("part.from_mesh", {"mesh": "Mesh"})
        self.assertEqual(result["verification"]["recompute"], "ok")
        shape = self.shape(result["name"])
        self.assertEqual((shape.ShapeType, len(shape.Faces), shape.isValid()), ("Shell", 12, True))
        self.assertEqual((result["shape"]["type"], result["shape"]["faces"], result["parametric"]), ("Shell", 12, False))
        self.assertVectorAlmostEqual([shape.BoundBox.XMin, shape.BoundBox.XMax], [100, 110])
        self.assertEqual((result["source"], mesh.Mesh.CountFacets), ("Mesh", 12))

    def test_solid_refined_and_unsewn(self):
        self.mesh(Part.makeBox(10, 10, 10))
        result = self.call("part.from_mesh", {"mesh": "Mesh", "tolerance": 0.05, "solid": True, "refine": True})
        shape = self.shape(result["name"])
        self.assertEqual((shape.ShapeType, len(shape.Faces)), ("Solid", 6))
        self.assertAlmostEqual(shape.Volume, 1000, places=6)
        self.assertEqual(result["shape"]["volume"], 1000)
        loose = self.shape(self.call("part.from_mesh", {"mesh": "Mesh", "sew": False})["name"])
        self.assertEqual((loose.ShapeType, len(loose.Faces), len(loose.Shells)), ("Compound", 12, 0))

    def test_points_from_mesh(self):
        self.mesh(Part.makeBox(10, 10, 10), at=(0, 0, 5))
        result = self.call("part.from_mesh", {"mesh": "Mesh", "output": "points"})
        points = self.doc.getObject(result["name"])
        self.assertEqual((points.TypeId, points.Points.CountPoints, result["points"]), ("Points::Feature", 8, 8))
        self.assertVectorAlmostEqual([points.Points.BoundBox.ZMin, points.Points.BoundBox.ZMax], [5, 15])

    def test_bad_calls_change_nothing(self):
        self.mesh(Part.makeBox(10, 10, 10))
        self.mesh(None, "Empty")
        self.mesh(Part.makeSphere(5), "Ball")
        open_mesh = self.mesh(Part.makeBox(10, 10, 10), "Open")
        cut = open_mesh.Mesh.copy()
        cut.removeFacets([0, 1])
        open_mesh.Mesh = cut
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        for params, code, path, words in (
            ({"mesh": "Mesh", "tolerance": 0}, INVALID_PARAMS, "params.tolerance", ("> 0",)),
            ({"mesh": "Box"}, BAD_REFERENCE, "params.mesh", ("Mesh::Feature",)),
            ({"mesh": "Empty"}, INVALID_PARAMS, "params.mesh", ("no triangles",)),
            ({"mesh": "Open", "solid": True}, EXECUTION_ERROR, None, ("not closed",)),
            ({"mesh": "Mesh", "sew": False, "solid": True}, INVALID_PARAMS, "params.solid", ("sew",)),
            ({"mesh": "Mesh", "output": "points", "tolerance": 1}, INVALID_PARAMS, "params.tolerance", ("points",)),
            ({"mesh": "Ball", "refine": True}, EXECUTION_ERROR, None, ("refine", "coplanar")),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("part.from_mesh", params, code, path, words)


class CurveNetTest(PartMeshTestCase):
    def write(self, name, shape=None):
        path = os.path.join(self.dir, name)
        if shape is None:
            with open(path, "w") as handle:
                handle.write("not a shape")
        elif name.lower().endswith((".step", ".stp")):
            shape.exportStep(path)
        else:
            shape.exportBrep(path)
        return path

    def test_imports_a_curve_network_file(self):
        net = Part.makeCompound([Part.makeLine((0, 0, 0), (10, 0, 0)), Part.makeCircle(5)])
        for name in ("net.brep", "net.STEP"):
            with self.subTest(name=name):
                path = self.write(name, net)
                result = self.call("part.curve_net", {"path": path})
                obj = self.doc.getObject(result["name"])
                self.assertEqual((obj.TypeId, obj.FileName, result["path"]), ("Part::CurveNet", path, path))
                self.assertEqual((len(obj.Shape.Edges), result["shape"]["edges"]), (2, 2))

    def test_bad_paths_and_unreadable_files_change_nothing(self):
        junk = self.write("junk.brep")
        for path, code, words in (
            ("net.brep", INVALID_PARAMS, ("absolute",)),
            (self.write("net.txt", Part.makeCircle(5)), INVALID_PARAMS, (".brep", ".step")),
            (os.path.join(self.dir, "missing.brep"), INVALID_PARAMS, ("does not exist",)),
            (junk, EXECUTION_ERROR, ("no shape",)),
        ):
            with self.subTest(path=path):
                field = None if code == EXECUTION_ERROR else "params.path"
                self.assertUnchanged("part.curve_net", {"path": path}, code, field, words)


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (("part.from_mesh", "shape from mesh points"), ("part.curve_net", "import curve network")):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
