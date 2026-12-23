# SPDX-License-Identifier: LGPL-3.0-only
"""part.check, make_solid, build, defeaturing, cross_sections and tolerance_set (wave 3, T8)."""

import json

import FreeCAD as App
import Part

from freecad.maxfcagent import schema

from _support import DocTestCase


class PartShapeTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube at the origin
        self.doc.recompute()

    def fixed(self, name, shape):
        obj = self.doc.addObject("Part::Feature", name)
        obj.Shape = shape
        return obj.Name

    def made(self, tool, params, parametric=False):
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok")
        shape = self.shape(result["name"])
        self.assertTrue(shape.isValid())
        self.assertEqual(result["parametric"], parametric)
        self.assertEqual("will not follow" in result.get("note", ""), not parametric)
        return result, shape

    def assertUnchanged(self, tool, params, code, path=None, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before), err.message)
        if path is not None:
            self.assertEqual(err.details.get("path"), path)
        for word in words:
            self.assertIn(word, err.message)


class CheckTest(PartShapeTestCase):
    def test_valid_shape_gives_its_info_and_changes_nothing(self):
        before = self.snapshot()
        result = self.call("part.check", {"object": "Box", "bop": True})
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((result["valid"], result["problems"]), (True, []))
        info = result["shape"]
        self.assertEqual((info["type"], info["solids"], info["faces"], info["edges"], info["vertexes"]),
                         ("Solid", 1, 6, 12, 8))  # fmt: skip
        self.assertEqual((info["volume"], info["area"], info["bbox"]["max"]), (1000, 600, [10, 10, 10]))

    def test_each_problem_names_its_sub_element(self):
        bowtie = [App.Vector(0, 0, 0), App.Vector(10, 10, 0), App.Vector(10, 0, 0), App.Vector(0, 10, 0)]
        name = self.fixed("Bowtie", Part.Face(Part.makePolygon(bowtie + bowtie[:1])))
        result = self.call("part.check", {"object": name})
        self.assertFalse(result["valid"])
        self.assertIn({"sub": "Face1", "type": "Face", "problem": "Self-intersecting wire; Unorientable shape"},
                      result["problems"])  # fmt: skip
        open_solid = self.fixed("Open", Part.Solid(Part.Shell(self.shape("Box").Faces[:5])))
        problems = self.call("part.check", {"object": open_solid})["problems"]
        self.assertEqual(problems, [{"sub": "Solid1", "type": "Solid", "problem": "not closed (open shell)"}])

    def test_the_boolean_check_of_an_infinite_line_is_refused(self):
        """26.3 crashes on an infinite line."""
        body = self.doc.addObject("PartDesign::Body", "Body")
        axis = next(o for o in body.Origin.OriginFeatures if o.Role == "X_Axis").Name
        line = Part.Line(App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        mixed = self.fixed("Mixed", Part.Compound([self.shape("Box"), line.toShape()]))
        half = self.fixed("Half", line.toShape(0, 1e100))
        for name in (axis, mixed, half):
            with self.subTest(name):
                self.assertUnchanged("part.check", {"object": name, "bop": True}, "invalid_params", "params.bop",
                                     ("infinite",))
                self.assertTrue(self.call("part.check", {"object": name})["valid"], "the other checks take it")

    def test_the_boolean_check_takes_an_infinite_plane(self):
        body = self.doc.addObject("PartDesign::Body", "Body")
        origin = next(o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane").Name
        datum = self.doc.addObject("Part::DatumPlane", "Plane").Name
        crossing = self.fixed("Crossing", Part.Compound([
            Part.Plane().toShape(), Part.Plane(App.Vector(), App.Vector(1, 0, 0)).toShape()]))  # fmt: skip
        for name in (origin, datum, crossing):
            with self.subTest(name):
                self.assertTrue(self.call("part.check", {"object": name, "bop": True})["valid"])
        mixed = self.fixed("Mixed", Part.Compound([self.shape("Box"), Part.Plane().toShape()]))
        [problem] = self.call("part.check", {"object": mixed, "bop": True})["problems"]
        self.assertIn("boolean check: ", problem["problem"])

    def test_object_without_shape_is_a_bad_reference(self):
        group = self.doc.addObject("App::DocumentObjectGroup", "Group").Name
        self.assertUnchanged("part.check", {"object": group}, "bad_reference", "params.object")


class MakeSolidTest(PartShapeTestCase):
    def test_faces_that_close_become_a_fixed_solid(self):
        faces = self.fixed("Faces", Part.Compound([f.copy() for f in self.shape("Box").Faces]))
        result, shape = self.made("part.make_solid", {"object": faces})
        self.assertEqual((result["shape"]["type"], round(shape.Volume, 6)), ("Solid", 1000))

    def test_a_solid_or_open_faces_are_errors(self):
        self.assertUnchanged("part.make_solid", {"object": "Box"}, "invalid_params", "params.object", ("already",))
        five = self.fixed("Five", Part.Compound(self.shape("Box").Faces[:5]))
        self.assertUnchanged("part.make_solid", {"object": five}, "execution_error", words=("closed",))


class BuildTest(PartShapeTestCase):
    def refs(self, kind, numbers, obj="Box"):
        return [{"object": obj, "sub": "%s%d" % (kind, n)} for n in numbers]

    def test_each_kind_from_sub_elements(self):
        for kind, elements, check in (
            ("edge", self.refs("Vertex", (1, 2)), lambda s: s.Length),
            ("wire", self.refs("Edge", (3, 1, 4, 2)), lambda s: s.isClosed()),
            ("face", self.refs("Edge", (1, 2, 3, 4)), lambda s: s.Area),  # Box Face1 (x = 0)
            ("face", self.refs("Vertex", (1, 2, 4, 3)), lambda s: s.Area),
            ("shell", self.refs("Face", (1, 3)), lambda s: len(s.Faces)),
            ("solid", self.refs("Face", range(1, 7)), lambda s: s.Volume),
        ):
            with self.subTest(kind=kind, elements=elements):
                result, shape = self.made("part.build", {"kind": kind, "elements": elements})
                self.assertEqual(shape.ShapeType, kind.capitalize())
                self.assertAlmostEqual(check(shape), {"edge": 10, "wire": 1, "face": 100, "shell": 2,
                                                      "solid": 1000}[kind])  # fmt: skip

    def test_elements_inside_moved_containers_are_in_global_coordinates(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(100, 0, 0)
        part.addObject(self.doc.addObject("Part::Box", "Inner"))
        body, _sketch, pad = self.make_plate()
        self.doc.getObject(body).Placement.Base = App.Vector(0, 0, 50)
        self.doc.recompute()
        _result, edge = self.made("part.build", {"kind": "edge", "elements": self.refs("Vertex", (1, 2), "Inner")})
        self.assertAlmostEqual(edge.BoundBox.XMin, 100, places=6)
        top = self.shape(pad).getElement(self.find_face(pad, [0, 0, 1]))
        edges = [{"object": pad, "sub": "Edge%d" % i} for i, e in enumerate(self.shape(pad).Edges, 1)
                 if any(e.isSame(t) for t in top.Edges)]  # fmt: skip
        _result, face = self.made("part.build", {"kind": "face", "elements": edges})
        self.assertAlmostEqual(face.BoundBox.ZMin, 58, places=6)

    def test_bad_elements_are_errors_that_roll_back(self):
        for kind, elements, code, path, word in (
            ("edge", self.refs("Vertex", (1, 2, 3)), "invalid_params", "params.elements", "2 vertices"),
            ("wire", self.refs("Face", (1,)), "bad_reference", "params.elements[0].sub", "Edge"),
            ("wire", self.refs("Edge", (1, 6)), "execution_error", None, "connect"),
            ("face", self.refs("Vertex", (1, 2, 3, 4)), "execution_error", None, "order"),
            ("shell", self.refs("Face", (1, 2)), "execution_error", None, "share edges"),
            ("solid", self.refs("Face", range(1, 6)), "execution_error", None, "closed"),
        ):
            with self.subTest(kind=kind, elements=elements):
                self.assertUnchanged("part.build", {"kind": kind, "elements": elements}, code, path, (word,))


class DefeaturingTest(PartShapeTestCase):
    def setUp(self):
        super().setUp()
        holed = self.shape("Box").cut(Part.makeCylinder(2, 10, App.Vector(5, 5, 0)))
        self.holed = self.fixed("Holed", holed)  # Face7 is the hole

    def test_deleting_the_hole_face_fills_the_hole(self):
        result, shape = self.made("part.defeaturing", {"object": self.holed, "faces": ["Face7"]})
        self.assertEqual((round(shape.Volume, 6), len(shape.Faces)), (1000, 6))
        self.assertFalse(self.doc.getObject(self.holed).Visibility)

    def test_faces_that_26_3_keeps_and_bad_faces_are_errors(self):
        self.assertUnchanged("part.defeaturing", {"object": self.holed, "faces": ["Face1"]}, "execution_error",
                             words=("unchanged",))  # fmt: skip
        self.assertUnchanged("part.defeaturing", {"object": self.holed, "faces": []}, "invalid_params", "params.faces")
        self.assertUnchanged("part.defeaturing", {"object": self.holed, "faces": ["Edge1"]}, "bad_reference",
                             "params.faces[0]")  # fmt: skip


class CrossSectionsTest(PartShapeTestCase):
    def test_sections_at_each_position(self):
        result, shape = self.made("part.cross_sections", {"object": "Box", "plane": "XY", "positions": [2, 5]})
        self.assertEqual(result["sections"], [{"position": 2, "wires": 1}, {"position": 5, "wires": 1}])
        self.assertEqual((len(shape.Wires), round(shape.Length, 6), shape.BoundBox.ZMax), (2, 80, 5))

    def test_a_position_outside_the_shape_is_invalid(self):
        params = {"object": "Box", "plane": "YZ", "positions": [5, 50]}
        self.assertUnchanged("part.cross_sections", params, "invalid_params", "params.positions[1]", ("0..10",))
        params = {"object": "Box", "plane": "XY", "positions": []}
        self.assertUnchanged("part.cross_sections", params, "invalid_params", "params.positions")


class ToleranceSetTest(PartShapeTestCase):
    def test_raises_the_tolerance_parametrically(self):
        result, shape = self.made("part.tolerance_set", {"objects": ["Box"], "min_tolerance": 0.01}, True)
        self.assertEqual(self.doc.getObject(result["name"]).TypeId, "Part::FeaturePython")
        self.assertAlmostEqual(shape.getTolerance(-1), 0.01)
        self.assertFalse(self.doc.getObject("Box").Visibility)

    def test_values_26_3_ignores_or_clamps_are_invalid(self):
        for params, code, path in (
            ({"min_tolerance": 0}, "invalid_params", "params.min_tolerance"),
            ({"min_tolerance": 0.01, "max_tolerance": 0.001}, "invalid_params", "params.max_tolerance"),
            ({"min_tolerance": 1e-9}, "execution_error", None),
        ):
            with self.subTest(params=params):
                self.assertUnchanged("part.tolerance_set", dict(params, objects=["Box"]), code, path)


class MovedContainerTest(PartShapeTestCase):
    """Sources inside a Body moved to z = 50 and an App::Part moved to x = 100: their Shape is local to the
    container, while the tools' results are created at the document root."""

    def setUp(self):
        super().setUp()
        holed = self.shape("Box").cut(Part.makeCylinder(2, 10, App.Vector(5, 5, 0)))  # Face7 is the hole
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(100, 0, 0)
        part.addObject(self.doc.getObject(self.fixed("PartHoled", holed)))
        faces = Part.Compound([f.copy() for f in self.shape("Box").Faces])
        part.addObject(self.doc.getObject(self.fixed("PartFaces", faces)))
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.Placement.Base = App.Vector(0, 0, 50)
        box = self.doc.addObject("PartDesign::AdditiveBox", "BodyBox")
        body.addObject(box)
        hole = self.doc.addObject("PartDesign::SubtractiveCylinder", "BodyHoled")  # Face7 is the hole
        body.addObject(hole)
        hole.Radius, hole.Height, hole.Placement.Base = 2, 10, App.Vector(5, 5, 0)
        binder = self.doc.addObject("PartDesign::SubShapeBinder", "BodyFaces")  # the 6 faces, no solid
        body.addObject(binder)
        binder.Support = [(box, ["Face%d" % i for i in range(1, 7)])]
        self.doc.recompute()

    BOXES = {"Part": ([100, 0, 0], [110, 10, 10]), "Body": ([0, 0, 50], [10, 10, 60])}

    def assertGlobal(self, shape, container):
        low, high = self.BOXES[container]
        box = shape.BoundBox
        self.assertVectorAlmostEqual([box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax], low + high)

    def test_check_reports_the_global_bbox(self):
        for container in self.BOXES:
            with self.subTest(container=container):
                info = self.call("part.check", {"object": container + "Holed"})["shape"]
                self.assertEqual((info["bbox"]["min"], info["bbox"]["max"]), self.BOXES[container])

    def test_make_solid_lands_where_the_source_is(self):
        for container in self.BOXES:
            with self.subTest(container=container):
                _result, shape = self.made("part.make_solid", {"object": container + "Faces"})
                self.assertAlmostEqual(shape.Volume, 1000, places=6)
                self.assertGlobal(shape, container)

    def test_defeaturing_lands_where_the_source_is(self):
        for container in self.BOXES:
            with self.subTest(container=container):
                _result, shape = self.made("part.defeaturing", {"object": container + "Holed", "faces": ["Face7"]})
                self.assertEqual((round(shape.Volume, 6), len(shape.Faces)), (1000, 6))
                self.assertGlobal(shape, container)

    def test_cross_sections_take_and_give_global_positions(self):
        for container, plane, positions, axis in (("Part", "YZ", [104, 106], "X"), ("Body", "XY", [52, 55], "Z")):
            with self.subTest(container=container):
                params = {"object": container + "Holed", "plane": plane, "positions": positions}
                result, shape = self.made("part.cross_sections", params)
                self.assertEqual([s["wires"] for s in result["sections"]], [2, 2])  # 2 pieces or outline and hole
                box = shape.BoundBox
                self.assertAlmostEqual(getattr(box, axis + "Min"), positions[0], places=6)
                self.assertAlmostEqual(getattr(box, axis + "Max"), positions[1], places=6)
        params = {"object": "BodyHoled", "plane": "XY", "positions": [5]}  # a local position
        self.assertUnchanged("part.cross_sections", params, "invalid_params", "params.positions[0]", ("50..60",))


class VisibilityTest(PartShapeTestCase):
    """As the Part GUI commands: Part_Defeaturing and Part_ToleranceSet hide their source; Part_MakeSolid,
    Part_CrossSections and the Shape builder leave it shown."""

    def test_defeaturing_and_tolerance_set_hide_the_source(self):
        holed = self.fixed("Holed", self.shape("Box").cut(Part.makeCylinder(2, 10, App.Vector(5, 5, 0))))
        self.call("part.defeaturing", {"object": holed, "faces": ["Face7"]})
        self.call("part.tolerance_set", {"objects": ["Box"], "min_tolerance": 0.001})
        self.assertEqual((self.doc.getObject(holed).Visibility, self.doc.getObject("Box").Visibility), (False, False))

    def test_make_solid_cross_sections_and_build_leave_the_source_shown(self):
        faces = self.fixed("Faces", Part.Compound([f.copy() for f in self.shape("Box").Faces]))
        self.call("part.make_solid", {"object": faces})
        self.call("part.cross_sections", {"object": "Box", "plane": "XY", "positions": [5]})
        self.call("part.build", {"kind": "edge", "elements": [{"object": "Box", "sub": "Vertex1"},
                                                              {"object": "Box", "sub": "Vertex2"}]})  # fmt: skip
        self.assertEqual((self.doc.getObject(faces).Visibility, self.doc.getObject("Box").Visibility), (True, True))

    def test_a_failed_call_leaves_the_source_shown(self):
        holed = self.fixed("Holed", self.shape("Box").cut(Part.makeCylinder(2, 10, App.Vector(5, 5, 0))))
        self.assertUnchanged("part.defeaturing", {"object": holed, "faces": ["Face1"]}, "execution_error")
        self.assertTrue(self.doc.getObject(holed).Visibility)


class PartShapeCatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("part.check", "part check geometry shape info"),
            ("part.make_solid", "part make solid convert"),
            ("part.build", "part build shape builder"),
            ("part.defeaturing", "part defeaturing"),
            ("part.cross_sections", "part cross sections"),
            ("part.tolerance_set", "part tolerance set"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
