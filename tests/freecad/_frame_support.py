# SPDX-License-Identifier: LGPL-3.0-only
"""Shared frame fixtures: MaxProFrame's worked example (its agent/skill.md), step by step.

MaxProFrame is never copied here; it is used as an installed workbench. FreeCADCmd 26.3 puts each user Mod's
``freecad`` directory on ``freecad.__path__`` at startup (``<UserAppData>/Mod/<wb>/freecad``), so an installed
MaxProFrame is found with no setup. Without it (a local run; CI installs it) ``MISSING`` gives the skip reason; any other import failure is
an error.
"""

import importlib

ADAPTER = "freecad.maxproframe.agent_tools"


def _missing_reason():
    """Why the tests skip: MaxProFrame is not installed. Other import errors propagate and fail the module."""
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
