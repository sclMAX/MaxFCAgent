# SPDX-License-Identifier: LGPL-3.0-only
"""A Python feature owned by the fake workbench: a cube of side Size."""

import Part


class Widget:
    def __init__(self, obj):
        obj.addProperty("App::PropertyLength", "Size", "Widget", "Side of the cube")
        obj.Proxy = self

    def execute(self, obj):
        obj.Shape = Part.makeBox(obj.Size, obj.Size, obj.Size)

    def dumps(self):
        return None

    def loads(self, state):
        return None


def make_widget(doc, size):
    """No transaction and no recompute: the core does both."""
    obj = doc.addObject("Part::FeaturePython", "Widget")
    Widget(obj)
    obj.Size = size
    return obj
