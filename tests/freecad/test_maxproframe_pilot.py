# SPDX-License-Identifier: LGPL-3.0-only
"""S4 Phase 2 gate: the MaxProFrame skill's worked example through the real registry and adapters.

MaxProFrame is never copied here; it is used as an installed workbench. FreeCADCmd 26.3 puts each user Mod's
``freecad`` directory on ``freecad.__path__`` at startup (``<UserAppData>/Mod/<wb>/freecad``), so an installed
MaxProFrame is found with no setup. Without it (CI) the test skips; any other import failure is an error.
"""

import importlib
import unittest

from _support import DocTestCase

ADAPTER = "freecad.maxproframe.agent_tools"
PIECES = ["Profile_000_Mt", "Profile_001_Mt", "Profile_002_Mt", "Profile_003_Mt"]
LENGTHS = [640.0, 440.0, 640.0, 440.0]


def _missing_reason():
    """Why the test skips: MaxProFrame is not installed. Other import errors propagate and fail the module."""
    try:
        importlib.import_module(ADAPTER)
    except ModuleNotFoundError as exc:
        if exc.name in ("freecad.maxproframe", ADAPTER):
            return "MaxProFrame is not installed (optional adapter): %s cannot be imported" % ADAPTER
        raise
    return None


MISSING = _missing_reason()

def path_block(width=600, height=400):
    """The first batch block: a Body and the frame path, a fully constrained width x height rectangle sketch."""
    return {
        "steps": [
            {"command": "partdesign.body", "params": {}},
            {
                "command": "sketch.create",
                "params": {
                    "body": "Body",
                    "plane": "XY",
                    "geometry": [{"type": "rectangle", "corner": [0, 0], "width": width, "height": height}],
                    "constraints": [
                        {"type": "lock", "geo1": 0, "pos1": "start"},
                        {"type": "distance", "geo1": 0, "value": width},
                        {"type": "distance", "geo1": 1, "value": height},
                    ],
                },
            },
        ]
    }


def miter_step(piece, before, after):
    return {
        "command": "maxproframe.end_miter",
        "params": {"trimmed_body": piece, "trimming_boundary": [{"name": before}, {"name": after}]},
    }


PROFILE_STEP = {
    "command": "maxproframe.make_profile",
    "params": {"edges": [{"name": "Sketch"}], "family": "Square Hollow", "size": "40x3.0"},
}
# Each profile of the path is mitered against its two neighbours around the rectangle.
CORNERS = [
    ("Profile_000", "Profile_003", "Profile_001"),
    ("Profile_001", "Profile_000", "Profile_002"),
    ("Profile_002", "Profile_001", "Profile_003"),
    ("Profile_003", "Profile_002", "Profile_000"),
]

# The two JSON batch blocks of the "Worked example" in MaxProFrame's agent/skill.md, unchanged.
PATH_BLOCK = path_block()
FRAME_BLOCK = {
    "steps": [
        {"command": "maxproframe.find_profiles", "params": {"family": "Square Hollow", "query": "40x3"}},
        PROFILE_STEP,
    ]
    + [miter_step(*corner) for corner in CORNERS]
    + [{"command": "describe", "params": {"object": piece}} for piece in PIECES]
    + [{"command": "maxproframe.make_bom", "params": {"objects": PIECES, "cut_list": True}}]
}


@unittest.skipIf(MISSING, MISSING)
class WorkedExampleTest(DocTestCase):
    def test_worked_example_builds_a_mitered_frame_and_its_bom_on_26_3(self):
        listed = self.call("adapters.list", {})
        self.assertIn("maxproframe", [a["name"] for a in listed["loaded"]])
        self.assertEqual(listed["skipped"], [])

        self.call("batch", PATH_BLOCK)
        before = self.snapshot()
        steps = self.call("batch", FRAME_BLOCK)["steps"]
        self.assertEqual(self.doc.UndoCount, before[1] + 1)

        miters = [step["miter"]["name"] for step in steps[2:6]]
        self.assertEqual(miters, PIECES)
        for name in miters:
            self.assertEqual(self.doc.getObject(name).TrimmedProfileType, "End Miter")

        described = steps[6:10]
        for name, piece, length in zip(PIECES, described, LENGTHS):
            self.assertEqual(piece["describer"], "maxproframe", name)
            self.assertEqual(piece["name"], name)
            self.assertEqual(piece["unresolved_treatments"], [], name)
            for end in "AB":
                self.assertEqual([t["type"] for t in piece["ends"][end]], ["miter"], (name, end))
                self.assertEqual(piece["ends"][end][0]["angle"], 45.0, (name, end))
            self.assertAlmostEqual(piece["length"], length, delta=0.01, msg=name)

        bom = steps[10]
        # BOM piece rows from row 3: Length in column E, Name (label) in column N.
        bom_rows = [row for row in bom["bom_rows"][2:] if len(row) >= 14 and row[13]]
        bom_lengths = {row[13]: float(row[4]) for row in bom_rows}
        self.assertEqual(len(bom_rows), 4, bom["bom_rows"])
        self.assertEqual(sorted(bom_lengths), sorted(p["label"] for p in described))
        for piece in described:
            self.assertAlmostEqual(bom_lengths[piece["label"]], piece["length"], delta=0.05, msg=piece["label"])
        # Cut list rows under the titles of row 1: Length in column D, Quantity in column H.
        cut_rows = [row for row in bom["cut_list_rows"][1:] if len(row) >= 8 and row[7]]
        cut_lengths = sorted(float(row[3]) for row in cut_rows for _ in range(int(row[7])))
        self.assertEqual(len(cut_lengths), 4, bom["cut_list_rows"])
        for cut, length in zip(cut_lengths, sorted(p["length"] for p in described)):
            self.assertAlmostEqual(cut, length, delta=0.05)

        self.call("document.undo", {})
        self.assertEqual(self.snapshot(), before)
        self.assertIsNotNone(self.doc.getObject("Sketch"))
        self.assertFalse([o.Name for o in self.doc.Objects if o.Name.startswith("Profile_")])
