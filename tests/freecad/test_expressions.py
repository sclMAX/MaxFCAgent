# SPDX-License-Identifier: LGPL-3.0-only
"""expression.set, expression.clear and expression.list (wave 2, T6, S5)."""

from freecad.maxfcagent.errors import INVALID_PARAMS

from _support import DocTestCase


class ExpressionTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.box = self.doc.addObject("Part::Box", "Box")
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.Label = "Params"
        sheet.set("A1", "25")
        sheet.setAlias("A1", "width")
        varset = self.doc.addObject("App::VarSet", "VarSet")
        varset.addProperty("App::PropertyLength", "Height", "Base")
        varset.Height = 7
        self.doc.recompute()

    def bind(self, *bindings):
        return self.call(
            "expression.set", {"bindings": [{"object": o, "property": p, "expression": e} for o, p, e in bindings]}
        )

    def engine(self, name="Box"):
        return dict(self.doc.getObject(name).ExpressionEngine)

    def assertRefused(self, tool, bindings, path):
        before = self.snapshot(), self.engine(), self.box.Length.Value
        err = self.call_error(tool, {"bindings": bindings})
        self.assertEqual(err.code, INVALID_PARAMS)
        self.assertEqual(err.details["path"], path)
        self.assertIn(path, err.message)
        self.assertEqual((self.snapshot(), self.engine(), self.box.Length.Value), before)
        self.assertNotIn("Invalid", self.box.State)
        return err


class SetTest(ExpressionTestCase):
    def test_each_tool_doc_has_an_example(self):
        docs = {t["id"]: t["doc"] for t in self.reg.find("expression", limit=50)}
        for tool in ("expression.set", "expression.clear", "expression.list"):
            self.assertIn("Example:", docs.get(tool, ""), tool)

    def test_binds_a_sheet_alias_by_name(self):
        result = self.bind(("Box", "Length", "Sheet.width * 2"))
        self.assertEqual(
            result["bindings"], [{"object": "Box", "property": "Length", "expression": "Sheet.width * 2", "value": 50}]
        )
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertAlmostEqual(self.box.Length.Value, 50)
        self.assertEqual(self.engine(), {"Length": "Sheet.width * 2"})

    def test_binds_a_sheet_alias_by_label(self):
        result = self.bind(("Box", "Width", "<<Params>>.width"))
        self.assertEqual(result["bindings"][0]["value"], 25)
        self.assertAlmostEqual(self.box.Width.Value, 25)

    def test_binds_a_varset_property(self):
        result = self.bind(("Box", "Height", "VarSet.Height + 1 mm"))
        self.assertEqual(result["bindings"][0]["value"], 8)
        self.assertAlmostEqual(self.box.Height.Value, 8)

    def test_binds_placement_sub_paths(self):
        result = self.bind(("Box", "Placement.Base.x", "5 mm"), ("Box", "Placement.Rotation.Angle", "30"))
        self.assertEqual([b["property"] for b in result["bindings"]], ["Placement.Base.x", "Placement.Rotation.Angle"])
        self.assertEqual([b["value"] for b in result["bindings"]], [5, 30])
        self.assertAlmostEqual(self.box.Placement.Base.x, 5)
        self.assertAlmostEqual(self.box.Placement.Rotation.Angle, 0.5235987756, places=6)

    def test_syntax_error_is_invalid_params(self):
        err = self.assertRefused(
            "expression.set",
            [{"object": "Box", "property": "Length", "expression": "Sheet.width *"}],
            "params.bindings[0].expression",
        )
        self.assertIn("syntax", err.message)

    def test_cycle_is_invalid_params_and_rolls_back_earlier_bindings(self):
        self.doc.getObject("Sheet").set("B1", "=Box.Length")
        self.doc.recompute()
        err = self.assertRefused(
            "expression.set",
            [
                {"object": "Box", "property": "Width", "expression": "20 mm"},
                {"object": "Box", "property": "Length", "expression": "Sheet.B1 + 1 mm"},
            ],
            "params.bindings[1].expression",
        )
        self.assertIn("cyclic", err.message)

    def test_unknown_target_property_names_closest(self):
        err = self.assertRefused(
            "expression.set",
            [{"object": "Box", "property": "Lenght", "expression": "1 mm"}],
            "params.bindings[0].property",
        )
        self.assertIn("Length", err.details["closest"])
        self.assertIn("Length", err.message)

    def test_unknown_sub_path_names_closest(self):
        err = self.assertRefused(
            "expression.set",
            [{"object": "Box", "property": "Placement.Bse.x", "expression": "1 mm"}],
            "params.bindings[0].property",
        )
        self.assertIn("Base", err.details["closest"])

    def test_dangling_reference_rolls_the_whole_call_back(self):
        err = self.assertRefused(
            "expression.set",
            [
                {"object": "Box", "property": "Width", "expression": "Sheet.width"},
                {"object": "Box", "property": "Length", "expression": "Sheet.nothere"},
            ],
            "params.bindings[1].expression",
        )
        self.assertIn("Property 'nothere' not found in 'Sheet'", err.message)
        self.assertIn("Box.Length = 'Sheet.nothere'", err.message)
        self.assertAlmostEqual(self.box.Width.Value, 10)


class ClearTest(ExpressionTestCase):
    def test_clear_removes_the_binding_and_keeps_the_value(self):
        self.bind(("Box", "Length", "Sheet.width * 2"), ("Box", "Placement.Base.x", "5 mm"))
        result = self.call("expression.clear", {"bindings": [{"object": "Box", "property": "Placement.Base.x"}]})
        self.assertEqual(result["cleared"], [{"object": "Box", "property": "Placement.Base.x", "value": 5}])
        self.assertEqual(self.engine(), {"Length": "Sheet.width * 2"})
        self.assertAlmostEqual(self.box.Placement.Base.x, 5)

    def test_clear_of_a_property_without_expression_is_invalid_params(self):
        self.bind(("Box", "Length", "Sheet.width * 2"))
        err = self.assertRefused(
            "expression.clear",
            [{"object": "Box", "property": "Length"}, {"object": "Box", "property": "Width"}],
            "params.bindings[1].property",
        )
        self.assertIn("Length", err.message)  # the bound properties it could clear


class ListTest(ExpressionTestCase):
    def setUp(self):
        super().setUp()
        self.bind(("Box", "Length", "Sheet.width * 2"), ("Box", "Placement.Base.x", "5 mm"))
        self.bind(("VarSet", "Height", "Sheet.width"))

    def test_lists_one_object(self):
        before = self.snapshot()
        result = self.call("expression.list", {"object": "Box"})
        self.assertEqual(
            result["bindings"],
            [
                {"object": "Box", "property": "Length", "expression": "Sheet.width * 2", "value": 50},
                {"object": "Box", "property": "Placement.Base.x", "expression": "5 mm", "value": 5},
            ],
        )
        self.assertEqual(self.snapshot(), before)

    def test_lists_the_whole_document(self):
        result = self.call("expression.list", {})
        self.assertEqual(
            [(b["object"], b["property"], b["value"]) for b in result["bindings"]],
            [("Box", "Length", 50), ("Box", "Placement.Base.x", 5), ("VarSet", "Height", 25)],
        )


class SketchConstraintTest(DocTestCase):
    """Constraints.<name> of a sketch: a named driving dimension bound to a Params VarSet property."""

    def setUp(self):
        super().setUp()
        self.body, name, _pad = self.make_plate()
        self.sketch = self.doc.getObject(name)
        kinds = [(c.Type, c.First) for c in self.sketch.Constraints]
        width, height = kinds.index(("Distance", 0)), kinds.index(("Distance", 1))
        flat = [c.Type for c in self.sketch.Constraints].index("Horizontal")
        self.call(
            "sketch.edit",
            {
                "sketch": name,
                "operations": [
                    {"op": "rename_constraint", "constraint": width, "name": "width"},
                    {"op": "rename_constraint", "constraint": height, "name": "height"},
                    {"op": "rename_constraint", "constraint": flat, "name": "flat"},
                ],
            },
        )
        self.width, self.height = width, height
        params = self.doc.addObject("App::VarSet", "Params")
        params.addProperty("App::PropertyLength", "Width", "Base")
        params.Width = 120
        self.doc.recompute()

    def bind(self, prop, expression):
        return self.call(
            "expression.set", {"bindings": [{"object": self.sketch.Name, "property": prop, "expression": expression}]}
        )

    def set_width(self, value):
        self.doc.getObject("Params").Width = value
        self.doc.recompute()

    def volume(self):
        return self.shape(self.body).Volume

    def assertRefused(self, tool, prop, path, expression="<<Params>>.Width"):
        binding = {"object": self.sketch.Name, "property": prop}
        if tool == "expression.set":
            binding["expression"] = expression
        values = lambda: [c.Value for c in self.sketch.Constraints]  # noqa: E731
        before = self.snapshot(), dict(self.sketch.ExpressionEngine), values(), self.volume()
        err = self.call_error(tool, {"bindings": [binding]})
        self.assertEqual(err.code, INVALID_PARAMS)
        self.assertEqual(err.details["path"], path)
        self.assertIn(path, err.message)
        self.assertEqual((self.snapshot(), dict(self.sketch.ExpressionEngine), values(), self.volume()), before)
        self.assertNotIn("Invalid", self.sketch.State)
        return err

    def test_binds_a_named_dimension_and_the_varset_drives_the_pad(self):
        result = self.bind("Constraints.width", "<<Params>>.Width")
        self.assertEqual(
            result["bindings"],
            [{"object": "Sketch", "property": "Constraints.width", "expression": "<<Params>>.Width", "value": 120}],
        )
        self.assertEqual(result["verification"]["recompute"], "ok")
        self.assertAlmostEqual(self.sketch.Constraints[self.width].Value, 120)
        self.assertAlmostEqual(self.volume(), 120 * 60 * 8, places=3)
        self.set_width(150)
        self.assertAlmostEqual(self.sketch.Constraints[self.width].Value, 150)
        self.assertAlmostEqual(self.volume(), 150 * 60 * 8, places=3)

    def test_list_shows_the_constraint_binding(self):
        self.bind("Constraints.width", "<<Params>>.Width")
        result = self.call("expression.list", {"object": "Sketch"})
        self.assertEqual(
            result["bindings"],
            [{"object": "Sketch", "property": "Constraints.width", "expression": "<<Params>>.Width", "value": 120}],
        )

    def test_clear_unbinds_and_keeps_the_last_value(self):
        self.bind("Constraints.width", "<<Params>>.Width")
        result = self.call("expression.clear", {"bindings": [{"object": "Sketch", "property": "Constraints.width"}]})
        self.assertEqual(result["cleared"], [{"object": "Sketch", "property": "Constraints.width", "value": 120}])
        self.assertEqual(dict(self.sketch.ExpressionEngine), {})
        self.set_width(150)
        self.assertAlmostEqual(self.sketch.Constraints[self.width].Value, 120)
        self.assertAlmostEqual(self.volume(), 120 * 60 * 8, places=3)

    def test_clear_removes_an_index_binding_made_outside_the_tools(self):
        # The GUI binds an unnamed constraint as Constraints[i]; expression.set refuses that form, clear must not.
        self.sketch.renameConstraint(self.height, "")
        self.sketch.setExpression(".Constraints[%d]" % self.height, "<<Params>>.Width")
        self.doc.recompute()
        listed = self.call("expression.list", {"object": "Sketch"})
        prop = "Constraints[%d]" % self.height
        self.assertIn(prop, [b["property"] for b in listed["bindings"]])
        result = self.call("expression.clear", {"bindings": [{"object": "Sketch", "property": prop}]})
        self.assertEqual([c["property"] for c in result["cleared"]], [prop])
        self.assertEqual(dict(self.sketch.ExpressionEngine), {})
        self.set_width(150)
        self.assertAlmostEqual(self.sketch.Constraints[self.height].Value, 120)

    def test_unknown_constraint_name_lists_the_named_dimensions(self):
        err = self.assertRefused("expression.set", "Constraints.widht", "params.bindings[0].property")
        self.assertEqual(err.details["options"], ["height", "width"])
        self.assertIn("width", err.details["closest"])
        self.assertIn("no constraint named 'widht'", err.message)

    def test_named_constraint_without_value_is_refused(self):
        err = self.assertRefused("expression.set", "Constraints.flat", "params.bindings[0].property")
        self.assertIn("Horizontal", err.message)
        self.assertEqual(err.details["options"], ["height", "width"])

    def test_reference_dimension_is_refused(self):
        self.call(
            "sketch.edit",
            {"sketch": "Sketch", "operations": [{"op": "set_driving", "constraint": "height", "driving": False}]},
        )
        err = self.assertRefused("expression.set", "Constraints.height", "params.bindings[0].property")
        self.assertIn("reference", err.message)
        self.assertIn("set_driving", err.message)

    def test_index_form_is_refused_with_how_to_name_it(self):
        err = self.assertRefused("expression.set", "Constraints[%d]" % self.width, "params.bindings[0].property")
        self.assertIn("rename_constraint", err.message)

    def test_value_the_solver_rejects_is_refused_and_restored(self):
        err = self.assertRefused(
            "expression.set", "Constraints.width", "params.bindings[0].expression", expression="-5 mm"
        )
        self.assertIn("Sketch.Constraints.width", err.message)
        self.assertAlmostEqual(self.sketch.Constraints[self.width].Value, 100)

    def test_clear_of_an_unbound_constraint_is_refused(self):
        err = self.assertRefused("expression.clear", "Constraints.width", "params.bindings[0].property")
        self.assertIn("has no expression", err.message)
