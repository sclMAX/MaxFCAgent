# SPDX-License-Identifier: LGPL-3.0-only
"""assembly.* (wave 6 T1, S2, S3, S5): assembly, components, grounding, rigid group, solve and the joint reference
helper."""

import json
import os
import shutil
import tempfile

import FreeCAD as App
import JointObject

from freecad.maxfcagent import schema
from freecad.maxfcagent.registry import ToolError
from freecad.maxfcagent.tools import assembly
from freecad.maxfcagent.tools.assembly import component_reference

from _support import DocTestCase


class AssemblyTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.doc.addObject("Part::Box", "Box")
        self.doc.addObject("Part::Box", "Box2").Placement.Base = App.Vector(50, 0, 0)
        self.doc.recompute()
        self.asm = self.call("assembly.create", {})["name"]

    def names(self):
        return sorted(o.Name for o in self.doc.Objects)

    def mutate(self, tool, params):
        """Call a mutating tool; check its solve report and that one undo restores the objects."""
        before = self.names()
        result = self.call(tool, params)
        self.assertIn(result["solve"]["code"], (0, -6))
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.names(), before)
        self.doc.redo()
        return result

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        self.assertEqual((err.code, err.details.get("path"), self.snapshot()), (code, path, before), err.message)
        return err

    def link(self, obj, **extra):
        return self.call("assembly.insert_link", dict({"assembly": self.asm, "object": obj}, **extra))["name"]

    def joined_pair(self):
        """Box grounded and Box2 joined to it by a Fixed joint made directly with JointObject."""
        first, second = self.link("Box"), self.link("Box2")
        self.call("assembly.ground", {"assembly": self.asm, "component": first})
        group = next(o for o in self.doc.getObject(self.asm).Group if o.TypeId == "Assembly::JointGroup")
        joint = group.newObject("App::FeaturePython", "Fixed")
        JointObject.Joint(joint, 0)
        a, b = self.doc.getObject(first), self.doc.getObject(second)
        joint.Proxy.setJointConnectors(joint, [[a, ["Face2", "Vertex5"]], [b, ["Face1", "Vertex1"]]])
        self.doc.recompute()
        return first, second, joint.Name


class CreateAndInsertTest(AssemblyTestCase):
    def test_create_makes_an_assembly_with_its_joints_group(self):
        result = self.mutate("assembly.create", {"label": "Robot"})
        asm = self.doc.getObject(result["name"])
        self.assertEqual((asm.TypeId, asm.Type, asm.Label), ("Assembly::AssemblyObject", "Assembly", "Robot"))
        self.assertEqual([o.TypeId for o in asm.Group], ["Assembly::JointGroup"])
        self.assertEqual(result["joints_group"], asm.Group[0].Name)

    def test_insert_link_to_an_object_of_the_same_document(self):
        result = self.mutate("assembly.insert_link", {"assembly": self.asm, "object": "Box"})
        link = self.doc.getObject(result["name"])
        self.assertEqual((link.TypeId, link.LinkedObject.Name, result["label"]), ("App::Link", "Box", link.Label))
        self.assertIn(link, self.doc.getObject(self.asm).Group)
        self.assertEqual(result["solve"], {"code": 0, "meaning": "solved", "warning": assembly.UNGROUNDED_WARNING})

    def test_insert_link_to_an_object_of_another_saved_document(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        other = self.call("document.create", {"name": "Library"})["document"]
        self.addCleanup(App.closeDocument, other)
        App.getDocument(other).addObject("Part::Cylinder", "Pin")
        params = {"assembly": self.asm, "object": "Pin", "source_document": other, "document": self.doc_name}
        self.refused("assembly.insert_link", params, "invalid_params", "params.source_document")
        App.getDocument(other).saveAs(os.path.join(folder, "Library.FCStd"))
        self.doc.saveAs(os.path.join(folder, "Main.FCStd"))
        link = self.doc.getObject(self.mutate("assembly.insert_link", params)["name"])
        self.assertEqual(link.LinkedObject.Document.Name, other)

    def test_insert_link_to_an_assembly_makes_a_sub_assembly(self):
        sub = self.call("assembly.create", {"label": "Sub"})["name"]
        link = self.doc.getObject(self.mutate("assembly.insert_link", {"assembly": self.asm, "object": sub})["name"])
        self.assertEqual((link.TypeId, link.LinkedObject.Name), ("Assembly::AssemblyLink", sub))

    def test_insert_link_refusals(self):
        self.refused("assembly.insert_link", {"assembly": "Box", "object": "Box2"}, "bad_reference", "params.assembly")
        self.refused("assembly.insert_link", {"assembly": self.asm, "object": "Nope"}, "bad_reference", "params.object")
        self.doc.addObject("App::DocumentObjectGroup", "Folder")
        self.refused("assembly.insert_link", {"assembly": self.asm, "object": "Folder"}, "invalid_params",
                     "params.object")  # fmt: skip
        self.refused("assembly.insert_link", {"assembly": self.asm, "object": self.asm}, "invalid_params",
                     "params.object")  # fmt: skip

    def test_new_part_adds_an_app_part_with_a_body_and_links_it(self):
        result = self.mutate("assembly.new_part", {"assembly": self.asm, "name": "Bracket"})
        part, link = self.doc.getObject(result["part"]), self.doc.getObject(result["name"])
        self.assertEqual((part.TypeId, part.Label), ("App::Part", "Bracket"))
        self.assertEqual(self.doc.getObject(result["body"]).TypeId, "PartDesign::Body")
        self.assertEqual(link.LinkedObject, part)
        self.assertIn(link, self.doc.getObject(self.asm).Group)


class ListRemoveGroundTest(AssemblyTestCase):
    def test_list_shows_components_joints_grounded_and_connected(self):
        first, second, joint = self.joined_pair()
        loose = self.link("Box")
        before = self.snapshot()
        result = self.call("assembly.list", {"assembly": self.asm})
        self.assertEqual(self.snapshot(), before)
        parts = {c["name"]: c for c in result["components"]}
        self.assertEqual(sorted(parts), sorted([first, second, loose]))
        self.assertEqual(parts[first]["linked_object"], "Box")
        self.assertEqual([(parts[n]["grounded"], parts[n]["connected"]) for n in (first, second, loose)],
                         [(True, True), (False, True), (False, False)])  # fmt: skip
        self.assertEqual(result["grounded"], [first])
        kinds = {j["name"]: j for j in result["joints"]}
        self.assertEqual(kinds[joint]["type"], "Fixed")
        self.assertEqual(kinds[joint]["components"], [first, second])

    def test_remove_component_removes_the_joints_that_reference_it(self):
        first, second, joint = self.joined_pair()
        result = self.mutate("assembly.remove_component", {"assembly": self.asm, "component": second})
        self.assertEqual((result["removed"], result["removed_joints"]), (second, [joint]))
        self.assertIsNone(self.doc.getObject(second))
        self.assertIsNotNone(self.doc.getObject("Box2"))  # the linked source stays
        result = self.call("assembly.remove_component", {"assembly": self.asm, "component": first})
        self.assertEqual(len(result["removed_joints"]), 1)
        self.assertEqual(self.call("assembly.list", {"assembly": self.asm})["joints"], [])

    def test_remove_a_part_made_in_the_assembly_removes_its_children(self):
        part = self.doc.getObject(self.asm).newObject("App::Part", "Holder")
        part.addObject(self.doc.addObject("Part::Box", "Inner"))
        self.doc.recompute()
        self.mutate("assembly.remove_component", {"assembly": self.asm, "component": "Holder"})
        self.assertEqual([self.doc.getObject(n) for n in ("Holder", "Inner")], [None, None])
        self.assertIsNotNone(self.doc.getObject("Box"))

    def test_remove_refuses_what_is_not_a_component(self):
        _, _, joint = self.joined_pair()
        self.refused("assembly.remove_component", {"assembly": self.asm, "component": joint}, "bad_reference",
                     "params.component")  # fmt: skip

    def test_ground_and_unground(self):
        part = self.link("Box")
        result = self.mutate("assembly.ground", {"assembly": self.asm, "component": part})
        self.assertEqual(self.doc.getObject(result["name"]).ObjectToGround.Name, part)
        self.assertEqual(result["solve"], {"code": 0, "meaning": "solved"})
        self.refused("assembly.ground", {"assembly": self.asm, "component": part}, "invalid_params",
                     "params.component")  # fmt: skip
        result = self.mutate("assembly.unground", {"assembly": self.asm, "component": part})
        self.assertIsNone(self.doc.getObject(result["removed"]))
        self.refused("assembly.unground", {"assembly": self.asm, "component": part}, "invalid_params",
                     "params.component")  # fmt: skip

    def test_rigid_group(self):
        first, second = self.link("Box"), self.link("Box2")
        result = self.mutate("assembly.rigid_group", {"assembly": self.asm, "components": [first, second]})
        self.assertEqual([o.Name for o in self.doc.getObject(result["name"]).ObjectsToRigidGroup], [first, second])
        for bad in ([first], [first, first]):
            self.refused("assembly.rigid_group", {"assembly": self.asm, "components": bad}, "invalid_params",
                         "params.components")  # fmt: skip


class SolveTest(AssemblyTestCase):
    def test_solve_a_grounded_joined_pair_and_undo_it(self):
        _, second, _ = self.joined_pair()
        link = self.doc.getObject(second)
        solved = link.Placement.Base
        link.Placement.Base = App.Vector(99, 0, 0)
        result = self.call("assembly.solve", {"assembly": self.asm})
        self.assertEqual(result["solve"], {"code": 0, "meaning": "solved"})
        self.assertAlmostEqual((link.Placement.Base - solved).Length, 0)
        self.doc.undo()
        self.assertAlmostEqual(link.Placement.Base.x, 99)

    def test_solve_with_nothing_grounded_still_solves_and_warns(self):
        # 26.3's solver always fixes the assembly origin, so it solves and returns 0; the report warns instead.
        self.link("Box")
        result = self.call("assembly.solve", {"assembly": self.asm})
        self.assertEqual(result["solve"], {"code": 0, "meaning": "solved", "warning": assembly.UNGROUNDED_WARNING})

    def test_examples_match_their_schemas(self):
        for tool in ("assembly.create", "assembly.insert_link", "assembly.new_part", "assembly.list",
                     "assembly.remove_component", "assembly.ground", "assembly.unground", "assembly.rigid_group",
                     "assembly.solve"):  # fmt: skip
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 20) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])


class ReferenceTest(AssemblyTestCase):
    def ref(self, component, element, vertex=None):
        return component_reference(self.doc.getObject(self.asm), component, element, vertex)

    def test_a_plain_component(self):
        link = self.link("Box")
        obj, subs = self.ref("Box", "Face1")  # by label
        self.assertEqual((obj.Name, subs), (link, ["Face1", "Face1"]))
        self.assertEqual(self.ref(link, "Face1", "Vertex2")[1], ["Face1", "Vertex2"])

    def test_a_body_inside_an_app_part(self):
        result = self.call("assembly.new_part", {"assembly": self.asm, "name": "Bracket"})
        body = self.doc.getObject(result["body"])
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = next(o for o in body.Group if o.TypeId == "Sketcher::SketchObject")
        pad.Length = 5
        self.doc.recompute()
        obj, subs = self.ref("%s.%s" % (result["name"], body.Name), "Face1", "Vertex1")
        self.assertEqual((obj.Name, subs), (result["name"], ["Body.Face1", "Body.Vertex1"]))

    def test_a_part_of_a_sub_assembly(self):
        sub = self.call("assembly.create", {"label": "Sub"})["name"]
        self.doc.getObject(sub).addObject(self.doc.addObject("Part::Box", "Inner"))
        self.doc.recompute()
        link = self.link(sub)
        obj, subs = self.ref("%s.Inner" % link, "Edge3")
        inner = self.doc.getObject(link).Group[-1].Name
        self.assertEqual((obj.Name, subs), (link, ["%s.Edge3" % inner] * 2))

    def test_bad_references_are_refused(self):
        link = self.link("Box")
        for args, path in (((link + ".Nope", "Face1"), "params.component"), ((link, "Face9"), "params.element"),
                           ((link, "Face1", "Edge1"), "params.vertex")):  # fmt: skip
            with self.subTest(args=args), self.assertRaises(ToolError) as cm:
                self.ref(*args)
            self.assertEqual((cm.exception.code, cm.exception.details["path"]), ("bad_reference", path))
