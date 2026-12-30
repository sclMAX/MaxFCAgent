# SPDX-License-Identifier: LGPL-3.0-only
"""fem.mesh_gmsh, fem.mesh_netgen, fem.mesh_refinement, fem.mesh_clear, fem.mesh_info, fem.mesh_to_mesh and
fem.mesh_node_set (wave 10 T3, S5): each tool, refusals and failed runs leave the document unchanged, one undo step
per call, no preference written. Tests never skip (L4): a missing program is asserted as the S2 error."""

import glob
import json
import os
import shutil
import tempfile

import FreeCAD as App

from freecad.maxfcagent import schema
from freecad.maxfcagent.tools import fem_common as fc

from _support import DocTestCase

TOOLS = ("fem.mesh_gmsh", "fem.mesh_netgen", "fem.mesh_refinement", "fem.mesh_clear", "fem.mesh_info",
         "fem.mesh_to_mesh", "fem.mesh_node_set")  # fmt: skip
ROOT = "User parameter:BaseApp"
_SKIP_TYPES = ("Part::PropertyPartShape", "Fem::PropertyFemMesh", "App::PropertyPythonObject",
               "Mesh::PropertyMeshKernel", "Materials::PropertyMaterial")  # their repr is an address


def tree(group, path=ROOT):
    """Every parameter group under ``group`` with its entries, to prove a call wrote nothing."""
    found = {path: sorted(map(repr, group.GetContents() or []))}
    for name in group.GetGroups():
        found.update(tree(group.GetGroup(name), path + "/" + name))
    return found


def temp_entries():
    """The FEM working directories under the system temp dir (other processes may write there too)."""
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "maxfcagent-fem-*")))


UNDO_NOTE = "FreeCAD's undo does not restore a FEM mesh"
# Characters that end or escape a .geo string or statement (FEM's GmshTools writes text settings unescaped).
# Tab, another C0 control and DEL too (L14 R3-006).
BREAKOUT = ("'", '"', ";", "\\", "\n", "\r", "\t", "\x1b", "\x7f")


def geo_payload(marker):
    """An advanced refinement equation that, written into the .geo as '<equation>', makes gmsh run System."""
    return "1'; System \"touch %s\"; Field[1].F = '1" % marker


class MeshTestCase(DocTestCase):
    def create(self, tool, params):
        """Call a mutating tool; check its report and that one undo restores the document's objects."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result

    def state(self):
        """Every object with its properties and FEM mesh counts: what a refusal or a failed run must not change."""
        found = []
        for obj in sorted(self.doc.Objects, key=lambda o: o.Name):
            entry = [obj.Name]
            for prop in sorted(obj.PropertiesList):
                if obj.getTypeIdOfProperty(prop) not in _SKIP_TYPES:
                    entry.append((prop, repr(getattr(obj, prop))))
            if "FemMesh" in obj.PropertiesList and obj.getTypeIdOfProperty("FemMesh") == "Fem::PropertyFemMesh":
                mesh = obj.FemMesh
                entry.append((mesh.NodeCount, mesh.EdgeCount, mesh.FaceCount, mesh.VolumeCount, mesh.GroupCount))
            found.append(entry)
        return found, self.doc.UndoCount

    def refused(self, tool, params, code, path):
        before = self.state()
        err = self.call_error(tool, params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found), (code, path), err.message)
        self.assertEqual(self.state(), before, err.message)
        return err

    def failed(self, tool, params):
        """A run that fails: an execution error and the document unchanged."""
        before = self.state()
        err = self.call_error(tool, params)
        self.assertEqual(err.code, "execution_error", err.message)
        self.assertEqual(self.state(), before, err.message)
        return err

    def obj(self, result):
        return self.doc.getObject(result["name"])

    def box(self, name="Box", length=100):
        box = self.doc.addObject("Part::Box", name)
        box.Length, box.Width, box.Height = length, 10, 10
        self.doc.recompute()
        return box

    def analysis(self):
        return self.call("fem.analysis", {})["name"]

    def gmsh(self, **params):
        return self.call("fem.mesh_gmsh", dict({"shape": "Box", "max_size": 5, "order": 1}, **params))["name"]

    def counts(self, name):
        mesh = self.doc.getObject(name).FemMesh
        return {"nodes": mesh.NodeCount, "edges": mesh.EdgeCount, "faces": mesh.FaceCount,
                "volumes": mesh.VolumeCount}  # fmt: skip


class GmshTest(MeshTestCase):
    def setUp(self):
        super().setUp()
        self.box()

    def test_mesh_a_shape_in_the_analysis(self):
        name = self.analysis()
        result = self.create("fem.mesh_gmsh", {"shape": "Box", "max_size": 5, "name": "Beam mesh"})
        obj = self.obj(result)
        self.assertEqual((result["type"], result["fem_type"], result["label"]), (
            "Fem::FemMeshShapeBaseObjectPython", "Fem::FemMeshGmsh", "Beam mesh"))  # fmt: skip
        self.assertEqual((result["analysis"], result["shape"], obj.Shape), (name, "Box", self.doc.Box))
        self.assertIn(obj, self.doc.getObject(name).Group)
        self.assertEqual((obj.ElementOrder, obj.CharacteristicLengthMax.Value, result["order"]), ("2nd", 5, 2))
        counts = self.counts(result["name"])
        self.assertGreater(counts["volumes"], 0)
        self.assertEqual(result["nodes"], counts["nodes"])
        self.assertEqual(result["elements"], {k: counts[k] for k in ("edges", "faces", "volumes")})
        self.assertEqual(obj.FemMesh.TetraCount, counts["volumes"])
        self.assertEqual(obj.FemMesh.getElementNodes(obj.FemMesh.Volumes[0]).__len__(), 10)  # 2nd order tetra

    def test_settings_order_dimension_and_algorithms(self):
        result = self.create("fem.mesh_gmsh", {"shape": "Box", "max_size": 4, "min_size": 1, "order": 1,
                                               "dimension": "2D", "algorithm_2d": "Delaunay",
                                               "algorithm_3d": "Frontal"})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["analysis"], result["elements"]["volumes"]), (None, 0))  # no analysis: none
        self.assertGreater(result["elements"]["faces"], 0)
        self.assertEqual((obj.ElementDimension, obj.Algorithm2D, obj.Algorithm3D), ("2D", "Delaunay", "Frontal"))
        self.assertEqual((obj.CharacteristicLengthMin.Value, obj.ElementOrder), (1, "1st"))
        self.assertEqual(obj.FemMesh.getElementNodes(obj.FemMesh.Faces[0]).__len__(), 3)

    def test_remesh_an_existing_mesh(self):
        name = self.gmsh()
        coarse = self.counts(name)["nodes"]
        result = self.create("fem.mesh_gmsh", {"mesh": name, "max_size": 2.5})
        self.assertEqual(result["name"], name)
        self.assertGreater(result["nodes"], coarse)
        self.assertEqual(self.doc.getObject(name).ElementOrder, "1st")  # kept

    def test_undo_of_a_remesh_restores_its_settings_not_its_mesh(self):
        """R3-001: undo removes a new mesh object, but a remesh's undo keeps the new FemMesh (L7); the result says
        so."""
        new = self.call("fem.mesh_gmsh", {"shape": "Box", "max_size": 5, "order": 1})
        self.assertNotIn("note", new, "undo removes a new mesh with its FemMesh")
        name = new["name"]
        obj = self.doc.getObject(name)
        coarse = self.counts(name)
        result = self.call("fem.mesh_gmsh", {"mesh": name, "max_size": 2.5})
        self.assertIn(UNDO_NOTE, result["note"])
        fine = self.counts(name)
        self.assertNotEqual(fine, coarse)
        self.doc.undo()
        self.assertEqual(obj.CharacteristicLengthMax.Value, 5, "undo restores the settings")
        self.assertEqual(self.counts(name), fine, "undo keeps the new nodes and elements")
        doc = next(t for t in self.reg.find("fem.mesh_gmsh", 30) if t["id"] == "fem.mesh_gmsh")["doc"]
        self.assertIn(UNDO_NOTE, doc)

    def test_a_timeout_leaves_the_document_unchanged(self):
        err = self.failed("fem.mesh_gmsh", {"shape": "Box", "max_size": 1, "timeout": 0.001})
        self.assertIn("timed out after 0.001 s", err.message)
        name = self.gmsh()
        err = self.failed("fem.mesh_gmsh", {"mesh": name, "max_size": 1, "timeout": 0.001})
        self.assertIn("timed out", err.message)

    def test_a_failed_run_leaves_the_document_unchanged(self):
        self.doc.addObject("Part::Vertex", "Point")
        self.doc.recompute()
        err = self.failed("fem.mesh_gmsh", {"shape": "Point"})
        self.assertIn("gmsh", err.message)

    def test_no_preference_or_stray_file_is_written(self):
        before, files = tree(App.ParamGet(ROOT)), temp_entries()
        self.gmsh()  # FreeCAD makes its own groups on first use (Material, View, ...), never a FEM one
        after = tree(App.ParamGet(ROOT))
        self.assertEqual([path for path in set(after) - set(before) if "/Mod/Fem" in path], [])
        self.assertEqual({path: after[path] for path in before}, before)
        self.gmsh()
        self.assertEqual(tree(App.ParamGet(ROOT)), after)
        self.assertEqual(temp_entries() - files, set())  # the working directories are removed

    def test_refusals_leave_the_document_unchanged(self):
        self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        mesh = self.gmsh()
        netgen = self.call("fem.mesh_netgen", {"shape": "Box", "fineness": "VeryCoarse"})["name"]
        self.analysis()
        self.analysis()
        for params, code, path in (
            ({}, "invalid_params", "params.shape"),
            ({"shape": "Box", "mesh": mesh}, "invalid_params", "params.mesh"),
            ({"shape": "Nope"}, "bad_reference", "params.shape"),
            ({"shape": "Sketch"}, "bad_reference", "params.shape"),
            ({"shape": "Box"}, "invalid_params", "params.analysis"),  # two analyses, none named
            ({"shape": "Box", "analysis": "Nope"}, "bad_reference", "params.analysis"),
            ({"shape": "Box", "analysis": "Analysis", "max_size": -1}, "invalid_params", "params.max_size"),
            ({"shape": "Box", "analysis": "Analysis", "max_size": 2, "min_size": 3}, "invalid_params",
             "params.min_size"),
            ({"shape": "Box", "analysis": "Analysis", "min_size": -1}, "invalid_params", "params.min_size"),
            ({"shape": "Box", "analysis": "Analysis", "timeout": 0}, "invalid_params", "params.timeout"),
            ({"shape": "Box", "analysis": "Analysis", "order": 3}, "invalid_params", "params.order"),
            ({"shape": "Box", "analysis": "Analysis", "algorithm_2d": "Fast"}, "invalid_params",
             "params.algorithm_2d"),
            ({"mesh": mesh, "analysis": "Analysis"}, "invalid_params", "params.analysis"),
            ({"mesh": mesh, "name": "Other"}, "invalid_params", "params.name"),
            ({"mesh": netgen}, "invalid_params", "params.mesh"),
            ({"mesh": "Box"}, "bad_reference", "params.mesh"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.mesh_gmsh", params, code, path)


class NetgenTest(MeshTestCase):
    def setUp(self):
        super().setUp()
        self.box()

    def test_builtin_netgen_from_a_shape(self):
        name = self.analysis()
        result = self.create("fem.mesh_netgen", {"shape": "Box", "fineness": "Coarse", "max_size": 5,
                                                 "second_order": False})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((result["type"], result["engine"], result["analysis"]), (
            "Fem::FemMeshShapeNetgenObject", "builtin", name))  # fmt: skip
        self.assertEqual((obj.Fineness, obj.MaxSize, obj.SecondOrder, obj.Shape), ("Coarse", 5, False,
                                                                                    self.doc.Box))  # fmt: skip
        counts = self.counts(result["name"])
        self.assertGreater(counts["volumes"], 0)
        self.assertEqual((result["nodes"], result["elements"]["volumes"]), (counts["nodes"], counts["volumes"]))
        second = self.create("fem.mesh_netgen", {"mesh": result["name"], "second_order": True})
        self.assertGreater(second["nodes"], counts["nodes"])
        self.assertEqual(self.doc.getObject(result["name"]).Fineness, "Coarse")  # kept

    def test_python_netgen_follows_the_binary_rule(self):
        """L4: with Netgen's Python module it meshes; without it, the S2 error and no change."""
        params = {"shape": "Box", "engine": "python", "fineness": "Coarse", "max_size": 10}
        if fc.find_binary("netgen") is None:
            err = self.failed("fem.mesh_netgen", params)
            self.assertEqual(err.details["binary"], "netgen")
            self.assertTrue(err.message.startswith("fem.mesh_netgen needs Netgen's Python module"), err.message)
        else:
            result = self.create("fem.mesh_netgen", params)
            self.assertEqual((result["fem_type"], result["engine"]), ("Fem::FemMeshNetgen", "python"))
            self.assertGreater(result["elements"]["volumes"], 0)

    def test_a_failed_python_netgen_run_writes_no_preference(self):
        """A Python that "imports" netgen but makes no mesh: FEM's netgentools is imported and run (it opens its
        preference group when imported), the call fails and neither the document nor a preference changes."""
        self.call("fem.mesh_gmsh", {"shape": "Box", "max_size": 20, "order": 1})  # FreeCAD's first-use groups
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-netgen-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "python3"), "w", encoding="utf-8") as script:
            script.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(folder, "python3"), 0o700)
        path = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = folder

        def preferences():  # without the empty groups: the import opens its own unless an earlier test did
            return {group: entries for group, entries in tree(App.ParamGet(ROOT)).items() if entries}

        before, files = preferences(), temp_entries()
        err = self.failed("fem.mesh_netgen", {"shape": "Box", "engine": "python"})
        self.assertIn("Netgen made no mesh", err.message)
        self.assertEqual(preferences(), before)
        self.assertEqual(temp_entries() - files, set())

    def test_a_failed_builtin_remesh_is_not_reported_as_success(self):
        """R3-002: the builtin Netgen keeps its previous mesh when its recompute fails; the call fails, nothing
        changes."""
        import Part

        solid = self.doc.addObject("Part::Feature", "Solid")
        solid.Shape = Part.makeBox(10, 10, 10)
        self.doc.recompute()
        result = self.call("fem.mesh_netgen", {"shape": "Solid", "fineness": "VeryCoarse"})
        self.assertGreater(result["nodes"], 0)
        solid.Shape = Part.Shape()  # FreeCAD's Netgen fails on it: "Bnd_Box is void" (probe)
        err = self.failed("fem.mesh_netgen", {"mesh": result["name"], "max_size": 3})
        self.assertIn("Bnd_Box is void", err.message)
        self.assertEqual(self.counts(result["name"])["nodes"], result["nodes"])

    def test_a_remesh_says_undo_keeps_its_mesh(self):
        """R3-001 for Netgen: a remesh's result and the tool's doc say undo does not restore the FemMesh."""
        new = self.call("fem.mesh_netgen", {"shape": "Box", "fineness": "VeryCoarse"})
        self.assertNotIn("note", new)
        result = self.call("fem.mesh_netgen", {"mesh": new["name"], "fineness": "Coarse"})
        self.assertIn(UNDO_NOTE, result["note"])
        doc = next(t for t in self.reg.find("fem.mesh_netgen", 30) if t["id"] == "fem.mesh_netgen")["doc"]
        self.assertIn(UNDO_NOTE, doc)

    def test_refusals_leave_the_document_unchanged(self):
        mesh = self.call("fem.mesh_netgen", {"shape": "Box", "fineness": "VeryCoarse"})["name"]
        gmsh = self.gmsh()
        for params, code, path in (
            ({"shape": "Box", "timeout": 10}, "invalid_params", "params.timeout"),
            ({"shape": "Box", "fineness": "Rough"}, "invalid_params", "params.fineness"),
            ({"shape": "Box", "max_size": 0}, "invalid_params", "params.max_size"),
            ({"shape": "Box", "max_size": 2, "min_size": 3}, "invalid_params", "params.min_size"),
            ({"mesh": mesh, "engine": "python"}, "invalid_params", "params.engine"),
            ({"mesh": gmsh}, "invalid_params", "params.mesh"),
            ({"shape": "Box", "mesh": mesh}, "invalid_params", "params.mesh"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.mesh_netgen", params, code, path)


class RefinementTest(MeshTestCase):
    def setUp(self):
        super().setUp()
        self.box()
        self.mesh = self.gmsh()

    def refinement(self, kind, **params):
        return self.create("fem.mesh_refinement", dict({"mesh": self.mesh, "kind": kind}, **params))

    def test_region_and_group_change_the_mesh(self):
        coarse = self.counts(self.mesh)["nodes"]
        region = self.refinement("region", references=[{"object": "Box", "sub": "Face1"}],
                                 settings={"CharacteristicLength": 1})  # fmt: skip
        obj = self.obj(region)
        self.assertEqual((region["fem_type"], region["mesh"], region["settings"]), ("Fem::MeshRegion", self.mesh,
                                                                                    {"CharacteristicLength": 1}))
        self.assertEqual(obj.References, [(self.doc.Box, ("Face1",))])
        self.assertEqual(self.doc.getObject(self.mesh).MeshRefinementList, [obj])
        group = self.refinement("group", name="Support", references=[{"object": "Box", "sub": "Face2"}],
                                settings={"UseLabel": True})  # fmt: skip
        self.assertEqual(self.doc.getObject(self.mesh).MeshGroupList, [self.obj(group)])
        result = self.call("fem.mesh_gmsh", {"mesh": self.mesh})
        self.assertGreater(result["nodes"], coarse)
        groups = self.call("fem.mesh_info", {"mesh": self.mesh})["groups"]
        self.assertIn("Support", [g["name"] for g in groups])

    def test_every_gmsh_refinement_kind(self):
        for kind, params, fem_type in (
            ("boundary_layer", {"references": [{"object": "Box", "sub": "Face1"}], "settings": {
                "MinimumThickness": 0.5, "NumberOfLayers": 2, "GrowthRate": 1.2}}, "Fem::MeshBoundaryLayer"),
            ("distance", {"references": [{"object": "Box", "sub": "Edge1"}], "settings": {"SizeMinimum": 1}},
             "Fem::MeshDistance"),
            ("shape", {"settings": {"ShapeType": "Sphere", "SphereRadius": 8, "SphereCenter": [50, 5, 5],
                                    "SizeIn": 1}}, "Fem::MeshShape"),
            ("transfinite_curve", {"references": [{"object": "Box", "sub": "Edge1"}], "settings": {
                "Nodes": 6, "Distribution": "Progression"}}, "Fem::MeshTransfiniteCurve"),
            ("transfinite_surface", {"references": [{"object": "Box", "sub": "Face1"}], "settings": {
                "TriangleOrientation": "Right"}}, "Fem::MeshTransfiniteSurface"),
            ("transfinite_volume", {"references": ["Box"]}, "Fem::MeshTransfiniteVolume"),
            ("advanced", {"settings": {"Type": "MathEval", "Equation": "1 + x / 10"}}, "Fem::MeshAdvanced"),
        ):  # fmt: skip
            with self.subTest(kind=kind):
                result = self.refinement(kind, **params)
                obj = self.obj(result)
                self.assertEqual((result["fem_type"], result["kind"]), (fem_type, kind))
                self.assertIn(obj, self.doc.getObject(self.mesh).MeshRefinementList)
                for key, value in params.get("settings", {}).items():
                    self.assertEqual(result["settings"][key], value)
        self.assertEqual(self.obj(result).Equation, "1 + x / 10")
        self.assertEqual(self.doc.getObject("TransfiniteVolume").References, [(self.doc.Box, ("Solid1",))])

    def test_manipulate_and_advanced_link_other_refinements(self):
        distance = self.call("fem.mesh_refinement", {"mesh": self.mesh, "kind": "distance", "references": [
            {"object": "Box", "sub": "Edge1"}]})["name"]  # fmt: skip
        manipulate = self.refinement("manipulate", settings={"Refinement": distance, "Type": "Threshold"})
        self.assertEqual(self.obj(manipulate).Refinement, self.doc.getObject(distance))
        self.assertEqual(manipulate["settings"]["Refinement"], distance)
        advanced = self.refinement("advanced", settings={"Type": "Distance", "Refinements": [distance]})
        self.assertEqual(self.obj(advanced).Refinements, [self.doc.getObject(distance)])
        result = self.call("fem.mesh_gmsh", {"mesh": self.mesh})
        self.assertGreater(result["nodes"], 0)

    def test_text_settings_cannot_break_out_of_the_geo_file(self):
        """R1-001: GmshTools writes text settings into the .geo between quotes, unescaped, and gmsh runs the .geo's
        System commands. Every text setting refuses the characters that could end the string; the payload never
        runs. A label (mesh group name) does not reach the .geo, so it may hold them."""
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-geo-")
        self.addCleanup(shutil.rmtree, folder, True)
        marker = os.path.join(folder, "marker")
        with self.subTest("the System payload is refused"):
            self.refused("fem.mesh_refinement", {"mesh": self.mesh, "kind": "advanced", "settings": {
                "Type": "MathEval", "Equation": geo_payload(marker)}}, "invalid_params",
                "params.settings.Equation")  # fmt: skip
        label = 'G"; System "touch %s"; x = "' % os.path.join(folder, "label")
        self.call("fem.mesh_refinement", {"mesh": self.mesh, "kind": "group", "name": label, "references": [
            {"object": "Box", "sub": "Face1"}], "settings": {"UseLabel": True}})  # fmt: skip
        self.call("fem.mesh_gmsh", {"mesh": self.mesh})
        self.assertEqual(os.listdir(folder), [], "gmsh ran a System command from a setting or label")
        self.assertIn(label, [g["name"] for g in self.call("fem.mesh_info", {"mesh": self.mesh})["groups"]])
        texts = ("Equation", "M11", "M12", "M13", "M22", "M23", "M33", "ResultField")
        import ObjectsFem

        probe = ObjectsFem.makeMeshAdvanced(self.doc, self.doc.getObject(self.mesh))
        self.assertEqual(sorted(p for p in probe.PropertiesList if probe.getTypeIdOfProperty(p) ==
                                "App::PropertyString" and probe.getGroupOfProperty(p) not in ("", "Base")),
                         sorted(texts), "the advanced kind's, the only text settings of any kind (probe)")  # fmt: skip
        self.doc.removeObject(probe.Name)
        self.doc.recompute()
        for key in texts:
            for char in BREAKOUT:
                with self.subTest(setting=key, char=char):
                    self.refused("fem.mesh_refinement", {"mesh": self.mesh, "kind": "advanced", "settings": {
                        key: "x %s 1" % char}}, "invalid_params", "params.settings." + key)  # fmt: skip

    def test_stored_text_settings_are_checked_before_gmsh_runs(self):
        """L14 R1-001 / R3-004: a text setting that never went through fem.mesh_refinement (set with object.set, or
        stored in a saved document, also on a refinement reached only through another one's Refinements) is checked
        when fem.mesh_gmsh is about to write the .geo: refused naming the refinement and the property, gmsh never
        runs, the document is unchanged."""
        import ObjectsFem

        folder = tempfile.mkdtemp(prefix="maxfcagent-test-geo-")
        self.addCleanup(shutil.rmtree, folder, True)
        name = self.call("fem.mesh_refinement", {"mesh": self.mesh, "kind": "advanced", "settings": {
            "Type": "MathEval", "Equation": "1 + x / 10"}})["name"]  # fmt: skip
        with self.subTest(route="object.set"):
            marker = os.path.join(folder, "set")
            self.call("object.set", {"object": name, "property": "Equation", "value": geo_payload(marker)})
            err = self.refused("fem.mesh_gmsh", {"mesh": self.mesh}, "invalid_params", "params.mesh")
            self.assertEqual((err.details.get("refinement"), err.details.get("property")), (name, "Equation"))
            self.assertIn("%r" % name, err.message)
            self.assertIn("Equation", err.message)
            self.assertFalse(os.path.exists(marker), "gmsh ran a System command set with object.set")
        with self.subTest(route="saved document"):
            marker = os.path.join(folder, "saved")
            self.doc.getObject(name).Equation = geo_payload(marker)
            path = os.path.join(folder, "Saved.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.doc_name = self.doc.Name
            err = self.refused("fem.mesh_gmsh", {"mesh": self.mesh}, "invalid_params", "params.mesh")
            self.assertEqual((err.details.get("refinement"), err.details.get("property")), (name, "Equation"))
            self.assertFalse(os.path.exists(marker), "gmsh ran a System command stored in a saved document")
        with self.subTest(route="a refinement linked from another"):
            marker = os.path.join(folder, "linked")
            mesh = self.doc.getObject(self.mesh)
            self.doc.getObject(name).Equation = "1 + x / 10"
            child = ObjectsFem.makeMeshAdvanced(self.doc, mesh)
            child.Type, child.Equation = "MathEval", geo_payload(marker)
            mesh.MeshRefinementList = [r for r in mesh.MeshRefinementList if r is not child]
            parent = self.doc.getObject(name)
            parent.Refinements = [child]
            self.doc.recompute()
            err = self.refused("fem.mesh_gmsh", {"mesh": self.mesh}, "invalid_params", "params.mesh")
            self.assertEqual((err.details.get("refinement"), err.details.get("property")), (child.Name, "Equation"))
            self.assertFalse(os.path.exists(marker), "gmsh ran a System command of a linked refinement")

    def test_a_setting_of_an_unknown_property_type_is_refused(self):
        """R3-003: a setting whose property type the tool does not know is refused, not read as refinement links."""
        import ObjectsFem

        make = ObjectsFem.makeMeshRegion

        def planted(*args, **kwargs):
            obj = make(*args, **kwargs)
            obj.addProperty("App::PropertyColor", "Tint", "Test")
            return obj

        ObjectsFem.makeMeshRegion = planted
        self.addCleanup(setattr, ObjectsFem, "makeMeshRegion", make)
        for value in (["Box"], []):
            with self.subTest(value=value):
                err = self.refused("fem.mesh_refinement", {"mesh": self.mesh, "kind": "region", "references": [
                    "Box"], "settings": {"CharacteristicLength": 1, "Tint": value}}, "invalid_params",
                    "params.settings.Tint")  # fmt: skip
                self.assertIn("App::PropertyColor", err.message)

    def test_netgen_takes_only_regions(self):
        builtin = self.call("fem.mesh_netgen", {"shape": "Box", "fineness": "VeryCoarse"})["name"]
        self.refused("fem.mesh_refinement", {"mesh": builtin, "kind": "region", "references": ["Box"],
                                             "settings": {"CharacteristicLength": 1}}, "invalid_params",
                     "params.mesh")  # fmt: skip

    def test_refusals_leave_the_document_unchanged(self):
        other = self.gmsh()
        foreign = self.call("fem.mesh_refinement", {"mesh": other, "kind": "distance", "references": [
            {"object": "Box", "sub": "Edge1"}]})["name"]  # fmt: skip
        face = [{"object": "Box", "sub": "Face1"}]
        for params, code, path in (
            ({"kind": "region", "references": face, "settings": {"CharacteristicLength": 1}}, "invalid_params",
             "params.mesh"),
            ({"mesh": "Box", "kind": "group", "references": face}, "bad_reference", "params.mesh"),
            ({"mesh": self.mesh, "kind": "region", "references": face}, "invalid_params",
             "params.settings.CharacteristicLength"),
            ({"mesh": self.mesh, "kind": "region", "references": face, "settings": {"CharacteristicLength": 0}},
             "invalid_params", "params.settings.CharacteristicLength"),
            ({"mesh": self.mesh, "kind": "region", "settings": {"CharacteristicLength": 1}}, "invalid_params",
             "params.references"),
            ({"mesh": self.mesh, "kind": "group", "references": face, "settings": {"UseLable": True}},
             "invalid_params", "params.settings.UseLable"),
            ({"mesh": self.mesh, "kind": "group", "references": face, "settings": {"UseLabel": 1}},
             "invalid_params", "params.settings.UseLabel"),
            ({"mesh": self.mesh, "kind": "group", "references": face, "settings": {"References": []}},
             "invalid_params", "params.settings.References"),
            ({"mesh": self.mesh, "kind": "distance", "references": face, "settings": {"SizeMinimum": -1}},
             "invalid_params", "params.settings.SizeMinimum"),
            ({"mesh": self.mesh, "kind": "distance", "references": face, "settings": {"Sampling": 1.5}},
             "invalid_params", "params.settings.Sampling"),
            ({"mesh": self.mesh, "kind": "boundary_layer", "references": face}, "invalid_params",
             "params.settings.MinimumThickness"),
            ({"mesh": self.mesh, "kind": "transfinite_curve", "references": face}, "bad_reference",
             "params.references[0].sub"),
            ({"mesh": self.mesh, "kind": "transfinite_curve", "references": [{"object": "Box", "sub": "Edge1"}],
              "settings": {"Distribution": "Linear"}}, "invalid_params", "params.settings.Distribution"),
            ({"mesh": self.mesh, "kind": "shape", "references": face}, "invalid_params", "params.references"),
            ({"mesh": self.mesh, "kind": "shape", "settings": {"SphereCenter": [1, 2]}}, "invalid_params",
             "params.settings.SphereCenter"),
            ({"mesh": self.mesh, "kind": "advanced", "settings": {"Equation": 3}}, "invalid_params",
             "params.settings.Equation"),
            ({"mesh": self.mesh, "kind": "manipulate"}, "invalid_params", "params.settings.Refinement"),
            ({"mesh": self.mesh, "kind": "manipulate", "settings": {"Refinement": foreign}}, "invalid_params",
             "params.settings.Refinement"),
            ({"mesh": self.mesh, "kind": "advanced", "settings": {"Refinements": ["Nope"]}}, "bad_reference",
             "params.settings.Refinements[0]"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.mesh_refinement", params, code, path)


class MeshDataTest(MeshTestCase):
    def setUp(self):
        super().setUp()
        self.box()
        self.mesh = self.gmsh()

    def test_mesh_info_is_read_only(self):
        undo = self.doc.UndoCount
        result = self.call("fem.mesh_info", {"mesh": self.mesh})
        mesh = self.doc.getObject(self.mesh).FemMesh
        self.assertEqual(self.doc.UndoCount, undo)
        self.assertEqual((result["name"], result["fem_type"], result["shape"]), (self.mesh, "Fem::FemMeshGmsh",
                                                                                 "Box"))  # fmt: skip
        self.assertEqual(result["nodes"], mesh.NodeCount)
        self.assertEqual(result["elements"], {"edges": mesh.EdgeCount, "faces": mesh.FaceCount,
                                              "volumes": mesh.VolumeCount, "triangles": mesh.TriangleCount,
                                              "quadrangles": mesh.QuadrangleCount, "tetrahedra": mesh.TetraCount,
                                              "hexahedra": mesh.HexaCount, "pyramids": mesh.PyramidCount,
                                              "prisms": mesh.PrismCount})  # fmt: skip
        self.assertEqual(len(result["groups"]), mesh.GroupCount)
        self.assertIn({"name": "Face1", "type": "Face", "elements": len(mesh.getGroupElements(
            next(i for i in mesh.Groups if mesh.getGroupName(i) == "Face1")))}, result["groups"])  # fmt: skip
        self.assertEqual((result["refinements"], result["mesh_groups"], result["analysis"]), ([], [], None))
        self.refused("fem.mesh_info", {"mesh": "Box"}, "bad_reference", "params.mesh")

    def test_clear_the_mesh_or_its_groups(self):
        nodes = self.counts(self.mesh)["nodes"]
        result = self.create("fem.mesh_clear", {"mesh": self.mesh, "groups": True})
        mesh = self.doc.getObject(self.mesh).FemMesh
        self.assertEqual((mesh.GroupCount, mesh.NodeCount, result["groups"], result["nodes"]), (0, nodes, 0, nodes))
        self.assertIn(UNDO_NOTE, result["note"])
        result = self.create("fem.mesh_clear", {"mesh": self.mesh})
        self.assertEqual((self.doc.getObject(self.mesh).FemMesh.NodeCount, result["nodes"]), (0, 0))
        self.assertIn(UNDO_NOTE, result["note"])
        doc = next(t for t in self.reg.find("fem.mesh_clear", 30) if t["id"] == "fem.mesh_clear")["doc"]
        self.assertIn(UNDO_NOTE, doc)

    def test_undo_of_a_clear_keeps_the_mesh_cleared(self):
        """R3-001: undo restores the document's objects, not the cleared FemMesh (L7)."""
        before = self.snapshot()[0]
        self.call("fem.mesh_clear", {"mesh": self.mesh})
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.assertEqual(self.counts(self.mesh)["nodes"], 0, "the cleared mesh stays cleared after undo")
        self.call("fem.mesh_gmsh", {"mesh": self.mesh})
        self.assertGreater(self.counts(self.mesh)["nodes"], 0, "a remesh rebuilds it")
        self.refused("fem.mesh_clear", {"mesh": "Box"}, "bad_reference", "params.mesh")

    def test_fem_mesh_to_mesh(self):
        result = self.create("fem.mesh_to_mesh", {"mesh": self.mesh, "name": "Skin"})
        obj = self.obj(result)
        self.assertEqual((obj.TypeId, obj.Label, result["source"]), ("Mesh::Feature", "Skin", self.mesh))
        self.assertGreater(obj.Mesh.CountFacets, 0)
        self.assertEqual((result["facets"], result["points"]), (obj.Mesh.CountFacets, obj.Mesh.CountPoints))
        self.assertTrue(obj.Mesh.isSolid())  # the closed skin of the box
        empty = self.gmsh()
        self.call("fem.mesh_clear", {"mesh": empty})
        self.refused("fem.mesh_to_mesh", {"mesh": empty}, "invalid_params", "params.mesh")

    def test_node_sets(self):
        mesh = self.doc.getObject(self.mesh).FemMesh
        on_face = sorted(mesh.getNodesByFace(self.doc.Box.Shape.Face1))
        result = self.create("fem.mesh_node_set", {"mesh": self.mesh, "references": [
            {"object": "Box", "sub": "Face1"}], "name": "Fixed nodes"})  # fmt: skip
        obj = self.obj(result)
        self.assertEqual((obj.TypeId, obj.FemMesh, obj.Label), ("Fem::FemSetNodesObject",
                                                                 self.doc.getObject(self.mesh), "Fixed nodes"))
        self.assertEqual((sorted(obj.Nodes), result["nodes"]), (on_face, len(on_face)))
        by_id = self.create("fem.mesh_node_set", {"mesh": self.mesh, "nodes": [1, 2, 3], "references": [
            {"object": "Box", "sub": "Vertex1"}]})  # fmt: skip
        self.assertEqual(sorted(self.obj(by_id).Nodes), sorted({1, 2, 3} | set(mesh.getNodesByVertex(
            self.doc.Box.Shape.Vertex1))))  # fmt: skip
        empty = self.gmsh()
        self.call("fem.mesh_clear", {"mesh": empty})
        for params, code, path in (
            ({"mesh": self.mesh}, "invalid_params", "params.nodes"),
            ({"mesh": self.mesh, "nodes": [0]}, "invalid_params", "params.nodes[0]"),
            ({"mesh": self.mesh, "nodes": [mesh.NodeCount + 1]}, "invalid_params", "params.nodes[0]"),
            ({"mesh": self.mesh, "references": [{"object": "Box", "sub": "Face9"}]}, "bad_reference",
             "params.references[0].sub"),
            ({"mesh": empty, "nodes": [1]}, "invalid_params", "params.mesh"),
            ({"mesh": "Box", "nodes": [1]}, "bad_reference", "params.mesh"),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.refused("fem.mesh_node_set", params, code, path)


class ExamplesTest(MeshTestCase):
    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
