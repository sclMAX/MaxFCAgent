# SPDX-License-Identifier: LGPL-3.0-only
"""varset.create, varset.property and varset.get (wave 2, T7: S4, S3)."""

import unittest

import FreeCAD as App
from _support import DocTestCase

from freecad.maxfcagent.errors import BAD_REFERENCE, INVALID_PARAMS

# The properties every App::VarSet has in 26.3.
STATIC = {"ExpressionEngine", "Label", "Label2", "Visibility"}


class VarSetTestCase(DocTestCase):
    def make_varset(self, *properties, label=None):
        params = {"properties": list(properties)}
        if label:
            params["label"] = label
        return self.call("varset.create", params)["name"]

    def ops(self, varset, *operations):
        return self.call("varset.property", {"varset": varset, "operations": list(operations)})

    def op_error(self, varset, *operations):
        return self.call_error("varset.property", {"varset": varset, "operations": list(operations)})

    def props(self, name):
        """Dynamic properties of a VarSet as FreeCAD stores them: {name: (type id, value text, group, tooltip)}."""
        obj = self.doc.getObject(name)
        return {
            p: (obj.getTypeIdOfProperty(p), str(getattr(obj, p)), obj.getGroupOfProperty(p),
                obj.getDocumentationOfProperty(p))
            for p in obj.PropertiesList if p not in STATIC
        }  # fmt: skip

    def by_name(self, result):
        return {p["name"]: p for p in result["properties"]}

    def assertUnchanged(self, varset, before_props, before_snapshot, box=None, before_box=None):
        self.assertEqual(self.props(varset), before_props)
        self.assertEqual(self.snapshot(), before_snapshot)
        if box is not None:
            self.assertEqual(self.doc.getObject(box).ExpressionEngine, before_box)

    def box_using(self, expression, prop="Length"):
        box = self.doc.addObject("Part::Box", "Box")
        box.setExpression(prop, expression)
        self.doc.recompute()
        return box


class CreateTest(VarSetTestCase):
    def test_create_with_label(self):
        result = self.call("varset.create", {"label": "Params"})
        obj = self.doc.getObject(result["name"])
        self.assertEqual(obj.TypeId, "App::VarSet")
        self.assertEqual((result["label"], obj.Label), ("Params", "Params"))
        self.assertEqual(result["properties"], [])
        self.assertEqual(result["verification"]["recompute"], "ok")

    def test_create_with_initial_properties(self):
        result = self.call(
            "varset.create",
            {"properties": [{"name": "Width", "type": "length", "value": 50, "group": "Size", "tooltip": "Plate width"}]},
        )
        self.assertEqual(
            result["properties"],
            [{"name": "Width", "type": "length", "value": 50.0, "unit": "mm", "group": "Size", "tooltip": "Plate width"}],
        )
        self.assertEqual(self.props(result["name"]), {"Width": ("App::PropertyLength", "50.0 mm", "Size", "Plate width")})

    def test_create_failure_leaves_no_varset(self):
        before = self.snapshot()
        error = self.call_error("varset.create", {"properties": [{"name": "W", "type": "length", "value": "3 kg"}]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.properties[0].value", error.message)
        self.assertEqual(self.snapshot(), before)


class AddTest(VarSetTestCase):
    CASES = [
        # type, value, FreeCAD type id, reported value, unit
        ("length", "2 cm", "App::PropertyLength", 20.0, "mm"),
        ("distance", -5, "App::PropertyDistance", -5.0, "mm"),
        ("angle", "30 deg", "App::PropertyAngle", 30.0, "deg"),
        ("area", "2 cm^2", "App::PropertyArea", 200.0, "mm^2"),
        ("volume", "1 cm^3", "App::PropertyVolume", 1000.0, "mm^3"),
        ("mass", "2 g", "App::PropertyMass", 0.002, "kg"),
        ("float", 2.5, "App::PropertyFloat", 2.5, None),
        ("integer", 3, "App::PropertyInteger", 3, None),
        ("bool", True, "App::PropertyBool", True, None),
        ("string", "hello", "App::PropertyString", "hello", None),
        ("percent", 40, "App::PropertyPercent", 40, None),
    ]

    def test_add_each_type_with_unit_and_value(self):
        varset = self.make_varset()
        operations = [{"op": "add", "name": "P_" + t, "type": t, "value": v} for t, v, _, _, _ in self.CASES]
        listed = self.by_name(self.ops(varset, *operations))
        obj = self.doc.getObject(varset)
        for kind, _, type_id, value, unit in self.CASES:
            with self.subTest(kind=kind):
                name = "P_" + kind
                self.assertEqual(obj.getTypeIdOfProperty(name), type_id)
                stored = getattr(obj, name)
                self.assertAlmostEqual(getattr(stored, "Value", stored), value)
                self.assertEqual(listed[name]["type"], kind)
                self.assertEqual(listed[name]["value"], value)
                self.assertEqual(listed[name]["unit"], unit)

    def test_group_and_tooltip(self):
        varset = self.make_varset()
        listed = self.by_name(
            self.ops(varset, {"op": "add", "name": "Gap", "type": "length", "group": "Fit", "tooltip": "Clearance"})
        )
        obj = self.doc.getObject(varset)
        self.assertEqual((obj.getGroupOfProperty("Gap"), obj.getDocumentationOfProperty("Gap")), ("Fit", "Clearance"))
        self.assertEqual((listed["Gap"]["group"], listed["Gap"]["tooltip"]), ("Fit", "Clearance"))

    def test_enumeration(self):
        varset = self.make_varset()
        result = self.ops(
            varset, {"op": "add", "name": "Material", "type": "enumeration", "options": ["Steel", "Aluminium"],
                     "value": "Aluminium"},
        )  # fmt: skip
        obj = self.doc.getObject(varset)
        self.assertEqual(obj.getEnumerationsOfProperty("Material"), ["Steel", "Aluminium"])
        self.assertEqual(obj.Material, "Aluminium")
        entry = self.by_name(result)["Material"]
        self.assertEqual((entry["value"], entry["options"]), ("Aluminium", ["Steel", "Aluminium"]))

    def test_enumeration_needs_options_and_a_listed_value(self):
        varset = self.make_varset()
        error = self.op_error(varset, {"op": "add", "name": "M", "type": "enumeration"})
        self.assertIn("params.operations[0].options", error.message)
        error = self.op_error(varset, {"op": "add", "name": "M", "type": "enumeration", "options": ["a"], "value": "b"})
        self.assertIn("params.operations[0].value", error.message)
        error = self.op_error(varset, {"op": "add", "name": "M", "type": "length", "options": ["a"]})
        self.assertIn("params.operations[0].options", error.message)
        self.assertEqual(self.props(varset), {})

    def test_duplicate_name(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        before = self.props(varset), self.snapshot()
        error = self.op_error(varset, {"op": "add", "name": "Width", "type": "angle"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].name", error.message)
        self.assertIn("already exists", error.message)
        self.assertUnchanged(varset, *before)

    def test_bad_name(self):
        varset = self.make_varset()
        error = self.op_error(varset, {"op": "add", "name": "1bad", "type": "length"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].name", error.message)
        self.assertIn("letter", error.message)
        self.assertEqual(self.props(varset), {})

    def test_unknown_type(self):
        varset = self.make_varset()
        error = self.op_error(varset, {"op": "add", "name": "W", "type": "lenght"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].type", error.message)
        self.assertIn("length", error.message)  # closest match and the list of types
        self.assertEqual(self.props(varset), {})

    def test_field_of_another_operation(self):
        varset = self.make_varset()
        error = self.op_error(varset, {"op": "remove", "name": "W", "type": "length"})
        self.assertIn("params.operations[0].type", error.message)


class SetTest(VarSetTestCase):
    def test_set(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "On", "type": "bool"})
        result = self.ops(varset, {"op": "set", "name": "Width", "value": "7 cm"}, {"op": "set", "name": "On", "value": True})
        obj = self.doc.getObject(varset)
        self.assertEqual((obj.Width.Value, obj.On), (70.0, True))
        self.assertEqual(self.by_name(result)["Width"]["value"], 70.0)

    def test_set_rejects_wrong_unit_and_clamped_values(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "P", "type": "percent"})
        before = self.props(varset), self.snapshot()
        for operation, field in (
            ({"op": "set", "name": "Width", "value": "3 kg"}, "value"),
            ({"op": "set", "name": "Width", "value": -5}, "value"),  # 26.3 silently stores 0 mm
            ({"op": "set", "name": "P", "value": 150}, "value"),  # 26.3 silently stores 100
            ({"op": "set", "name": "Width", "value": True}, "value"),
        ):
            with self.subTest(operation=operation):
                error = self.op_error(varset, operation)
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("params.operations[0].%s" % field, error.message)
        self.assertUnchanged(varset, *before)

    def test_set_unknown_property(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        error = self.op_error(varset, {"op": "set", "name": "Widht", "value": 1})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertIn("Width", error.message)

    def test_set_property_bound_to_expression(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Half", "type": "length"})
        obj = self.doc.getObject(varset)
        obj.setExpression("Half", "Width / 2")
        self.doc.recompute()
        error = self.op_error(varset, {"op": "set", "name": "Half", "value": 99})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("expression", error.message)
        self.assertEqual(obj.Half.Value, 25.0)


class RenameRemoveTest(VarSetTestCase):
    def test_rename(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50, "group": "Size"})
        result = self.ops(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(self.props(varset), {"Thickness": ("App::PropertyLength", "50.0 mm", "Size", "")})
        self.assertEqual(list(self.by_name(result)), ["Thickness"])

    def test_rename_rewrites_referencing_expressions(self):
        # 26.3 rewrites every expression that uses the property, so a rename is accepted.
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Half", "type": "length"},
                                  label="Params")  # fmt: skip
        obj = self.doc.getObject(varset)
        obj.setExpression("Half", "Width / 2")
        box = self.box_using("<<Params>>.Width * 2")
        result = self.ops(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(box.ExpressionEngine, [("Length", "<<Params>>.Thickness * 2")])
        self.assertEqual(obj.ExpressionEngine, [("Half", "Thickness / 2")])
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual((box.Length.Value, obj.Half.Value), (100.0, 25.0))

    def test_rename_rewrites_spreadsheet_cells(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=%s.Width + 1 mm" % varset)
        self.doc.recompute()
        result = self.ops(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(sheet.getContents("A1"), "=%s.Thickness + 1 mm" % varset)
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(sheet.A1.Value, 51.0)

    def test_rename_used_by_sheet_and_expression_is_refused(self):
        # 26.3 renameProperty can fail half-way in this case and abortTransaction does not undo it.
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, label="Params")
        box = self.box_using("<<Params>>.Width * 2")
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=%s.Width + 1 mm" % varset)
        self.doc.recompute()
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].to", error.message)
        self.assertEqual(sorted(error.details["referenced_by"]), ["Box.Length", "Sheet.A1"])
        for step in ("varset.property add", "expression.set", "spreadsheet.set", "varset.property remove"):
            self.assertIn(step, error.message)
        self.assertUnchanged(varset, *before)
        self.assertEqual(sheet.getContents("A1"), "=%s.Width + 1 mm" % varset)

    def test_rename_twice_in_one_call_is_refused(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        before = self.props(varset), self.snapshot()
        error = self.op_error(
            varset, {"op": "rename", "name": "Width", "to": "W2"}, {"op": "rename", "name": "W2", "to": "W3"}
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[1].name", error.message)
        self.assertUnchanged(varset, *before)

    def test_rename_to_existing_or_bad_name(self):
        varset = self.make_varset({"name": "Width", "type": "length"}, {"name": "Height", "type": "length"})
        before = self.props(varset), self.snapshot()
        for to, words in (("Height", "already exists"), ("9x", "letter")):
            with self.subTest(to=to):
                error = self.op_error(varset, {"op": "rename", "name": "Width", "to": to})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("params.operations[0].to", error.message)
                self.assertIn(words, error.message)
        self.assertUnchanged(varset, *before)

    def test_remove(self):
        varset = self.make_varset({"name": "Width", "type": "length"}, {"name": "Height", "type": "length"})
        result = self.ops(varset, {"op": "remove", "name": "Width"})
        self.assertEqual(list(self.props(varset)), ["Height"])
        self.assertEqual(list(self.by_name(result)), ["Height"])

    def test_remove_static_property(self):
        varset = self.make_varset({"name": "Width", "type": "length"})
        before = self.props(varset), self.snapshot()
        for operation in ({"op": "remove", "name": "Label"}, {"op": "rename", "name": "Label", "to": "Name2"}):
            with self.subTest(operation=operation):
                error = self.op_error(varset, operation)
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("params.operations[0].name", error.message)
                self.assertIn("built-in", error.message)
        self.assertEqual(self.doc.getObject(varset).Label, varset)
        self.assertUnchanged(varset, *before)

    def test_remove_referenced_property_is_refused(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Half", "type": "length"},
                                  label="Params")  # fmt: skip
        obj = self.doc.getObject(varset)
        obj.setExpression("Half", "Width / 2")
        box = self.box_using("<<Params>>.Width * 2")
        box.setExpression("Placement.Base.x", "%s.Width" % varset)
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("B2", "=%s.Width" % varset)
        self.doc.recompute()
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(varset, {"op": "remove", "name": "Width"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].name", error.message)
        for where in ("Box.Length", "Box.Placement.Base.x", "Sheet.B2", "%s.Half" % varset):
            self.assertIn(where, error.message)
        self.assertEqual(sorted(error.details["referenced_by"]),
                         sorted(["Box.Length", "Box.Placement.Base.x", "Sheet.B2", "%s.Half" % varset]))  # fmt: skip
        self.assertUnchanged(varset, *before)

    def test_remove_after_rename_still_sees_references(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        box = self.box_using("%s.Width * 2" % varset)
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "W"}, {"op": "remove", "name": "W"})
        self.assertIn("params.operations[1].name", error.message)
        self.assertIn("Box.Length", error.message)
        self.assertUnchanged(varset, *before)

    def test_remove_unreferenced_with_similar_names_elsewhere(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        self.box_using("Width * 2", prop="Height")  # the Box's own Width, not the VarSet's
        self.ops(varset, {"op": "remove", "name": "Width"})
        self.assertEqual(self.props(varset), {})


class RollbackTest(VarSetTestCase):
    def test_later_failure_rolls_back_every_operation(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Other", "type": "length"})
        box = self.box_using("%s.Width * 2" % varset)
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        documents = sorted(App.listDocuments())
        error = self.op_error(
            varset,
            {"op": "add", "name": "New", "type": "angle", "value": 10},
            {"op": "set", "name": "Width", "value": 70},
            {"op": "rename", "name": "Width", "to": "Thickness"},
            {"op": "remove", "name": "Other"},
            {"op": "set", "name": "Thickness", "value": "3 kg"},
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[4].value", error.message)
        self.assertUnchanged(varset, *before)
        self.assertEqual(box.Length.Value, 100.0)
        self.assertEqual(sorted(App.listDocuments()), documents)  # the check's scratch document is closed


class GetTest(VarSetTestCase):
    def test_get_lists_properties(self):
        varset = self.make_varset(
            {"name": "Width", "type": "length", "value": 50, "group": "Size", "tooltip": "w"},
            {"name": "Mode", "type": "enumeration", "options": ["a", "b"], "value": "b"},
            {"name": "Half", "type": "length"},
        )
        self.doc.getObject(varset).setExpression("Half", "Width / 2")
        self.doc.recompute()
        undo = self.doc.UndoCount
        result = self.call("varset.get", {"varset": varset})
        self.assertEqual(self.doc.UndoCount, undo)
        self.assertEqual(
            self.by_name(result),
            {
                "Width": {"name": "Width", "type": "length", "value": 50.0, "unit": "mm", "group": "Size", "tooltip": "w"},
                "Mode": {"name": "Mode", "type": "enumeration", "value": "b", "unit": None, "group": "", "tooltip": "",
                         "options": ["a", "b"]},
                "Half": {"name": "Half", "type": "length", "value": 25.0, "unit": "mm", "group": "", "tooltip": "",
                         "expression": "Width / 2"},
            },
        )  # fmt: skip

    def test_not_a_varset(self):
        self.doc.addObject("Part::Box", "Box")
        error = self.call_error("varset.get", {"varset": "Box"})
        self.assertEqual(error.code, BAD_REFERENCE)


if __name__ == "__main__":
    unittest.main()
