# SPDX-License-Identifier: LGPL-3.0-only
"""part.datum and part.attachment: Part datums and the attachment of any attachable object (wave 3, T9, S2-S3)."""

import json

import FreeCAD as App

from freecad.maxfcagent import schema

from _support import DocTestCase


class AttachTestCase(DocTestCase):
    def box(self, name="Box", size=10):
        result = self.call("part.primitive", {"shape": "box", "length": size, "width": size, "height": size})
        self.doc.getObject(result["name"]).Label = name
        return result["name"]

    def assertUnchangedError(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, err.details.get("path")), (code, path), err)
        self.assertEqual(self.snapshot(), before)
        return err

    def position(self, name, use_global=False):
        obj = self.doc.getObject(name)
        return list(obj.getGlobalPlacement().Base if use_global else obj.Placement.Base)


class DatumTest(AttachTestCase):
    def test_each_kind_is_attached_at_the_root_and_follows(self):
        base = self.box("Base")
        cases = [
            ("plane", [{"object": base, "sub": self.find_face(base, [0, 0, 1])}], "Part::DatumPlane", "flat_face"),
            ("line", [{"object": base, "sub": "Edge1"}], "Part::DatumLine", "two_point"),
            ("point", [{"object": base, "sub": "Vertex8"}], "Part::DatumPoint", "center_of_mass"),
            ("coordinate_system", [{"object": base, "sub": "Vertex8"}], "Part::LocalCoordinateSystem", "translate"),
        ]
        for kind, references, type_id, mode in cases:
            with self.subTest(kind=kind):
                undo = self.doc.UndoCount
                result = self.call("part.datum", {"kind": kind, "references": references})
                obj = self.doc.getObject(result["name"])
                self.assertEqual((obj.TypeId, result["type"], result["mode"]), (type_id, type_id, mode))
                self.assertIsNone(obj.getParentGeoFeatureGroup())
                self.assertEqual(self.doc.UndoCount, undo + 1)
        plane = self.doc.getObject("DatumPlane")
        self.assertAlmostEqual(plane.Placement.Base.z, 10, places=6)
        self.doc.getObject(base).Height = 25
        self.doc.recompute()
        self.assertAlmostEqual(plane.Placement.Base.z, 25, places=6)

    def test_unattached_datum_takes_position_and_rotation(self):
        result = self.call("part.datum", {"kind": "plane", "position": [0, 0, 10],
                                          "rotation": {"axis": [1, 0, 0], "angle": 90}})  # fmt: skip
        self.assertIsNone(result["mode"])
        self.assertVectorAlmostEqual(self.position(result["name"]), [0, 0, 10])
        self.assertAlmostEqual(result["placement"]["angle"], 90, places=6)

    def test_default_container_is_the_references_app_part(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(100, 0, 0)
        base = self.box("Base")
        part.addObject(self.doc.getObject(base))
        self.doc.recompute()
        result = self.call("part.datum", {"kind": "plane", "references": [{"object": base, "sub": "Face6"}]})
        self.assertEqual(result["container"], "Part")
        self.assertVectorAlmostEqual(self.position(result["name"], True), [100, 0, 10])
        # A datum outside that part would ignore the part's placement (26.3), so it is refused.
        self.assertUnchangedError("part.datum", {"kind": "point", "container": "Part", "references": [
            {"object": self.box("Root"), "sub": "Vertex1"}]}, "invalid_params", "params.references[0].object")  # fmt: skip

    def test_body_reference_follows_the_body_and_body_container_is_refused(self):
        body, _sketch, pad = self.make_plate()
        self.doc.getObject(body).Placement.Base = App.Vector(0, 50, 0)
        self.doc.recompute()
        top = self.find_face(pad, [0, 0, 1])
        result = self.call("part.datum", {"kind": "point", "references": [{"object": body, "sub": "Vertex1"}]})
        self.assertVectorAlmostEqual(self.position(result["name"]), list(self.shape(body).Vertexes[0].Point))
        self.assertGreaterEqual(self.position(result["name"])[1], 50)
        err = self.assertUnchangedError("part.datum", {"kind": "plane", "references": [{"object": pad, "sub": top}]},
                                        "invalid_params", "params.references[0].object")  # fmt: skip
        self.assertIn(body, err.message)
        err = self.assertUnchangedError("part.datum", {"kind": "plane", "container": body}, "invalid_params",
                                        "params.container")  # fmt: skip
        self.assertIn("partdesign.datum", err.message)

    def test_bad_mode_and_mode_without_references(self):
        base = self.box("Base")
        err = self.assertUnchangedError("part.datum", {"kind": "point", "mode": "on_edge", "references": [
            {"object": base, "sub": "Face6"}]}, "invalid_params", "params.mode")  # fmt: skip
        self.assertEqual(err.details["options"], ["center_of_mass"])
        self.assertUnchangedError("part.datum", {"kind": "plane", "mode": "flat_face"}, "invalid_params", "params.mode")


class AttachmentTest(AttachTestCase):
    def setUp(self):
        super().setUp()
        self.base, self.moved = self.box("Base"), self.box("Moved", 2)
        self.top = self.find_face(self.base, [0, 0, 1])

    def attach(self, **params):
        return self.call("part.attachment", dict(params, object=self.moved))

    def test_attach_change_offset_mode_and_detach(self):
        result = self.attach(references=[{"object": self.base, "sub": self.top}], position=[1, 2, 0])
        self.assertEqual(result["mode"], "flat_face")
        self.assertEqual(result["references"], [{"object": self.base, "sub": self.top}])
        self.assertVectorAlmostEqual(self.position(self.moved), [1, 2, 10])
        result = self.attach(rotation={"axis": [0, 0, 1], "angle": 90})
        self.assertEqual(result["mode"], "flat_face")  # references, mode and position are kept
        self.assertVectorAlmostEqual(self.position(self.moved), [1, 2, 10])
        self.assertAlmostEqual(result["offset"]["angle"], 90, places=6)
        self.attach(references=[{"object": self.base}], mode="object_xy")
        self.assertVectorAlmostEqual(self.position(self.moved), [1, 2, 0])
        self.assertEqual(self.attach(mode="object_xz")["mode"], "object_xz")
        self.assertVectorAlmostEqual(self.position(self.moved), [1, 0, 2])
        result = self.attach(detach=True)
        self.assertEqual((result["mode"], result["references"]), (None, []))
        self.assertEqual(self.doc.getObject(self.moved).MapMode, "Deactivated")
        self.assertVectorAlmostEqual(self.position(self.moved), [1, 0, 2])

    def test_calls_that_26_3_would_ignore_are_errors(self):
        moved = self.moved
        top = [{"object": self.base, "sub": self.top}]
        self.doc.addObject("Part::Feature", "Plain").Shape = self.shape(self.base)
        self.doc.recompute()
        cases = [
            ({"object": "Plain", "references": top}, "params.object"),
            ({"object": moved}, "params"),
            ({"object": moved, "position": [0, 0, 5]}, "params.references"),
            ({"object": moved, "mode": "flat_face"}, "params.references"),
            ({"object": moved, "detach": True}, "params.detach"),
            ({"object": moved, "references": [{"object": moved, "sub": "Face1"}]}, "params.references[0].object"),
            ({"object": moved, "references": [{"object": self.base, "sub": "Vertex1"}], "mode": "flat_face"},
             "params.mode"),
        ]  # fmt: skip
        for params, path in cases:
            with self.subTest(params=params):
                self.assertUnchangedError("part.attachment", params, "invalid_params", path)
        self.attach(references=top)
        for params, path in [({"references": top}, "params"), ({"detach": True, "position": [0, 0, 1]}, "params.position")]:
            with self.subTest(params=params):
                self.assertUnchangedError("part.attachment", dict(params, object=moved), "invalid_params", path)

    def test_reference_that_depends_on_the_object_is_a_cycle(self):
        datum = self.call("part.datum", {"kind": "plane", "references": [{"object": self.moved, "sub": "Face6"}]})
        params = {"object": self.moved, "references": [{"object": datum["name"]}]}
        self.assertUnchangedError("part.attachment", params, "invalid_params", "params.references[0].object")


class CatalogTest(AttachTestCase):
    def test_found_with_doc_schema_and_example(self):
        self.box("Base")
        self.box("Moved", 2)
        for tool, query in (("part.datum", "part datum coordinate system"), ("part.attachment", "attachment")):
            with self.subTest(tool=tool):
                found = self.reg.find(query, 1)[0]
                self.assertEqual(found["id"], tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
                self.call(tool, example)
        self.assertEqual(self.reg.find("datum plane line point", 1)[0]["id"], "partdesign.datum")
