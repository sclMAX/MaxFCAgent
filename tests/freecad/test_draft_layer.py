# SPDX-License-Identifier: LGPL-3.0-only
"""draft.* layers, groups, plane, styles and SVG export (wave 7 T6, S8, S9, S10)."""

# Audited: the only XML parsed is the SVG the test has just exported (added nosec B314 B405)
import json
import os
import tempfile
import xml.etree.ElementTree as ET  # nosec B405

from freecad.maxfcagent import schema
from freecad.maxfcagent.errors import GUI_REQUIRED

from _support import DocTestCase

TOOLS = ("draft.layer", "draft.layer_add", "draft.layers", "draft.group", "draft.group_add", "draft.working_plane",
         "draft.plane_proxy", "draft.layer_style", "draft.style", "draft.annotation_scale",
         "draft.export_svg")  # fmt: skip
_SVG = "{http://www.w3.org/2000/svg}"


class DraftLayerTestCase(DocTestCase):
    def setUp(self):
        super().setUp()
        self.wire = self.call("draft.wire", {"points": [[0, 0, 0], [10, 0, 0], [10, 5, 0]], "closed": True})["name"]
        self.circle = self.call("draft.circle", {"radius": 3})["name"]

    def undone(self, tool, params):
        """Call a mutating tool; one undo restores the objects, redo makes them again."""
        before = self.snapshot()[0]
        result = self.call(tool, params)
        self.assertEqual(result["verification"]["recompute"], "ok", result["verification"])
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)
        self.doc.redo()
        return result

    def refused(self, tool, params, code, path):
        before = self.snapshot()
        err = self.call_error(tool, params)
        found = err.details.get("path") or next((e["path"] for e in err.details.get("errors", [])), None)
        self.assertEqual((err.code, found, self.snapshot()), (code, path, before), err.message)


class LayerTest(DraftLayerTestCase):
    def test_layer_with_objects_and_undo(self):
        result = self.undone("draft.layer", {"label": "Walls", "objects": [self.wire]})
        self.assertEqual((result["label"], result["draft_type"], result["members"]), ("Walls", "Layer", [self.wire]))
        self.assertEqual(self.doc.getObject(result["name"]).Group, [self.doc.getObject(self.wire)])

    def test_layer_add_moves_objects_between_layers_and_lists_them(self):
        first = self.call("draft.layer", {"label": "A", "objects": [self.wire]})["name"]
        second = self.call("draft.layer", {"label": "B"})["name"]
        result = self.call("draft.layer_add", {"layer": second, "objects": [self.wire, self.circle]})
        self.assertEqual(result["members"], [self.wire, self.circle])
        listed = self.call("draft.layers")["layers"]
        self.assertEqual([(l["name"], l["label"], l["members"]) for l in listed],
                         [(first, "A", []), (second, "B", [self.wire, self.circle])])  # fmt: skip
        self.doc.undo()
        self.assertEqual([o.Name for o in self.doc.getObject(first).Group], [self.wire])


class GroupTest(DraftLayerTestCase):
    def test_group_create_and_add(self):
        result = self.undone("draft.group", {"label": "Profiles", "objects": [self.wire]})
        self.assertEqual((result["label"], result["members"]), ("Profiles", [self.wire]))
        other = self.call("draft.group", {"label": "Other"})["name"]
        moved = self.call("draft.group_add", {"group": other, "objects": [self.wire, self.circle]})
        self.assertEqual(moved["members"], [self.wire, self.circle])
        self.assertEqual(self.doc.getObject(result["name"]).Group, [])


class PlaneTest(DraftLayerTestCase):
    def rectangle_in(self, plane):
        """A rectangle made in ``plane``: its global bounding box."""
        return self.call("draft.rectangle", {"length": 4, "height": 2, "placement": plane})["shape"]["bbox"]

    def test_plane_from_a_face_lands_a_rectangle_on_it(self):
        self.doc.addObject("Part::Box", "Box")  # Face6 is the top, z = 10
        self.doc.recompute()
        before = self.snapshot()
        plane = self.call("draft.working_plane", {"plane": {"object": "Box", "sub": "Face6"}})["placement"]
        self.assertEqual(self.snapshot(), before)  # read-only
        self.assertEqual(plane["position"], [5, 5, 10])
        box = self.rectangle_in(plane)
        self.assertEqual((box["min"][2], box["max"][2]), (10, 10))

    def test_plane_from_three_points_and_views(self):
        result = self.call("draft.working_plane", {"points": [[0, 0, 0], [1, 0, 0], [0, 0, 1]]})
        self.assertEqual(result["placement"]["position"], [0, 0, 0])
        box = self.rectangle_in(result["placement"])
        self.assertEqual((box["min"][1], box["max"][1]), (0, 0))
        top = self.call("draft.working_plane", {"view": "top", "offset": 5})
        self.assertEqual((top["placement"]["position"], top["normal"]), ([0, 0, 5], [0, 0, 1]))
        front = self.call("draft.working_plane", {"view": "front"})
        self.assertEqual(front["normal"], [0, -1, 0])
        side = self.call("draft.working_plane", {"point": [1, 2, 3], "normal": [1, 0, 0]})
        self.assertEqual((side["placement"]["position"], side["normal"]), ([1, 2, 3], [1, 0, 0]))
        box = self.rectangle_in(side["placement"])
        self.assertEqual((box["min"][0], box["max"][0]), (1, 1))

    def test_plane_proxy(self):
        before = self.snapshot()[0]
        result = self.call("draft.plane_proxy", {"placement": {"position": [0, 0, 7]}})
        self.assertEqual((result["draft_type"], result["placement"]["position"]), ("WorkingPlaneProxy", [0, 0, 7]))
        self.doc.undo()
        self.assertEqual(self.snapshot()[0], before)


class GuiOnlyTest(DraftLayerTestCase):
    def test_styles_are_refused_without_the_gui_and_nothing_changes(self):
        layer = self.call("draft.layer", {"label": "A"})["name"]
        text = self.call("draft.text", {"text": ["Hi"]})["name"]
        for tool, params in (
            ("draft.layer_style", {"layer": layer, "line_color": [1, 0, 0], "draw_style": "Dashed"}),
            ("draft.style", {"objects": [self.wire], "line_width": 3, "shape_color": [0, 0, 1]}),
            ("draft.annotation_scale", {"objects": [text], "scale": 2}),
        ):
            with self.subTest(tool=tool):
                before = self.snapshot()
                err = self.call_error(tool, params)
                self.assertEqual(err.code, GUI_REQUIRED)
                self.assertIn("%s needs the FreeCAD GUI" % tool, err.message)
                self.assertIn("nothing was changed", err.message)
                self.assertEqual(self.snapshot(), before)

    def test_bad_style_parameters_are_refused_before_the_gui_check(self):
        layer = self.call("draft.layer", {"label": "A"})["name"]
        for tool, params, path in (
            ("draft.layer_style", {"layer": self.wire, "line_width": 2}, "params.layer"),
            ("draft.layer_style", {"layer": layer}, "params"),
            ("draft.layer_style", {"layer": layer, "line_color": [1, 0]}, "params.line_color"),
            ("draft.layer_style", {"layer": layer, "shape_color": [0, 2, 0]}, "params.shape_color"),
            ("draft.layer_style", {"layer": layer, "transparency": 101}, "params.transparency"),
            ("draft.style", {"objects": [self.wire], "line_width": 0}, "params.line_width"),
            ("draft.style", {"objects": [], "line_width": 1}, "params.objects"),
            ("draft.style", {"objects": [self.wire], "font_size": -1}, "params.font_size"),
            ("draft.annotation_scale", {"objects": [self.wire], "scale": 2}, "params.objects[0]"),
            ("draft.annotation_scale", {"objects": [], "scale": 2}, "params.objects"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, "invalid_params", path)
        text = self.call("draft.text", {"text": ["Hi"]})["name"]
        self.refused("draft.annotation_scale", {"objects": [text], "scale": 0}, "invalid_params", "params.scale")
        self.refused("draft.style", {"objects": ["Nope"], "line_width": 1}, "bad_reference", "params.objects[0]")


class SvgTest(DraftLayerTestCase):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(self.clean)

    def clean(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def test_export_writes_svg_paths_and_overwrite_replaces(self):
        path = os.path.join(self.dir, "out.svg")
        before = self.snapshot()
        result = self.call("draft.export_svg", {"objects": [self.wire, self.circle], "path": path,
                                                "linewidth": 0.5, "fill": "none"})  # fmt: skip
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((result["path"], result["objects"], result["bytes"]), (path, [self.wire, self.circle],
                                                                                os.path.getsize(path)))  # fmt: skip
        root = ET.parse(path).getroot()  # nosec B314
        self.assertEqual(root.tag, _SVG + "svg")
        self.assertGreaterEqual(len(list(root.iter(_SVG + "path"))) + len(list(root.iter(_SVG + "circle"))), 2)
        styles = [p.get("style") or "" for p in root.iter(_SVG + "path")]
        self.assertTrue(styles and all("fill:none" in s for s in styles), styles)  # fill applies headless too
        self.call("draft.export_svg", {"objects": [self.wire], "path": path, "overwrite": True, "fill": "#ff0000"})
        self.assertIn("fill:#ff0000", next(ET.parse(path).getroot().iter(_SVG + "path")).get("style"))  # nosec B314
        self.call("draft.export_svg", {"objects": [self.wire], "path": path, "overwrite": True,
                                       "direction": [0, -1, 0]})  # fmt: skip
        self.assertEqual(len(list(ET.parse(path).getroot().iter(_SVG + "circle"))), 0)  # nosec B314

    def test_safe_write_refusals_leave_files_unchanged(self):
        existing = os.path.join(self.dir, "keep.svg")
        with open(existing, "w") as handle:
            handle.write("keep")
        link = os.path.join(self.dir, "link.svg")
        os.symlink(existing, link)
        for path in ("rel.svg", os.path.join(self.dir, "out.dxf"), os.path.join(self.dir, "no", "out.svg"),
                     existing, link):  # fmt: skip
            with self.subTest(path=path):
                self.refused("draft.export_svg", {"objects": [self.wire], "path": path}, "invalid_params",
                             "params.path")  # fmt: skip
        with open(existing) as handle:
            self.assertEqual(handle.read(), "keep")
        self.assertEqual(sorted(os.listdir(self.dir)), ["keep.svg", "link.svg"])
        out = os.path.join(self.dir, "out.svg")
        self.refused("draft.export_svg", {"objects": [self.wire], "path": out, "direction": [0, 0, 0]},
                     "invalid_params", "params.direction")  # fmt: skip
        text = self.call("draft.text", {"text": ["Hi"]})["name"]
        self.refused("draft.export_svg", {"objects": [text], "path": out}, "invalid_params", "params.objects[0]")
        self.assertFalse(os.path.lexists(out))


class SchemaTest(DraftLayerTestCase):
    def test_bad_parameters_leave_the_document_unchanged(self):
        layer = self.call("draft.layer", {"label": "A"})["name"]
        for tool, params, path in (
            ("draft.layer_add", {"layer": self.wire, "objects": [self.circle]}, "params.layer"),
            ("draft.layer_add", {"layer": layer, "objects": []}, "params.objects"),
            ("draft.layer_add", {"layer": layer, "objects": [layer]}, "params.objects[0]"),
            ("draft.group_add", {"group": self.wire, "objects": [self.circle]}, "params.group"),
            ("draft.group_add", {"group": layer, "objects": [self.circle]}, "params.group"),
            ("draft.working_plane", {}, "params"),
            ("draft.working_plane", {"view": "top", "points": [[0, 0, 0], [1, 0, 0], [0, 1, 0]]}, "params"),
            ("draft.working_plane", {"points": [[0, 0, 0], [1, 0, 0], [2, 0, 0]]}, "params.points"),
            ("draft.working_plane", {"points": [[0, 0, 0], [1, 0, 0]]}, "params.points"),
            ("draft.working_plane", {"point": [0, 0, 0]}, "params.normal"),
            ("draft.working_plane", {"point": [0, 0, 0], "normal": [0, 0, 0]}, "params.normal"),
            ("draft.plane_proxy", {"placement": {"axis": [0, 0, 0]}}, "params.placement.axis"),
        ):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.refused(tool, params, "invalid_params", path)

    def test_examples_match_their_schemas(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                found = next(t for t in self.reg.find(tool, 30) if t["id"] == tool)
                example = json.loads(found["doc"].split("Example: ", 1)[1])
                self.assertEqual(schema.validate(found["input"], example), [])
