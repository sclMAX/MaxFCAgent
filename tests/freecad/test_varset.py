# SPDX-License-Identifier: LGPL-3.0-only
"""varset.create, varset.property and varset.get (wave 2, T7: S4, S3)."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import FreeCAD as App
from _support import DocTestCase

from freecad.maxfcagent.errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS
from freecad.maxfcagent.tools import varset as varset_tool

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

    def save(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-varset-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.doc.saveAs(os.path.join(folder, "Main.FCStd"))

    def tool_sheet(self, cells):
        """A sheet made and filled by the tools, so its cells sit in undo steps as they do for the agent."""
        sheet = self.call("spreadsheet.create", {})["name"]
        self.call("spreadsheet.set", {"sheet": sheet, "cells": cells})
        return self.doc.getObject(sheet)

    def assertEvaluates(self, obj, expression):
        obj.evalExpression(expression)  # raises when it points at nothing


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
        ("force", "2 N", "App::PropertyForce", 2000.0, "mm*kg/s^2"),
        ("pressure", "3 MPa", "App::PropertyPressure", 3000.0, "kg/(mm*s^2)"),
        ("time", "2 min", "App::PropertyTime", 120.0, "s"),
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

    def test_enumeration_error_names_the_real_varset(self):
        varset = self.make_varset(label="Params")
        error = self.op_error(
            varset, {"op": "add", "name": "M", "type": "enumeration", "options": ["a", "b"], "value": "c"}
        )
        self.assertIn("params.operations[0].value", error.message)
        self.assertIn("Params", error.message)
        self.assertNotIn("MaxFCAgentVarSetCheck", error.message)

    def test_duplicate_enumeration_options_are_refused(self):
        varset = self.make_varset()
        before = self.props(varset), self.snapshot()
        error = self.op_error(varset, {"op": "add", "name": "M", "type": "enumeration", "options": ["a", "b", "a"]})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].options", error.message)
        self.assertIn("'a'", error.message)
        self.assertUnchanged(varset, *before)

    def test_accented_and_underscore_names(self):
        # 26.3 accepts them and expressions can use them, so they are valid names.
        varset = self.make_varset(label="Params")
        self.ops(varset, {"op": "add", "name": "Ñu", "type": "length", "value": 7},
                 {"op": "add", "name": "_x", "type": "length", "value": 3})  # fmt: skip
        box = self.box_using("<<Params>>.Ñu + <<Params>>._x")
        self.assertEqual(box.Length.Value, 10.0)
        self.assertIn("accented", varset_tool._NAME_RULE)

    def test_remove_of_an_accented_name_in_use_is_refused(self):
        varset = self.make_varset({"name": "Ñu", "type": "length", "value": 7}, label="Params")
        box = self.box_using("<<Params>>.Ñu * 2")
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(varset, {"op": "remove", "name": "Ñu"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(error.details["referenced_by"], ["Box.Length"])
        self.assertUnchanged(varset, *before)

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

    def test_force_pressure_time_are_signed_and_check_the_unit(self):
        # 26.3 clamps none of them, so a negative value is stored as given; a wrong unit is refused.
        varset = self.make_varset(*({"name": k.title(), "type": k} for k in ("force", "pressure", "time")))
        result = self.ops(varset, *({"op": "set", "name": k, "value": -5} for k in ("Force", "Pressure", "Time")))
        self.assertEqual([p["value"] for p in result["properties"]], [-5.0, -5.0, -5.0])
        before = self.props(varset), self.snapshot()
        for name in ("Force", "Pressure", "Time"):
            with self.subTest(name=name):
                error = self.op_error(varset, {"op": "set", "name": name, "value": "3 kg"})
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("params.operations[0].value", error.message)
        self.assertUnchanged(varset, *before)

    def test_empty_operations_are_refused(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        before = self.props(varset), self.snapshot()
        error = self.op_error(varset)
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations", error.message)
        self.assertIn("at least one", error.message)
        self.assertUnchanged(varset, *before)

    def test_set_unknown_property(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        error = self.op_error(varset, {"op": "set", "name": "Widht", "value": 1})
        self.assertEqual(error.code, BAD_REFERENCE)
        self.assertIn("Width", error.message)

    def test_errors_name_the_real_varset(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, label="Params")
        error = self.op_error(varset, {"op": "set", "name": "Widht", "value": 1})
        self.assertIn("Params has no property 'Widht'", error.message)
        self.assertNotIn("VarSet has no property", error.message)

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
        self.save()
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

    def test_rename_used_by_sheet_and_expression_is_refused(self):
        # 26.3 renameProperty can fail half-way in this case and abortTransaction does not undo it.
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, label="Params")
        box = self.box_using("<<Params>>.Width * 2")
        sheet = self.tool_sheet({"A1": "=%s.Width + 1 mm" % varset})
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].to", error.message)
        self.assertEqual(sorted(error.details["referenced_by"]), ["Box.Length", "%s.A1" % sheet.Name])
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

    def test_remove_property_bound_by_own_expression(self):
        # 26.3 drops the ExpressionEngine entry of a removed property; nothing dangles.
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Half", "type": "length"})
        obj = self.doc.getObject(varset)
        obj.setExpression("Half", "Width / 2")
        self.doc.recompute()
        result = self.ops(varset, {"op": "remove", "name": "Half"})
        self.assertEqual(obj.ExpressionEngine, [])
        self.assertEqual(list(self.props(varset)), ["Width"])
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertEqual(obj.State, ["Up-to-date"])
        self.assertTrue(obj.isValid())

    def test_result_lists_the_scanned_documents(self):
        # Only open documents can be scanned for references; the result says which ones were.
        varset = self.make_varset({"name": "Width", "type": "length"})
        result = self.ops(varset, {"op": "remove", "name": "Width"})
        self.assertEqual(result["scanned_documents"], sorted(App.listDocuments()))
        self.assertIn(self.doc_name, result["scanned_documents"])
        self.assertIn("open documents", varset_tool.PROPERTY_DOC)
        self.assertIn("closed", varset_tool.PROPERTY_DOC)

    def test_remove_unreferenced_with_similar_names_elsewhere(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        self.box_using("Width * 2", prop="Height")  # the Box's own Width, not the VarSet's
        self.ops(varset, {"op": "remove", "name": "Width"})
        self.assertEqual(self.props(varset), {})


class SavedDocumentRenameTest(VarSetTestCase):
    """26.3 renameProperty raises TypeError half-way while an undo step of an open document holds spreadsheet cells
    (always, for cells the tools wrote): a failed call must change nothing and leave no reference dangling."""

    def setUp(self):
        super().setUp()
        self.save()
        self.varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, label="Params")

    def test_rename_used_by_a_tool_written_cell_in_a_saved_document(self):
        sheet = self.tool_sheet({"A1": "=Params.Width"})
        before = self.props(self.varset), self.snapshot()
        error = self.op_error(self.varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].to", error.message)
        self.assertEqual(error.details["referenced_by"], ["%s.A1" % sheet.Name])
        for step in ("varset.property add", "spreadsheet.set", "varset.property remove"):
            self.assertIn(step, error.message)
        self.assertUnchanged(self.varset, *before)  # a failed call changes nothing
        self.assertEqual(sheet.getContents("A1"), "=<<Params>>.Width")
        self.assertEvaluates(sheet, sheet.getContents("A1")[1:])  # never left dangling

    def test_rename_used_by_expressions_while_an_undo_step_holds_sheet_cells(self):
        # The sheet does not use the VarSet; 26.3 still fails, and leaves Box.Length on the old name.
        self.tool_sheet({"A1": "=1 + 1"})
        box = self.box_using("<<Params>>.Width * 2")
        before = self.props(self.varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(self.varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[0].to", error.message)
        self.assertIn("undo", error.message)
        self.assertEqual(error.details["referenced_by"], ["Box.Length"])
        for step in ("varset.property add", "expression.set", "varset.property remove"):
            self.assertIn(step, error.message)
        self.assertUnchanged(self.varset, *before)
        self.assertEvaluates(box, box.ExpressionEngine[0][1])
        self.doc.recompute()
        self.assertEqual(box.Length.Value, 100.0)

    def test_rename_of_an_unused_property_while_an_undo_step_holds_sheet_cells(self):
        # Nothing uses Width, so the rename completes despite the TypeError; only the real rename reports it.
        self.tool_sheet({"A1": "=1 + 1"})
        with mock.patch.object(App.Console, "PrintWarning") as console:
            result = self.ops(self.varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertEqual(list(self.props(self.varset)), ["W2"])
        self.assertEqual(len(result["warnings"]), 1)
        console.assert_called_once()  # no output from the check on the copy

    def test_rename_while_a_redo_step_holds_sheet_cells_changes_nothing(self):
        self.tool_sheet({"A1": "=1 + 1"})
        self.doc.undo()  # the spreadsheet.set step moves to the redo stack
        self.assertEqual(self.doc.RedoCount, 1)
        box = self.box_using("<<Params>>.Width * 2")
        before = self.props(self.varset), self.snapshot(), "Box", box.ExpressionEngine
        error = self.op_error(self.varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(error.details["referenced_by"], ["Box.Length"])
        self.assertUnchanged(self.varset, *before)
        self.assertEvaluates(box, box.ExpressionEngine[0][1])

    def test_rename_used_by_the_varsets_own_expression_after_a_sheet_set_changes_nothing(self):
        obj = self.doc.getObject(self.varset)
        self.ops(self.varset, {"op": "add", "name": "Half", "type": "length"})
        obj.setExpression("Half", "Width / 2")
        self.doc.recompute()
        self.tool_sheet({"A1": "=1 + 1"})
        before = self.props(self.varset), self.snapshot(), self.varset, obj.ExpressionEngine
        error = self.op_error(self.varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(error.details["referenced_by"], ["%s.Half" % self.varset])
        self.assertUnchanged(self.varset, *before)
        self.assertEqual(obj.ExpressionEngine, [("Half", "Width / 2")])

    def test_rename_after_save_close_and_reopen_rewrites_the_binding(self):
        # Reopening clears the undo steps that hold sheet cells, so the rename works.
        self.tool_sheet({"A1": "=1 + 1"})
        self.box_using("<<Params>>.Width * 2")
        self.doc.save()
        path = self.doc.FileName
        App.closeDocument(self.doc_name)
        self.doc = App.openDocument(path)
        self.doc_name = self.doc.Name
        App.setActiveDocument(self.doc_name)
        result = self.ops(self.varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertNotIn("warnings", result)
        self.assertEqual(list(self.props(self.varset)), ["W2"])
        box = self.doc.getObject("Box")
        self.assertEqual(box.ExpressionEngine, [("Length", "<<Params>>.W2 * 2")])
        self.assertEqual(box.Length.Value, 100.0)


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


class CrossDocumentTest(VarSetTestCase):
    """References from a second open document (Doc#VarSet.Prop); 26.3 needs both documents saved."""

    def setUp(self):
        super().setUp()
        folder = tempfile.mkdtemp(prefix="maxfcagent-varset-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.doc.saveAs(os.path.join(folder, "Main.FCStd"))
        self.other = App.newDocument("MaxFCAgentVarSetOther")
        self.addCleanup(App.closeDocument, self.other.Name)
        self.other.saveAs(os.path.join(folder, "Other.FCStd"))
        App.setActiveDocument(self.doc_name)
        self.varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, label="Params")

    def test_remove_used_from_another_document_is_refused(self):
        box = self.other.addObject("Part::Box", "Box")
        box.setExpression("Length", "%s#%s.Width * 2" % (self.doc_name, self.varset))
        self.other.recompute()
        before = self.props(self.varset), self.snapshot()
        error = self.op_error(self.varset, {"op": "remove", "name": "Width"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(error.details["referenced_by"], ["%s#Box.Length" % self.other.Name])
        self.assertUnchanged(self.varset, *before)
        self.assertEqual(box.Length.Value, 100.0)

    def test_rename_trigger_detected_across_documents(self):
        sheet = self.other.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=%s#%s.Width" % (self.doc_name, self.varset))
        self.other.recompute()
        self.box_using("<<Params>>.Width * 2")
        before = self.props(self.varset), self.snapshot()
        error = self.op_error(self.varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertEqual(sorted(error.details["referenced_by"]), ["Box.Length", "%s#Sheet.A1" % self.other.Name])
        self.assertUnchanged(self.varset, *before)


class StatusTest(VarSetTestCase):
    """Property status and types the dry-run copy must reproduce, so a call never fails half-way on the real VarSet."""

    def test_rename_then_remove_of_locked_property_is_refused(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Locked", "type": "length"})
        self.doc.getObject(varset).setPropertyStatus("Locked", "LockDynamic")
        before = self.props(varset), self.snapshot()
        error = self.op_error(
            varset, {"op": "rename", "name": "Width", "to": "W"}, {"op": "remove", "name": "Locked"}
        )
        self.assertEqual(error.code, INVALID_PARAMS)
        self.assertIn("params.operations[1].name", error.message)
        self.assertIn("locked", error.message)
        self.assertUnchanged(varset, *before)

    def test_locked_read_only_and_unsupported_properties_are_refused_up_front(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        obj = self.doc.getObject(varset)
        for name, status in (("Locked", "LockDynamic"), ("Frozen", "ReadOnly"), ("Fixed", "Immutable")):
            obj.addProperty("App::PropertyLength", name)
            obj.setPropertyStatus(name, status)
        obj.addProperty("App::PropertyFloatConstraint", "Ratio")
        obj.Ratio = (5.0, 0.0, 10.0, 0.5)  # 26.3 would clamp 20 to 10 without a word
        self.doc.recompute()
        before = self.props(varset), self.snapshot()
        for operation, words in (
            ({"op": "rename", "name": "Locked", "to": "L2"}, "locked"),
            ({"op": "set", "name": "Frozen", "value": 3}, "read-only"),
            ({"op": "set", "name": "Fixed", "value": 3}, "read-only"),
            ({"op": "set", "name": "Ratio", "value": 20}, "App::PropertyFloatConstraint"),
        ):
            with self.subTest(operation=operation):
                error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "W"}, operation)
                self.assertEqual(error.code, INVALID_PARAMS)
                self.assertIn("params.operations[1]", error.message)
                self.assertIn(words, error.message)
        self.assertUnchanged(varset, *before)
        self.assertEqual(obj.Ratio, 5.0)


class RenameTypeErrorTest(VarSetTestCase):
    """Stand-ins for the random 26.3 renameProperty TypeError (L9), raised only on the real VarSet."""

    def rename_raising(self, complete):
        real = varset_tool._rename_property

        def stand_in(obj, name, to):
            if obj.Document is not self.doc:
                return real(obj, name, to)  # the dry-run copy renames normally
            if complete:
                real(obj, name, to)
            raise TypeError("stand-in failure")

        return mock.patch.object(varset_tool, "_rename_property", stand_in)

    def test_type_error_leaving_old_references_is_an_execution_error(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        box = self.box_using("%s.Width * 2" % varset)
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        with self.rename_raising(complete=False):
            error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertEqual(error.details["referenced_by"], ["Box.Length"])
        self.assertIn("Box.Length", error.message)
        self.assertIn("nothing was changed", error.message)
        self.assertUnchanged(varset, *before)

    def test_half_done_rename_is_undone(self):
        # The real 26.3 failure on the real VarSet only: the check on the copy is made to pass, as it would if the
        # cause appeared between the check and the rename.
        real = varset_tool._rename_property
        calls = []

        def stand_in(obj, name, to):
            first = obj.Document is self.doc and not calls
            if obj.Document is self.doc:
                calls.append((name, to))
            try:
                real(obj, name, to)
            except TypeError:
                if not first:
                    return
            if first:
                # 26.3 sometimes raises half-way, sometimes raises after finishing, sometimes does not raise; always
                # leave the half-done state it leaves when it fails: the property renamed, the Box on the old name.
                if name in obj.PropertiesList:
                    real(obj, name, to)
                self.doc.getObject("Box").setExpression("Length", "<<Params>>.Width * 2")
                raise TypeError("Property must be owned by a document object.")

        self.save()
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, label="Params")
        self.tool_sheet({"A1": "=1 + 1"})
        box = self.box_using("<<Params>>.Width * 2")
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        with mock.patch.object(varset_tool, "_rename_property", stand_in):
            error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "W2"})
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertIn("nothing was changed", error.message)
        self.assertUnchanged(varset, *before)
        self.assertEvaluates(box, box.ExpressionEngine[0][1])
        for obj in self.doc.Objects:  # the tool recomputes after the undo; no recompute here
            self.assertEqual(obj.State, ["Up-to-date"], obj.Name)

    def test_earlier_operations_of_the_call_are_undone_too(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Other", "type": "length"})
        box = self.box_using("%s.Width * 2" % varset)
        before = self.props(varset), self.snapshot(), "Box", box.ExpressionEngine
        with self.rename_raising(complete=False):
            error = self.op_error(varset, {"op": "add", "name": "New", "type": "angle", "value": 10},
                                  {"op": "set", "name": "Other", "value": 7},
                                  {"op": "rename", "name": "Width", "to": "Thickness"})  # fmt: skip
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertIn("params.operations[2].to", error.details["path"])
        self.assertIn("nothing was changed", error.message)
        self.assertNotIn("remaining", error.details)
        self.assertUnchanged(varset, *before)
        for obj in self.doc.Objects:
            self.assertEqual(obj.State, ["Up-to-date"], obj.Name)

    def test_what_the_rollback_cannot_undo_is_named(self):
        # 26.3 abortTransaction does not undo setGroupOfProperty: the claim must come from the state after it.
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50}, {"name": "Other", "type": "length"})
        box = self.box_using("%s.Width * 2" % varset)
        real = varset_tool._rename_property

        def stand_in(obj, name, to):
            if obj.Document is not self.doc:
                return real(obj, name, to)
            obj.setGroupOfProperty("Other", "Moved")
            raise TypeError("stand-in failure")

        with mock.patch.object(varset_tool, "_rename_property", stand_in):
            error = self.op_error(varset, {"op": "set", "name": "Other", "value": 7},
                                  {"op": "rename", "name": "Width", "to": "Thickness"})  # fmt: skip
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertNotIn("nothing was changed", error.message)
        self.assertIn("Other", error.message)
        self.assertEqual(len(error.details["remaining"]), 1)
        self.assertIn("Other", error.details["remaining"][0])
        self.assertEqual(self.doc.getObject(varset).Other.Value, 0.0)  # the set itself was undone
        self.assertEqual(box.ExpressionEngine, [("Length", "%s.Width * 2" % varset)])

    def test_a_rewritten_sheet_cell_is_restored(self):
        # A cell of another document (which the abort of this one cannot touch) rewritten by the failed rename is
        # put back with its leading "=".
        other = App.newDocument("MaxFCAgentVarSetOther")
        self.addCleanup(App.closeDocument, other.Name)
        sheet = other.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=1 + 1")
        other.recompute()
        App.setActiveDocument(self.doc_name)
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        before = self.props(varset), self.snapshot()
        real = varset_tool._rename_property

        def stand_in(obj, name, to):
            if obj.Document is not self.doc:
                return real(obj, name, to)
            sheet.set("A1", "=1 + 2")
            raise TypeError("stand-in failure")

        with mock.patch.object(varset_tool, "_rename_property", stand_in):
            error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertIn("nothing was changed", error.message)
        self.assertEqual(sheet.getContents("A1"), "=1 + 1")
        self.assertUnchanged(varset, *before)

    def test_rename_that_cannot_be_undone_names_what_remained(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        box = self.box_using("%s.Width * 2" % varset)
        real = varset_tool._rename_property
        calls = []

        def stand_in(obj, name, to):
            if obj.Document is not self.doc:
                return real(obj, name, to)
            calls.append((name, to))
            if len(calls) == 1:  # renames, but leaves Box on the old name
                real(obj, name, to)
                setattr(obj, to, 70)  # 26.3 cannot abort a rename followed by a set of the property
                box.setExpression("Length", "%s.Width * 2" % varset)
            raise TypeError("stand-in failure")  # and the rename back does nothing

        with mock.patch.object(varset_tool, "_rename_property", stand_in):
            error = self.op_error(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(calls, [("Width", "Thickness"), ("Thickness", "Width")])
        self.assertEqual(error.code, EXECUTION_ERROR)
        self.assertNotIn("nothing was changed", error.message)
        # The rollback of the call puts the name back, but not the value set after the rename.
        self.assertEqual(list(self.props(varset)), ["Width"])
        self.assertEqual(error.details["remaining"], [
            "these properties of the VarSet differ from before the call (missing, added, or another type, value, group, "
            "tooltip or status): Width"])
        self.assertIn(error.details["remaining"][0], error.message)
        self.assertEqual(error.details["referenced_by"], ["Box.Length"])

    def test_type_error_after_a_complete_rename_is_recorded(self):
        varset = self.make_varset({"name": "Width", "type": "length", "value": 50})
        box = self.box_using("%s.Width * 2" % varset)
        with self.rename_raising(complete=True), mock.patch.object(App.Console, "PrintWarning") as console:
            result = self.ops(varset, {"op": "rename", "name": "Width", "to": "Thickness"})
        self.assertEqual(list(self.props(varset)), ["Thickness"])
        self.assertEqual(box.ExpressionEngine, [("Length", "%s.Thickness * 2" % varset)])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("stand-in failure", result["warnings"][0])
        self.assertIn("Width", result["warnings"][0])
        console.assert_called_once()
        self.assertIn("stand-in failure", console.call_args[0][0])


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
