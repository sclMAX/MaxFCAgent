# SPDX-License-Identifier: LGPL-3.0-only
"""tools/units.py: quantities from text. FreeCAD 26.3's Quantity(text) lets a C++ exception out for some texts (tools
that met one ended the whole run of these tests, with no summary line), so every tool reads them through quantity()."""

import glob
import os
import re
import tempfile

import FreeCAD as App

from freecad.maxfcagent import tools
from freecad.maxfcagent.tools import units

from _support import DocTestCase

ESCAPING = ("1 kg + 1 mm", "1 m 2 kg", "1 mm - 1 s", "5 ft 3 kg", "1 K + 1 mm", "1 mm^100", "mm^9", "1 mm^-9",
            "m^8/s^9", "1 mm\n+1 kg")  # fmt: skip
NO_TEXT = ("1 mm\0", "1 \ud800")  # a TypeError of the constructor
VALID = (
    "kg/m^3", "10 mm", "1.5 in", "N*m", "5 deg", "1/2 in", "10 mm + 5 mm", "7,85 g/cm^3", "1", "-3", "1e3", "1e-3 m",
    ".5 mm", "2 1/2 in", "5 ft 3 in", "1' 2\"", "1 mm - 2 mm", "1 MPa + 1 N/mm^2", "1 N*m + 1 J", "1 deg + 1 rad",
    "30° 15′", "1 µm", "1 GPa/m", "210 GPa", "50 W/m/K", "12 µm/m/K", "1/K", "500 Hz", "2 mm^2", "1 mm^7", "m^3", "1/s",
    "1 A*s", "5 V", "1 F/m", "9.81 m/s^2", "20 °C", "300 K", "1 mol", "1 cd", "1 lb", "60 mm/min", "1 l", "pi", "2^0.5",
    "sqrt(2)", "1 mm [comment]", "1/0", "", "5 + 10 mm")  # fmt: skip


def _read(function, text):
    try:
        value = function(text)
    except ValueError:
        return "refused"
    return repr(value.Value), value.Unit


class QuantityTest(DocTestCase):
    def test_a_text_that_would_escape_every_except_is_a_value_error(self):
        for text in ESCAPING + NO_TEXT:
            with self.subTest(text=text), self.assertRaises(ValueError):
                units.quantity(text)

    def test_the_others_are_read_as_freecad_does(self):
        for text in VALID + ("abc", "1 mm + 5", "10 mm +", "(", "parsecs^3", "1 €"):
            with self.subTest(text=text):
                self.assertEqual(_read(units.quantity, text), _read(App.Units.Quantity, text))

    def test_no_other_tool_gives_freecad_a_text(self):
        """App.Units.Quantity(1, unit) takes no text; parseQuantity and Unit(text) have the same fault."""
        harmless = re.compile(r"isinstance\([^()]*, App\.Units\.Quantity\)|Units\.Quantity\(1, ")
        for path in glob.glob(os.path.join(os.path.dirname(tools.__file__), "*.py")):
            if path != units.__file__:
                with open(path, encoding="utf-8") as handle:
                    source = harmless.sub("", handle.read())
                self.assertEqual(re.findall(r"Units\.(?:Quantity|parseQuantity|Unit\().*", source), [], path)


class ToolsTest(DocTestCase):
    def test_a_fem_text_that_is_no_quantity_is_told_once(self):
        box = self.call("part.primitive", {"shape": "box", "length": 10, "width": 10, "height": 10})["name"]
        self.call("fem.analysis", {})
        for text in ("1 kg + 1 mm", "10 mm +"):
            for tool, name, params in (
                ("fem.material", "YoungsModulus", {"kind": "solid"}),
                ("fem.mechanical_constraint", "ForceX", {
                    "type": "rigid_body", "references": [{"object": box, "sub": "Face2"}]}),
            ):  # fmt: skip
                with self.subTest(tool, text=text):
                    error = self.call_error(tool, dict(params, values={name: text}))
                    start = "params.values.%s: %r is not a quantity: " % (name, text)
                    self.assertEqual((error.code, error.message[:len(start)]), ("invalid_params", start))
                    self.assertEqual(error.message.count("is not a quantity"), 1)

    def test_the_parsers_freecad_guards_itself_refuse_them_too(self):
        varset = self.call("varset.create", {"properties": [{"name": "L", "type": "length", "value": "1 mm"}]})["name"]
        before = self.snapshot()
        for tool, params in (
            ("object.set", {"object": varset, "property": "L", "value": "1 kg + 1 mm"}),
            ("varset.property", {"varset": varset, "operations": [{"op": "set", "name": "L", "value": "1 mm^100"}]}),
            ("expression.set", {"bindings": [{"object": varset, "property": "L", "expression": "1 kg + 1 mm"}]}),
        ):
            with self.subTest(tool=tool):
                self.call_error(tool, params)
                self.assertEqual((self.snapshot(), self.doc.getObject(varset).L.Value), (before, 1))

    def test_a_cell_with_such_a_text_is_exported_and_read_back_as_text(self):
        sheet = self.call("spreadsheet.create", {})["name"]
        self.call("spreadsheet.set", {"sheet": sheet, "cells": {"A1": "'1 kg + 1 mm", "A2": "'10 mm"}})
        path = os.path.join(tempfile.mkdtemp(prefix="maxfcagent-units-"), "out.csv")
        self.call("spreadsheet.export", {"sheet": sheet, "path": path})
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "1 kg + 1 mm\n'10 mm\n")
        again = self.call("spreadsheet.import", {"path": path})["sheet"]
        cells = self.call("spreadsheet.get", {"sheet": again, "cells": ["A1", "A2"]})["cells"]
        self.assertEqual([cell["value"] for cell in cells], ["1 kg + 1 mm", "10 mm"])

