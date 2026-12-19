# SPDX-License-Identifier: LGPL-3.0-only
"""mesh.from_shape, mesh.primitive, mesh.evaluate and mesh.repair (wave 5, T6)."""

import json
import math

import FreeCAD as App
import Mesh
import MeshPart
import Part

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS

from _support import DocTestCase

V = App.Vector


def box_mesh(size=10):
    return MeshPart.meshFromShape(Shape=Part.makeBox(size, size, size), LinearDeflection=0.1)


def raw_mesh(points, facets):
    mesh = Mesh.Mesh()
    mesh.addFacets((points, facets), False)  # no checks: keeps the defects as given
    return mesh


def broken(kind):
    """A mesh with one kind of defect, built from facets."""
    points, facets = box_mesh().Topology
    points, facets = list(points), list(facets)
    if kind == "hole":
        return raw_mesh(points, facets[2:])
    if kind == "one_flipped":
        a, b, c = facets[0]
        return raw_mesh(points, [(a, c, b)] + facets[1:])
    if kind == "inward":
        return raw_mesh(points, [(a, c, b) for a, b, c in facets])
    if kind == "duplicated_facet":
        return raw_mesh(points, facets + [facets[0]])
    if kind == "duplicated_point":
        a, b, c = facets[0]
        return raw_mesh(points + [points[a]], [(len(points), b, c)] + facets[1:])
    if kind == "degenerated":
        return raw_mesh(points, facets + [(0, 0, 1)])
    if kind == "non_manifold":
        a, b, _ = facets[0]
        return raw_mesh(points + [V(5, 5, 30)], facets + [(a, b, len(points))])
    if kind == "self_intersecting":
        mesh, other = box_mesh(), box_mesh()
        other.translate(5, 5, 5)
        mesh.addMesh(other)
        return mesh
    if kind == "fold":  # a 3x3 grid whose centre point is pulled past its neighbours
        grid = {(i, j): V(i * 10, j * 10, 0) for i in range(3) for j in range(3)}
        grid[1, 1] = V(25, 25, 0)
        triangles = []
        for i in range(2):
            for j in range(2):
                triangles += [[grid[i, j], grid[i + 1, j], grid[i + 1, j + 1]],
                              [grid[i, j], grid[i + 1, j + 1], grid[i, j + 1]]]  # fmt: skip
        return Mesh.Mesh(triangles)
    if kind == "needle":
        return Mesh.Mesh([[V(0, 0, 0), V(10, 0, 0), V(10, 0.001, 0)], [V(0, 0, 0), V(10, 0.001, 0), V(0, 10, 0)]])
    if kind == "only_needle":
        return Mesh.Mesh([[V(0, 0, 0), V(10, 0, 0), V(10, 0.001, 0)]])
    if kind == "corrupted":
        return raw_mesh([V(0, 0, 0), V(10, 0, 0), V(0, 10, 0)], [(0, 1, 2), (0, 1, 99)])
    raise ValueError(kind)


class MeshTestCase(DocTestCase):
    def feature(self, mesh, name="Mesh", at=(0, 0, 0)):
        obj = self.doc.addObject("Mesh::Feature", name)
        if mesh is not None:
            obj.Mesh = mesh
        obj.Placement.Base = V(*at)
        self.doc.recompute()
        return obj

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        meshes = {o.Name: o.Mesh.Topology for o in self.doc.Objects if o.isDerivedFrom("Mesh::Feature")}
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before))
        self.assertEqual({o.Name: o.Mesh.Topology for o in self.doc.Objects if o.isDerivedFrom("Mesh::Feature")},
                         meshes)  # fmt: skip
        if path is not None:
            self.assertEqual(err.details.get("path") or err.details["errors"][0]["path"], path)
        for word in words:
            self.assertIn(word, err.message)
        return err


class FromShapeTest(MeshTestCase):
    def test_box_mesh_is_a_closed_solid_with_the_shape_volume(self):
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        result = self.call("mesh.from_shape", {"object": "Box"})
        self.assertEqual(result["verification"]["recompute"], "ok")
        mesh = self.doc.getObject(result["name"])
        self.assertEqual((mesh.TypeId, result["type"], result["source"], result["parametric"]),
                         ("Mesh::Feature", "Mesh::Feature", box.Name, False))  # fmt: skip
        self.assertEqual((mesh.Mesh.CountFacets, result["mesh"]["facets"], result["mesh"]["solid"]), (12, 12, True))
        self.assertAlmostEqual(mesh.Mesh.Volume, 1000, places=3)
        self.assertEqual(result["mesh"]["volume"], 1000)
        self.assertEqual(result["mesh"]["bbox"], {"min": [0, 0, 0], "max": [10, 10, 10]})
        self.assertEqual(result["method"], "standard")

    def test_finer_settings_give_more_facets_and_a_closer_volume(self):
        cylinder = Part.makeCylinder(5, 10)
        feature = self.doc.addObject("Part::Feature", "Cyl")
        feature.Shape = cylinder
        self.doc.recompute()
        coarse = self.call("mesh.from_shape", {"object": "Cyl", "linear_deflection": 1})["mesh"]
        fine = self.call("mesh.from_shape", {"object": "Cyl", "linear_deflection": 0.01})["mesh"]
        angular = self.call("mesh.from_shape", {"object": "Cyl", "linear_deflection": 1, "angular_deflection": 3})
        relative = self.call("mesh.from_shape", {"object": "Cyl", "linear_deflection": 0.01, "relative": True})
        self.assertLess(coarse["facets"], fine["facets"])
        self.assertLess(coarse["facets"], angular["mesh"]["facets"])
        self.assertNotEqual(relative["mesh"]["facets"], fine["facets"])
        self.assertLess(abs(fine["volume"] - cylinder.Volume), abs(coarse["volume"] - cylinder.Volume))
        self.assertLess(abs(fine["volume"] - cylinder.Volume) / cylinder.Volume, 0.01)
        self.assertEqual(angular["settings"], {"linear_deflection": 1, "angular_deflection": 3, "relative": False,
                                               "segments": False})  # fmt: skip

    def test_segments_per_face_and_mefisto_max_length(self):
        self.doc.addObject("Part::Cylinder", "Cyl")
        self.doc.recompute()
        segmented = self.call("mesh.from_shape", {"object": "Cyl", "segments": True})
        mesh = self.doc.getObject(segmented["name"]).Mesh
        self.assertEqual((mesh.countSegments(), segmented["mesh"]["segments"]), (3, 3))
        coarse = self.call("mesh.from_shape", {"object": "Cyl", "method": "mefisto", "max_length": 4})
        fine = self.call("mesh.from_shape", {"object": "Cyl", "method": "mefisto", "max_length": 1})
        self.assertEqual((fine["method"], fine["settings"]), ("mefisto", {"max_length": 1}))
        self.assertLess(coarse["mesh"]["facets"], fine["mesh"]["facets"])

    def test_objects_in_a_container_are_meshed_in_document_coordinates(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = V(100, 0, 0)
        box = self.doc.addObject("Part::Box", "Box")
        part.addObject(box)
        body = self.make_plate()[0]
        part.addObject(self.doc.getObject(body))
        self.doc.recompute()
        result = self.call("mesh.from_shape", {"object": "Box"})
        self.assertEqual(result["mesh"]["bbox"], {"min": [100, 0, 0], "max": [110, 10, 10]})
        self.assertEqual(self.doc.getObject(result["name"]).getParentGeoFeatureGroup(), None)
        plate = self.call("mesh.from_shape", {"object": body})
        self.assertEqual(plate["mesh"]["bbox"], {"min": [100, 0, 0], "max": [200, 60, 8]})
        self.assertAlmostEqual(plate["mesh"]["volume"], 100 * 60 * 8, places=3)

    def test_bad_calls_change_nothing(self):
        self.doc.addObject("Part::Box", "Box")
        self.doc.addObject("Part::Circle", "Circle")
        self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.feature(box_mesh(), "BoxMesh")
        self.doc.recompute()
        for params, code, path, words in (
            ({"object": "Group"}, BAD_REFERENCE, "params.object", ("no shape",)),
            ({"object": "BoxMesh"}, BAD_REFERENCE, "params.object", ("already a mesh",)),
            ({"object": "Circle"}, BAD_REFERENCE, "params.object", ("no faces",)),
            ({"object": "Missing"}, BAD_REFERENCE, None, ()),
            ({"object": "Box", "linear_deflection": 0}, INVALID_PARAMS, "params.linear_deflection", ("> 0",)),
            ({"object": "Box", "angular_deflection": 0}, INVALID_PARAMS, "params.angular_deflection", ("> 0",)),
            ({"object": "Box", "angular_deflection": 181}, INVALID_PARAMS, "params.angular_deflection", ("180",)),
            ({"object": "Box", "max_length": 2}, INVALID_PARAMS, "params.max_length", ("mefisto",)),
            ({"object": "Box", "method": "mefisto"}, INVALID_PARAMS, "params.max_length", ("required",)),
            ({"object": "Box", "method": "mefisto", "max_length": 0}, INVALID_PARAMS, "params.max_length", ("> 0",)),
            ({"object": "Box", "method": "mefisto", "max_length": 1, "relative": True}, INVALID_PARAMS,
             "params.relative", ("standard",)),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("mesh.from_shape", params, code, path, words)


class PrimitiveTest(MeshTestCase):
    def test_each_regular_solid(self):
        for params, type_id, volume, bbox in (
            ({"shape": "box", "length": 10, "width": 20, "height": 30}, "Mesh::Cube", 6000,
             {"min": [-5, -10, -15], "max": [5, 10, 15]}),
            ({"shape": "cylinder", "radius": 5, "length": 10, "sampling": 100}, "Mesh::Cylinder", math.pi * 250, None),
            ({"shape": "cone", "radius1": 5, "radius2": 0, "length": 10, "sampling": 100}, "Mesh::Cone",
             math.pi * 250 / 3, None),
            ({"shape": "sphere", "radius": 5, "sampling": 100}, "Mesh::Sphere", 4 / 3 * math.pi * 125, None),
            ({"shape": "ellipsoid", "radius1": 5, "radius2": 2, "sampling": 100}, "Mesh::Ellipsoid",
             4 / 3 * math.pi * 20, None),
            ({"shape": "torus", "radius1": 10, "radius2": 2, "sampling": 100}, "Mesh::Torus",
             2 * math.pi ** 2 * 10 * 4, None),
        ):  # fmt: skip
            with self.subTest(shape=params["shape"]):
                result = self.call("mesh.primitive", params)
                obj = self.doc.getObject(result["name"])
                self.assertEqual((obj.TypeId, result["type"], result["mesh"]["solid"]), (type_id, type_id, True))
                self.assertLess(abs(obj.Mesh.Volume - volume) / volume, 0.01)
                if bbox:
                    self.assertEqual(result["mesh"]["bbox"], bbox)

    def test_open_cylinder_edge_length_and_placement(self):
        closed = self.call("mesh.primitive", {"shape": "cylinder", "radius": 2, "length": 10})
        open_ = self.call("mesh.primitive", {"shape": "cylinder", "radius": 2, "length": 10, "closed": False,
                                              "edge_length": 0.5, "position": [0, 0, 5],
                                              "rotation": {"axis": [0, 1, 0], "angle": -90}})  # fmt: skip
        obj = self.doc.getObject(open_["name"])
        self.assertEqual((obj.Closed, obj.EdgeLength.Value, open_["mesh"]["solid"]), (False, 0.5, False))
        self.assertGreater(open_["mesh"]["facets"], closed["mesh"]["facets"])
        self.assertVectorAlmostEqual(open_["mesh"]["bbox"]["min"][2:] + open_["mesh"]["bbox"]["max"][2:], [5, 15],
                                     places=4)  # fmt: skip
        self.assertEqual(open_["placement"]["position"], [0, 0, 5])

    def test_bad_fields_change_nothing(self):
        for params, path, words in (
            ({"shape": "box", "length": 10, "width": 10}, "params.height", ("required",)),
            ({"shape": "box", "length": 10, "width": 10, "height": 10, "radius": 2}, "params.radius", ("not a field",)),
            ({"shape": "sphere", "radius": 0}, "params.radius", ("> 0",)),
            ({"shape": "sphere", "radius": 5, "sampling": 2}, "params.sampling", (">= 3",)),
            ({"shape": "cylinder", "radius": 5, "length": 10, "edge_length": 0}, "params.edge_length", ("> 0",)),
            ({"shape": "cone", "radius1": 0, "radius2": 0, "length": 10}, "params.radius2", ("both",)),
            ({"shape": "cone", "radius1": -1, "radius2": 2, "length": 10}, "params.radius1", (">= 0",)),
            ({"shape": "torus", "radius1": 2, "radius2": 3}, "params.radius2", ("less than radius1",)),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("mesh.primitive", params, INVALID_PARAMS, path, words)


class EvaluateTest(MeshTestCase):
    def evaluate(self, kind, **params):
        self.feature(broken(kind) if kind else box_mesh(), kind or "Good")
        before = self.snapshot()
        result = self.call("mesh.evaluate", dict(params, mesh=kind or "Good"))
        self.assertEqual(self.snapshot(), before)  # read-only
        self.assertNotIn("verification", result)
        return result

    def test_a_good_mesh_has_no_problems(self):
        result = self.evaluate(None)
        expected = {"facets": 12, "points": 8, "edges": 18, "components": 1, "volume": 1000, "area": 600,
                    "solid": True, "closed": True, "open_edges": 0, "holes": 0, "wrong_oriented_facets": 0,
                    "inward": False, "duplicated_points": 0, "duplicated_facets": 0, "degenerated_facets": 0,
                    "folds": 0, "non_manifolds": False, "self_intersections": 0, "corrupted": False,
                    "problems": [], "ok": True}  # fmt: skip
        self.assertEqual({k: result[k] for k in expected}, expected)
        self.assertEqual(result["bbox"], {"min": [0, 0, 0], "max": [10, 10, 10]})

    def test_each_defect_is_found_with_its_repair(self):
        for kind, field, value, repair in (
            ("hole", "holes", 1, "fill_holes"),
            ("one_flipped", "wrong_oriented_facets", 1, "harmonize_normals"),
            ("inward", "inward", True, "flip_normals"),
            ("duplicated_facet", "duplicated_facets", 1, "remove_duplicated_facets"),
            ("duplicated_point", "duplicated_points", 1, "remove_duplicated_points"),
            ("degenerated", "degenerated_facets", 1, "fix_degenerations"),
            ("non_manifold", "non_manifolds", True, "remove_non_manifolds"),
            ("self_intersecting", "self_intersections", 12, "fix_self_intersections"),
            ("fold", "folds", 4, "remove_folds"),
            ("corrupted", "corrupted", True, "fix_indices"),
        ):
            with self.subTest(kind=kind):
                result = self.evaluate(kind)
                self.assertEqual(result[field], value)
                self.assertIn({"problem": field, "repair": repair}, result["problems"])
                self.assertFalse(result["ok"])
        hole = self.doc.getObject("hole")
        result = self.call("mesh.evaluate", {"mesh": "hole"})
        self.assertEqual((result["open_edges"], result["closed"], result["solid"], result["volume"]),
                         (4, False, False, None))  # fmt: skip
        self.assertEqual(hole.Mesh.CountFacets, 10)

    def test_corrupted_mesh_skips_the_geometric_checks(self):
        result = self.evaluate("corrupted")
        self.assertEqual(result["problems"], [{"problem": "corrupted", "repair": "fix_indices"}])
        for field in ("self_intersections", "folds", "degenerated_facets", "inward", "holes"):
            self.assertIsNone(result[field], field)

    def test_curvature_summary_and_facet_info(self):
        sphere = self.doc.addObject("Mesh::Sphere", "Ball")
        sphere.Radius = 5
        self.doc.recompute()
        result = self.call("mesh.evaluate", {"mesh": "Ball", "curvature": True, "facets": [0]})
        curvature = result["curvature"]
        self.assertEqual(set(curvature), {"max", "min", "mean", "gaussian"})
        self.assertLess(abs(curvature["mean"]["average"] - 0.2), 0.02)
        self.assertLess(abs(curvature["gaussian"]["average"] - 0.04), 0.008)
        facet = result["facet_info"][0]
        self.assertEqual((facet["index"], len(facet["points"]), len(facet["neighbours"])), (0, 3, 3))
        self.assertAlmostEqual(facet["area"], sphere.Mesh.Facets[0].Area, places=5)
        self.assertNotIn("curvature", self.call("mesh.evaluate", {"mesh": "Ball"}))

    def test_bad_calls(self):
        self.feature(box_mesh(), "Good")
        self.feature(None, "Empty")
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        for params, code, path, words in (
            ({"mesh": "Box"}, BAD_REFERENCE, "params.mesh", ("Mesh::Feature",)),
            ({"mesh": "Empty"}, INVALID_PARAMS, "params.mesh", ("no triangles",)),
            ({"mesh": "Good", "facets": [12]}, INVALID_PARAMS, "params.facets[0]", ("0 to 11",)),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("mesh.evaluate", params, code, path, words)


class RepairTest(MeshTestCase):
    def repair(self, kind, operations, **params):
        obj = self.feature(broken(kind), kind, at=(0, 0, 50))
        undo = self.doc.UndoCount
        result = self.call("mesh.repair", dict(params, mesh=kind, operations=operations))
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(self.doc.UndoCount, undo + 1)  # one transaction
        self.assertEqual(result["after"]["facets"], obj.Mesh.CountFacets)
        self.assertEqual(obj.Placement.Base, V(0, 0, 50))
        return result

    def test_each_repair_fixes_what_it_claims(self):
        for kind, operation, params, field, before, after in (
            ("hole", "fill_holes", {"max_hole_edges": 4}, "holes", 1, 0),
            ("one_flipped", "harmonize_normals", {}, "wrong_oriented_facets", 1, 0),
            ("inward", "flip_normals", {}, "inward", True, False),
            ("duplicated_facet", "remove_duplicated_facets", {}, "duplicated_facets", 1, 0),
            ("duplicated_point", "remove_duplicated_points", {}, "duplicated_points", 1, 0),
            ("degenerated", "fix_degenerations", {}, "degenerated_facets", 1, 0),
            ("non_manifold", "remove_non_manifolds", {}, "non_manifolds", True, False),
            ("self_intersecting", "fix_self_intersections", {}, "self_intersections", 12, 0),
            ("fold", "remove_folds", {}, "folds", 4, 0),
            ("corrupted", "fix_indices", {}, "corrupted", True, False),
        ):
            with self.subTest(kind=kind):
                result = self.repair(kind, [operation], **params)
                self.assertEqual((result["before"][field], result["after"][field]), (before, after))
                self.assertEqual(result["operations"], [{"operation": operation, "changed": True}])
        solid = self.call("mesh.evaluate", {"mesh": "hole"})
        self.assertEqual((solid["solid"], solid["ok"], solid["volume"]), (True, True, 1000))

    def test_needles_and_an_ordered_list_with_a_no_op_step(self):
        result = self.repair("needle", ["remove_needles"], needle_length=0.01)
        self.assertEqual((result["before"]["facets"], result["after"]["facets"]), (2, 1))
        result = self.repair("duplicated_facet", ["harmonize_normals", "remove_duplicated_facets"])
        self.assertEqual(result["operations"], [
            {"operation": "harmonize_normals", "changed": False},
            {"operation": "remove_duplicated_facets", "changed": True},
        ])
        self.assertTrue(result["after"]["ok"])

    def test_undo_restores_the_mesh(self):
        obj = self.feature(broken("hole"), "Holed")
        self.call("mesh.repair", {"mesh": "Holed", "operations": ["fill_holes"], "max_hole_edges": 10})
        self.assertEqual(obj.Mesh.CountFacets, 12)
        self.call("document.undo", {})
        self.assertEqual(obj.Mesh.CountFacets, 10)

    def test_bad_calls_change_nothing(self):
        self.feature(box_mesh(), "Good")
        self.feature(broken("hole"), "Holed")
        self.feature(broken("inward"), "Inward")
        self.feature(broken("only_needle"), "Needle")
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        for params, code, path, words in (
            ({"mesh": "Good", "operations": ["harmonize_normals", "remove_folds"]}, EXECUTION_ERROR, None,
             ("nothing to repair", "harmonize_normals", "remove_folds", "mesh.evaluate")),
            ({"mesh": "Holed", "operations": ["fill_holes"], "max_hole_edges": 3}, EXECUTION_ERROR, None,
             ("nothing to repair",)),
            ({"mesh": "Inward", "operations": ["harmonize_normals"]}, EXECUTION_ERROR, None, ("flip_normals",)),
            ({"mesh": "Needle", "operations": ["remove_needles"], "needle_length": 0.01}, EXECUTION_ERROR, None,
             ("every facet",)),
            ({"mesh": "Box", "operations": ["flip_normals"]}, BAD_REFERENCE, "params.mesh", ("Mesh::Feature",)),
            ({"mesh": "Good", "operations": []}, INVALID_PARAMS, "params.operations", ("at least one",)),
            ({"mesh": "Good", "operations": ["flip_normals", "flip_normals"]}, INVALID_PARAMS, "params.operations",
             ("twice",)),
            ({"mesh": "Holed", "operations": ["fill_holes"]}, INVALID_PARAMS, "params.max_hole_edges", ("required",)),
            ({"mesh": "Holed", "operations": ["fill_holes"], "max_hole_edges": 2}, INVALID_PARAMS,
             "params.max_hole_edges", (">= 3",)),
            ({"mesh": "Good", "operations": ["flip_normals"], "max_hole_edges": 5}, INVALID_PARAMS,
             "params.max_hole_edges", ("fill_holes",)),
            ({"mesh": "Good", "operations": ["remove_needles"]}, INVALID_PARAMS, "params.needle_length",
             ("required",)),
            ({"mesh": "Good", "operations": ["remove_needles"], "needle_length": 0}, INVALID_PARAMS,
             "params.needle_length", ("> 0",)),
            ({"mesh": "Good", "operations": ["smooth"]}, INVALID_PARAMS, None, ()),
        ):  # fmt: skip
            with self.subTest(params=params):
                self.assertUnchanged("mesh.repair", params, code, path, words)


class CatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("mesh.from_shape", "mesh from shape tessellation deflection"),
            ("mesh.primitive", "mesh regular solid primitive"),
            ("mesh.evaluate", "evaluate mesh holes self intersections"),
            ("mesh.repair", "repair mesh fill holes normals"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])

    def test_read_only_and_mutating_tools(self):
        self.assertFalse(self.reg._tools["mesh.evaluate"].mutating)
        for tool in ("mesh.from_shape", "mesh.primitive", "mesh.repair"):
            self.assertTrue(self.reg._tools[tool].mutating, tool)
