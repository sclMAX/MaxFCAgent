# SPDX-License-Identifier: LGPL-3.0-only
"""measure.* (wave 5 T1, S2): read-only distance, angle, length, area, radius, position, volume and mass."""

import json
import math

import FreeCAD as App
import Materials
import Part

from freecad.maxfcagent import schema

from _support import PLATE_VOLUME, DocTestCase

PLA = "93861244-fbbe-41a9-a7e0-aeed53abd782"  # PLA-Generic, density 1240 kg/m^3
STEEL_MACHINING = "3eeccaf6-847b-46b0-aff8-5ffe08b7fdb7"  # Steel-Generic (Machining): no density


class MeasureTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")  # 10 mm cube at the origin
        cyl = self.doc.addObject("Part::Cylinder", "Cyl")  # radius 2, height 10, axis z
        cyl.Placement.Base = App.Vector(30, 0, 0)
        self.doc.recompute()

    def read(self, tool, params):
        """Call a measure tool and check it left the document as it was."""
        before = self.snapshot()
        result = self.call(tool, params)
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("verification", result)
        return result

    def assertRefused(self, tool, params, code, path, words=()):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, self.snapshot()), (code, before), err.message)
        self.assertEqual(err.details.get("path"), path, err.message)
        for word in words:
            self.assertIn(word, err.message)

    def inner_part(self):
        """A box inside an App::Part moved to x = 100."""
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(100, 0, 0)
        part.addObject(self.doc.addObject("Part::Box", "Inner"))
        self.doc.recompute()
        return "Inner"

    def assign(self, name, uuid):
        self.doc.getObject(name).ShapeMaterial = Materials.MaterialManager().getMaterial(uuid)


class DistanceTest(MeasureTestCase):
    def test_distance_between_objects_with_the_closest_points(self):
        result = self.read("measure.distance", {"from": {"object": "Box"}, "to": {"object": "Cyl"}})
        self.assertAlmostEqual(result["distance"], 18)
        self.assertAlmostEqual(result["point1"][0], 10)
        self.assertAlmostEqual(result["point2"][0], 28)
        self.assertVectorAlmostEqual(result["delta"], [a - b for a, b in zip(result["point2"], result["point1"])])

    def test_distance_between_subelements(self):
        result = self.read("measure.distance", {"from": {"object": "Box", "sub": "Vertex1"},
                                                "to": {"object": "Box", "sub": "Face2"}})  # fmt: skip
        self.assertAlmostEqual(result["distance"], 10)
        self.assertVectorAlmostEqual(result["delta"], [10, 0, 0])

    def test_objects_inside_a_moved_app_part_are_in_global_coordinates(self):
        inner = self.inner_part()
        result = self.read("measure.distance", {"from": {"object": "Box"}, "to": {"object": inner, "sub": "Face1"}})
        self.assertAlmostEqual(result["distance"], 90)
        self.assertAlmostEqual(result["point2"][0], 100)

    def test_bad_references_are_refused(self):
        group = self.doc.addObject("App::DocumentObjectGroup", "Group").Name
        self.assertRefused("measure.distance", {"from": {"object": group}, "to": {"object": "Box"}},
                           "bad_reference", "params.from.object")  # fmt: skip
        self.assertRefused("measure.distance", {"from": {"object": "Box"}, "to": {"object": "Box", "sub": "Face9"}},
                           "bad_reference", "params.to.sub")  # fmt: skip


class AngleTest(MeasureTestCase):
    def test_angle_between_faces_edges_and_directions(self):
        for first, second, angle in (
            ({"object": "Box", "sub": "Face1"}, {"object": "Box", "sub": "Face3"}, 90),
            ({"object": "Box", "sub": "Face1"}, {"object": "Box", "sub": "Face2"}, 180),
            ({"direction": [1, 0, 0]}, {"direction": [1, 1, 0]}, 45),
            ({"object": "Cyl", "sub": "Edge1"}, {"direction": [1, 0, 0]}, 90),  # the cylinder's seam line
        ):
            with self.subTest(first=first, second=second):
                result = self.read("measure.angle", {"first": first, "second": second})
                self.assertAlmostEqual(result["angle"], angle)
                self.assertEqual(len(result["direction1"]), 3)

    def test_directions_follow_a_moved_container(self):
        part = self.doc.addObject("App::Part", "Turned")
        part.Placement.Rotation = App.Rotation(App.Vector(0, 0, 1), 30)
        part.addObject(self.doc.addObject("Part::Box", "Turn"))
        self.doc.recompute()
        result = self.read("measure.angle", {"first": {"object": "Turn", "sub": "Face2"},
                                             "second": {"direction": [1, 0, 0]}})  # fmt: skip
        self.assertAlmostEqual(result["angle"], 30)

    def test_wrong_kinds_and_zero_directions_are_refused(self):
        for item, code, path, word in (
            ({"object": "Cyl", "sub": "Edge2"}, "invalid_params", "params.first.sub", "straight"),
            ({"object": "Cyl", "sub": "Face1"}, "invalid_params", "params.first.sub", "planar"),
            ({"object": "Box", "sub": "Vertex1"}, "bad_reference", "params.first.sub", "Edge"),
            ({"direction": [0, 0, 0]}, "invalid_params", "params.first.direction", "[0, 0, 0]"),
            ({"object": "Box"}, "invalid_params", "params.first", "sub"),
            ({"object": "Box", "sub": "Face1", "direction": [1, 0, 0]}, "invalid_params", "params.first", "either"),
        ):
            with self.subTest(item=item):
                self.assertRefused("measure.angle", {"first": item, "second": {"direction": [0, 0, 1]}}, code, path,
                                   (word,))  # fmt: skip


class LengthAreaTest(MeasureTestCase):
    def test_length_of_edges_and_of_a_whole_object(self):
        result = self.read("measure.length", {"elements": [{"object": "Box", "sub": "Edge1"},
                                                           {"object": "Cyl", "sub": "Edge2"}]})  # fmt: skip
        self.assertAlmostEqual(result["length"], 10 + 4 * math.pi, places=5)
        self.assertEqual([round(e["length"], 5) for e in result["elements"]], [10, round(4 * math.pi, 5)])
        self.assertAlmostEqual(self.read("measure.length", {"elements": [{"object": "Box"}]})["length"], 120)

    def test_area_of_faces_and_of_a_whole_object(self):
        result = self.read("measure.area", {"elements": [{"object": "Box", "sub": "Face1"},
                                                         {"object": "Box", "sub": "Face2"}]})  # fmt: skip
        self.assertAlmostEqual(result["area"], 200)
        self.assertAlmostEqual(self.read("measure.area", {"elements": [{"object": "Box"}]})["area"], 600)

    def test_wrong_kinds_and_empty_lists_are_refused(self):
        wire = self.doc.addObject("Part::Feature", "Wire")
        wire.Shape = Part.makePolygon([App.Vector(0, 0, 0), App.Vector(3, 4, 0)])
        self.assertAlmostEqual(self.read("measure.length", {"elements": [{"object": "Wire"}]})["length"], 5)
        self.assertRefused("measure.area", {"elements": [{"object": "Wire"}]}, "invalid_params",
                           "params.elements[0].object", ("no faces",))  # fmt: skip
        self.assertRefused("measure.length", {"elements": [{"object": "Box", "sub": "Face1"}]}, "bad_reference",
                           "params.elements[0].sub", ("Edge",))  # fmt: skip
        self.assertRefused("measure.area", {"elements": [{"object": "Box", "sub": "Edge1"}]}, "bad_reference",
                           "params.elements[0].sub", ("Face",))  # fmt: skip
        for tool in ("measure.length", "measure.area"):
            self.assertRefused(tool, {"elements": []}, "invalid_params", "params.elements")


class RadiusPositionTest(MeasureTestCase):
    def test_radius_of_a_circular_edge_and_a_cylindrical_face(self):
        for sub in ("Edge2", "Face1"):
            with self.subTest(sub=sub):
                result = self.read("measure.radius", {"element": {"object": "Cyl", "sub": sub}})
                self.assertAlmostEqual(result["radius"], 2)
                self.assertAlmostEqual(result["diameter"], 4)
                self.assertAlmostEqual(result["center"][0], 30)
                self.assertVectorAlmostEqual([abs(a) for a in result["axis"]], [0, 0, 1])

    def test_radius_of_a_straight_element_or_a_vertex_is_refused(self):
        self.assertRefused("measure.radius", {"element": {"object": "Box", "sub": "Edge1"}}, "invalid_params",
                           "params.element.sub", ("circle",))  # fmt: skip
        self.assertRefused("measure.radius", {"element": {"object": "Box", "sub": "Face1"}}, "invalid_params",
                           "params.element.sub", ("cylinder",))  # fmt: skip
        self.assertRefused("measure.radius", {"element": {"object": "Box", "sub": "Vertex1"}}, "bad_reference",
                           "params.element.sub")  # fmt: skip

    def test_position_of_a_vertex_in_global_coordinates(self):
        inner = self.inner_part()
        point = self.shape(inner).Vertexes[0].Point
        result = self.read("measure.position", {"element": {"object": inner, "sub": "Vertex1"}})
        self.assertVectorAlmostEqual(result["position"], [point.x + 100, point.y, point.z])
        self.assertRefused("measure.position", {"element": {"object": "Box", "sub": "Edge1"}}, "bad_reference",
                           "params.element.sub", ("Vertex",))  # fmt: skip


class VolumeTest(MeasureTestCase):
    def test_volume_and_centre_of_one_or_more_objects(self):
        result = self.read("measure.volume", {"objects": ["Box"]})
        self.assertAlmostEqual(result["volume"], 1000)
        self.assertVectorAlmostEqual(result["center"], [5, 5, 5])
        both = self.read("measure.volume", {"objects": ["Box", "Cyl"]})
        cyl = 40 * math.pi
        self.assertAlmostEqual(both["volume"], 1000 + cyl, places=5)
        self.assertAlmostEqual(both["center"][0], (5000 + 30 * cyl) / (1000 + cyl), places=5)
        self.assertEqual([o["object"] for o in both["objects"]], ["Box", "Cyl"])

    def test_inside_a_moved_body_or_part_the_centre_is_global(self):
        inner = self.inner_part()
        self.assertVectorAlmostEqual(self.read("measure.volume", {"objects": [inner]})["center"], [105, 5, 5])
        body, _sketch, pad = self.make_plate()
        self.doc.getObject(body).Placement.Base = App.Vector(0, 0, 50)
        self.doc.recompute()
        for name in (body, pad):
            result = self.read("measure.volume", {"objects": [name]})
            self.assertAlmostEqual(result["volume"], PLATE_VOLUME, places=3)
            self.assertVectorAlmostEqual(result["center"], [50, 30, 54], places=5)

    def test_no_solid_or_no_objects_is_refused(self):
        face = self.doc.addObject("Part::Feature", "Face")
        face.Shape = self.shape("Box").Faces[0].copy()
        self.assertRefused("measure.volume", {"objects": ["Box", "Face"]}, "invalid_params", "params.objects[1]",
                           ("no solid",))  # fmt: skip
        self.assertRefused("measure.volume", {"objects": []}, "invalid_params", "params.objects")
        group = self.doc.addObject("App::DocumentObjectGroup", "Group").Name
        self.assertRefused("measure.volume", {"objects": [group]}, "bad_reference", "params.objects[0]")


class MassTest(MeasureTestCase):
    def test_mass_from_the_object_material(self):
        self.assign("Box", PLA)
        result = self.read("measure.mass", {"objects": ["Box"]})
        self.assertAlmostEqual(result["mass"], 1.24)  # 1000 mm^3 at 1240 kg/m^3, in g
        self.assertEqual(result["objects"][0]["density"], 1240)
        self.assertEqual(result["objects"][0]["material"], "PLA-Generic")
        self.assertVectorAlmostEqual(result["center_of_mass"], [5, 5, 5])
        moment = 1.24 * 200 / 12  # g mm^2 about the centre of mass
        matrix = result["inertia"]["matrix"]
        for row in range(3):
            self.assertVectorAlmostEqual(matrix[row], [moment if row == col else 0 for col in range(3)], places=4)
        self.assertVectorAlmostEqual(result["inertia"]["principal_moments"], [moment] * 3, places=4)
        self.assertEqual(len(result["inertia"]["principal_axes"]), 3)

    def test_explicit_density_overrides_the_material_and_gives_principal_axes(self):
        result = self.read("measure.mass", {"objects": ["Cyl"], "density": 1000})
        mass = 40 * math.pi * 1e-3  # g
        self.assertAlmostEqual(result["mass"], mass, places=6)
        self.assertEqual(result["objects"][0]["material"], None)
        about_axis, across = mass * 4 / 2, mass * (3 * 4 + 100) / 12
        self.assertVectorAlmostEqual(result["inertia"]["principal_moments"], [about_axis, across, across], places=4)
        self.assertVectorAlmostEqual([abs(a) for a in result["inertia"]["principal_axes"][0]], [0, 0, 1])
        self.assertVectorAlmostEqual(result["center_of_mass"], [30, 0, 5])

    def test_several_objects_combine_about_the_common_centre(self):
        far = self.doc.addObject("Part::Box", "Far")
        far.Placement.Base = App.Vector(20, 20, 0)
        self.doc.recompute()
        result = self.read("measure.mass", {"objects": ["Box", "Far"], "density": 1000})
        self.assertAlmostEqual(result["mass"], 2)
        self.assertVectorAlmostEqual(result["center_of_mass"], [15, 15, 5])
        # Each 1 g cube: 1 * 200 / 12 about its centre, plus m * (|d|^2 I - d d^T) for d = +-(10, 10, 0); the
        # products of inertia carry the tensor's minus sign, as 26.3's MatrixOfInertia does.
        own = 200 / 12
        expected = [[2 * own + 200, -200, 0], [-200, 2 * own + 200, 0], [0, 0, 2 * own + 400]]
        for row in range(3):
            self.assertVectorAlmostEqual(result["inertia"]["matrix"][row], expected[row], places=4)
        self.assertVectorAlmostEqual(result["inertia"]["principal_moments"], [2 * own, 2 * own + 400, 2 * own + 400],
                                     places=4)  # fmt: skip

    def test_a_body_inside_a_moved_container_gives_its_global_centre(self):
        body, _sketch, _pad = self.make_plate()
        self.doc.getObject(body).Placement.Base = App.Vector(0, 0, 50)
        self.doc.recompute()
        result = self.read("measure.mass", {"objects": [body], "density": 1000})
        self.assertAlmostEqual(result["mass"], PLATE_VOLUME * 1e-3, places=4)
        self.assertVectorAlmostEqual(result["center_of_mass"], [50, 30, 54], places=5)

    def test_missing_density_says_how_to_set_one(self):
        before = self.snapshot()
        for name, words in (("Box", ("Default", "material.assign", "density")),
                            ("Cyl", ("Steel-Generic", "material.assign", "density"))):  # fmt: skip
            with self.subTest(name=name):
                if name == "Cyl":
                    self.assign("Cyl", STEEL_MACHINING)
                    before = self.snapshot()
                err = self.call_error("measure.mass", {"objects": [name]})
                self.assertEqual((err.code, self.snapshot()), ("invalid_params", before), err.message)
                self.assertEqual(err.details["path"], "params.objects[0]")
                for word in words:
                    self.assertIn(word, err.message)
        self.assertRefused("measure.mass", {"objects": ["Box"], "density": 0}, "invalid_params", "params.density")


class MeasureCatalogTest(DocTestCase):
    def test_each_tool_is_found_with_doc_schema_and_example(self):
        for tool, query in (
            ("measure.distance", "measure distance closest points"),
            ("measure.angle", "measure angle"),
            ("measure.length", "measure length edges"),
            ("measure.area", "measure area faces"),
            ("measure.radius", "measure radius diameter"),
            ("measure.position", "measure position vertex"),
            ("measure.volume", "measure volume"),
            ("measure.mass", "measure mass inertia centre of mass density"),
        ):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
